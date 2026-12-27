"""OpenShock backend (https://openshock.org) over REST.

Works against the public cloud at ``https://api.openshock.app`` or any
self-hosted OpenShock instance via ``base_url``.

Endpoints:
* ``GET  /1/shockers/{shocker_id}`` — device metadata
* ``POST /2/shockers/control``     — deliver pulse
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, cast

import httpx2

from rlaif.backends.base import (
    Backend,
    BackendAuthError,
    BackendError,
    BackendOfflineError,
    BackendRejectedError,
    DeviceInfo,
    truncate,
)

DEFAULT_BASE_URL: str = "https://api.openshock.app"
DURATION_MIN_MS: int = 300
DURATION_MAX_MS: int = 65535

# OpenShock's public API rejects empty User-Agent with 403.
_USER_AGENT: str = "rlaif/openshock"


class OpenShockBackend(Backend):
    """OpenShock REST API backend."""

    def __init__(
        self,
        *,
        api_token: str,
        shocker_id: str,
        base_url: str = DEFAULT_BASE_URL,
        label: str = "negative",
        timeout_s: float = 5.0,
        client: httpx2.Client | None = None,
    ) -> None:
        self.label = label
        self._shocker_id = shocker_id
        if client is not None:
            self._client = client
            self._owns_client = False
        else:
            self._client = httpx2.Client(
                base_url=base_url.rstrip("/"),
                timeout=timeout_s,
                headers={
                    "OpenShockToken": api_token,
                    "User-Agent": _USER_AGENT,
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
            )
            self._owns_client = True

    def __del__(self) -> None:  # pragma: no cover - cleanup
        try:
            if getattr(self, "_owns_client", False):
                self._client.close()
        except Exception:
            pass

    @classmethod
    def from_config(cls, raw: Mapping[str, str], *, label: str) -> OpenShockBackend:
        try:
            return cls(
                api_token=raw["api_token"],
                shocker_id=raw["shocker_id"],
                base_url=raw.get("base_url", DEFAULT_BASE_URL),
                label=label,
            )
        except KeyError as exc:
            raise ValueError(f"openshock backend missing required field: {exc.args[0]}") from exc

    def info(self) -> DeviceInfo:
        try:
            r = self._client.get(f"/1/shockers/{self._shocker_id}")
        except httpx2.RequestError as exc:
            return DeviceInfo(name=self.label, online=False, error=f"network: {type(exc).__name__}: {exc}")

        if r.status_code in (401, 403):
            return DeviceInfo(name=self.label, online=False, error=f"auth: http {r.status_code}")
        if r.status_code == 404:
            return DeviceInfo(name=self.label, online=False, error="shocker_id not found")
        if not r.is_success:
            return DeviceInfo(name=self.label, online=False, error=f"http {r.status_code}: {truncate(r.text)}")

        try:
            payload = cast(dict[str, Any], r.json())
        except ValueError as exc:
            return DeviceInfo(name=self.label, online=False, error=f"invalid json: {exc}")

        data: dict[str, Any] = (
            cast(dict[str, Any], payload["data"]) if isinstance(payload.get("data"), dict) else payload
        )
        name_any: Any = data.get("name", self.label)
        error = "device is paused" if data.get("isPaused") else None
        return DeviceInfo(
            name=str(name_any) if name_any is not None else self.label,
            online=True,
            error=error,
        )

    def fire(self, *, intensity: int, duration_s: float) -> None:
        duration_ms = max(DURATION_MIN_MS, min(DURATION_MAX_MS, int(round(duration_s * 1000))))
        body = {
            "shocks": [
                {
                    "id": self._shocker_id,
                    "type": "Shock",
                    "intensity": max(1, min(100, intensity)),
                    "duration": duration_ms,
                    "exclusive": True,
                }
            ],
            "customName": "rlaif",
        }
        try:
            r = self._client.post("/2/shockers/control", json=body)
        except httpx2.TimeoutException as exc:
            raise BackendOfflineError(f"timeout: {exc}") from exc
        except httpx2.RequestError as exc:
            raise BackendOfflineError(f"network: {type(exc).__name__}: {exc}") from exc

        if r.status_code in (401, 403):
            raise BackendAuthError(f"auth: http {r.status_code}: {truncate(r.text)}")
        if r.status_code == 404:
            raise BackendOfflineError(f"shocker not found: {truncate(r.text)}")
        if r.status_code == 412:
            raise BackendRejectedError(f"device paused: {truncate(r.text)}")
        if r.status_code in (400, 422):
            raise BackendRejectedError(f"http {r.status_code}: {truncate(r.text)}")
        if not r.is_success:
            raise BackendError(f"http {r.status_code}: {truncate(r.text)}")
