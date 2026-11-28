"""启动 logo：方块字对齐、窄终端退回一行（2026-11-28）。"""

from __future__ import annotations

from rich.console import Console

from aigc_agent.interfaces.cli.banner import TAGLINE, logo_lines, render


def test_方块字五行等宽():
    rows = logo_lines()
    assert len(rows) == 5 and len({len(r) for r in rows}) == 1


def test_宽终端画logo_窄终端一行():
    wide = Console(force_terminal=True, width=120, record=True, color_system=None)
    render(wide, "0.1.0")
    text = wide.export_text()
    assert "█████" in text and "SWAIGC Agent  v0.1.0" in text and TAGLINE in text
    narrow = Console(force_terminal=True, width=40, record=True, color_system=None)
    render(narrow)
    out = narrow.export_text()
    assert "█" not in out and "SWAIGC Agent" in out


def _colors(group) -> list[str]:
    out = []
    for line in group.renderables:
        out += [str(span.style) for span in line.spans if "#" in str(span.style)]
    return out


def test_水波渐变随时间流动():
    from aigc_agent.interfaces.cli.banner import frame

    a, b = _colors(frame(t=0.0)), _colors(frame(t=0.5))
    assert a and len(a) == len(b) and a != b, "颜色要随时间变"
    assert _colors(frame(t=None)) == _colors(frame(t=None)), "静态版稳定"


def test_非彩色终端不做动画():
    from aigc_agent.interfaces.cli.banner import live_banner

    c = Console(force_terminal=False, width=120, record=True)
    with live_banner(c, "0.1.0"):
        pass
    assert "SWAIGC Agent" in c.export_text()


def test_彩色终端动画结束停在最后一帧(monkeypatch):
    from aigc_agent.interfaces.cli import banner

    monkeypatch.setattr(banner, "MIN_SECONDS", 0.05)
    monkeypatch.delenv("NO_COLOR", raising=False)
    c = Console(force_terminal=True, width=120, record=True, color_system="truecolor")
    with banner.live_banner(c, "0.1.0"):
        pass
    text = c.export_text()
    assert "█████" in text and "SWAIGC Agent" in text
