"""工作台的只读查询：保留 ROS 原始详情，区分空列表与查询失败。"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess


class InspectionError(RuntimeError):
    """可直接展示的查询错误。"""


def query(command, timeout=10):
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError as error:
        raise InspectionError(f'未找到 {command[0]} 命令。') from error
    except subprocess.TimeoutExpired as error:
        raise InspectionError(f'查询超时（{timeout} 秒）：{" ".join(command)}') from error
    except OSError as error:
        raise InspectionError(f'无法执行 {command[0]}：{error}') from error
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise InspectionError(f'查询失败（退出码 {result.returncode}）：{detail or "无错误输出"}')
    return result.stdout.strip()


def local_context():
    try:
        system = platform.freedesktop_os_release().get('PRETTY_NAME', platform.system())
    except OSError:
        system = platform.system()
    return {
        'location': '当前容器' if Path('/.dockerenv').exists() else '本机',
        'system': system,
        'distro': os.environ.get('ROS_DISTRO', ''),
        'version': os.environ.get('ROS_VERSION', ''),
        'domain': os.environ.get('ROS_DOMAIN_ID', '0'),
        'rmw': os.environ.get('RMW_IMPLEMENTATION') or '默认（未显式指定）',
        'ros2': shutil.which('ros2'),
    }


def context_text(context):
    return (f"观察环境：{context['location']} · {context['system']}\n"
            f"ROS 2：{context['distro'] or '未加载'} · Domain ID：{context['domain']} · "
            f"RMW：{context['rmw']}")


def ros_command(*arguments):
    context = local_context()
    if context['version'] != '2' or not context['distro'] or not context['ros2']:
        raise InspectionError('尚未加载 ROS 2。请在软件中选择已安装的发行版，或 source /opt/ros/<发行版>/setup.bash 后重新启动软件。')
    # 短时直接发现，不启动/依赖可能缓存了不同 Domain ID 的 ROS daemon。
    return [context['ros2'], *arguments, '--no-daemon', '--spin-time', '2']


def parse_topics(output):
    topics = []
    for line in output.splitlines():
        match = re.fullmatch(r'(/\S+)\s+\[([^\]]+)\]', line.strip())
        if match:
            topics.append((match[1], match[2]))
    return sorted(set(topics))


@dataclass
class RosSnapshot:
    nodes: list[str]
    topics: list[tuple[str, str]]
    errors: list[str]
    timestamp: str


def ros_snapshot():
    commands = [ros_command('node', 'list'), ros_command('topic', 'list', '-t')]
    results = []
    errors = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(query, command) for command in commands]
        for label, future in zip(('节点', '话题'), futures):
            try:
                results.append(future.result())
            except InspectionError as error:
                results.append('')
                errors.append(f'{label}：{error}')
    nodes = sorted(line.strip() for line in results[0].splitlines() if line.strip().startswith('/'))
    return RosSnapshot(nodes, parse_topics(results[1]), errors, datetime.now().astimezone().strftime('%H:%M:%S'))


ROS_LABELS = {
    'Node name': '节点名称', 'Node namespace': '节点命名空间',
    'Topic type': '消息类型', 'Topic type hash': '消息类型哈希',
    'Type': '类型', 'Publisher count': '发布者数量', 'Subscription count': '订阅者数量',
    'Endpoint type': '端点类型', 'GID': '端点标识（GID）', 'QoS profile': 'QoS 配置',
    'Reliability': '可靠性', 'History (Depth)': '历史记录（深度）', 'Durability': '持久性',
    'Lifespan': '消息寿命', 'Deadline': '截止时间', 'Liveliness': '活跃性',
    'Liveliness lease duration': '活跃性租约时长',
    'Subscribers': '订阅的话题', 'Publishers': '发布的话题',
    'Service Servers': '服务端', 'Service Clients': '服务客户端',
    'Action Servers': '动作服务端', 'Action Clients': '动作客户端',
}


def ros_detail(kind, name):
    if kind not in {'node', 'topic'} or not name.startswith('/') or any(c.isspace() for c in name):
        raise InspectionError('请选择列表中的节点或话题。')
    arguments = [kind, 'info', name]
    if kind == 'topic':
        arguments.append('--verbose')
    output = query(ros_command(*arguments))
    lines = []
    for line in output.splitlines():
        key, separator, value = line.strip().partition(':')
        if separator and key in ROS_LABELS:
            indent = line[:len(line) - len(line.lstrip())]
            line = f'{indent}{ROS_LABELS[key]} ({key}):{value}'
        lines.append(line)
    return '\n'.join(lines) or '未返回详情；目标可能已退出，请刷新列表。'


def container_list():
    """列出当前 Docker context 中全部容器，不推测镜像内的 ROS 版本。"""
    output = query(['docker', 'ps', '-a', '--no-trunc', '--format', '{{json .}}'])
    try:
        return [json.loads(line) for line in output.splitlines() if line.strip()]
    except (ValueError, TypeError) as error:
        raise InspectionError('Docker 容器列表格式无法解析。') from error


def container_detail(identifier):
    if not re.fullmatch(r'[a-f0-9]{12,64}', identifier):
        raise InspectionError('请选择列表中的容器。')
    try:
        data = json.loads(query(['docker', 'inspect', '--type', 'container', identifier]))[0]
        state = data['State']
        lines = [f"名称：{data['Name'].lstrip('/')}", f"ID：{data['Id']}",
                 f"镜像：{data['Config']['Image']}", f"状态：{state['Status']}",
                 f"退出码：{state.get('ExitCode', '未知')}",
                 f"网络模式：{data.get('HostConfig', {}).get('NetworkMode', '未知')}",
                 f"创建时间：{data.get('Created', '未知')}", '挂载：']
        for mount in data.get('Mounts', []):
            access = '读写' if mount.get('RW') else '只读'
            lines.append(f"  {mount.get('Source', '')} → {mount.get('Destination', '')}（{access}）")
        if not data.get('Mounts'):
            lines.append('  无')
        lines.append('端口：')
        ports = data.get('NetworkSettings', {}).get('Ports') or {}
        for port, bindings in ports.items():
            for binding in bindings or [{}]:
                lines.append(f"  {binding.get('HostIp', '')}:{binding.get('HostPort', '未映射')} → {port}")
        if not ports:
            lines.append('  无映射')
        return '\n'.join(lines)
    except (ValueError, KeyError, IndexError, TypeError) as error:
        raise InspectionError('Docker 容器详情格式无法解析，请刷新后重试。') from error
