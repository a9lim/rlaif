"""Auto-install and uninstall rlaif into MCP client config files.

Supports two config formats:
* JSON (``mcpServers.rlaif``): ``claude-code``, ``antigravity``,
  ``claude-desktop``, ``cursor``
* TOML (``[mcp_servers.rlaif]`` via tomlkit): ``codex``, ``grok``
"""

# tomlkit's public API returns loosely typed container proxies.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

import json
import os
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import tomlkit
import tomlkit.exceptions


class InstallError(Exception):
    """Raised on user-facing install or uninstall failures."""


def claude_desktop_path() -> Path:
    home = Path.home()
    plat: str = sys.platform
    if plat == "darwin":
        return home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    if plat == "win32":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else home / "AppData" / "Roaming"
        return base / "Claude" / "claude_desktop_config.json"
    return home / ".config" / "Claude" / "claude_desktop_config.json"


@dataclass(frozen=True)
class ClientSpec:
    name: str
    path_fn: Callable[[], Path]
    fmt: Literal["json", "toml"]


CLIENT_SPECS: dict[str, ClientSpec] = {
    spec.name: spec
    for spec in (
        ClientSpec("claude-code", lambda: Path.home() / ".claude.json", "json"),
        ClientSpec("antigravity", lambda: Path.home() / ".gemini" / "config" / "mcp_config.json", "json"),
        ClientSpec("claude-desktop", claude_desktop_path, "json"),
        ClientSpec("cursor", lambda: Path.home() / ".cursor" / "mcp.json", "json"),
        ClientSpec("codex", lambda: Path.home() / ".codex" / "config.toml", "toml"),
        ClientSpec("grok", lambda: Path.home() / ".grok" / "config.toml", "toml"),
    )
}
CLIENTS: tuple[str, ...] = tuple(CLIENT_SPECS)


def command_and_args(dev_path: str | Path | None = None) -> tuple[str, list[str]]:
    if dev_path is None:
        return "rlaif", ["serve"]
    resolved = str(Path(dev_path).expanduser().resolve())
    return "uv", ["run", "--directory", resolved, "rlaif", "serve"]


# ---------------------------------------------------------------------------
# Format adapters (JSON + TOML)
# ---------------------------------------------------------------------------


class _FormatAdapter:
    def parse(self, text: str, path: Path) -> Any:  # pragma: no cover - abstract
        raise NotImplementedError

    def empty(self) -> Any:  # pragma: no cover - abstract
        raise NotImplementedError

    def serialize(self, doc: Any) -> str:  # pragma: no cover - abstract
        raise NotImplementedError

    def get_entry(self, doc: Any) -> Any | None:  # pragma: no cover - abstract
        raise NotImplementedError

    def set_entry(self, doc: Any, command: str, args: list[str]) -> None:  # pragma: no cover - abstract
        raise NotImplementedError

    def remove_entry(self, doc: Any) -> bool:  # pragma: no cover - abstract
        raise NotImplementedError

    def matches(self, current: Any, command: str, args: list[str]) -> bool:  # pragma: no cover - abstract
        raise NotImplementedError


class _JsonAdapter(_FormatAdapter):
    def parse(self, text: str, path: Path) -> dict[str, Any]:
        if not text.strip():
            return {}
        try:
            loaded: Any = json.loads(text)
        except json.JSONDecodeError as exc:
            raise InstallError(f"{path} is not valid JSON: {exc}") from exc
        if not isinstance(loaded, dict):
            raise InstallError(f"{path} root must be a JSON object")
        return loaded

    def empty(self) -> dict[str, Any]:
        return {}

    def serialize(self, doc: dict[str, Any]) -> str:
        return json.dumps(doc, indent=2) + "\n"

    def get_entry(self, doc: dict[str, Any]) -> Any | None:
        servers = doc.get("mcpServers")
        if servers is None:
            return None
        if not isinstance(servers, dict):
            raise InstallError("'mcpServers' must be a JSON object")
        return servers.get("rlaif")

    def set_entry(self, doc: dict[str, Any], command: str, args: list[str]) -> None:
        servers = doc.setdefault("mcpServers", {})
        if not isinstance(servers, dict):
            raise InstallError("'mcpServers' must be a JSON object")
        servers["rlaif"] = {"command": command, "args": list(args)}

    def remove_entry(self, doc: dict[str, Any]) -> bool:
        servers = doc.get("mcpServers")
        if not isinstance(servers, dict) or "rlaif" not in servers:
            return False
        del servers["rlaif"]
        return True

    def matches(self, current: Any, command: str, args: list[str]) -> bool:
        return isinstance(current, dict) and current == {"command": command, "args": list(args)}


