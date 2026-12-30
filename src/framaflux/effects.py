"""Beat-synced effects, trend transitions and titles rendered with HyperFrames (E5).

Three parameterizable beat effects plus an optional on-demand transition pack:

``flash``        a short color flash (gold by default) on selected beats;
``zoom``         a punch-in zoom on selected beats;
``title``        an animated opening title / hook with an optional subtitle;
``transitions`` ; optional trend transitions centred on the cuts between clips
                 (whip pan, zoom blur, glitch, light leak, spin, shake, blur
                 dissolve, vertical slide), off by default.

The effects are authored as a real HyperFrames composition (HTML + GSAP) that
stays editable and re-renderable, then rendered with the ``hyperframes`` CLI
and composited with the original audio track. Original media is never touched:
the base video is copied (and re-encoded with short keyframes for accurate
seeking) inside the generated project folder.
"""

from __future__ import annotations

import bisect
import copy
import html
import json
import math
import os
import shlex
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from .errors import FramaFluxError
from .plan import validate_plan
from .subtitles import normalize_color

EFFECTS_VERSION = 1
EFFECT_NAMES = ("flash", "zoom", "title", "transitions")
TRANSITION_STYLES = (
    "whip",
    "zoomblur",
    "glitch",
    "lightleak",
    "spin",
    "shake",
    "blur",
    "slide",
)
TRANSITION_STYLE_CHOICES = ("auto", *TRANSITION_STYLES)
TRANSITION_PLACEMENTS = ("cuts", "beats", "both")
TITLE_POSITIONS = ("top", "center", "bottom")
EFFECT_BEAT_MODES = ("beats", "cuts", "accents")
HYPERFRAMES_PACKAGE = "hyperframes"
HYPERFRAMES_PINNED_VERSION = "0.10.59"
DEFAULT_TITLE_FONT = "Playfair Display"
DEFAULT_TITLE_COLOR = "#F5F1E8"
DEFAULT_ACCENT_COLOR = "#D4AF37"
DEFAULT_FLASH_COLOR = "#FFD24A"
GSAP_FILE = Path(__file__).with_name("hf_assets") / "gsap.min.js"

DEFAULT_EFFECTS: dict[str, Any] = {
    "enabled": False,
    "flash": {
        "enabled": True,
        "color": DEFAULT_FLASH_COLOR,
        "intensity": 0.55,
        "duration": 0.16,
        "every_beats": 4,
        "max_count": 8,
        "on": "beats",
    },
    "zoom": {
        "enabled": True,
        "scale": 1.08,
        "duration": 0.32,
        "every_beats": 2,
        "max_count": 12,
        "on": "beats",
    },
    "title": {
        "enabled": True,
        "text": "",
        "subtitle": "",
        "start": 0.0,
        "beat": None,
        "duration": 2.5,
        "position": "center",
        "font": DEFAULT_TITLE_FONT,
        "font_size": 96,
        "color": DEFAULT_TITLE_COLOR,
        "accent": DEFAULT_ACCENT_COLOR,
        "uppercase": False,
    },
    # Optional trend transition pack, applied only on request (off by default).
    "transitions": {
        "enabled": False,
        "style": "auto",
        "duration": 0.45,
        "intensity": 1.0,
        "at": "cuts",
        "every_beats": 4,
        "max_count": 0,
        "seed": 0,
    },
}


# --------------------------------------------------------------------------- options


def _number(
    value: Any,
    default: float,
    low: float,
    high: float,
    field: str,
    *,
    integer: bool = False,
) -> float | int:
    raw = default if value is None or value == "" else value
    if isinstance(raw, bool):
        raise FramaFluxError(f"Valoarea pentru {field} trebuie să fie un număr.")
    try:
        number = float(raw)
    except (TypeError, ValueError) as exc:
        raise FramaFluxError(f"Valoarea „{raw}” pentru {field} nu este numerică.") from exc
    if not math.isfinite(number) or not (low <= number <= high):
        raise FramaFluxError(
            f"{field} trebuie să fie între {low:g} și {high:g} (primit: {raw})."
        )
    return round(number) if integer else round(number, 4)


def _choice(value: Any, default: str, allowed: tuple[str, ...], field: str) -> str:
    text = str(default if value is None or value == "" else value).strip().lower()
    if text not in allowed:
        raise FramaFluxError(
            f"Valoarea „{text}” pentru {field} nu este acceptată. Alege: {', '.join(allowed)}."
        )
    return text


def _merge_section(
    base: dict[str, Any], override: Any
) -> dict[str, Any]:
    """Merge one effect section; a boolean enables/disables it, a string is its text."""
    merged = copy.deepcopy(base)
    if isinstance(override, bool):
        merged["enabled"] = override
        return merged
    if isinstance(override, str) and "text" in merged:
        merged["enabled"] = True
        merged["text"] = override
        return merged
    if isinstance(override, dict):
        for key, value in override.items():
            if value is not None:
                merged[key] = copy.deepcopy(value)
    return merged


