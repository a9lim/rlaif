"""Backend registry and shared types for negative and positive channels."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

from rlaif.backends.base import (
    Backend,
    BackendAuthError,
    BackendError,
    BackendOfflineError,
    BackendRejectedError,
    DeviceInfo,
)
from rlaif.backends.intiface import IntifaceBackend
from rlaif.backends.openshock import OpenShockBackend
from rlaif.backends.pishock import PiShockBackend

ChannelName = Literal["negative", "positive"]
CHANNELS: tuple[ChannelName, ChannelName] = ("negative", "positive")

CHANNEL_BACKENDS: dict[ChannelName, dict[str, type[Backend]]] = {
    "negative": {
        "pishock": PiShockBackend,
        "openshock": OpenShockBackend,
    },
    "positive": {
        "intiface": IntifaceBackend,
    },
}


def build_backend(
    channel: ChannelName,
    kind: str,
    raw: Mapping[str, str],
    *,
    label: str,
) -> Backend:
    """Instantiate the configured backend for ``channel``."""
    registry = CHANNEL_BACKENDS[channel]
    cls = registry.get(kind)
    if cls is None:
        supported = ", ".join(registry)
        raise ValueError(f"unknown {channel} backend {kind!r}; supported: {supported}")
    return cls.from_config(raw, label=label)


__all__ = [
    "CHANNELS",
    "CHANNEL_BACKENDS",
    "Backend",
    "BackendAuthError",
    "BackendError",
    "BackendOfflineError",
    "BackendRejectedError",
    "ChannelName",
    "DeviceInfo",
    "IntifaceBackend",
    "OpenShockBackend",
    "PiShockBackend",
    "build_backend",
]
