"""AI 结构化 CLI 命令（workspace / node / doctor / ros）的无 ROS 单元测试。"""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from rdk_cli import inspection, vscode_bridge as bridge
from rdk_cli.commands import environments as env_commands
from rdk_cli.environments.profiles import Profile
from rdk_cli.main import app

runner = CliRunner()


def _make_package(ws: Path, name: str, build_type: str = 'ament_python') -> Path:
    pkg = ws / 'src' / name
    pkg.mkdir(parents=True, exist_ok=True)
    (pkg / 'package.xml').write_text(
        f'<package format="3"><name>{name}</name><version>0.1.0</version>'
        f'<description>{name} pkg</description>'
        f'<maintainer email="dev@example.com">dev</maintainer>'
        f'<license>Apache-2.0</license>'
        f'<export><build_type>{build_type}</build_type></export></package>',
        encoding='utf-8',
    )
    if build_type == 'ament_python':
        (pkg / name).mkdir(exist_ok=True)
        (pkg / name / '__init__.py').touch()
        (pkg / 'setup.py').write_text(
            f"from setuptools import setup\nsetup(name='{name}', entry_points={{'console_scripts': []}})\n",
            encoding='utf-8',
        )
    else:
        (pkg / 'src').mkdir(exist_ok=True)
        (pkg / 'CMakeLists.txt').write_text(
            f'cmake_minimum_required(VERSION 3.8)\nproject({name})\n'
            'find_package(ament_cmake REQUIRED)\n\nif(BUILD_TESTING)\nendif()\nament_package()\n',
            encoding='utf-8',
        )
    return pkg


def _snapshot_tree(root: Path) -> dict[str, bytes]:
    return {str(p): p.read_bytes() for p in sorted(root.rglob('*')) if p.is_file()}


def test_workspace_packages_json_human_and_errors(tmp_path):
    py_pkg = _make_package(tmp_path, 'py_demo', 'ament_python')
    cpp_pkg = _make_package(tmp_path, 'cpp_demo', 'ament_cmake')
    for ignored_dir, marker in [('build', None), ('install', None), ('ignored_ws', 'COLCON_IGNORE'), ('tpl', 'template.json')]:
        directory = tmp_path / ignored_dir
        directory.mkdir()
        (directory / 'package.xml').write_bytes((py_pkg / 'package.xml').read_bytes())
        if marker == 'COLCON_IGNORE':
            (directory / marker).touch()
        elif marker == 'template.json':
            (directory / marker).write_text('{}', encoding='utf-8')

    res_root = runner.invoke(app, ['workspace', 'packages', str(tmp_path), '--json'])
    assert res_root.exit_code == 0, res_root.output
    data = json.loads(res_root.output)
    assert data['root'] == str(tmp_path.resolve())
    assert [p['name'] for p in data['packages']] == ['cpp_demo', 'py_demo']
    assert [p['path'] for p in data['packages']] == [str(cpp_pkg.resolve()), str(py_pkg.resolve())]
    assert isinstance(data['available_distros'], list)

    res_src = runner.invoke(app, ['workspace', 'packages', str(tmp_path / 'src'), '--json'])
    assert res_src.exit_code == 0, res_src.output
    assert json.loads(res_src.output)['root'] == str(tmp_path.resolve())

    res_human = runner.invoke(app, ['workspace', 'packages', str(tmp_path)])
    assert res_human.exit_code == 0, res_human.output
    assert 'py_demo' in res_human.output
    assert 'cpp_demo' in res_human.output

    res_missing = runner.invoke(app, ['workspace', 'packages', str(tmp_path / 'missing'), '--json'])
    assert res_missing.exit_code == 1
    err = json.loads(res_missing.output)
    assert err['ok'] is False
    assert '不存在' in err['error']