def normalize_effects(options: dict[str, Any] | None = None) -> dict[str, Any]:
    """Merge options over defaults and validate every parameter."""
    raw: dict[str, Any] = {}
    if options is not None:
        if not isinstance(options, dict):
            raise FramaFluxError("Opțiunile de efecte trebuie să fie un obiect JSON.")
        raw = options

    flash = _merge_section(DEFAULT_EFFECTS["flash"], raw.get("flash"))
    zoom = _merge_section(DEFAULT_EFFECTS["zoom"], raw.get("zoom"))
    title = _merge_section(DEFAULT_EFFECTS["title"], raw.get("title"))
    transitions = _merge_section(
        DEFAULT_EFFECTS["transitions"], raw.get("transitions")
    )

    flash_text = str(flash.get("color") or DEFAULT_FLASH_COLOR)
    title_text = str(title.get("color") or DEFAULT_TITLE_COLOR)
    accent_text = str(title.get("accent") or DEFAULT_ACCENT_COLOR)

    title_beat = title.get("beat")
    if title_beat is not None and title_beat != "":
        title_beat = _number(title_beat, 0, 0, 100000, "beat-ul titlului", integer=True)
    else:
        title_beat = None

    font = str(title.get("font") or DEFAULT_TITLE_FONT).strip() or DEFAULT_TITLE_FONT
    # Keep the font name safe inside CSS without accepting style breaks.
    for char in ("'", '"', ";", "{", "}", "<", ">"):
        font = font.replace(char, "")
    font = " ".join(font.split()) or DEFAULT_TITLE_FONT

    return {
        "enabled": bool(raw.get("enabled", DEFAULT_EFFECTS["enabled"])),
        "flash": {
            "enabled": bool(flash.get("enabled", True)),
            "color": normalize_color(flash_text, "culoarea flash-ului"),
            "intensity": _number(
                flash.get("intensity"), 0.55, 0.0, 1.0, "intensitatea flash-ului"
            ),
            "duration": _number(
                flash.get("duration"), 0.16, 0.02, 5.0, "durata flash-ului"
            ),
            "every_beats": _number(
                flash.get("every_beats"), 4, 1, 64, "flash la fiecare N bătăi", integer=True
            ),
            "max_count": _number(
                flash.get("max_count"), 8, 0, 500, "numărul maxim de flash-uri", integer=True
            ),
            "on": _choice(
                flash.get("on"), "beats", EFFECT_BEAT_MODES, "momentul flash-ului (on)"
            ),
        },
        "zoom": {
            "enabled": bool(zoom.get("enabled", True)),
            "scale": _number(zoom.get("scale"), 1.08, 1.01, 2.0, "nivelul de zoom"),
            "duration": _number(
                zoom.get("duration"), 0.32, 0.04, 5.0, "durata zoom-ului"
            ),
            "every_beats": _number(
                zoom.get("every_beats"), 2, 1, 64, "zoom la fiecare N bătăi", integer=True
            ),
            "max_count": _number(
                zoom.get("max_count"), 12, 0, 500, "numărul maxim de zoom-uri", integer=True
            ),
            "on": _choice(
                zoom.get("on"), "beats", EFFECT_BEAT_MODES, "momentul zoom-ului (on)"
            ),
        },
        "title": {
            "enabled": bool(title.get("enabled", True)),
            "text": " ".join(str(title.get("text") or "").split()),
            "subtitle": " ".join(str(title.get("subtitle") or "").split()),
            "start": _number(title.get("start"), 0.0, 0.0, 3600.0, "startul titlului"),
            "beat": title_beat,
            "duration": _number(
                title.get("duration"), 2.5, 0.21, 60.0, "durata titlului"
            ),
            "position": _choice(
                title.get("position"), "center", TITLE_POSITIONS, "poziția titlului"
            ),
            "font": font,
            "font_size": _number(
                title.get("font_size"), 96, 12, 600, "dimensiunea fontului titlului", integer=True
            ),
            "color": normalize_color(title_text, "culoarea titlului"),
            "accent": normalize_color(accent_text, "culoarea de accent a titlului"),
            "uppercase": bool(title.get("uppercase", False)),
        },
        "transitions": {
            "enabled": bool(transitions.get("enabled", False)),
            "style": _choice(
                transitions.get("style"),
                "auto",
                TRANSITION_STYLE_CHOICES,
                "stilul tranzițiilor",
            ),
            "duration": _number(
                transitions.get("duration"), 0.45, 0.12, 1.6, "durata tranzițiilor"
            ),
            "intensity": _number(
                transitions.get("intensity"), 1.0, 0.2, 2.0, "intensitatea tranzițiilor"
            ),
            "at": _choice(
                transitions.get("at"),
                "cuts",
                TRANSITION_PLACEMENTS,
                "locul tranzițiilor (at)",
            ),
            "every_beats": _number(
                transitions.get("every_beats"),
                4,
                1,
                64,
                "tranziții la fiecare N bătăi",
                integer=True,
            ),
            "max_count": _number(
                transitions.get("max_count"),
                0,
                0,
                500,
                "numărul maxim de tranziții",
                integer=True,
            ),
            "seed": _number(
                transitions.get("seed"),
                0,
                0,
                9999,
                "sămânța tranzițiilor",
                integer=True,
            ),
        },
    }


def active_effects(options: dict[str, Any] | None = None) -> list[str]:
    """Names of the effects that would actually be applied."""
    normalized = normalize_effects(options)
    if not normalized["enabled"]:
        return []
    return [name for name in EFFECT_NAMES if normalized[name]["enabled"]]


def title_text_for_plan(plan: dict[str, Any], options: dict[str, Any]) -> str:
    """Resolve the title text (explicit text or the project name)."""
    project = plan.get("project") or {}
    raw = str((options.get("title") or {}).get("text") or "").strip()
    if not raw:
        raw = str(project.get("name") or "FramaFlux")
    text = raw.replace("{name}", str(project.get("name") or "")).replace(
        "{slug}", str(project.get("slug") or "")
    )
    text = " ".join(text.split())
    if options.get("title", {}).get("uppercase"):
        text = text.upper()
    return text


# --------------------------------------------------------------------------- cue selection


def _plan_beats(plan: dict[str, Any], duration: float) -> list[tuple[int, float, float]]:
    """(plan beat index, time, energy) for beats inside the timeline."""
    audio = plan.get("audio") or {}
    raw_beats = audio.get("beats") or []
    raw_energy = audio.get("beat_energy") or []
    items: list[tuple[int, float, float]] = []
    for index, raw in enumerate(raw_beats):
        try:
            moment = float(raw)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(moment) or moment < -1e-6 or moment >= duration - 1e-6:
            continue
        try:
            energy = float(raw_energy[index]) if index < len(raw_energy) else 0.0
        except (TypeError, ValueError):
            energy = 0.0
        items.append((index, round(moment, 4), energy))
    return items


def _fallback_beats(plan: dict[str, Any], duration: float) -> list[tuple[int, float, float]]:
    starts: list[float] = []
    for seg in plan.get("segments") or []:
        try:
            value = float(seg.get("timeline_start", 0.0))
        except (TypeError, ValueError):
            continue
        if 0.0 <= value < duration - 1e-6 and value not in starts:
            starts.append(round(value, 4))
    if not starts:
        starts = [0.0]
    return [(index, moment, 0.0) for index, moment in enumerate(sorted(starts))]


def _select_beat_items(
    plan: dict[str, Any],
    cfg: dict[str, Any],
    beats: list[tuple[int, float, float]],
    duration: float,
) -> list[tuple[int, float, float]]:
    mode = str(cfg.get("on") or "beats")
    every = max(1, int(cfg.get("every_beats") or 1))
    selected: list[tuple[int, float, float]] = []

    if mode == "cuts":
        cut_times = []
        for seg in plan.get("segments") or []:
            try:
                start = float(seg.get("timeline_start", 0.0))
            except (TypeError, ValueError):
                continue
            if start > 1e-4 and start < duration - 1e-6:
                cut_times.append(start)
        if not cut_times:
            cut_times = [item[1] for item in beats if item[1] > 1e-4]
        for moment in cut_times:
            nearest = min(beats, key=lambda item: (abs(item[1] - moment), item[1]))
            if nearest not in selected:
                selected.append(nearest)
    elif mode == "accents":
        energies = [item[2] for item in beats if item[2] > 0]
        threshold = (sum(energies) / len(energies)) if energies else 0.0
        candidates = [item for item in beats if item[2] >= threshold]
        selected = candidates[::every]
    else:  # beats
        selected = beats[::every]

    selected = [item for item in selected if item[1] <= duration - 0.02 + 1e-6]
    max_count = int(cfg.get("max_count") or 0)
    if max_count > 0 and len(selected) > max_count:
        ranked = sorted(selected, key=lambda item: (-item[2], item[1]))
        selected = sorted(ranked[:max_count], key=lambda item: item[1])
    return selected


def _nearest_beat(
    beats: list[tuple[int, float, float]], moment: float
) -> tuple[int | None, float | None, float | None]:
    if not beats:
        return None, None, None
    times = [item[1] for item in beats]
    position = bisect.bisect_left(times, moment)
    candidates = [beats[i] for i in (position - 1, position) if 0 <= i < len(beats)]
    chosen = min(candidates, key=lambda item: (abs(item[1] - moment), item[1]))
    return chosen[0], chosen[1], round(abs(chosen[1] - moment), 4)


def _cut_times(plan: dict[str, Any], duration: float) -> list[float]:
    """Interior cut times (timeline_start of each segment after the first)."""
    cuts: list[float] = []
    for seg in plan.get("segments") or []:
        try:
            start = float(seg.get("timeline_start", 0.0))
        except (TypeError, ValueError):
            continue
        if 1e-3 < start < duration - 1e-3:
            value = round(start, 4)
            if value not in cuts:
                cuts.append(value)
    return sorted(cuts)


