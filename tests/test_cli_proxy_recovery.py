"""代理改好后续跑原轮次；自检能显示底层故障且不会泄漏代理密码。"""

from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx2 as httpx
import pytest
import typer
from openai import APIConnectionError
from rich.console import Console

from aigc_agent.envdetect import EnvReport
from aigc_agent.harness.events.bus import EventBus
from aigc_agent.harness.execution.loop import LoopResult, StopReason
from aigc_agent.interfaces.cli import main
from tests.test_net_resilience import _gateway


async def test_retry_refreshes_before_resuming_original_turn(monkeypatch):
    calls = []
    turn = object()
    result = object()

    def reload():
        calls.append("reload")
        return EnvReport(proxy="http://user:secret@localhost:7897")

    async def refresh():
        calls.append("refresh")

    async def resume(original):
        assert original is turn
        calls.append("resume")
        return result

    console = Console(record=True, width=160)
    monkeypatch.setattr(main, "console", console)
    monkeypatch.setattr(main, "reload_proxy_settings", reload)
    agent = SimpleNamespace(
        gateway=SimpleNamespace(refresh_connections=refresh),
        loop=SimpleNamespace(continue_turn=resume),
    )
    board = SimpleNamespace(running=nullcontext)
    assert await main._resume_with_fresh_connection(agent, board, turn) is result
    assert calls == ["reload", "refresh", "resume"]
    output = console.export_text()
    assert "localhost:7897" in output and "secret" not in output and "user" not in output


async def test_automatic_retry_also_refreshes_connection(monkeypatch):
    sleep = AsyncMock()
    resume = AsyncMock(return_value="continued")
    monkeypatch.setattr(main.asyncio, "sleep", sleep)
    monkeypatch.setattr(main, "_resume_with_fresh_connection", resume)
    agent, board, turn = object(), object(), object()
    assert await main._retry_after(20, agent, board, turn) == "continued"
    sleep.assert_awaited_once_with(20)
    resume.assert_awaited_once_with(agent, board, turn)


@pytest.mark.parametrize("error", [PermissionError("locked"), UnicodeError("bad encoding")])
async def test_unreadable_proxy_file_preserves_auto_retry_turn(monkeypatch, error):
    turn = object()
    result = LoopResult(
        text="connection failed", turn=turn, iterations=1,
        stop_reason=StopReason.ERROR, error_kind="connection",
    )
    agent = SimpleNamespace(
        gateway=SimpleNamespace(refresh_connections=AsyncMock()),
        loop=SimpleNamespace(pending_review=None, continue_turn=AsyncMock()),
    )
    board = SimpleNamespace(running=nullcontext)

    def reload():
        raise error

    async def watched(hub, coro):
        return await coro

    monkeypatch.setattr(main, "reload_proxy_settings", reload)
    monkeypatch.setattr(main, "_watched", watched)
    monkeypatch.setattr(main.asyncio, "sleep", AsyncMock())
    assert await main._run_tail(agent, board, object(), result) is result
    agent.gateway.refresh_connections.assert_not_awaited()
    agent.loop.continue_turn.assert_not_awaited()


def test_connection_diagnostic_handles_cycles_without_exposing_secrets():
    error = APIConnectionError(request=httpx.Request("GET", "https://example.com"))
    cause = httpx.ProxyError("http://user:password@localhost:7897?token=secret")
    error.__cause__ = cause
    cause.__context__ = error
    detail = main._connection_cause(error)
    assert detail == "APIConnectionError → ProxyError；代理握手失败，请检查代理客户端与上游节点"


@pytest.mark.parametrize("failure", ["proxy", "timeout"])
async def test_doctor_reports_cause_and_closes_after_failure(monkeypatch, failure):
    gateway, _ = _gateway(EventBus())
    error = APIConnectionError(request=httpx.Request("GET", "https://example.com"))
    error.__cause__ = httpx.ProxyError("http://user:password@localhost:7897")
    gateway.list_models_for = AsyncMock(side_effect=error)
    close = AsyncMock()
    agent = SimpleNamespace(
        media_priced=True,
        setup=AsyncMock(),
        registry=SimpleNamespace(catalog=lambda: []),
        mcp=None,
        gateway=gateway,
        aclose=close,
    )
    console = Console(record=True, width=180)
    monkeypatch.setattr(main, "console", console)
    monkeypatch.setattr(main, "load_dotenv", lambda: [])
    monkeypatch.setattr(main, "detect", lambda: EnvReport(
        proxy="http://user:password@localhost:7897", proxy_source=".env 的 HTTPS_PROXY"
    ))
    monkeypatch.setattr(main.ModelsConfig, "load", lambda path: gateway.config)
    monkeypatch.setattr(main.Agent, "create", lambda: agent)
    if failure == "timeout":
        async def timed_out(coro, timeout):  # noqa: ASYNC109 - 模拟 asyncio.wait_for 的签名
            assert timeout == 15
            coro.close()
            raise TimeoutError
        monkeypatch.setattr(main.asyncio, "wait_for", timed_out)

    with pytest.raises(typer.Exit) as exc:
        await main._doctor()
    assert exc.value.exit_code == 1
    close.assert_awaited_once()
    output = console.export_text()
    assert "localhost:7897" in output and ".env 的 HTTPS_PROXY" in output
    assert "password" not in output
    assert ("ProxyError" if failure == "proxy" else "15 秒") in output


@pytest.mark.parametrize("proxy, expected", [
    ("http://user:secret@[::1]:7897/path?token=hidden", "http://[::1]:7897"),
    ("http://localhost:bad", "代理地址格式无效，请检查 .env"),
    ("localhost:7897", "代理地址格式无效，请检查 .env"),
])
def test_proxy_display_redacts_credentials(proxy, expected):
    assert main._proxy_endpoint(proxy) == expected
