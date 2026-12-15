"""首次启动的环境检查与用户级入口修复；仅使用标准库，GTK 缺失时也能报告。"""
import argparse
import html
import importlib.util
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import webbrowser

SCHEMA = 1
RUNTIME_PACKAGES = 'python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 python3-markdown-it'


def context(directory=None):
    directory = Path(directory or __file__).absolute().parent
    try:
        metadata = json.loads((directory / 'runtime.json').read_text())
    except (OSError, ValueError):
        metadata = {}
    repository = Path(metadata.get('repository', directory.parent))
    backend = Path(os.environ.get('RDK_PYTHON') or metadata.get('backend', repository / 'rdk/.venv/bin/python'))
    home = Path.home()
    return {'directory': directory, 'repository': repository, 'backend': backend,
            'bin_dir': Path(metadata.get('bin_dir', home / '.local/bin')),
            'home': home, 'config': Path(os.environ.get('XDG_CONFIG_HOME') or home / '.config') / 'robotics-devkit',
            'data': Path(os.environ.get('XDG_DATA_HOME') or home / '.local/share'),
            'vsix': Path(metadata['vsix']) if metadata.get('vsix') else None}


def run(arguments, timeout=15):
    try:
        result = subprocess.run([str(arg) for arg in arguments], capture_output=True, text=True, timeout=timeout)
        return result.returncode == 0, (result.stdout + result.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, str(error)


def item(key, title, ok, detail, commands=(), required=True):
    return dict(id=key, title=title, ok=ok, detail=detail, commands=list(commands), required=required)


def desktop_runtime():
    script = '''
import json
checks = []
try:
    import gi
    gi.require_version('Gtk', '4.0')
    gi.require_version('Adw', '1')
    from gi.repository import Gtk, Adw, GdkPixbuf
    gtk = (Gtk.get_major_version(), Gtk.get_minor_version())
    adw = (Adw.get_major_version(), Adw.get_minor_version())
    ok = gtk >= (4, 6) and adw >= (1, 1)
    checks.append(['gtk', ok, 'GTK %s.%s / libadwaita %s.%s' % (*gtk, *adw)])
except (ImportError, ValueError) as error:
    checks.append(['gtk', False, str(error)])
try:
    import markdown_it
    checks.append(['markdown', True, 'Markdown 渲染库已安装'])
except ImportError as error:
    checks.append(['markdown', False, str(error)])
print(json.dumps(checks))
'''
    ok, output = run(['/usr/bin/python3', '-c', script])
    try:
        checks = json.loads(output) if ok else [['gtk', False, output]]
    except ValueError:
        checks = [['gtk', False, output]]
    result = []
    for key, ready, detail in checks:
        commands = []
        if not ready:
            commands = ['sudo apt update', 'sudo apt install ' + RUNTIME_PACKAGES]
            if key == 'gtk':
                detail += '。桌面需要 GTK ≥ 4.6、libadwaita ≥ 1.1（支持 Ubuntu 22.04 / 24.04 的系统运行库）。'
        result.append(item(key, '桌面 GTK 运行库' if key == 'gtk' else '桌面 Markdown 渲染', ready, detail, commands))
    return result


def repair_command(ctx):
    return 'bash ' + shlex.quote(str(ctx['repository'] / 'setup.sh')) + ' --desktop'


def launcher_helper(ctx):
    path = ctx['repository'] / 'rdk/scripts/configure_launcher.py'
    if not path.is_file():
        raise ValueError('找不到安装脚本，请恢复源码目录，或在重新下载的源码目录运行 bash setup.sh --desktop。')
    spec = importlib.util.spec_from_file_location('rdk_setup_launcher', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def inspect_environment(ctx):
    checks = desktop_runtime()
    venv_ok, venv_output = run(['/usr/bin/python3', '-c', 'import venv, ensurepip'])
    checks.append(item('venv', 'Python 虚拟环境支持', venv_ok, 'venv / pip 引导可用' if venv_ok else venv_output,
                       [] if venv_ok else ['sudo apt install python3-venv']))
    backend = ctx['backend']
    ok, output = run([backend, '-I', '-c',
                      "import sys; assert sys.version_info >= (3, 10); import rdk_cli.main; "
                      "from rdk_cli import template_store; assert template_store.inventory(); print(sys.version.split()[0])"])
    checks.append(item('backend', 'CLI 后端与内置模板', ok,
                       f'Python {output} · {backend}' if ok else f'{backend}\n{output}',
                       [] if ok else ['sudo apt install python3-venv', repair_command(ctx)]))
    executable = backend.parent / 'ros-cli'
    cli_ok, cli_output = run([executable, '--version']) if ok else (False, '请先修复 CLI 后端。')
    checks.append(item('cli', 'CLI 可执行程序', cli_ok, cli_output,
                       [] if cli_ok else [repair_command(ctx)]))
    try:
        helper = launcher_helper(ctx)
        launcher = ctx['bin_dir'] / 'ros-cli'
        helper.check_launcher(launcher, executable)
        launcher_ok = (launcher.is_file() and os.access(launcher, os.X_OK)
                       and (launcher.resolve() == executable.resolve()
                            or launcher.read_text() == helper.launcher_content(executable)))
        profiles = helper.shell_profiles(ctx['home'])
        path_ok = all(p.is_file() and helper.profile_content(p.read_text(), ctx['bin_dir']) == p.read_text()
                      for p in profiles)
        detail = '终端配置：' + '、'.join(str(p) for p in profiles)
        if not launcher_ok:
            detail += '\n用户级 ros-cli 启动入口缺失或指向其他环境。'
        ready = cli_ok and launcher_ok and path_ok
    except (OSError, ValueError, UnicodeError) as error:
        ready, detail = False, str(error)
    commands = [] if ready else [repair_command(ctx)]
    checks.append(item('launcher', 'CLI 命令与终端 PATH', ready, detail, commands))
    menu = ctx['data'] / 'applications/robotics-devkit.desktop'
    desktop = ctx['bin_dir'] / 'rdk-desktop'
    try:
        quoted = str(desktop).replace('\\', '\\\\').replace('"', '\\"').replace('`', '\\`').replace('$', '\\$').replace('%', '%%')
        ready = (menu.is_file() and 'X-Robotics-DevKit-Managed=true' in menu.read_text()
                 and f'Exec="{quoted}"' in menu.read_text()
                 and desktop.is_file() and os.access(desktop, os.X_OK)
                 and shlex.quote(str(backend)) in desktop.read_text()
                 and 'setup_support.py' in desktop.read_text())
    except (OSError, UnicodeError):
        ready = False
    checks.append(item('desktop', '桌面启动入口与应用菜单', ready, str(menu),
                       [] if ready else [repair_command(ctx)]))
    # ROS 工具只影响开发功能，不阻止模板浏览和完成软件自身的配置。
    installed = [name for name in ('humble', 'jazzy') if (Path('/opt/ros') / name / 'setup.bash').is_file()]
    import shutil
    ros_ok = bool(installed or shutil.which('ros2'))
    try:
        system = __import__('platform').freedesktop_os_release()
    except OSError:
        system = {}
    distro = {'22.04': 'humble', '24.04': 'jazzy'}.get(system.get('VERSION_ID')) if system.get('ID') == 'ubuntu' else None
    detail = '检测到：' + '、'.join(installed) if installed else '未检测到标准 ROS 2 安装或 PATH 中的 ros2。'
    commands = []
    if not ros_ok:
        detail += '\n先按 https://docs.ros.org 配置对应系统的 ROS 软件源。配置软件源后可执行下列命令。'
        if distro:
            commands = [f'sudo apt install ros-{distro}-ros-base', f'source /opt/ros/{distro}/setup.bash']
        else:
            detail += '\n当前系统不自动推荐 ROS 发行版，请按官方支持矩阵选择。'
    checks.append(item('ros', 'ROS 2（开发功能）', ros_ok, detail, commands, required=False))
    colcon = shutil.which('colcon')
    checks.append(item('colcon', 'colcon（构建功能）', bool(colcon), colcon or '未找到 colcon。',
                       [] if colcon else ['sudo apt install python3-colcon-common-extensions'], required=False))
    return checks


def install(ctx):
    script = ctx['repository'] / 'setup.sh'
    if not script.is_file():
        raise ValueError('找不到 setup.sh，请恢复源码目录，或在重新下载的源码目录启动软件。')
    system_output = install_system_dependencies()
    ok, output = run(['bash', script, '--desktop', '--venv', ctx['backend'].parent.parent,
                      '--bin-dir', ctx['bin_dir']], timeout=600)
    if not ok:
        raise ValueError(system_output + '\n' + output)
    return system_output + '\n' + output + '\n安装配置完成。请新开终端后使用 ros-cli。'


def install_system_dependencies():
    checks = desktop_runtime()
    venv_ok, _ = run(['/usr/bin/python3', '-c', 'import venv, ensurepip'])
    if all(c['ok'] for c in checks) and venv_ok:
        return '系统运行依赖已就绪，无需管理员授权。'
    try:
        system = __import__('platform').freedesktop_os_release()
    except OSError:
        system = {}
    if system.get('ID') != 'ubuntu':
        raise ValueError('自动安装系统依赖目前支持 Ubuntu。\n' + failure_report(context(), checks))
    packages = RUNTIME_PACKAGES.split() + ['python3-venv']
    # 只让系统授权程序运行固定的 apt-get 命令；不接触、传递或存储密码。
    ok, output = run(['/usr/bin/pkexec', '/usr/bin/apt-get', 'install', '--yes', *packages], timeout=600)
    if not ok:
        raise ValueError('系统依赖安装未完成（授权可能被取消，或软件源 / 网络不可用）。\n' + output)
    if not all(c['ok'] for c in desktop_runtime()):
        raise ValueError('软件包安装后运行库仍不满足要求，请检查系统版本。\n' + output)
    return output


def completed(ctx):
    try:
        state = json.loads((ctx['config'] / 'setup.json').read_text())
        return (state.get('schema') == SCHEMA and state.get('backend') == str(ctx['backend'])
                and ctx['backend'].is_file() and (ctx['backend'].parent / 'ros-cli').is_file())
    except (OSError, ValueError, AttributeError):
        return False


def finish_setup(ctx, checks):
    if not all(c['ok'] for c in checks if c['required']):
        raise ValueError('请先修复桌面和 CLI 的必需项目，再重新检测。')
    ctx['config'].mkdir(parents=True, exist_ok=True)
    path = ctx['config'] / 'setup.json'
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps({'schema': SCHEMA, 'backend': str(ctx['backend'])}) + '\n')
    temporary.replace(path)


def vsix_path(ctx):
    if ctx['vsix'] and ctx['vsix'].is_file():
        return ctx['vsix']
    try:
        version = json.loads((ctx['repository'] / 'vscode-extension/package.json').read_text())['version']
    except (OSError, ValueError, KeyError, TypeError):
        return None
    path = ctx['repository'] / f'vscode-extension/artifacts/robotics-devkit-{version}.vsix'
    return path if path.is_file() else None


def failure_report(ctx, checks):
    lines = ['Robotics DevKit 启动环境检查', '主窗口暂时无法打开，请先修复下列项目：']
    for check in checks:
        lines += [('\n[通过] ' if check['ok'] else '\n[缺少 / 不兼容] ') + check['title'], check['detail'], *check['commands']]
    lines += ['\n修复后重新运行：', repair_command(ctx), 'rdk-desktop']
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description='Robotics DevKit 启动环境检查')
    parser.add_argument('--launch', action='store_true')
    args = parser.parse_args()
    ctx = context()
    if not args.launch:
        checks = inspect_environment(ctx)
        print(json.dumps(checks, ensure_ascii=False, indent=2))
        return 0 if all(c['ok'] for c in checks if c['required']) else 1
    checks = desktop_runtime()
    if not all(c['ok'] for c in checks):
        reason = ''
        try:
            install_system_dependencies()
        except ValueError as error:
            reason = str(error)
            print(str(error), file=sys.stderr)
        else:
            # 安装后的 GTK 库由新进程加载。
            os.execv('/usr/bin/python3', ['/usr/bin/python3', str(ctx['directory'] / 'setup_support.py'), '--launch'])
        report = failure_report(ctx, checks) + '\n' + reason
        print(report, file=sys.stderr)
        # GTK 不可用时，通过默认浏览器展示本地诊断页，不需要 HTTP 服务。
        try:
            target = ctx['config'] / 'startup-error.html'
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text('<!doctype html><meta charset="utf-8"><title>Robotics DevKit 启动检查</title>'
                              '<pre style="white-space:pre-wrap;font:16px/1.7 sans-serif">' + html.escape(report) + '</pre>')
            webbrowser.open(target.as_uri())
        except (OSError, webbrowser.Error):
            pass
        return 1
    os.environ['RDK_PYTHON'] = str(ctx['backend'])
    os.execv('/usr/bin/python3', ['/usr/bin/python3', str(ctx['directory'] / 'main.py')])


if __name__ == '__main__':
    sys.exit(main())
