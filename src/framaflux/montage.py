"""Montaj dintr-o singură filmare lungă: fără piesă audio, fără ritm.

Două strategii simple și locale:

- ``pauses`` taie tăcerile/pauzele detectate cu FFmpeg ``silencedetect`` și
  păstrează intervalele vorbite, în ordine cronologică;
- ``highlights`` alege ferestrele cele mai interesante după curba de interes
  a cadrelor (mișcare, claritate, culoare), tot în ordine cronologică;
- ``auto`` folosește pauzele când filmarea are pauze reale, altfel momentele
  cele mai interesante.

Planul are aceeași structură ca planul Slideshow, ca randarea și verificarea
să poată fi partajate. Audio-ul este cel original al filmării (tăiat pe
segmente) sau liniște, dacă filmarea nu are pistă audio.
"""

from __future__ import annotations

import math
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .errors import FramaFluxError
from .highlights import analyze_clip_highlights, window_score
from .plan import PLAN_VERSION, aspect_label, slugify, validate_plan
from .scan import probe_clip

MONTAGE_MODES = ("auto", "pauses", "highlights")
DEFAULT_SEGMENT_SECONDS = 4.0
DEFAULT_MIN_SILENCE = 0.35
DEFAULT_SILENCE_DB = -35.0


def detect_silences(
    path: str | Path,
    *,
    noise_db: float = DEFAULT_SILENCE_DB,
    min_silence: float = DEFAULT_MIN_SILENCE,
    timeout: float = 300.0,
) -> list[dict[str, float]]:
    """Return silent intervals using FFmpeg's ``silencedetect`` filter."""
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
        "0:a:0?",
        "-af",
        f"silencedetect=noise={noise_db}dB:d={min_silence}",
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
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if proc.returncode != 0:
        return []
    text = proc.stderr or ""
    starts = [float(m) for m in re.findall(r"silence_start:\s*(-?\d+(?:\.\d+)?)", text)]
    ends = [float(m) for m in re.findall(r"silence_end:\s*(-?\d+(?:\.\d+)?)", text)]
    silences: list[dict[str, float]] = []
    for index, start in enumerate(starts):
        if index < len(ends):
            end = ends[index]
        else:
            end = 1e12  # silence runs to the end of the file; clamped by the caller
        start = max(0.0, start)
        if end > start:
            silences.append({"start": round(start, 3), "end": round(end, 3)})
    return silences


def speech_ranges(
    duration: float,
    silences: list[dict[str, float]],
    *,
    pad: float = 0.06,
    min_length: float = 0.35,
) -> list[tuple[float, float]]:
    """Invert silent intervals into padded, merged speaking intervals."""
    if duration <= 0:
        return []
    merged: list[list[float]] = []
    for item in sorted(silences, key=lambda s: float(s.get("start", 0.0))):
        start = max(0.0, min(duration, float(item.get("start", 0.0))))
        end = min(duration, float(item.get("end", duration)))
        if end <= start:
            continue
        if merged and start <= merged[-1][1] + 1e-6:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])

    gaps: list[tuple[float, float]] = []
    cursor = 0.0
    for start, end in merged:
        if start - cursor >= min_length:
            gaps.append((cursor, start))
        cursor = max(cursor, end)
    if duration - cursor >= min_length:
        gaps.append((cursor, duration))

    padded: list[tuple[float, float]] = []
    for start, end in gaps:
        left = max(0.0, start - pad)
        right = min(duration, end + pad)
        if padded and left <= padded[-1][1] + 0.02:
            padded[-1] = (padded[-1][0], max(padded[-1][1], right))
        else:
            padded.append((left, right))
    return [(a, b) for a, b in padded if b - a >= min_length]


def _frame_round(value: float) -> float:
    return round(float(value), 4)


def _even_dimension(value: int) -> int:
    value = int(value)
    return value - (value % 2)


def _intervals_to_frames(
    intervals: list[tuple[float, float]],
    fps: int,
    source_frames: int,
    target_frames: int,
) -> list[tuple[int, int]]:
    """Turn source second intervals into frame windows that fit the target."""
    windows: list[tuple[int, int]] = []
    used = 0
    for start, end in intervals:
        if used >= target_frames:
            break
        in_frame = max(0, min(source_frames - 1, round(start * fps)))
        out_frame = max(in_frame + 1, min(source_frames, round(end * fps)))
        frames = min(out_frame - in_frame, target_frames - used)
        if frames < max(1, round(0.25 * fps)):
            continue
        windows.append((in_frame, in_frame + frames))
        used += frames
    return windows


