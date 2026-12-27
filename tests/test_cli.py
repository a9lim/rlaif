"""Tests for the minimal CLI surface (serve, install, uninstall)."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from rlaif import __version__
from rlaif.cli import main


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_no_args_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    out = capsys.readouterr().out
    assert "serve" in out
    assert "install" in out
    assert "uninstall" in out


def test_install_and_uninstall_dispatch() -> None:
    with patch("rlaif.installer.install", return_value=0) as mock_install:
        assert main(["install", "codex", "--dry-run", "--force"]) == 0
        mock_install.assert_called_once_with("codex", dev_path=None, dry_run=True, force=True)

    with patch("rlaif.installer.install_detected", return_value=0) as mock_auto:
        assert main(["install"]) == 0
        mock_auto.assert_called_once_with(dev_path=None, dry_run=False, force=False)

    with patch("rlaif.installer.uninstall", return_value=0) as mock_uninst:
        assert main(["uninstall", "grok"]) == 0
        mock_uninst.assert_called_once_with("grok", dry_run=False)

    with patch("rlaif.installer.uninstall_detected", return_value=0) as mock_uninst_auto:
        assert main(["uninstall", "--dry-run"]) == 0
        mock_uninst_auto.assert_called_once_with(dry_run=True)


def test_removed_commands_are_rejected() -> None:
    for old_cmd in ("init", "doctor", "dry-run", "live-smoke", "log", "snippet"):
        with pytest.raises(SystemExit) as exc:
            main([old_cmd])
        assert exc.value.code == 2
