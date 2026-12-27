"""Tests for IntifaceBackend with mocked core and buttplug device."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import patch

import pytest
from buttplug import ButtplugConnectorError, ButtplugDeviceError

from rlaif.backends import BackendError, BackendOfflineError, IntifaceBackend
from rlaif.backends.intiface import _intensity_to_scalar


class _FakeDevice:
    def __init__(
        self,
        name: str,
        display_name: str | None = None,
        *,
        start_exc: Exception | None = None,
        stop_exc: Exception | None = None,
    ) -> None:
        self.name = name
        self.display_name = display_name
        self.start_exc = start_exc
        self.stop_exc = stop_exc
        self.events: list[tuple[str, Any]] = []

    async def run_output(self, cmd: Any) -> None:
        self.events.append(("start", cmd))
        if self.start_exc is not None:
            raise self.start_exc

    async def stop(self) -> None:
        self.events.append(("stop", None))
        if self.stop_exc is not None:
            raise self.stop_exc


class _FakeClient:
    def __init__(self, devices: dict[int, _FakeDevice]) -> None:
        self.devices = devices
        self.connected = True


class _FakeCore:
    def __init__(self, client: _FakeClient | None = None, *, connect_exc: Exception | None = None) -> None:
        self._client = client
        self._connect_exc = connect_exc

    def get_client(self) -> Any:
        if self._connect_exc is not None:
            raise self._connect_exc
        return self._client

    def run(self, coro: Any, timeout: float = 5.0) -> Any:
        return asyncio.run(coro)


def test_intensity_to_scalar_bounds() -> None:
    assert _intensity_to_scalar(1) == 0.01
    assert _intensity_to_scalar(50) == 0.5
    assert _intensity_to_scalar(100) == 1.0


def test_info_selects_by_name_display_name_or_first() -> None:
    d1 = _FakeDevice("Lovense Lush", display_name="Lush")
    d2 = _FakeDevice("Lovense Domi", display_name="Domi")
    core: Any = _FakeCore(_FakeClient({0: d1, 1: d2}))

    assert IntifaceBackend(core=core).info().name == "Lovense Lush"
    assert IntifaceBackend(core=core, device_name="Lovense Domi").info().name == "Lovense Domi"
    assert IntifaceBackend(core=core, device_name="Domi").info().name == "Lovense Domi"

    missing = IntifaceBackend(core=core, device_name="Missing").info()
    assert missing.online is False
    assert missing.error is not None and "Missing" in missing.error


def test_info_handles_offline_gateway_and_empty_devices() -> None:
    offline_core: Any = _FakeCore(connect_exc=BackendOfflineError("unreachable"))
    info = IntifaceBackend(core=offline_core, label="positive").info()
    assert info.online is False
    assert info.error == "unreachable"

    empty_core: Any = _FakeCore(_FakeClient({}))
    info2 = IntifaceBackend(core=empty_core, label="positive").info()
    assert info2.online is False
    assert info2.error is not None and "no buttplug devices" in info2.error


def test_fire_starts_sleeps_and_stops() -> None:
    device = _FakeDevice("Domi")
    core: Any = _FakeCore(_FakeClient({0: device}))
    backend = IntifaceBackend(core=core, device_name="Domi")

    slept: list[float] = []
    with patch("rlaif.backends.intiface.time.sleep", side_effect=slept.append):
        backend.fire(intensity=60, duration_s=1.25)

    assert slept == [1.25]
    assert [e[0] for e in device.events] == ["start", "stop"]
    assert device.events[0][1].value == pytest.approx(0.6)


def test_fire_start_failure_sends_followup_stop() -> None:
    device = _FakeDevice("Domi", start_exc=ButtplugConnectorError("ws dropped"))
    core: Any = _FakeCore(_FakeClient({0: device}))
    backend = IntifaceBackend(core=core)

    with pytest.raises(BackendOfflineError):
        backend.fire(intensity=50, duration_s=1.0)
    assert [e[0] for e in device.events] == ["start", "stop"]


def test_fire_device_error_maps_to_backend_error() -> None:
    device = _FakeDevice("LED", start_exc=ButtplugDeviceError("no vibrate"))
    core: Any = _FakeCore(_FakeClient({0: device}))
    backend = IntifaceBackend(core=core)

    with pytest.raises(BackendError, match="cannot vibrate"):
        backend.fire(intensity=50, duration_s=1.0)


def test_fire_stop_failure_raises_backend_error() -> None:
    device = _FakeDevice("Domi", stop_exc=RuntimeError("socket closed"))
    core: Any = _FakeCore(_FakeClient({0: device}))
    backend = IntifaceBackend(core=core)

    with patch("rlaif.backends.intiface.time.sleep"):
        with pytest.raises(BackendError, match="may still be running"):
            backend.fire(intensity=50, duration_s=1.0)
