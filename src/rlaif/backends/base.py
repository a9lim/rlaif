"""Shared backend interface and normalized error hierarchy.

Both the ``negative`` and ``positive`` channels speak through the same
:class:`Backend` contract so server wiring, configuration, and error handling
stay symmetric across channels.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


class BackendError(Exception):
    """Base error raised by any channel backend."""


class BackendAuthError(BackendError):
    """Credentials rejected or protocol handshake refused."""


class BackendOfflineError(BackendError):
    """Backend, gateway, or target device is unreachable or missing."""


class BackendRejectedError(BackendError):
    """Backend refused the command (paused, locked, or upstream limit exceeded)."""


@dataclass(frozen=True)
class DeviceInfo:
    """Normalized readiness snapshot returned by :meth:`Backend.info`."""

    name: str
    online: bool
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"name": self.name, "online": self.online}
        if self.error is not None:
            out["error"] = self.error
        return out


class Backend(ABC):
    """Abstract interface implemented by every negative and positive backend."""

    label: str

    @abstractmethod
    def info(self) -> DeviceInfo:
        """Probe backend metadata/reachability without firing. Never raises."""

    @abstractmethod
    def fire(self, *, intensity: int, duration_s: float) -> None:
        """Deliver a stimulus pulse. Raises a :class:`BackendError` subclass on failure."""

    @classmethod
    @abstractmethod
    def from_config(cls, raw: Mapping[str, str], *, label: str) -> Backend:
        """Build an instance from the validated channel config dict."""


def truncate(text: str, *, limit: int = 200) -> str:
    """Bound upstream error bodies so error messages stay readable."""
    if len(text) <= limit:
        return text
    return text[:limit] + "…"
