"""Build the editable edit decision list (EDL) from a scan and beat analysis.

Every cut lands on a beat from the librosa beat grid. The plan is plain JSON and
is the single source of truth for rendering, verification and NLE export.
"""

from __future__ import annotations

import copy
import hashlib
import math
import re
import unicodedata
from typing import Any

from . import brand
from .cuts import (
    beat_components,
    cut_reason,
    cut_spacing,
    select_music_cuts,
    spacing_summary,
)
from .errors import FramaFluxError
from .highlights import window_score

PLAN_VERSION = 1
GOLDEN_RATIO_FRACTION = 0.6180339887498949


def aspect_label(width: int, height: int) -> str:
    """Aspect ratio label derived from the real frame size (e.g. 9:16, 16:9)."""
    divisor = math.gcd(int(width), int(height)) or 1
    return f"{int(width) // divisor}:{int(height) // divisor}"


def slugify(text: str | None) -> str:
    if not text:
        return "montaj"
    normalized = unicodedata.normalize("NFKD", str(text))
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-")
    return slug or "montaj"


def _normalize_order(value: Any) -> str:
    """Normalize the requested clip-order mode."""
    text = str(value or "chronological").strip().lower()
    aliases = {
        "time": "chronological",
        "date": "chronological",
        "recording": "chronological",
        "recorded": "chronological",
        "cronologic": "chronological",
        "cronologica": "chronological",
        "cronologică": "chronological",
    }
    text = aliases.get(text, text)
    if text not in {"chronological", "folder"}:
        raise FramaFluxError(
            f"Ordinea „{text}” nu este disponibilă. Folosește „chronological” "
            "(data filmării) sau „folder”."
        )
    return text


def _order_clips(
    clips: list[dict[str, Any]],
    requested: str,
    warnings: list[str],
) -> tuple[list[dict[str, Any]], str, int]:
    """Order clips chronologically by capture time when metadata provides it."""
    timed: list[tuple[float, int, dict[str, Any]]] = []
    untimed: list[dict[str, Any]] = []
    for index, clip in enumerate(clips):
        raw_ts = clip.get("recorded_at_ts")
        try:
            timestamp = float(raw_ts) if raw_ts is not None else None
        except (TypeError, ValueError):
            timestamp = None
        if timestamp is not None and math.isfinite(timestamp):
            timed.append((timestamp, index, clip))
        else:
            untimed.append(clip)

    if requested == "folder":
        return list(clips), "folder", len(timed)
    if not timed:
        warnings.append(
            "Clipurile nu au dată de filmare în metadate; păstrez ordinea din folder."
        )
        return list(clips), "folder", 0
    if untimed:
        warnings.append(
            f"{len(untimed)} clipuri nu au dată de filmare; sunt puse la final "
            "în ordinea din folder."
        )
    timed.sort(key=lambda item: (item[0], item[1]))
    ordered = [clip for _, _, clip in timed] + untimed
    return ordered, "chronological", len(timed)


def _apply_manual_order(
    clips: list[dict[str, Any]],
    requested: Any,
    warnings: list[str],
) -> tuple[list[dict[str, Any]], str, int]:
    """Use exactly the requested clips, in the requested order.

    Names are matched case-insensitively (and without caring about diacritics
    normalization) against the scanned folder. Unknown names are an error: a
    silently dropped clip would make the montage miss material the user chose.
    """
    if isinstance(requested, str):
        raw_items = [item for item in requested.replace(";", ",").split(",")]
    elif isinstance(requested, (list, tuple)):
        raw_items = [str(item) for item in requested]
    else:
        raise FramaFluxError(
            "Ordinea manuală a clipurilor trebuie să fie o listă de nume de fișiere."
        )
    wanted = [" ".join(str(item).split()) for item in raw_items]
    wanted = [item for item in wanted if item]
    if not wanted:
        return list(clips), "folder", 0

    by_name: dict[str, dict[str, Any]] = {}
    for clip in clips:
        by_name.setdefault(str(clip["file"]).casefold(), clip)
    chosen: list[dict[str, Any]] = []
    seen: set[str] = set()
    missing: list[str] = []
    for name in wanted:
        key = name.casefold()
        clip = by_name.get(key)
        if clip is None:
            missing.append(name)
            continue
        if key in seen:
            warnings.append(f"Clipul {name} apare de mai multe ori în listă; îl iau o singură dată.")
            continue
        seen.add(key)
        chosen.append(clip)
    if missing:
        raise FramaFluxError(
            "Clipurile cerute nu există în folder: "
            + ", ".join(missing[:8])
            + ("..." if len(missing) > 8 else "")
            + ". Verifică numele fișierelor."
        )
    unlisted = len(clips) - len(chosen)
    if unlisted:
        warnings.append(
            f"{unlisted} clipuri din folder nu au fost alese manual și nu intră în montaj."
        )
    timed = sum(1 for clip in chosen if clip.get("recorded_at_ts") is not None)
    return chosen, "manual", timed


