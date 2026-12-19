"""Configuration defaults and loading for FramaFlux."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from .errors import FramaFluxError

DEFAULT_CONFIG: dict[str, Any] = {
    "project": {
        "name": None,
        "aspect": "16:9",
        "width": 1920,
        "height": 1080,
        "fps": 30,
    },
    "timeline": {
        "target_duration": 60.0,
        "cut_mode": "music",
        "cut_every_beats": 2,
        "order": "chronological",
        "min_clip_seconds": 0.5,
        "max_clip_seconds": 5.0,
        "duration_tolerance": 5.0,
    },
    "audio": {
        "fade_out": 1.5,
        "loudness_lufs": -14.0,
        "true_peak": -1.5,
        "lra": 11.0,
    },
    "render": {
        "video_codec": "libx264",
        "crf": 18,
        "preset": "medium",
        "audio_bitrate": "192k",
        "audio_rate": 48000,
    },
    "premiere": {
        "enabled": False,
        "format": "xmeml",
    },
}


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    """Return the default config, optionally merged with a JSON file."""
    config = copy.deepcopy(DEFAULT_CONFIG)
    if path is None:
        return config

    config_path = Path(path)
    if not config_path.is_file():
        raise FramaFluxError(f"Fișierul de configurare nu există: {config_path}")
    try:
        override = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FramaFluxError(f"Nu pot citi configurația {config_path}: {exc}") from exc
    if not isinstance(override, dict):
        raise FramaFluxError(f"Configurația {config_path} trebuie să fie un obiect JSON.")
    return _merge(config, override)
