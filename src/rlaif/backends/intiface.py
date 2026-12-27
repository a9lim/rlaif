"""Intiface Central (buttplug.io v4) backend over WebSocket.

Bridges the async ``buttplug`` client onto a daemon asyncio loop so sync MCP
tool handlers can drive it directly. Because Buttplug actuators stay on until
explicitly stopped, :meth:`IntifaceBackend.fire` sleeps for ``duration_s`` and
sends ``device.stop()``, backed by best-effort ``atexit`` and signal handlers
that call ``stop_all_devices()`` on process exit.
"""

from __future__ import annotations

import asyncio
import atexit
import os
import signal
import threading
import time
from collections.abc import Mapping
from typing import Any

from buttplug import (
    ButtplugClient,
    ButtplugConnectorError,
    ButtplugDevice,
    ButtplugDeviceError,
    ButtplugError,
    ButtplugHandshakeError,
    DeviceOutputCommand,
    OutputType,
)

from rlaif.backends.base import (
    Backend,
    BackendAuthError,
    BackendError,
    BackendOfflineError,
    DeviceInfo,
)

DEFAULT_BASE_URL: str = "ws://localhost:12345"

_SCAN_GRACE_S: float = 0.5
_RPC_TIMEOUT_S: float = 5.0
_SHUTDOWN_TIMEOUT_S: float = 2.0
_CLIENT_NAME: str = "rlaif"


class _IntifaceCore:
    """Owns the background asyncio loop and WebSocket client."""

    def __init__(self, base_url: str) -> None:
        self._base_url = base_url
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._loop.run_forever,
            daemon=True,
            name="rlaif-intiface-loop",
        )
        self._thread.start()
        self._client: ButtplugClient | None = None
        self._connect_lock = threading.Lock()
        self._shutdown_started = False
        atexit.register(self._emergency_stop)
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(sig, self._on_signal)
            except (ValueError, OSError):
                pass

    def run(self, coro: Any, timeout: float = _RPC_TIMEOUT_S) -> Any:
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        try:
            return future.result(timeout=timeout)
        except TimeoutError:
            future.cancel()
            raise

    async def _connect_async(self) -> ButtplugClient:
        client = ButtplugClient(_CLIENT_NAME)
        await client.connect(self._base_url)
        await client.start_scanning()
        await asyncio.sleep(_SCAN_GRACE_S)
        try:
            await client.stop_scanning()
        except ButtplugError:
            pass
        return client

    def get_client(self) -> ButtplugClient:
        with self._connect_lock:
            if self._client is not None and self._client.connected:
                return self._client
            try:
                client = self.run(self._connect_async())
            except ButtplugHandshakeError as exc:
                raise BackendAuthError(f"intiface handshake refused: {exc}") from exc
            except (ButtplugConnectorError, ConnectionError, OSError) as exc:
                raise BackendOfflineError(f"intiface unreachable at {self._base_url}: {exc}") from exc
            except Exception as exc:
                raise BackendError(f"intiface connect failed: {type(exc).__name__}: {exc}") from exc
            self._client = client
            return client

    def _on_signal(self, signum: int, frame: Any) -> None:
        self._emergency_stop()
        signal.signal(signum, signal.SIG_DFL)
        os.kill(os.getpid(), signum)

    def _emergency_stop(self) -> None:
        if self._shutdown_started:
            return
        self._shutdown_started = True
        client = self._client
        if client is None:
            return
        try:
            if client.connected:
                self.run(client.stop_all_devices(), timeout=_SHUTDOWN_TIMEOUT_S)
        except Exception:
            pass
        try:
            if client.connected:
                self.run(client.disconnect(), timeout=_SHUTDOWN_TIMEOUT_S)
        except Exception:
            pass
        try:
            self._loop.call_soon_threadsafe(self._loop.stop)
        except Exception:
            pass


def _intensity_to_scalar(intensity: int) -> float:
    return max(0.01, min(1.0, intensity / 100.0))


class IntifaceBackend(Backend):
    """Intiface Central / buttplug.io backend."""

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_BASE_URL,
        device_name: str | None = None,
        label: str = "positive",
        core: _IntifaceCore | None = None,
    ) -> None:
        self.label = label
        self._device_name = device_name
        self._core = core if core is not None else _IntifaceCore(base_url)
        # Serialize bursts on this device so an earlier call's stop() does not
        # cut off a later overlapping call.
        self._fire_lock = threading.Lock()

    @classmethod
    def from_config(cls, raw: Mapping[str, str], *, label: str) -> IntifaceBackend:
        return cls(
            base_url=raw.get("base_url", DEFAULT_BASE_URL),
            device_name=raw.get("device_name") or None,
            label=label,
        )

    def _select_device(self, client: ButtplugClient) -> ButtplugDevice:
        devices = client.devices
        if not devices:
            raise BackendOfflineError("no buttplug devices visible; start Intiface Central and pair your device first")
        if self._device_name is not None:
            visible: list[str] = []
            for d in devices.values():
                if d.name == self._device_name or d.display_name == self._device_name:
                    return d
                visible.append(d.name)
            raise BackendOfflineError(f"device {self._device_name!r} not found; intiface sees: {visible}")
        return next(iter(devices.values()))

    def info(self) -> DeviceInfo:
        try:
            client = self._core.get_client()
            device = self._select_device(client)
        except BackendError as exc:
            return DeviceInfo(name=self.label, online=False, error=str(exc))
        return DeviceInfo(name=device.name, online=True)

    def fire(self, *, intensity: int, duration_s: float) -> None:
        with self._fire_lock:
            client = self._core.get_client()
            device = self._select_device(client)
            start_cmd = DeviceOutputCommand(OutputType.VIBRATE, _intensity_to_scalar(intensity))
            try:
                self._core.run(device.run_output(start_cmd))
            except Exception as exc:
                try:
                    self._core.run(device.stop())
                except Exception as stop_exc:
                    raise BackendError(
                        f"start failed ({type(exc).__name__}: {exc}) and follow-up stop failed "
                        f"({type(stop_exc).__name__}: {stop_exc}); device {device.name!r} may be running"
                    ) from exc
                if isinstance(exc, ButtplugConnectorError):
                    raise BackendOfflineError(f"intiface dropped during start: {exc}") from exc
                if isinstance(exc, ButtplugDeviceError):
                    raise BackendError(f"device {device.name!r} cannot vibrate: {exc}") from exc
                raise BackendError(f"intiface start failed: {type(exc).__name__}: {exc}") from exc

            time.sleep(duration_s)

            try:
                self._core.run(device.stop())
            except Exception as exc:
                raise BackendError(
                    f"explicit stop failed ({type(exc).__name__}: {exc}); device {device.name!r} may still be running"
                ) from exc