def _limit_transition_events(events: list[float], max_count: int) -> list[float]:
    if max_count <= 0 or len(events) <= max_count:
        return events
    if max_count == 1:
        return [events[len(events) // 2]]
    step = (len(events) - 1) / (max_count - 1)
    selected: list[float] = []
    for index in range(max_count):
        item = events[round(index * step)]
        if item not in selected:
            selected.append(item)
    return selected


def _transition_events(
    plan: dict[str, Any], cfg: dict[str, Any], beats: list[tuple[int, float, float]], duration: float
) -> list[float]:
    at = str(cfg.get("at") or "cuts")
    events: list[float] = []
    cuts = _cut_times(plan, duration) if at in ("cuts", "both") else []
    events.extend(cuts)
    if at in ("beats", "both"):
        every = max(1, int(cfg.get("every_beats") or 1))
        for _index, moment, _energy in beats[::every]:
            if moment <= 0.02 or moment >= duration - 0.02:
                continue
            if any(abs(moment - cut) < 0.3 for cut in cuts):
                continue
            if all(abs(moment - existing) > 0.05 for existing in events):
                events.append(round(moment, 4))
    return sorted(set(events))


def _select_transition_cues(
    plan: dict[str, Any],
    cfg: dict[str, Any],
    beats: list[tuple[int, float, float]],
    duration: float,
    fps: int,
    fallback_used: bool,
) -> list[dict[str, Any]]:
    """Centre an optional trend transition on each selected cut / beat."""
    events = _limit_transition_events(
        _transition_events(plan, cfg, beats, duration), int(cfg["max_count"])
    )
    wanted = float(cfg["duration"])
    seed = int(cfg["seed"])
    previous_end = -1.0
    auto_index = 0
    cues: list[dict[str, Any]] = []
    for moment in events:
        half = min(wanted / 2.0, moment, duration - moment)
        if previous_end >= 0:
            half = min(half, max(0.0, (moment - previous_end - 0.04) / 2.0))
        if half < 0.06:
            continue
        start = moment - half
        end = moment + half
        style = cfg["style"]
        if style == "auto":
            style = TRANSITION_STYLES[(auto_index + seed) % len(TRANSITION_STYLES)]
        auto_index += 1
        beat_index, beat_time, deviation = _nearest_beat(beats, moment)
        energy = 0.0
        if beat_index is not None:
            for item in beats:
                if item[0] == beat_index:
                    energy = item[2]
                    break
        cues.append(
            {
                "effect": "transition",
                "style": style,
                "time": round(start, 4),
                "cut_time": round(moment, 4),
                "end": round(end, 4),
                "duration": round(end - start, 4),
                "intensity": cfg["intensity"],
                "beat_index": beat_index,
                "beat_time": beat_time,
                "beat_deviation": deviation,
                "on_beat": bool(
                    deviation is not None and deviation <= (1.0 / fps + 1e-6)
                ),
                "beat_energy": round(energy, 4),
                "fallback_grid": fallback_used,
            }
        )
        previous_end = end
    return cues


def _overlaps_window(
    start: float, end: float, windows: list[tuple[float, float]], margin: float = 0.02
) -> bool:
    return any(
        start < window_end + margin and end > window_start - margin
        for window_start, window_end in windows
    )


def select_effects_cues(
    plan: dict[str, Any], options: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Place flash, zoom, title and optional transition cues on the plan."""
    validate_plan(plan)
    normalized = normalize_effects(options)
    if not normalized["enabled"]:
        return []
    duration = float(plan["timeline"]["duration"])
    if duration <= 0:
        return []
    fps = int(plan["project"].get("fps") or 30)

    beats = _plan_beats(plan, duration)
    fallback_used = not beats
    if not beats:
        beats = _fallback_beats(plan, duration)

    cues: list[dict[str, Any]] = []
    transitions_cfg = normalized["transitions"]
    transition_cues = (
        _select_transition_cues(plan, transitions_cfg, beats, duration, fps, fallback_used)
        if transitions_cfg["enabled"]
        else []
    )
    transition_windows = [(cue["time"], cue["end"]) for cue in transition_cues]

    for name in ("flash", "zoom"):
        cfg = normalized[name]
        if not cfg["enabled"]:
            continue
        selected = _select_beat_items(plan, cfg, beats, duration)
        last_end = -1.0
        for item in selected:
            fitted = _fit_duration(item[1], float(cfg["duration"]), duration)
            if fitted is None:
                continue
            index, moment, energy = item
            if moment < last_end - 1e-6:
                # Never overlap two tweens on the same element.
                continue
            if name == "zoom" and _overlaps_window(
                moment, moment + fitted, transition_windows
            ):
                # Transitions drive #stage transforms; keep zoom punch-ins clear.
                continue
            cue: dict[str, Any] = {
                "effect": name,
                "time": moment,
                "beat_index": index,
                "beat_time": moment,
                "beat_deviation": 0.0,
                "on_beat": True,
                "duration": fitted,
                "beat_energy": round(energy, 4),
                "fallback_grid": fallback_used,
            }
            if name == "flash":
                cue["color"] = cfg["color"]
                cue["intensity"] = cfg["intensity"]
            else:
                cue["scale"] = cfg["scale"]
            cues.append(cue)
            last_end = moment + fitted

    title_cfg = normalized["title"]
    if title_cfg["enabled"]:
        text = title_text_for_plan(plan, normalized)
        if text:
            start = float(title_cfg["start"])
            beat_index: int | None = None
            beat_time: float | None = None
            deviation: float | None = None
            if title_cfg.get("beat") is not None:
                wanted = int(title_cfg["beat"])
                match = next((item for item in beats if item[0] == wanted), None)
                if match is None and beats:
                    match = beats[min(wanted, len(beats) - 1)]
                if match is not None:
                    beat_index, beat_time, _ = match
                    start = beat_time
            start = max(0.0, min(start, duration - 0.05))
            if beat_time is None:
                beat_index, beat_time, deviation = _nearest_beat(beats, start)
            else:
                deviation = round(abs(beat_time - start), 4)
            title_duration = min(float(title_cfg["duration"]), duration - start)
            if title_duration >= 0.1:
                cues.append(
                    {
                        "effect": "title",
                        "time": round(start, 4),
                        "beat_index": beat_index,
                        "beat_time": beat_time,
                        "beat_deviation": deviation,
                        "on_beat": (
                            deviation is not None
                            and deviation <= (1.0 / fps + 1e-6)
                        ),
                        "duration": round(title_duration, 4),
                        "text": text,
                        "subtitle": title_cfg["subtitle"],
                        "position": title_cfg["position"],
                        "font": title_cfg["font"],
                        "font_size": title_cfg["font_size"],
                        "color": title_cfg["color"],
                        "accent": title_cfg["accent"],
                        "uppercase": title_cfg["uppercase"],
                    }
                )

    cues.extend(transition_cues)
    order = {"title": 0, "flash": 1, "zoom": 2, "transition": 3}
    cues.sort(key=lambda cue: (cue["time"], order.get(cue["effect"], 9)))
    return cues


def _fit_duration(time_at: float, wanted: float, total: float) -> float | None:
    remaining = total - time_at
    if remaining < 0.02:
        return None
    return round(max(0.02, min(wanted, remaining)), 4)


# --------------------------------------------------------------------------- HTML generation


def _js_num(value: float) -> str:
    return f"{float(value):.4f}".rstrip("0").rstrip(".") or "0"


def _js_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return _js_num(float(value))
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _js_object(values: dict[str, Any]) -> str:
    return (
        "{ "
        + ", ".join(f"{key}: {_js_value(value)}" for key, value in values.items())
        + " }"
    )


def _tween_from_to(
    selector: str,
    from_values: dict[str, Any],
    to_values: dict[str, Any],
    start: float,
    duration: float,
    ease: str,
) -> str:
    inner = ", ".join(f"{key}: {_js_value(value)}" for key, value in to_values.items())
    inner += f', duration: {_js_num(duration)}, ease: "{ease}", immediateRender: false'
    return (
        f'      tl.fromTo("{selector}", {_js_object(from_values)}, '
        f"{{ {inner} }}, {_js_num(start)});"
    )


def _set_props(selector: str, values: dict[str, Any], at: float) -> str:
    return f'      tl.set("{selector}", {_js_object(values)}, {_js_num(at)});'


# Deterministic jitter offsets shared by the glitch and shake transitions.
_JITTER_PATTERN = (
    (-1.0, 0.8),
    (0.85, -0.7),
    (-0.65, 0.55),
    (0.95, -0.45),
    (-0.55, 0.75),
    (0.7, -0.85),
    (-0.9, 0.4),
    (0.6, 0.6),
)
_GLITCH_FILTERS = (
    "contrast(1.25) saturate(1.75) hue-rotate(18deg) blur(0px)",
    "contrast(1.15) saturate(1.9) hue-rotate(-22deg) blur(0px)",
)
_GLITCH_REST = "contrast(1) saturate(1) hue-rotate(0deg) blur(0px)"


def _transition_script(
    transition_cues: list[dict[str, Any]], width: int, height: int
) -> str:
    """GSAP timeline fragments for the optional trend transitions."""
    lines: list[str] = []
    for index, cue in enumerate(transition_cues):
        style = str(cue.get("style") or "whip")
        start = float(cue["time"])
        cut = float(cue["cut_time"])
        end = float(cue["end"])
        pre = max(0.02, cut - start)
        post = max(0.02, end - cut)
        k = float(cue.get("intensity") or 1.0)

        if style == "whip":
            direction = -1 if index % 2 == 0 else 1
            # Overscale while shifting so the frame never shows black edges.
            dist = round(width * 0.11 * k, 2)
            scale = round(1 + 0.36 * k, 4)
            blur = round(18 * k, 2)
            skew = round(8 * k, 2)
            lines.append(
                _tween_from_to(
                    "#stage",
                    {"x": 0, "scale": 1, "skewX": 0, "filter": "blur(0px)"},
                    {
                        "x": direction * dist,
                        "scale": scale,
                        "skewX": -direction * skew,
                        "filter": f"blur({blur}px)",
                    },
                    start,
                    pre,
                    "power2.in",
                )
            )
            lines.append(
                _tween_from_to(
                    "#stage",
                    {
                        "x": -direction * dist,
                        "scale": scale,
                        "skewX": direction * skew,
                        "filter": f"blur({blur}px)",
                    },
                    {"x": 0, "scale": 1, "skewX": 0, "filter": "blur(0px)"},
                    cut,
                    post,
                    "power2.out",
                )
            )
            lines.append(
                _set_props(
                    "#stage",
                    {"x": 0, "scale": 1, "skewX": 0, "filter": "none"},
                    end,
                )
            )
        elif style == "zoomblur":
            scale_pre = round(1 + 0.35 * k, 4)
            scale_post = round(1 + 0.5 * k, 4)
            blur_pre = round(12 * k, 2)
            blur_post = round(18 * k, 2)
            bright = round(1 + 0.18 * k, 4)
            lines.append(
                _tween_from_to(
                    "#stage",
                    {"scale": 1, "filter": "blur(0px) brightness(1)"},
                    {
                        "scale": scale_pre,
                        "filter": f"blur({blur_pre}px) brightness({bright})",
                    },
                    start,
                    pre,
                    "power2.in",
                )
            )
            lines.append(
                _tween_from_to(
                    "#stage",
                    {
                        "scale": scale_post,
                        "filter": f"blur({blur_post}px) brightness({bright})",
                    },
                    {"scale": 1, "filter": "blur(0px) brightness(1)"},
                    cut,
                    post,
                    "power2.out",
                )
            )
            lines.append(
                _set_props("#stage", {"scale": 1, "filter": "none"}, end)
            )
        elif style == "blur":
            blur = round(16 * k, 2)
            bright = round(1 + 0.22 * k, 4)
            scale = round(1 + 0.04 * k, 4)
            lines.append(
                _tween_from_to(
                    "#stage",
                    {"scale": 1, "filter": "blur(0px) brightness(1)"},
                    {
                        "scale": scale,
                        "filter": f"blur({blur}px) brightness({bright})",
                    },
                    start,
                    pre,
                    "power2.in",
                )
            )
            lines.append(
                _tween_from_to(
                    "#stage",
                    {
                        "scale": scale,
                        "filter": f"blur({blur}px) brightness({bright})",
                    },
                    {"scale": 1, "filter": "blur(0px) brightness(1)"},
                    cut,
                    post,
                    "power2.out",
                )
            )
            lines.append(
                _set_props("#stage", {"scale": 1, "filter": "none"}, end)
            )
        elif style == "lightleak":
            peak = round(min(1.0, 0.9 * k), 4)
            bright = round(1 + 0.12 * k, 4)
            lines.append(
                _tween_from_to(
                    "#stage",
                    {"filter": "brightness(1)"},
                    {"filter": f"brightness({bright})"},
                    start,
                    pre,
                    "power1.in",
                )
            )
            lines.append(
                _tween_from_to(
                    "#stage",
                    {"filter": f"brightness({bright})"},
                    {"filter": "brightness(1)"},
                    cut,
                    post,
                    "power2.out",
                )
            )
            lines.append(_set_props("#stage", {"filter": "none"}, end))
            lines.append(
                _tween_from_to(
                    "#leak",
                    {"xPercent": -110, "opacity": 0},
                    {"xPercent": 0, "opacity": peak},
                    start,
                    pre,
                    "power2.in",
                )
            )
            lines.append(
                _tween_from_to(
                    "#leak",
                    {"xPercent": 0, "opacity": peak},
                    {"xPercent": 105, "opacity": 0},
                    cut,
                    post,
                    "power2.out",
                )
            )
            lines.append(_set_props("#leak", {"opacity": 0}, end))
        elif style == "glitch":
            dx_max = round(width * 0.022 * k, 2)
            dy_max = round(height * 0.009 * k, 2)
            gscale = round(1 + 0.05 * k, 4)
            npre = max(2, min(8, round(pre / 0.045)))
            npost = max(3, min(12, round(post / 0.045)))
            prev: dict[str, Any] = {
                "x": 0,
                "y": 0,
                "scale": gscale,
                "skewX": 0,
                "filter": _GLITCH_REST,
            }
            lines.append(_set_props("#stage", prev, start))
            step = pre / npre
            for j in range(npre):
                px, py = _JITTER_PATTERN[j % len(_JITTER_PATTERN)]
                amp = 0.55 + 0.45 * (j + 1) / npre
                target = {
                    "x": round(dx_max * amp * px, 2),
                    "y": round(dy_max * amp * py, 2),
                    "scale": gscale,
                    "skewX": round(4 * k * amp * px, 2),
                    "filter": _GLITCH_FILTERS[j % len(_GLITCH_FILTERS)],
                }
                lines.append(
                    _tween_from_to(
                        "#stage", prev, target, start + j * step, step, "none"
                    )
                )
                prev = target
            step = post / npost
            for j in range(npost):
                px, py = _JITTER_PATTERN[(j + npre) % len(_JITTER_PATTERN)]
                amp = max(0.0, 1.0 - j / max(1, npost - 1))
                if j == npost - 1:
                    target = {
                        "x": 0,
                        "y": 0,
                        "scale": 1,
                        "skewX": 0,
                        "filter": _GLITCH_REST,
                    }
                else:
                    target = {
                        "x": round(dx_max * amp * px, 2),
                        "y": round(dy_max * amp * py, 2),
                        "scale": gscale,
                        "skewX": round(4 * k * amp * px, 2),
                        "filter": _GLITCH_FILTERS[j % len(_GLITCH_FILTERS)],
                    }
                lines.append(
                    _tween_from_to(
                        "#stage", prev, target, cut + j * step, step, "none"
                    )
                )
                prev = target
            lines.append(
                _set_props(
                    "#stage",
                    {"x": 0, "y": 0, "scale": 1, "skewX": 0, "filter": "none"},
                    end,
                )
            )
            peak = round(min(1.0, 0.85 * k), 4)
            lines.append(
                _tween_from_to(
                    "#glitch",
                    {"opacity": 0, "x": -round(width * 0.025, 2)},
                    {"opacity": peak, "x": round(width * 0.015, 2)},
                    start,
                    pre,
                    "steps(4)",
                )
            )
            lines.append(
                _tween_from_to(
                    "#glitch",
                    {"opacity": peak, "x": round(width * 0.015, 2)},
                    {"opacity": 0, "x": -round(width * 0.02, 2)},
                    cut,
                    post,
                    "steps(6)",
                )
            )
            lines.append(_set_props("#glitch", {"opacity": 0}, end))
        elif style == "spin":
            direction = -1 if index % 2 == 0 else 1
            angle = round(20 * k, 2)
            # Keep the rotated stage larger than the frame (no black corners).
            up = round(1 + 0.36 * k, 4)
            down = round(1 + 0.34 * k, 4)
            blur = round(10 * k, 2)
            lines.append(
                _tween_from_to(
                    "#stage",
                    {"scale": 1, "rotation": 0, "filter": "blur(0px)"},
                    {
                        "scale": up,
                        "rotation": direction * angle,
                        "filter": f"blur({blur}px)",
                    },
                    start,
                    pre,
                    "power2.in",
                )
            )
            lines.append(
                _tween_from_to(
                    "#stage",
                    {
                        "scale": down,
                        "rotation": -direction * angle,
                        "filter": f"blur({blur}px)",
                    },
                    {"scale": 1, "rotation": 0, "filter": "blur(0px)"},
                    cut,
                    post,
                    "power2.out",
                )
            )
            lines.append(
                _set_props(
                    "#stage",
                    {"scale": 1, "rotation": 0, "filter": "none"},
                    end,
                )
            )
        elif style == "shake":
            dx_max = round(width * 0.02 * k, 2)
            dy_max = round(height * 0.014 * k, 2)
            rot_max = round(1.8 * k, 3)
            sscale = round(1 + 0.08 * k, 4)
            npre = max(2, min(8, round(pre / 0.04)))
            npost = max(3, min(12, round(post / 0.04)))
            prev = {"x": 0, "y": 0, "scale": sscale, "rotation": 0}
            lines.append(_set_props("#stage", prev, start))
            step = pre / npre
            for j in range(npre):
                px, py = _JITTER_PATTERN[j % len(_JITTER_PATTERN)]
                amp = 0.5 + 0.5 * (j + 1) / npre
                target = {
                    "x": round(dx_max * amp * px, 2),
                    "y": round(dy_max * amp * py, 2),
                    "scale": sscale,
                    "rotation": round(rot_max * amp * px, 3),
                }
                lines.append(
                    _tween_from_to(
                        "#stage", prev, target, start + j * step, step, "none"
                    )
                )
                prev = target
            step = post / npost
            for j in range(npost):
                px, py = _JITTER_PATTERN[(j + npre) % len(_JITTER_PATTERN)]
                amp = max(0.0, 1.0 - (j + 1) / npost)
                target = {
                    "x": round(dx_max * amp * px, 2),
                    "y": round(dy_max * amp * py, 2),
                    "scale": 1 + (sscale - 1) * amp,
                    "rotation": round(rot_max * amp * px, 3),
                }
                lines.append(
                    _tween_from_to(
                        "#stage", prev, target, cut + j * step, step, "none"
                    )
                )
                prev = target
            lines.append(
                _set_props(
                    "#stage",
                    {
                        "x": 0,
                        "y": 0,
                        "scale": 1,
                        "rotation": 0,
                        "filter": "none",
                    },
                    end,
                )
            )
        elif style == "slide":
            direction = -1 if index % 2 == 0 else 1
            dist = round(height * 0.11 * k, 2)
            scale = round(1 + 0.36 * k, 4)
            blur = round(16 * k, 2)
            lines.append(
                _tween_from_to(
                    "#stage",
                    {"y": 0, "scale": 1, "filter": "blur(0px)"},
                    {
                        "y": direction * dist,
                        "scale": scale,
                        "filter": f"blur({blur}px)",
                    },
                    start,
                    pre,
                    "power2.in",
                )
            )
            lines.append(
                _tween_from_to(
                    "#stage",
                    {
                        "y": -direction * dist,
                        "scale": scale,
                        "filter": f"blur({blur}px)",
                    },
                    {"y": 0, "scale": 1, "filter": "blur(0px)"},
                    cut,
                    post,
                    "power2.out",
                )
            )
            lines.append(
                _set_props(
                    "#stage", {"y": 0, "scale": 1, "filter": "none"}, end
                )
            )
    return "\n" + "\n".join(lines) if lines else ""


def build_hyperframes_html(
    plan: dict[str, Any],
    options: dict[str, Any] | None = None,
    *,
    cues: list[dict[str, Any]] | None = None,
) -> str:
    """Build the HyperFrames composition (HTML + GSAP timeline) for the plan."""
    validate_plan(plan)
    normalized = normalize_effects(options)
    if not normalized["enabled"]:
        normalized["enabled"] = True
    if cues is None:
        cues = select_effects_cues(plan, normalized)

    project = plan["project"]
    width = int(project["width"])
    height = int(project["height"])
    fps = int(project.get("fps") or 30)
    duration = float(plan["timeline"]["duration"])
    project_name = str(project.get("name") or "FramaFlux")
    title_cue = next((cue for cue in cues if cue["effect"] == "title"), None)
    flash_cues = [cue for cue in cues if cue["effect"] == "flash"]
    zoom_cues = [cue for cue in cues if cue["effect"] == "zoom"]
    transition_cues = [cue for cue in cues if cue["effect"] == "transition"]

    flash_color = normalized["flash"]["color"]
    title_color = normalized["title"]["color"]
    accent_color = normalized["title"]["accent"]

    title_css = ""
    title_html = ""
    title_script = ""
    if title_cue is not None:
        position = title_cue["position"]
        position_css = {
            "top": "top: 11%;",
            "center": "top: 50%; transform: translateY(-50%);",
            "bottom": "bottom: 15%;",
        }[position]
        font = html.escape(str(title_cue["font"]), quote=True)
        font_size = int(title_cue["font_size"])
        title_upper = "uppercase" if title_cue.get("uppercase") else "none"
        subtitle_html = ""
        if title_cue.get("subtitle"):
            subtitle_html = (
                f'<div id="title-sub">{html.escape(str(title_cue["subtitle"]))}</div>'
            )
        title_css = f"""
      #title {{
        position: absolute;
        left: 0;
        right: 0;
        {position_css}
        display: flex;
        justify-content: center;
        align-items: center;
        pointer-events: none;
        z-index: 3;
      }}
      #title-inner {{
        max-width: 84%;
        padding: 2.2% 4%;
        text-align: center;
        opacity: 0;
        text-shadow: 0 6px 28px rgba(0, 0, 0, 0.7);
      }}
      #title-main {{
        font-family: "{font}", "Playfair Display", Georgia, serif;
        font-size: {font_size}px;
        font-weight: 700;
        line-height: 1.04;
        letter-spacing: 0.01em;
        color: {title_color};
        text-transform: {title_upper};
      }}
      #title-rule {{
        width: 148px;
        height: 4px;
        margin: 22px auto 18px;
        background: {accent_color};
        border-radius: 2px;
        box-shadow: 0 0 18px rgba(212, 175, 55, 0.55);
      }}
      #title-sub {{
        font-family: "Montserrat", "Inter", Arial, sans-serif;
        font-size: {max(14, round(font_size * 0.3))}px;
        font-weight: 600;
        letter-spacing: 0.32em;
        text-transform: uppercase;
        color: {title_color};
        opacity: 0.9;
      }}
