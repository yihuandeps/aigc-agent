"""代理修正可以在同一进程生效，且不覆盖外部配置或打断在途请求。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.request import getproxies_environment

import httpx2 as httpx
import pytest

from aigc_agent import envdetect
from aigc_agent.harness.events.bus import EventBus
from aigc_agent.harness.model.config import ModelsConfig, ProviderConfig, TextConfig
from aigc_agent.harness.model.gateway import ModelGateway


@pytest.fixture
def proxy_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in envdetect._PROXY_KEYS:
        for key in (name, name.lower()):
            # 即便测试前不存在，也让 monkeypatch 记住这个状态，清理 detect 新注入的值。
            monkeypatch.setenv(key, "fixture-placeholder")
            monkeypatch.delenv(key)
    monkeypatch.setattr(envdetect, "_managed_proxies", {})
    monkeypatch.setattr(envdetect, "_external_proxy_overrides", set())
    monkeypatch.setattr(envdetect, "_CLAUDE_SETTINGS", [])
    monkeypatch.setattr(envdetect, "PROJECT_ROOT", tmp_path)
    return tmp_path / ".env"


def test_reload_updates_owned_proxy_without_reloading_keys(
    proxy_env: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("KIMI_API_KEY", "fixture-placeholder")
    monkeypatch.delenv("KIMI_API_KEY")
    monkeypatch.delenv("NEW_SECRET", raising=False)
    proxy_env.write_text(
        "HTTPS_PROXY=http://127.0.0.1:1001\nKIMI_API_KEY=original\n", encoding="utf-8",
    )
    before = envdetect.detect()
    assert before.proxy_source == ".env 的 HTTPS_PROXY"
    proxy_env.write_text(
        "HTTPS_PROXY=http://127.0.0.1:1002\nKIMI_API_KEY=changed\nNEW_SECRET=unused\n",
        encoding="utf-8",
    )

    report = envdetect.reload_proxy_settings()

    assert report.proxy == "http://127.0.0.1:1002"
    assert report.dotenv_loaded == ["HTTPS_PROXY"]
    assert os.environ["KIMI_API_KEY"] == "original"
    assert "NEW_SECRET" not in os.environ
    assert envdetect.reload_proxy_settings().proxy == report.proxy


def test_reload_preserves_startup_environment_override(
    proxy_env: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://external:1001")
    proxy_env.write_text("HTTPS_PROXY=http://dotenv:1002\n", encoding="utf-8")
    envdetect.detect()
    proxy_env.write_text("HTTPS_PROXY=http://dotenv:1003\n", encoding="utf-8")

    report = envdetect.reload_proxy_settings()

    assert report.proxy == "http://external:1001"
    assert report.proxy_source == "环境变量 HTTPS_PROXY"


@pytest.mark.parametrize("name", ["HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "NO_PROXY"])
@pytest.mark.parametrize("external_uppercase", [False, True])
def test_case_sensitive_proxy_aliases_preserve_external_priority(
    proxy_env: Path, monkeypatch: pytest.MonkeyPatch, name: str, external_uppercase: bool,
) -> None:
    # 在 Windows 上也覆盖 Linux/macOS 的大小写敏感环境变量语义。
    monkeypatch.setattr(os, "environ", dict(os.environ))
    monkeypatch.setattr(envdetect, "_env_key", lambda key: key)
    external = name if external_uppercase else name.lower()
    dotenv = name.lower() if external_uppercase else name
    os.environ[external] = "external.example"
    proxy_env.write_text(f"{dotenv}=dotenv.example\n", encoding="utf-8")

    envdetect.detect(auto_proxy=False)
    proxy_env.write_text(f"{dotenv}=changed.example\n", encoding="utf-8")
    envdetect.reload_proxy_settings(auto_proxy=False)

    assert os.environ[external] == "external.example"
    assert dotenv not in os.environ
    assert getproxies_environment()[name.removesuffix("_PROXY").lower()] == "external.example"


@pytest.mark.parametrize("external_value", ["http://external:1003", None])
def test_runtime_override_protects_other_case_alias_during_reload(
    proxy_env: Path, monkeypatch: pytest.MonkeyPatch, external_value: str | None,
) -> None:
    monkeypatch.setattr(os, "environ", dict(os.environ))
    monkeypatch.setattr(envdetect, "_env_key", lambda key: key)
    proxy_env.write_text("HTTPS_PROXY=http://dotenv:1001\n", encoding="utf-8")
    envdetect.detect(auto_proxy=False)
    if external_value is None:
        del os.environ["HTTPS_PROXY"]
    else:
        os.environ["HTTPS_PROXY"] = external_value
    proxy_env.write_text("https_proxy=http://dotenv:1002\n", encoding="utf-8")

    for _ in range(2):
        envdetect.reload_proxy_settings(auto_proxy=False)
        assert os.environ.get("HTTPS_PROXY") == external_value
        assert "https_proxy" not in os.environ


@pytest.mark.parametrize("external_value", ["http://external:1003", None])
def test_reload_preserves_runtime_external_change(
    proxy_env: Path, monkeypatch: pytest.MonkeyPatch, external_value: str | None,
) -> None:
    proxy_env.write_text("HTTPS_PROXY=http://dotenv:1001\n", encoding="utf-8")
    envdetect.detect()
    if external_value is None:
        monkeypatch.delenv("HTTPS_PROXY")
    else:
        monkeypatch.setenv("HTTPS_PROXY", external_value)
    proxy_env.write_text("HTTPS_PROXY=http://dotenv:1002\n", encoding="utf-8")

    for _ in range(2):
        envdetect.reload_proxy_settings()
        assert os.environ.get("HTTPS_PROXY") == external_value


@pytest.mark.parametrize("delete_file", [False, True])
def test_removing_dotenv_proxy_removes_stale_environment(
    proxy_env: Path, delete_file: bool,
) -> None:
    proxy_env.write_text(
        "HTTPS_PROXY=http://dotenv:1001\nHTTP_PROXY=http://dotenv:1001\nNO_PROXY=example.com\n",
        encoding="utf-8",
    )
    envdetect.detect()
    if delete_file:
        proxy_env.unlink()
    else:
        proxy_env.write_text("# proxies removed\n", encoding="utf-8")

    report = envdetect.reload_proxy_settings()

    assert report.proxy is None
    assert all(name not in os.environ for name in envdetect._PROXY_KEYS)


def test_reload_replaces_auto_detected_proxy_and_can_return_to_fallback(
    proxy_env: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = proxy_env.parent / "settings.json"
    settings.write_text(json.dumps({"env": {"HTTPS_PROXY": "http://claude:1001"}}))
    monkeypatch.setattr(envdetect, "_CLAUDE_SETTINGS", [settings])
    assert envdetect.detect().proxy == "http://claude:1001"
    proxy_env.write_text("HTTPS_PROXY=http://dotenv:1002\n", encoding="utf-8")

    assert envdetect.reload_proxy_settings().proxy == "http://dotenv:1002"
    assert "HTTP_PROXY" not in os.environ
    settings.write_text(json.dumps({"env": {"HTTPS_PROXY": "http://claude:1003"}}))
    proxy_env.unlink()
    assert envdetect.reload_proxy_settings().proxy == "http://claude:1003"


def _gateway() -> tuple[ModelGateway, ProviderConfig]:
    provider = ProviderConfig(
        key="p", model="m", api_key="test-key", base_url="https://api.example.com/v1",
    )
    config = ModelsConfig(text=TextConfig(providers={"p": provider}, roles={"main_agent": "p"}))
    return ModelGateway(config, EventBus()), provider


async def test_gateway_honors_no_proxy_without_disabling_proxy_for_other_hosts(
    proxy_env: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1001")
    monkeypatch.setenv("NO_PROXY", "api.example.com,localhost")
    gateway, provider = _gateway()
    client = gateway._client(provider)._client
    try:
        assert client._transport_for_url(httpx.URL(provider.base_url)) is client._transport
        other = httpx.URL("https://other.example")
        assert client._transport_for_url(other) is not client._transport
    finally:
        await gateway.close()


@pytest.mark.parametrize("lowercase", [False, True])
async def test_gateway_keeps_http_and_https_proxy_routes_separate(
    proxy_env: Path, monkeypatch: pytest.MonkeyPatch, lowercase: bool,
) -> None:
    for name, value in {
        "HTTP_PROXY": "http://127.0.0.1:1001",
        "HTTPS_PROXY": "http://127.0.0.1:1002",
        "NO_PROXY": "localhost",
    }.items():
        monkeypatch.setenv(name.lower() if lowercase else name, value)
    gateway, provider = _gateway()
    client = gateway._client(provider)._client
    try:
        for scheme, port in (("http", 1001), ("https", 1002)):
            transport = client._transport_for_url(httpx.URL(f"{scheme}://api.example.com"))
            assert transport._pool._proxy_url.port == port
        assert envdetect.detect().proxy == "http://127.0.0.1:1002"
    finally:
        await gateway.close()


async def test_report_and_gateway_follow_lowercase_proxy_override(
    proxy_env: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1001")
    monkeypatch.setenv("https_proxy", "http://127.0.0.1:1002")
    gateway, provider = _gateway()
    client = gateway._client(provider)._client
    try:
        transport = client._transport_for_url(httpx.URL(provider.base_url))
        assert transport._pool._proxy_url.port == 1002
        assert envdetect.detect().proxy == "http://127.0.0.1:1002"
    finally:
        await gateway.close()


async def test_refresh_uses_new_environment_and_preserves_inflight_clients_until_close(
    proxy_env: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1001")
    gateway, provider = _gateway()
    original = gateway._client(provider)
    url = httpx.URL(provider.base_url)
    assert original._client._transport_for_url(url) is not original._client._transport
    monkeypatch.setenv("NO_PROXY", "*")

    await gateway.refresh_connections()
    current = gateway._client(provider)

    assert current is not original
    assert not original.is_closed(), "刷新不能关闭仍被后台任务使用的客户端"
    assert current._client._transport_for_url(url) is current._client._transport
    assert gateway._client(provider) is current
    await gateway.close()
    assert original.is_closed() and current.is_closed()
    assert not gateway._clients and not gateway._retired_clients
