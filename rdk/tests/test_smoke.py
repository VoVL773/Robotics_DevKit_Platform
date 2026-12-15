"""真实构建和运行；用 ROBOT_CLI_RUN_SMOKE=1 启用，依赖由宿主环境提供。"""
import os
from pathlib import Path
import subprocess
import sys

import pytest

pytestmark = pytest.mark.skipif(os.environ.get('ROBOT_CLI_RUN_SMOKE') != '1',
                                reason='设置 ROBOT_CLI_RUN_SMOKE=1 运行真实依赖冒烟测试')


def run(arguments, cwd, env):
    result = subprocess.run(arguments, cwd=cwd, env=env, text=True, capture_output=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


@pytest.mark.parametrize('template', ['ros2-python', 'ros2-cpp'])
def test_ros_native_skeleton_build(template, tmp_path):
    env = {**os.environ, 'ROBOT_CLI_TEMPLATE_HOME': str(tmp_path / 'store'),
           'ROS_LOG_DIR': str(tmp_path / 'ros_logs'), 'ROS_AUTOMATIC_DISCOVERY_RANGE': 'LOCALHOST',
           'ROS_DOMAIN_ID': str(50 + ['ros2-python', 'ros2-cpp'].index(template))}
    workspace = tmp_path / 'ws'
    name = template.replace('-', '_') + '_demo'
    # 骨架不生成演示节点；验证原生构建文件和默认测试可用。
    arguments = [sys.executable, '-m', 'rdk_cli.main', 'project', 'create', template,
                 '--name', name, '--output', str(workspace / 'src'), '--maintainer', 'Test Team',
                 '--license', 'MIT', '--ros-distro', env.get('ROS_DISTRO', 'jazzy'), '--ci', '--git', '--smoke-test']
    run(arguments, tmp_path, env)
    root = workspace / 'src' / name
    assert (root / '.git').is_dir()
    assert not list(root.rglob('.gitkeep'))
    assert not (root / 'launch').exists()
    assert not (root / 'config').exists()
    assert (root / ('setup.py' if template == 'ros2-python' else 'CMakeLists.txt')).is_file()
    run(['bash', '-c', 'source install/setup.bash && colcon test --event-handlers console_direct+ && colcon test-result --verbose'], workspace, env)