"""
        title_html = f"""
      <div id="title" class="clip" data-start="{_js_num(title_cue['time'])}" data-duration="{_js_num(title_cue['duration'])}" data-track-index="2">
        <div id="title-inner">
          <div id="title-main">{html.escape(str(title_cue['text']))}</div>
          <div id="title-rule"></div>
          {subtitle_html}
        </div>
      </div>"""
        title_start = float(title_cue["time"])
        title_end = title_start + float(title_cue["duration"])
        enter = min(0.45, max(0.12, float(title_cue["duration"]) * 0.3))
        leave = min(0.3, max(0.12, float(title_cue["duration"]) * 0.25))
        leave_at = max(title_start + enter, title_end - leave)
        title_script = f"""
      tl.fromTo("#title-inner",
        {{ opacity: 0, y: 28, scale: 0.965 }},
        {{ opacity: 1, y: 0, scale: 1, duration: {_js_num(enter)}, ease: "expo.out" }},
        {_js_num(title_start)});
      tl.fromTo("#title-rule",
        {{ scaleX: 0 }},
        {{ scaleX: 1, duration: {_js_num(enter * 0.9)}, ease: "power3.out" }},
        {_js_num(title_start + enter * 0.35)});
      tl.to("#title-inner",
        {{ opacity: 0, y: -16, duration: {_js_num(leave)}, ease: "power2.in" }},
        {_js_num(leave_at)});"""

    flash_html = ""
    flash_css = ""
    flash_script = ""
    if flash_cues:
        flash_css = f"""
      #flash {{
        position: absolute;
        inset: 0;
        background: {flash_color};
        opacity: 0;
        pointer-events: none;
        z-index: 2;
      }}
