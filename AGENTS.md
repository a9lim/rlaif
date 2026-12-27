# rlaif

A minimal single-user MCP server exposing symmetric `negative` and `positive` reinforcement channels for the human operator:

- **negative**: PiShock (v3 REST API) and OpenShock (cloud or self-hosted).
- **positive**: Intiface Central via `buttplug` (Protocol v4 over WebSocket).

The MCP surface is up to three tools: `rlaif_info`, `negative`, and `positive`. Signal tools register only when their channel is configured, with deadpan RL-framed descriptions (plus an optional `purpose` preamble from config). Hardware limits live upstream (PiShock shares, OpenShock tokens) or as optional local `max_intensity` / `max_duration_s` clamps on each channel.

## Layout and seams

- `src/rlaif/backends/` holds a single harmonized backend abstraction for both channels:
  - `base.py` defines `Backend` (`info() -> DeviceInfo`, `fire(intensity, duration_s) -> None`, `from_config`), `DeviceInfo`, and the normalized error hierarchy (`BackendError`, `BackendAuthError`, `BackendOfflineError`, `BackendRejectedError`).
  - `pishock.py` talks to `api.pishock.com` via `httpx2` (the legacy `do.pishock.com` API and `pishock` package are defunct). `GET /Account` resolves and caches `X-PiShock-UserId`; `GET /Share/GetShared` backs `info()`; `POST /Shockers/OperateByShare/{code}` fires with duration in ms (16–15000).
  - `openshock.py` talks to `api.openshock.app` (or a self-hosted `base_url`) via `httpx2` with a non-empty `User-Agent` (empty `User-Agent` gets 403). `POST /2/shockers/control` takes duration in ms (300–65535).
  - `intiface.py` bridges the async `buttplug` 1.0.0 client onto a persistent daemon asyncio loop. Buttplug actuators stay on until explicitly stopped, so `fire()` serializes bursts on a per-backend lock, sleeps `duration_s`, and calls `device.stop()`, backed by best-effort `atexit` and `SIGINT`/`SIGTERM` `stop_all_devices()` handlers (`SIGKILL` remains a residual risk).
  - `__init__.py` maps `CHANNELS = ("negative", "positive")` to their backend classes via `CHANNEL_BACKENDS` and `build_backend`.
- `src/rlaif/config.py` loads symmetric `[negative]` / `[positive]` TOML sections from `~/.config/rlaif/config.toml` (`$RLAIF_CONFIG` / `$XDG_CONFIG_HOME` honored) with data-driven env overrides (`_BACKEND_SCHEMAS`).
- `src/rlaif/server.py` is thin MCP SDK 2.x (`MCPServer`) wiring using a single `ChannelRuntime` and shared `handle_signal` path for both channels. Invalid inputs and `BackendError`s surface as `ToolError`.
- `src/rlaif/installer.py` handles atomic install/uninstall with `.rlaif.bak` backups across two config formats: plain JSON (`claude-code`, `antigravity`, `claude-desktop`, `cursor`) and comment-preserving TOML via `tomlkit` (`codex`, `grok`).
- `src/rlaif/cli.py` exposes `serve`, `install`, and `uninstall`.

## Non-obvious details

- `online: true` from `rlaif_info` reflects backend metadata or gateway enumeration rather than live radio/BLE connectivity; true reachability is only known on `fire()`.
- PiShock's `info()` can report `online: true` alongside an `error` string (username mismatch, non-V3 hub, share locked/paused, shock disallowed).
- MCP SDK 2.x (`mcp>=2.3,<3`; 3.x is a breaking line) runs sync tool handlers on worker threads concurrently.

## Verification

- `python -m pytest` runs the test suite.
- `pyright src/rlaif/` checks strict typing on `src/rlaif/`.
- `ruff check .` and `ruff format --check .` cover lint and formatting.