def test_node_candidates_python_cpp_workspace_and_errors(tmp_path):
    _make_package(tmp_path, 'custom_sdk', 'ament_python')
    py_pkg = _make_package(tmp_path, 'py_demo', 'ament_python')
    (py_pkg / 'py_demo' / 'talker.py').write_text(
        'import rclpy\nfrom rclpy.node import Node\nimport custom_sdk\n\n'
        'class Talker(Node):\n    pass\n\ndef main(args=None):\n    pass\n',
        encoding='utf-8',
    )
    (py_pkg / 'py_demo' / 'helper.py').write_text('def util():\n    return 1\n', encoding='utf-8')

    res_py = runner.invoke(app, ['node', 'candidates', str(py_pkg), '--workspace', str(tmp_path), '--json'])
    assert res_py.exit_code == 0, res_py.output
    py_data = json.loads(res_py.output)
    assert py_data['package']['name'] == 'py_demo'
    by_label = {item['label']: item for item in py_data['candidates']}
    assert by_label['py_demo/talker.py']['valid'] is True
    assert by_label['py_demo/talker.py']['dependencies'] == ['custom_sdk', 'rclpy']
    assert by_label['py_demo/helper.py']['valid'] is False

    cpp_pkg = _make_package(tmp_path, 'cpp_demo', 'ament_cmake')
    (cpp_pkg / 'src' / 'listener.cpp').write_text(
        '#include "rclcpp/rclcpp.hpp"\n#include "custom_sdk/client.hpp"\n'
        'class Listener : public rclcpp::Node {};\nint main() { return 0; }\n',
        encoding='utf-8',
    )
    res_cpp = runner.invoke(app, ['node', 'candidates', str(cpp_pkg), '--workspace', str(tmp_path), '--json'])
    assert res_cpp.exit_code == 0, res_cpp.output
    cpp_data = json.loads(res_cpp.output)
    assert cpp_data['candidates'][0]['valid'] is True
    assert cpp_data['candidates'][0]['dependencies'] == ['custom_sdk', 'rclcpp']

    res_err = runner.invoke(app, ['node', 'candidates', str(tmp_path / 'no_pkg'), '--json'])
    assert res_err.exit_code == 1
    assert json.loads(res_err.output)['ok'] is False


def test_node_register_preview_readonly_and_errors(tmp_path):
    _make_package(tmp_path, 'custom_sdk', 'ament_python')
    py_pkg = _make_package(tmp_path, 'py_demo', 'ament_python')
    py_src = py_pkg / 'py_demo' / 'talker.py'
    py_src.write_text(
        'from rclpy.node import Node\nimport custom_sdk\n\n'
        'class Talker(Node):\n    pass\n\ndef main(args=None):\n    pass\n',
        encoding='utf-8',
    )
    cpp_pkg = _make_package(tmp_path, 'cpp_demo', 'ament_cmake')
    cpp_src = cpp_pkg / 'src' / 'listener.cpp'
    cpp_src.write_text(
        '#include "rclcpp/rclcpp.hpp"\n#include "custom_sdk/client.hpp"\n'
        'class Listener : public rclcpp::Node {};\nint main() { return 0; }\n',
        encoding='utf-8',
    )
    bad_src = py_pkg / 'py_demo' / 'broken.py'
    bad_src.write_text('def main(:\n', encoding='utf-8')

    before = _snapshot_tree(tmp_path)

    res_py = runner.invoke(app, [
        'node', 'register-preview', str(py_pkg), str(py_src),
        '--name', 'custom_talker', '--workspace', str(tmp_path), '--json',
    ])
    assert res_py.exit_code == 0, res_py.output
    py_plan = json.loads(res_py.output)
    assert py_plan['operation'] == 'register'
    assert py_plan['name'] == 'custom_talker'
    changed_py = {Path(c['path']).name: c['after'] for c in py_plan['changes']}
    assert 'custom_talker = py_demo.talker:main' in changed_py['setup.py']
    assert '<depend>custom_sdk</depend>' in changed_py['package.xml']

    res_cpp = runner.invoke(app, [
        'node', 'register-preview', str(cpp_pkg), str(cpp_src),
        '--workspace', str(tmp_path), '--json',
    ])
    assert res_cpp.exit_code == 0, res_cpp.output
    cpp_plan = json.loads(res_cpp.output)
    assert cpp_plan['name'] == 'listener'
    changed_cpp = {Path(c['path']).name: c['after'] for c in cpp_plan['changes']}
    assert 'add_executable(listener "src/listener.cpp")' in changed_cpp['CMakeLists.txt']
    assert '<depend>custom_sdk</depend>' in changed_cpp['package.xml']

    res_bad = runner.invoke(app, ['node', 'register-preview', str(py_pkg), str(bad_src), '--json'])
    assert res_bad.exit_code == 1
    assert json.loads(res_bad.output)['ok'] is False

    assert _snapshot_tree(tmp_path) == before