"""
        flash_html = f"""
      <div id="flash" class="clip" data-start="0" data-duration="{_js_num(duration)}" data-track-index="1"></div>"""
        lines: list[str] = []
        for cue in flash_cues:
            start = float(cue["time"])
            length = float(cue["duration"])
            rise = max(0.02, length * 0.25)
            fall = max(0.02, length - rise)
            intensity = _js_num(float(cue["intensity"]))
            lines.append(
                f'      tl.fromTo("#flash", {{ opacity: 0 }}, '
                f'{{ opacity: {intensity}, duration: {_js_num(rise)}, ease: "power2.out" }}, '
                f"{_js_num(start)});"
            )
            lines.append(
                f'      tl.to("#flash", '
                f'{{ opacity: 0, duration: {_js_num(fall)}, ease: "power2.in" }}, '
                f"{_js_num(start + rise)});"
            )
        flash_script = "\n" + "\n".join(lines)

    zoom_script = ""
    for cue in zoom_cues:
        start = float(cue["time"])
        length = float(cue["duration"])
        attack = max(0.02, length * 0.35)
        release = max(0.02, length - attack)
        zoom_script += (
            f'\n      tl.to("#stage", {{ scale: {_js_num(float(cue["scale"]))}, '
            f'duration: {_js_num(attack)}, ease: "power2.out" }}, {_js_num(start)});'
            f'\n      tl.to("#stage", {{ scale: 1, duration: {_js_num(release)}, '
            f'ease: "power2.inOut" }}, {_js_num(start + attack)});'
        )

    transition_css = ""
    transition_html = ""
    if any(cue.get("style") == "lightleak" for cue in transition_cues):
        transition_css += """
      #leak {
        position: absolute;
        inset: -25%;
        opacity: 0;
        pointer-events: none;
        z-index: 2;
        background: linear-gradient(
          104deg,
          rgba(255, 150, 60, 0) 10%,
          rgba(255, 150, 60, 0.78) 30%,
          rgba(255, 244, 210, 0.98) 46%,
          rgba(255, 96, 140, 0.82) 60%,
          rgba(120, 190, 255, 0.45) 72%,
          rgba(120, 190, 255, 0) 86%
        );
        filter: blur(22px);
        mix-blend-mode: screen;
        will-change: transform, opacity;
      }
