import * as vscode from 'vscode';
import * as path from 'node:path';
import { homedir } from 'node:os';
import { realpath } from 'node:fs/promises';
import { randomUUID } from 'node:crypto';
import { Backend, Template, Package, Snapshot, NodePlan, Candidate, environment, execution } from './backend';
import { dashboard, preview, rosDetails } from './pages';

type Item = vscode.TreeItem & { pkg?: Package; reference?: string; kind?: string; value?: string };
class Tree implements vscode.TreeDataProvider<Item> {
    private changed = new vscode.EventEmitter<Item | undefined>();
    readonly onDidChangeTreeData = this.changed.event;
    items: Item[] = [];
    getTreeItem(item: Item): Item { return item; }
    getChildren(item?: Item): Item[] { return item ? [] : this.items; }
    update(items: Item[]) { this.items = items; this.changed.fire(undefined); }
}

export class DevKit {
    readonly output = vscode.window.createOutputChannel('Robotics DevKit');
    readonly backend: Backend;
    templates: Template[] = []; packages: Package[] = []; snapshot?: Snapshot;
    root?: string; error?: string;
    private panel?: vscode.WebviewPanel;
    private detailPanel?: vscode.WebviewPanel;
    private detailRequest = 0;
    private trees = { templates: new Tree(), packages: new Tree(), ros: new Tree() };
    constructor(private context: vscode.ExtensionContext) { this.backend = new Backend(context, this.output); }
    async start() {
        // Retire only this extension's legacy endless topic-echo tasks.
        for (const running of vscode.tasks.taskExecutions) {
            if (running.task.source === 'Robotics DevKit' && running.task.definition.type === 'roboticsDevkit'
                && running.task.name.startsWith('Echo ')) { running.terminate(); }
        }
        this.context.subscriptions.push(this.output);
        for (const [name, provider] of Object.entries(this.trees)) {
            this.context.subscriptions.push(vscode.window.registerTreeDataProvider(`roboticsDevkit.${name}`, provider));
        }
        const actions: Record<string, (...args: any[]) => unknown> = {
            open: () => this.open(), refresh: () => this.refresh(), create: arg => this.create(arg),
            createHere: arg => this.createHere(arg),
            addNode: arg => this.addNode(arg), registerNode: arg => this.registerNode(arg), build: arg => this.build(arg), run: arg => this.run(arg),
            launch: arg => this.launch(arg), rosRefresh: () => this.rosRefresh(),
            detail: arg => this.detail(arg), environment: () => this.configure()
        };
        for (const [name, fn] of Object.entries(actions)) {
            this.context.subscriptions.push(vscode.commands.registerCommand(`roboticsDevkit.${name}`,
                (...args) => this.guard(() => fn(...args))));
        }
        this.context.subscriptions.push(vscode.window.registerUriHandler({ handleUri: () => { this.guard(() => this.open()); } }));
        this.context.subscriptions.push(vscode.workspace.onDidChangeWorkspaceFolders(() => { this.root = undefined; this.guard(() => this.refresh()); }));
        this.context.subscriptions.push(vscode.workspace.onDidChangeConfiguration(e => {
            if (e.affectsConfiguration('roboticsDevkit')) { this.snapshot = undefined; this.render(); }
        }));
        await this.refresh();
        return this;
    }
    private async guard(fn: () => unknown) {
        try { return await fn(); } catch (error) {
            const message = error instanceof Error ? error.message : String(error);
            this.output.appendLine(message); this.error = message; this.render();
            vscode.window.showErrorMessage(`Robotics DevKit：${message}`);
        }
    }
    private async workspace(): Promise<string> {
        if (this.root) { return this.root; }
        const folders = vscode.workspace.workspaceFolders;
        let uri: vscode.Uri | undefined;
        if (folders?.length === 1) { uri = folders[0].uri; }
        else if (folders?.length) { uri = (await vscode.window.showWorkspaceFolderPick())?.uri; }
        else { uri = (await vscode.window.showOpenDialog({ canSelectFolders: true, canSelectFiles: false, canSelectMany: false, openLabel: '选择 ROS 工作空间' }))?.[0]; }
        if (!uri) { throw new Error('尚未选择工作空间。'); }
        const state = await this.backend.request<{root: string; packages: Package[]}>('workspace', { workspace: uri.fsPath });
        this.root = state.root; this.packages = state.packages;
        return this.root;
    }
    async refresh() {
        this.templates = await this.backend.request<Template[]>('inventory');
        if (this.root || vscode.workspace.workspaceFolders?.length === 1) {
            await this.workspace();
            const state = await this.backend.request<{packages: Package[]}>('workspace', { workspace: this.root });
            this.packages = state.packages;
        }
        this.error = undefined; this.render();
    }
    private render() {
        this.trees.templates.update(this.templates.map(t => {
            const item: Item = new vscode.TreeItem(t.name); item.description = t.version;
            item.iconPath = new vscode.ThemeIcon('file-code'); item.reference = `${t.name}@${t.version}`;
            item.command = { command: 'roboticsDevkit.create', title: '创建软件包', arguments: [item] }; return item;
        }));
        this.trees.packages.update(this.packages.map(pkg => {
            const item: Item = new vscode.TreeItem(pkg.name); item.description = pkg.build_type;
            item.contextValue = 'rdkPackage'; item.pkg = pkg; item.resourceUri = vscode.Uri.file(pkg.path);
            item.iconPath = new vscode.ThemeIcon('package'); return item;
        }));
        const runtime: Item[] = [];
        for (const [kind, values] of [['node', this.snapshot?.nodes ?? []], ['topic', this.snapshot?.topics.map(t => t[0]) ?? []]] as const) {
            for (const value of values) {
                const item: Item = new vscode.TreeItem(value); item.kind = kind; item.value = value;
                item.contextValue = kind === 'topic' ? 'rdkTopic' : 'rdkNode';
                item.iconPath = new vscode.ThemeIcon(kind === 'node' ? 'symbol-class' : 'radio-tower');
                item.description = kind === 'node' ? '节点' : this.snapshot?.topics.find(t => t[0] === value)?.[1];
                item.command = { command: 'roboticsDevkit.detail', title: '查看详情', arguments: [item] }; runtime.push(item);
            }
        }
        for (const message of this.snapshot?.errors ?? []) { const item = new vscode.TreeItem(message); item.iconPath = new vscode.ThemeIcon('warning'); runtime.push(item); }
        this.trees.ros.update(runtime);
        if (this.panel) { const env = environment(this.root ?? ''); this.panel.webview.html = dashboard(this.panel.webview, { templates: this.templates, packages: this.packages, snapshot: this.snapshot, root: this.root, distro: env.distro, domain: env.domain, error: this.error }); }
    }
    async open() {
        if (!this.panel) {
            this.panel = vscode.window.createWebviewPanel('roboticsDevkit.dashboard', 'Robotics DevKit', vscode.ViewColumn.One, { enableScripts: true, localResourceRoots: [] });
            this.panel.onDidDispose(() => { this.panel = undefined; }, undefined, this.context.subscriptions);
            this.panel.webview.onDidReceiveMessage(message => this.guard(async () => {
                const allowed = ['create', 'addNode', 'build', 'run', 'launch', 'refresh', 'environment', 'rosRefresh'];
                if (!allowed.includes(message.action)) { return; }
                let arg: unknown;
                if (message.action === 'create') { arg = typeof message.reference === 'string' ? message.reference : undefined; }
                if (message.action === 'addNode') { arg = this.packages.find(p => p.path === message.path); }
                await vscode.commands.executeCommand(`roboticsDevkit.${message.action}`, arg);
            }), undefined, this.context.subscriptions);
        }
        this.panel.reveal(); this.render();
    }
    private payload(root: string) { const env = environment(root); return { workspace: root, distro: env.distro, domain: env.domain }; }
    async createHere(uri?: vscode.Uri) {
        const folder = uri ?? (await vscode.window.showOpenDialog({ canSelectFolders: true, canSelectFiles: false,
            canSelectMany: false, openLabel: '在此目录创建 ROS 2 软件包' }))?.[0];
        if (!folder) { return; }
        if (folder.scheme !== 'file' || !((await vscode.workspace.fs.stat(folder)).type & vscode.FileType.Directory)) {
            throw new Error('请选择扩展宿主上的文件夹。');
        }
        await this.create(undefined, folder.fsPath);
    }
    async create(arg?: Item | string, outputDirectory?: string) {
        const root = await this.workspace();
        const reference = typeof arg === 'string' ? arg : arg?.reference;
        let template = this.templates.find(t => `${t.name}@${t.version}` === reference);
        if (!template) { template = (await vscode.window.showQuickPick(this.templates.map(t => ({ label: t.name, description: t.version, detail: t.description, template: t })), { title: '第一步：选择工程模板' }))?.template; }
        if (!template) { return; }
        const name = await vscode.window.showInputBox({ title: '第二步：填写软件包名称', prompt: '小写字母开头，只含小写字母、数字、下划线', validateInput: value => /^[a-z][a-z0-9_]*$/.test(value) ? undefined : '例如 chassis_control' });
        if (!name) { return; }
        let output = outputDirectory ?? path.join(root, 'src');
        if (!outputDirectory) {
            const destination = await vscode.window.showQuickPick([
                { label: '当前工作空间的 src', description: path.join(root, 'src'), value: 'default' },
                { label: '浏览选择目录…', description: '选择包的父目录，不会额外添加 src', value: 'browse' },
                { label: '输入目录路径…', description: '支持新目录、绝对路径、~ 或相对工作空间的路径', value: 'input' }
            ], { title: '第三步：选择生成目录', placeHolder: `最终位置：所选目录/${name}` });
            if (!destination) { return; }
            if (destination.value === 'browse') {
                const selected = await vscode.window.showOpenDialog({ canSelectFolders: true, canSelectFiles: false,
                    canSelectMany: false, defaultUri: vscode.Uri.file(root), openLabel: '选择生成目录',
                    title: `选择 ${name} 的父目录` });
                if (!selected?.length) { return; } output = selected[0].fsPath;
            } else if (destination.value === 'input') {
                const entered = await vscode.window.showInputBox({ title: '第三步：填写生成目录', value: output,
                    prompt: `包将创建到此目录下的 ${name} 文件夹；新目录会自动创建`,
                    validateInput: value => value.trim() ? undefined : '请填写目录路径' });
                if (entered === undefined) { return; }
                const expanded = entered === '~' ? homedir() : entered.startsWith('~/') ? path.join(homedir(), entered.slice(2)) : entered;
                output = path.resolve(root, expanded);
            }
        }
        const parameters: Record<string, unknown> = {};
        for (const [key, spec] of Object.entries(template.parameters)) {
            if (key === 'package_name') { continue; }
            if (key === 'ros_distro') { parameters[key] = environment(root).distro; continue; }
            if (spec.when && !spec.when.values.includes(String(spec.when.parameter === 'package_name' ? name : parameters[spec.when.parameter]))) { continue; }
            let value: unknown;
            if (spec.enum) {
                const selected = await vscode.window.showQuickPick(spec.enum.map(value => ({ label: value, description: Object.entries(spec.aliases ?? {}).filter(([, canonical]) => canonical === value).map(([alias]) => alias).join(' / '), value })), { title: spec.label ?? key, placeHolder: spec.description });
                if (!selected) { return; } value = selected.value;
            } else {
                const entered = await vscode.window.showInputBox({ title: spec.label ?? key, prompt: spec.description, value: spec.default === undefined ? '' : String(spec.default), validateInput: text => spec.required && !text ? '此项必填' : undefined });
                if (entered === undefined) { return; } value = spec.type === 'string' ? entered : JSON.parse(entered);
            }
            parameters[key] = value;
        }
        const options = await vscode.window.showQuickPick([{ label: '初始化 Git', value: 'git' }, { label: '生成 CI 配置', value: 'ci' }], { title: '附加选项（可直接确认）', canPickMany: true });
        if (!options) { return; }
        const result = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: `创建 ${name}` }, () => this.backend.request<{path: string; workspace: string}>('create', { ...this.payload(root), output, template: `${template!.name}@${template!.version}`, name, parameters, git: options.some(o => o.value === 'git'), ci: options.some(o => o.value === 'ci') }));
        await this.refresh();
        const insideWorkspace = result.path.startsWith(root + path.sep);
        if (insideWorkspace) { await vscode.commands.executeCommand('revealInExplorer', vscode.Uri.file(result.path)); }
        const readme = vscode.Uri.file(path.join(result.path, 'README.md'));
        try { await vscode.window.showTextDocument(readme); } catch { /* A user template need not have a README. */ }
        if (insideWorkspace) {
            vscode.window.showInformationMessage(`已创建：${result.path}`);
        } else {
            vscode.window.showInformationMessage(`已创建：${result.path}。打开目标工作空间后可构建运行。`, '在新窗口打开').then(action => {
                if (action) { return vscode.commands.executeCommand('vscode.openFolder', vscode.Uri.file(result.workspace), true); }
            });
        }
    }
    private async choosePackage(arg?: Item | Package | vscode.Uri): Promise<Package | undefined> {
        await this.workspace(); await this.refresh();
        if (arg instanceof vscode.Uri) { return this.packages.find(p => arg.fsPath === p.path || arg.fsPath.startsWith(p.path + path.sep)); }
        if (arg && 'pkg' in arg && arg.pkg) { return arg.pkg; }
        if (arg && 'path' in arg) { return this.packages.find(p => p.path === arg.path); }
        return (await vscode.window.showQuickPick(this.packages.map(pkg => ({ label: pkg.name, description: pkg.build_type, pkg })), { title: '选择软件包' }))?.pkg;
    }
    async addNode(arg?: Item | Package | vscode.Uri) {
        const pkg = await this.choosePackage(arg);
        if (!pkg) {
            if (arg instanceof vscode.Uri) { throw new Error('此目录不属于已发现的 ROS 2 软件包。请右键包含 package.xml 的包目录来添加节点；新建包请用「在此目录创建 ROS 2 软件包」。'); }
            return;
        }
        if (['ament_python', 'ament_cmake'].includes(pkg.build_type)) {
            const action = await vscode.window.showQuickPick([
                { label: '注册已有节点文件', description: '选择已写好的源码文件，检测节点并补充入口、依赖', value: 'register' },
                { label: '新建节点骨架并注册', description: '创建新的源码文件，同时登记运行入口', value: 'new' }
            ], { title: `向 ${pkg.name} 添加 ROS 2 节点` });
            if (!action) { return; }
            if (action.value === 'register') { return this.registerNode(arg ?? pkg); }
        }
        const name = await vscode.window.showInputBox({ title: `向 ${pkg.name} 添加节点`, prompt: '节点名称，如 chassis_state_publisher', validateInput: text => /^[a-z][a-z0-9_]*$/.test(text) ? undefined : '请使用小写字母、数字和下划线' });
        if (!name) { return; }
        const plan = await this.backend.request<NodePlan>('plan_node', { package_path: pkg.path, name });
        this.showNodePlan(plan);
    }
    async registerNode(arg?: Item | Package | vscode.Uri) {
        const pkg = await this.choosePackage(arg);
        if (!pkg) { throw new Error('请在包含 package.xml 的 ROS 2 包内选择节点文件。'); }
        if (!['ament_python', 'ament_cmake'].includes(pkg.build_type)) { throw new Error('请选择标准 ament_python 或 ament_cmake 节点包。'); }
        let source: string | undefined;
        if (arg instanceof vscode.Uri && /\.(py|cpp|cc|cxx)$/.test(arg.fsPath)) { source = arg.fsPath; }
        else {
            const candidates = await this.backend.request<Candidate[]>('node_candidates', {
                package_path: pkg.path, known_packages: this.packages.map(p => p.name)
            });
            const directory = arg instanceof vscode.Uri ? arg.fsPath : pkg.path;
            const choices = candidates.filter(c => c.path.startsWith(directory + path.sep));
            if (!choices.length) { throw new Error('所选目录下没有可供注册的节点源文件。Python 节点应在包的模块目录内，C++ 节点应在 src 内。'); }
            const selected = await vscode.window.showQuickPick(choices.sort((a, b) => Number(b.valid) - Number(a.valid)).map(candidate => ({
                label: candidate.label, description: candidate.valid ? '已检测到 ROS 2 节点与运行入口' : '无法注册',
                detail: candidate.valid ? `依赖：${candidate.dependencies?.join(', ')}` : candidate.reason, candidate
            })), { title: `注册 ${pkg.name} 中已有的节点`, matchOnDescription: true, matchOnDetail: true });
            if (!selected) { return; }
            if (!selected.candidate.valid) { throw new Error(selected.candidate.reason); }
            source = selected.candidate.path;
        }
        const uri = vscode.Uri.file(source);
        if (vscode.workspace.textDocuments.some(doc => doc.uri.toString() === uri.toString() && doc.isDirty)) {
            throw new Error('节点源码有未保存修改，请先保存后再检测注册。');
        }
        const plan = await this.backend.request<NodePlan>('plan_registration', {
            package_path: pkg.path, source_path: source, known_packages: this.packages.map(p => p.name)
        });
        if (!plan.changes.length) { vscode.window.showInformationMessage('该节点的入口和检测到的 ROS 依赖均已登记，无需重复注册。'); return plan; }
        this.showNodePlan(plan);
        return plan;
    }
    private showNodePlan(plan: NodePlan) {
        const pkg = plan.package; const name = plan.name;
        const panel = vscode.window.createWebviewPanel('roboticsDevkit.nodePreview', `${plan.operation === 'register' ? '注册已有节点' : '添加节点'} · ${name}`, vscode.ViewColumn.Active, { enableScripts: true, localResourceRoots: [] });
        const token = randomUUID(); let applying = false; let applied = false;
        panel.webview.html = preview(panel.webview, plan, token);
        panel.webview.onDidReceiveMessage(message => this.guard(async () => {
            if (message.token !== token) { return; }
            if (message.action === 'cancel') { panel.dispose(); }
            if (message.action === 'build' && applied) { await this.build(pkg); }
            if (message.action !== 'apply' || applying || applied) { return; }
            applying = true;
            try { await this.applyPlan(plan); applied = true; }
            finally { applying = false; panel.webview.html = preview(panel.webview, plan, token, applied); }
        }), undefined, this.context.subscriptions);
    }
    async applyPlan(plan: NodePlan) {
        for (const guard of plan.guards ?? []) {
            const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(guard.path));
            const disk = Buffer.from(await vscode.workspace.fs.readFile(doc.uri)).toString('utf8');
            if (doc.isDirty || doc.getText() !== guard.before || disk !== guard.before) {
                throw new Error('节点源码已变化，请保存后重新检测注册。');
            }
        }
        const edit = new vscode.WorkspaceEdit();
        const packageReal = await realpath(plan.package.path);
        for (const change of plan.changes) {
            if (!change.path.startsWith(plan.package.path + path.sep)) { throw new Error('修改路径超出软件包。'); }
            let ancestor = change.before === null ? path.dirname(change.path) : change.path;
            while (true) {
                try {
                    const resolved = await realpath(ancestor);
                    if (resolved !== packageReal && !resolved.startsWith(packageReal + path.sep)) { throw new Error('文件链接已变化，请重新预览。'); }
                    break;
                } catch (error) {
                    if ((error as NodeJS.ErrnoException).code !== 'ENOENT') { throw error; }
                    const parent = path.dirname(ancestor); if (parent === ancestor) { throw error; } ancestor = parent;
                }
            }
            const uri = vscode.Uri.file(change.path);
            if (change.before === null) {
                let exists = false; try { await vscode.workspace.fs.stat(uri); exists = true; } catch (e) { if (!(e instanceof vscode.FileSystemError) || e.code !== 'FileNotFound') { throw e; } }
                if (exists || vscode.workspace.textDocuments.some(d => d.uri.toString() === uri.toString())) { throw new Error(`${change.path} 已存在，请重新预览。`); }
                edit.createFile(uri, { overwrite: false }); edit.insert(uri, new vscode.Position(0, 0), change.after);
            } else {
                const doc = await vscode.workspace.openTextDocument(uri);
                const disk = Buffer.from(await vscode.workspace.fs.readFile(uri)).toString('utf8');
                if (doc.isDirty || doc.getText() !== change.before || disk !== change.before) { throw new Error(`${change.path} 已改变或有未保存编辑，请保存后重新预览。`); }
                edit.replace(uri, new vscode.Range(doc.positionAt(0), doc.positionAt(doc.getText().length)), change.after);
            }
        }
        if (!await vscode.workspace.applyEdit(edit)) { throw new Error('VS Code 未能应用修改。'); }
        for (const change of plan.changes) { if (!await (await vscode.workspace.openTextDocument(vscode.Uri.file(change.path))).save()) { throw new Error(`修改已应用，但 ${change.path} 保存失败，请手动保存。`); } }
        await this.refresh();
    }
    private async task(title: string, command: string[]) {
        const root = await this.workspace();
        if (!vscode.workspace.isTrusted) { throw new Error('请先信任工作空间。'); }
        const task = new vscode.Task({ type: 'roboticsDevkit', command: command[0] }, vscode.TaskScope.Workspace, title, 'Robotics DevKit', execution(root, command), command[0] === 'colcon' ? ['$gcc'] : []);
        task.presentationOptions = { reveal: vscode.TaskRevealKind.Always, panel: vscode.TaskPanelKind.Dedicated, clear: true };
        if (command[0] === 'colcon') { task.group = vscode.TaskGroup.Build; }
        return vscode.tasks.executeTask(task);
    }
    async build(arg?: Item | Package) {
        await this.workspace();
        const pkg = arg && 'pkg' in arg ? arg.pkg : arg && 'path' in arg ? arg : undefined;
        const selected = pkg ? [pkg.name] : await vscode.window.showQuickPick(this.packages.map(p => p.name), { title: '选择构建的软件包（不选则构建整个工作空间）', canPickMany: true });
        if (!selected) { return; }
        await this.task('构建 ROS 2 软件包', ['colcon', 'build', '--symlink-install', ...(selected.length ? ['--packages-up-to', ...selected] : [])]);
    }
    async run(arg?: Item | Package) {
        const pkg = await this.choosePackage(arg); if (!pkg) { return; }
        const executables = await this.backend.request<string[]>('executables', { ...this.payload(this.root!), name: pkg.name });
        if (!executables.length) { throw new Error('未找到可执行入口，请先构建软件包。'); }
        const executable = await vscode.window.showQuickPick(executables, { title: `运行 ${pkg.name}` });
        if (executable) { await this.task(`运行 ${pkg.name}/${executable}`, ['ros2', 'run', pkg.name, executable]); }
    }
    async launch(arg?: Item | Package | vscode.Uri) {
        const pkg = await this.choosePackage(arg); if (!pkg) { return; }
        let file = arg instanceof vscode.Uri && /\.launch\.(py|xml|ya?ml)$/.test(arg.fsPath) ? arg : undefined;
        if (!file) {
            const files = await vscode.workspace.findFiles(new vscode.RelativePattern(pkg.path, '**/*.launch.{py,xml,yaml,yml}'), '**/{build,install,log}/**');
            file = (await vscode.window.showQuickPick(files.map(uri => ({ label: path.basename(uri.fsPath), description: path.relative(pkg.path, uri.fsPath), uri })), { title: '选择已安装的 Launch 文件（请先构建）' }))?.uri;
        }
        if (file) { await this.task(`Launch ${pkg.name}`, ['ros2', 'launch', pkg.name, path.basename(file.fsPath)]); }
    }
    async rosRefresh() {
        const root = await this.workspace();
        this.snapshot = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: '发现 ROS 节点与话题' }, () => this.backend.request<Snapshot>('ros_snapshot', this.payload(root)));
        this.error = this.snapshot.errors.join('\n') || undefined; this.render();
    }
    async detail(item?: Item) {
        if (!item?.kind || !item.value) { return; }
        const root = await this.workspace();
        if (!this.detailPanel) {
            const panel = vscode.window.createWebviewPanel('roboticsDevkit.rosDetails', 'ROS 2 详情', vscode.ViewColumn.Active,
                { enableScripts: false, enableFindWidget: true, localResourceRoots: [] });
            this.detailPanel = panel;
            panel.onDidDispose(() => { if (this.detailPanel === panel) { this.detailPanel = undefined; } }, undefined, this.context.subscriptions);
            this.context.subscriptions.push(panel);
        }
        const panel = this.detailPanel;
        const requestId = ++this.detailRequest;
        const env = environment(root);
        const state = { kind: item.kind, name: item.value, distro: env.distro, domain: env.domain };
        panel.title = `ROS 2 · ${item.value}`;
        panel.reveal(undefined, true);
        panel.webview.html = rosDetails(panel.webview, { ...state, content: '正在读取详情…' });
        try {
            const result = await this.backend.request<unknown>('ros_detail', { ...this.payload(root), kind: item.kind, name: item.value });
            if (this.detailPanel === panel && this.detailRequest === requestId) {
                panel.webview.html = rosDetails(panel.webview, { ...state, content: typeof result === 'string' ? result : JSON.stringify(result, null, 2) });
            }
        } catch (error) {
            if (this.detailPanel === panel && this.detailRequest === requestId) {
                panel.webview.html = rosDetails(panel.webview, { ...state, content: `读取失败：${error instanceof Error ? error.message : String(error)}` });
            }
            throw error;
        }
        return panel;
    }
    async configure() {
        const distro = await vscode.window.showQuickPick(['jazzy', 'humble'], { title: '选择扩展宿主上的 ROS 2 发行版' }); if (!distro) { return; }
        const domain = await vscode.window.showInputBox({ title: 'ROS Domain ID', value: String(environment('').domain), validateInput: value => /^\d+$/.test(value) && Number(value) <= 232 ? undefined : '请输入 0～232 的整数' }); if (domain === undefined) { return; }
        const target = vscode.workspace.workspaceFolders?.length ? vscode.ConfigurationTarget.Workspace : vscode.ConfigurationTarget.Global;
        const config = vscode.workspace.getConfiguration('roboticsDevkit');
        await config.update('rosDistro', distro, target); await config.update('domainId', Number(domain), target);
        this.snapshot = undefined; this.render();
    }
}
export async function activate(context: vscode.ExtensionContext) { return new DevKit(context).start(); }
export function deactivate() {}
