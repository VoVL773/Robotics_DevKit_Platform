import ast
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from rdk_cli import vscode_bridge as bridge


def package(tmp_path, kind='ament_python', name='demo'):
    root = tmp_path / 'src' / name
    root.mkdir(parents=True)
    (root / 'package.xml').write_text(f'<package format="3"><name>{name}</name><version>0.0.0</version><description>demo</description><maintainer email="a@b.com">a</maintainer><license>Apache-2.0</license><export><build_type>{kind}</build_type></export></package>')
    if kind == 'ament_python':
        (root / name).mkdir()
        (root / name / '__init__.py').touch()
        (root / 'setup.py').write_text("from setuptools import setup\n# Keep this comment\nsetup(name='demo', entry_points={'console_scripts': [\n    # Entries here\n]})\n")
    else:
        (root / 'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.8)\nproject(demo)\nfind_package(ament_cmake REQUIRED)\n\nif(BUILD_TESTING)\nendif()\nament_package()\n')
    return root


@pytest.mark.parametrize('entries', ["[]", "['old = demo.old:main']", "[\n    'old = demo.old:main' # 保留中文注释\n]", "[\n    # 空列表注释\n]"])
def test_register_preserves_setup(entries):
    original = f"# 中文头部\nsetup(name='demo', entry_points={{'console_scripts': {entries}}})\n"
    updated = bridge.register_python(original, 'demo', 'new_node')
    tree = ast.parse(updated)
    assert '中文头部' in updated
    assert 'demo.new_node:main' in updated
    scripts = next(n.value for n in ast.walk(tree) if isinstance(n, ast.keyword) and n.arg == 'entry_points')
    assert ast.literal_eval(scripts)['console_scripts'][-1] == 'new_node = demo.new_node:main'
    if '保留中文注释' in original:
        assert '保留中文注释' in updated


@pytest.mark.parametrize('kind,source,config,dependency', [('ament_python', 'demo/new_node.py', 'setup.py', 'rclpy'), ('ament_cmake', 'src/new_node.cpp', 'CMakeLists.txt', 'rclcpp')])
def test_plan_only_and_applied_collision(tmp_path, kind, source, config, dependency):
    root = package(tmp_path, kind)
    original = {str(f): f.read_bytes() for f in root.rglob('*') if f.is_file()}
    plan = bridge.plan_node(root, 'new_node')
    assert original == {str(f): f.read_bytes() for f in root.rglob('*') if f.is_file()}
    changes = {Path(c['path']).relative_to(root).as_posix(): c for c in plan['changes']}
    assert changes[source]['before'] is None
    assert dependency in changes['package.xml']['after']
    assert 'new_node' in changes[config]['after']
    for change in plan['changes']:
        target = Path(change['path']); target.parent.mkdir(parents=True, exist_ok=True); target.write_text(change['after'])
    with pytest.raises(ValueError):
        bridge.plan_node(root, 'new_node')


def test_discovery_excludes_artifacts_and_templates(tmp_path):
    root = package(tmp_path)
    for dirname in ['build', 'install', 'templates', 'ignored']:
        directory = tmp_path / dirname
        directory.mkdir()
        (directory / 'package.xml').write_bytes((root / 'package.xml').read_bytes())
        if dirname == 'templates': (directory / 'template.json').write_text('{}')
        if dirname == 'ignored': (directory / 'COLCON_IGNORE').touch()
    assert [p['path'] for p in bridge.packages(tmp_path)] == [str(root)]
    assert bridge.workspace_root(tmp_path / 'src') == tmp_path


def test_rejects_dynamic_entry_and_invalid_name(tmp_path):
    with pytest.raises(ValueError): bridge.register_python("setup(entry_points={'console_scripts': entries})", 'demo', 'node')
    root = package(tmp_path)
    for name in ['../escape', 'class', 'while', 'bad-node', 'Upper']:
        with pytest.raises(ValueError): bridge.plan_node(root, name)


def test_json_protocol():
    result = subprocess.run([sys.executable, '-m', 'rdk_cli.vscode_bridge'], input=json.dumps({'action': 'inventory'}), text=True, capture_output=True, check=True)
    data = json.loads(result.stdout)
    assert data['ok']
    assert any(t['name'] == 'ros2-python' for t in data['result'])


