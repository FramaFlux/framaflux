"""Tests for the Reel style profile: measurements, merging, config application, CLI."""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from framaflux.cli import main
from framaflux.config import DEFAULT_CONFIG
from framaflux.errors import FramaFluxError
from framaflux.plan import build_plan
from framaflux.style import (
    analyze_reel,
    analyze_reels,
    apply_style_to_config,
    describe_style,
    detect_scene_cuts,
    flash_rate,
    frame_features,
    load_style,
    merge_profiles,
    motion_score,
    palette_from_frames,
    sample_frames,
    save_style,
    shot_durations,
    summarize_shots,
)

HAS_FFMPEG = shutil.which("ffmpeg") is not None
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="FFmpeg lipsește")


def _profile(**overrides) -> dict:
    base = {
        "file": "reel.mp4",
        "duration": 20.0,
        "width": 1080,
        "height": 1920,
        "aspect": "9:16",
        "fps": 30.0,
        "bpm": 120.0,
        "shots": {
            "count": 40,
            "median": 0.8,
            "mean": 0.9,
            "min": 0.2,
            "max": 2.4,
            "fast_ratio": 0.6,
            "cuts_per_second": 1.95,
        },
        "motion": 0.1,
        "brightness": 0.4,
        "flash_rate": 0.5,
        "palette": ["#D4AF37", "#0B0A08"],
    }
    base.update(overrides)
    return base


def _red_frame(size: int = 16) -> bytes:
    return bytes([255, 0, 0] * (size * size))


def _black_frame(size: int = 16) -> bytes:
    return bytes([0, 0, 0] * (size * size))


# --------------------------------------------------------------------------- pure measurements


def test_shot_durations_and_summary() -> None:
    assert shot_durations([1.0, 2.0], 3.0) == [1.0, 1.0, 1.0]
    # Out-of-range, duplicated and too-close cuts are ignored.
    assert shot_durations([0.0, 0.01, 1.0, 1.0, 5.0, 2.99], 3.0) == [1.0, 2.0]
    assert shot_durations([], 2.5) == [2.5]

    summary = summarize_shots([0.5, 1.0, 2.0, 0.5])
    assert summary["count"] == 4
    assert summary["median"] == 0.75
    assert summary["min"] == 0.5 and summary["max"] == 2.0
    assert summary["fast_ratio"] == 0.5  # 2 of 4 shots are under 1s
    assert summary["cuts_per_second"] == pytest.approx(3 / 4.0, abs=1e-4)
    empty = summarize_shots([])
    assert empty["count"] == 0 and empty["median"] is None


def test_frame_features_motion_and_flashes() -> None:
    red = frame_features(_red_frame())
    assert red["brightness"] == pytest.approx(0.2126, abs=0.002)
    assert red["saturation"] == 1.0
    assert red["dominant"].startswith("#F0")
    black = frame_features(_black_frame())
    assert black["brightness"] == 0.0
    assert frame_features(b"")["dominant"] == "#000000"

    assert motion_score([_black_frame(), _black_frame()]) == 0.0
    assert motion_score([_black_frame(), _red_frame()]) > 0.1
    assert motion_score([]) == 0.0

    assert flash_rate([0.2, 0.9, 0.2, 0.2, 0.9, 0.2], fps=6) == pytest.approx(2.0)
    assert flash_rate([0.3, 0.31, 0.3], fps=6) == 0.0
    assert flash_rate([], fps=6) == 0.0

    palette = palette_from_frames([_red_frame(), _red_frame(), _black_frame()])
    assert palette[0].startswith("#F0") and len(palette) == 2


# --------------------------------------------------------------------------- merge and apply


def test_merge_profiles_combines_references() -> None:
    first = _profile(bpm=120.0, motion=0.1, flash_rate=0.4)
    second = _profile(
        file="reel2.mp4",
        bpm=125.0,
        motion=0.2,
        flash_rate=0.6,
        aspect="9:16",
        palette=["#FFFFFF", "#D4AF37"],
    )
    merged = merge_profiles([first, second])
    assert merged["version"] == 1
    assert merged["count"] == 2
    assert merged["aspect"] == "9:16"
    assert (merged["width"], merged["height"]) == (1080, 1920)
    assert merged["bpm"] == pytest.approx(122.5)
    assert merged["beat_seconds"] == pytest.approx(60 / 122.5, abs=1e-3)
    assert merged["motion"] == pytest.approx(0.15)
    assert merged["shots"]["median"] == pytest.approx(0.8)
    # The palette keeps the colour seen in both references first.
    assert merged["palette"][0] == "#D4AF37"
    assert any("Captions" in note for note in merged["notes"])

    horizontal = merge_profiles([_profile(aspect="16:9", width=1920, height=1080)])
    assert (horizontal["width"], horizontal["height"]) == (1920, 1080)
    with pytest.raises(FramaFluxError, match="niciun Reel"):
        merge_profiles([])


