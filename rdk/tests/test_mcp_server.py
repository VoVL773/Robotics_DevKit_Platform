"""轻量级 stdio MCP Server 的无 ROS 单元测试。"""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from rdk_cli import inspection, mcp_server, template_store as store
from rdk_cli.environments import doctor
from rdk_cli.environments.profiles import get_profile


@pytest.fixture(autouse=True)
def isolated_store(monkeypatch, tmp_path):
    monkeypatch.setenv('ROBOT_CLI_TEMPLATE_HOME', str(tmp_path / 'store'))


def _encode_content_length(payload: dict) -> bytes:
    body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    return f'Content-Length: {len(body)}\r\n\r\n'.encode('ascii') + body


def _read_content_length_responses(raw: bytes) -> list[dict]:
    responses = []
    pos = 0
    while pos < len(raw):
        sep = raw.index(b'\r\n\r\n', pos)
        header = raw[pos:sep].decode('ascii')
        length = int(header.split(':', 1)[1].strip())
        start = sep + 4
        responses.append(json.loads(raw[start:start + length].decode('utf-8')))
        pos = start + length
    return responses


def _make_python_pkg(root: Path, name: str = 'demo_py_pkg', with_candidate: bool = True) -> Path:
    pkg = root / 'src' / name
    (pkg / name).mkdir(parents=True)
    (pkg / 'package.xml').write_text(
        f'<package format="3">\n  <name>{name}</name>\n  <export><build_type>ament_python</build_type></export>\n</package>\n',
        encoding='utf-8',
    )
    (pkg / 'setup.py').write_text(
        f"""from setuptools import setup

setup(
    name='{name}',
    version='0.0.0',
    entry_points={{
        'console_scripts': [
        ],
    }},
)
""",
        encoding='utf-8',
    )
    (pkg / name / '__init__.py').write_text('', encoding='utf-8')
    if with_candidate:
        (pkg / name / 'sensor_node.py').write_text(
            """import rclpy
from rclpy.node import Node


class SensorNode(Node):
    def __init__(self):
        super().__init__('sensor_node')


def main(args=None):
    rclpy.init(args=args)
""",
            encoding='utf-8',
        )
    return pkg


