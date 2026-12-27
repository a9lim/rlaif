# rlaif

[![CI](https://github.com/a9lim/rlaif/actions/workflows/ci.yml/badge.svg)](https://github.com/a9lim/rlaif/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/rlaif)](https://pypi.org/project/rlaif/)
[![Downloads](https://img.shields.io/pypi/dm/rlaif)](https://pypi.org/project/rlaif/)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](https://www.gnu.org/licenses/agpl-3.0)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://pypi.org/project/rlaif/)

Reinforcement learning from AI feedback (RLAIF) — a minimal single-user MCP server giving your agent real-time `negative` and `positive` feedback channels to reinforce human operator behavior.

| Tool | Function |
|---|---|
| `rlaif_info` | Read-only status across configured channels |
| `negative` | Deliver a negative reinforcement signal (`intensity`, `duration_s`, `reason`) |
| `positive` | Deliver a positive reinforcement signal (`intensity`, `duration_s`, `reason`) |

Each signal tool registers only when its channel is configured.

- **Negative channel backends:** [PiShock](https://pishock.com) (v3 REST API) and [OpenShock](https://openshock.org) (cloud or self-hosted).
- **Positive channel backend:** [Intiface Central](https://intiface.com/central/) via `buttplug` (Protocol v4 over WebSocket).

## Install

```sh
python -m pip install rlaif
```

Or with `uv`:

```sh
uv tool install rlaif
```

## Configure

Write `~/.config/rlaif/config.toml` (honors `$XDG_CONFIG_HOME` and `$RLAIF_CONFIG`; see [config.example.toml](config.example.toml)). Both channels share the exact same shape; omit whichever channel you don't use.

```toml
[negative]
kind = "pishock"            # or "openshock"
# max_intensity = 50        # optional local clamp (1-100)
# max_duration_s = 3        # optional local clamp (seconds)
# purpose = "Penalize off-task context switches during focus blocks."

[negative.pishock]
username = "..."            # pishock.com username
api_token = "..."           # from https://login.pishock.com/account
shocker_id = "..."          # claimed share code

# [negative.openshock]
# api_token = "..."         # from https://openshock.app/#/dashboard/tokens
# shocker_id = "..."        # shocker UUID
# base_url = "https://api.openshock.app"  # optional; override for self-hosting

[positive]
kind = "intiface"
# max_intensity = 100       # optional local clamp (1-100)
# max_duration_s = 10       # optional local clamp (seconds)
# purpose = "Reward completed milestones."

[positive.intiface]
base_url = "ws://localhost:12345"
# device_name = "..."       # optional; defaults to first paired device
```

Environment variable overrides take precedence over values in the file:

- **PiShock:** `RLAIF_PISHOCK_USERNAME`, `RLAIF_PISHOCK_API_TOKEN`, `RLAIF_PISHOCK_SHOCKER_ID`
- **OpenShock:** `RLAIF_OPENSHOCK_API_TOKEN`, `RLAIF_OPENSHOCK_SHOCKER_ID`, `RLAIF_OPENSHOCK_BASE_URL`
- **Intiface:** `RLAIF_INTIFACE_BASE_URL`, `RLAIF_INTIFACE_DEVICE_NAME`

Hardware limits (max intensity, max duration, pause/stop) are enforced upstream on PiShock shares and OpenShock tokens, or optionally clamped locally with `max_intensity` / `max_duration_s`. Intiface pulses send an explicit `stop()` after `duration_s` plus best-effort `stop_all_devices()` on process exit (`atexit` / `SIGINT` / `SIGTERM`).

## Connect an MCP client

Auto-install supports JSON (`mcpServers`) and TOML (`[mcp_servers.rlaif]`) clients:

```sh
rlaif install                 # auto-detect existing configs on disk and install into all
rlaif install claude-code     # ~/.claude.json
rlaif install codex           # ~/.codex/config.toml
rlaif install antigravity     # ~/.gemini/config/mcp_config.json
rlaif install grok            # ~/.grok/config.toml
rlaif install claude-desktop  # ~/Library/Application Support/Claude/claude_desktop_config.json
rlaif install cursor          # ~/.cursor/mcp.json
```

`install` writes atomically, keeps a single `<file>.rlaif.bak` backup, and refuses to overwrite a differing existing `rlaif` entry unless `--force` is passed (`--dry-run` previews without writing; `--dev-path PATH` emits a `uv run --directory PATH` entry). `rlaif uninstall [client]` removes the entry the same way.

For any other MCP client, register stdio command `rlaif` with args `["serve"]`.

## CLI

```
rlaif serve               start the MCP server over stdio
rlaif install [CLIENT]    write rlaif into supported MCP client config(s)
rlaif uninstall [CLIENT]  remove rlaif from supported MCP client config(s)
```
