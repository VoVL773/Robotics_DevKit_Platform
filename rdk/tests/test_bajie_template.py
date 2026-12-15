"""八界模型的可迁移生成、动画边界及预览资源访问。"""
import hashlib
import importlib.util
import math
import xml.etree.ElementTree as ET

import pytest

from rdk_cli import desktop_bridge as bridge, template_store as store
from rdk_cli.project_files import render_template


@pytest.fixture
def record(monkeypatch, tmp_path):
    monkeypatch.setenv('ROBOT_CLI_TEMPLATE_HOME', str(tmp_path / 'store'))
    return store.resolve('ros2-bajie-wave', usable=True)


def test_model_generates_with_custom_package_and_binary_meshes(record, tmp_path):
    destination = tmp_path / 'custom_robot'
    values = store.parameters(record, {'package_name': 'custom_robot'})
    render_template(record, destination, values)
    assert not (destination / '.rdp').exists()
    xacro = (destination / 'urdf/bajie_robot.urdf.xacro').read_text()
    assert '$(find custom_robot)' in xacro
    assert 'package://custom_robot/meshes/' in xacro
    assert '$(find bajie_robot)' not in xacro
    for source in (record['path'] / 'meshes').glob('*.STL'):
        assert hashlib.sha256(source.read_bytes()).digest() == hashlib.sha256(
            (destination / 'meshes' / source.name).read_bytes()).digest()


def test_motion_is_continuous_and_within_urdf_limits(record):
    spec = importlib.util.spec_from_file_location('bajie_motion', record['path'] / '{{package_name}}/motion.py')
    motion = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(motion)
    joints = motion.movable_joints((record['path'] / 'urdf/bajie_robot.urdf').read_text())
    assert 'arm_finger_joint2' not in joints
    previous = None
    for index in range(600):
        pose = motion.wave_positions(index / 30, joints)
        assert all(math.isfinite(value) and joints[name][0] <= value <= joints[name][1]
                   for name, value in pose.items())
        if previous:
            assert max(abs(pose[name] - previous[name]) for name in joints) < 0.1
        previous = pose
    assert motion.wave_positions(0, joints) != motion.wave_positions(1, joints)
    with pytest.raises(ValueError):
        motion.wave_positions(0, joints, period=0)


def test_runtime_tf_pdf_and_model_preview_are_bundled(record):
    info = bridge.dispatch('template_info', {'reference': record['name']})
    from pathlib import Path
    assert set(info['previews']) == {'model', 'tf_tree', 'tf_pdf'}
    assert Path(info['previews']['model']).read_bytes().startswith(b'GIF89a')
    assert Path(info['previews']['tf_tree']).read_bytes().startswith(b'\x89PNG')
    assert Path(info['previews']['tf_pdf']).read_bytes().startswith(b'%PDF-')
    tree = (record['path'] / '.rdp/previews/frames.gv').read_text()
    links = [link.get('name') for link in ET.parse(record['path'] / 'urdf/bajie_robot.urdf').getroot().findall('link')]
    assert all('"' + link + '"' in tree for link in links)


@pytest.mark.parametrize('key,value', [('model', '../model.png'), ('tf_pdf', '/tmp/tree.pdf'),
                                      ('model', 'script.py'), ('unknown', 'image.png')])
def test_preview_manifest_rejects_invalid_paths(record, key, value):
    with pytest.raises(store.TemplateError):
        store.validate_manifest({**record, 'preview_assets': {key: value}})


def test_preview_assets_reject_symlink_and_oversized_file(tmp_path):
    (tmp_path / 'outside.png').write_bytes(b'not an image')
    root = tmp_path / 'root'
    root.mkdir()
    (root / 'image.png').symlink_to(tmp_path / 'outside.png')
    record = {'path': root, 'preview_assets': {'model': 'image.png'}}
    with pytest.raises(store.TemplateError):
        bridge.preview_assets(record)
    (root / 'image.png').unlink()
    with (root / 'image.png').open('wb') as handle:
        handle.truncate(16 * 1024 * 1024 + 1)
    with pytest.raises(ValueError, match='16 MiB'):
        bridge.preview_assets(record)
