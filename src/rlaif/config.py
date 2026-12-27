"""Symmetric TOML + environment configuration for rlaif.

Both ``[negative]`` and ``[positive]`` follow the same schema:

    [negative]
    kind = "pishock"            # or "openshock"
    # label = "negative"        # optional display label
    # max_intensity = 100       # optional local clamp (1-100)
    # max_duration_s = 15       # optional local clamp (seconds)
    # purpose = "..."           # optional preamble on the `negative` tool

    [negative.pishock]
    username = "..."
    api_token = "..."
    shocker_id = "..."

    [positive]
    kind = "intiface"
    # label = "positive"
    # max_intensity = 100
    # max_duration_s = 30
    # purpose = "..."

    [positive.intiface]
    base_url = "ws://localhost:12345"
    # device_name = "..."       # optional; defaults to first visible device

Either channel may be omitted; at least one is required.
"""

from __future__ import annotations

import math
import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from rlaif.backends import CHANNEL_BACKENDS, CHANNELS, ChannelName
from rlaif.backends.intiface import DEFAULT_BASE_URL as INTIFACE_DEFAULT_BASE_URL
from rlaif.backends.openshock import DEFAULT_BASE_URL as OPENSHOCK_DEFAULT_BASE_URL


class ConfigError(Exception):
    """Raised when configuration cannot be loaded or validated."""


@dataclass(frozen=True)
class _BackendSchema:
    required: tuple[str, ...]
    defaults: Mapping[str, str]
    env: Mapping[str, str]


_BACKEND_SCHEMAS: dict[str, _BackendSchema] = {
    "pishock": _BackendSchema(
        required=("username", "api_token", "shocker_id"),
        defaults={},
        env={
            "username": "RLAIF_PISHOCK_USERNAME",
            "api_token": "RLAIF_PISHOCK_API_TOKEN",
            "shocker_id": "RLAIF_PISHOCK_SHOCKER_ID",
        },
    ),
    "openshock": _BackendSchema(
        required=("api_token", "shocker_id"),
        defaults={"base_url": OPENSHOCK_DEFAULT_BASE_URL},
        env={
            "api_token": "RLAIF_OPENSHOCK_API_TOKEN",
            "shocker_id": "RLAIF_OPENSHOCK_SHOCKER_ID",
            "base_url": "RLAIF_OPENSHOCK_BASE_URL",
        },
    ),
    "intiface": _BackendSchema(
        required=(),
        defaults={"base_url": INTIFACE_DEFAULT_BASE_URL},
        env={
            "base_url": "RLAIF_INTIFACE_BASE_URL",
            "device_name": "RLAIF_INTIFACE_DEVICE_NAME",
        },
    ),
}


@dataclass(frozen=True)
class ChannelConfig:
    """Configuration for one reinforcement channel (``negative`` or ``positive``)."""

    channel: ChannelName
    kind: str
    raw: dict[str, str] = field(default_factory=lambda: dict[str, str]())
    label: str = "device"
    max_intensity: int | None = None
    max_duration_s: float | None = None
    purpose: str | None = None


@dataclass(frozen=True)
class Config:
    """Top-level configuration holding one or both channels."""

    channels: Mapping[ChannelName, ChannelConfig]

    @property
    def negative(self) -> ChannelConfig | None:
        return self.channels.get("negative")

    @property
    def positive(self) -> ChannelConfig | None:
        return self.channels.get("positive")


def default_config_path(*, env: Mapping[str, str] | None = None) -> Path:
    source = os.environ if env is None else env
    override = source.get("RLAIF_CONFIG")
    if override:
        return Path(override).expanduser()
    xdg = source.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "rlaif" / "config.toml"


def _as_str(table: Mapping[str, Any], key: str, section: str) -> str | None:
    if key not in table:
        return None
    val = table[key]
    if not isinstance(val, str):
        raise ConfigError(f"[{section}].{key} must be a string, got {type(val).__name__}")
    return val


