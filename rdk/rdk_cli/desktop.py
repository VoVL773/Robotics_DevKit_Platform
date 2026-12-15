"""从 CLI 环境启动系统 Python 的 GTK 界面。"""
import os
from pathlib import Path
import sys


def main():
    source = Path.home() / '.local/lib/robotics-devkit/setup_support.py'
    if not source.is_file():
        print('桌面程序尚未注册。请执行：bash desktop/scripts/install-local.sh', file=sys.stderr)
        return 1
    os.environ['RDK_PYTHON'] = sys.executable
    os.execv('/usr/bin/python3', ['/usr/bin/python3', str(source), '--launch', *sys.argv[1:]])


if __name__ == '__main__':
    sys.exit(main())