def test_doctor_top_level_workspace_and_json_errors(monkeypatch, tmp_path):
    help_res = runner.invoke(app, ['--help'], prog_name='ros-cli')
    assert help_res.exit_code == 0
    for name in ('doctor', 'workspace', 'node', 'ros'):
        assert name in help_res.output

    recorded = []
    profile = Profile('ros2-jazzy-dev', 'jazzy', '24.04', '3.12', 'ros:jazzy-ros-base')

    def fake_diagnose(prof, workspace, template):
        recorded.append((prof.name, workspace))
        return SimpleNamespace(
            profile=profile,
            host_ready=bool(workspace == tmp_path),
            container_ready=False,
            checks=[],
            data=lambda: {
                'profile': prof.data(),
                'host_ready': bool(workspace == tmp_path),
                'container_ready': False,
                'checks': [],
            },
        )

    monkeypatch.setattr(env_commands, 'diagnose', fake_diagnose)

    ok_res = runner.invoke(app, ['doctor', 'ros2-jazzy-dev', '--workspace', str(tmp_path), '--json'])
    assert ok_res.exit_code == 0, ok_res.output
    assert recorded[-1] == ('ros2-jazzy-dev', tmp_path)
    assert json.loads(ok_res.output)['host_ready'] is True

    not_ready = runner.invoke(app, ['doctor', 'ros2-jazzy-dev', '--workspace', str(tmp_path / 'other'), '--json'])
    assert not_ready.exit_code == 1
    payload = json.loads(not_ready.output)
    assert payload['host_ready'] is False
    assert 'checks' in payload

    bad_profile = runner.invoke(app, ['doctor', 'unknown-profile', '--json'])
    assert bad_profile.exit_code == 1
    err = json.loads(bad_profile.output)
    assert err['ok'] is False
    assert '未知环境' in err['error']


