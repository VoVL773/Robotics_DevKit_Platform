"""验证 桌面/Python 协议、模板共享和文件访问边界，不依赖桌面。"""
import json
import subprocess
import sys
import pytest
from rdk_cli import desktop_bridge as bridge, template_store as store


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv('ROBOT_CLI_TEMPLATE_HOME', str(tmp_path / 'templates'))


def test_shared_template_lifecycle_and_preview():
    bridge.dispatch('create_draft', dict(name='desktop-demo', version='0.1.0', maintainer='Team', kind='directory'))
    ref = 'desktop-demo@0.1.0'
    info = bridge.dispatch('template_info', {'reference':ref})
    assert info['record']['status'] == 'draft'
    assert 'README.md' in info['files']
    assert '{{package_name}}' in bridge.dispatch('preview', {'reference':ref,'file':'README.md'})
    bridge.dispatch('publish', {'reference':ref,'reviewer':'Reviewer'})
    assert store.resolve(ref, usable=True)['enabled']
    bridge.dispatch('set_enabled', {'reference':ref,'enabled':False})
    with pytest.raises(store.TemplateError, match='停用'):
        store.resolve(ref, usable=True)


@pytest.mark.parametrize('relative', ['../secret', '/etc/passwd', 'nested/../../secret'])
def test_preview_rejects_escape(tmp_path, relative):
    with pytest.raises(ValueError):
        bridge.read_preview(tmp_path, relative)


def test_preview_rejects_symlink_parent_and_binary(tmp_path):
    root = tmp_path / 'root'; root.mkdir()
    outside = tmp_path / 'outside'; outside.mkdir()
    (outside / 'secret').write_text('private')
    (root / 'link').symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        bridge.read_preview(root, 'link/secret')
    (root / 'blob').write_bytes(b'\0binary')
    assert '二进制' in bridge.read_preview(root, 'blob')


@pytest.mark.parametrize('message', [
    {'action':'inventory','payload':{}}, {'action':'shell','payload':{'command':'whoami'}},
    {'action':'inventory','payload':[]},
])
def test_process_protocol(message):
    result = subprocess.run([sys.executable, '-m', 'rdk_cli.desktop_bridge'], input=json.dumps(message),
                            text=True, capture_output=True, timeout=10)
    response = json.loads(result.stdout)
    assert response['ok'] == (message['action'] == 'inventory' and isinstance(message['payload'],dict))
    assert not result.stderr


def test_ros_selection_is_validated():
    with pytest.raises(ValueError, match='支持'):
        bridge.dispatch('ros_snapshot', {'distro':'jazzy; echo unsafe'})
