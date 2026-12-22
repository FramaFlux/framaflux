"""Style profiles learned from reference Reels and applied to new montages.

The profile is measurable, not magic: FFmpeg detects scene changes and samples
small RGB frames from 2-3 reference Reels, and the module summarizes the shot
lengths, frame motion, brightness, flash rate, colour palette, tempo (librosa,
optional) and aspect. ``apply_style_to_config`` turns that profile into FramaFlux
settings (vertical format, cut pacing bounds, beat effects), so a new montage
follows the reference pacing while FramaFlux keeps its own deterministic plan.

What is *not* claimed: this is not an AI that understands taste, and without OCR
it cannot read the reference captions. The style JSON is inspectable and
editable; caption styling stays the user's choice (E4).
"""

from __future__ import annotations

import copy
import itertools
import json
import math
import re
import shutil
import statistics
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import brand
from .errors import FramaFluxError
from .plan import aspect_label
from .scan import discover_clips, write_json

STYLE_VERSION = 1
SCENE_THRESHOLD = 0.30
SAMPLE_FPS = 6
SAMPLE_WIDTH = 64
SAMPLE_HEIGHT = 36
FLASH_THRESHOLD = 0.25
FLASH_MIN_BRIGHTNESS = 0.55
MOTION_FPS_NOTE = "mișcarea este media diferenței dintre cadrele eșantionate la 6 fps"


def _tool(name: str) -> str:
    exe = shutil.which(name)
    if not exe:
        raise FramaFluxError(
            f"{name} nu a fost găsit în PATH. Instalează FFmpeg și redeschide terminalul."
        )
    return exe


def _median(values: list[float], default: float | None = None) -> float | None:
    clean = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    return round(statistics.median(clean), 4) if clean else default


# --------------------------------------------------------------------------- FFmpeg measurements


def detect_scene_cuts(path: str | Path, threshold: float = SCENE_THRESHOLD) -> list[float]:
    """Timestamps (seconds) where FFmpeg's scene score crosses ``threshold``."""
    ffmpeg = _tool("ffmpeg")
    video = Path(path)
    if not video.is_file():
        raise FramaFluxError(f"Fișierul nu există: {video}")
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-nostats",
        "-i",
        str(video),
        "-an",
        "-vf",
        f"select='gt(scene,{threshold:.2f})',showinfo",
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
            timeout=600,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise FramaFluxError(f"Nu pot analiza {video.name}: {exc}") from exc
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()[-1:] or ["eroare necunoscută"]
        raise FramaFluxError(f"Analiza tăieturilor a eșuat pentru {video.name}: {tail[0]}")
    times = {
        round(float(match), 3)
        for match in re.findall(r"pts_time:\s*([0-9]+(?:\.[0-9]+)?)", proc.stderr or "")
    }
    return sorted(t for t in times if t > 0.02)


