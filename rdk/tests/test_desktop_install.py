"""用户级桌面注册：保留已有入口、复制 GTK 源码、启动时指定 Python 后端。"""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('configure_desktop', SCRIPTS / 'configure_desktop.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)
sys.path.remove(str(SCRIPTS))


@pytest.fixture
def setup(tmp_path, monkeypatch):
    home = tmp_path / "家 '含空格'"; home.mkdir()
    monkeypatch.setenv('XDG_DATA_HOME', str(home / '.local/share'))
    venv = tmp_path / 'venv'; (venv / 'bin').mkdir(parents=True)
    (venv / 'bin/python').symlink_to(sys.executable)
    source = tmp_path / 'desktop'
    source.mkdir()
    (source / 'markdown_view.py').write_text('# renderer')
    (source / 'main.py').write_text('import os; print(os.environ["RDK_PYTHON"])\n')
    # 这里只测试注册入口、参数和后端路径传递；真实环境检查由
    # test_desktop_setup.py 覆盖，不能在无桌面的 CI 中尝试授权安装系统库。
    (source / 'setup_support.py').write_text('''import os
import sys
from pathlib import Path

assert sys.argv[1:] == ['--launch']
os.execv('/usr/bin/python3', ['/usr/bin/python3', str(Path(__file__).with_name('main.py'))])
''')
    (source / 'styles.py').write_text((SCRIPTS.parent.parent / 'desktop/styles.py').read_text())
    return venv, home / '.local/bin', home, source


def test_desktop_install_is_repeatable_and_launcher_preserves_python(setup):
    installer.configure(*setup)
    installer.configure(*setup)
    venv, bin_dir, home, _ = setup
    result = subprocess.run([str(bin_dir / 'rdk-desktop')], text=True, capture_output=True, timeout=10,
                            env={**os.environ, 'PYTHONPATH': str(SCRIPTS.parent)})
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(venv / 'bin/python')
    assert (home / '.local/lib/robotics-devkit/main.py').is_file()
    assert (home / '.local/lib/robotics-devkit/runtime.json').is_file()
    assert '--launch' in (bin_dir / 'rdk-desktop').read_text()
    icon = home / '.local/share/icons/robotics-devkit.png'
    assert icon.is_file()
    assert f'Icon={icon}' in (home / '.local/share/applications/robotics-devkit.desktop').read_text()


def test_desktop_install_preserves_unmanaged_menu(setup):
    _, bin_dir, home, _ = setup
    menu = home / '.local/share/applications/robotics-devkit.desktop'
    menu.parent.mkdir(parents=True)
    menu.write_text('[Desktop Entry]\nName=Other\n')
    with pytest.raises(ValueError, match='不覆盖'):
        installer.configure(*setup)
    assert 'Name=Other' in menu.read_text()
    assert not (bin_dir / 'rdk-desktop').exists()


def test_desktop_install_requires_gtk_source(setup):
    _, bin_dir, _, source = setup
    (source / 'main.py').unlink()
    with pytest.raises(ValueError, match='找不到 GTK'):
        installer.configure(*setup)
    assert not bin_dir.exists()


def test_desktop_install_copies_matching_vsix_and_records_location(setup):
    import json
    _, _, home, source = setup
    extension = source.parent / 'vscode-extension'
    artifacts = extension / 'artifacts'
    artifacts.mkdir(parents=True)
    (extension / 'package.json').write_text('{"version": "0.1.5"}')
    payload = b'VSIX fixture'
    (artifacts / 'robotics-devkit-0.1.5.vsix').write_bytes(payload)
    installer.configure(*setup)
    metadata = json.loads((home / '.local/lib/robotics-devkit/runtime.json').read_text())
    assert Path(metadata['vsix']).read_bytes() == payload
    assert metadata['repository'] == str(source.parent)