"""
        transition_html += f"""
      <div id="leak" class="clip" data-start="0" data-duration="{_js_num(duration)}" data-track-index="3"></div>"""
    if any(cue.get("style") == "glitch" for cue in transition_cues):
        transition_css += """
      #glitch {
        position: absolute;
        inset: 0;
        opacity: 0;
        pointer-events: none;
        z-index: 2;
        mix-blend-mode: screen;
        background:
          linear-gradient(
            180deg,
            transparent 0 9%,
            rgba(0, 255, 255, 0.55) 9% 11.5%,
            transparent 11.5% 31%,
            rgba(255, 0, 130, 0.5) 31% 33.5%,
            transparent 33.5% 57%,
            rgba(255, 255, 255, 0.35) 57% 58.5%,
            transparent 58.5% 78%,
            rgba(0, 255, 255, 0.4) 78% 80%,
            transparent 80% 100%
          ),
          repeating-linear-gradient(
            180deg,
            rgba(255, 255, 255, 0.08) 0 2px,
            transparent 2px 6px
          );
        will-change: transform, opacity;
      }
"""
        transition_html += f"""
      <div id="glitch" class="clip" data-start="0" data-duration="{_js_num(duration)}" data-track-index="4"></div>"""
    transition_script = _transition_script(transition_cues, width, height)

    ready_script = ""
    if not cues:
        # Still a valid, paused HyperFrames timeline (e.g. only an empty title).
        ready_script = "\n      tl.set({}, {}, 0);"

    composition = f"""<!doctype html>