def sample_frames(
    path: str | Path,
    fps: int = SAMPLE_FPS,
    width: int = SAMPLE_WIDTH,
    height: int = SAMPLE_HEIGHT,
) -> list[bytes]:
    """Small raw RGB frames (``width x height``) sampled evenly from the video."""
    ffmpeg = _tool("ffmpeg")
    cmd = [
        ffmpeg,
        "-v",
        "error",
        "-i",
        str(path),
        "-an",
        "-vf",
        f"fps={int(fps)},scale={int(width)}:{int(height)}",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=600, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise FramaFluxError(f"Nu pot eșantiona cadre din {Path(path).name}: {exc}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or b"").decode("utf-8", "replace").strip().splitlines()[-1:]
        raise FramaFluxError(
            f"Eșantionarea cadrelor a eșuat pentru {Path(path).name}: "
            f"{detail[0] if detail else 'eroare necunoscută'}"
        )
    frame_size = int(width) * int(height) * 3
    data = proc.stdout or b""
    return [data[i : i + frame_size] for i in range(0, len(data) - frame_size + 1, frame_size)]


# --------------------------------------------------------------------------- pure measurements


def frame_features(rgb: bytes) -> dict[str, Any]:
    """Brightness (0..1), saturation (0..1) and dominant colour of one RGB frame."""
    count = len(rgb) // 3
    if count <= 0:
        return {"brightness": 0.0, "saturation": 0.0, "dominant": "#000000"}
    brightness = 0.0
    saturation = 0.0
    buckets: dict[tuple[int, int, int], int] = {}
    for i in range(0, count * 3, 3):
        r, g, b = rgb[i], rgb[i + 1], rgb[i + 2]
        high, low = max(r, g, b), min(r, g, b)
        brightness += 0.2126 * r + 0.7152 * g + 0.0722 * b
        saturation += 0.0 if high == 0 else (high - low) / high
        key = (r // 32, g // 32, b // 32)
        buckets[key] = buckets.get(key, 0) + 1
    key = max(buckets, key=lambda k: (buckets[k], k))
    dominant = "#" + "".join(f"{min(255, channel * 32 + 16):02X}" for channel in key)
    return {
        "brightness": round(brightness / count / 255.0, 4),
        "saturation": round(saturation / count, 4),
        "dominant": dominant,
    }


def motion_score(frames: list[bytes]) -> float:
    """Mean absolute pixel change between consecutive frames, normalized 0..1."""
    if len(frames) < 2:
        return 0.0
    total = 0.0
    pairs = 0
    for before, after in itertools.pairwise(frames):
        length = min(len(before), len(after))
        if length == 0:
            continue
        total += sum(abs(a - b) for a, b in zip(before[:length], after[:length], strict=False))
        pairs += length
    return round(total / pairs / 255.0, 4) if pairs else 0.0


def palette_from_frames(frames: list[bytes], limit: int = 6) -> list[str]:
    """Most frequent dominant colours across the sampled frames."""
    counts: dict[str, int] = {}
    for frame in frames:
        color = frame_features(frame)["dominant"]
        counts[color] = counts.get(color, 0) + 1
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return [color for color, _ in ranked[:limit]]


def flash_rate(brightness: list[float], fps: float = SAMPLE_FPS) -> float:
    """Brightness spikes per second (a proxy for stroboscopic flashes)."""
    if len(brightness) < 3 or fps <= 0:
        return 0.0
    spikes = 0
    for i in range(1, len(brightness) - 1):
        neighbors = max(brightness[i - 1], brightness[i + 1])
        if brightness[i] >= FLASH_MIN_BRIGHTNESS and brightness[i] - neighbors >= FLASH_THRESHOLD:
            spikes += 1
    seconds = len(brightness) / fps
    return round(spikes / seconds, 4) if seconds else 0.0


def shot_durations(cut_times: list[float], duration: float) -> list[float]:
    """Shot lengths from the scene changes, clamped inside the video."""
    bounds = [0.0]
    for moment in sorted(float(t) for t in cut_times):
        if 0.02 < moment < duration - 0.02 and moment > bounds[-1] + 0.02:
            bounds.append(round(moment, 4))
    bounds.append(round(float(duration), 4))
    return [round(b - a, 4) for a, b in itertools.pairwise(bounds) if b - a > 0.02]


def summarize_shots(durations: list[float]) -> dict[str, Any]:
    if not durations:
        return {
            "count": 0,
            "median": None,
            "mean": None,
            "min": None,
            "max": None,
            "fast_ratio": None,
            "cuts_per_second": None,
        }
    total = sum(durations)
    return {
        "count": len(durations),
        "median": round(statistics.median(durations), 4),
        "mean": round(total / len(durations), 4),
        "min": round(min(durations), 4),
        "max": round(max(durations), 4),
        "fast_ratio": round(sum(1 for d in durations if d < 1.0) / len(durations), 4),
        "cuts_per_second": round((len(durations) - 1) / total, 4) if total else None,
    }


# --------------------------------------------------------------------------- one reel


def analyze_reel(path: str | Path, *, with_beats: bool = True) -> dict[str, Any]:
    """Measure one reference Reel (MP4/MOV...) without modifying it."""
    from .scan import probe_clip

    video = Path(path)
    info = probe_clip(video)
    duration = float(info["duration"])
    cuts = detect_scene_cuts(video)
    frames = sample_frames(video)
    features = [frame_features(frame) for frame in frames]
    brightness = [float(item["brightness"]) for item in features]
    durations = shot_durations(cuts, duration)

    bpm: float | None = None
    if with_beats and info.get("has_audio"):
        try:
            from .beats import analyze_beats

            bpm = round(float(analyze_beats(video)["bpm"]), 3)
        except Exception:  # noqa: BLE001 - tempo is a best-effort extra, never fatal
            bpm = None

    return {
        "file": video.name,
        "duration": round(duration, 3),
        "width": int(info["width"]),
        "height": int(info["height"]),
        "aspect": aspect_label(int(info["width"]), int(info["height"])),
        "fps": round(float(info["fps"]), 3),
        "bpm": bpm,
        "shots": summarize_shots(durations),
        "motion": motion_score(frames),
        "brightness": round(sum(brightness) / len(brightness), 4) if brightness else 0.0,
        "flash_rate": flash_rate(brightness),
        "palette": palette_from_frames(frames),
    }


def analyze_reels(folder: str | Path, *, with_beats: bool = True) -> dict[str, Any]:
    """Measure every Reel in a folder and merge them into one style profile."""
    files = discover_clips(folder)
    profiles = [analyze_reel(path, with_beats=with_beats) for path in files]
    return merge_profiles(profiles)


# --------------------------------------------------------------------------- merging


def _majority(values: list[str]) -> str | None:
    counts: dict[str, int] = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    if not counts:
        return None
    return max(counts, key=lambda key: (counts[key], key))


def merge_profiles(profiles: list[dict[str, Any]]) -> dict[str, Any]:
    """Merge several measured Reels into one reference style profile."""
    if not profiles:
        raise FramaFluxError("Nu am primit niciun Reel de analizat.")
    aspects = [str(p.get("aspect") or "") for p in profiles if p.get("aspect")]
    aspect = _majority(aspects) or "9:16"
    if aspect == "9:16":
        width, height = 1080, 1920
    elif aspect == "16:9":
        width, height = 1920, 1080
    elif aspect == "1:1":
        width, height = 1080, 1080
    else:
        width, height = 1080, 1920
    shots = [p.get("shots") or {} for p in profiles]
    medians = [float(s["median"]) for s in shots if s.get("median") is not None]
    totals = [float(p.get("duration") or 0.0) for p in profiles]
    total_duration = sum(totals)
    total_cuts = sum(
        max(0, int(s.get("count") or 0) - 1) for s in shots if s.get("count")
    )
    bpms = [float(p["bpm"]) for p in profiles if p.get("bpm")]
    bpm = _median(bpms)
    palette_counts: dict[str, int] = {}
    for profile in profiles:
        for color in profile.get("palette") or []:
            palette_counts[color] = palette_counts.get(color, 0) + 1
    palette = [
        color
        for color, _ in sorted(palette_counts.items(), key=lambda item: (-item[1], item[0]))[:6]
    ]
    notes: list[str] = []
    if bpm is None:
        notes.append("Fără BPM (audio lipsă sau librosa indisponibil); ritmul se deduce din lungimea cadrelor.")
    notes.append("Captions: fără OCR pe referințe, deci stilul textului rămâne ales manual în FramaFlux.")
    notes.append(f"Mișcare: {MOTION_FPS_NOTE}.")
    return {
        "version": STYLE_VERSION,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "count": len(profiles),
        "references": [
            {
                "file": p.get("file"),
                "duration": p.get("duration"),
                "aspect": p.get("aspect"),
                "bpm": p.get("bpm"),
                "shots": (p.get("shots") or {}).get("count"),
            }
            for p in profiles
        ],
        "duration_seconds": round(statistics.median(totals), 3) if totals else None,
        "aspect": aspect,
        "width": width,
        "height": height,
        "fps": _median([float(p.get("fps") or 0) for p in profiles if p.get("fps")], 30.0),
        "bpm": bpm,
        "beat_seconds": round(60.0 / bpm, 4) if bpm else None,
        "shots": {
            "median": _median(medians),
            "cuts_per_second": (
                round(total_cuts / total_duration, 4) if total_duration else None
            ),
            "fast_ratio": _median(
                [float(s["fast_ratio"]) for s in shots if s.get("fast_ratio") is not None]
            ),
        },
        "motion": _median([float(p.get("motion") or 0.0) for p in profiles], 0.0),
        "brightness": _median([float(p.get("brightness") or 0.0) for p in profiles], 0.0),
        "flash_rate": _median([float(p.get("flash_rate") or 0.0) for p in profiles], 0.0),
        "palette": palette,
        "notes": notes,
    }


# --------------------------------------------------------------------------- applying


def apply_style_to_config(cfg: dict[str, Any], profile: dict[str, Any]) -> dict[str, Any]:
    """Turn a style profile into FramaFlux settings (format, pacing, effects)."""
    result = copy.deepcopy(cfg)
    project = result.setdefault("project", {})
    width = int(profile.get("width") or 1080)
    height = int(profile.get("height") or 1920)
    project.update({"width": width, "height": height, "aspect": aspect_label(width, height)})

    timeline = result.setdefault("timeline", {})
    shots = profile.get("shots") or {}
    median = shots.get("median")
    if median is not None:
        shot = float(median)
        timeline["cut_mode"] = "music"
        timeline["min_clip_seconds"] = round(max(0.3, shot * 0.6), 2)
        timeline["max_clip_seconds"] = round(max(float(timeline["min_clip_seconds"]) + 0.2, shot * 1.8), 2)
    bpm = profile.get("bpm")
    beat_seconds = (60.0 / float(bpm)) if bpm else None
    if beat_seconds and median is not None:
        timeline["cut_every_beats"] = max(1, round(float(median) / beat_seconds))

    effects = result.setdefault("effects", {})
    effects["enabled"] = True
    flash = effects.setdefault("flash", {})
    rate = float(profile.get("flash_rate") or 0.0)
    if rate > 0.2 and beat_seconds:
        every = max(1, min(16, round(1.0 / (rate * beat_seconds))))
        flash.update({"enabled": True, "every_beats": every})
    else:
        flash["enabled"] = False
    motion = float(profile.get("motion") or 0.0)
    zoom = effects.setdefault("zoom", {})
    zoom.update(
        {
            "enabled": motion >= 0.02,
            "scale": round(1.0 + min(0.25, max(0.03, motion * 0.6)), 3),
        }
    )
    title = effects.setdefault("title", {})
    if median is not None:
        title["duration"] = round(min(4.0, max(1.2, float(median) * 2.0)), 2)

    result["style_profile"] = profile
    return result


# --------------------------------------------------------------------------- files and text


def load_style(path: str | Path) -> dict[str, Any]:
    source = Path(path)
    if not source.is_file():
        raise FramaFluxError(f"Profilul de stil nu există: {source}")
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FramaFluxError(f"Nu pot citi profilul de stil {source}: {exc}") from exc
    if not isinstance(payload, dict):
        raise FramaFluxError(f"Profilul de stil {source} trebuie să fie un obiect JSON.")
    version = payload.get("version")
    if version is not None and int(version) != STYLE_VERSION:
        raise FramaFluxError(
            f"Versiune de stil nesuportată: {version} (aștept {STYLE_VERSION})."
        )
    return payload


def save_style(profile: dict[str, Any], out: str | Path) -> Path:
    return write_json(out, profile)


def describe_style(profile: dict[str, Any]) -> str:
    shots = profile.get("shots") or {}
    parts = [
        f"{profile.get('count', 1)} referințe",
        f"{profile.get('width')}x{profile.get('height')} ({profile.get('aspect')})",
    ]
    if shots.get("median") is not None:
        parts.append(f"cadru median {float(shots['median']):.2f}s")
    if shots.get("cuts_per_second") is not None:
        parts.append(f"{float(shots['cuts_per_second']):.2f} tăieturi/s")
    if profile.get("bpm"):
        parts.append(f"{float(profile['bpm']):.1f} BPM")
    parts.append(f"mișcare {float(profile.get('motion') or 0):.2f}")
    if profile.get("flash_rate"):
        parts.append(f"flash {float(profile['flash_rate']):.2f}/s")
    palette = profile.get("palette") or []
    if palette:
        parts.append("culori " + " ".join(palette[:4]))
    return " · ".join(parts)


def print_style(profile: dict[str, Any]) -> None:
    brand.emit()
    brand.emit("  " + brand.bright(f"style · {profile.get('count', 1)} Reels de referință"))
    brand.emit("  " + brand.deep("-" * 86))
    brand.emit(
        "  "
        + brand.muted("Format: ")
        + brand.cream(f"{profile.get('width')}x{profile.get('height')} {profile.get('aspect')}")
        + brand.muted(" · durată mediană: ")
        + brand.cream(f"{profile.get('duration_seconds')}s")
    )
    shots = profile.get("shots") or {}
    if shots.get("median") is not None:
        brand.emit(
            "  "
            + brand.muted("Ritm: ")
            + brand.cream(
                f"cadru median {float(shots['median']):.2f}s · "
                f"{float(shots.get('cuts_per_second') or 0):.2f} tăieturi/s · "
                f"{float(shots.get('fast_ratio') or 0) * 100:.0f}% cadre sub 1s"
            )
            + brand.muted(f" · {float(profile['bpm']):.1f} BPM" if profile.get("bpm") else "")
        )
    brand.emit(
        "  "
        + brand.muted("Imagine: ")
        + brand.cream(
            f"mișcare {float(profile.get('motion') or 0):.2f} · "
            f"lumină {float(profile.get('brightness') or 0):.2f} · "
            f"flash {float(profile.get('flash_rate') or 0):.2f}/s"
        )
    )
    palette = profile.get("palette") or []
    if palette:
        brand.emit("  " + brand.muted("Paletă: ") + brand.cream(" ".join(palette)))
    for note in profile.get("notes") or []:
        brand.emit("  " + brand.warn("! " + str(note)))
    brand.emit("  " + brand.deep("-" * 86))
    brand.emit()