def _pause_intervals(
    duration: float,
    silences: list[dict[str, float]],
    target: float,
) -> list[tuple[float, float]]:
    ranges = speech_ranges(duration, silences)
    if not ranges:
        return []
    selected: list[tuple[float, float]] = []
    total = 0.0
    for start, end in ranges:
        length = end - start
        remaining = target - total
        if remaining <= 0.2:
            break
        if length <= remaining:
            selected.append((start, end))
            total += length
        elif not selected or remaining >= 2.0:
            selected.append((start, start + remaining))
            total += remaining
            break
        else:
            break
    return selected


def _highlight_intervals(
    duration: float,
    highlights: dict[str, Any] | None,
    target: float,
    segment_length: float,
) -> list[tuple[float, float]]:
    if duration <= 0:
        return []
    if duration <= target:
        return [(0.0, duration)]
    window = max(1.0, min(segment_length, duration, target))
    if not isinstance(highlights, dict) or not highlights.get("scores"):
        intervals: list[tuple[float, float]] = []
        cursor = 0.0
        while cursor < duration - 0.05 and cursor < target:
            length = min(window, duration - cursor, target - cursor)
            if length < 0.25:
                break
            intervals.append((cursor, cursor + length))
            cursor += length
        return intervals

    step = max(0.5, window / 2.0)
    ranked: list[tuple[float, float, float]] = []
    start = 0.0
    while start + window <= duration + 1e-6:
        score = window_score(highlights, start, start + window)
        ranked.append((float(score if score is not None else 0.5), start, window))
        start += step
    if not ranked:
        ranked = [(0.5, 0.0, min(window, duration))]
    ranked.sort(key=lambda item: (-item[0], item[1]))

    chosen: list[tuple[float, float]] = []
    total = 0.0
    for _score, candidate_start, _candidate_window in ranked:
        if total >= target - 0.05:
            break
        remaining = target - total
        length = min(window, duration - candidate_start, remaining)
        if length < 0.5:
            continue
        candidate_end = candidate_start + length
        overlap = any(
            candidate_start < end - 0.02 and candidate_end > start + 0.02
            for start, end in chosen
        )
        if overlap:
            continue
        chosen.append((candidate_start, candidate_end))
        total += length
    chosen.sort(key=lambda item: item[0])
    return chosen


def _score_interval(highlights: dict[str, Any] | None, start: float, end: float) -> float | None:
    if not highlights:
        return None
    return window_score(highlights, start, end)


def _resolve_mode(
    requested: str,
    info: dict[str, Any],
    silences: list[dict[str, float]],
    speech: list[tuple[float, float]],
    duration: float,
) -> str:
    mode = requested if requested in MONTAGE_MODES else "auto"
    if mode == "auto":
        if info.get("has_audio") and speech and len(silences) > 0:
            silent_seconds = sum(max(0.0, s["end"] - s["start"]) for s in silences)
            return "pauses" if silent_seconds >= 0.3 else "highlights"
        return "highlights"
    return mode