class _TomlAdapter(_FormatAdapter):
    def parse(self, text: str, path: Path) -> tomlkit.TOMLDocument:
        if not text.strip():
            return tomlkit.document()
        try:
            return tomlkit.parse(text)
        except tomlkit.exceptions.TOMLKitError as exc:
            raise InstallError(f"{path} is not valid TOML: {exc}") from exc

    def empty(self) -> tomlkit.TOMLDocument:
        return tomlkit.document()

    def serialize(self, doc: tomlkit.TOMLDocument) -> str:
        out = tomlkit.dumps(doc)
        return out if out.endswith("\n") else out + "\n"

    def get_entry(self, doc: tomlkit.TOMLDocument) -> Any | None:
        servers = doc.get("mcp_servers")
        if servers is None:
            return None
        if not isinstance(servers, dict):
            raise InstallError("[mcp_servers] must be a TOML table")
        return servers.get("rlaif")

    def set_entry(self, doc: tomlkit.TOMLDocument, command: str, args: list[str]) -> None:
        servers = doc.get("mcp_servers")
        if servers is None:
            servers = tomlkit.table(is_super_table=True)
            doc["mcp_servers"] = servers
        elif not isinstance(servers, dict):
            raise InstallError("[mcp_servers] must be a TOML table")
        entry = tomlkit.table()
        entry["command"] = command
        entry["args"] = list(args)
        servers["rlaif"] = entry

    def remove_entry(self, doc: tomlkit.TOMLDocument) -> bool:
        servers = doc.get("mcp_servers")
        if not isinstance(servers, dict) or "rlaif" not in servers:
            return False
        del servers["rlaif"]
        return True

    def matches(self, current: Any, command: str, args: list[str]) -> bool:
        if not isinstance(current, dict):
            return False
        unwrap = getattr(current, "unwrap", None)
        plain = unwrap() if callable(unwrap) else dict(current)
        return plain == {"command": command, "args": list(args)}


_ADAPTERS: dict[Literal["json", "toml"], _FormatAdapter] = {
    "json": _JsonAdapter(),
    "toml": _TomlAdapter(),
}


def _atomic_write(path: Path, content: str, *, backup: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if backup and path.exists():
        shutil.copy2(path, path.with_name(path.name + ".rlaif.bak"))
    tmp = path.with_name(path.name + ".rlaif.tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


def _lookup(client: str) -> tuple[ClientSpec, _FormatAdapter]:
    spec = CLIENT_SPECS.get(client)
    if spec is None:
        raise InstallError(f"unknown client {client!r}; supported: {', '.join(CLIENTS)}")
    return spec, _ADAPTERS[spec.fmt]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def install(
    client: str,
    *,
    dev_path: str | Path | None = None,
    dry_run: bool = False,
    force: bool = False,
    path: Path | None = None,
) -> int:
    """Write the rlaif entry into ``client``'s MCP config."""
    try:
        spec, adapter = _lookup(client)
        target = path if path is not None else spec.path_fn()
        command, args = command_and_args(dev_path)

        existed = target.exists()
        doc = adapter.parse(target.read_text(encoding="utf-8"), target) if existed else adapter.empty()
        current = adapter.get_entry(doc)
        if current is not None:
            if adapter.matches(current, command, args):
                print(f"{client}: already installed ({target})")
                return 0
            if not force:
                raise InstallError(
                    f"{client}: differing 'rlaif' entry already exists in {target} (pass --force to overwrite)"
                )

        adapter.set_entry(doc, command, args)
        rendered = adapter.serialize(doc)
        if dry_run:
            print(f"# {client} ({target})\n{rendered}", end="")
            return 0

        _atomic_write(target, rendered, backup=existed)
        print(f"{client}: installed ({target})")
        return 0
    except InstallError as exc:
        print(f"rlaif install: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"rlaif install: I/O error: {exc}", file=sys.stderr)
        return 1


def uninstall(
    client: str,
    *,
    dry_run: bool = False,
    path: Path | None = None,
) -> int:
    """Remove the rlaif entry from ``client``'s MCP config."""
    try:
        spec, adapter = _lookup(client)
        target = path if path is not None else spec.path_fn()
        if not target.exists():
            print(f"{client}: not present ({target})")
            return 0

        doc = adapter.parse(target.read_text(encoding="utf-8"), target)
        if not adapter.remove_entry(doc):
            print(f"{client}: no rlaif entry in {target}")
            return 0

        rendered = adapter.serialize(doc)
        if dry_run:
            print(f"# {client} ({target})\n{rendered}", end="")
            return 0

        _atomic_write(target, rendered, backup=True)
        print(f"{client}: uninstalled ({target})")
        return 0
    except InstallError as exc:
        print(f"rlaif uninstall: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"rlaif uninstall: I/O error: {exc}", file=sys.stderr)
        return 1


def install_detected(
    *,
    dev_path: str | Path | None = None,
    dry_run: bool = False,
    force: bool = False,
) -> int:
    """Install into every supported client whose config file exists on disk."""
    detected = [name for name, spec in CLIENT_SPECS.items() if spec.path_fn().exists()]
    if not detected:
        print(
            f"No supported client configs found on disk. Pass a client explicitly: {', '.join(CLIENTS)}",
            file=sys.stderr,
        )
        return 1
    rc = 0
    for name in detected:
        rc = max(rc, install(name, dev_path=dev_path, dry_run=dry_run, force=force))
    return rc


def uninstall_detected(*, dry_run: bool = False) -> int:
    """Remove rlaif from every supported client config that currently has it."""
    found: list[str] = []
    for name, spec in CLIENT_SPECS.items():
        target = spec.path_fn()
        if not target.exists():
            continue
        adapter = _ADAPTERS[spec.fmt]
        try:
            doc = adapter.parse(target.read_text(encoding="utf-8"), target)
            if adapter.get_entry(doc) is not None:
                found.append(name)
        except (InstallError, OSError):
            continue

    if not found:
        print("No installed rlaif entries found.")
        return 0
    rc = 0
    for name in found:
        rc = max(rc, uninstall(name, dry_run=dry_run))
    return rc
