# rlaif

A single-user MCP server exposing two pluggable reinforcement channels for the human operator:

- **negative** (shock): PiShock (v3 REST API) and OpenShock.
- **positive** (vibration): Intiface Central via `buttplug.io`.

The MCP surface is up to four tools: `rlaif_info`, `rlaif_log`, `negative`, and `positive`. Each fire-tool registers only when its channel is configured. The `rlaif_` prefix is omitted on the fire-tools because they are already namespaced under the server; the read-only tools keep it to avoid generic names. There are no config-mutation or lockout tools because an agent with write access to the safety layer could neutralize it.

## Layout and seams

- `src/rlaif/safety.py` is pure Python with no MCP or provider imports. It owns caps, ceilings, the consent gate, the token bucket, the shared `FireGate`, `ChannelSpec` presets (`NEGATIVE_CHANNEL`, `POSITIVE_CHANNEL`), `reason` normalization, and the ops log. `tests/test_safety.py` is the normative spec for its behavior.
- `src/rlaif/providers/` (negative) and `src/rlaif/rewards/` (positive) are intentionally disjoint namespaces with separate ABCs (`Provider`, `RewardProvider`) and normalized error taxonomies (`providers/base.py`, `rewards/base.py`) so the two channels cannot accidentally cross-wire and `server.py` only handles normalized errors.
- `src/rlaif/server.py` is thin MCP SDK 2.x (`MCPServer`) wiring around `authorize → fire → commit|rollback`. Tool description frames (`RLAIF_*_DESCRIPTION_FRAME`) are snapshot-tested byte-for-byte in `tests/test_server.py`; `[<channel>.tool] purpose` is prepended when configured.
- `src/rlaif/config.py` owns the `[negative]`/`[positive]` TOML + env schema and rejects legacy 1.x top-level sections outright (no migration shim).
- `src/rlaif/_clients.py` is the single registry of all 16 supported MCP clients (`snippet.py`, `installer.py`, `init.py`, and `cli.py` all read from it). `vscode` and `zed` are manual-only (`path_fn is None`) because of JSONC and shared editor settings.

## Safety semantics and non-obvious details

- **One stimulus at a time:** Both channels' `SafetyState` instances share one `FireGate` (and its `RLock`, since MCP SDK 2.x runs sync tool handlers concurrently on worker threads). Calls arriving while the gate is reserved or settling are refused as `busy` with no token spent and no queuing. The gate reopens 1 s after a successful vibration (`stop_confirmed_on_success`, as `RewardProvider.vibrate()` returns only after its explicit stop lands), `duration_s + 1` s after a successful shock (shock backends return on accept), and `duration_s + 1` s after any rollback (a failure does not prove nothing fired).
- **Token accounting and watchdog:** Tokens are consumed on `authorize` and refunded on `rollback`, with one exception: `RewardWatchdogError` on the positive channel does not refund (`refund=False`), because a failed explicit stop means the device may still be running and the cooldown acts as a brake. `last_refill` anchors on token-mint time rather than consume time.
- **Ceilings and consent:** Negative channel ceilings are 50 / 5 s / 10 / 60 s, and `max_intensity > 25` or `bucket_capacity > 3` requires `i_understand_and_consent = true` at config load. Positive channel ceilings are 100 / 30 s / 30 / 10 s with no consent gate.
- **Clocks and ops log:** Bucket and gate math run on `time.monotonic()`, while `next_refill_at`, `busy_until`, and refusal messages are converted to wall-clock at the boundary (tests and `dry-run` inject a synthetic clock). Refusals are logged in the same shape as successes. `build_file_sink` `fsync`s each append outside the safety lock so disk stalls cannot block the gate; near-simultaneous records can therefore land in `ops.jsonl` in a different order than the in-memory ring. `reason` is opaque text clipped to `REASON_MAX_LEN`, never gated on. `log.py --tail` backward-scans large files.
- **Provider quirks:** `device.online` in `rlaif_info` reflects backend metadata or gateway enumeration rather than live radio connectivity (real offline detection happens at fire time). PiShock's `info()` can report `online: true` alongside a configuration `error` for `rlaif doctor` to surface. All providers synthesize `"Operation Succeeded."` on success so response shapes match across backends.
- **Disconnect watchdog (positive):** `IntifaceProvider` layers an explicit stop after `duration_s`, an `atexit` `stop_all_devices`, and a chained signal handler; `SIGKILL` remains a documented residual risk.

## Dependencies and checks

- **Runtime stack:** `mcp>=2.3,<3` (SDK 2.x; 3.x is a breaking line), `httpx2` directly for PiShock v3 (`api.pishock.com` — the legacy `do.pishock.com` API and `pishock` package are defunct) and OpenShock, and `buttplug>=1.0.0` over WebSocket to the separate Intiface Central desktop app.
- **Verification:** `python -m pytest` runs the full suite; `pyright src/rlaif/` checks strict typing on `src/rlaif/` (editor diagnostics occasionally lag behind newly added modules until pyright's cache refreshes); `ruff check .` / `ruff format --check .` cover lint and formatting; `rlaif dry-run` exercises both channels end-to-end against mock providers, including the watchdog no-refund contract and interleaved logging.
