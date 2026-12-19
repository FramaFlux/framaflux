"""Music-driven cut selection for FramaFlux.

Instead of cutting every N beats, the automatic mode looks at every beat of
the soundtrack and asks how musically interesting it is as a cut point:

- accents: onset strength (note attacks, percussion hits) on the beat;
- novelty: how much melody, harmony, timbre and loudness change around it
  (section, phrase or chord changes);
- energy: how loud the beat is.

A dynamic program then picks the cut points that maximise the total musical
salience while respecting spacing limits (no machine-gun cuts, no dead gaps)
and landing the final cut inside the target duration window. The resulting
rhythm is therefore irregular and driven by the song, while every boundary
still lands exactly on a detected beat.
"""

from __future__ import annotations

import itertools
import math
from collections import Counter
from dataclasses import dataclass, field
from typing import Any


@dataclass
class CutSelection:
    """Result of the automatic selector (indices refer to the beats list)."""

    cut_indices: list[int] = field(default_factory=list)
    end_index: int | None = None
    end_time: float | None = None
    warnings: list[str] = field(default_factory=list)
    target_segments: int | None = None


def _percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    pos = (len(ordered) - 1) * q / 100.0
    low = math.floor(pos)
    high = math.ceil(pos)
    if low == high:
        return float(ordered[int(pos)])
    weight = pos - low
    return float(ordered[low] * (1.0 - weight) + ordered[high] * weight)


def normalize(values: list[float], percentile: float = 97.0) -> list[float]:
    """Scale non-negative features to roughly 0..1 using a robust percentile."""
    if not values:
        return []
    ceiling = _percentile(values, percentile)
    if ceiling <= 1e-9:
        ceiling = max(values)
    if ceiling <= 1e-9:
        return [0.0] * len(values)
    return [round(min(1.0, max(0.0, float(v) / ceiling)), 4) for v in values]


def _fit(values: list[float] | None, count: int) -> list[float]:
    result = [float(v) for v in (values or [])[:count]]
    if len(result) < count:
        result.extend([0.0] * (count - len(result)))
    return result


def beat_components(
    beat_count: int,
    beat_energy: list[float],
    beat_onset: list[float] | None = None,
    beat_peak: list[float] | None = None,
    beat_novelty: list[float] | None = None,
) -> dict[str, list[float]]:
    """Normalize per-beat signals and blend them into a 0..1 salience score."""
    energy = _fit(beat_energy, beat_count)
    onset = normalize(_fit(beat_onset, beat_count))
    peak = normalize(_fit(beat_peak, beat_count))
    novelty = normalize(_fit(beat_novelty, beat_count))
    energy_n = normalize(energy)

    raw = [
        0.40 * onset[i] + 0.20 * peak[i] + 0.30 * novelty[i] + 0.10 * energy_n[i]
        for i in range(beat_count)
    ]
    salience = normalize(raw, percentile=98.0)
    return {
        "salience": salience,
        "onset": onset,
        "peak": peak,
        "novelty": novelty,
        "energy": energy_n,
    }


def cut_reason(components: dict[str, list[float]], index: int) -> str:
    """Short Romanian label explaining why a beat was chosen as a cut."""
    onset = components.get("onset", [0.0] * (index + 1))
    peak = components.get("peak", [0.0] * (index + 1))
    novelty = components.get("novelty", [0.0] * (index + 1))
    accent = 0.5 * (onset[index] + peak[index])
    change = novelty[index]
    if change >= 0.70 and accent >= 0.55:
        return "accent + schimbare"
    if change >= 0.70:
        return "schimbare"
    if accent >= 0.55:
        return "accent"
    return "bătaie"


def _solve_for_segments(
    beats: list[float],
    salience: list[float],
    segments: int,
    end_candidates: list[int],
    target: float,
    tolerance: float,
    min_gap: float,
    max_gap: float,
    clip_durations: list[float] | None = None,
) -> tuple[list[int], int] | None:
    """Best sequence of `segments` segments (segments-1 interior cuts + end)."""
    interior_needed = segments - 1
    if interior_needed < 1:
        return None
    max_idx = end_candidates[-1]
    max_cut_idx = max_idx - 1
    if max_cut_idx < 0:
        return None

    def segment_max(segment_number: int) -> float:
        """Longest duration allowed for a segment using its assigned clip."""
        if not clip_durations:
            return max_gap
        allowed = float(clip_durations[(segment_number - 1) % len(clip_durations)])
        return min(max_gap, allowed + 1e-9)

    neg = float("-inf")
    dp: list[list[float]] = [[neg] * (max_idx + 1) for _ in range(interior_needed + 1)]
    parent: list[list[int]] = [[-1] * (max_idx + 1) for _ in range(interior_needed + 1)]

    first_max = segment_max(1)
    for j in range(max_cut_idx + 1):
        gap = beats[j]  # start boundary is 0.0 s
        if min_gap - 1e-9 <= gap <= first_max:
            dp[1][j] = salience[j]

    for k in range(2, interior_needed + 1):
        prev = dp[k - 1]
        cur = dp[k]
        par = parent[k]
        allowed_max = segment_max(k)
        for j in range(1, max_cut_idx + 1):
            tj = beats[j]
            best = neg
            best_i = -1
            for i in range(j - 1, -1, -1):
                gap = tj - beats[i]
                if gap > allowed_max:
                    break
                if gap < min_gap - 1e-9:
                    continue
                value = prev[i]
                if value > best + 1e-12:
                    best = value
                    best_i = i
            if best_i >= 0:
                cur[j] = best + salience[j]
                par[j] = best_i

    # Finish on the best beat inside the target window, lightly preferring an
    # end close to the requested duration.
    end_weight = 0.6
    end_penalty = 0.35
    tol = max(tolerance, 1e-6)
    final_max = segment_max(segments)
    last = dp[interior_needed]
    best_total = neg
    best_choice: tuple[int, int] | None = None
    for e in end_candidates:
        te = beats[e]
        for j in range(e - 1, -1, -1):
            gap = te - beats[j]
            if gap > final_max:
                break
            if gap < min_gap - 1e-9:
                continue
            value = last[j]
            if value == neg:
                continue
            total = value + end_weight * salience[e] - end_penalty * abs(te - target) / tol
            if total > best_total + 1e-12:
                best_total = total
                best_choice = (e, j)

    if best_choice is None or not math.isfinite(best_total):
        return None

    end_index, cur_j = best_choice
    chosen = [end_index]
    for k in range(interior_needed, 1, -1):
        chosen.append(cur_j)
        cur_j = parent[k][cur_j]
    chosen.append(cur_j)
    interior = sorted(chosen[1:])
    return interior, end_index


