"""Verify a rendered MP4 and the beat alignment of its plan."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from . import brand
from .errors import FramaFluxError
from .scan import probe_clip, write_json

LOUDNESS_TOLERANCE_LU = 1.5


def measure_loudness(path: str | Path) -> float | None:
    """Measure integrated loudness (LUFS) with FFmpeg's ebur128 filter."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FramaFluxError("ffmpeg nu a fost găsit în PATH.")
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-nostats",
        "-i",
        str(path),
        "-map",
        "0:a:0",
        "-af",
        "ebur128=peak=true",
        "-f",
        "null",
        "-",
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise FramaFluxError(f"Nu pot măsura volumul cu FFmpeg: {exc}") from exc
    if proc.returncode != 0:
        return None
    matches = re.findall(r"I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", proc.stderr or "")
    if not matches:
        return None
    return round(float(matches[-1]), 2)


def verify_video(
    path: str | Path,
    plan: dict[str, Any] | None = None,
    loudness_tolerance: float = LOUDNESS_TOLERANCE_LU,
) -> dict[str, Any]:
    """Probe the rendered file and compare it with the plan, if provided."""
    video = Path(path)
    if not video.is_file():
        raise FramaFluxError(f"Fișierul video nu există: {video}")
    info = probe_clip(video)
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    measured: dict[str, Any] = {
        "duration": info["duration"],
        "width": info["width"],
        "height": info["height"],
        "fps": info["fps"],
        "video_codec": info["video_codec"],
        "has_audio": info["has_audio"],
        "audio_codec": info.get("audio_codec", ""),
        "audio_sample_rate": info.get("audio_sample_rate", 0),
        "audio_channels": info.get("audio_channels", 0),
        "size_bytes": info.get("size_bytes", 0),
    }

    check("Flux video", info["video_codec"] == "h264", info["video_codec"] or "lipsă")
    check("Audio prezent", bool(info["has_audio"]), info.get("audio_codec") or "lipsă")

    expected_audio_rate = 48000
    montage = bool(
        plan is not None
        and (
            plan.get("mode") == "montage"
            or (plan.get("timeline") or {}).get("mode") == "montage"
        )
    )
    silent_montage = bool(
        montage and str((plan.get("audio") or {}).get("source") or "source") != "source"
    )
    if plan is not None:
        project = plan["project"]
        timeline = plan["timeline"]
        diag = plan.get("diagnostics", {})
        expected_audio_rate = int(plan.get("render", {}).get("audio_rate", 48000))
        measured["mode"] = "montage" if montage else "slideshow"

        check(
            "Rezoluție",
            (info["width"], info["height"]) == (int(project["width"]), int(project["height"])),
            f"{info['width']}x{info['height']} (aștept {project['width']}x{project['height']})",
        )
        check(
            "FPS",
            abs(info["fps"] - float(project["fps"])) <= 0.05,
            f"{info['fps']:.3f} (aștept {project['fps']})",
        )
        expected_duration = float(timeline["duration"])
        check(
            "Durată",
            abs(info["duration"] - expected_duration) <= 0.15,
            f"{info['duration']:.3f}s (plan {expected_duration:.3f}s)",
        )
        target = float(timeline["target_duration"])
        tolerance = float(timeline.get("duration_tolerance", 5.0))
        plan_duration = float(timeline["duration"])
        cuts = int(diag.get("cuts", 0))
        cuts_on_beat = int(diag.get("cuts_on_beat", 0))
        ratio = float(diag.get("on_beat_ratio", 0.0))
        if montage:
            segments = plan.get("segments") or []
            contiguous = True
            cursor = 0
            for segment in segments:
                start = int(segment.get("start_frame", -1))
                end = int(segment.get("end_frame", -1))
                if start != cursor or end <= start:
                    contiguous = False
                    break
                source_out = float(segment.get("source_out", 0.0))
                if source_out > float(segment.get("clip_duration", source_out)) + 0.05:
                    contiguous = False
                    break
                cursor = end
            contiguous = contiguous and cursor == int(timeline.get("end_frame", cursor))
            check(
                "Structură montaj",
                contiguous,
                f"{len(segments)} segmente continue, fără suprapuneri",
            )
            check(
                "Țintă durată",
                plan_duration <= target + tolerance + 1e-6,
                f"{plan_duration:.2f}s ≤ țintă {target:.2f}s + {tolerance:.2f}s",
            )
            measured["cuts"] = cuts
            measured["cuts_on_beat"] = None
            measured["on_beat_ratio"] = None
            measured["segments"] = len(segments)
        else:
            check(
                "Țintă durată",
                abs(plan_duration - target) <= tolerance + 1e-6,
                f"{plan_duration:.2f}s față de ținta {target:.2f}s ±{tolerance:.2f}s",
            )
            check(
                "Tăieturi pe ritm",
                ratio >= 0.9,
                f"{cuts_on_beat}/{cuts} pe bătaie ({ratio * 100:.0f}%), prag 90%",
            )
            measured["cuts_on_beat"] = cuts_on_beat
            measured["on_beat_ratio"] = ratio
        measured["cuts"] = cuts
        measured["plan_duration"] = round(plan_duration, 4)

    if info["has_audio"]:
        check(
            "Rata audio",
            int(info.get("audio_sample_rate", 0)) == expected_audio_rate,
            f"{info.get('audio_sample_rate', 0)} Hz (aștept {expected_audio_rate})",
        )
        loudness = measure_loudness(video)
        measured["loudness_lufs"] = loudness
        if plan is not None and not silent_montage:
            target_lufs = float(plan["audio"].get("loudness_lufs", -14.0))
            if loudness is None:
                check("Volum (LUFS)", False, "nu am putut măsura volumul")
            else:
                check(
                    "Volum (LUFS)",
                    abs(loudness - target_lufs) <= loudness_tolerance,
                    f"{loudness:.1f} LUFS (țintă {target_lufs:.1f} ±{loudness_tolerance:.1f})",
                )
    else:
        measured["loudness_lufs"] = None

    return {
        "file": str(video.resolve()),
        "ok": all(c["ok"] for c in checks),
        "checks": checks,
        "measured": measured,
    }