def test_ros_status_and_env_isolation(monkeypatch, tmp_path):
    monkeypatch.setenv('ROS_DOMAIN_ID', '9')
    captured = {}

    def fake_context():
        captured['domain'] = os.environ.get('ROS_DOMAIN_ID')
        return {
            'location': '本机', 'system': 'Ubuntu 24.04 LTS',
            'distro': 'jazzy', 'version': '2', 'domain': captured['domain'],
            'rmw': '默认（未显式指定）', 'ros2': '/opt/ros/jazzy/bin/ros2',
        }

    monkeypatch.setattr(inspection, 'local_context', fake_context)
    monkeypatch.setattr(
        inspection, 'ros_snapshot',
        lambda: inspection.RosSnapshot(['/talker'], [('/cmd_vel', 'geometry_msgs/msg/Twist')], [], '12:00:00'),
    )

    ok_res = runner.invoke(app, ['ros', 'status', '--domain', '42', '--json'])
    assert ok_res.exit_code == 0, ok_res.output
    assert captured['domain'] == '42'
    assert os.environ.get('ROS_DOMAIN_ID') == '9'
    ok_data = json.loads(ok_res.output)
    assert ok_data['nodes'] == ['/talker']
    assert ok_data['topics'] == [['/cmd_vel', 'geometry_msgs/msg/Twist']]
    assert ok_data['errors'] == []

    monkeypatch.setattr(
        inspection, 'ros_snapshot',
        lambda: inspection.RosSnapshot([], [('/cmd_vel', 'geometry_msgs/msg/Twist')], ['节点：节点查询超时'], '12:00:01'),
    )
    partial_res = runner.invoke(app, ['ros', 'status', '--json'])
    assert partial_res.exit_code == 1
    partial_data = json.loads(partial_res.output)
    assert partial_data['topics'] == [['/cmd_vel', 'geometry_msgs/msg/Twist']]
    assert partial_data['errors'] == ['节点：节点查询超时']

    load_calls = []

    def fake_load_env(distro, workspace=None, domain=None):
        load_calls.append((distro, workspace, domain))
        os.environ['ROS_DISTRO'] = distro
        if domain is not None:
            os.environ['ROS_DOMAIN_ID'] = str(domain)

    monkeypatch.setattr(bridge, 'load_environment', fake_load_env)
    monkeypatch.setattr(
        inspection, 'ros_snapshot',
        lambda: inspection.RosSnapshot(['/talker'], [], [], '12:00:02'),
    )
    distro_res = runner.invoke(app, [
        'ros', 'status', '--distro', 'jazzy', '--workspace', str(tmp_path), '--domain', '5', '--json',
    ])
    assert distro_res.exit_code == 0, distro_res.output
    assert load_calls == [('jazzy', str(tmp_path), 5)]
    assert os.environ.get('ROS_DOMAIN_ID') == '9'

    def unloaded():
        raise inspection.InspectionError('尚未加载 ROS 2。')

    monkeypatch.setattr(inspection, 'ros_snapshot', unloaded)
    err_res = runner.invoke(app, ['ros', 'status', '--json'])
    assert err_res.exit_code == 1
    assert json.loads(err_res.output)['ok'] is False

    bad_domain = runner.invoke(app, ['ros', 'status', '--domain', '999', '--json'])
    assert bad_domain.exit_code == 1
    assert json.loads(bad_domain.output)['ok'] is False

    ws_no_distro = runner.invoke(app, ['ros', 'status', '--workspace', str(tmp_path), '--json'])
    assert ws_no_distro.exit_code == 1
    assert 'distro' in json.loads(ws_no_distro.output)['error']


def test_ros_detail_json_human_and_errors(monkeypatch):
    monkeypatch.setattr(inspection, 'local_context', lambda: {
        'location': '本机', 'system': 'Ubuntu 24.04 LTS', 'distro': 'jazzy',
        'version': '2', 'domain': '0', 'rmw': '默认（未显式指定）', 'ros2': '/opt/ros/jazzy/bin/ros2',
    })
    monkeypatch.setattr(inspection, 'ros_detail', lambda kind, name: f'{kind}:{name}:OK')

    topic_res = runner.invoke(app, ['ros', 'detail', 'topic', '/cmd_vel', '--json'])
    assert topic_res.exit_code == 0, topic_res.output
    topic_data = json.loads(topic_res.output)
    assert topic_data['kind'] == 'topic'
    assert topic_data['name'] == '/cmd_vel'
    assert topic_data['detail'] == 'topic:/cmd_vel:OK'

    node_res = runner.invoke(app, ['ros', 'detail', 'node', '/talker'])
    assert node_res.exit_code == 0, node_res.output
    assert 'node:/talker:OK' in node_res.output

    def reject(kind, name):
        raise inspection.InspectionError('请选择列表中的节点或话题。')

    monkeypatch.setattr(inspection, 'ros_detail', reject)
    bad_res = runner.invoke(app, ['ros', 'detail', 'service', '/bad', '--json'])
    assert bad_res.exit_code == 1
    assert json.loads(bad_res.output)['ok'] is False


@pytest.mark.parametrize('args', [
    ['workspace', '--help'],
    ['node', '--help'],
    ['ros', '--help'],
])
def test_new_groups_keep_chinese_help(args):
    res = runner.invoke(app, args, prog_name='ros-cli')
    assert res.exit_code == 0, res.output
    assert '用法： ros-cli' in res.output
    assert '命令' in res.output
    assert 'Usage:' not in res.output


def test_new_commands_keep_native_parse_exit_code():
    res = runner.invoke(app, ['workspace', 'packages', '--unknown'], prog_name='ros-cli')
    assert res.exit_code == 2
    assert 'No such option: --unknown' in res.output