def select_music_cuts(
    beats: list[float],
    salience: list[float],
    *,
    target: float,
    tolerance: float,
    min_clip: float,
    max_clip: float,
    clip_count: int,
    music_duration: float,
    clip_durations: list[float] | None = None,
) -> CutSelection:
    """Pick irregular, music-driven cut points on the beat grid."""
    count = len(beats)
    if count < 3 or len(salience) < count:
        return CutSelection(warnings=["Prea puține bătăi pentru selecția automată după muzică."])

    target_seg = min(max_clip, max(min_clip, target / max(int(clip_count), 1)))
    min_gap = max(min_clip, 0.5 * target_seg)
    max_gap = min(max_clip, max(target_seg * 2.5, target_seg + 1.5))
    if max_gap < min_gap:
        max_gap = min(max_clip, max(min_gap, target_seg * 1.5))
    if max_gap <= min_gap + 1e-9:
        return CutSelection(warnings=["Limitele de durată nu permit un ritm variat."])

    lower = target - tolerance - 1e-9
    upper = min(target + tolerance, music_duration) + 1e-9
    end_candidates = [i for i, t in enumerate(beats) if lower <= t <= upper]
    if not end_candidates:
        return CutSelection()

    min_end_time = beats[end_candidates[0]]
    max_end_time = beats[end_candidates[-1]]
    k_low = max(2, math.ceil((target - tolerance) / max_gap - 1e-9))
    k_high = min(count - 1, math.floor(max_end_time / min_gap + 1e-9))
    if k_low > k_high:
        return CutSelection()
    if min_end_time > k_high * max_gap + 1e-9:
        return CutSelection()

    desired = max(k_low, min(int(clip_count), k_high))
    order = [desired]
    for step in range(1, max(desired - k_low, k_high - desired) + 1):
        if desired - step >= k_low:
            order.append(desired - step)
        if desired + step <= k_high:
            order.append(desired + step)

    for segments in order:
        solved = _solve_for_segments(
            beats,
            salience,
            segments,
            end_candidates,
            target,
            tolerance,
            min_gap,
            max_gap,
            clip_durations,
        )
        if solved is not None:
            interior, end_index = solved
            return CutSelection(
                cut_indices=interior,
                end_index=end_index,
                target_segments=segments,
            )
    return CutSelection()


def cut_spacing(
    beats: list[float],
    interior_indices: list[int],
    end_index: int | None,
    end_time: float | None = None,
) -> list[int]:
    """Express each segment's length in approximate number of beats."""
    if len(beats) > 1:
        diffs = sorted(
            b - a for a, b in itertools.pairwise(beats) if b - a > 1e-9
        )
        interval = diffs[len(diffs) // 2] if diffs else 0.5
    else:
        interval = 0.5
    interval = max(float(interval), 1e-6)

    spacing: list[int] = []
    previous_time = 0.0
    for idx in interior_indices:
        t = beats[idx]
        spacing.append(max(1, round((t - previous_time) / interval)))
        previous_time = t
    tail = beats[end_index] if end_index is not None else end_time
    if tail is not None and tail > previous_time + 1e-9:
        spacing.append(max(1, round((tail - previous_time) / interval)))
    return spacing


def spacing_summary(spacing: list[int]) -> dict[str, Any]:
    """Diagnostics describing the rhythm of cuts (varied vs fixed)."""
    if not spacing:
        return {}
    counts = Counter(spacing)
    return {
        "cut_spacing_beats": spacing,
        "cut_spacing_min": min(spacing),
        "cut_spacing_max": max(spacing),
        "cut_spacing_mean": round(sum(spacing) / len(spacing), 2),
        "cut_spacing_histogram": {str(k): counts[k] for k in sorted(counts)},
    }
