const vscode = require('vscode');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs/promises');
const os = require('node:os');
exports.run = async function () {
    const extension = vscode.extensions.getExtension('vovl773.robotics-devkit');
    assert(extension, 'Extension registered');
    const devkit = await extension.activate();
    assert(devkit.templates.length >= 4, 'Bundled templates loaded');
    const commands = await vscode.commands.getCommands(true);
    for (const name of ['open', 'create', 'createHere', 'registerNode', 'addNode', 'build', 'run', 'launch', 'rosRefresh']) assert(commands.includes(`roboticsDevkit.${name}`));
    await vscode.commands.executeCommand('roboticsDevkit.open');
    const root = vscode.workspace.workspaceFolders[0].uri.fsPath;
    // Drive the actual wizard and real backend together, including conditional interface fields.
    const originalInput = vscode.window.showInputBox;
    const originalPick = vscode.window.showQuickPick;
    const originalDialog = vscode.window.showOpenDialog;
    const customRoot = await fs.mkdtemp(path.join(os.tmpdir(), 'rdp-output-'));
    try {
        for (const [templateName, mode] of [['ros2-python', 'default'], ['ros2-interfaces', 'input'], ['ros2-cpp', 'browse']]) {
            const template = devkit.templates.find(t => t.name === templateName);
            const name = `wizard_${templateName === 'ros2-python' ? 'python' : 'interfaces'}_${Date.now()}`;
            const output = mode === 'default' ? path.join(root, 'src') : path.join(customRoot, `custom ${mode}`, 'src');
            if (mode === 'browse') { await fs.mkdir(output, { recursive: true }); }
            vscode.window.showInputBox = async options => options.title === '第二步：填写软件包名称' ? name : options.title === '第三步：填写生成目录' ? output : options.value ?? '';
            vscode.window.showQuickPick = async (items, options) => options?.canPickMany ? [] : options?.title === '第三步：选择生成目录' ? items.find(i => i.value === mode) : items.find(i => i.value === 'msg_srv') ?? items[0];
            vscode.window.showOpenDialog = async () => [vscode.Uri.file(output)];
            await devkit.create(`${template.name}@${template.version}`);
            const created = path.join(output, name);
            await assert.rejects(() => fs.stat(path.join(output, 'src', name)), /ENOENT/);
            if (mode !== 'default') { await assert.rejects(() => fs.stat(path.join(root, 'src', name)), /ENOENT/); }
            assert((await fs.readFile(path.join(created, 'package.xml'), 'utf8')).includes(`<name>${name}</name>`));
            if (templateName === 'ros2-python') {
                assert((await fs.readFile(path.join(created, 'setup.py'), 'utf8')).includes(name));
            } else if (templateName === 'ros2-cpp') {
                await fs.stat(path.join(created, 'CMakeLists.txt'));
            } else {
                await fs.stat(path.join(created, 'msg', 'RobotStatus.msg'));
                await fs.stat(path.join(created, 'srv', 'SetMode.srv'));
                await assert.rejects(() => fs.stat(path.join(created, 'action')), /ENOENT/);
            }
            await fs.rm(created, { recursive: true, force: true });
        }
        const contextDirectory = path.join(customRoot, 'right click directory');
        await fs.mkdir(contextDirectory, { recursive: true });
        const contextName = `context_package_${Date.now()}`;
        vscode.window.showInputBox = async options => options.title === '第二步：填写软件包名称' ? contextName : options.value ?? '';
        vscode.window.showQuickPick = async (items, options) => {
            assert.notEqual(options?.title, '第三步：选择生成目录', 'Right-click must use the selected folder directly');
            if (options?.canPickMany) { return []; }
            return items.find(i => i.template?.name === 'ros2-python') ?? items[0];
        };
        vscode.window.showOpenDialog = async () => { throw new Error('Right-click must not ask for a directory'); };
        assert(extension.packageJSON.contributes.menus['explorer/context'].some(item => item.command === 'roboticsDevkit.createHere'));
        await vscode.commands.executeCommand('roboticsDevkit.createHere', vscode.Uri.file(contextDirectory));
        assert((await fs.readFile(path.join(contextDirectory, contextName, 'package.xml'), 'utf8')).includes(`<name>${contextName}</name>`));
        await assert.rejects(() => fs.stat(path.join(contextDirectory, 'src', contextName)), /ENOENT/);
        await fs.rm(path.join(contextDirectory, contextName), { recursive: true, force: true });
        // Cancelling either path picker must never invoke creation.
        const originalRequest = devkit.backend.request.bind(devkit.backend);
        devkit.backend.request = (action, payload) => {
            assert.notEqual(action, 'create', 'Cancel must not create files');
            return originalRequest(action, payload);
        };
        try {
            vscode.window.showInputBox = async () => 'cancelled_package';
            vscode.window.showQuickPick = async () => undefined;
            await devkit.create('ros2-python@1.1.0');
            vscode.window.showQuickPick = async items => items.find(i => i.value === 'browse');
            vscode.window.showOpenDialog = async () => undefined;
            await devkit.create('ros2-python@1.1.0');
        } finally { devkit.backend.request = originalRequest; }
    } finally {
        vscode.window.showInputBox = originalInput;
        vscode.window.showQuickPick = originalPick;
        vscode.window.showOpenDialog = originalDialog;
        await fs.rm(customRoot, { recursive: true, force: true });
    }
    const pkg = path.join(root, 'src', 'host_demo');
    await fs.mkdir(path.join(pkg, 'host_demo'), { recursive: true });
    await fs.writeFile(path.join(pkg, 'host_demo', '__init__.py'), '');
    await fs.writeFile(path.join(pkg, 'setup.py'), "from setuptools import setup\n# Keep native registration\nsetup(name='host_demo', entry_points={'console_scripts': []})\n");
    await fs.writeFile(path.join(pkg, 'package.xml'), '<package format="3"><name>host_demo</name><export><build_type>ament_python</build_type></export></package>');
    const nodePath = path.join(pkg, 'host_demo', 'host_node.py');
    await fs.rm(nodePath, { force: true });
    await devkit.refresh();
    assert(devkit.packages.some(p => p.name === 'host_demo'));
    const plan = await devkit.backend.request('plan_node', { package_path: pkg, name: 'host_node' });
    await devkit.applyPlan(plan);
    assert((await fs.readFile(nodePath, 'utf8')).includes('rclpy.spin'));
    assert((await fs.readFile(path.join(pkg, 'setup.py'), 'utf8')).includes('host_node = host_demo.host_node:main'));
    const existingSource = path.join(pkg, 'host_demo', 'existing_publisher.py');
    const existingCode = 'import rclpy\nfrom rclpy.node import Node\nfrom std_msgs.msg import String\nclass Publisher(Node): pass\ndef main(args=None):\n    rclpy.init(args=args)\n    rclpy.spin(Publisher("existing_publisher"))\n';
    await fs.writeFile(existingSource, existingCode);
    await fs.writeFile(path.join(pkg, 'host_demo', 'helper.py'), 'print("not a ROS node")\n');
    const directPlan = await vscode.commands.executeCommand('roboticsDevkit.registerNode', vscode.Uri.file(existingSource));
    assert(directPlan?.operation === 'register', 'File context command must detect and preview existing node');
    assert.equal(await fs.readFile(existingSource, 'utf8'), existingCode);
    assert(!(await fs.readFile(path.join(pkg, 'setup.py'), 'utf8')).includes('existing_publisher ='));
    try {
        vscode.window.showQuickPick = async (items, options) => {
            assert(options.title.includes('已有的节点'));
            assert(items.some(i => i.candidate?.valid === false && i.label.endsWith('helper.py')));
            return items.find(i => i.candidate?.path === existingSource);
        };
        const candidatePlan = await devkit.registerNode(vscode.Uri.file(path.join(pkg, 'host_demo')));
        assert.equal(candidatePlan.name, 'existing_publisher');
    } finally { vscode.window.showQuickPick = originalPick; }
    await devkit.applyPlan(directPlan);
    assert((await fs.readFile(path.join(pkg, 'setup.py'), 'utf8')).includes('existing_publisher = host_demo.existing_publisher:main'));
    assert((await fs.readFile(path.join(pkg, 'package.xml'), 'utf8')).includes('<depend>std_msgs</depend>'));
    assert.equal(await fs.readFile(existingSource, 'utf8'), existingCode);
    assert.equal((await devkit.registerNode(vscode.Uri.file(existingSource))).changes.length, 0);
    const staleRegistration = await devkit.backend.request('plan_registration', { package_path: pkg, source_path: existingSource, name: 'alternate_entry' });
    await fs.writeFile(existingSource, existingCode + '# changed after preview\n');
    await assert.rejects(() => devkit.applyPlan(staleRegistration), /源码已变化/);
    assert(!(await fs.readFile(path.join(pkg, 'setup.py'), 'utf8')).includes('alternate_entry ='));
    const cppPackage = path.join(root, 'src', 'host_cpp');
    await fs.mkdir(path.join(cppPackage, 'src'), { recursive: true });
    const cppSource = path.join(cppPackage, 'src', 'existing_cpp.cpp');
    const cppCode = '#include "rclcpp/rclcpp.hpp"\n#include "std_msgs/msg/string.hpp"\nint main(int argc, char **argv) { rclcpp::init(argc, argv); auto node = std::make_shared<rclcpp::Node>("existing_cpp"); rclcpp::spin(node); rclcpp::shutdown(); return 0; }\n';
    await fs.writeFile(cppSource, cppCode);
    await fs.writeFile(path.join(cppPackage, 'CMakeLists.txt'), 'cmake_minimum_required(VERSION 3.8)\nproject(host_cpp)\nfind_package(ament_cmake REQUIRED)\nament_package()\n');
    await fs.writeFile(path.join(cppPackage, 'package.xml'), '<package format="3"><name>host_cpp</name><export><build_type>ament_cmake</build_type></export></package>');
    const cppPlan = await vscode.commands.executeCommand('roboticsDevkit.registerNode', vscode.Uri.file(cppSource));
    assert(cppPlan?.operation === 'register');
    await devkit.applyPlan(cppPlan);
    assert.equal(await fs.readFile(cppSource, 'utf8'), cppCode);
    assert((await fs.readFile(path.join(cppPackage, 'CMakeLists.txt'), 'utf8')).includes('add_executable(existing_cpp "src/existing_cpp.cpp")'));
    assert((await fs.readFile(path.join(cppPackage, 'package.xml'), 'utf8')).includes('<depend>std_msgs</depend>'));
    assert.equal((await devkit.registerNode(vscode.Uri.file(cppSource))).changes.length, 0);
    const stale = await devkit.backend.request('plan_node', { package_path: pkg, name: 'stale_node' });
    const setup = await vscode.workspace.openTextDocument(vscode.Uri.file(path.join(pkg, 'setup.py')));
    const edit = new vscode.WorkspaceEdit(); edit.insert(setup.uri, new vscode.Position(0, 0), '# unsaved edit\n');
    await vscode.workspace.applyEdit(edit);
    await assert.rejects(() => devkit.applyPlan(stale), /已改变|未保存/);
    await assert.rejects(() => fs.stat(path.join(pkg, 'host_demo', 'stale_node.py')), /ENOENT/);
    await vscode.commands.executeCommand('workbench.action.revertAndCloseActiveEditor');
    assert(!(await vscode.commands.getCommands(true)).includes('roboticsDevkit.echo'));
    assert(!JSON.stringify(extension.packageJSON.contributes).includes('roboticsDevkit.echo'));
    const untitledBefore = vscode.workspace.textDocuments.filter(doc => doc.isUntitled).map(doc => doc.uri.toString()).sort();
    const detailRequest = devkit.backend.request.bind(devkit.backend);
    const tasksBefore = vscode.tasks.taskExecutions.length;
    let firstResolved;
    let started;
    const firstStarted = new Promise(resolve => { started = resolve; });
    try {
        devkit.backend.request = async (action, payload) => {
            if (action !== 'ros_detail') { return detailRequest(action, payload); }
            if (payload.name === '/slow') { started(); return new Promise(resolve => { firstResolved = resolve; }); }
            return `${payload.name}\n<script>must be displayed as text</script>`;
        };
        const first = devkit.detail({ kind: 'topic', value: '/slow' });
        await firstStarted;
        const panel = await devkit.detail({ kind: 'topic', value: '/fast' });
        firstResolved('stale result');
        assert.equal(await first, panel, 'Details must reuse the same read-only panel');
        assert.equal(panel.webview.options.enableScripts, false);
        assert(panel.webview.html.includes('/fast'));
        assert(panel.webview.html.includes('&lt;script&gt;must be displayed as text&lt;/script&gt;'));
        assert(!panel.webview.html.includes('stale result'), 'A slow query must not replace the newest result');
        assert.deepEqual(vscode.workspace.textDocuments.filter(doc => doc.isUntitled).map(doc => doc.uri.toString()).sort(), untitledBefore);
        assert.equal(vscode.tasks.taskExecutions.length, tasksBefore, 'Viewing details must not start terminal tasks');
        panel.dispose();
    } finally { devkit.backend.request = detailRequest; }
    console.log('HOST TESTS PASSED: read-only details without documents/tasks, latest-query protection, removed echo, Python/C++ existing-file registration, candidate detection, dependency writing, unchanged source, stale source rejection, explorer context creation, default/manual/browse destinations, cancellation, Python/C++/interface creation, activation, templates, commands, dashboard, package discovery, WorkspaceEdit, stale-preview rejection');
};
