"""End-to-end test with tiny synthetic clips and a click track.

Skipped automatically when FFmpeg, librosa or soundfile are not installed.
No real media is committed: everything is generated under pytest's tmp_path.
"""

from __future__ import annotations

import copy
import shutil
import subprocess
from pathlib import Path

import pytest

from framaflux.config import DEFAULT_CONFIG
from framaflux.plan import build_plan, validate_plan
from framaflux.render import render_plan
from framaflux.scan import scan_folder
from framaflux.verify import verify_video

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg lipsește")


def _make_clip(path: Path, size: str, hue: int, duration: float = 3.2) -> None:
    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size={size}:rate=24:duration={duration}",
        "-vf",
        f"hue=h={hue}",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "30",
        "-pix_fmt",
        "yuv420p",
        str(path),
    ]
    subprocess.run(cmd, check=True, capture_output=True)


def _make_click_track(path: Path, duration: float = 8.0) -> None:
    import numpy as np
    import soundfile as sf

    sr = 48000
    t = np.arange(int(sr * duration)) / sr
    y = 0.08 * np.sin(2 * np.pi * 55 * t) + 0.05 * np.sin(2 * np.pi * 220 * t)
    for beat in np.arange(0.0, duration, 0.5):
        i0 = int(beat * sr)
        n = int(0.05 * sr)
        if i0 + n > len(y):
            break
        tt = np.arange(n) / sr
        y[i0 : i0 + n] += 0.8 * np.sin(2 * np.pi * 120 * tt) * np.exp(-tt * 45)
        y[i0 : i0 + n] += 0.4 * np.sin(2 * np.pi * 1000 * tt) * np.exp(-tt * 80)
    sf.write(str(path), y.astype("float32"), sr)


def test_auto_command_runs_the_whole_chain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("librosa")
    pytest.importorskip("soundfile")
    from framaflux.cli import main

    clips = tmp_path / "clips"
    clips.mkdir()
    _make_clip(clips / "clip1.mp4", "320x180", 0)
    _make_clip(clips / "clip2.mp4", "320x180", 120)
    music = tmp_path / "beat.wav"
    _make_click_track(music)

    monkeypatch.chdir(tmp_path)
    out = tmp_path / "renders" / "auto.mp4"
    plan_out = tmp_path / "auto_plan.json"
    code = main(
        [
            "auto",
            str(clips),
            "--music",
            str(music),
            "--target",
            "4",
            "--width",
            "320",
            "--height",
            "180",
            "--fps",
            "24",
            "--plan-out",
            str(plan_out),
            "-o",
            str(out),
            "--no-color",
        ]
    )
    assert code == 0
    assert plan_out.is_file() and out.is_file()
    assert out.with_suffix(".verify.json").is_file()
    report = tmp_path / "output" / "clips_raport.md"
    assert report.is_file()
    assert report.read_text(encoding="utf-8").startswith("# FramaFlux")


def test_full_pipeline_from_folder_to_verified_mp4(tmp_path: Path) -> None:
    pytest.importorskip("librosa")
    pytest.importorskip("soundfile")

    clips = tmp_path / "clips"
    clips.mkdir()
    _make_clip(clips / "clip1.mp4", "320x180", 0)
    _make_clip(clips / "clip2.mp4", "240x320", 120)  # portrait clip, must be cropped
    _make_clip(clips / "clip10.mp4", "320x180", 240)

    music = tmp_path / "beat.wav"
    _make_click_track(music)

    scan = scan_folder(clips)
    assert [c["file"] for c in scan["clips"]] == ["clip1.mp4", "clip2.mp4", "clip10.mp4"]
    assert scan["clips"][1]["width"] == 240 and scan["clips"][1]["height"] == 320
    assert scan["highlighted_clips"] == 3
    for clip in scan["clips"]:
        curve = clip["highlights"]
        assert isinstance(curve, dict)
        assert curve["fps"] == 4.0
        assert curve["frame_count"] >= 8
        assert curve["scores"]

    from framaflux.beats import analyze_beats

    beat_data = analyze_beats(music)
    assert 90 <= beat_data["bpm"] <= 150
    assert len(beat_data["beats"]) >= 10
    for key in ("beat_energy", "beat_onset", "beat_peak", "beat_novelty"):
        assert len(beat_data[key]) == len(beat_data["beats"])
        assert all(value >= 0.0 for value in beat_data[key])

    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["project"].update({"width": 320, "height": 180, "fps": 24})
    cfg["timeline"].update({"target_duration": 4.0, "duration_tolerance": 1.5})
    plan = build_plan(scan, beat_data, cfg, name="Synthetic Demo")
    validate_plan(plan)
    assert 2.5 <= plan["timeline"]["duration"] <= 5.5
    assert plan["project"]["slug"] == "synthetic-demo"
    assert plan["diagnostics"]["used_cut_mode"] == "music"
    assert plan["diagnostics"]["cuts_on_beat"] == plan["diagnostics"]["cuts"]
    assert plan["diagnostics"]["highlighted_clips"] == 3
    for seg in plan["segments"]:
        assert seg["source_interest"] is not None
        assert 0.0 < seg["source_in"] < seg["source_out"] < seg["clip_duration"]

    out = tmp_path / "out" / "synthetic.mp4"
    result = render_plan(plan, out)
    assert Path(result["output"]).is_file()
    assert result["size_bytes"] > 1000

    report = verify_video(out, plan)
    assert report["ok"] is True, report
    m = report["measured"]
    assert (m["width"], m["height"]) == (320, 180)
    assert abs(m["fps"] - 24) <= 0.05
    assert abs(m["duration"] - plan["timeline"]["duration"]) <= 0.15
    assert m["has_audio"] is True
    assert m["audio_sample_rate"] == 48000
    assert abs(m["loudness_lufs"] - (-14.0)) <= 1.5
    assert m["on_beat_ratio"] == 1.0
