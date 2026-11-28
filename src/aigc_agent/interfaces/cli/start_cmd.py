"""`agent new` —— 开始做内容，直接进对话（2026-11-28 改）。

之前它先列两条产线让人选，选完短剧却只打印一段「先去 agent chat 里说……」就退回 PowerShell
—— 人接着打的「还没有」成了一条报错的命令。现在所有问答都在对话里完成：

    agent                       进对话（开头问做哪类内容，回车跳过）
    agent new                   同上
    agent new "外卖骑手悬疑"      进对话，第一句就是这个主题
    agent new -f 剧本.txt        进对话、产线定为短剧，先让它读这份剧本
    agent new --type 抖音         进对话，产线直接定好，不再问
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import typer
from rich.console import Console

console = Console()


def first_message(topic: str = "", file: str = "") -> tuple[str, str]:
    """把 agent new 的参数换成（产线, 第一句话）。剧本文件只给路径，让模型自己读 ——
    长剧本整段塞进第一句既占窗口又容易被截断。"""
    if file:
        path = Path(file).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"找不到剧本文件：{path}")
        note = f"（补充：{topic}）" if topic else ""
        return "drama", f"我已经有剧本了，在 {path}。先读一下，告诉我下一步怎么走。{note}"
    return "", topic.strip()


def register(app: typer.Typer) -> None:
    @app.command("new")
    def new_cmd(
        topic: str = typer.Argument("", help="想做的内容，一句话（可留空，进去再说）"),
        file: str = typer.Option("", "--file", "-f", help="已有的剧本文件（短剧）"),
        line: str = typer.Option(
            "", "--type", "-t", help="产线：短剧 / 抖音 / 广告 / 设计 / 电商（不填进去再选）"
        ),
    ) -> None:
        """开始做内容：直接进对话，所有问题都在对话里问。"""
        from .main import _chat

        try:
            preset, first = first_message(topic, file)
        except FileNotFoundError as e:
            console.print(f"[red]{e}[/]")
            raise typer.Exit(1) from e
        asyncio.run(_chat(False, "main_agent", "", line=line or preset, first=first))