NODE_CODE = '''import rclpy as ros
from rclpy.node import Node as Base
from chassisstate_interface.msg import ChassisState
from std_msgs.msg import String
import json
import numpy

class StatePublisher(Base):
    pass

def main(args=None):
    ros.init(args=args)
    node = StatePublisher('publisher')
    ros.spin(node)
'''


def test_register_existing_preserves_source_and_repairs_dependencies(tmp_path):
    root = package(tmp_path)
    source = root / 'demo' / 'publisher.py'
    source.write_text(NODE_CODE)
    original = {str(p): p.read_bytes() for p in root.rglob('*') if p.is_file()}
    plan = bridge.plan_registration(root, source)
    assert original == {str(p): p.read_bytes() for p in root.rglob('*') if p.is_file()}
    assert {Path(c['path']).name for c in plan['changes']} == {'setup.py', 'package.xml'}
    assert plan['guards'] == [{'path': str(source), 'before': NODE_CODE}]
    assert any('numpy' in note for note in plan['notes'])
    for change in plan['changes']:
        Path(change['path']).write_text(change['after'])
    setup = (root / 'setup.py').read_text()
    manifest = (root / 'package.xml').read_text()
    assert 'publisher = demo.publisher:main' in setup
    assert '# Keep this comment' in setup
    for dependency in ('rclpy', 'chassisstate_interface', 'std_msgs'):
        assert f'<depend>{dependency}</depend>' in manifest
    assert '<depend>numpy</depend>' not in manifest
    assert source.read_text() == NODE_CODE
    assert not bridge.plan_registration(root, source)['changes']
    # Entry is already registered, but removed dependencies must still be repaired.
    (root / 'package.xml').write_text(manifest.replace('  <depend>std_msgs</depend>\n', ''))
    repair = bridge.plan_registration(root, source)
    assert [Path(c['path']).name for c in repair['changes']] == ['package.xml']


@pytest.mark.parametrize('code,error', [
    ('def main():\n    print("ordinary script")\n', '未检测到'),
    ('from rclpy.node import Node\nclass Demo(Node): pass\n', '缺少顶层 main'),
    ('from rclpy.node import Node\nclass Demo(Node): pass\ndef main(required): pass\n', '必填参数'),
    ('from rclpy.node import Node\nclass Demo(Node): pass\ndef main(*, required): pass\n', '必填参数'),
])
def test_registration_detects_invalid_nodes(tmp_path, code, error):
    root = package(tmp_path)
    source = root / 'demo' / 'publisher.py'
    source.write_text(code)
    with pytest.raises(ValueError, match=error):
        bridge.plan_registration(root, source)


def test_candidates_nested_module_and_symlink_escape(tmp_path):
    root = package(tmp_path)
    nested = root / 'demo' / 'nodes'
    nested.mkdir()
    (nested / '__init__.py').touch()
    source = nested / 'publisher.py'
    source.write_text(NODE_CODE)
    ordinary = root / 'demo' / 'helper.py'
    ordinary.write_text('print("must not be executed")\n')
    outside = tmp_path / 'external.py'
    outside.write_text(NODE_CODE)
    (root / 'demo' / 'escape.py').symlink_to(outside)
    candidates = bridge.python_candidates(root)
    assert next(c for c in candidates if c['path'] == str(source))['valid']
    assert not next(c for c in candidates if c['path'] == str(ordinary))['valid']
    assert not next(c for c in candidates if c['path'].endswith('escape.py'))['valid']
    plan = bridge.plan_registration(root, source)
    assert any('publisher = demo.nodes.publisher:main' in c['after'] for c in plan['changes'])
    with pytest.raises(ValueError):
        bridge.plan_registration(root, outside)


def test_create_node_call_detection_and_conflicting_entry(tmp_path):
    root = package(tmp_path)
    source = root / 'demo' / 'publisher.py'
    source.write_text('import rclpy as ros\ndef main():\n    ros.init()\n    ros.spin(ros.create_node("publisher"))\n')
    assert bridge.analyze_python(root, source)['dependencies'] == ['rclpy']
    (root / 'setup.py').write_text("setup(entry_points={'console_scripts': ['publisher = demo.other:main']})")
    with pytest.raises(ValueError, match='其他文件'):
        bridge.plan_registration(root, source)


CPP_NODE = '''#include <memory>
#include "rclcpp/rclcpp.hpp"
#include "chassisstate_interface/msg/chassis_state.hpp"
#include "std_msgs/msg/string.hpp"
class StatePublisher : public rclcpp::Node {
 public:
  StatePublisher() : Node("publisher") {}
};
int main(int argc, char ** argv) {
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<StatePublisher>());
  rclcpp::shutdown();
  return 0;
}
'''


