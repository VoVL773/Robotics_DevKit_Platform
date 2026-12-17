"""CLI 装配入口：项目创建向导与脚本命令，保留旧管理命令兼容。"""
import typer
from rdk_cli.cli_locale import ChineseTyper

from rdk_cli.commands.common import fail
from rdk_cli.commands.environments import app as env_app, doctor
from rdk_cli.commands.projects import app as project_app
from rdk_cli.commands.ros import app as ros_app
from rdk_cli.commands.templates import app as template_app
from rdk_cli.commands.theme import app as theme_app
from rdk_cli.commands.workspace import node_app, workspace_app
from rdk_cli.version import cli_version

app = ChineseTyper(help='robot-cli：从已安装模板创建项目。模板及运行环境管理请使用 rdk-desktop。')
app.add_typer(template_app, name='template', hidden=True)
app.add_typer(project_app, name='project')
app.add_typer(workspace_app, name='workspace')
app.add_typer(node_app, name='node')
app.add_typer(ros_app, name='ros')
app.add_typer(env_app, name='env', hidden=True)
app.add_typer(theme_app, name='theme', hidden=True)
app.command('doctor')(doctor)


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    version: bool = typer.Option(False, '--version', help='显示 CLI 版本'),
    wizard: bool = typer.Option(False, '--wizard', help='进入项目创建向导（默认行为）'),
):
    if version:
        typer.echo(f'robot-cli {cli_version()}')
        raise typer.Exit()
    if ctx.invoked_subcommand is None:
        import sys
        if not wizard and not sys.stdin.isatty():
            fail('项目向导需要交互式终端；脚本请使用 project create，或通过 --wizard 提供输入。')
        from rdk_cli.wizard import interactive_wizard
        interactive_wizard(creation_only=True)


if __name__ == '__main__':
    app()