def save_report(report: dict[str, Any], path: str | Path | None = None) -> Path | None:
    if path is None:
        return None
    return write_json(path, report)


def summary_line(report: dict[str, Any]) -> str:
    m = report["measured"]
    parts = [
        f"{m['duration']:.1f} s",
        f"{m['width']}x{m['height']}",
        f"{m['fps']:.0f} fps",
    ]
    if m.get("loudness_lufs") is not None:
        parts.append(f"{m['loudness_lufs']:.1f} LUFS")
    if m.get("mode") == "montage":
        if m.get("segments") is not None:
            parts.append(f"{m['segments']} segmente montaj")
    elif "cuts" in m:
        parts.append(f"{m['cuts']} tăieturi, {m['cuts_on_beat']} pe ritm")
    return " · ".join(parts)


def print_verification(report: dict[str, Any]) -> None:
    brand.emit()
    brand.emit("  " + brand.bright("verify · rezultatul randării"))
    brand.emit("  " + brand.deep("-" * 72))
    for item in report["checks"]:
        mark = brand.style(brand.OK, brand.GOLD_BRIGHT) if item["ok"] else brand.style(brand.FAIL, brand.ERROR)
        name = f"{item['name']:<20}"
        brand.emit(f"  {mark} {brand.cream(name)} {brand.muted(item['detail'])}")
    brand.emit("  " + brand.deep("-" * 72))
    if report["ok"]:
        brand.emit("  " + brand.style(brand.OK, brand.GOLD_BRIGHT) + " " + brand.cream("Toate verificările au trecut."))
    else:
        brand.emit("  " + brand.style(brand.FAIL, brand.ERROR) + " " + brand.error("Unele verificări au eșuat."))
    brand.emit("  " + brand.muted(str(report["file"])))
    brand.emit("  " + brand.cream(summary_line(report)))
    brand.emit()
