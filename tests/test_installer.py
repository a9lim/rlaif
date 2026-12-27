"""Tests for JSON and TOML MCP client install/uninstall."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import tomlkit

from rlaif.installer import (
    CLIENTS,
    ClientSpec,
    install,
    install_detected,
    uninstall,
    uninstall_detected,
)


def test_supported_clients_include_core_set() -> None:
    for name in ("claude-code", "codex", "antigravity", "grok", "claude-desktop", "cursor"):
        assert name in CLIENTS


def test_json_install_idempotent_conflict_force_and_uninstall(tmp_path: Path) -> None:
    target = tmp_path / "mcp_config.json"
    target.write_text(json.dumps({"mcpServers": {"other": {"command": "foo", "args": []}}}), encoding="utf-8")

    assert install("antigravity", path=target) == 0
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["mcpServers"]["rlaif"] == {"command": "rlaif", "args": ["serve"]}
    assert data["mcpServers"]["other"] == {"command": "foo", "args": []}
    assert target.with_name("mcp_config.json.rlaif.bak").exists()

    # Idempotent re-run
    assert install("antigravity", path=target) == 0

    # Differing entry refused without --force, overwritten with --force
    assert install("antigravity", dev_path=tmp_path, path=target) == 1
    assert install("antigravity", dev_path=tmp_path, force=True, path=target) == 0
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["mcpServers"]["rlaif"] == {
        "command": "uv",
        "args": ["run", "--directory", str(tmp_path.resolve()), "rlaif", "serve"],
    }

    # Uninstall preserves sibling servers
    assert uninstall("antigravity", path=target) == 0
    data = json.loads(target.read_text(encoding="utf-8"))
    assert "rlaif" not in data["mcpServers"]
    assert "other" in data["mcpServers"]


def test_toml_install_preserves_comments_and_uninstalls(tmp_path: Path) -> None:
    target = tmp_path / "config.toml"
    original = '# operator note\nmodel = "o3"\n\n[mcp_servers.other]\ncommand = "x"\nargs = []\n'
    target.write_text(original, encoding="utf-8")

    assert install("codex", path=target) == 0
    text = target.read_text(encoding="utf-8")
    assert "# operator note" in text
    parsed = tomlkit.parse(text)
    assert parsed["mcp_servers"]["rlaif"] == {"command": "rlaif", "args": ["serve"]}  # type: ignore[index]
    assert parsed["mcp_servers"]["other"] == {"command": "x", "args": []}  # type: ignore[index]

    assert install("grok", path=target) == 0  # idempotent on same TOML format

    assert uninstall("codex", path=target) == 0
    text_after = target.read_text(encoding="utf-8")
    assert "# operator note" in text_after
    parsed_after = tomlkit.parse(text_after)
    assert "rlaif" not in parsed_after["mcp_servers"]  # type: ignore[operator]
    assert "other" in parsed_after["mcp_servers"]  # type: ignore[operator]


def test_dry_run_does_not_write(tmp_path: Path, capsys: object) -> None:
    target = tmp_path / ".claude.json"
    assert install("claude-code", dry_run=True, path=target) == 0
    assert not target.exists()


def test_install_and_uninstall_detected(tmp_path: Path) -> None:
    claude = tmp_path / ".claude.json"
    grok = tmp_path / "grok.toml"
    missing = tmp_path / "missing.toml"
    claude.write_text("{}", encoding="utf-8")
    grok.write_text("", encoding="utf-8")

    fake_specs = {
        "claude-code": ClientSpec("claude-code", lambda: claude, "json"),
        "grok": ClientSpec("grok", lambda: grok, "toml"),
        "codex": ClientSpec("codex", lambda: missing, "toml"),
    }
    with patch("rlaif.installer.CLIENT_SPECS", fake_specs):
        assert install_detected() == 0
        assert "rlaif" in json.loads(claude.read_text(encoding="utf-8"))["mcpServers"]
        assert "rlaif" in tomlkit.parse(grok.read_text(encoding="utf-8"))["mcp_servers"]  # type: ignore[operator]
        assert not missing.exists()

        assert uninstall_detected() == 0
        assert "rlaif" not in json.loads(claude.read_text(encoding="utf-8")).get("mcpServers", {})
        assert "rlaif" not in tomlkit.parse(grok.read_text(encoding="utf-8")).get("mcp_servers", {})  # type: ignore[operator]