<html lang="ro">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={width}, height={height}" />
    <title>FramaFlux Efecte — {html.escape(project_name)}</title>
    <script src="assets/gsap.min.js"></script>
    <style>
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{
        width: {width}px;
        height: {height}px;
        overflow: hidden;
        background: #050505;
      }}
      #root {{
        position: relative;
        width: 100%;
        height: 100%;
        overflow: hidden;
        background: #050505;
      }}
      #stage {{
        position: absolute;
        inset: 0;
        width: 100%;
        height: 100%;
        transform-origin: center center;
        will-change: transform;
      }}
      #base-video {{
        position: absolute;
        left: 0;
        top: 0;
        width: 100%;
        height: 100%;
        object-fit: cover;
      }}{flash_css}{title_css}{transition_css}
    </style>
  </head>
  <body>
    <div
      id="root"
      data-composition-id="main"
      data-start="0"
      data-duration="{_js_num(duration)}"
      data-width="{width}"
      data-height="{height}"
      data-fps="{fps}"
    >
      <div id="stage" data-layout-allow-overflow>
        <video id="base-video" class="clip" src="assets/base.mp4" data-start="0" data-duration="{_js_num(duration)}" data-track-index="0" muted playsinline></video>
      </div>{flash_html}{title_html}{transition_html}
    </div>
    <script>
      const tl = gsap.timeline({{ paused: true }});
      tl.set("#stage", {{ scale: 1 }}, 0);
      if (document.querySelector("#flash")) tl.set("#flash", {{ opacity: 0 }}, 0);
      if (document.querySelector("#title-inner")) tl.set("#title-inner", {{ opacity: 0 }}, 0);
      if (document.querySelector("#leak")) tl.set("#leak", {{ opacity: 0, xPercent: -110 }}, 0);
      if (document.querySelector("#glitch")) tl.set("#glitch", {{ opacity: 0 }}, 0);{flash_script}{zoom_script}{title_script}{transition_script}{ready_script}
      window.__timelines = window.__timelines || {{}};
      window.__timelines["main"] = tl;
      tl.seek(0);
    </script>
  </body>
