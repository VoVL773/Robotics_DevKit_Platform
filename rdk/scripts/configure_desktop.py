"""注册用户级 GTK 桌面入口；系统 Python 运行界面，venv 运行业务。"""
import argparse
from importlib.resources import files
import json
import os
from pathlib import Path
import shlex
import shutil
from configure_launcher import atomic_write, check_launcher, LAUNCHER_MARKER


def configure(venv, bin_dir, home, source=None):
    python = venv.expanduser().resolve() / 'bin/python'
    if not python.is_file():
        raise ValueError(f'找不到 Python 环境：{python}')
    source = source or Path(__file__).resolve().parents[2] / 'desktop'
    sources = ('main.py', 'markdown_view.py', 'setup_support.py', 'styles.py')
    if not all((source / name).is_file() for name in sources):
        raise ValueError('找不到 GTK 桌面源码 main.py / markdown_view.py / setup_support.py / styles.py')
    launcher = bin_dir.expanduser().resolve() / 'rdk-desktop'
    check_launcher(launcher, python)
    data = Path(os.environ.get('XDG_DATA_HOME') or home / '.local/share')
    desktop = data / 'applications/robotics-devkit.desktop'
    marker = 'X-Robotics-DevKit-Managed=true'
    if desktop.exists() and marker not in desktop.read_text(encoding='utf-8').splitlines():
        raise ValueError(f'已有其他应用入口，不覆盖：{desktop}')
    installed = home / '.local/lib/robotics-devkit'
    if installed.exists() and not (installed / '.rdk-managed').is_file():
        raise ValueError(f'已有其他目录，不覆盖：{installed}')
    installed.mkdir(parents=True, exist_ok=True)
    for name in sources:
        atomic_write(installed / name, (source / name).read_text(encoding='utf-8'), 0o644)
    repository = source.resolve().parent
    vsix = None
    manifest = repository / 'vscode-extension/package.json'
    if manifest.is_file():
        version = json.loads(manifest.read_text())['version']
        artifact = repository / f'vscode-extension/artifacts/robotics-devkit-{version}.vsix'
        if artifact.is_file():
            destination = installed / 'extensions' / artifact.name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(artifact, destination)
            vsix = str(destination)
    atomic_write(installed / 'runtime.json', json.dumps({
        'repository': str(repository), 'backend': str(python),
        'bin_dir': str(bin_dir.expanduser().resolve()), 'vsix': vsix,
    }, ensure_ascii=False) + '\n', 0o644)
    shutil.copyfile(str(files('rdk_cli') / 'assets/app-icon.png'), installed / 'app-icon.png')
    (installed / '.rdk-managed').write_text('Robotics DevKit GTK local installation\n')
    launcher.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(launcher, f'#!/bin/sh\n{LAUNCHER_MARKER}\n'
                 f'export RDK_PYTHON={shlex.quote(str(python))}\n'
                 f'exec /usr/bin/python3 {shlex.quote(str(installed / "setup_support.py"))} --launch "$@"\n', 0o755)
    icon = data / 'icons/robotics-devkit.png'
    icon.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(installed / 'app-icon.png', icon)
    # 同时注册应用 ID 对应的图标，供 GTK 窗口/任务栏使用。
    shutil.copyfile(icon, icon.with_name('com.vovl773.RoboticsDevKit.png'))
    desktop.parent.mkdir(parents=True, exist_ok=True)
    quoted = str(launcher).replace('\\', '\\\\').replace('"', '\\"').replace('`', '\\`').replace('$', '\\$').replace('%', '%%')
    icon_value = str(icon).replace('\\', '\\\\')
    atomic_write(desktop, '[Desktop Entry]\nType=Application\nName=Robotics DevKit\n'
                 'Comment=模板管理、ROS 监看与容器查看\n'
                 f'Exec="{quoted}"\nTerminal=false\nIcon={icon_value}\n'
                 'Categories=Development;\nStartupNotify=true\n'
                 'StartupWMClass=com.vovl773.RoboticsDevKit\n' + marker + '\n', 0o644)
    print(f'GTK 桌面入口已就绪：{desktop}\n启动命令：{launcher}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='注册 Robotics DevKit GTK 桌面入口')
    parser.add_argument('--venv', type=Path, required=True)
    parser.add_argument('--bin-dir', type=Path, required=True)
    args = parser.parse_args()
    try:
        configure(args.venv, args.bin_dir, Path.home())
    except (OSError, ValueError) as error:
        parser.exit(1, f'错误：{error}\n')
