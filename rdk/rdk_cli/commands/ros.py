"""只读 ROS 2 运行状态与节点/话题详情命令。"""
from contextlib import contextmanager
from dataclasses import asdict
import os
from pathlib import Path
import subprocess

import typer

from rdk_cli import inspection, vscode_bridge as bridge
from rdk_cli.cli_locale import ChineseTyper
from rdk_cli.commands.common import emit_json, fail

app = ChineseTyper(help='只读查看当前 ROS 2 运行状态与节点/话题详情。', no_args_is_help=True)


@contextmanager
def _ros_env(distro: str | None, workspace: Path | None, domain: int | None):
    if distro is None and workspace is not None:
        raise ValueError('指定 --workspace 加载 overlay 时请同时提供 --distro。')
    if distro is None and domain is None:
        yield
        return
    previous_env = os.environ.copy()
    try:
        if distro is not None:
            bridge.load_environment(distro, str(workspace) if workspace else None, domain)
        elif domain is not None:
            if type(domain) is not int or not 0 <= domain <= 232:
                raise ValueError('ROS Domain ID 必须是 0～232 的整数。')
            os.environ['ROS_DOMAIN_ID'] = str(domain)
        yield
    finally:
        os.environ.clear()
        os.environ.update(previous_env)


@app.command('status')
def ros_status(
    distro: str | None = typer.Option(None, '--distro', help='可选加载的 ROS 2 发行版（humble 或 jazzy）'),
    workspace: Path | None = typer.Option(None, '--workspace', help='可选加载 overlay 的工作空间目录'),
    domain: int | None = typer.Option(None, '--domain', help='临时指定 ROS_DOMAIN_ID（0～232）'),
    as_json: bool = typer.Option(False, '--json', help='以结构化 JSON 输出'),
):
    """只读采集当前 ROS 2 上下文、活跃节点和话题列表。"""
    try:
        with _ros_env(distro, workspace, domain):
            context = inspection.local_context()
            snapshot = inspection.ros_snapshot()
        data = {'context': context, **asdict(snapshot)}
        if as_json:
            emit_json(data)
        else:
            typer.echo(inspection.context_text(context))
            typer.echo(f'节点（{len(snapshot.nodes)}）：')
            for node in snapshot.nodes:
                typer.echo(f'  {node}')
            typer.echo(f'话题（{len(snapshot.topics)}）：')
            for topic, msg_type in snapshot.topics:
                typer.echo(f'  {topic} [{msg_type}]')
            if snapshot.errors:
                typer.echo('错误：')
                for item in snapshot.errors:
                    typer.echo(f'  {item}')
        if snapshot.errors:
            raise typer.Exit(code=1)
    except (inspection.InspectionError, ValueError, OSError, subprocess.SubprocessError) as error:
        fail(str(error), as_json=as_json)


@app.command('detail')
def ros_detail(
    kind: str = typer.Argument(..., help='查询类型：node 或 topic'),
    name: str = typer.Argument(..., help='节点或话题全名，例如 /talker 或 /cmd_vel'),
    distro: str | None = typer.Option(None, '--distro', help='可选加载的 ROS 2 发行版（humble 或 jazzy）'),
    workspace: Path | None = typer.Option(None, '--workspace', help='可选加载 overlay 的工作空间目录'),
    domain: int | None = typer.Option(None, '--domain', help='临时指定 ROS_DOMAIN_ID（0～232）'),
    as_json: bool = typer.Option(False, '--json', help='以结构化 JSON 输出'),
):
    """只读查询指定节点或话题的详细信息（话题含 QoS 详情）。"""
    try:
        with _ros_env(distro, workspace, domain):
            context = inspection.local_context()
            detail_text = inspection.ros_detail(kind, name)
        if as_json:
            emit_json({'kind': kind, 'name': name, 'context': context, 'detail': detail_text})
        else:
            typer.echo(detail_text)
    except (inspection.InspectionError, ValueError, OSError, subprocess.SubprocessError) as error:
        fail(str(error), as_json=as_json)
