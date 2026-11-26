"""通用目录模板用于验证与 ROS 无关的生成和交互行为，不随产品分发。"""
import pytest

from rdk_cli import template_store as store


@pytest.fixture
def directory_template(monkeypatch, tmp_path):
    monkeypatch.setenv('ROBOT_CLI_TEMPLATE_HOME', str(tmp_path / 'store'))
    root = store.create_draft('aaa-demo', '1.0.0', 'Test Team', 'directory')
    manifest = store.read_json(root / 'template.json')
    manifest['parameters']['maintainer'] = {'type': 'string', 'default': 'Test Team'}
    manifest['generation'] = {
        'skeleton': '.rdp/skeleton',
        'ci': '.rdp/ci.yml', 'skeleton_ci': '.rdp/skeleton-ci.yml',
        'smoke_commands': [['{{python}}', 'src/demo.py']],
        'skeleton_smoke_commands': [['{{python}}', '-c', 'import src']],
    }
    store.save_json(root / 'template.json', manifest)
    for relative, content in {
        'src/demo.py': "print('{{package_name}}')\n",
        '.rdp/ci.yml': 'name: demo\n',
        '.rdp/skeleton/README.md': '# {{package_name}}\n',
        '.rdp/skeleton/src/__init__.py': '',
        '.rdp/skeleton-ci.yml': 'name: skeleton\n# import src\n',
    }.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    store.publish('aaa-demo@1.0.0', 'Reviewer')
    return root
