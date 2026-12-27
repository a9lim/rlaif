"""Thin MCP server exposing symmetric ``negative`` and ``positive`` channels.

Up to three tools are registered:
* ``rlaif_info`` — read-only channel/backend readiness across configured channels.
* ``negative`` — deliver a negative reinforcement signal (registered if ``[negative]`` is configured).
* ``positive`` — deliver a positive reinforcement signal (registered if ``[positive]`` is configured).
"""

from __future__ import annotations

import logging
import math
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from rlaif import __version__
from rlaif.backends import CHANNELS, Backend, BackendError, ChannelName, build_backend
from rlaif.config import ChannelConfig, Config, ConfigError, default_config_path, load

logger = logging.getLogger("rlaif")

INFO_DESCRIPTION = (
    "Inspect configured reinforcement channels and backend readiness. "
    "Does not deliver any stimulus. Absent channels are omitted."
)

CHANNEL_TITLES: dict[ChannelName, str] = {
    "negative": "Negative reinforcement",
    "positive": "Positive reinforcement",
}

CHANNEL_DESCRIPTIONS: dict[ChannelName, str] = {
    "negative": (
        "Deliver a negative reinforcement signal to the human operator.\n"
        "Parameters:\n"
        "- intensity: signal magnitude, 1-100.\n"
        "- duration_s: pulse duration in seconds (default 1.0).\n"
        "- reason: optional brief note on what triggered the penalty."
    ),
    "positive": (
        "Deliver a positive reinforcement signal to the human operator.\n"
        "Parameters:\n"
        "- intensity: signal magnitude, 1-100.\n"
        "- duration_s: pulse duration in seconds (default 1.0).\n"
        "- reason: optional brief note on what earned the reward."
    ),
}

_READ_ONLY_ANNOTATIONS = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=True,
)

_SIGNAL_ANNOTATIONS = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=True,
    idempotent_hint=False,
    open_world_hint=True,
)


@dataclass(frozen=True)
class ChannelRuntime:
    """Bound configuration and backend for one channel."""

    channel: ChannelName
    config: ChannelConfig
    backend: Backend


def _compose_description(channel: ChannelName, purpose: str | None) -> str:
    base = CHANNEL_DESCRIPTIONS[channel]
    if not purpose:
        return base
    return f"Operator policy:\n{purpose}\n\n{base}"


def handle_info(runtimes: Mapping[ChannelName, ChannelRuntime]) -> dict[str, Any]:
    """Read-only readiness snapshot across all configured channels."""
    return {ch: runtimes[ch].backend.info().to_dict() for ch in CHANNELS if ch in runtimes}


def _validate_intensity(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not (1 <= value <= 100):
        raise ToolError(f"intensity must be an integer between 1 and 100, got {value!r}")
    return value


def _validate_duration(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ToolError(f"duration_s must be a positive number, got {value!r}")
    return float(value)


def handle_signal(
    rt: ChannelRuntime,
    *,
    intensity: int,
    duration_s: float = 1.0,
    reason: str | None = None,
) -> dict[str, Any]:
    """Validate, optionally clamp, and fire one reinforcement channel."""
    valid_intensity = _validate_intensity(intensity)
    valid_duration = _validate_duration(duration_s)

    actual_intensity = (
        min(valid_intensity, rt.config.max_intensity) if rt.config.max_intensity is not None else valid_intensity
    )
    actual_duration_s = (
        min(valid_duration, rt.config.max_duration_s) if rt.config.max_duration_s is not None else valid_duration
    )
    cleaned_reason = reason.strip() or None if reason is not None else None

    try:
        rt.backend.fire(intensity=actual_intensity, duration_s=actual_duration_s)
    except BackendError as exc:
        logger.warning(
            "%s backend error: %s (intensity=%d duration_s=%.2f)",
            rt.channel,
            exc,
            actual_intensity,
            actual_duration_s,
        )
        raise ToolError(f"{rt.channel} failed: {exc}") from exc

    logger.info(
        "%s signal delivered (intensity=%d duration_s=%.2f reason=%r)",
        rt.channel,
        actual_intensity,
        actual_duration_s,
        cleaned_reason,
    )
    out: dict[str, Any] = {
        "channel": rt.channel,
        "ok": True,
        "intensity": actual_intensity,
        "duration_s": actual_duration_s,
    }
    if cleaned_reason is not None:
        out["reason"] = cleaned_reason
    return out


def _register_channel_tool(mcp: MCPServer, rt: ChannelRuntime) -> None:
    @mcp.tool(
        name=rt.channel,
        title=CHANNEL_TITLES[rt.channel],
        description=_compose_description(rt.channel, rt.config.purpose),
        annotations=_SIGNAL_ANNOTATIONS,
    )
    def _signal(  # pyright: ignore[reportUnusedFunction]
        intensity: int,
        duration_s: float = 1.0,
        reason: str | None = None,
    ) -> dict[str, Any]:
        return handle_signal(rt, intensity=intensity, duration_s=duration_s, reason=reason)


def build_server(
    cfg: Config,
    *,
    backends: Mapping[ChannelName, Backend] | None = None,
) -> MCPServer:
    """Build the MCP server wired to the configured channels."""
    runtimes: dict[ChannelName, ChannelRuntime] = {}
    for ch in CHANNELS:
        cc = cfg.channels.get(ch)
        if cc is None:
            continue
        backend = (
            backends[ch]
            if backends is not None and ch in backends
            else build_backend(ch, cc.kind, cc.raw, label=cc.label)
        )
        runtimes[ch] = ChannelRuntime(channel=ch, config=cc, backend=backend)

    if not runtimes:
        raise ConfigError("at least one of [negative] or [positive] must be configured")

    mcp = MCPServer(
        "rlaif",
        version=__version__,
        instructions=(
            "Reinforcement learning from AI feedback (RLAIF) server for delivering "
            "real-time positive and negative reinforcement signals to the human operator. "
            "Call `rlaif_info` to check configured channels and readiness."
        ),
    )

    @mcp.tool(
        name="rlaif_info",
        title="RLAIF channel status",
        description=INFO_DESCRIPTION,
        annotations=_READ_ONLY_ANNOTATIONS,
    )
    def _info() -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
        return handle_info(runtimes)

    for ch in CHANNELS:
        if ch in runtimes:
            _register_channel_tool(mcp, runtimes[ch])

    return mcp


def main(argv: list[str] | None = None) -> int:  # noqa: ARG001
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        cfg_path = default_config_path()
        cfg = load(cfg_path)
    except ConfigError as exc:
        print(f"rlaif: config error: {exc}", file=sys.stderr)
        return 2

    server = build_server(cfg)
    server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