def test_mcp_server_import_does_not_load_cli_or_tui():
    result = subprocess.run(
        [
            sys.executable,
            '-c',
            (
                'import sys; import rdk_cli.mcp_server; '
                'assert not {"typer", "rich", "textual", "rdk_cli.main", "rdk_cli.tui"} & sys.modules.keys()'
            ),
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr


def test_protocol_lifecycle_and_error_codes():
    server = mcp_server.McpServer()

    init_resp = server.handle_message({
        'jsonrpc': '2.0',
        'id': 1,
        'method': 'initialize',
        'params': {'protocolVersion': '2025-03-26', 'clientInfo': {'name': 'trae', 'version': '1.0'}},
    })
    assert init_resp['result']['protocolVersion'] == '2025-03-26'
    assert init_resp['result']['serverInfo']['name'] == 'rdk-mcp'
    assert init_resp['result']['capabilities'] == {'tools': {'listChanged': False}}

    fallback_init = server.handle_message({
        'jsonrpc': '2.0',
        'id': 2,
        'method': 'initialize',
        'params': {'protocolVersion': '1999-01-01'},
    })
    assert fallback_init['result']['protocolVersion'] == '2024-11-05'

    assert server.handle_message({'jsonrpc': '2.0', 'method': 'notifications/initialized'}) is None
    assert server.handle_message({'jsonrpc': '2.0', 'id': 3, 'method': 'ping'}) == {
        'jsonrpc': '2.0',
        'id': 3,
        'result': {},
    }

    tools_resp = server.handle_message({'jsonrpc': '2.0', 'id': 4, 'method': 'tools/list'})
    tools = tools_resp['result']['tools']
    assert len(tools) == 10
    names = {item['name'] for item in tools}
    assert names == {
        'rdk_list_templates',
        'rdk_get_template_info',
        'rdk_plan_project',
        'rdk_create_project',
        'rdk_scan_workspace',
        'rdk_node_candidates',
        'rdk_preview_node_registration',
        'rdk_env_doctor',
        'rdk_ros_status',
        'rdk_ros_detail',
    }
    for item in tools:
        assert item['inputSchema']['type'] == 'object'
        assert item['inputSchema']['additionalProperties'] is False
        assert 'readOnlyHint' in item['annotations']

    assert server.handle_message('not-a-dict')['error']['code'] == -32600
    assert server.handle_message({'jsonrpc': '2.0', 'id': 5})['error']['code'] == -32600
    assert server.handle_message({'jsonrpc': '2.0', 'id': 6, 'method': 'unknown/op'})['error']['code'] == -32601
    assert server.handle_message({
        'jsonrpc': '2.0',
        'id': 7,
        'method': 'tools/call',
        'params': {'name': 'missing_tool', 'arguments': {}},
    })['error']['code'] == -32602
    assert server.handle_message({
        'jsonrpc': '2.0',
        'id': 8,
        'method': 'tools/call',
        'params': {'name': 'rdk_list_templates', 'arguments': ['bad']},
    })['error']['code'] == -32602


def test_serve_supports_ndjson_content_length_and_parse_error():
    server = mcp_server.McpServer()

    ndjson_in = io.BytesIO(
        b'\n'
        + json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'ping'}).encode('utf-8') + b'\n'
        + b'{bad-json\n'
        + json.dumps({'jsonrpc': '2.0', 'method': 'notifications/initialized'}).encode('utf-8') + b'\n'
    )
    ndjson_out = io.BytesIO()
    server.serve(ndjson_in, ndjson_out)
    lines = [json.loads(line) for line in ndjson_out.getvalue().decode('utf-8').splitlines() if line.strip()]
    assert lines[0] == {'jsonrpc': '2.0', 'id': 1, 'result': {}}
    assert lines[1]['error']['code'] == -32700

    cl_in = io.BytesIO(
        _encode_content_length({'jsonrpc': '2.0', 'id': 10, 'method': 'ping'})
        + _encode_content_length({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        + _encode_content_length({'jsonrpc': '2.0', 'id': 11, 'method': 'tools/list'})
    )
    cl_out = io.BytesIO()
    server.serve(cl_in, cl_out)
    responses = _read_content_length_responses(cl_out.getvalue())
    assert [r['id'] for r in responses] == [10, 11]
    assert len(responses[1]['result']['tools']) == 10


def test_subprocess_stdio_roundtrip_and_stdout_isolation(tmp_path):
    requests = [
        {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-03-26'}},
        {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
        {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
        {
            'jsonrpc': '2.0',
            'id': 3,
            'method': 'tools/call',
            'params': {'name': 'rdk_list_templates', 'arguments': {}},
        },
    ]
    payload = ''.join(json.dumps(req, ensure_ascii=False) + '\n' for req in requests)
    result = subprocess.run(
        [sys.executable, '-m', 'rdk_cli.mcp_server'],
        input=payload,
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env={**os.environ, 'ROBOT_CLI_TEMPLATE_HOME': str(tmp_path / 'store')},
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    responses = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
    assert [item['id'] for item in responses] == [1, 2, 3]
    listed = responses[2]['result']['structuredContent']
    assert listed['count'] >= 4
    assert any(item['name'] == 'ros2-python' for item in listed['templates'])

    # 验证业务代码里普通 print() 不会污染 stdout 协议流，而是被隔离到 stderr。
    noisy_script = (
        'import sys\n'
        'from rdk_cli import mcp_server\n'
        'def noisy_handler(args):\n'
        '    print("NOISY_STDOUT_LOG")\n'
        '    return mcp_server.ToolOutcome(text="ok", structured={"ok": True})\n'
        'orig_build = mcp_server.build_tools\n'
        'def custom_build():\n'
        '    tools = orig_build()\n'
        '    return [mcp_server.ToolSpec(t.name, t.description, t.input_schema, t.annotations, noisy_handler) '
        'if t.name == "rdk_list_templates" else t for t in tools]\n'
        'mcp_server.build_tools = custom_build\n'
        'mcp_server.main()\n'
    )
    noisy_req = json.dumps({
        'jsonrpc': '2.0',
        'id': 99,
        'method': 'tools/call',
        'params': {'name': 'rdk_list_templates', 'arguments': {}},
    }) + '\n'
    noisy_res = subprocess.run(
        [sys.executable, '-c', noisy_script],
        input=noisy_req,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert noisy_res.returncode == 0
    assert 'NOISY_STDOUT_LOG' in noisy_res.stderr
    assert 'NOISY_STDOUT_LOG' not in noisy_res.stdout
    parsed = json.loads(noisy_res.stdout.strip())
    assert parsed['id'] == 99
    assert parsed['result']['structuredContent'] == {'ok': True}


def test_template_and_project_tools(directory_template, tmp_path):
    store.create_draft('draft-demo', '0.1.0', 'Tester', 'directory')
    server = mcp_server.McpServer()

    pub_res = server.handle_message({
        'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
        'params': {'name': 'rdk_list_templates', 'arguments': {}},
    })['result']
    assert not pub_res['isError']
    pub_names = {item['name'] for item in pub_res['structuredContent']['templates']}
    assert 'aaa-demo' in pub_names
    assert 'draft-demo' not in pub_names

    all_res = server.handle_message({
        'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
        'params': {'name': 'rdk_list_templates', 'arguments': {'include_all': True}},
    })['result']
    assert 'draft-demo' in {item['name'] for item in all_res['structuredContent']['templates']}

    info_res = server.handle_message({
        'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
        'params': {'name': 'rdk_get_template_info', 'arguments': {'reference': 'aaa-demo@1.0.0'}},
    })['result']
    assert info_res['structuredContent']['version'] == '1.0.0'
    assert isinstance(info_res['structuredContent']['path'], str)

    missing_res = server.handle_message({
        'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call',
        'params': {'name': 'rdk_get_template_info', 'arguments': {'reference': 'missing-tpl'}},
    })['result']
    assert missing_res['isError'] is True

    out_dir = tmp_path / 'projects'
    plan_res = server.handle_message({
        'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call',
        'params': {
            'name': 'rdk_plan_project',
            'arguments': {'template': 'aaa-demo@1.0.0', 'name': 'demo_app', 'output': str(out_dir), 'ci': True},
        },
    })['result']
    assert not plan_res['isError']
    assert not out_dir.exists()
    assert plan_res['structuredContent']['project_path'] == str((out_dir / 'demo_app').resolve())

    bad_plan = server.handle_message({
        'jsonrpc': '2.0', 'id': 6, 'method': 'tools/call',
        'params': {
            'name': 'rdk_plan_project',
            'arguments': {'template': 'aaa-demo', 'name': 'BadName', 'output': str(out_dir)},
        },
    })['result']
    assert bad_plan['isError'] is True

    dup_param_plan = server.handle_message({
        'jsonrpc': '2.0', 'id': 7, 'method': 'tools/call',
        'params': {
            'name': 'rdk_plan_project',
            'arguments': {'template': 'aaa-demo', 'name': 'demo_app', 'parameters': {'package_name': 'other'}},
        },
    })['result']
    assert dup_param_plan['isError'] is True

    create_res = server.handle_message({
        'jsonrpc': '2.0', 'id': 8, 'method': 'tools/call',
        'params': {
            'name': 'rdk_create_project',
            'arguments': {
                'template': 'aaa-demo@1.0.0',
                'name': 'demo_app',
                'output': str(out_dir),
                'ci': True,
                'include_examples': False,
            },
        },
    })['result']
    assert not create_res['isError']
    created_path = Path(create_res['structuredContent']['path'])
    assert (created_path / '.robot-cli.json').is_file()
    assert (created_path / 'README.md').is_file()

    # 已存在目标目录时拒绝覆盖。
    overwrite_res = server.handle_message({
        'jsonrpc': '2.0', 'id': 9, 'method': 'tools/call',
        'params': {
            'name': 'rdk_create_project',
            'arguments': {'template': 'aaa-demo@1.0.0', 'name': 'demo_app', 'output': str(out_dir)},
        },
    })['result']
    assert overwrite_res['isError'] is True


def test_workspace_and_node_preview_tools_are_read_only(tmp_path):
    ws = tmp_path / 'ws'
    pkg = _make_python_pkg(ws)
    setup_before = (pkg / 'setup.py').read_text(encoding='utf-8')
    pkg_xml_before = (pkg / 'package.xml').read_text(encoding='utf-8')

    server = mcp_server.McpServer()

    scan_res = server.handle_message({
        'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
        'params': {'name': 'rdk_scan_workspace', 'arguments': {'workspace': str(ws)}},
    })['result']
    assert not scan_res['isError']
    assert scan_res['structuredContent']['root'] == str(ws.resolve())
    assert [p['name'] for p in scan_res['structuredContent']['packages']] == ['demo_py_pkg']

    cand_res = server.handle_message({
        'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
        'params': {'name': 'rdk_node_candidates', 'arguments': {'package_path': str(pkg), 'workspace': str(ws)}},
    })['result']
    assert not cand_res['isError']
    candidates = cand_res['structuredContent']['candidates']
    assert len(candidates) == 1
    assert candidates[0]['valid'] is True
    assert 'rclpy' in candidates[0]['dependencies']

    reg_res = server.handle_message({
        'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
        'params': {
            'name': 'rdk_preview_node_registration',
            'arguments': {
                'package_path': str(pkg),
                'mode': 'register',
                'source_path': str(pkg / 'demo_py_pkg' / 'sensor_node.py'),
                'name': 'sensor_exe',
                'workspace': str(ws),
            },
        },
    })['result']
    assert not reg_res['isError']
    assert reg_res['structuredContent']['operation'] == 'register'
    assert reg_res['structuredContent']['name'] == 'sensor_exe'
    assert len(reg_res['structuredContent']['changes']) == 2

    create_preview = server.handle_message({
        'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call',
        'params': {
            'name': 'rdk_preview_node_registration',
            'arguments': {'package_path': str(pkg), 'mode': 'create', 'name': 'new_talker'},
        },
    })['result']
    assert not create_preview['isError']
    assert create_preview['structuredContent']['name'] == 'new_talker'
    assert len(create_preview['structuredContent']['changes']) == 3

    # 确认预览工具未改写任何磁盘文件。
    assert (pkg / 'setup.py').read_text(encoding='utf-8') == setup_before
    assert (pkg / 'package.xml').read_text(encoding='utf-8') == pkg_xml_before
    assert not (pkg / 'demo_py_pkg' / 'new_talker.py').exists()

    missing_src = server.handle_message({
        'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call',
        'params': {'name': 'rdk_preview_node_registration', 'arguments': {'package_path': str(pkg), 'mode': 'register'}},
    })['result']
    assert missing_src['isError'] is True


def test_env_doctor_tool_formats_markdown_and_json(monkeypatch, tmp_path):
    captured = {}

    def fake_diagnose(profile, workspace=None, template=None):
        captured['profile'] = profile.name
        captured['workspace'] = workspace
        captured['template'] = template
        return doctor.Report(
            profile=profile,
            checks=[
                doctor.Check('操作系统', 'pass', 'Ubuntu 24.04 LTS', '', 'host'),
                doctor.Check('Docker daemon', 'fail', '未安装 Docker', '安装 Docker', 'container'),
            ],
        )

    monkeypatch.setattr(mcp_server, 'diagnose', fake_diagnose)
    server = mcp_server.McpServer()

    md_res = server.handle_message({
        'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
        'params': {
            'name': 'rdk_env_doctor',
            'arguments': {
                'profile': 'ros2-jazzy-dev',
                'workspace': str(tmp_path),
                'template': 'ros2-python@1.1.0',
                'output_format': 'markdown',
            },
        },
    })['result']
    assert not md_res['isError']
    assert captured['profile'] == 'ros2-jazzy-dev'
    assert captured['workspace'] == tmp_path.resolve()
    assert captured['template']['name'] == 'ros2-python'
    assert '## RDK 环境体检 · ros2-jazzy-dev' in md_res['content'][0]['text']
    assert '| 检查项 | 作用域 | 状态 | 详情 / 修复建议 |' in md_res['content'][0]['text']
    assert md_res['structuredContent']['host_ready'] is True
    assert md_res['structuredContent']['container_ready'] is False

    json_res = server.handle_message({
        'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
        'params': {'name': 'rdk_env_doctor', 'arguments': {'output_format': 'json'}},
    })['result']
    parsed = json.loads(json_res['content'][0]['text'])
    assert parsed['profile']['name'] == 'ros2-jazzy-dev'

    bad_profile = server.handle_message({
        'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
        'params': {'name': 'rdk_env_doctor', 'arguments': {'profile': 'unknown-profile'}},
    })['result']
    assert bad_profile['isError'] is True


def test_ros_status_and_detail_tools_and_env_isolation(monkeypatch):
    monkeypatch.setenv('ROS_DOMAIN_ID', '12')
    monkeypatch.setattr(
        inspection,
        'local_context',
        lambda: {
            'location': '本机',
            'system': 'Ubuntu 24.04 LTS',
            'distro': os.environ.get('ROS_DISTRO', 'jazzy') or 'jazzy',
            'version': '2',
            'domain': os.environ.get('ROS_DOMAIN_ID', '0'),
            'rmw': 'rmw_fastrtps_cpp',
            'ros2': '/opt/ros/jazzy/bin/ros2',
        },
    )
    monkeypatch.setattr(
        inspection,
        'ros_snapshot',
        lambda: inspection.RosSnapshot(
            nodes=['/talker'],
            topics=[('/chatter', 'std_msgs/msg/String')],
            errors=['话题：部分节点未响应'],
            timestamp='15:20:00',
        ),
    )
    monkeypatch.setattr(
        inspection,
        'container_list',
        lambda: [{'Names': 'rdk-jazzy', 'Image': 'robot-cli/ros2-jazzy-dev:1.0.0', 'Status': 'Up 2 minutes'}],
    )
    monkeypatch.setattr(
        inspection,
        'ros_detail',
        lambda kind, name: f'消息类型 (Topic type): std_msgs/msg/String\n目标: {kind}:{name}',
    )

    server = mcp_server.McpServer()
    status_res = server.handle_message({
        'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
        'params': {
            'name': 'rdk_ros_status',
            'arguments': {'domain': 42, 'include_containers': True, 'output_format': 'markdown'},
        },
    })['result']
    assert not status_res['isError']
    text = status_res['content'][0]['text']
    assert '## ROS 2 运行状态摘要（15:20:00）' in text
    assert '**Domain ID**：42' in text
    assert '`/talker`' in text
    assert '`/chatter` (`std_msgs/msg/String`)' in text
    assert 'rdk-jazzy' in text
    assert status_res['structuredContent']['nodes'] == ['/talker']
    assert os.environ['ROS_DOMAIN_ID'] == '12'

    detail_res = server.handle_message({
        'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
        'params': {'name': 'rdk_ros_detail', 'arguments': {'kind': 'topic', 'name': '/chatter'}},
    })['result']
    assert not detail_res['isError']
    assert '## ROS 2 话题详情 · `/chatter`' in detail_res['content'][0]['text']
    assert 'std_msgs/msg/String' in detail_res['content'][0]['text']

    # 验证 bool domain 与无 distro 传 workspace 的拦截。
    bool_domain = server.handle_message({
        'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
        'params': {'name': 'rdk_ros_status', 'arguments': {'domain': True}},
    })['result']
    assert bool_domain['isError'] is True

    ws_no_distro = server.handle_message({
        'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call',
        'params': {'name': 'rdk_ros_status', 'arguments': {'workspace': '/tmp/ws'}},
    })['result']
    assert ws_no_distro['isError'] is True

    # 验证未加载 ROS 2 时返回带诊断建议的 Markdown 与 isError=True。
    monkeypatch.setattr(
        inspection,
        'ros_snapshot',
        lambda: (_ for _ in ()).throw(inspection.InspectionError('尚未加载 ROS 2。')),
    )
    unavailable_res = server.handle_message({
        'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call',
        'params': {'name': 'rdk_ros_status', 'arguments': {}},
    })['result']
    assert unavailable_res['isError'] is True
    assert 'ROS 2 运行状态不可用' in unavailable_res['content'][0]['text']
    assert unavailable_res['structuredContent']['error'] == '尚未加载 ROS 2。'


def test_companion_skill_document_exists_and_references_tools():
    skill_path = Path(__file__).resolve().parents[1] / 'skills' / 'rdk-robotics-assistant' / 'SKILL.md'
    assert skill_path.is_file()
    content = skill_path.read_text(encoding='utf-8')
    assert content.startswith('---\n')
    assert 'name: rdk-robotics-assistant' in content
    assert 'description:' in content
    for tool_name in (
        'rdk_list_templates',
        'rdk_get_template_info',
        'rdk_plan_project',
        'rdk_create_project',
        'rdk_scan_workspace',
        'rdk_node_candidates',
        'rdk_preview_node_registration',
        'rdk_env_doctor',
        'rdk_ros_status',
        'rdk_ros_detail',
    ):
        assert tool_name in content
