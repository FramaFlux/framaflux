"""Tests for the Markdown plan report (read before rendering and from chat)."""

from __future__ import annotations

import copy
import re
from pathlib import Path

import pytest

from framaflux.cli import main
from framaflux.config import DEFAULT_CONFIG
from framaflux.errors import FramaFluxError
from framaflux.plan import build_plan
from framaflux.report import build_plan_report, export_report
from framaflux.scan import write_json


def _make_plan(tmp_path: Path, *, name: str = "Test Raport", reuse: bool = False) -> dict:
    folder = tmp_path / "clips"
    folder.mkdir(exist_ok=True)
    files = (
        ["clip1.mp4", "clip2.mp4"]
        if reuse
        else ["clip1.mp4", "clip2.mp4", "clip3.mp4", "clip4.mp4"]
    )
    clips = [
        {
            "file": file_name,
            "path": str(folder / file_name),
            "duration": 6.0,
            "width": 1280,
            "height": 720,
            "fps": 30.0,
            "rotation": 0,
            "video_codec": "h264",
            "pix_fmt": "yuv420p",
            "has_audio": False,
            "audio_codec": "",
        }
        for file_name in files
    ]
    scan = {"folder": str(folder), "clip_count": len(clips), "clips": clips}
    beats_at = [round(0.5 + 0.5 * i, 3) for i in range(60)]
    beats = {
        "file": str(tmp_path / "Piesă Test.mp3"),
        "duration": 30.0,
        "sample_rate": 22050,
        "bpm": 120.0,
        "beat_count": len(beats_at),
        "beats": beats_at,
        "beat_energy": [0.5] * len(beats_at),
        "warnings": [],
    }
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["project"].update({"width": 1280, "height": 720, "fps": 30})
    cfg["timeline"].update(
        {
            "target_duration": 10.0,
            "duration_tolerance": 1.0,
            "cut_mode": "fixed",
            "cut_every_beats": 2,
            "order": "folder",
        }
    )
    return build_plan(scan, beats, cfg, name=name)


def test_report_markdown_contains_summary_segments_and_next_steps(tmp_path: Path) -> None:
    plan = _make_plan(tmp_path)
    plan_file = "output/demo_plan.json"
    text = build_plan_report(plan, plan_path=plan_file)

    assert text.startswith("# FramaFlux — Raport de plan: Test Raport\n")
    assert "**Black is the stage. Gold is the light.**" in text
    assert "`output/demo_plan.json`" in text
    assert "## Pe scurt" in text
    assert "| Format | 1280×720 · 30 fps · 16:9 |" in text
    assert "| Proiect | Test Raport `test-raport` |" in text
    assert "| Piesă | Piesă Test.mp3 · 120,0 BPM ·" in text
    segments = plan["segments"]
    assert f"| Segmente | {len(segments)} ·" in text
    assert "| Tăieturi |" in text
    assert "pe ritm (100%)" in text
    assert "## Cele" in text and "tăieturi și cele" in text
    for seg in segments:
        assert f"| {seg['index']} | {seg['clip']} |" in text
    assert "| 1 | clip1.mp4 |" in text
    assert "| început |" in text
    assert "## Ritmul tăieturilor" in text
    assert "Grafic" in text
    assert "█" in text
    assert "## Ordinea clipurilor" in text
    assert "## Avertismente" in text
    assert "Niciun avertisment" in text
    assert "## Pași următori" in text
    assert f'framaflux render "{plan_file}"' in text
    assert f'framaflux export-premiere "{plan_file}"' in text
    assert "Piesa originală pe A1" in text
    assert "pe mute" in text


def test_report_shows_fixed_rhythm_warnings_and_escapes_names(tmp_path: Path) -> None:
    plan = _make_plan(tmp_path)
    plan["diagnostics"]["warnings"] = ["Atenție la durată."]
    plan["segments"][1]["clip"] = "clip|cu|bare.mp4"
    text = build_plan_report(plan)

    assert "fix, la fiecare 2 bătăi" in text
    diag = plan["diagnostics"]
    assert f"{diag['cut_spacing_min']}–{diag['cut_spacing_max']} bătăi" in text
    assert "- ⚠ Atenție la durată." in text
    assert "Niciun avertisment" not in text
    assert r"clip\|cu\|bare.mp4" in text
    assert "`output/test-raport_plan.json`" in text
    # Escaped pipes stay inside the clip cell: the row still has 10 columns.
    row = next(line for line in text.splitlines() if r"clip\|cu\|bare.mp4" in line)
    assert len(re.findall(r"(?<!\\)\|", row)) - 1 == 10


def test_report_reused_clips_are_listed_with_segment_numbers(tmp_path: Path) -> None:
    plan = _make_plan(tmp_path, reuse=True)
    assert plan["diagnostics"]["repeated_uses"] > 0
    text = build_plan_report(plan)

    assert "refolosiri" in text
    assert "refolosesc un clip deja folosit" in text
    assert "| 1 | clip1.mp4 |" in text
    assert "| 2 | clip2.mp4 |" in text


def test_export_report_cli_and_default_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = _make_plan(tmp_path)
    plan_path = tmp_path / "plan.json"
    write_json(plan_path, plan)
    monkeypatch.chdir(tmp_path)

    assert main(["report", str(plan_path), "--no-color"]) == 0
    default = tmp_path / "output" / "test-raport_raport.md"
    assert default.is_file()
    text = default.read_text(encoding="utf-8")
    assert str(plan_path) in text
    assert "## Pași următori" in text

    custom = tmp_path / "custom" / "raport.md"
    assert main(["report", str(plan_path), "-o", str(custom)]) == 0
    assert custom.is_file()

    assert export_report(plan, custom) == custom
    with pytest.raises(FramaFluxError):
        export_report({"version": 999})
