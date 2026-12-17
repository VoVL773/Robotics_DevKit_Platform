"""工作空间包浏览与已有节点检测/注册预览命令（只读）。"""
from pathlib import Path
import xml.etree.ElementTree as ET

import typer
from rich.console import Console
from rich.table import Table

from rdk_cli import vscode_bridge as bridge
from rdk_cli.cli_locale import ChineseTyper
from rdk_cli.commands.common import emit_json, fail

workspace_app = ChineseTyper(help='工作空间包浏览（只读）。', no_args_is_help=True)
node_app = ChineseTyper(help='ROS 2 节点检测与注册预览（只读）。', no_args_is_help=True)
console = Console()


def _known_packages(workspace: Path | None) -> list[str]:
    if not workspace:
        return []
    return [item['name'] for item in bridge.packages(str(workspace)) if item.get('name')]


@workspace_app.command('packages')
def list_packages(
    workspace: Path = typer.Argument(Path('.'), help='工作空间根目录或 src 目录'),
    as_json: bool = typer.Option(False, '--json', help='以结构化 JSON 输出'),
):
    """扫描工作空间内的 ROS 2 源码包，跳过构建产物与模板目录。"""
    try:
        data = bridge.dispatch('workspace', {'workspace': str(workspace)})
        if as_json:
            emit_json(data)
            return
        table = Table(title=f"工作空间源码包 · {data['root']}")
        for label in ('包名', '构建类型', '路径', '说明'):
            table.add_column(label)
        for pkg in data['packages']:
            table.add_row(pkg.get('name') or '', pkg.get('build_type') or '',
                          pkg.get('path') or '', pkg.get('description') or '')
        console.print(table)
        distros = '、'.join(data['available_distros']) or '无'
        typer.echo(f"共 {len(data['packages'])} 个包；本机已安装 ROS 2：{distros}")
    except (ValueError, OSError, ET.ParseError) as error:
        fail(str(error), as_json=as_json)


@node_app.command('candidates')
def node_candidates(
    package_path: Path = typer.Argument(..., help='ROS 2 软件包目录'),
    workspace: Path | None = typer.Option(None, '--workspace', help='可选工作空间目录，用于识别同工作空间依赖包'),
    as_json: bool = typer.Option(False, '--json', help='以结构化 JSON 输出'),
):
    """静态扫描包内可注册的已有 Python/C++ ROS 2 节点文件。"""
    try:
        resolved = package_path.expanduser().resolve()
        info = bridge.package_info(resolved)
        known = _known_packages(workspace)
        candidates = bridge.dispatch('node_candidates', {'package_path': str(resolved), 'known_packages': known})
        if as_json:
            emit_json({'package': info, 'candidates': candidates})
            return
        table = Table(title=f"节点候选文件 · {info['name']} ({info['build_type']})")
        for label in ('文件', '状态', '依赖 / 原因'):
            table.add_column(label)
        for item in candidates:
            detail = '、'.join(item.get('dependencies', [])) if item['valid'] else item.get('reason', '')
            table.add_row(item['label'], '可注册' if item['valid'] else '不可注册', detail)
        console.print(table)
    except (ValueError, OSError, ET.ParseError) as error:
        fail(str(error), as_json=as_json)


@node_app.command('register-preview')
def register_preview(
    package_path: Path = typer.Argument(..., help='ROS 2 软件包目录'),
    source_path: Path = typer.Argument(..., help='已有 Python 或 C++ 节点源文件路径'),
    name: str | None = typer.Option(None, '--name', help='运行入口名称（默认取源文件名）'),
    workspace: Path | None = typer.Option(None, '--workspace', help='可选工作空间目录，用于识别同工作空间依赖包'),
    as_json: bool = typer.Option(False, '--json', help='以结构化 JSON 输出'),
):
    """生成注册已有节点的文件修改预览，不修改磁盘文件。"""
    try:
        resolved_pkg = package_path.expanduser().resolve()
        resolved_src = source_path.expanduser().resolve()
        plan = bridge.plan_registration(str(resolved_pkg), str(resolved_src), name, _known_packages(workspace))
        if as_json:
            emit_json(plan)
            return
        typer.echo(f"包：{plan['package']['name']} · 入口名：{plan['name']}")
        for note in plan.get('notes', []):
            typer.echo(f'- {note}')
        changes = plan.get('changes', [])
        if not changes:
            typer.echo('无需修改：入口与依赖已是最新状态。')
            return
        typer.echo(f'待修改文件（{len(changes)}，仅预览未写入）：')
        for change in changes:
            typer.echo(f"  {change['path']}")
    except (ValueError, OSError, SyntaxError, ET.ParseError) as error:
        fail(str(error), as_json=as_json)
