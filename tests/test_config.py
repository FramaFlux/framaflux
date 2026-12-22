import json
from pathlib import Path

import pytest

from framaflux.config import DEFAULT_CONFIG, load_config
from framaflux.errors import FramaFluxError


def test_example_config_matches_defaults() -> None:
    example = json.loads(Path("config.example.json").read_text(encoding="utf-8"))
    assert example == DEFAULT_CONFIG


def test_load_config_merges_nested_overrides(tmp_path: Path) -> None:
    override = tmp_path / "config.json"
    override.write_text(
        json.dumps({"timeline": {"target_duration": 45}, "project": {"fps": 24}}),
        encoding="utf-8",
    )
    cfg = load_config(override)
    assert cfg["timeline"]["target_duration"] == 45
    assert cfg["timeline"]["cut_mode"] == "music"
    assert cfg["timeline"]["cut_every_beats"] == 2
    assert cfg["timeline"]["order"] == "chronological"
    assert cfg["project"]["fps"] == 24
    assert cfg["project"]["width"] == 1080
    assert cfg["project"]["height"] == 1920
    assert cfg["project"]["aspect"] == "9:16"
    # Defaults are not mutated by loading.
    assert DEFAULT_CONFIG["timeline"]["target_duration"] == 60.0
    assert DEFAULT_CONFIG["timeline"]["cut_mode"] == "music"
    assert DEFAULT_CONFIG["timeline"]["order"] == "chronological"


def test_load_config_rejects_missing_or_invalid(tmp_path: Path) -> None:
    with pytest.raises(FramaFluxError):
        load_config(tmp_path / "missing.json")

    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    with pytest.raises(FramaFluxError):
        load_config(broken)