def _edge_margin_frames(clip_frames: int, needed_frames: int, fps: int) -> int:
    """Keep source windows away from the clip's opening and closing seconds."""
    slack = clip_frames - needed_frames
    if slack <= 0:
        return 0
    duration = clip_frames / fps if fps > 0 else 0.0
    desired = round(max(0.35, 0.08 * duration) * fps)
    return max(0, min(desired, slack // 2))


def _clip_in_point(
    clip: dict[str, Any],
    needed_frames: int,
    occurrence: int,
    fps: int,
    used_windows: list[tuple[int, int]] | None = None,
) -> tuple[int, int, float | None]:
    """Pick the most interesting deterministic source window for one clip use.

    The analyzer's interest curve is evaluated against every valid window that
    stays clear of the clip's opening/closing edges. Reuse of the same clip
    prefers the next-best unused window, and a window that does not overlap a
    previously used one (important when the whole montage comes from a single
    continuous video). Without an analysis, a deterministic hash-based position
    is used.
    """
    clip_frames = math.floor(float(clip["duration"]) * fps + 1e-6)
    if clip_frames < needed_frames:
        raise FramaFluxError(
            f"Clipul {clip['file']} ({clip['duration']:.2f}s) este prea scurt pentru "
            f"segmentul de {needed_frames / fps:.2f}s. Alege o piesă cu ritm mai rar, "
            "o țintă mai mică sau folosește tăieturi fixe mai rare (--cut-mode fixed --every)."
        )
    margin = _edge_margin_frames(clip_frames, needed_frames, fps)
    available = max(0, clip_frames - needed_frames - 2 * margin)
    low = margin
    high = margin + available

    digest = hashlib.sha1(str(clip["file"]).encode("utf-8")).hexdigest()[:8]
    seed_fraction = int(digest, 16) / 0xFFFFFFFF
    fraction = (seed_fraction + occurrence * GOLDEN_RATIO_FRACTION) % 1.0
    fallback_in = low + round(fraction * available)

    highlights = clip.get("highlights")
    if not isinstance(highlights, dict) or not highlights.get("scores"):
        return fallback_in, clip_frames, None

    step = max(1, round(fps * 0.1))
    candidates = list(range(low, high + 1, step))
    if candidates[-1] != high:
        candidates.append(high)
    scored: list[tuple[int, float]] = []
    for in_frame in candidates:
        score = window_score(
            highlights,
            in_frame / fps,
            (in_frame + needed_frames) / fps,
        )
        if score is not None:
            scored.append((in_frame, float(score)))
    if not scored:
        return fallback_in, clip_frames, None

    span = max(1, high - low)

    def cyclic_distance(in_frame: int) -> float:
        relative = (in_frame - low) / span
        return abs(((relative - fraction + 0.5) % 1.0) - 0.5)

    scored.sort(key=lambda item: (-item[1], cyclic_distance(item[0]), item[0]))
    used = list(used_windows or [])

    def overlaps(frame: int, start: int, end: int) -> bool:
        return start < frame + needed_frames and frame < end

    # 1) best window that overlaps nothing already used, as long as it is not
    #    much worse than the best one (a long continuous video has room to
    #    spread out; a short clip may not); 2) best exactly-new in-point;
    # 3) the best-scored window (all material already covered).
    best_score = scored[0][1]
    non_overlapping = next(
        (
            (frame, score)
            for frame, score in scored
            if not any(overlaps(frame, start, end) for start, end in used)
        ),
        None,
    )
    if non_overlapping is not None and non_overlapping[1] >= 0.55 * best_score:
        chosen_frame, chosen_score = non_overlapping
    else:
        chosen_frame, chosen_score = next(
            (
                (frame, score)
                for frame, score in scored
                if all(frame != start for start, _ in used)
            ),
            scored[0],
        )
    return int(chosen_frame), clip_frames, round(float(chosen_score), 4)


def _normalize_target_clips(value: Any) -> int:
    """Validate the optional target clip count (0 or None means automatic)."""
    if value is None or value == "":
        return 0
    if isinstance(value, bool):
        raise FramaFluxError(
            "Numărul țintă de clipuri trebuie să fie un întreg pozitiv (0 = automat)."
        )
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise FramaFluxError(
            "Numărul țintă de clipuri trebuie să fie un întreg pozitiv (0 = automat)."
        ) from exc
    if not math.isfinite(number) or not number.is_integer() or number < 0:
        raise FramaFluxError(
            "Numărul țintă de clipuri trebuie să fie un întreg pozitiv (0 = automat)."
        )
    return int(number)


def _shortest_beat_span(beats: list[float], min_gap: float) -> float | None:
    """Shortest beat-to-beat gap that still satisfies the minimum segment length."""
    shortest: float | None = None
    right = 1
    for left in range(len(beats)):
        if right <= left:
            right = left + 1
        while right < len(beats) and beats[right] - beats[left] < min_gap - 1e-9:
            right += 1
        if right >= len(beats):
            break
        span = beats[right] - beats[left]
        if shortest is None or span < shortest:
            shortest = span
    return shortest


def _clip_suitability(clip: dict[str, Any], seconds: float, fps: int) -> float | None:
    """Best interest score of a clip for a typical segment window, if analyzed."""
    highlights = clip.get("highlights")
    if not isinstance(highlights, dict) or not highlights.get("scores"):
        return None
    clip_frames = math.floor(float(clip["duration"]) * fps + 1e-6)
    if clip_frames <= 0:
        return None
    needed = max(1, min(clip_frames, round(max(seconds, 0.0) * fps)))
    try:
        _in_frame, _clip_frames, score = _clip_in_point(clip, needed, 0, fps)
    except FramaFluxError:
        return None
    if score is not None:
        return float(score)
    try:
        peak = float(highlights.get("max_score") or 0.0)
        mean = float(highlights.get("mean_score") or 0.0)
    except (TypeError, ValueError):
        return None
    return 0.7 * peak + 0.3 * mean


def _select_clips(
    clips: list[dict[str, Any]],
    target_clips: int,
    typical_seconds: float,
    min_span: float,
    fps: int,
    warnings: list[str],
) -> tuple[list[dict[str, Any]], bool]:
    """Keep the most suitable target_clips clips in their existing order.

    Clips are ranked by the best interest score of a typical segment window;
    ties keep chronological/folder order. Clips too short to host the smallest
    valid segment are skipped. Clips without an interest analysis fill the
    selection last (in order) only when there are not enough analyzed clips.
    """
    total = len(clips)
    requested = min(target_clips, total)
    if target_clips > total:
        warnings.append(
            f"Ai cerut {target_clips} clipuri, dar sursa are {total}; "
            f"folosesc toate cele {total}."
        )
    if requested <= 0:
        return list(clips), False

    eligible = [
        index
        for index, clip in enumerate(clips)
        if float(clip["duration"]) + 1e-9 >= min_span
    ]
    excluded_short = total - len(eligible)
    if not eligible:
        warnings.append(
            f"Niciun clip nu este suficient de lung pentru segmentul minim de "
            f"{min_span:.2f}s; nu pot aplica selecția celor mai potrivite clipuri."
        )
        return list(clips), False
    if excluded_short == 1:
        warnings.append(
            f"1 clip este prea scurt pentru segmentul minim de {min_span:.2f}s "
            "și nu a fost luat în calcul la selecție."
        )
    elif excluded_short:
        warnings.append(
            f"{excluded_short} clipuri sunt prea scurte pentru segmentul minim de "
            f"{min_span:.2f}s și nu au fost luate în calcul la selecție."
        )

    scored: list[tuple[float, int]] = []
    unanalyzed: list[int] = []
    for index in eligible:
        score = _clip_suitability(clips[index], typical_seconds, fps)
        if score is None:
            unanalyzed.append(index)
        else:
            scored.append((score, index))
    scored.sort(key=lambda item: (-item[0], item[1]))

    chosen = [index for _, index in scored[:requested]]
    missing = requested - len(chosen)
    if missing > 0 and unanalyzed:
        fill = unanalyzed[:missing]
        chosen.extend(fill)
        if len(fill) == 1:
            warnings.append(
                f"1 clip fără analiză de interes a fost păstrat în ordine pentru a "
                f"completa selecția de {requested}."
            )
        else:
            warnings.append(
                f"{len(fill)} clipuri fără analiză de interes au fost păstrate în "
                f"ordine pentru a completa selecția de {requested}."
            )
    chosen.sort()
    selected = [clips[index] for index in chosen]
    if len(selected) < requested:
        warnings.append(
            f"Am putut selecta doar {len(selected)} din {requested} clipuri; "
            "restul nu sunt utilizabile pentru segmentul minim."
        )
    return selected, len(selected) < total


def _per_beat(values: Any, indices: list[int]) -> list[float]:
    """Slice an optional per-beat feature list to the valid beat indices."""
    if not isinstance(values, list) or not values:
        return [0.0] * len(indices)
    return [
        float(values[i]) if 0 <= i < len(values) else 0.0
        for i in indices
    ]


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
    raw_cut_mode = str(timeline_cfg.get("cut_mode", "music")).strip().lower()
    if raw_cut_mode in {"auto", "adaptive", "automat"}:
        raw_cut_mode = "music"
    if raw_cut_mode not in {"music", "fixed"}:
        raise FramaFluxError(
            f"Modul de tăiere „{raw_cut_mode}” nu este acceptat. "
            "Folosește „music” (automat după muzică) sau „fixed” (la fiecare N bătăi)."
        )
    cut_mode = raw_cut_mode
    if target <= 0:
        raise FramaFluxError("Durata țintă trebuie să fie pozitivă.")
    if stride < 1:
        raise FramaFluxError("Numărul de bătăi între tăieturi trebuie să fie cel puțin 1.")
    order_requested = _normalize_order(timeline_cfg.get("order", "chronological"))
    target_clips = _normalize_target_clips(timeline_cfg.get("target_clips", 0))
    tolerance = float(timeline_cfg.get("duration_tolerance", 5.0))
    min_clip = float(timeline_cfg.get("min_clip_seconds", 0.5))
    max_clip = float(timeline_cfg.get("max_clip_seconds", 5.0))

    music_duration = float(beat_data["duration"])
    raw_beats = [float(b) for b in beat_data.get("beats", [])]
    valid_indices = [
        i for i, t in enumerate(raw_beats) if 0.0 <= t <= music_duration + 1e-9
    ]
    beats = [raw_beats[i] for i in valid_indices]
    beat_energy = _per_beat(beat_data.get("beat_energy"), valid_indices)
    beat_onset = _per_beat(beat_data.get("beat_onset"), valid_indices)
    beat_peak = _per_beat(beat_data.get("beat_peak"), valid_indices)
    beat_novelty = _per_beat(beat_data.get("beat_novelty"), valid_indices)
    if len(beats) < 2:
        raise FramaFluxError(
            "Analiza audio nu a găsit suficiente bătăi pentru a construi montajul."
        )

    warnings: list[str] = list(beat_data.get("warnings", []))
    if music_duration < target - tolerance:
        warnings.append(
            f"Piesa are {music_duration:.1f}s, sub fereastra țintă de {target:.0f}s."
        )
    manual_order = timeline_cfg.get("clip_order")
    manual_applied = bool(manual_order)
    if manual_applied:
        all_clips, order_used, timed_clips = _apply_manual_order(
            clips, manual_order, warnings
        )
        order_requested = "manual"
        if not all_clips:
            raise FramaFluxError("Lista manuală de clipuri este goală.")
    else:
        all_clips, order_used, timed_clips = _order_clips(
            clips, order_requested, warnings
        )
    selection_applied = False
    clips = all_clips
    if manual_applied and target_clips > 0:
        warnings.append(
            "Ai ales manual clipurile; numărul țintă de clipuri (target_clips) este ignorat."
        )
    elif target_clips > 0 and len(all_clips) == 1:
        warnings.append(
            "Ai un singur video continuu: ignor numărul țintă de clipuri și iau "
            "bucăți diferite din el, pe ritm."
        )
    elif target_clips > 0:
        requested = min(target_clips, len(all_clips))
        typical_seconds = min(max_clip, max(min_clip, target / max(requested, 1)))
        min_span = min_clip
        if cut_mode == "music":
            min_gap_for_selection = max(min_clip, 0.5 * typical_seconds)
            beat_span = _shortest_beat_span(beats, min_gap_for_selection)
            if beat_span is not None:
                min_span = max(min_span, beat_span)
        clips, selection_applied = _select_clips(
            all_clips,
            target_clips,
            typical_seconds,
            min_span,
            fps,
            warnings,
        )
    clip_durations = [float(c["duration"]) for c in clips]

    i0 = next((i for i, t in enumerate(beats) if t >= min_clip - 1e-9), None)
    if i0 is None:
        raise FramaFluxError(
            "Piesa nu are nicio bătaie după prima jumătate de secundă; nu pot plasa tăieturi."
        )

    components = beat_components(
        len(beats), beat_energy, beat_onset, beat_peak, beat_novelty
    )
    salience = components["salience"]
    used_mode = cut_mode
    fallback = False
    if cut_mode == "music":
        selection = select_music_cuts(
            beats,
            salience,
            target=target,
            tolerance=tolerance,
            min_clip=min_clip,
            max_clip=max_clip,
            clip_count=len(clips),
            music_duration=music_duration,
            clip_durations=clip_durations,
        )
        if selection.end_index is not None:
            cut_indices = selection.cut_indices
            end_index = selection.end_index
            synthetic_end = None
            select_warnings = list(selection.warnings)
        else:
            used_mode = "fixed"
            fallback = True
            cut_indices, end_index, synthetic_end, select_warnings = _select_end(
                beats, i0, stride, target, tolerance, min_clip, music_duration
            )
            select_warnings = [
                *selection.warnings,
                (
                    "Selecția automată după muzică nu a găsit o variantă validă; "
                    "folosesc ritmul uniform de rezervă."
                ),
                *select_warnings,
            ]
    else:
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
    used_windows: dict[str, list[tuple[int, int]]] = {}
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
        seen_windows = used_windows.setdefault(file_name, [])

        in_frame, _clip_frames, source_interest = _clip_in_point(
            clip, seg_frames, occurrence, fps, seen_windows
        )
        seen_windows.append((in_frame, in_frame + seg_frames))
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
            reason: str | None = None
            beat_salience: float | None = None
        else:
            b_ref = interior_beats[i - 1]
            beat_index = int(b_ref)
            beat_time = beats[beat_index]
            deviation = abs(seg_start - beat_time)
            on_beat = deviation <= (1.0 / fps + 1e-6)
            reason = cut_reason(components, beat_index)
            beat_salience = round(float(salience[beat_index]), 4)

        segments.append(
            {
                "index": i + 1,
                "clip": file_name,
                "clip_duration": round(float(clip["duration"]), 4),
                "source_in": round(source_in, 4),
                "source_out": round(source_out, 4),
                "source_interest": round(source_interest, 4) if source_interest is not None else None,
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
                "cut_reason": reason,
                "cut_salience": beat_salience,
            }
        )

    if not segments:
        raise FramaFluxError("Planul nu conține niciun segment.")

    if selection_applied and cut_mode == "music" and len(segments) != len(clips):
        warnings.append(
            f"Planul are {len(segments)} segmente, nu {len(clips)} câte clipuri au "
            "fost alese; ritmul piesei nu a permis ținta exactă de clipuri."
        )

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
            f"(ex. segmentele {', '.join(map(str, too_short[:5]))}); "
            "încearcă un ritm mai rar (--cut-mode fixed --every N)."
        )
    if too_long:
        warnings.append(
            f"{len(too_long)} segmente depășesc {max_clip:.2f}s; "
            "încearcă un ritm mai rar sau o țintă diferită."
        )

    spacing = cut_spacing(beats, list(interior_beats), end_index, synthetic_end)
    spacing_info = spacing_summary(spacing)
    interests = [s["source_interest"] for s in segments if s["source_interest"] is not None]
    highlighted_clips = sum(1 for c in all_clips if isinstance(c.get("highlights"), dict))
    average_interest = round(sum(interests) / len(interests), 4) if interests else None
    saliences = [s["cut_salience"] for s in segments[1:] if s["cut_salience"] is not None]
    average_salience = round(sum(saliences) / len(saliences), 4) if saliences else None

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
            "aspect": aspect_label(width, height),
        },
        "timeline": {
            "target_duration": target,
            "duration": total_duration,
            "total_frames": segments[-1]["end_frame"],
            "cut_mode": used_mode,
            "requested_cut_mode": cut_mode,
            "cut_fallback": fallback,
            "cut_every_beats": stride,
            "order": order_used,
            "order_requested": order_requested,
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
        "effects": copy.deepcopy(cfg.get("effects") or {}),
        "style": (
            copy.deepcopy(cfg["style_profile"])
            if isinstance(cfg.get("style_profile"), dict)
            else None
        ),
        "clips": {
            "folder": scan["folder"],
            "count": len(all_clips),
            "selected_count": len(clips),
            "target_clips": target_clips,
            "selection_applied": selection_applied,
            "manual_order": manual_applied,
            "order": [str(c["file"]) for c in all_clips],
            "selected": [str(c["file"]) for c in clips],
            "highlighted": highlighted_clips,
            "with_recorded_time": timed_clips,
        },
        "segments": segments,
        "diagnostics": {
            "segments": len(segments),
            "cuts": cuts,
            "cuts_on_beat": cuts_on_beat,
            "on_beat_ratio": round(ratio, 4),
            "cut_mode": cut_mode,
            "used_cut_mode": used_mode,
            "cut_fallback": fallback,
            "beat_count": len(beats),
            "bpm": float(beat_data["bpm"]),
            "order_requested": order_requested,
            "order_used": order_used,
            "clips_with_recorded_time": timed_clips,
            "highlighted_clips": highlighted_clips,
            "target_clips": target_clips or None,
            "selected_clips": len(clips),
            "available_clips": len(all_clips),
            "selection_applied": selection_applied,
            "average_interest": average_interest,
            "average_cut_salience": average_salience,
            "unique_clips_used": len(use_counts),
            "repeated_uses": repeated,
            **spacing_info,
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
    line = "-" * 108
    brand.emit("  " + brand.deep(line))
    if plan.get("mode") == "montage" or timeline.get("mode") == "montage":
        header = (
            f"  {'#':>3}  {'In -> Out':>15} {'Dur':>6} {'Start':>7}  "
            f"{'Cadre':>6}  {'Motiv tăietură':<22}"
        )
        brand.emit(brand.muted(header))
        for seg in plan["segments"]:
            in_out = f"{seg['source_in']:.2f}->{seg['source_out']:.2f}"
            reason = str(seg.get("cut_reason") or "segment")
            brand.emit(
                f"  {seg['index']:>3}  {in_out:>15} {seg['duration']:>5.2f}s "
                f"{seg['timeline_start']:>7.2f}  {seg['frames']:>6}  "
                f"{brand.muted(f'{reason:<22}')}"
            )
        brand.emit("  " + brand.deep(line))
        summary = (
            f"{timeline['duration']:.2f}s · {project['width']}x{project['height']} · "
            f"{project['fps']} fps · {diag['segments']} segmente · {diag['cuts']} tăieturi · "
            f"strategie {diag.get('used_cut_mode') or timeline.get('cut_mode')} · "
            f"audio {diag.get('audio_source', 'source')}"
        )
        brand.emit("  " + brand.cream(summary))
        if plan_path:
            brand.emit("  " + brand.muted("Plan JSON: ") + brand.gold(str(plan_path)))
        for warning in diag.get("warnings", []):
            brand.emit("  " + brand.warn("! " + warning))
        brand.emit()
        return
    header = (
        f"  {'#':>3}  {'Clip':<28} {'In -> Out':>15} {'Dur':>6} "
        f"{'Start':>7}  {'Bătaie':>7}  {'':<2} {'Motiv tăietură':<20}"
    )
    brand.emit(brand.muted(header))
    for seg in plan["segments"]:
        name = seg["clip"]
        if len(name) > 27:
            name = name[:24] + "..."
        in_out = f"{seg['source_in']:.2f}->{seg['source_out']:.2f}"
        if seg["cut_beat_time"] is None:
            beat_text = "start"
            mark = ""
            reason = "început"
        else:
            beat_text = f"{seg['cut_beat_time']:.2f}"
            mark = brand.style(brand.OK, brand.GOLD_BRIGHT) if seg["on_beat"] else brand.warn("~")
            reason = str(seg.get("cut_reason") or "bătaie")
        brand.emit(
            f"  {seg['index']:>3}  {brand.cream(f'{name:<28}')} {in_out:>15} "
            f"{seg['duration']:>5.2f}s {seg['timeline_start']:>7.2f}  {beat_text:>7}  "
            f"{mark:<2} {brand.muted(f'{reason:<20}')}"
        )
    brand.emit("  " + brand.deep(line))
    summary = (
        f"{timeline['duration']:.2f}s · {project['width']}x{project['height']} · "
        f"{project['fps']} fps · {diag['segments']} segmente · {diag['cuts']} tăieturi, "
        f"{diag['cuts_on_beat']}/{diag['cuts']} pe ritm ({diag['on_beat_ratio'] * 100:.0f}%) · "
        f"{diag['bpm']:.1f} BPM · {diag['unique_clips_used']}/{plan['clips']['count']} clipuri unice"
    )
    brand.emit("  " + brand.cream(summary))

    mode_text = (
        "automat, după muzică (accent, schimbări de notă/ritm, energie)"
        if diag.get("used_cut_mode") == "music"
        else (
            "fix de rezervă, la fiecare "
            f"{timeline.get('cut_every_beats', 2)} bătăi"
            if diag.get("cut_fallback")
            else f"fix, la fiecare {timeline.get('cut_every_beats', 2)} bătăi"
        )
    )
    spacing_text = ""
    if "cut_spacing_min" in diag:
        spacing_text = (
            f" · ritm {diag['cut_spacing_min']}–{diag['cut_spacing_max']} bătăi "
            f"(medie {diag['cut_spacing_mean']:.1f})"
        )
    brand.emit("  " + brand.muted("Tăieturi: ") + brand.cream(mode_text) + brand.muted(spacing_text))
    if diag.get("order_used") == "chronological":
        order_text = (
            f"cronologică după data filmării ({diag.get('clips_with_recorded_time', 0)}/"
            f"{plan['clips']['count']} clipuri cu timestamp)"
        )
    elif diag.get("order_used") == "manual":
        order_text = f"aleasă de tine, în ordine ({plan['clips']['count']} clipuri)"
    else:
        order_text = "ordinea din folder"
    interest_text = ""
    if diag.get("average_interest") is not None:
        interest_text = (
            f" · interes mediu al cadrelor alese {diag['average_interest'] * 100:.0f}%"
        )
    brand.emit(
        "  "
        + brand.muted("Clipuri: ")
        + brand.cream(order_text)
        + brand.muted(
            f" · {diag.get('highlighted_clips', 0)}/{plan['clips']['count']} analizate pentru "
            f"momentele interesante{interest_text}"
        )
    )
    if diag.get("target_clips"):
        selected_text = (
            f"{diag.get('selected_clips', 0)} din {plan['clips']['count']} clipuri "
            "alese după interes"
        )
        if diag.get("order_used") == "chronological":
            selected_text += ", păstrate în ordinea filmării"
        brand.emit("  " + brand.muted("Selecție: ") + brand.cream(selected_text))
    if diag["repeated_uses"]:
        if plan["clips"]["count"] == 1:
            reuse_text = (
                f"{diag['segments']} bucăți tăiate din același video continuu, "
                "din porțiuni diferite."
            )
        else:
            reuse_text = (
                f"{diag['repeated_uses']} refolosiri de clipuri "
                "(ordinea folderului, ciclic)."
            )
        brand.emit("  " + brand.muted(reuse_text))
    if plan_path:
        brand.emit("  " + brand.muted("Plan JSON: ") + brand.gold(str(plan_path)))
    for warning in diag.get("warnings", []):
        brand.emit("  " + brand.warn("! " + warning))
    brand.emit()
