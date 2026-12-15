"""首次启动诊断、安装权限边界和完成状态回归。"""
import importlib.util
import platform
from pathlib import Path
from unittest.mock import Mock

import pytest

SOURCE = Path(__file__).resolve().parents[2] / 'desktop/setup_support.py'
spec = importlib.util.spec_from_file_location('desktop_setup', SOURCE)
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    monkeypatch.delenv('RDK_PYTHON', raising=False)
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path / 'config'))
    monkeypatch.setenv('XDG_DATA_HOME', str(tmp_path / 'data'))
    monkeypatch.setattr(Path, 'home', lambda: tmp_path)
    directory = tmp_path / 'download/desktop'
    directory.mkdir(parents=True)
    return setup.context(directory / 'main.py')


def test_missing_backend_is_reported_without_attempting_install(ctx, monkeypatch):
    monkeypatch.setattr(setup, 'desktop_runtime', lambda: [])
    report = setup.inspect_environment(ctx)
    assert not next(c for c in report if c['id'] == 'backend')['ok']
    assert any('setup.sh' in command for c in report for command in c['commands'])
    with pytest.raises(ValueError):
        setup.finish_setup(ctx, report)
    assert not setup.completed(ctx)


def test_completion_requires_core_checks_but_not_ros(ctx):
    ctx['backend'].parent.mkdir(parents=True)
    ctx['backend'].touch()
    (ctx['backend'].parent / 'ros-cli').touch()
    checks = [setup.item('cli', 'CLI', True, 'ok'), setup.item('ros', 'ROS', False, '未安装', required=False)]
    setup.finish_setup(ctx, checks)
    assert setup.completed(ctx)
    ctx['backend'] = ctx['backend'].with_name('different-python')
    assert not setup.completed(ctx)


def test_cancelled_system_authorization_stops_before_cli_install(ctx, monkeypatch):
    (ctx['repository'] / 'setup.sh').write_text('# installer')
    missing = [setup.item('gtk', 'GTK', False, 'missing')]
    monkeypatch.setattr(setup, 'desktop_runtime', lambda: missing)
    monkeypatch.setattr(platform, 'freedesktop_os_release', lambda: {'ID': 'ubuntu', 'VERSION_ID': '22.04'})
    calls = []
    def run(args, timeout=15):
        calls.append(args)
        return (True, '') if args[0] == '/usr/bin/python3' else (False, 'Not authorized')
    monkeypatch.setattr(setup, 'run', run)
    with pytest.raises(ValueError, match='Not authorized'):
        setup.install(ctx)
    apt = calls[-1]
    assert apt[:4] == ['/usr/bin/pkexec', '/usr/bin/apt-get', 'install', '--yes']
    assert 'python3-venv' in apt and 'python3-gi' in apt
    assert not any(args[0] == 'bash' for args in calls)
    assert not setup.completed(ctx)


def test_one_click_uses_existing_setup_script_and_preserves_paths(ctx, monkeypatch):
    (ctx['repository'] / 'setup.sh').write_text('# installer')
    monkeypatch.setattr(setup, 'install_system_dependencies', lambda: '系统依赖已就绪')
    runner = Mock(return_value=(True, '安装成功'))
    monkeypatch.setattr(setup, 'run', runner)
    output = setup.install(ctx)
    args = runner.call_args.args[0]
    assert args == ['bash', ctx['repository'] / 'setup.sh', '--desktop', '--venv',
                    ctx['backend'].parent.parent, '--bin-dir', ctx['bin_dir']]
    assert '安装成功' in output
    assert not setup.completed(ctx)  # 用户仍需通过安装后检查，不能仅依赖安装退出码。


def test_ready_system_does_not_request_root(monkeypatch):
    monkeypatch.setattr(setup, 'desktop_runtime', lambda: [setup.item('gtk', 'GTK', True, 'ready')])
    runner = Mock(return_value=(True, ''))
    monkeypatch.setattr(setup, 'run', runner)
    assert '无需管理员授权' in setup.install_system_dependencies()
    assert runner.call_count == 1
    assert runner.call_args.args[0][0] == '/usr/bin/python3'


def test_runtime_is_rechecked_after_system_install(monkeypatch):
    checks = Mock(side_effect=[[setup.item('gtk', 'GTK', False, 'missing')],
                              [setup.item('gtk', 'GTK', True, 'ready')]])
    monkeypatch.setattr(setup, 'desktop_runtime', checks)
    monkeypatch.setattr(setup, 'run', Mock(return_value=(True, 'ok')))
    monkeypatch.setattr(platform, 'freedesktop_os_release', lambda: {'ID': 'ubuntu', 'VERSION_ID': '24.04'})
    assert setup.install_system_dependencies() == 'ok'
    assert checks.call_count == 2


def test_missing_vsix_does_not_block_desktop(ctx):
    assert setup.vsix_path(ctx) is None
    assert '主窗口暂时无法打开' in setup.failure_report(ctx, [setup.item('gtk', 'GTK', False, 'missing')])
