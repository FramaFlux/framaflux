"""Build the editable edit decision list (EDL) from a scan and beat analysis.

Every cut lands on a beat from the librosa beat grid. The plan is plain JSON and
is the single source of truth for rendering, verification and NLE export.
"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from typing import Any

from . import brand
from .errors import FramaFluxError

PLAN_VERSION = 1
GOLDEN_RATIO_FRACTION = 0.6180339887498949


def slugify(text: str | None) -> str:
    if not text:
        return "montaj"
    normalized = unicodedata.normalize("NFKD", str(text))
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-")
    return slug or "montaj"


def _clip_in_point(
    clip: dict[str, Any],
    needed_frames: int,
    occurrence: int,
    fps: int,
) -> tuple[int, int]:
    """Pick a deterministic in-frame (in frames) for one use of a clip."""
    clip_frames = math.floor(float(clip["duration"]) * fps + 1e-6)
    if clip_frames < needed_frames:
        raise FramaFluxError(
            f"Clipul {clip['file']} ({clip['duration']:.2f}s) este prea scurt pentru "
            f"segmentul de {needed_frames / fps:.2f}s. Alege o piesă cu ritm mai rar "
            f"sau mărește numărul de bătăi între tăieturi (--every)."
        )
    margin = min(round(0.25 * fps), max(0, (clip_frames - needed_frames) // 2))
    available = clip_frames - needed_frames - 2 * margin
    if available < 0:
        margin = 0
        available = clip_frames - needed_frames
    digest = hashlib.sha1(str(clip["file"]).encode("utf-8")).hexdigest()[:8]
    seed_fraction = int(digest, 16) / 0xFFFFFFFF
    fraction = (seed_fraction + occurrence * GOLDEN_RATIO_FRACTION) % 1.0
    return margin + round(fraction * available), clip_frames


def _select_end(
    beats: list[float],
    i0: int,
    stride: int,
    target: float,
    tolerance: float,
    min_clip: float,
    music_duration: float,
) -> tuple[list[int], int | None, float | None, list[str]]:
    """Choose cut beat indices and the final boundary beat index."""
    warnings: list[str] = []
    cut_candidates = list(range(i0, len(beats), stride))
    best: tuple[tuple[float, float], int, list[int]] | None = None

    for e in range(i0, len(beats)):
        end_time = beats[e]
        if end_time > min(music_duration, target + tolerance) + 1e-9:
            break
        if end_time < target - tolerance - 1e-9:
            continue
        cuts = [c for c in cut_candidates if c < e]
        last_boundary = beats[cuts[-1]] if cuts else 0.0
        if end_time - last_boundary < min_clip - 1e-9:
            continue
        score = (abs(end_time - target), end_time)
        if best is None or score < best[0]:
            best = (score, e, cuts)

    if best is not None:
        return best[2], best[1], None, warnings

    # Fallback: the soundtrack may be shorter than the target window, or the
    # target may be shorter than one bar. Pick the closest valid beat anyway.
    warnings.append(
        f"Finalul nu se încadrează în fereastra {target - tolerance:.1f}–"
        f"{target + tolerance:.1f}s; folosesc cea mai apropiată bătaie validă."
    )
    fallback: tuple[tuple[float, float], int, list[int]] | None = None
    for e in range(i0, len(beats)):
        end_time = beats[e]
        if end_time > music_duration + 1e-9:
            break
        cuts = [c for c in cut_candidates if c < e]
        last_boundary = beats[cuts[-1]] if cuts else 0.0
        if end_time - last_boundary < min_clip - 1e-9:
            continue
        score = (abs(end_time - target), end_time)
        if fallback is None or score < fallback[0]:
            fallback = (score, e, cuts)
    if fallback is not None:
        return fallback[2], fallback[1], None, warnings

    # Last resort: end at the target (or soundtrack end) without a beat there.
    end_time = min(target, music_duration)
    cuts = [c for c in cut_candidates if beats[c] <= end_time - min_clip + 1e-9]
    if end_time <= 1e-6:
        raise FramaFluxError("Ținta de durată este prea mică pentru a construi un montaj.")
    warnings.append(
        f"Nu există bătăi utilizabile în jurul țintei; finalul este forțat la {end_time:.2f}s."
    )
    return cuts, None, end_time, warnings


def build_plan(
    scan: dict[str, Any],
    beat_data: dict[str, Any],
    cfg: dict[str, Any],
    name: str | None = None,
) -> dict[str, Any]:
    """Create the JSON plan from scan results, beat analysis and config."""
    project_cfg = cfg["project"]
    timeline_cfg = cfg["timeline"]
    audio_cfg = cfg["audio"]
    render_cfg = cfg["render"]

    clips = scan.get("clips") or []
    if not clips:
        raise FramaFluxError("Scanarea nu conține niciun clip.")

    fps = int(project_cfg["fps"])
    width = int(project_cfg["width"])
    height = int(project_cfg["height"])
    if fps <= 0 or width <= 0 or height <= 0:
        raise FramaFluxError("Rezoluția și fps-ul trebuie să fie numere pozitive.")

    target = float(timeline_cfg["target_duration"])
    stride = int(timeline_cfg["cut_every_beats"])
    if target <= 0:
        raise FramaFluxError("Durata țintă trebuie să fie pozitivă.")
    if stride < 1:
        raise FramaFluxError("Numărul de bătăi între tăieturi trebuie să fie cel puțin 1.")
    order = str(timeline_cfg.get("order", "folder"))
    if order != "folder":
        raise FramaFluxError(
            f"Ordinea „{order}” nu este disponibilă încă. Folosește ordinea „folder”."
        )
    tolerance = float(timeline_cfg.get("duration_tolerance", 5.0))
    min_clip = float(timeline_cfg.get("min_clip_seconds", 0.5))
    max_clip = float(timeline_cfg.get("max_clip_seconds", 5.0))

    music_duration = float(beat_data["duration"])
    raw_beats = [float(b) for b in beat_data.get("beats", [])]
    raw_energy = [float(e) for e in beat_data.get("beat_energy", [])]
    valid = [
        (t, raw_energy[i] if i < len(raw_energy) else 0.0)
        for i, t in enumerate(raw_beats)
        if 0.0 <= t <= music_duration + 1e-9
    ]
    beats = [t for t, _ in valid]
    beat_energy = [e for _, e in valid]
    if len(beats) < 2:
        raise FramaFluxError(
            "Analiza audio nu a găsit suficiente bătăi pentru a construi montajul."
        )

    warnings: list[str] = list(beat_data.get("warnings", []))
    if music_duration < target - tolerance:
        warnings.append(
            f"Piesa are {music_duration:.1f}s, sub fereastra țintă de {target:.0f}s."
        )

    i0 = next((i for i, t in enumerate(beats) if t >= min_clip - 1e-9), None)
    if i0 is None:
        raise FramaFluxError(
            "Piesa nu are nicio bătaie după prima jumătate de secundă; nu pot plasa tăieturi."
        )

    cut_indices, end_index, synthetic_end, select_warnings = _select_end(
        beats, i0, stride, target, tolerance, min_clip, music_duration
    )
    warnings.extend(select_warnings)

    if end_index is not None:
        end_time = beats[end_index]
    elif synthetic_end is not None:
        end_time = synthetic_end
    else:  # pragma: no cover - defensive
        raise FramaFluxError("Nu pot determina finalul montajului.")

    # Map cut times to absolute frame positions. All interior boundaries stay
    # within half a frame of their beat.
    end_frame = max(1, round(end_time * fps))
    frame_bounds: list[int] = [0]
    beat_refs: list[int | None] = []  # index in `beats` for each interior cut
    for c in cut_indices:
        frame = round(beats[c] * fps)
        if frame <= frame_bounds[-1] or frame >= end_frame:
            continue
        frame_bounds.append(frame)
        beat_refs.append(c)
    frame_bounds.append(end_frame)
    interior_beats = beat_refs

    segments: list[dict[str, Any]] = []
    use_counts: dict[str, int] = {}
    for i in range(len(frame_bounds) - 1):
        start_frame = frame_bounds[i]
        stop_frame = frame_bounds[i + 1]
        seg_frames = stop_frame - start_frame
        if seg_frames <= 0:
            continue
        clip = clips[i % len(clips)]
        file_name = str(clip["file"])
        occurrence = use_counts.get(file_name, 0)
        use_counts[file_name] = occurrence + 1

        in_frame, _clip_frames = _clip_in_point(clip, seg_frames, occurrence, fps)
        source_in = in_frame / fps
        source_out = (in_frame + seg_frames) / fps
        seg_duration = seg_frames / fps
        seg_start = start_frame / fps
        seg_end = stop_frame / fps

        if i == 0:
            beat_index: int | None = None
            beat_time: float | None = None
            deviation: float | None = None
            on_beat: bool | None = None
        else:
            b_ref = interior_beats[i - 1]
            beat_index = int(b_ref)
            beat_time = beats[beat_index]
            deviation = abs(seg_start - beat_time)
            on_beat = deviation <= (1.0 / fps + 1e-6)

        segments.append(
            {
                "index": i + 1,
                "clip": file_name,
                "clip_duration": round(float(clip["duration"]), 4),
                "source_in": round(source_in, 4),
                "source_out": round(source_out, 4),
                "start_frame": start_frame,
                "end_frame": stop_frame,
                "frames": seg_frames,
                "duration": round(seg_duration, 4),
                "timeline_start": round(seg_start, 4),
                "timeline_end": round(seg_end, 4),
                "cut_beat_index": beat_index,
                "cut_beat_time": round(beat_time, 4) if beat_time is not None else None,
                "cut_deviation": round(deviation, 4) if deviation is not None else None,
                "on_beat": on_beat,
            }
        )

    if not segments:
        raise FramaFluxError("Planul nu conține niciun segment.")

    cuts = len(segments) - 1
    cuts_on_beat = sum(1 for seg in segments[1:] if seg["on_beat"])
    ratio = (cuts_on_beat / cuts) if cuts else 1.0
    if not 0.9 <= ratio <= 1.0:
        warnings.append(f"Doar {cuts_on_beat}/{cuts} tăieturi cad pe bătaie.")

    too_short = [s["index"] for s in segments if s["duration"] < min_clip - 1e-6]
    too_long = [s["index"] for s in segments if s["duration"] > max_clip + 1e-6]
    if too_short:
        warnings.append(
            f"{len(too_short)} segmente sunt sub {min_clip:.2f}s "
            f"(ex. segmentele {', '.join(map(str, too_short[:5]))}); încearcă --every mai mare."
        )
    if too_long:
        warnings.append(
            f"{len(too_long)} segmente depășesc {max_clip:.2f}s; încearcă --every mai mic."
        )

    if end_index is not None:
        end_beat_time: float | None = round(beats[end_index], 4)
        end_beat_index: int | None = int(end_index)
    elif synthetic_end is not None:
        end_beat_time = None
        end_beat_index = None
    else:
        end_beat_time = None
        end_beat_index = None

    display_name = name or str(project_cfg.get("name") or "") or scan_name_from_folder(scan)
    total_duration = round(segments[-1]["timeline_end"], 4)
    repeated = sum(max(0, count - 1) for count in use_counts.values())

    return {
        "version": PLAN_VERSION,
        "project": {
            "name": display_name,
            "slug": slugify(display_name),
            "width": width,
            "height": height,
            "fps": fps,
            "aspect": str(project_cfg.get("aspect", "16:9")),
        },
        "timeline": {
            "target_duration": target,
            "duration": total_duration,
            "total_frames": segments[-1]["end_frame"],
            "cut_every_beats": stride,
            "order": order,
            "min_clip_seconds": min_clip,
            "max_clip_seconds": max_clip,
            "duration_tolerance": tolerance,
            "boundaries": [round(f / fps, 4) for f in frame_bounds],
            "start_frame": 0,
            "end_frame": segments[-1]["end_frame"],
            "end_beat_index": end_beat_index,
            "end_beat_time": end_beat_time,
        },
        "audio": {
            "file": str(beat_data["file"]),
            "duration": round(music_duration, 4),
            "bpm": float(beat_data["bpm"]),
            "beats": [round(b, 4) for b in beats],
            "beat_energy": [round(e, 4) for e in beat_energy],
            "fade_out": float(audio_cfg.get("fade_out", 1.5)),
            "loudness_lufs": float(audio_cfg.get("loudness_lufs", -14.0)),
            "true_peak": float(audio_cfg.get("true_peak", -1.5)),
            "lra": float(audio_cfg.get("lra", 11.0)),
        },
        "render": {
            "video_codec": str(render_cfg.get("video_codec", "libx264")),
            "crf": int(render_cfg.get("crf", 18)),
            "preset": str(render_cfg.get("preset", "medium")),
            "audio_bitrate": str(render_cfg.get("audio_bitrate", "192k")),
            "audio_rate": int(render_cfg.get("audio_rate", 48000)),
        },
        "clips": {
            "folder": scan["folder"],
            "count": len(clips),
            "order": [str(c["file"]) for c in clips],
        },
        "segments": segments,
        "diagnostics": {
            "segments": len(segments),
            "cuts": cuts,
            "cuts_on_beat": cuts_on_beat,
            "on_beat_ratio": round(ratio, 4),
            "beat_count": len(beats),
            "bpm": float(beat_data["bpm"]),
            "unique_clips_used": len(use_counts),
            "repeated_uses": repeated,
            "warnings": warnings,
        },
    }


def scan_name_from_folder(scan: dict[str, Any]) -> str:
    from pathlib import Path

    folder = scan.get("folder") or "montaj"
    return Path(folder).name or "montaj"


def validate_plan(plan: dict[str, Any]) -> None:
    """Cheap structural sanity check before rendering or exporting."""
    if not isinstance(plan, dict):
        raise FramaFluxError("Planul nu este un obiect JSON valid.")
    if plan.get("version") != PLAN_VERSION:
        raise FramaFluxError(
            f"Versiune de plan nesuportată: {plan.get('version')} (aștept {PLAN_VERSION})."
        )
    segments = plan.get("segments")
    if not isinstance(segments, list) or not segments:
        raise FramaFluxError("Planul nu conține segmente.")
    for key in ("project", "timeline", "audio", "clips"):
        if not isinstance(plan.get(key), dict):
            raise FramaFluxError(f"Planul nu are secțiunea „{key}”.")


def print_plan(plan: dict[str, Any], plan_path: str | None = None) -> None:
    """Print the plan as a readable table (accepted by the user before render)."""
    diag = plan["diagnostics"]
    project = plan["project"]
    timeline = plan["timeline"]
    brand.emit()
    title = f"plan · {project['name']}"
    brand.emit("  " + brand.bright(title))
    brand.emit("  " + brand.deep("-" * 92))
    header = (
        f"  {'#':>3}  {'Clip':<30} {'In -> Out':>15} {'Dur':>6} "
        f"{'Start':>7}  {'Bătaie':>7}  {'':<2}"
    )
    brand.emit(brand.muted(header))
    for seg in plan["segments"]:
        name = seg["clip"]
        if len(name) > 29:
            name = name[:26] + "..."
        in_out = f"{seg['source_in']:.2f}->{seg['source_out']:.2f}"
        if seg["cut_beat_time"] is None:
            beat_text = "start"
            mark = ""
        else:
            beat_text = f"{seg['cut_beat_time']:.2f}"
            mark = brand.style(brand.OK, brand.GOLD_BRIGHT) if seg["on_beat"] else brand.warn("~")
        brand.emit(
            f"  {seg['index']:>3}  {brand.cream(f'{name:<30}')} {in_out:>15} "
            f"{seg['duration']:>5.2f}s {seg['timeline_start']:>7.2f}  {beat_text:>7}  {mark}"
        )
    brand.emit("  " + brand.deep("-" * 92))
    summary = (
        f"{timeline['duration']:.2f}s · {project['width']}x{project['height']} · "
        f"{project['fps']} fps · {diag['segments']} segmente · {diag['cuts']} tăieturi, "
        f"{diag['cuts_on_beat']}/{diag['cuts']} pe bătaie ({diag['on_beat_ratio'] * 100:.0f}%) · "
        f"{diag['bpm']:.1f} BPM · {diag['unique_clips_used']}/{plan['clips']['count']} clipuri unice"
    )
    brand.emit("  " + brand.cream(summary))
    if diag["repeated_uses"]:
        brand.emit(
            "  "
            + brand.muted(
                f"{diag['repeated_uses']} refolosiri de clipuri (ordinea folderului, ciclic)."
            )
        )
    if plan_path:
        brand.emit("  " + brand.muted("Plan JSON: ") + brand.gold(str(plan_path)))
    for warning in diag.get("warnings", []):
        brand.emit("  " + brand.warn("! " + warning))
    brand.emit()
