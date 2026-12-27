"""PiShock backend (https://pishock.com) over the v3 REST API.

Talks to ``https://api.pishock.com`` directly via httpx2.

Endpoints:
* ``GET  /Account``                             — resolve API key -> user id + username
* ``GET  /Share/GetShared``                     — share metadata, pause state, limits
* ``POST /Shockers/OperateByShare/{ShareCode}`` — deliver pulse (204 on success)
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, cast
from urllib.parse import quote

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

DEFAULT_BASE_URL: str = "https://api.pishock.com"
DURATION_MIN_MS: int = 16
DURATION_MAX_MS: int = 15000

_OPERATION_SHOCK: int = 0
_AGENT_NAME: str = "rlaif"
_USER_AGENT: str = "rlaif/pishock"


class PiShockBackend(Backend):
    """PiShock v3 REST API backend."""

    def __init__(
        self,
        *,
        username: str,
        api_token: str,
        shocker_id: str,
        label: str = "negative",
        base_url: str = DEFAULT_BASE_URL,
        timeout_s: float = 5.0,
        client: httpx2.Client | None = None,
    ) -> None:
        self.label = label
        self._username = username
        self._shocker_id = shocker_id
        if client is not None:
            self._client = client
            self._owns_client = False
        else:
            self._client = httpx2.Client(
                base_url=base_url.rstrip("/"),
                timeout=timeout_s,
                headers={
                    "X-PiShock-Api-Key": api_token,
                    "User-Agent": _USER_AGENT,
                    "Accept": "application/json",
                },
            )
            self._owns_client = True
        self._user_id: int | None = None
        self._account_username: str | None = None

    def __del__(self) -> None:  # pragma: no cover - cleanup
        try:
            if getattr(self, "_owns_client", False):
                self._client.close()
        except Exception:
            pass

    @classmethod
    def from_config(cls, raw: Mapping[str, str], *, label: str) -> PiShockBackend:
        try:
            return cls(
                username=raw["username"],
                api_token=raw["api_token"],
                shocker_id=raw["shocker_id"],
                label=label,
            )
        except KeyError as exc:
            raise ValueError(f"pishock backend missing required field: {exc.args[0]}") from exc

    def _account(self) -> int:
        if self._user_id is not None:
            return self._user_id
        try:
            r = self._client.get("/Account")
        except httpx2.RequestError as exc:
            raise BackendOfflineError(f"network: {type(exc).__name__}: {exc}") from exc
        if r.status_code in (401, 403):
            raise BackendAuthError(f"api.pishock.com rejected api_token (http {r.status_code})")
        if not r.is_success:
            raise BackendError(f"GET /Account: http {r.status_code}: {truncate(r.text)}")
        try:
            data = cast(dict[str, Any], r.json())
            user_id = int(data["UserId"])
        except (ValueError, KeyError, TypeError) as exc:
            raise BackendError(f"GET /Account: unexpected response: {truncate(r.text)}") from exc
        username_any: Any = data.get("Username")
        self._account_username = str(username_any) if username_any is not None else None
        self._user_id = user_id
        return user_id

    def _user_headers(self, user_id: int) -> dict[str, str]:
        return {"X-PiShock-UserId": str(user_id)}

    def info(self) -> DeviceInfo:
        try:
            user_id = self._account()
        except BackendError as exc:
            return DeviceInfo(name=self.label, online=False, error=str(exc))

        try:
            r = self._client.get("/Share/GetShared", headers=self._user_headers(user_id))
        except httpx2.RequestError as exc:
            return DeviceInfo(name=self.label, online=False, error=f"network: {type(exc).__name__}: {exc}")
        if r.status_code in (401, 403):
            return DeviceInfo(name=self.label, online=False, error=f"auth: http {r.status_code}")
        if not r.is_success:
            return DeviceInfo(name=self.label, online=False, error=f"http {r.status_code}: {truncate(r.text)}")
        try:
            shares_any: Any = r.json()
        except ValueError as exc:
            return DeviceInfo(name=self.label, online=False, error=f"invalid json: {exc}")
        shares: list[Any] = cast(list[Any], shares_any) if isinstance(shares_any, list) else []

        wanted = self._shocker_id.strip().casefold()
        share: dict[str, Any] | None = None
        for entry in shares:
            if isinstance(entry, dict):
                entry_d = cast(dict[str, Any], entry)
                if str(entry_d.get("ShareCode", "")).strip().casefold() == wanted:
                    share = entry_d
                    break
        if share is None:
            return DeviceInfo(
                name=self.label,
                online=False,
                error="share code not found in claimed shares (GET /Share/GetShared)",
            )

        problems: list[str] = []
        if (
            self._account_username is not None
            and self._account_username.casefold() != self._username.strip().casefold()
        ):
            problems.append(f"api_token belongs to PiShock user {self._account_username!r}, not {self._username!r}")
        if share.get("IsV3") is False:
            problems.append("hub is not on V3 firmware")
        if share.get("CanShock") is False:
            problems.append("share does not allow shock")
        if share.get("Locked"):
            problems.append("share is locked")
        if share.get("Paused") or share.get("SharePaused"):
            problems.append("share or device is paused")

        name_any: Any = share.get("Name")
        return DeviceInfo(
            name=str(name_any) if name_any else self.label,
            online=True,
            error="; ".join(problems) or None,
        )

    def fire(self, *, intensity: int, duration_s: float) -> None:
        user_id = self._account()
        duration_ms = max(DURATION_MIN_MS, min(DURATION_MAX_MS, int(round(duration_s * 1000))))
        body = {
            "AgentName": _AGENT_NAME,
            "Operation": _OPERATION_SHOCK,
            "Intensity": max(1, min(100, intensity)),
            "Duration": duration_ms,
            "IntensityAsPercentage": False,
        }
        try:
            r = self._client.post(
                f"/Shockers/OperateByShare/{quote(self._shocker_id, safe='')}",
                json=body,
                headers=self._user_headers(user_id),
            )
        except httpx2.TimeoutException as exc:
            raise BackendOfflineError(f"timeout: {exc}") from exc
        except httpx2.RequestError as exc:
            raise BackendOfflineError(f"network: {type(exc).__name__}: {exc}") from exc

        status = r.status_code
        if status in (401, 403):
            raise BackendAuthError(f"auth: http {status}: {truncate(r.text)}")
        if status == 404:
            raise BackendOfflineError(f"share not found: {truncate(r.text)}")
        if status == 405:
            raise BackendRejectedError(f"share does not allow operation: {truncate(r.text)}")
        if status == 406:
            raise BackendRejectedError("hub is not on V3 firmware")
        if status == 410:
            raise BackendRejectedError(f"share is locked: {truncate(r.text)}")
        if status in (412, 416):
            what = "intensity" if status == 412 else "duration"
            raise BackendRejectedError(f"{what} exceeds share limit: {truncate(r.text)}")
        if status == 503:
            raise BackendRejectedError(f"share or device paused: {truncate(r.text)}")
        if not r.is_success:
            raise BackendError(f"http {status}: {truncate(r.text)}")
