"""打包公开后端与模板，不携带仓库私有数据、虚拟环境或机器路径。"""
import importlib.metadata
from pathlib import Path
import shutil

import packaging


extension = Path(__file__).resolve().parents[1]
repository = extension.parent
destination = extension / 'backend'
shutil.rmtree(destination, ignore_errors=True)
ignore = shutil.ignore_patterns('__pycache__', '*.pyc', '*.egg-info', '.DS_Store')
shutil.copytree(repository / 'rdk/rdk_cli', destination / 'rdk_cli', ignore=ignore)
shutil.copytree(repository / 'templates/rdk_templates', destination / 'rdk_templates', ignore=ignore)
# VSIX forbids paths that differ only by case. Preserve both CAD variants under unique names.
model = destination / 'rdk_templates/ros2-bajie-wave-1.0'
for side in ('left', 'right'):
    original = f'gripper_{side}_link.STL'
    alternate = f'gripper_{side}_link_alternate.STL'
    mesh = model / 'meshes' / original
    if mesh.exists():
        mesh.rename(mesh.with_name(alternate))
        for source in (model / 'urdf').rglob('*'):
            if source.is_file():
                text = source.read_text(encoding='utf-8')
                source.write_text(text.replace('/' + original, '/' + alternate), encoding='utf-8')
shutil.copytree(Path(packaging.__file__).parent, destination / 'packaging', ignore=ignore)
distribution = importlib.metadata.distribution('packaging')
for file in distribution.files or []:
    if 'license' in str(file).lower() and distribution.locate_file(file).is_file():
        license_path = destination / 'third-party-licenses' / file.name
        license_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(distribution.locate_file(file), license_path)
license_dir = destination / 'third-party-licenses'
if not license_dir.exists():
    system_license = Path('/usr/share/doc/python3-packaging/copyright')
    if not system_license.is_file():
        raise RuntimeError('Cannot locate packaging license')
    license_dir.mkdir(parents=True)
    shutil.copyfile(system_license, license_dir / 'packaging-copyright')
shutil.copyfile(repository / 'LICENSE', extension / 'LICENSE')
print('Bundled Python backend, public templates, packaging and licenses.')