def build_montage_plan(
    video: str | Path,
    *,
    info: dict[str, Any] | None = None,
    name: str | None = None,
    mode: str = "auto",
    target_duration: float = 60.0,
    segment_length: float = DEFAULT_SEGMENT_SECONDS,
    min_silence: float = DEFAULT_MIN_SILENCE,
    silence_db: float = DEFAULT_SILENCE_DB,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    fade_out: float = 1.5,
    loudness_lufs: float = -14.0,
    silences: list[dict[str, float]] | None = None,
    highlights: dict[str, Any] | None = None,
    analyze_highlights: bool = True,
) -> dict[str, Any]:
    """Build a montage plan from one long recording (no music, no beat)."""
    source = Path(video).resolve()
    if not source.is_file():
        raise FramaFluxError(f"Filmarea nu există: {source}")
    if info is None:
        info = probe_clip(source)
    duration = float(info.get("duration") or 0.0)
    if duration <= 0.5:
        raise FramaFluxError("Filmarea este prea scurtă pentru un montaj.")
    if target_duration <= 0:
        raise FramaFluxError("Durata țintă trebuie să fie pozitivă.")
    if fps <= 0:
        raise FramaFluxError("FPS-ul trebuie să fie pozitiv.")
    width = _even_dimension(width)
    height = _even_dimension(height)
    if width <= 0 or height <= 0:
        raise FramaFluxError("Rezoluția trebuie să aibă dimensiuni pare pentru H.264.")

    requested_mode = mode if mode in MONTAGE_MODES else "auto"
    warnings: list[str] = []
    if requested_mode not in MONTAGE_MODES:
        warnings.append(f"Mod necunoscut „{mode}”; folosesc automat.")

    has_audio = bool(info.get("has_audio"))
    detected_silences: list[dict[str, float]] = []
    if has_audio:
        if silences is not None:
            detected_silences = [
                {"start": float(s["start"]), "end": float(s["end"])} for s in silences
            ]
        elif requested_mode in ("auto", "pauses"):
            detected_silences = detect_silences(
                source, noise_db=silence_db, min_silence=min_silence
            )
    detected_silences = [
        {"start": max(0.0, s["start"]), "end": min(duration, s["end"])}
        for s in detected_silences
        if min(duration, s["end"]) > max(0.0, s["start"])
    ]
    speech = speech_ranges(duration, detected_silences) if has_audio else []
    used_mode = _resolve_mode(requested_mode, info, detected_silences, speech, duration)
    if requested_mode == "pauses" and not has_audio:
        warnings.append("Filmarea nu are pistă audio; aleg momentele cele mai interesante.")
        used_mode = "highlights"
    elif used_mode == "pauses" and not speech:
        warnings.append("Nu am găsit intervale vorbite între pauze; aleg momentele cele mai interesante.")
        used_mode = "highlights"

    highlight_curve: dict[str, Any] | None = highlights
    if used_mode == "highlights" and highlight_curve is None and analyze_highlights:
        try:
            highlight_curve = analyze_clip_highlights(source)
        except Exception:  # noqa: BLE001 - analysis is optional, never breaks the plan
            highlight_curve = None

    target = float(target_duration)
    if used_mode == "pauses":
        intervals = _pause_intervals(duration, detected_silences, target)
        if not intervals:
            warnings.append("Pauzele nu au lăsat niciun interval util; aleg momentele cele mai interesante.")
            used_mode = "highlights"
            if highlight_curve is None and analyze_highlights:
                try:
                    highlight_curve = analyze_clip_highlights(source)
                except Exception:  # noqa: BLE001
                    highlight_curve = None
    if used_mode == "highlights":
        intervals = _highlight_intervals(duration, highlight_curve, target, segment_length)
    if not intervals:
        raise FramaFluxError("Nu am putut alege niciun segment din filmare.")

    source_frames = max(1, math.floor(duration * fps + 1e-6))
    target_frames = max(1, round(target * fps))
    windows = _intervals_to_frames(intervals, fps, source_frames, target_frames)
    if not windows:
        raise FramaFluxError("Segmentele alese sunt prea scurte pentru randare.")

    segments: list[dict[str, Any]] = []
    boundaries: list[int] = [0]
    timeline_frame = 0
    for index, (in_frame, out_frame) in enumerate(windows, start=1):
        frames = out_frame - in_frame
        start_time = timeline_frame / fps
        timeline_frame += frames
        boundaries.append(timeline_frame)
        source_in = in_frame / fps
        source_out = out_frame / fps
        interest = _score_interval(highlight_curve, source_in, source_out)
        reason = "pauză tăiată" if used_mode == "pauses" else "moment ales"
        segments.append(
            {
                "index": index,
                "clip": source.name,
                "clip_duration": _frame_round(duration),
                "source_in": _frame_round(source_in),
                "source_out": _frame_round(source_out),
                "source_interest": round(float(interest), 4) if interest is not None else None,
                "start_frame": timeline_frame - frames,
                "end_frame": timeline_frame,
                "frames": frames,
                "duration": _frame_round(frames / fps),
                "timeline_start": _frame_round(start_time),
                "timeline_end": _frame_round(timeline_frame / fps),
                "cut_beat_index": None,
                "cut_beat_time": None,
                "cut_deviation": None,
                "on_beat": None,
                "cut_reason": reason,
                "cut_salience": None,
            }
        )

    total_frames = timeline_frame
    total_duration = _frame_round(total_frames / fps)
    display_name = (name or "").strip() or source.stem or "Montaj"
    audio_source = "source" if has_audio else "silent"
    silence_seconds = round(
        sum(max(0.0, s["end"] - s["start"]) for s in detected_silences), 3
    )
    pauses_removed = (
        len([s for s in detected_silences if s["end"] - s["start"] >= min_silence])
        if used_mode == "pauses"
        else 0
    )
    if total_duration < target - 1.0:
        if duration < target - 1.0:
            warnings.append(
                f"Filmarea are doar {duration:.1f}s, sub ținta de {target:.0f}s."
            )
        else:
            warnings.append(
                f"Segmentele utile acoperă {total_duration:.1f}s din ținta de {target:.0f}s."
            )

    interests = [
        float(s["source_interest"])
        for s in segments
        if s.get("source_interest") is not None
    ]
    average_interest = round(sum(interests) / len(interests), 4) if interests else None
    highlighted = 1 if highlight_curve is not None else 0

    plan = {
        "version": PLAN_VERSION,
        "mode": "montage",
        "project": {
            "name": display_name,
            "slug": slugify(display_name),
            "width": width,
            "height": height,
            "fps": fps,
            "aspect": aspect_label(width, height),
        },
        "timeline": {
            "mode": "montage",
            "target_duration": target,
            "duration": total_duration,
            "total_frames": total_frames,
            "cut_mode": used_mode,
            "requested_cut_mode": requested_mode,
            "order": "chronological",
            "order_requested": "chronological",
            "min_clip_seconds": round(min(1.0, target), 4),
            "max_clip_seconds": round(max(segment_length, target), 4),
            "duration_tolerance": 2.0,
            "boundaries": [round(frame / fps, 4) for frame in boundaries],
            "start_frame": 0,
            "end_frame": total_frames,
            "end_beat_index": None,
            "end_beat_time": None,
            "source_duration": _frame_round(duration),
            "segment_length": float(segment_length),
        },
        "audio": {
            "source": audio_source,
            "file": str(source) if audio_source == "source" else None,
            "duration": _frame_round(duration),
            "has_audio": has_audio,
            "fade_out": float(fade_out),
            "loudness_lufs": float(loudness_lufs),
            "true_peak": -1.5,
            "lra": 11.0,
            "bpm": None,
            "beats": [],
        },
        "render": {
            "video_codec": "libx264",
            "crf": 18,
            "preset": "medium",
            "audio_bitrate": "192k",
            "audio_rate": 48000,
        },
        "effects": None,
        "style": None,
        "clips": {
            "folder": str(source.parent),
            "count": 1,
            "selected_count": 1,
            "target_clips": None,
            "selection_applied": False,
            "manual_order": False,
            "order": [source.name],
            "selected": [source.name],
            "highlighted": highlighted,
            "with_recorded_time": 1 if info.get("recorded_at") else 0,
        },
        "segments": segments,
        "diagnostics": {
            "mode": "montage",
            "segments": len(segments),
            "cuts": len(segments) - 1,
            "cuts_on_beat": 0,
            "on_beat_ratio": 0.0,
            "cut_mode": used_mode,
            "used_cut_mode": used_mode,
            "requested_cut_mode": requested_mode,
            "fallback": False,
            "beat_count": 0,
            "bpm": None,
            "order_requested": "chronological",
            "order_used": "chronological",
            "source_mode": requested_mode,
            "original_duration": _frame_round(duration),
            "kept_seconds": total_duration,
            "silence_seconds": silence_seconds,
            "pauses_removed": pauses_removed,
            "min_silence_seconds": float(min_silence),
            "silence_threshold_db": float(silence_db),
            "highlighted_clips": highlighted,
            "average_interest": average_interest,
            "unique_clips_used": 1,
            "repeated_uses": max(0, len(segments) - 1),
            "target_clips": None,
            "selected_clips": 1,
            "available_clips": 1,
            "selection_applied": False,
            "audio_source": audio_source,
            "warnings": warnings,
        },
    }
    validate_plan(plan)
    return plan


def montage_plan_from_settings(
    video: str | Path,
    settings: dict[str, Any],
    *,
    info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Convenience wrapper used by the Studio and CLI with a settings mapping."""
    return build_montage_plan(
        video,
        info=info,
        name=settings.get("name"),
        mode=str(settings.get("mode") or "auto"),
        target_duration=float(settings.get("target_duration", 60.0)),
        segment_length=float(settings.get("segment_length", DEFAULT_SEGMENT_SECONDS)),
        min_silence=float(settings.get("min_silence", DEFAULT_MIN_SILENCE)),
        silence_db=float(settings.get("silence_db", DEFAULT_SILENCE_DB)),
        width=int(settings.get("width", 1080)),
        height=int(settings.get("height", 1920)),
        fps=int(settings.get("fps", 30)),
        fade_out=float(settings.get("fade_out", 1.5)),
        loudness_lufs=float(settings.get("loudness_lufs", -14.0)),
    )
