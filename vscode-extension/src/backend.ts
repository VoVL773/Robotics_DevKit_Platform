import * as vscode from 'vscode';
import { spawn } from 'node:child_process';
import * as path from 'node:path';

export interface Parameter {
    type: string; label?: string; description?: string; required?: boolean;
    default?: unknown; enum?: string[]; aliases?: Record<string, string>;
    pattern?: string; when?: { parameter: string; values: string[] };
}
export interface Template {
    name: string; version: string; description: string; kind: string;
    parameters: Record<string, Parameter>; environment: string[];
}
export interface Package { name: string; path: string; build_type: string; description: string }
export interface Snapshot { nodes: string[]; topics: [string, string][]; errors: string[]; timestamp: string }
export interface Change { path: string; before: string | null; after: string }
export interface NodePlan { package: Package; name: string; changes: Change[]; operation?: 'register'; notes?: string[]; guards?: {path: string; before: string}[] }
export interface Candidate { path: string; label: string; valid: boolean; reason?: string; dependencies?: string[] }

export class Backend {
    constructor(private readonly context: vscode.ExtensionContext,
                private readonly output: vscode.OutputChannel) {}

    request<T>(action: string, payload: Record<string, unknown> = {}): Promise<T> {
        if (action !== 'inventory' && !vscode.workspace.isTrusted) {
            return Promise.reject(new Error('请先信任当前工作空间，再执行工程与 ROS 操作。'));
        }
        const python = vscode.workspace.getConfiguration('roboticsDevkit').get<string>('pythonPath', 'python3');
        const bundled = this.context.asAbsolutePath('backend');
        const env = { ...process.env, PYTHONPATH: [bundled, process.env.PYTHONPATH].filter(Boolean).join(path.delimiter),
            PYTHONUNBUFFERED: '1', PYTHONDONTWRITEBYTECODE: '1' };
        return new Promise<T>((resolve, reject) => {
            const child = spawn(python, ['-m', 'rdk_cli.vscode_bridge'], { env, shell: false });
            let stdout = ''; let stderr = ''; let settled = false;
            const timer = setTimeout(() => {
                child.kill('SIGTERM');
                finish(new Error('后端操作超时。详情见 Robotics DevKit 输出面板。'));
            }, action === 'create' ? 120000 : 45000);
            const finish = (error?: Error, value?: T) => {
                if (settled) { return; }
                settled = true; clearTimeout(timer);
                error ? reject(error) : resolve(value as T);
            };
            child.stdout.on('data', chunk => {
                stdout += chunk.toString();
                if (stdout.length > 8 * 1024 * 1024) { child.kill(); finish(new Error('后端响应超过限制。')); }
            });
            child.stderr.on('data', chunk => { stderr += chunk.toString(); this.output.append(chunk.toString()); });
            child.on('error', error => finish(new Error(`无法启动 Python 后端：${error.message}。请检查 roboticsDevkit.pythonPath。`)));
            child.stdin.on('error', () => { /* Process errors are reported by close/error. */ });
            child.on('close', code => {
                if (settled) { return; }
                try {
                    const response = JSON.parse(stdout.trim());
                    if (!response.ok) { finish(new Error(response.error)); }
                    else if (code !== 0) { finish(new Error(stderr || `后端退出码 ${code}`)); }
                    else { finish(undefined, response.result); }
                } catch { finish(new Error(`后端未返回有效 JSON：${stderr.slice(-2000) || stdout.slice(-2000)}`)); }
            });
            child.stdin.end(JSON.stringify({ action, payload }));
        });
    }
}

export function environment(root: string): { distro: string; domain: number; setup: string; overlay: string } {
    const config = vscode.workspace.getConfiguration('roboticsDevkit');
    const distro = config.get<string>('rosDistro', 'jazzy');
    return { distro, domain: config.get<number>('domainId', 0),
        setup: `/opt/ros/${distro}/setup.bash`, overlay: path.join(root, 'install', 'local_setup.bash') };
}

export function execution(root: string, command: string[]): vscode.ProcessExecution {
    const env = environment(root);
    const script = 'set -e\nsource "$1"\nif [ -f "$2" ]; then\n  source "$2"\nfi\nexport ROS_DOMAIN_ID="$3"\nshift 3\nexec "$@"';
    return new vscode.ProcessExecution('bash', ['--noprofile', '--norc', '-c', script,
        'rdk-task', env.setup, env.overlay, String(env.domain), ...command], { cwd: root });
}
