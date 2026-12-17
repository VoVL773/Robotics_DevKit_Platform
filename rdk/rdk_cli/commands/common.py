"""命令行统一 JSON 输出与错误出口；业务模块只抛异常，不终止 CLI。"""
import json

import typer

from rdk_cli import terminal as ui


def emit_json(data) -> None:
    """将结构化结果输出为可读的 UTF-8 JSON。"""
    typer.echo(json.dumps(data, ensure_ascii=False, indent=2, default=str))


def fail(message: str, *, as_json: bool = False) -> None:
    """按人类或 JSON 模式输出业务错误并以退出码 1 结束。"""
    if as_json:
        emit_json({'ok': False, 'error': message})
    else:
        ui.error(message)
    raise typer.Exit(code=1)