def test_apply_style_to_config_sets_format_pacing_and_effects() -> None:
    profile = merge_profiles([_profile()])
    cfg = apply_style_to_config(copy.deepcopy(DEFAULT_CONFIG), profile)
    assert (cfg["project"]["width"], cfg["project"]["height"]) == (1080, 1920)
    assert cfg["project"]["aspect"] == "9:16"
    assert cfg["timeline"]["cut_mode"] == "music"
    assert cfg["timeline"]["min_clip_seconds"] == pytest.approx(0.48)
    assert cfg["timeline"]["max_clip_seconds"] == pytest.approx(1.44)
    # 0.8s shot at 120 BPM (0.5s beat) -> ~2 beats between cuts.
    assert cfg["timeline"]["cut_every_beats"] == 2
    effects = cfg["effects"]
    assert effects["enabled"] is True
    assert effects["flash"]["enabled"] is True
    # 0.5 flashes/s at 0.5s per beat -> one flash every 4 beats.
    assert effects["flash"]["every_beats"] == 4
    assert effects["zoom"]["scale"] == pytest.approx(1.06)
    assert effects["title"]["duration"] == pytest.approx(1.6)
    assert cfg["style_profile"] is profile

    calm = merge_profiles([_profile(flash_rate=0.0, motion=0.0)])
    calm_cfg = apply_style_to_config(copy.deepcopy(DEFAULT_CONFIG), calm)
    assert calm_cfg["effects"]["flash"]["enabled"] is False
    assert calm_cfg["effects"]["zoom"]["enabled"] is False

    # The profile travels into the plan so a plan stays reproducible.
    folder = Path(".")
    scan = {
        "folder": str(folder),
        "clip_count": 2,
        "clips": [
            {
                "file": f"clip{i}.mp4",
                "duration": 6.0,
                "width": 1080,
                "height": 1920,
                "fps": 30.0,
                "has_audio": False,
            }
            for i in (1, 2)
        ],
    }
    beats = {
        "file": "song.mp3",
        "duration": 20.0,
        "bpm": 120.0,
        "beats": [round(0.5 + 0.5 * i, 3) for i in range(40)],
        "beat_energy": [0.5] * 40,
    }
    plan = build_plan(scan, beats, cfg, name="Stil")
    assert plan["style"]["aspect"] == "9:16"
    assert plan["project"]["aspect"] == "9:16"


def test_style_files_roundtrip_and_validation(tmp_path: Path) -> None:
    profile = merge_profiles([_profile()])
    target = save_style(profile, tmp_path / "style.json")
    assert target.is_file()
    loaded = load_style(target)
    assert loaded["aspect"] == profile["aspect"]
    assert "9:16" in describe_style(loaded)
    assert "BPM" in describe_style(loaded)

    with pytest.raises(FramaFluxError, match="nu există"):
        load_style(tmp_path / "missing.json")
    broken = tmp_path / "broken.json"
    broken.write_text("{x", encoding="utf-8")
    with pytest.raises(FramaFluxError, match="Nu pot citi"):
        load_style(broken)
    wrong = tmp_path / "wrong.json"
    wrong.write_text(json.dumps({"version": 99}), encoding="utf-8")
    with pytest.raises(FramaFluxError, match="Versiune"):
        load_style(wrong)


# --------------------------------------------------------------------------- real FFmpeg


def _make_reel(path: Path, seconds: float = 1.0) -> None:
    """Three clearly different scenes (test patterns), one second each."""
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=s=160x90:r=30:d={seconds}",
            "-f",
            "lavfi",
            "-i",
            f"smptebars=s=160x90:r=30:d={seconds}",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=s=160x90:r=30:d={seconds}",
            "-filter_complex",
            "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]",
            "-map",
            "[v]",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "28",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


@needs_ffmpeg
def test_analyze_real_reel_and_folder(tmp_path: Path) -> None:
    folder = tmp_path / "reels"
    folder.mkdir()
    _make_reel(folder / "reel1.mp4")
    _make_reel(folder / "reel2.mp4")

    cuts = detect_scene_cuts(folder / "reel1.mp4")
    assert len(cuts) == 2
    assert cuts[0] == pytest.approx(1.0, abs=0.25)
    assert cuts[1] == pytest.approx(2.0, abs=0.25)

    frames = sample_frames(folder / "reel1.mp4")
    assert 12 <= len(frames) <= 24  # ~3 s at 6 fps
    with pytest.raises(FramaFluxError, match="nu există"):
        detect_scene_cuts(folder / "missing.mp4")

    profile = analyze_reel(folder / "reel1.mp4", with_beats=False)
    assert profile["duration"] == pytest.approx(3.0, abs=0.2)
    assert profile["aspect"] == "16:9"
    assert profile["shots"]["count"] == 3
    assert profile["shots"]["median"] == pytest.approx(1.0, abs=0.25)
    assert profile["bpm"] is None  # no audio in the synthetic reel

    merged = analyze_reels(folder, with_beats=False)
    assert merged["count"] == 2
    assert merged["aspect"] == "16:9"


def test_cli_parsers_expose_style_options() -> None:
    from framaflux.cli import build_parser

    parser = build_parser()
    plan_args = parser.parse_args(
        ["plan", "clips", "--music", "song.mp3", "--style", "stil.json"]
    )
    assert plan_args.style == "stil.json"
    style_args = parser.parse_args(["style", "reels", "--no-beats", "--json"])
    assert style_args.folder == "reels"
    assert style_args.no_beats is True and style_args.json is True
    assert parser.parse_args(["plan", "clips", "--music", "song.mp3"]).style is None


@needs_ffmpeg
def test_style_cli_writes_profile_and_plan_uses_it(tmp_path: Path, monkeypatch) -> None:
    reels = tmp_path / "reels"
    reels.mkdir()
    _make_reel(reels / "reel1.mp4")
    out = tmp_path / "style.json"
    monkeypatch.chdir(tmp_path)
    assert main(["style", str(reels), "--no-beats", "-o", str(out), "--no-color"]) == 0
    profile = json.loads(out.read_text(encoding="utf-8"))
    assert profile["aspect"] == "16:9"
    assert profile["shots"]["median"] is not None
