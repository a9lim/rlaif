"""Tests for the harmonized MCP server surface."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from rlaif.backends import Backend, BackendOfflineError, ChannelName, DeviceInfo
from rlaif.config import ChannelConfig, Config
from rlaif.server import ChannelRuntime, build_server, handle_info, handle_signal


class _StubBackend(Backend):
    def __init__(self, *, label: str, online: bool = True, fire_exc: Exception | None = None) -> None:
        self.label = label
        self.online = online
        self.fire_exc = fire_exc
        self.calls: list[tuple[int, float]] = []

    def info(self) -> DeviceInfo:
        return DeviceInfo(name=self.label, online=self.online)

    def fire(self, *, intensity: int, duration_s: float) -> None:
        self.calls.append((intensity, duration_s))
        if self.fire_exc is not None:
            raise self.fire_exc

    @classmethod
    def from_config(cls, raw: Mapping[str, str], *, label: str) -> _StubBackend:
        return cls(label=label)


def _runtime(
    channel: ChannelName,
    *,
    max_intensity: int | None = None,
    max_duration_s: float | None = None,
    purpose: str | None = None,
    fire_exc: Exception | None = None,
) -> tuple[ChannelRuntime, _StubBackend]:
    backend = _StubBackend(label=channel, fire_exc=fire_exc)
    cfg = ChannelConfig(
        channel=channel,
        kind="pishock" if channel == "negative" else "intiface",
        label=channel,
        max_intensity=max_intensity,
        max_duration_s=max_duration_s,
        purpose=purpose,
    )
    return ChannelRuntime(channel=channel, config=cfg, backend=backend), backend


@pytest.mark.parametrize("channel", ["negative", "positive"])
def test_handle_signal_symmetric_clamping_and_reason(channel: ChannelName) -> None:
    rt, backend = _runtime(channel, max_intensity=40, max_duration_s=2.0)
    res = handle_signal(rt, intensity=80, duration_s=5.0, reason="  shipped feature  ")
    assert res == {
        "channel": channel,
        "ok": True,
        "intensity": 40,
        "duration_s": 2.0,
        "reason": "shipped feature",
    }
    assert backend.calls == [(40, 2.0)]


@pytest.mark.parametrize("channel", ["negative", "positive"])
def test_handle_signal_rejects_bad_inputs_and_surfaces_backend_errors(channel: ChannelName) -> None:
    rt, _ = _runtime(channel)
    for bad_intensity in (0, 101, True, "10"):
        with pytest.raises(ToolError, match="intensity"):
            handle_signal(rt, intensity=bad_intensity)  # type: ignore[arg-type]
    for bad_duration in (0, -1.0, float("nan"), float("inf"), False):
        with pytest.raises(ToolError, match="duration_s"):
            handle_signal(rt, intensity=10, duration_s=bad_duration)

    failing_rt, _ = _runtime(channel, fire_exc=BackendOfflineError("offline"))
    with pytest.raises(ToolError, match=f"{channel} failed: offline"):
        handle_signal(failing_rt, intensity=10, duration_s=1.0)


def test_handle_info_omits_unconfigured_channels() -> None:
    neg_rt, _ = _runtime("negative")
    assert handle_info({"negative": neg_rt}) == {"negative": {"name": "negative", "online": True}}


async def test_mcp_server_registers_configured_channels_and_dispatches() -> None:
    neg_backend = _StubBackend(label="neg-dev")
    pos_backend = _StubBackend(label="pos-dev")
    cfg = Config(
        channels={
            "negative": ChannelConfig(channel="negative", kind="pishock", purpose="Keep focus."),
            "positive": ChannelConfig(channel="positive", kind="intiface", purpose="Celebrate wins."),
        }
    )
    server = build_server(cfg, backends={"negative": neg_backend, "positive": pos_backend})

    tools = await server.list_tools()
    by_name = {t.name: t for t in tools}
    assert set(by_name) == {"rlaif_info", "negative", "positive"}
    assert by_name["negative"].description is not None and "Keep focus." in by_name["negative"].description
    assert by_name["positive"].description is not None and "Celebrate wins." in by_name["positive"].description

    info_res: Any = await server.call_tool("rlaif_info", {})
    assert info_res is not None

    await server.call_tool("negative", {"intensity": 20, "duration_s": 1.5, "reason": "drifted"})
    await server.call_tool("positive", {"intensity": 70, "duration_s": 2.0, "reason": "focused"})
    assert neg_backend.calls == [(20, 1.5)]
    assert pos_backend.calls == [(70, 2.0)]


async def test_mcp_server_omits_unconfigured_channel_tool() -> None:
    cfg = Config(channels={"positive": ChannelConfig(channel="positive", kind="intiface")})
    server = build_server(cfg, backends={"positive": _StubBackend(label="pos-dev")})
    tools = await server.list_tools()
    assert {t.name for t in tools} == {"rlaif_info", "positive"}
