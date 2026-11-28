"""启动 logo（2026-11-28）：方块字「SWAIGC」+ 渐变色 + 一行副标题。

终端太窄（< 60 列）或不是交互终端时退回一行标题，不让方块字折行成一堆乱码。
"""

from __future__ import annotations

import math
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager

from rich.console import Console, Group
from rich.live import Live
from rich.text import Text

# 每个字母 5 行，用 █ 和空格画；字母之间空两列
_GLYPHS: dict[str, list[str]] = {
    "S": [" ████", "█    ", " ███ ", "    █", "████ "],
    "W": ["█   █", "█   █", "█ █ █", "██ ██", "█   █"],
    "A": [" ███ ", "█   █", "█████", "█   █", "█   █"],
    "I": ["███", " █ ", " █ ", " █ ", "███"],
    "G": [" ████", "█    ", "█  ██", "█   █", " ████"],
    "C": [" ████", "█    ", "█    ", "█    ", " ████"],
}
WORD = "SWAIGC"

# 从左到右的渐变：青 → 蓝 → 紫 → 品红
_GRADIENT = ("#22d3ee", "#38bdf8", "#60a5fa", "#818cf8", "#a78bfa", "#c084fc", "#e879f9")

TAGLINE = "懂你、懂创作的内容搭子"
SUBTITLE = "短剧 · 抖音短视频 · 广告 · 设计 · 电商"


def logo_lines(word: str = WORD) -> list[str]:
    rows = ["", "", "", "", ""]
    for i, ch in enumerate(word):
        glyph = _GLYPHS[ch]
        for r in range(5):
            rows[r] += ("  " if i else "") + glyph[r]
    return rows


# 渐变色停靠点（RGB）：青 → 天蓝 → 蓝 → 靛 → 紫 → 品红，插值出连续色
_STOPS = [tuple(int(c[i : i + 2], 16) for i in (1, 3, 5)) for c in _GRADIENT]

# 动画：启动装配的那几秒里，颜色像水波一样斜着流过 logo；装配完停在最后一帧
FPS = 24
MIN_SECONDS = 1.6  # 装配太快也至少流动这么久，否则一闪而过看不到


def _color_at(pos: float) -> str:
    """pos ∈ [0,1) 映射到渐变色，首尾相接（ping-pong），流动时没有接缝。"""
    p = 0.5 - 0.5 * math.cos(2 * math.pi * (pos % 1.0))
    f = p * (len(_STOPS) - 1)
    i = min(int(f), len(_STOPS) - 2)
    t = f - i
    a, b = _STOPS[i], _STOPS[i + 1]
    r, g, bl = (round(a[k] + (b[k] - a[k]) * t) for k in range(3))
    return f"#{r:02x}{g:02x}{bl:02x}"


def _wave_row(line: str, y: int, width: int, t: float | None) -> Text:
    """一行方块字着色。t=None 静态（从左到右渐变）；否则按时间流动 + 水波起伏。"""
    out = Text()
    for x, ch in enumerate(line):
        if ch == " ":
            out.append(ch)
            continue
        base = x / max(1, width) * 0.5
        if t is None:
            pos = base
        else:
            # 斜向流动（-t*0.35）+ 两层正弦叠出水波纹：横向的涟漪随行数错相位
            ripple = 0.06 * math.sin(x * 0.45 + y * 0.9 - t * 5.0)
            ripple += 0.04 * math.sin(x * 0.17 - y * 0.6 + t * 3.1)
            pos = base + y * 0.035 - t * 0.35 + ripple
        out.append(ch, style=f"bold {_color_at(pos)}")
    return out


def _side(version: str) -> list[Text]:
    ver = f"  v{version}" if version else ""
    return [
        Text.assemble(("SWAIGC Agent", "bold"), (ver, "dim")),
        Text(TAGLINE, style="#c4b5fd"),
        Text(""),
        Text(SUBTITLE, style="dim"),
        Text(""),
    ]


def frame(version: str = "", t: float | None = None) -> Group:
    rows = logo_lines()
    width = max(len(r) for r in rows)
    lines = [
        Text("  ") + _wave_row(row, y, width, t) + Text("    ") + extra
        for y, (row, extra) in enumerate(zip(rows, _side(version), strict=True))
    ]
    for ln in lines:
        ln.no_wrap = True
        ln.overflow = "crop"
    return Group(Text(""), *lines, Text(""))


def _fits(console: Console) -> bool:
    width = max(len(r) for r in logo_lines())
    return console.is_terminal and console.width >= width + 30


def _one_line(console: Console, version: str) -> None:
    ver = f"  v{version}" if version else ""
    console.print(
        Text.assemble(("✦ SWAIGC Agent", "bold #a78bfa"), (f"{ver}  {TAGLINE}", "dim"))
    )


def render(console: Console, version: str = "") -> None:
    """静态版（测试、非交互终端用）。"""
    if not _fits(console):
        _one_line(console, version)
        return
    console.print(frame(version))


@contextmanager
def live_banner(console: Console, version: str = "") -> Iterator[None]:
    """with live_banner(console): 装配 agent —— 期间 logo 流动，退出时停在当前一帧。

    装配过程里 console.print 的提示照常显示在 logo 下方（rich Live 会把它们排到上面）。
    窄终端 / 非交互终端 / 设了 NO_COLOR 时不做动画，直接出静态版。
    """
    if not _fits(console) or os.environ.get("NO_COLOR") or console.color_system is None:
        render(console, version)
        yield
        return
    start = time.monotonic()
    with Live(
        get_renderable=lambda: frame(version, time.monotonic() - start),
        console=console,
        refresh_per_second=FPS,
        transient=False,
    ):
        try:
            yield
        finally:
            left = MIN_SECONDS - (time.monotonic() - start)
            if left > 0:
                time.sleep(left)