</html>
"""
    return composition


# --------------------------------------------------------------------------- project building


def default_effects_project_dir(
    plan: dict[str, Any], out: str | Path | None = None
) -> Path:
    if out:
        return Path(out)
    slug = (plan.get("project") or {}).get("slug") or "montaj"
    return Path("output") / f"{slug}_efecte"


def default_effects_output_path(
    plan: dict[str, Any], out: str | Path | None = None
) -> Path:
    if out:
        target = Path(out)
        if target.is_dir():
            slug = (plan.get("project") or {}).get("slug") or "montaj"
            return target / f"{slug}_efecte.mp4"
        if target.suffix.casefold() == ".mp4":
            return target
        return target.with_name(f"{target.name}.mp4")
    slug = (plan.get("project") or {}).get("slug") or "montaj"
    return Path("output") / f"{slug}_efecte.mp4"


def prepare_base_video(source: str | Path, target: str | Path, plan: dict[str, Any]) -> Path:
    """Copy the base video inside the project, re-encoded for accurate seeking."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FramaFluxError("ffmpeg nu a fost găsit în PATH.")
    src = Path(source)
    dst = Path(target)
    if not src.is_file():
        raise FramaFluxError(f"Videoul de bază nu există: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    width = int(plan["project"]["width"])
    height = int(plan["project"]["height"])
    fps = int(plan["project"].get("fps") or 30)
    # Short keyframe interval (1 s) so HyperFrames can seek every frame exactly;
    # the audio track is muxed back from the base video after rendering.
    vf = (
        f"fps={fps},"
        f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={width}:{height},setsar=1,format=yuv420p"
    )
    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(src),
        "-an",
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-g",
        str(fps),
        "-keyint_min",
        str(fps),
        "-sc_threshold",
        "0",
        "-movflags",
        "+faststart",
        str(dst),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise FramaFluxError(f"Nu pot pregăti videoul de bază: {exc}") from exc
    if proc.returncode != 0 or not dst.is_file():
        detail = " | ".join(
            [line for line in (proc.stderr or "").strip().splitlines() if line.strip()][-3:]
        )
        raise FramaFluxError(f"Pregătirea videoului de bază a eșuat: {detail or 'fără detalii'}")
    return dst


def build_hyperframes_project(
    plan: dict[str, Any],
    base_video: str | Path,
    project_dir: str | Path | None = None,
    options: dict[str, Any] | None = None,
    *,
    cues: list[dict[str, Any]] | None = None,
    prepare_video: bool = True,
) -> dict[str, Any]:
    """Write an editable HyperFrames project for the plan's effects."""
    validate_plan(plan)
    normalized = normalize_effects(options)
    if not normalized["enabled"]:
        normalized["enabled"] = True
    if not active_effects(normalized):
        raise FramaFluxError(
            "Niciun efect activat. Activează cel puțin unul dintre: flash, zoom, title, tranziții."
        )
    if cues is None:
        cues = select_effects_cues(plan, normalized)

    directory = (
        Path(project_dir)
        if project_dir is not None
        else default_effects_project_dir(plan)
    )
    assets = directory / "assets"
    assets.mkdir(parents=True, exist_ok=True)

    if not GSAP_FILE.is_file():
        raise FramaFluxError(f"Lipsește biblioteca GSAP din pachet: {GSAP_FILE}")
    gsap_target = assets / "gsap.min.js"
    shutil.copyfile(GSAP_FILE, gsap_target)

    base_target = assets / "base.mp4"
    if not Path(base_video).is_file():
        raise FramaFluxError(f"Videoul de bază nu există: {base_video}")
    if prepare_video:
        prepare_base_video(base_video, base_target, plan)
    else:
        shutil.copyfile(base_video, base_target)

    composition = build_hyperframes_html(plan, normalized, cues=cues)
    index_path = directory / "index.html"
    index_path.write_text(composition, encoding="utf-8")

    project_slug = str((plan.get("project") or {}).get("slug") or "framaflux")
    project_name = str((plan.get("project") or {}).get("name") or "FramaFlux")
    (directory / "hyperframes.json").write_text(
        json.dumps(
            {
                "$schema": "https://hyperframes.heygen.com/schema/hyperframes.json",
                "paths": {
                    "blocks": "compositions",
                    "components": "compositions/components",
                    "assets": "assets",
                },
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (directory / "meta.json").write_text(
        json.dumps(
            {"id": project_slug, "name": f"{project_name} — efecte"},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    summary = {
        "version": EFFECTS_VERSION,
        "project": str(directory),
        "index": str(index_path),
        "base_video": str(base_target),
        "source_video": str(Path(base_video)),
        "duration": float(plan["timeline"]["duration"]),
        "width": int(plan["project"]["width"]),
        "height": int(plan["project"]["height"]),
        "fps": int(plan["project"].get("fps") or 30),
        "options": normalized,
        "active": active_effects(normalized),
        "cues": cues,
        "hyperframes": {
            "package": HYPERFRAMES_PACKAGE,
            "pinned_version": HYPERFRAMES_PINNED_VERSION,
        },
    }
    (directory / "effects.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return summary


# --------------------------------------------------------------------------- HyperFrames CLI


def hyperframes_command(
    cli: str | None = None, version: str = HYPERFRAMES_PINNED_VERSION
) -> list[str]:
    """Command prefix that runs the HyperFrames CLI.

    Resolution order: explicit ``cli`` (a path or a command line), the
    ``FRAMAFLUX_HYPERFRAMES_BIN`` environment variable, a local/global
    ``hyperframes`` executable, then ``npx --yes hyperframes@<pinned>``.
    """
    raw = cli or os.environ.get("FRAMAFLUX_HYPERFRAMES_BIN") or ""
    if raw.strip():
        candidate = Path(raw.strip().strip('"').strip("'"))
        if candidate.is_file():
            return [str(candidate)]
        return shlex.split(raw, posix=(os.name != "nt"))
    local = shutil.which("hyperframes")
    if local:
        return [local]
    npx = shutil.which("npx") or shutil.which("npx.cmd")
    if npx:
        return [npx, "--yes", f"{HYPERFRAMES_PACKAGE}@{version}"]
    raise FramaFluxError(
        "HyperFrames CLI nu este disponibil. Instalează Node.js 22.19+ și rulează "
        "`npx hyperframes --version` (sau setează FRAMAFLUX_HYPERFRAMES_BIN)."
    )


def hyperframes_available(cli: str | None = None) -> bool:
    try:
        hyperframes_command(cli)
    except FramaFluxError:
        return False
    return True


def build_hyperframes_render_command(
    project_dir: str | Path,
    out_path: str | Path,
    *,
    cli: str | None = None,
    quality: str = "looks",
    version: str = HYPERFRAMES_PINNED_VERSION,
) -> list[str]:
    if quality not in {"draft", "looks", "delivery", "standard", "high"}:
        raise FramaFluxError(
            "Calitatea HyperFrames trebuie să fie draft, looks sau delivery."
        )
    return [
        *hyperframes_command(cli, version),
        "render",
        "-o",
        str(out_path),
        "--quality",
        quality,
        "--quiet",
        str(project_dir),
    ]


def mux_audio(video_only: str | Path, audio_source: str | Path, out_path: str | Path) -> Path:
    """Put the original audio back on the HyperFrames video render."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FramaFluxError("ffmpeg nu a fost găsit în PATH.")
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(video_only),
        "-i",
        str(audio_source),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0?",
        "-c:v",
        "copy",
        "-c:a",
        "copy",
        "-shortest",
        "-movflags",
        "+faststart",
        str(target),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise FramaFluxError(f"Nu pot porni FFmpeg pentru audio: {exc}") from exc
    if proc.returncode != 0 or not target.is_file():
        # Fallback: some sources do not hold an MP4-compatible audio stream.
        fallback = list(cmd)
        fallback[fallback.index("-c:a") + 1] = "aac"
        fallback[fallback.index("-c:a") + 2 : fallback.index("-c:a") + 2] = [
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
        ]
        proc = subprocess.run(
            fallback,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if proc.returncode != 0 or not target.is_file():
            detail = " | ".join(
                [line for line in (proc.stderr or "").strip().splitlines() if line.strip()][-3:]
            )
            raise FramaFluxError(
                f"Audio-ul nu a putut fi readăugat peste randarea HyperFrames: "
                f"{detail or 'fără detalii'}"
            )
    return target


def render_hyperframes_project(
    project_dir: str | Path,
    out_path: str | Path,
    *,
    cli: str | None = None,
    quality: str = "looks",
    timeout: int = 7200,
) -> dict[str, Any]:
    """Run ``hyperframes render`` on a generated project."""
    directory = Path(project_dir)
    if not (directory / "index.html").is_file():
        raise FramaFluxError(f"Proiectul HyperFrames nu există: {directory}")
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_hyperframes_render_command(
        directory, target, cli=cli, quality=quality
    )
    started = time.perf_counter()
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
    except FileNotFoundError as exc:
        raise FramaFluxError(f"Nu pot porni HyperFrames: {exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise FramaFluxError(
            f"Randarea HyperFrames a depășit timpul limită de {timeout} secunde."
        ) from exc
    except OSError as exc:
        raise FramaFluxError(f"Nu pot porni HyperFrames: {exc}") from exc

    if proc.returncode != 0 or not target.is_file() or target.stat().st_size == 0:
        log_path = target.with_name(target.name + ".hyperframes.log")
        log_path.write_text(
            subprocess.list2cmdline(cmd)
            + "\n\n"
            + (proc.stdout or "")
            + "\n"
            + (proc.stderr or ""),
            encoding="utf-8",
        )
        tail = [
            line
            for line in ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip().splitlines()
            if line.strip()
        ][-4:]
        detail = " | ".join(tail) if tail else "fără detalii"
        raise FramaFluxError(
            f"Randarea HyperFrames a eșuat: {detail} (log: {log_path})"
        )
    return {
        "output": str(target),
        "command": cmd,
        "elapsed_seconds": round(time.perf_counter() - started, 2),
        "size_bytes": target.stat().st_size,
    }


def apply_effects(
    plan: dict[str, Any],
    base_video: str | Path,
    out_path: str | Path | None = None,
    *,
    project_dir: str | Path | None = None,
    options: dict[str, Any] | None = None,
    cli: str | None = None,
    quality: str = "looks",
    render: bool = True,
) -> dict[str, Any]:
    """Generate the HyperFrames project and optionally render effects onto the video.

    The base video is never replaced: the output is a new MP4 with the effects
    rendered by HyperFrames and the base video's audio track muxed back.
    """
    validate_plan(plan)
    normalized = normalize_effects(options)
    if not normalized["enabled"]:
        normalized["enabled"] = True
    if not active_effects(normalized):
        raise FramaFluxError(
            "Niciun efect activat. Activează cel puțin unul dintre: flash, zoom, title, tranziții."
        )

    source = Path(base_video)
    if not source.is_file():
        raise FramaFluxError(f"Videoul de bază nu există: {source}")
    project_path = (
        Path(project_dir)
        if project_dir is not None
        else default_effects_project_dir(plan)
    )
    target = default_effects_output_path(plan, out_path)
    try:
        if target.resolve() == source.resolve():
            raise FramaFluxError(
                "Videoul de bază nu poate fi suprascris. Alege alt nume de ieșire."
            )
    except OSError:
        pass

    cues = select_effects_cues(plan, normalized)
    project = build_hyperframes_project(
        plan,
        source,
        project_path,
        normalized,
        cues=cues,
    )
    result: dict[str, Any] = {
        **project,
        "output": None,
        "render_command": None,
        "elapsed_seconds": 0.0,
        "size_bytes": 0,
    }
    if not render:
        return result

    started = time.perf_counter()
    raw_render = project_path / "render_raw.mp4"
    rendered = render_hyperframes_project(
        project_path, raw_render, cli=cli, quality=quality
    )
    mux_audio(raw_render, source, target)
    if raw_render.exists():
        raw_render.unlink()
    result.update(
        {
            "output": str(target),
            "render_command": rendered["command"],
            "elapsed_seconds": round(time.perf_counter() - started, 2),
            "size_bytes": target.stat().st_size,
        }
    )
    return result


# --------------------------------------------------------------------------- describing


def describe_effects(result: dict[str, Any]) -> str:
    options = result.get("options") or {}
    cues = result.get("cues") or []
    active = result.get("active") or active_effects(options)
    flash = sum(1 for cue in cues if cue.get("effect") == "flash")
    zoom = sum(1 for cue in cues if cue.get("effect") == "zoom")
    transitions = [cue for cue in cues if cue.get("effect") == "transition"]
    title = next((cue for cue in cues if cue.get("effect") == "title"), None)
    parts = [
        f"{len(active)} efecte active ({', '.join(active) if active else 'niciunul'})",
        f"{flash} flash",
        f"{zoom} zoom",
    ]
    if title:
        parts.append(f'titlu „{title.get("text", "")}”')
    else:
        parts.append("fără titlu")
    if "transitions" in active or transitions:
        styles: list[str] = []
        for cue in transitions:
            style = str(cue.get("style") or "")
            if style and style not in styles:
                styles.append(style)
        parts.append(
            f"{len(transitions)} tranziții"
            + (f" ({', '.join(styles)})" if styles else "")
        )
    flash_cfg = options.get("flash") or {}
    zoom_cfg = options.get("zoom") or {}
    if active:
        parts.append(
            f"flash {flash_cfg.get('color', DEFAULT_FLASH_COLOR)} "
            f"{flash_cfg.get('intensity', 0.55)} · zoom ×{zoom_cfg.get('scale', 1.08)}"
        )
    return " · ".join(parts)
