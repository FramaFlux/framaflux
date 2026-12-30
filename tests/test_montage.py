"""Tests for the Montaj workflow (one long recording, no music)."""

from __future__ import annotations

from pathlib import Path

import pytest

from framaflux.errors import FramaFluxError
from framaflux.montage import (
    build_montage_plan,
    montage_plan_from_settings,
    speech_ranges,
)
from framaflux.plan import validate_plan
from framaflux.premiere import build_fcp7_xml
from framaflux.render import render_plan
from framaflux.report import build_plan_report


def _source(tmp_path: Path, *, duration: float, has_audio: bool = True) -> tuple[Path, dict]:
    video = tmp_path / "filmare lunga.mp4"
    video.write_bytes(b"x")
    info = {
        "file": video.name,
        "path": str(video),
        "duration": duration,
        "width": 1280,
        "height": 720,
        "fps": 30.0,
        "rotation": 0,
        "video_codec": "h264",
        "pix_fmt": "yuv420p",
        "has_audio": has_audio,
        "audio_codec": "aac" if has_audio else "",
    }
    return video, info


def _silences() -> list[dict[str, float]]:
    # 20 s of speech, 10 s pause, 15 s speech, 25 s pause, 10 s speech.
    return [
        {"start": 20.0, "end": 30.0},
        {"start": 45.0, "end": 70.0},
    ]


def _curve(peak_at: float) -> dict:
    # 1 sample per second for a 90 s recording; the window near ``peak_at`` wins.
    scores = [0.1] * 90
    for second in range(int(peak_at), int(peak_at) + 4):
        if second < len(scores):
            scores[second] = 0.95
    return {"fps": 1.0, "frame_count": len(scores), "scores": scores}


def test_speech_ranges_inverts_and_pads_silences() -> None:
    ranges = speech_ranges(90.0, _silences())
    assert ranges == [(0.0, 20.06), (29.94, 45.06), (69.94, 90.0)]

    assert speech_ranges(10.0, [{"start": 0.0, "end": 10.0}]) == []
    assert speech_ranges(0.0, []) == []


def test_pauses_auto_cuts_silences_and_keeps_source_audio(tmp_path: Path) -> None:
    video, info = _source(tmp_path, duration=90.0)
    plan = build_montage_plan(
        video,
        info=info,
        name="Predica",
        mode="auto",
        target_duration=40.0,
        silences=_silences(),
        analyze_highlights=False,
    )

    validate_plan(plan)
    assert plan["mode"] == "montage"
    assert plan["timeline"]["mode"] == "montage"
    assert plan["timeline"]["cut_mode"] == "pauses"
    assert plan["diagnostics"]["used_cut_mode"] == "pauses"
    assert plan["diagnostics"]["audio_source"] == "source"
    assert plan["audio"]["source"] == "source"
    assert plan["audio"]["beats"] == []
    assert plan["audio"]["bpm"] is None
    assert plan["effects"] is None
    assert plan["style"] is None
    assert plan["project"]["name"] == "Predica"
    assert plan["clips"]["count"] == 1
    assert plan["diagnostics"]["silence_seconds"] == 35.0

    segments = plan["segments"]
    assert segments
    assert all(seg["clip"] == video.name for seg in segments)
    assert all(seg["cut_reason"] == "pauză tăiată" for seg in segments)
    # No segment may start inside a silent interval.
    for seg in segments:
        middle = (seg["source_in"] + seg["source_out"]) / 2
        assert not any(s["start"] < middle < s["end"] for s in _silences())
    assert plan["timeline"]["duration"] <= 40.0 + 1e-6
    assert segments[0]["source_in"] == pytest.approx(0.0)
    assert segments[-1]["source_out"] <= 90.0


def test_pauses_target_can_be_shorter_than_speech(tmp_path: Path) -> None:
    video, info = _source(tmp_path, duration=90.0)
    plan = build_montage_plan(
        video,
        info=info,
        mode="pauses",
        target_duration=12.0,
        silences=_silences(),
        analyze_highlights=False,
    )
    assert plan["diagnostics"]["used_cut_mode"] == "pauses"
    assert plan["timeline"]["duration"] == pytest.approx(12.0, abs=0.05)


