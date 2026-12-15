"""无示例模式必须保留工程契约，且所有入口传递同一选项。"""
import ast
import json
import xml.etree.ElementTree as ET

import pytest
from typer.testing import CliRunner

from rdk_cli import template_store as store
from rdk_cli.main import app
from rdk_cli.project_service import ProjectRequest, create_project, prepare_project


@pytest.fixture(autouse=True)
def isolated_store(monkeypatch, tmp_path, directory_template):
    monkeypatch.setenv('ROBOT_CLI_TEMPLATE_HOME', str(tmp_path / 'store'))


@pytest.mark.parametrize('reference', ['ros2-cpp@1.1.0', 'ros2-python@1.1.0'])
def test_all_builtin_skeletons_have_no_dangling_examples(monkeypatch, tmp_path, reference):
    def ros_create(command, **kwargs):
        assert '--node-name' not in command
        root = tmp_path / 'demo'
        root.mkdir()
        (root / 'package.xml').write_text('<package format="3"><name>demo</name></package>')
        (root / 'resource').mkdir()
        (root / 'resource/demo').touch()
        (root / 'setup.cfg').write_text('[develop]\nscript_dir=$base/lib/demo\n')
        (root / 'setup.py').write_text("# ros2 pkg create original\nentry_points = {'console_scripts': []}\n")
        (root / 'CMakeLists.txt').write_text('find_package(ament_cmake REQUIRED)\nament_package()\n')
        (root / 'test').mkdir()
        (root / 'test/test_flake8.py').write_text('# original default test\n')
    monkeypatch.setattr('rdk_cli.project_service.subprocess.run', ros_create)
    plan = prepare_project(ProjectRequest(reference, 'demo', str(tmp_path)), check_host=False)
    root = create_project(plan)
    assert json.loads((root / '.robot-cli.json').read_text())['include_examples'] is False
    for path in root.rglob('*.py'):
        ast.parse(path.read_text())
    assert not any(p.name in {'train.py', 'hello_node.py', 'patrol.py', 'models', 'meshes'} for p in root.rglob('*'))
    assert all('ros2 launch' not in step for step in plan.next_steps())
    if plan.kind.startswith('ros2_'):
        ET.parse(root / 'package.xml')
        if plan.kind == 'ros2_python':
            assert "'console_scripts': []" in (root / 'setup.py').read_text()
        else:
            assert 'add_executable' not in (root / 'CMakeLists.txt').read_text()
        assert (root / 'test/test_flake8.py').read_text() == '# original default test\n'
        assert (root / 'package.xml').read_text() == '<package format="3"><name>demo</name></package>'
        assert not list(root.rglob('.gitkeep'))
        assert not (root / 'launch').exists()
        assert not (root / 'config').exists()
        assert 'node_name' not in plan.record['parameters']


def test_cli_skeleton_smoke_and_ci_do_not_run_missing_examples(tmp_path):
    result = CliRunner().invoke(app, ['project', 'create', 'aaa-demo', '--name', 'blank',
                                     '--output', str(tmp_path), '--no-examples', '--ci', '--smoke-test'])
    assert result.exit_code == 0, result.output
    root = tmp_path / 'blank'
    assert (root / 'src/__init__.py').exists()
    assert not (root / 'src/demo.py').exists()
    workflow = (root / '.github/workflows/smoke.yml').read_text()
    assert 'import src' in workflow
    assert 'src.demo' not in workflow and 'pytest -q' not in workflow
    assert json.loads((root / '.robot-cli.json').read_text())['include_examples'] is False


def test_default_still_generates_examples(tmp_path):
    root = create_project(prepare_project(ProjectRequest('aaa-demo', 'demo', str(tmp_path))))
    assert (root / 'src/demo.py').exists()
    assert json.loads((root / '.robot-cli.json').read_text())['include_examples'] is True


def test_dependency_additions_preserve_native_xml_and_tests(tmp_path):
    from rdk_cli.project_files import add_runtime_dependencies

    original = '''<?xml version="1.0"?>
<?xml-model href="http://download.ros.org/schema/package_format3.xsd" schematypens="http://www.w3.org/2001/XMLSchema"?>
<package format="3">
  <name>demo</name>
  <!-- default description and test configuration stay here -->
  <test_depend>ament_flake8</test_depend>
  <export>
    <build_type>ament_python</build_type>
  </export>
</package>
'''
    manifest = tmp_path / 'package.xml'
    manifest.write_text(original)
    test = tmp_path / 'test/test_flake8.py'
    test.parent.mkdir()
    test.write_text('# original default test\n')
    ros = {'runtime_dependencies': ['rclpy'], 'test_dependency': 'python3-pytest'}
    add_runtime_dependencies(tmp_path, ros)
    updated = manifest.read_text()
    assert updated.replace('  <exec_depend>rclpy</exec_depend>\n'
                           '  <test_depend>python3-pytest</test_depend>\n\n', '') == original
    assert test.read_text() == '# original default test\n'
    add_runtime_dependencies(tmp_path, ros)
    assert manifest.read_text() == updated
