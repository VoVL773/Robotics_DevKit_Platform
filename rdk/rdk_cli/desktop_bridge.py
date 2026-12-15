"""桌面软件的 JSON 后端入口；只开放固定业务操作，与 CLI 共用模板库。"""
from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
import sys

from rdk_cli import inspection, template_store as store
from rdk_cli.project_files import template_path


def preview_assets(record):
    assets = {}
    for key, relative in record.get('preview_assets', {}).items():
        path = template_path(record, relative)
        if not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
            raise ValueError('预览资源必须是 16 MiB 以内的普通文件。')
        assets[key] = str(path)
    return assets


def read_preview(root, relative):
    root = root.resolve()
    path = root / relative
    if Path(relative).is_absolute() or '..' in Path(relative).parts or path.is_symlink() or not path.resolve().is_relative_to(root):
        raise ValueError('请选择模板目录内的普通文件。')
    with path.open('rb') as source:
        data = source.read(512 * 1024 + 1)
    if len(data) > 512 * 1024:
        return '文件超过 512 KiB，请打开模板目录查看。'
    if b'\0' in data:
        return '二进制文件，请打开模板目录查看。'
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        return '非 UTF-8 文本，请打开模板目录查看。'


def load_ros(distro):
    if not distro:
        return
    if distro not in {'humble', 'jazzy'}:
        raise ValueError('仅支持 Humble / Jazzy。')
    setup = Path('/opt/ros') / distro / 'setup.bash'
    if not setup.is_file():
        raise ValueError(f'本机未安装 ROS 2 {distro}。')
    result = subprocess.run(['bash', '--noprofile', '--norc', '-c',
        'source "$1" >/dev/null && env -0', 'rdk-ros', str(setup)],
        capture_output=True, timeout=15, check=True)
    for entry in result.stdout.split(b'\0'):
        key, separator, value = entry.partition(b'=')
        if separator:
            os.environ[os.fsdecode(key)] = os.fsdecode(value)


def dispatch(action, payload):
    if not isinstance(payload, dict):
        raise ValueError('操作参数必须是对象。')
    if action == 'inventory':
        return store.inventory()
    if action == 'template_info':
        record = store.resolve(payload['reference'])
        root = record['path']
        files = []
        for path in sorted(root.rglob('*')):
            if any(part in {'.git', '__pycache__'} for part in path.relative_to(root).parts):
                continue
            if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root.resolve()):
                files.append(str(path.relative_to(root)))
            if len(files) >= 2000:
                break
        return {'record': record, 'files': files, 'previews': preview_assets(record),
                'readme': read_preview(root, 'README.md') if (root / 'README.md').is_file() else '暂无 README.md'}
    if action == 'preview':
        return read_preview(store.resolve(payload['reference'])['path'], payload['file'])
    if action == 'open_preview_pdf':
        assets = preview_assets(store.resolve(payload['reference']))
        path = assets.get('tf_pdf')
        if path is None:
            raise ValueError('此模板没有 TF 树 PDF。')
        subprocess.Popen(['xdg-open', path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return path
    if action == 'create_draft':
        return store.create_draft(payload['name'], payload['version'], payload['maintainer'], payload['kind'])
    if action == 'import_template':
        return store.import_template(payload['source'], payload.get('ref') or None,
                                     payload.get('subdir') or '.', payload.get('registry') or None)
    if action == 'publish':
        return store.publish(payload['reference'], payload['reviewer'])
    if action == 'set_enabled':
        if type(payload['enabled']) is not bool:
            raise ValueError('启用状态必须是布尔值。')
        return store.set_enabled(payload['reference'], payload['enabled'])
    if action == 'open_template':
        path = store.resolve(payload['reference'])['path']
        subprocess.Popen(['xdg-open', str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return str(path)
    if action in {'context', 'ros_snapshot', 'ros_detail'}:
        load_ros(payload.get('distro'))
        if action == 'context':
            return {**inspection.local_context(), 'available_distros': [d for d in ('humble', 'jazzy')
                if (Path('/opt/ros') / d / 'setup.bash').is_file()]}
        if action == 'ros_snapshot':
            return asdict(inspection.ros_snapshot())
        return inspection.ros_detail(payload['kind'], payload['name'])
    if action == 'container_list':
        return inspection.container_list()
    if action == 'container_detail':
        return inspection.container_detail(payload['identifier'])
    raise ValueError('不支持的操作。')


def main():
    try:
        request = json.loads(sys.stdin.buffer.read(1024 * 1024))
        result = dispatch(request['action'], request.get('payload', {}))
        response = {'ok': True, 'result': result}
    except Exception as error:
        response = {'ok': False, 'error': str(error)}
    print(json.dumps(response, ensure_ascii=False, default=str))


if __name__ == '__main__':
    main()