def test_silent_recording_uses_highlights_and_silent_audio(tmp_path: Path) -> None:
    video, info = _source(tmp_path, duration=90.0, has_audio=False)
    plan = build_montage_plan(
        video,
        info=info,
        mode="auto",
        target_duration=20.0,
        segment_length=4.0,
        highlights=_curve(60.0),
    )

    validate_plan(plan)
    assert plan["diagnostics"]["used_cut_mode"] == "highlights"
    assert plan["diagnostics"]["audio_source"] == "silent"
    assert plan["audio"]["source"] == "silent"
    assert plan["audio"]["file"] is None
    assert plan["audio"]["beats"] == []
    assert plan["effects"] is None
    assert plan["diagnostics"]["silence_seconds"] == 0.0
    assert plan["segments"]
    assert all(seg["cut_reason"] == "moment ales" for seg in plan["segments"])
    # The best window is around the injected 60-64 s peak, not the start.
    assert any(seg["source_in"] <= 62.0 <= seg["source_out"] for seg in plan["segments"])
    assert plan["timeline"]["duration"] <= 20.0 + 1e-6
    assert plan["diagnostics"]["average_interest"] is not None


def test_pauses_requested_without_audio_falls_back_to_highlights(tmp_path: Path) -> None:
    video, info = _source(tmp_path, duration=30.0, has_audio=False)
    plan = build_montage_plan(
        video,
        info=info,
        mode="pauses",
        target_duration=20.0,
        highlights=_curve(10.0),
    )
    assert plan["diagnostics"]["used_cut_mode"] == "highlights"
    assert any("pistă audio" in warning for warning in plan["diagnostics"]["warnings"])


def test_auto_without_meaningful_pauses_uses_highlights(tmp_path: Path) -> None:
    video, info = _source(tmp_path, duration=90.0)
    plan = build_montage_plan(
        video,
        info=info,
        mode="auto",
        target_duration=20.0,
        silences=[{"start": 30.0, "end": 30.1}],
        highlights=_curve(40.0),
    )
    assert plan["diagnostics"]["used_cut_mode"] == "highlights"


def test_short_recording_is_kept_whole_with_warning(tmp_path: Path) -> None:
    video, info = _source(tmp_path, duration=12.0, has_audio=False)
    plan = build_montage_plan(
        video,
        info=info,
        mode="auto",
        target_duration=60.0,
        highlights=_curve(5.0),
    )
    assert len(plan["segments"]) == 1
    assert plan["timeline"]["duration"] == pytest.approx(12.0, abs=0.05)
    assert any("sub ținta" in warning for warning in plan["diagnostics"]["warnings"])


def test_montage_plan_from_settings_and_report(tmp_path: Path) -> None:
    video, info = _source(tmp_path, duration=90.0)
    plan = montage_plan_from_settings(
        video,
        {
            "name": "Montaj test",
            "mode": "pauses",
            "target_duration": 30,
            "segment_length": 4,
            "min_silence": 0.5,
            "silence_db": -30,
            "width": 1920,
            "height": 1080,
            "fps": 30,
        },
        info=info,
    )
    assert plan["project"]["width"] == 1920
    assert plan["timeline"]["duration"] <= 30.0 + 1e-6
    assert plan["diagnostics"]["min_silence_seconds"] == 0.5
    assert plan["diagnostics"]["silence_threshold_db"] == -30.0

    report = build_plan_report(plan)
    assert report.startswith("# FramaFlux — Raport de montaj: Montaj test")
    assert "## Pe scurt" in report
    assert "## Avertismente" in report
    assert "Adaugă Subtitrare" in report


def test_montage_rejects_subtitles_effects_and_premiere(tmp_path: Path) -> None:
    video, info = _source(tmp_path, duration=90.0)
    plan = build_montage_plan(
        video,
        info=info,
        mode="pauses",
        target_duration=20.0,
        silences=_silences(),
        analyze_highlights=False,
    )
    with pytest.raises(FramaFluxError, match="subtitrări"):
        render_plan(plan, tmp_path / "out.mp4", subtitles=tmp_path / "subs.ass")
    with pytest.raises(FramaFluxError, match="subtitrări"):
        render_plan(
            plan,
            tmp_path / "out.mp4",
            effects={"enabled": True, "flash": True, "zoom": False, "title": False},
        )
    with pytest.raises(FramaFluxError, match="Slideshow"):
        build_fcp7_xml(plan)