def test_cpp_registration_candidates_dependencies_and_repeat(tmp_path):
    root = package(tmp_path, 'ament_cmake')
    (root / 'src').mkdir()
    source = root / 'src' / 'publisher.cpp'
    source.write_text(CPP_NODE)
    (root / 'src' / 'helper.cpp').write_text('int helper() { return 1; }\n')
    original = {str(p): p.read_bytes() for p in root.rglob('*') if p.is_file()}
    plan = bridge.plan_registration(root, source)
    assert original == {str(p): p.read_bytes() for p in root.rglob('*') if p.is_file()}
    assert {Path(c['path']).name for c in plan['changes']} == {'CMakeLists.txt', 'package.xml'}
    for change in plan['changes']:
        Path(change['path']).write_text(change['after'])
    cmake = (root / 'CMakeLists.txt').read_text()
    assert 'add_executable(publisher "src/publisher.cpp")' in cmake
    assert 'install(TARGETS publisher DESTINATION lib/${PROJECT_NAME})' in cmake
    for dep in ('rclcpp', 'std_msgs', 'chassisstate_interface'):
        assert f'find_package({dep} REQUIRED)' in cmake
        assert f'<depend>{dep}</depend>' in (root / 'package.xml').read_text()
    assert source.read_text() == CPP_NODE
    assert not bridge.plan_registration(root, source)['changes']
    candidates = bridge.dispatch('node_candidates', {'package_path': str(root)})
    assert next(c for c in candidates if c['path'] == str(source))['valid']
    assert not next(c for c in candidates if c['path'].endswith('helper.cpp'))['valid']


def test_cpp_node_in_local_header_and_conflicting_target(tmp_path):
    root = package(tmp_path, 'ament_cmake')
    (root / 'src').mkdir()
    include = root / 'include' / 'demo'
    include.mkdir(parents=True)
    header = include / 'node.hpp'
    header.write_text('#include "rclcpp/rclcpp.hpp"\nclass Demo : public rclcpp::Node {};\n')
    source = root / 'src' / 'publisher.cpp'
    source.write_text('#include "demo/node.hpp"\nint main() { return 0; }\n')
    plan = bridge.plan_registration(root, source)
    assert {g['path'] for g in plan['guards']} == {str(source), str(header)}
    cmake = root / 'CMakeLists.txt'
    cmake.write_text(cmake.read_text().replace('ament_package()', 'add_executable(publisher src/other.cpp)\nament_package()'))
    with pytest.raises(ValueError, match='其他源码'):
        bridge.plan_registration(root, source)


@pytest.mark.parametrize('code,error', [
    ('// rclcpp::Node\nint main() { return 0; }', '未检测到'),
    ('int main() { const char * x = "rclcpp::Node"; return 0; }', '未检测到'),
    ('#include "rclcpp/rclcpp.hpp"\nclass Demo : public rclcpp::Node {};', '缺少 int main'),
])
def test_cpp_rejects_helpers_and_comments(tmp_path, code, error):
    root = package(tmp_path, 'ament_cmake')
    (root / 'src').mkdir()
    source = root / 'src' / 'publisher.cpp'
    source.write_text(code)
    with pytest.raises(ValueError, match=error):
        bridge.plan_registration(root, source)


def test_cpp_existing_target_repairs_links_and_install(tmp_path):
    root = package(tmp_path, 'ament_cmake')
    (root / 'src').mkdir()
    source = root / 'src' / 'publisher.cpp'
    source.write_text(CPP_NODE)
    cmake = root / 'CMakeLists.txt'
    cmake.write_text(cmake.read_text().replace('ament_package()', 'add_executable(publisher src/publisher.cpp)\ninstall(TARGETS publisher DESTINATION bin)\nament_package()'))
    plan = bridge.plan_registration(root, source)
    after = next(c['after'] for c in plan['changes'] if c['path'] == str(cmake))
    assert after.count('add_executable(publisher') == 1
    assert 'ament_target_dependencies(publisher chassisstate_interface rclcpp std_msgs)' in after
    assert 'install(TARGETS publisher DESTINATION lib/${PROJECT_NAME})' in after
    assert after.index('ament_target_dependencies(publisher') > after.index('add_executable(publisher')
