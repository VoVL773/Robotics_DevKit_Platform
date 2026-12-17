"""面向 AI 客户端的轻量级标准库 stdio MCP Server（JSON-RPC 2.0）。"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any, Callable
import xml.etree.ElementTree as ET

from rdk_cli import inspection, template_store as store, vscode_bridge as bridge
from rdk_cli.environment import EnvironmentCheckError
from rdk_cli.environments.doctor import diagnose
from rdk_cli.environments.profiles import EnvironmentError as EnvProfileError, get_profile
from rdk_cli.project_service import ProjectRequest, create_project, prepare_project
from rdk_cli.version import cli_version

SERVER_NAME = 'rdk-mcp'
SUPPORTED_PROTOCOL_VERSIONS = ('2025-03-26', '2024-11-05')
DEFAULT_PROTOCOL_VERSION = '2024-11-05'
SERVER_INSTRUCTIONS = (
    'RDK（Robotics DevKit Platform）只读优先 MCP 工具集。'
    '创建项目前建议先调用 rdk_list_templates / rdk_get_template_info 与 rdk_plan_project 预检；'
    '节点注册默认仅使用 rdk_preview_node_registration 返回改动预览；'
    'ROS 状态与环境体检工具均为只读诊断。'
)


class ProtocolError(Exception):
    """JSON-RPC 2.0 帧解析或报文错误。"""

    def __init__(self, code: int, message: str, request_id: Any = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.request_id = request_id


@dataclass(frozen=True)
class ToolSpec:
    """单个 MCP 工具的定义与处理函数。"""

    name: str
    description: str
    input_schema: dict[str, Any]
    annotations: dict[str, bool]
    handler: Callable[[dict[str, Any]], 'ToolOutcome']

    def descriptor(self) -> dict[str, Any]:
        return {
            'name': self.name,
            'description': self.description,
            'inputSchema': self.input_schema,
            'annotations': self.annotations,
        }


@dataclass(frozen=True)
class ToolOutcome:
    """MCP 工具调用结果封装。"""

    text: str
    structured: dict[str, Any] | None = None
    is_error: bool = False

    def payload(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            'content': [{'type': 'text', 'text': self.text}],
            'isError': self.is_error,
        }
        if self.structured is not None:
            result['structuredContent'] = self.structured
        return result


def _json_ready(value: Any) -> Any:
    """将 Path 等对象递归转换为标准 JSON 类型。"""
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_ready(item) for item in value]
    return value


def _json_text(data: Any) -> str:
    return json.dumps(_json_ready(data), ensure_ascii=False, indent=2)


def _require_str(arguments: dict[str, Any], key: str, *, allow_empty: bool = False) -> str:
    value = arguments.get(key)
    if not isinstance(value, str):
        raise ValueError(f'参数 {key} 必须为字符串。')
    if not allow_empty and not value.strip():
        raise ValueError(f'参数 {key} 不能为空。')
    return value


def _optional_str(arguments: dict[str, Any], key: str) -> str | None:
    value = arguments.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f'参数 {key} 必须为字符串。')
    return value if value.strip() else None


def _optional_bool(arguments: dict[str, Any], key: str, default: bool) -> bool:
    if key not in arguments or arguments[key] is None:
        return default
    value = arguments[key]
    if type(value) is not bool:
        raise ValueError(f'参数 {key} 必须为布尔值。')
    return value


def _optional_domain(arguments: dict[str, Any]) -> int | None:
    if 'domain' not in arguments or arguments['domain'] is None:
        return None
    domain = arguments['domain']
    if type(domain) is not int or not 0 <= domain <= 232:
        raise ValueError('ROS Domain ID 必须是 0～232 的整数。')
    return domain


def _normalize_parameters(raw: Any) -> dict[str, str]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError('参数 parameters 必须为键值对对象。')
    normalized: dict[str, str] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not key.strip():
            raise ValueError('参数 parameters 的键必须为非空字符串。')
        if key == 'package_name':
            raise ValueError('package_name 应通过 name 参数传入，不能重复放入 parameters。')
        if isinstance(value, (dict, list)) or value is None:
            raise ValueError(f'模板参数 {key} 必须为标量值。')
        normalized[key] = str(value)
    return normalized


def _output_format(arguments: dict[str, Any]) -> str:
    fmt = arguments.get('output_format', 'markdown')
    if fmt not in {'markdown', 'json'}:
        raise ValueError('参数 output_format 仅支持 markdown 或 json。')
    return fmt


@contextmanager
def _ros_env(distro: str | None, workspace: str | None, domain: int | None):
    """在单次调用期间按需加载 ROS 环境并在结束后恢复 os.environ。"""
    if distro is None and workspace is not None:
        raise ValueError('指定 workspace 加载 overlay 时请同时提供 distro。')
    if domain is not None and (type(domain) is not int or not 0 <= domain <= 232):
        raise ValueError('ROS Domain ID 必须是 0～232 的整数。')
    if distro is None and domain is None:
        yield
        return
    previous_env = os.environ.copy()
    try:
        if distro is not None:
            bridge.load_environment(distro, workspace, domain)
        elif domain is not None:
            os.environ['ROS_DOMAIN_ID'] = str(domain)
        yield
    finally:
        os.environ.clear()
        os.environ.update(previous_env)


def _known_packages(workspace: str | None) -> list[str]:
    if not workspace:
        return []
    return [item['name'] for item in bridge.packages(workspace) if item.get('name')]


def _format_doctor_markdown(report_data: dict[str, Any]) -> str:
    profile = report_data['profile']
    lines = [
        f"## RDK 环境体检 · {profile['name']}",
        '',
        f"- **宿主机开发就绪**：{'是' if report_data['host_ready'] else '否'}",
        f"- **容器路线就绪**：{'是（仍需构建或验证镜像）' if report_data['container_ready'] else '否'}",
        f"- **目标基线**：Ubuntu {profile['ubuntu']} / ROS 2 {profile['ros']} / Python {profile['python']}",
        '',
        '| 检查项 | 作用域 | 状态 | 详情 / 修复建议 |',
        '| --- | --- | --- | --- |',
    ]
    for check in report_data['checks']:
        detail = str(check['detail']).replace('\n', ' ')
        fix = str(check.get('fix') or '').replace('\n', ' ')
        combined = f'{detail}（建议：{fix}）' if fix else detail
        lines.append(f"| {check['name']} | {check['scope']} | {check['status']} | {combined} |")
    return '\n'.join(lines)


def _format_ros_status_markdown(
    context: dict[str, Any],
    snapshot: inspection.RosSnapshot,
    containers: list[dict[str, Any]] | None = None,
    container_error: str | None = None,
) -> str:
    lines = [
        f"## ROS 2 运行状态摘要（{snapshot.timestamp}）",
        '',
        f"- **观察环境**：{context['location']} · {context['system']}",
        f"- **ROS 2**：{context['distro'] or '未加载'} · **Domain ID**：{context['domain']} · **RMW**：{context['rmw']}",
        '',
        f"### 活跃节点（{len(snapshot.nodes)}）",
    ]
    if snapshot.nodes:
        lines.extend(f'- `{node}`' for node in snapshot.nodes)
    else:
        lines.append('- 无活跃节点')
    lines.extend(['', f"### 活跃话题（{len(snapshot.topics)}）"])
    if snapshot.topics:
        lines.extend(f'- `{topic}` (`{msg_type}`)' for topic, msg_type in snapshot.topics)
    else:
        lines.append('- 无活跃话题')
    if snapshot.errors:
        lines.extend(['', '### 采集告警 / 错误'])
        lines.extend(f'- {item}' for item in snapshot.errors)
    if containers is not None:
        lines.extend(['', f"### Docker 容器（{len(containers)}）"])
        if containers:
            for item in containers:
                name = item.get('Names') or item.get('ID', '')[:12]
                image = item.get('Image', '未知镜像')
                status = item.get('Status', item.get('State', '未知状态'))
                lines.append(f'- `{name}` · {image} · {status}')
        else:
            lines.append('- 当前 Docker context 无容器')
    elif container_error:
        lines.extend(['', '### Docker 容器检查', f'- {container_error}'])
    return '\n'.join(lines)


def _format_ros_detail_markdown(
    kind: str,
    name: str,
    context: dict[str, Any],
    detail_text: str,
) -> str:
    label = '节点' if kind == 'node' else '话题'
    lines = [
        f'## ROS 2 {label}详情 · `{name}`',
        '',
        f"- **观察环境**：{context['location']} · ROS 2 {context['distro'] or '未加载'} · Domain ID {context['domain']}",
        '',
        '```text',
        detail_text,
        '```',
    ]
    return '\n'.join(lines)


def _tool_list_templates(arguments: dict[str, Any]) -> ToolOutcome:
    include_all = _optional_bool(arguments, 'include_all', False)
    records = store.inventory()
    if not include_all:
        records = [item for item in records if item['status'] == 'published' and item['enabled']]
    data = _json_ready({
        'count': len(records),
        'include_all': include_all,
        'templates': records,
    })
    return ToolOutcome(text=_json_text(data), structured=data)


def _tool_get_template_info(arguments: dict[str, Any]) -> ToolOutcome:
    reference = _require_str(arguments, 'reference')
    usable_only = _optional_bool(arguments, 'usable_only', False)
    record = _json_ready(store.resolve(reference, usable=usable_only))
    return ToolOutcome(text=_json_text(record), structured=record)


def _build_project_request(arguments: dict[str, Any], *, default_check_host: bool, allow_smoke: bool) -> tuple[ProjectRequest, dict[str, Any]]:
    template = _require_str(arguments, 'template')
    name = _require_str(arguments, 'name')
    output = _optional_str(arguments, 'output') or '.'
    parameters = _normalize_parameters(arguments.get('parameters'))
    git = _optional_bool(arguments, 'git', False)
    ci = _optional_bool(arguments, 'ci', False)
    smoke_test = _optional_bool(arguments, 'smoke_test', False) if allow_smoke else False
    include_examples = _optional_bool(arguments, 'include_examples', True)
    check_host = _optional_bool(arguments, 'check_host', default_check_host)
    distro = _optional_str(arguments, 'distro')
    workspace = _optional_str(arguments, 'workspace')
    domain = _optional_domain(arguments)
    request = ProjectRequest(
        template=template,
        name=name,
        output=output,
        parameters=parameters,
        initialize_git=git,
        ci=ci,
        smoke_test=smoke_test,
        include_examples=include_examples,
    )
    env_opts = {'check_host': check_host, 'distro': distro, 'workspace': workspace, 'domain': domain}
    return request, env_opts


def _tool_plan_project(arguments: dict[str, Any]) -> ToolOutcome:
    request, env_opts = _build_project_request(arguments, default_check_host=False, allow_smoke=True)
    with _ros_env(env_opts['distro'], env_opts['workspace'], env_opts['domain']):
        plan = prepare_project(request, check_host=env_opts['check_host'])
    data = _json_ready({
        'reference': plan.reference,
        'kind': plan.kind,
        'name': plan.request.name,
        'output_path': plan.output_path,
        'project_path': plan.project_path,
        'workspace': plan.workspace,
        'parameters': plan.values,
        'include_examples': plan.request.include_examples,
        'git': plan.request.initialize_git,
        'ci': plan.request.ci,
        'smoke_test': plan.request.smoke_test,
        'check_host': env_opts['check_host'],
        'next_steps': plan.next_steps(),
    })
    return ToolOutcome(text=_json_text(data), structured=data)


def _tool_create_project(arguments: dict[str, Any]) -> ToolOutcome:
    request, env_opts = _build_project_request(arguments, default_check_host=True, allow_smoke=False)
    with _ros_env(env_opts['distro'], env_opts['workspace'], env_opts['domain']):
        plan = prepare_project(request, check_host=env_opts['check_host'])
        project_path = create_project(plan)
    data = _json_ready({
        'reference': plan.reference,
        'kind': plan.kind,
        'path': project_path,
        'workspace': plan.workspace,
        'parameters': plan.values,
        'include_examples': plan.request.include_examples,
        'next_steps': plan.next_steps(),
    })
    return ToolOutcome(text=_json_text(data), structured=data)


def _tool_scan_workspace(arguments: dict[str, Any]) -> ToolOutcome:
    workspace = _optional_str(arguments, 'workspace') or '.'
    data = _json_ready(bridge.dispatch('workspace', {'workspace': workspace}))
    return ToolOutcome(text=_json_text(data), structured=data)


def _tool_node_candidates(arguments: dict[str, Any]) -> ToolOutcome:
    package_path = str(Path(_require_str(arguments, 'package_path')).expanduser().resolve())
    workspace = _optional_str(arguments, 'workspace')
    info = bridge.package_info(Path(package_path))
    known = _known_packages(workspace)
    candidates = bridge.dispatch('node_candidates', {'package_path': package_path, 'known_packages': known})
    data = _json_ready({'package': info, 'candidates': candidates})
    return ToolOutcome(text=_json_text(data), structured=data)


def _tool_preview_node_registration(arguments: dict[str, Any]) -> ToolOutcome:
    package_path = str(Path(_require_str(arguments, 'package_path')).expanduser().resolve())
    mode = arguments.get('mode', 'register')
    if mode not in {'register', 'create'}:
        raise ValueError('参数 mode 仅支持 register 或 create。')
    name = _optional_str(arguments, 'name')
    if mode == 'create':
        if not name:
            raise ValueError('mode 为 create 时必须提供节点名称 name。')
        data = _json_ready(bridge.plan_node(package_path, name))
        return ToolOutcome(text=_json_text(data), structured=data)
    source_raw = _optional_str(arguments, 'source_path')
    if not source_raw:
        raise ValueError('mode 为 register 时必须提供节点源文件路径 source_path。')
    source_path = str(Path(source_raw).expanduser().resolve())
    workspace = _optional_str(arguments, 'workspace')
    data = _json_ready(bridge.plan_registration(package_path, source_path, name, _known_packages(workspace)))
    return ToolOutcome(text=_json_text(data), structured=data)


def _tool_env_doctor(arguments: dict[str, Any]) -> ToolOutcome:
    profile_name = _optional_str(arguments, 'profile') or 'ros2-jazzy-dev'
    workspace_raw = _optional_str(arguments, 'workspace')
    template_ref = _optional_str(arguments, 'template')
    fmt = _output_format(arguments)
    workspace_path = Path(workspace_raw).expanduser().resolve() if workspace_raw else Path.cwd()
    record = store.resolve(template_ref) if template_ref else None
    report = diagnose(get_profile(profile_name), workspace_path, record)
    data = _json_ready(report.data())
    summary = _format_doctor_markdown(data)
    data['summary_markdown'] = summary
    text = summary if fmt == 'markdown' else _json_text(data)
    return ToolOutcome(text=text, structured=data)


def _tool_ros_status(arguments: dict[str, Any]) -> ToolOutcome:
    distro = _optional_str(arguments, 'distro')
    workspace = _optional_str(arguments, 'workspace')
    domain = _optional_domain(arguments)
    include_containers = _optional_bool(arguments, 'include_containers', False)
    fmt = _output_format(arguments)

    with _ros_env(distro, workspace, domain):
        context = inspection.local_context()
        try:
            snapshot = inspection.ros_snapshot()
        except inspection.InspectionError as error:
            summary = '\n'.join([
                '## ROS 2 运行状态不可用',
                '',
                f"- **观察环境**：{context['location']} · {context['system']}",
                f"- **ROS 2**：{context['distro'] or '未加载'} · **Domain ID**：{context['domain']} · **RMW**：{context['rmw']}",
                f'- **原因**：{error}',
                '- **建议**：请先调用 `rdk_env_doctor` 检查环境，或在调用时传入 `distro`（如 `jazzy` / `humble`）。',
            ])
            data = _json_ready({'context': context, 'error': str(error), 'summary_markdown': summary})
            return ToolOutcome(
                text=summary if fmt == 'markdown' else _json_text(data),
                structured=data,
                is_error=True,
            )

    containers: list[dict[str, Any]] | None = None
    container_error: str | None = None
    if include_containers:
        try:
            containers = inspection.container_list()
        except inspection.InspectionError as error:
            container_error = str(error)

    summary = _format_ros_status_markdown(context, snapshot, containers, container_error)
    data = _json_ready({
        'context': context,
        **asdict(snapshot),
        'summary_markdown': summary,
    })
    if containers is not None:
        data['containers'] = _json_ready(containers)
    if container_error is not None:
        data['container_error'] = container_error
    return ToolOutcome(text=summary if fmt == 'markdown' else _json_text(data), structured=data)


def _tool_ros_detail(arguments: dict[str, Any]) -> ToolOutcome:
    kind = _require_str(arguments, 'kind')
    name = _require_str(arguments, 'name')
    distro = _optional_str(arguments, 'distro')
    workspace = _optional_str(arguments, 'workspace')
    domain = _optional_domain(arguments)
    fmt = _output_format(arguments)

    with _ros_env(distro, workspace, domain):
        context = inspection.local_context()
        detail_text = inspection.ros_detail(kind, name)

    summary = _format_ros_detail_markdown(kind, name, context, detail_text)
    data = _json_ready({
        'kind': kind,
        'name': name,
        'context': context,
        'detail': detail_text,
        'summary_markdown': summary,
    })
    return ToolOutcome(text=summary if fmt == 'markdown' else _json_text(data), structured=data)


_READ_ONLY = {
    'readOnlyHint': True,
    'destructiveHint': False,
    'idempotentHint': True,
    'openWorldHint': False,
}

_WRITE_CREATE = {
    'readOnlyHint': False,
    'destructiveHint': False,
    'idempotentHint': False,
    'openWorldHint': False,
}


def build_tools() -> list[ToolSpec]:
    """构建 RDK MCP 暴露的 10 个核心工具定义。"""
    return [
        ToolSpec(
            name='rdk_list_templates',
            description='列出 RDK 可用项目模板，默认仅返回已发布且启用的模板。',
            input_schema={
                'type': 'object',
                'properties': {
                    'include_all': {
                        'type': 'boolean',
                        'description': '为 true 时同时返回草稿和已停用模板。',
                        'default': False,
                    },
                },
                'additionalProperties': False,
            },
            annotations=_READ_ONLY,
            handler=_tool_list_templates,
        ),
        ToolSpec(
            name='rdk_get_template_info',
            description='查询指定模板的完整元数据、参数定义、兼容矩阵和后续步骤。',
            input_schema={
                'type': 'object',
                'properties': {
                    'reference': {
                        'type': 'string',
                        'description': '模板名称或 name@version，例如 ros2-python 或 ros2-python@1.1.0。',
                    },
                    'usable_only': {
                        'type': 'boolean',
                        'description': '为 true 时仅允许已发布且启用的模板。',
                        'default': False,
                    },
                },
                'required': ['reference'],
                'additionalProperties': False,
            },
            annotations=_READ_ONLY,
            handler=_tool_get_template_info,
        ),
        ToolSpec(
            name='rdk_plan_project',
            description='只读预检项目创建参数、目标目录及可选宿主机环境，不创建任何磁盘文件。',
            input_schema={
                'type': 'object',
                'properties': {
                    'template': {'type': 'string', 'description': '模板引用，例如 ros2-python@1.1.0。'},
                    'name': {'type': 'string', 'description': '项目/ROS 包名称（小写字母开头，字母/数字/下划线）。'},
                    'output': {'type': 'string', 'description': '目标父目录，默认当前目录。', 'default': '.'},
                    'parameters': {
                        'type': 'object',
                        'description': '模板附加参数键值对，不包含 package_name。',
                        'additionalProperties': {'type': ['string', 'number', 'boolean']},
                    },
                    'git': {'type': 'boolean', 'description': '是否计划执行 git init。', 'default': False},
                    'ci': {'type': 'boolean', 'description': '是否计划生成 GitHub Actions CI 工作流。', 'default': False},
                    'smoke_test': {'type': 'boolean', 'description': '是否校验模板冒烟测试声明。', 'default': False},
                    'include_examples': {'type': 'boolean', 'description': 'false 时使用最小无示例骨架。', 'default': True},
                    'check_host': {'type': 'boolean', 'description': '为 true 时同时校验宿主机 ROS 环境。', 'default': False},
                    'distro': {'type': 'string', 'enum': ['humble', 'jazzy'], 'description': '可选临时加载的 ROS 2 发行版。'},
                    'workspace': {'type': 'string', 'description': '可选 overlay 工作空间路径（需配合 distro）。'},
                    'domain': {'type': 'integer', 'minimum': 0, 'maximum': 232, 'description': '可选 ROS_DOMAIN_ID。'},
                },
                'required': ['template', 'name'],
                'additionalProperties': False,
            },
            annotations=_READ_ONLY,
            handler=_tool_plan_project,
        ),
        ToolSpec(
            name='rdk_create_project',
            description='校验后创建 RDK 项目目录（不覆盖已存在路径）；建议先执行 rdk_plan_project 预检。',
            input_schema={
                'type': 'object',
                'properties': {
                    'template': {'type': 'string', 'description': '模板引用，例如 ros2-python@1.1.0。'},
                    'name': {'type': 'string', 'description': '项目/ROS 包名称（小写字母开头，字母/数字/下划线）。'},
                    'output': {'type': 'string', 'description': '目标父目录，默认当前目录。', 'default': '.'},
                    'parameters': {
                        'type': 'object',
                        'description': '模板附加参数键值对，不包含 package_name。',
                        'additionalProperties': {'type': ['string', 'number', 'boolean']},
                    },
                    'git': {'type': 'boolean', 'description': '是否在生成目录初始化 git。', 'default': False},
                    'ci': {'type': 'boolean', 'description': '是否生成 GitHub Actions CI 工作流。', 'default': False},
                    'include_examples': {'type': 'boolean', 'description': 'false 时仅生成最小无示例骨架。', 'default': True},
                    'check_host': {'type': 'boolean', 'description': 'ROS 模板默认校验宿主机环境。', 'default': True},
                    'distro': {'type': 'string', 'enum': ['humble', 'jazzy'], 'description': '可选临时加载的 ROS 2 发行版。'},
                    'workspace': {'type': 'string', 'description': '可选 overlay 工作空间路径（需配合 distro）。'},
                    'domain': {'type': 'integer', 'minimum': 0, 'maximum': 232, 'description': '可选 ROS_DOMAIN_ID。'},
                },
                'required': ['template', 'name'],
                'additionalProperties': False,
            },
            annotations=_WRITE_CREATE,
            handler=_tool_create_project,
        ),
        ToolSpec(
            name='rdk_scan_workspace',
            description='只读扫描工作空间内的 ROS 2 源码包及本机已安装的 ROS 2 发行版。',
            input_schema={
                'type': 'object',
                'properties': {
                    'workspace': {'type': 'string', 'description': '工作空间根目录或 src 目录。', 'default': '.'},
                },
                'additionalProperties': False,
            },
            annotations=_READ_ONLY,
            handler=_tool_scan_workspace,
        ),
        ToolSpec(
            name='rdk_node_candidates',
            description='只读静态扫描 ROS 2 软件包内可注册的 Python/C++ 节点文件及推断依赖。',
            input_schema={
                'type': 'object',
                'properties': {
                    'package_path': {'type': 'string', 'description': 'ROS 2 软件包目录路径。'},
                    'workspace': {'type': 'string', 'description': '可选工作空间目录，用于识别同工作空间包依赖。'},
                },
                'required': ['package_path'],
                'additionalProperties': False,
            },
            annotations=_READ_ONLY,
            handler=_tool_node_candidates,
        ),
        ToolSpec(
            name='rdk_preview_node_registration',
            description='只读生成注册已有节点或新建节点的改动预览（不修改任何磁盘文件）。',
            input_schema={
                'type': 'object',
                'properties': {
                    'package_path': {'type': 'string', 'description': 'ROS 2 软件包目录路径。'},
                    'mode': {
                        'type': 'string',
                        'enum': ['register', 'create'],
                        'description': 'register 为注册已有源文件，create 为生成新节点骨架预览。',
                        'default': 'register',
                    },
                    'source_path': {'type': 'string', 'description': 'mode=register 时必填的已有节点源文件路径。'},
                    'name': {'type': 'string', 'description': '节点入口名称（mode=create 时必填，register 时可选）。'},
                    'workspace': {'type': 'string', 'description': '可选工作空间目录，用于识别同工作空间包依赖。'},
                },
                'required': ['package_path'],
                'additionalProperties': False,
            },
            annotations=_READ_ONLY,
            handler=_tool_preview_node_registration,
        ),
        ToolSpec(
            name='rdk_env_doctor',
            description='只读体检宿主机与容器路线开发环境（OS/Python/ROS/Docker/GPU/模板兼容性）。',
            input_schema={
                'type': 'object',
                'properties': {
                    'profile': {
                        'type': 'string',
                        'description': '环境配置名称，例如 ros2-jazzy-dev、ros2-humble-dev、ros2-jazzy-dev-gpu。',
                        'default': 'ros2-jazzy-dev',
                    },
                    'workspace': {'type': 'string', 'description': '可选检查可写性的工作目录。'},
                    'template': {'type': 'string', 'description': '可选模板引用，同时检查模板兼容矩阵。'},
                    'output_format': {'type': 'string', 'enum': ['markdown', 'json'], 'default': 'markdown'},
                },
                'additionalProperties': False,
            },
            annotations=_READ_ONLY,
            handler=_tool_env_doctor,
        ),
        ToolSpec(
            name='rdk_ros_status',
            description='只读采集当前 ROS 2 上下文、活跃节点与话题列表（可选容器列表），输出 Markdown 诊断摘要。',
            input_schema={
                'type': 'object',
                'properties': {
                    'distro': {'type': 'string', 'enum': ['humble', 'jazzy'], 'description': '可选加载的 ROS 2 发行版。'},
                    'workspace': {'type': 'string', 'description': '可选 overlay 工作空间路径（需配合 distro）。'},
                    'domain': {'type': 'integer', 'minimum': 0, 'maximum': 232, 'description': '可选临时 ROS_DOMAIN_ID。'},
                    'include_containers': {'type': 'boolean', 'description': '为 true 时一并读取 Docker 容器只读列表。', 'default': False},
                    'output_format': {'type': 'string', 'enum': ['markdown', 'json'], 'default': 'markdown'},
                },
                'additionalProperties': False,
            },
            annotations=_READ_ONLY,
            handler=_tool_ros_status,
        ),
        ToolSpec(
            name='rdk_ros_detail',
            description='只读查询单个 ROS 2 节点或话题详情（话题包含 QoS 配置），输出 Markdown 诊断摘要。',
            input_schema={
                'type': 'object',
                'properties': {
                    'kind': {'type': 'string', 'enum': ['node', 'topic'], 'description': '查询目标类型。'},
                    'name': {'type': 'string', 'description': '节点或话题全名，例如 /talker 或 /cmd_vel。'},
                    'distro': {'type': 'string', 'enum': ['humble', 'jazzy'], 'description': '可选加载的 ROS 2 发行版。'},
                    'workspace': {'type': 'string', 'description': '可选 overlay 工作空间路径（需配合 distro）。'},
                    'domain': {'type': 'integer', 'minimum': 0, 'maximum': 232, 'description': '可选临时 ROS_DOMAIN_ID。'},
                    'output_format': {'type': 'string', 'enum': ['markdown', 'json'], 'default': 'markdown'},
                },
                'required': ['kind', 'name'],
                'additionalProperties': False,
            },
            annotations=_READ_ONLY,
            handler=_tool_ros_detail,
        ),
    ]


def _jsonrpc_error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {
        'jsonrpc': '2.0',
        'id': request_id,
        'error': {'code': code, 'message': message},
    }


def _jsonrpc_result(request_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {
        'jsonrpc': '2.0',
        'id': request_id,
        'result': result,
    }


def _read_message(stream: io.BufferedIOBase | Any) -> tuple[Any, str] | tuple[None, str]:
    """读取单条 MCP 消息，同时支持 NDJSON 与 Content-Length 帧头。"""
    while True:
        raw_line = stream.readline()
        if not raw_line:
            return None, 'ndjson'
        if raw_line.strip():
            break

    lower = raw_line.lower()
    if lower.startswith(b'content-length:'):
        headers = [raw_line]
        while True:
            header_line = stream.readline()
            if not header_line:
                raise ProtocolError(-32700, 'Content-Length 消息头未正常结束。')
            if not header_line.strip():
                break
            headers.append(header_line)
        content_length: int | None = None
        for header in headers:
            name, sep, value = header.decode('ascii', errors='replace').partition(':')
            if sep and name.strip().lower() == 'content-length':
                try:
                    content_length = int(value.strip())
                except ValueError as error:
                    raise ProtocolError(-32700, 'Content-Length 值不是合法整数。') from error
        if content_length is None or content_length < 0:
            raise ProtocolError(-32700, '缺少合法的 Content-Length。')
        body = stream.read(content_length)
        if len(body) != content_length:
            raise ProtocolError(-32700, '消息体长度不足，连接提前结束。')
        framing = 'content-length'
    else:
        body = raw_line
        framing = 'ndjson'

    try:
        return json.loads(body.decode('utf-8')), framing
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ProtocolError(-32700, f'无效的 JSON 报文：{error}') from error


def _write_message(stream: Any, payload: dict[str, Any], framing: str = 'ndjson') -> None:
    encoded = json.dumps(payload, ensure_ascii=False, default=str).encode('utf-8')
    if framing == 'content-length':
        header = f'Content-Length: {len(encoded)}\r\n\r\n'.encode('ascii')
        stream.write(header + encoded)
    else:
        stream.write(encoded + b'\n')
    stream.flush()


class McpServer:
    """无额外依赖的 MCP JSON-RPC 2.0 调度器。"""

    def __init__(self, tools: list[ToolSpec] | None = None):
        tool_list = tools if tools is not None else build_tools()
        self._tools: dict[str, ToolSpec] = {tool.name: tool for tool in tool_list}

    def handle_message(self, message: Any) -> dict[str, Any] | None:
        if not isinstance(message, dict) or message.get('jsonrpc') != '2.0':
            req_id = message.get('id') if isinstance(message, dict) else None
            return _jsonrpc_error(req_id, -32600, '请求必须是 jsonrpc="2.0" 对象。')

        method = message.get('method')
        if not isinstance(method, str) or not method:
            return _jsonrpc_error(message.get('id'), -32600, '请求缺少有效的 method 字段。')

        if 'id' not in message:
            # JSON-RPC 通知不需要响应，静默处理 notifications/initialized 等消息。
            return None

        request_id = message['id']
        params = message.get('params')

        if method == 'initialize':
            if params is not None and not isinstance(params, dict):
                return _jsonrpc_error(request_id, -32602, 'initialize 的 params 必须为对象。')
            requested = (params or {}).get('protocolVersion')
            negotiated = requested if requested in SUPPORTED_PROTOCOL_VERSIONS else DEFAULT_PROTOCOL_VERSION
            return _jsonrpc_result(request_id, {
                'protocolVersion': negotiated,
                'capabilities': {'tools': {'listChanged': False}},
                'serverInfo': {'name': SERVER_NAME, 'version': cli_version()},
                'instructions': SERVER_INSTRUCTIONS,
            })

        if method == 'ping':
            return _jsonrpc_result(request_id, {})

        if method == 'tools/list':
            if params is not None and not isinstance(params, dict):
                return _jsonrpc_error(request_id, -32602, 'tools/list 的 params 必须为对象。')
            return _jsonrpc_result(request_id, {
                'tools': [tool.descriptor() for tool in self._tools.values()],
            })

        if method == 'tools/call':
            if not isinstance(params, dict):
                return _jsonrpc_error(request_id, -32602, 'tools/call 的 params 必须为对象。')
            tool_name = params.get('name')
            if not isinstance(tool_name, str) or tool_name not in self._tools:
                return _jsonrpc_error(request_id, -32602, f'未知工具：{tool_name}')
            arguments = params.get('arguments')
            if arguments is None:
                arguments = {}
            elif not isinstance(arguments, dict):
                return _jsonrpc_error(request_id, -32602, 'tools/call 的 arguments 必须为对象。')
            try:
                outcome = self._tools[tool_name].handler(arguments)
            except (
                store.TemplateError,
                EnvironmentCheckError,
                EnvProfileError,
                inspection.InspectionError,
                ValueError,
                OSError,
                SyntaxError,
                ET.ParseError,
                subprocess.SubprocessError,
                KeyError,
                TypeError,
            ) as error:
                outcome = ToolOutcome(text=f'错误：{error}', is_error=True)
            return _jsonrpc_result(request_id, outcome.payload())

        return _jsonrpc_error(request_id, -32601, f'不支持的方法：{method}')

    def serve(self, stdin_stream: Any, stdout_stream: Any) -> None:
        while True:
            try:
                message, framing = _read_message(stdin_stream)
            except ProtocolError as error:
                _write_message(stdout_stream, _jsonrpc_error(error.request_id, error.code, error.message))
                continue
            if message is None:
                break
            response = self.handle_message(message)
            if response is not None:
                _write_message(stdout_stream, response, framing=framing)


def main() -> None:
    """启动 stdio MCP Server，并将普通 stdout / 子进程输出隔离到 stderr。"""
    saved_stdout_fd = os.dup(sys.stdout.fileno())
    transport_out = os.fdopen(saved_stdout_fd, 'wb', buffering=0)
    original_py_stdout = sys.stdout
    try:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        sys.stdout = sys.stderr
        McpServer().serve(sys.stdin.buffer, transport_out)
    finally:
        try:
            sys.stdout.flush()
        except OSError:
            pass
        sys.stdout = original_py_stdout
        try:
            os.dup2(saved_stdout_fd, 1)
        except OSError:
            pass
        transport_out.close()


if __name__ == '__main__':
    main()