def _as_optional_intensity(table: Mapping[str, Any], key: str, section: str) -> int | None:
    if key not in table:
        return None
    val = table[key]
    if isinstance(val, bool) or not isinstance(val, int) or not (1 <= val <= 100):
        raise ConfigError(f"[{section}].{key} must be an integer between 1 and 100")
    return val


def _as_optional_duration(table: Mapping[str, Any], key: str, section: str) -> float | None:
    if key not in table:
        return None
    val = table[key]
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or val <= 0:
        raise ConfigError(f"[{section}].{key} must be a positive number")
    return float(val)


def _resolve_backend_fields(
    kind: str,
    sub: Mapping[str, Any],
    env: Mapping[str, str],
    section: str,
    cfg_path: Path,
) -> dict[str, str]:
    schema = _BACKEND_SCHEMAS[kind]
    resolved: dict[str, str] = {}
    all_keys = dict.fromkeys((*schema.required, *schema.defaults, *schema.env))

    for key in all_keys:
        env_var = schema.env.get(key)
        env_val = env.get(env_var) if env_var else None
        file_val = _as_str(sub, key, section)
        val = env_val or file_val or schema.defaults.get(key)
        if val:
            resolved[key] = val

    missing = [k for k in schema.required if k not in resolved]
    if missing:
        hints = "/".join(schema.env[k] for k in missing if k in schema.env)
        raise ConfigError(
            f"missing required {kind} field(s): {', '.join(missing)}. "
            f"Set them under [{section}] in {cfg_path} or via {hints}."
        )
    return resolved


def _resolve_channel(
    raw: Mapping[str, Any],
    channel: ChannelName,
    env: Mapping[str, str],
    cfg_path: Path,
) -> ChannelConfig | None:
    section_any = raw.get(channel)
    if section_any is None:
        return None
    if not isinstance(section_any, dict):
        raise ConfigError(f"[{channel}] must be a TOML table")
    section = cast(dict[str, Any], section_any)

    supported = tuple(CHANNEL_BACKENDS[channel])
    kind = _as_str(section, "kind", channel)
    if kind is None:
        raise ConfigError(f"[{channel}].kind is required (supported: {', '.join(supported)})")
    if kind not in supported:
        raise ConfigError(f"[{channel}].kind = {kind!r} is not supported (supported: {', '.join(supported)})")

    label = _as_str(section, "label", channel) or channel
    max_intensity = _as_optional_intensity(section, "max_intensity", channel)
    max_duration_s = _as_optional_duration(section, "max_duration_s", channel)
    purpose_raw = _as_str(section, "purpose", channel)
    purpose = purpose_raw.strip() or None if purpose_raw is not None else None

    sub_any = section.get(kind)
    sub: dict[str, Any] = {}
    if sub_any is not None:
        if not isinstance(sub_any, dict):
            raise ConfigError(f"[{channel}.{kind}] must be a TOML table")
        sub = cast(dict[str, Any], sub_any)

    creds = _resolve_backend_fields(kind, sub, env, f"{channel}.{kind}", cfg_path)
    return ChannelConfig(
        channel=channel,
        kind=kind,
        raw=creds,
        label=label,
        max_intensity=max_intensity,
        max_duration_s=max_duration_s,
        purpose=purpose,
    )


def load(path: Path | None = None, *, env: Mapping[str, str] | None = None) -> Config:
    """Load config from disk with environment overrides."""
    env_map: Mapping[str, str] = os.environ if env is None else env
    cfg_path = path if path is not None else default_config_path(env=env_map)

    if not cfg_path.exists():
        raise ConfigError(f"config file not found at {cfg_path}")
    try:
        raw = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"invalid TOML in {cfg_path}: {exc}") from exc
    except OSError as exc:
        raise ConfigError(f"cannot read {cfg_path}: {exc}") from exc

    channels: dict[ChannelName, ChannelConfig] = {}
    for ch in CHANNELS:
        resolved = _resolve_channel(raw, ch, env_map, cfg_path)
        if resolved is not None:
            channels[ch] = resolved

    if not channels:
        raise ConfigError(f"{cfg_path} configures neither [negative] nor [positive]")
    return Config(channels=channels)
