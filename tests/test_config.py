"""Tests for symmetric TOML + env configuration loading."""

from __future__ import annotations

from pathlib import Path

import pytest

from rlaif.config import ConfigError, default_config_path, load


def test_load_both_channels_symmetric(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text(
        """
[negative]
kind = "pishock"
label = "neg"
max_intensity = 40
max_duration_s = 2.5
purpose = "  Penalize distractions.  "

[negative.pishock]
username = "alice"
api_token = "tok"
shocker_id = "CODE"

[positive]
kind = "intiface"
label = "pos"
max_intensity = 80
max_duration_s = 5
purpose = "Reward milestones."

[positive.intiface]
base_url = "ws://127.0.0.1:54321"
device_name = "Domi"
""",
        encoding="utf-8",
    )

    cfg = load(cfg_file, env={})
    assert cfg.negative is not None
    assert cfg.negative.channel == "negative"
    assert cfg.negative.kind == "pishock"
    assert cfg.negative.label == "neg"
    assert cfg.negative.max_intensity == 40
    assert cfg.negative.max_duration_s == 2.5
    assert cfg.negative.purpose == "Penalize distractions."
    assert cfg.negative.raw == {"username": "alice", "api_token": "tok", "shocker_id": "CODE"}

    assert cfg.positive is not None
    assert cfg.positive.channel == "positive"
    assert cfg.positive.kind == "intiface"
    assert cfg.positive.label == "pos"
    assert cfg.positive.max_intensity == 80
    assert cfg.positive.max_duration_s == 5.0
    assert cfg.positive.purpose == "Reward milestones."
    assert cfg.positive.raw == {"base_url": "ws://127.0.0.1:54321", "device_name": "Domi"}


def test_single_channel_and_defaults(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text('[positive]\nkind = "intiface"\n', encoding="utf-8")

    cfg = load(cfg_file, env={})
    assert cfg.negative is None
    assert cfg.positive is not None
    assert cfg.positive.label == "positive"
    assert cfg.positive.max_intensity is None
    assert cfg.positive.max_duration_s is None
    assert cfg.positive.raw == {"base_url": "ws://localhost:12345"}


def test_env_overrides_win_over_file(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text(
        """
[negative]
kind = "openshock"

[negative.openshock]
api_token = "from-file"
shocker_id = "id-file"

[positive]
kind = "intiface"
""",
        encoding="utf-8",
    )
    env = {
        "RLAIF_OPENSHOCK_API_TOKEN": "from-env",
        "RLAIF_OPENSHOCK_BASE_URL": "https://self.example",
        "RLAIF_INTIFACE_BASE_URL": "ws://remote:9999",
        "RLAIF_INTIFACE_DEVICE_NAME": "Lush",
    }
    cfg = load(cfg_file, env=env)
    assert cfg.negative is not None
    assert cfg.negative.raw == {
        "api_token": "from-env",
        "shocker_id": "id-file",
        "base_url": "https://self.example",
    }
    assert cfg.positive is not None
    assert cfg.positive.raw == {"base_url": "ws://remote:9999", "device_name": "Lush"}


def test_default_config_path_honors_rlaif_config_and_xdg(tmp_path: Path) -> None:
    explicit = tmp_path / "custom.toml"
    assert default_config_path(env={"RLAIF_CONFIG": str(explicit)}) == explicit
    assert default_config_path(env={"XDG_CONFIG_HOME": str(tmp_path)}) == tmp_path / "rlaif" / "config.toml"


@pytest.mark.parametrize(
    ("toml_text", "match"),
    [
        ("", "neither \\[negative\\] nor \\[positive\\]"),
        ("[negative]\n", "kind is required"),
        ('[negative]\nkind = "intiface"\n', "not supported"),
        ('[negative]\nkind = "pishock"\n', "missing required pishock"),
        ('[positive]\nkind = "intiface"\nmax_intensity = 0\n', "between 1 and 100"),
        ('[positive]\nkind = "intiface"\nmax_intensity = true\n', "between 1 and 100"),
        ('[positive]\nkind = "intiface"\nmax_duration_s = -1\n', "positive number"),
    ],
)
def test_validation_errors(tmp_path: Path, toml_text: str, match: str) -> None:
    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text(toml_text, encoding="utf-8")
    with pytest.raises(ConfigError, match=match):
        load(cfg_file, env={})


def test_missing_file_raises_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load(tmp_path / "nope.toml", env={})
