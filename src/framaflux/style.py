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
import hashlib
import itertools
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import brand
from .errors import FramaFluxError
from .plan import aspect_label
from .scan import discover_clips, write_json

STYLE_VERSION = 1
LIBRARY_VERSION = 1
# Inside the project (not a machine-local cache) so the learned style travels
# with the repository to another computer or to the server.
DEFAULT_LIBRARY_PATH = Path("style") / "profile.json"
DEFAULT_INBOX_PATH = Path("media") / "model"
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


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def fingerprint_file(path: str | Path) -> str:
    """Short content hash: the same video re-added (even renamed) is not relearned."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()[:16]


def _size_for_aspect(aspect: str) -> tuple[int, int]:
    return {
        "9:16": (1080, 1920),
        "16:9": (1920, 1080),
        "1:1": (1080, 1080),
        "4:5": (1080, 1350),
        "4:3": (1440, 1080),
        "3:4": (1080, 1440),
    }.get(aspect, (1080, 1920))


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


def _extract_audio(video: Path, target: Path, timeout: float = 300.0) -> Path | None:
    """Decode a video's audio to mono WAV (librosa reads audio files, not MP4)."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    target.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(video),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "22050",
        str(target),
    ]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0 or not target.is_file() or target.stat().st_size == 0:
        return None
    return target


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
        workdir = Path(tempfile.mkdtemp(prefix="framaflux-style-"))
        try:
            from .beats import analyze_beats

            # librosa cannot read MP4 audio directly: decode it with FFmpeg first.
            extracted = _extract_audio(video, workdir / "audio.wav")
            if extracted is not None:
                bpm = round(float(analyze_beats(extracted)["bpm"]), 3)
        except Exception:  # noqa: BLE001 - tempo is a best-effort extra, never fatal
            bpm = None
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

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
        "subtitle": subtitle_from_sidecar(video),
    }


def analyze_reels(folder: str | Path, *, with_beats: bool = True) -> dict[str, Any]:
    """Measure every Reel in a folder and merge them into one style profile."""
    return merge_profiles([analyze_reference(path, with_beats=with_beats) for path in discover_clips(folder)])


def analyze_reference(path: str | Path, *, with_beats: bool = True) -> dict[str, Any]:
    """One measured reference, tagged with a content fingerprint for de-duplication."""
    profile = analyze_reel(path, with_beats=with_beats)
    fingerprint = fingerprint_file(path)
    reference = merge_profiles([profile])["references"][0]
    reference.update({"fingerprint": fingerprint, "learned_at": _now_iso()})
    profile["references"] = [reference]
    return profile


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
    width, height = _size_for_aspect(aspect)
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
    subtitle = next(
        (
            profile["subtitle"]
            for profile in reversed(profiles)
            if isinstance(profile.get("subtitle"), dict) and profile["subtitle"].get("style")
        ),
        None,
    )
    notes: list[str] = []
    if bpm is None:
        notes.append("Fără BPM (audio lipsă sau librosa indisponibil); ritmul se deduce din lungimea cadrelor.")
    if subtitle:
        notes.append(
            "Stilul subtitrării vine din fișierul ASS/SRT de lângă referință, nu din imagine."
        )
    else:
        notes.append(
            "Captions: fără OCR pe referințe; pune un fișier .ass lângă video ca să învăț stilul textului, "
            "altfel rămâne ales manual în FramaFlux."
        )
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
                "learned_at": _now_iso(),
                **(
                    {"fingerprint": fingerprint}
                    if (
                        fingerprint := next(
                            (
                                ref.get("fingerprint")
                                for ref in (p.get("references") or [])
                                if ref.get("fingerprint")
                            ),
                            None,
                        )
                    )
                    else {}
                ),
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
        "subtitle": subtitle,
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
    if median is not None and 0.2 <= float(median) <= 10.0:
        # A talking-head reference with no cuts has a median equal to the whole
        # video; that must not turn into 30-second segments.
        shot = float(median)
        timeline["cut_mode"] = "music"
        timeline["min_clip_seconds"] = round(min(3.0, max(0.3, shot * 0.6)), 2)
        timeline["max_clip_seconds"] = round(
            min(8.0, max(float(timeline["min_clip_seconds"]) + 0.2, shot * 1.8)), 2
        )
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
    if median is not None and float(median) <= 10.0:
        title["duration"] = round(min(3.5, max(1.2, float(median) * 2.0)), 2)

    result["style_profile"] = profile
    return result


# --------------------------------------------------------------------------- subtitle style


def _ass_color(value: str) -> str | None:
    """&HAABBGGRR / &HBBGGRR& -> #RRGGBB."""
    text = str(value or "").strip()
    if text.upper().startswith("&H"):
        text = text[2:]
    text = text.rstrip("&")
    if not re.fullmatch(r"[0-9a-fA-F]{6,8}", text):
        return None
    if len(text) == 8:
        text = text[2:]  # drop alpha
    return "#" + text[4:6] + text[2:4] + text[0:2]


def _ass_float(value: str, default: float = 0.0) -> float:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return default


def subtitle_style_from_ass(path: str | Path) -> dict[str, Any] | None:
    """Read font, size, colours, position and karaoke mode from an ASS/SSA file."""
    source = Path(path)
    try:
        text = source.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    play_res = re.search(r"PlayResY:\s*(\d+)", text)
    play_res_y = int(play_res.group(1)) if play_res else None
    style_fields: list[str] | None = None
    in_styles = False
    dialogues: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("["):
            in_styles = stripped.lower().startswith("[v4")
            continue
        if in_styles and stripped.startswith("Style:") and style_fields is None:
            style_fields = [part.strip() for part in stripped[len("Style:"):].split(",")]
        elif stripped.startswith("Dialogue:"):
            # Only the text field (after 9 comma-separated fields) matters.
            parts = stripped[len("Dialogue:"):].split(",", 9)
            dialogues.append(parts[9] if len(parts) > 9 else "")
    if not style_fields or len(style_fields) < 22:
        return None

    def field(index: int) -> str:
        return style_fields[index] if index < len(style_fields) else ""

    font = field(1) or "Arial"
    size = _ass_float(field(2), 0.0)
    primary = _ass_color(field(3)) or "#FFFFFF"
    secondary = _ass_color(field(4)) or "#FFFFFF"
    outline_color = _ass_color(field(5)) or "#000000"
    bold = field(7) not in ("", "0")
    italic = field(8) not in ("", "0")
    outline = _ass_float(field(16), 0.0)
    shadow = _ass_float(field(17), 0.0)
    alignment = int(_ass_float(field(18), 2))
    margin_v = int(_ass_float(field(21), 0))
    position = "bottom" if alignment <= 3 else "middle" if alignment <= 6 else "top"

    joined = "\n".join(dialogues)
    if "\\kf" in joined:
        mode = "sweep"
    elif re.search(r"\\t\([^)]*\\1?c", joined):
        mode = "active"
    elif re.search(r"\\k\d", joined):
        mode = "jump"
    else:
        mode = "jump"
    karaoke = bool(re.search(r"\\k[fo]?\d", joined))

    visible = re.sub(r"\{[^}]*\}", "", joined)
    letters = [ch for ch in visible if ch.isalpha()]
    uppercase = bool(letters) and sum(1 for ch in letters if ch.isupper()) / len(letters) > 0.7

    if karaoke:
        base, highlight = secondary, primary
    else:
        base, highlight = primary, secondary
    return {
        "source": source.name,
        "kind": "ass",
        "font": font,
        "font_size": round(size, 2),
        "font_size_ratio": round(size / play_res_y, 4) if play_res_y and size else None,
        "play_res_y": play_res_y,
        "color": base,
        "highlight": highlight,
        "outline_color": outline_color,
        "outline": round(outline, 2),
        "shadow": round(shadow, 2),
        "bold": bold,
        "italic": italic,
        "position": position,
        "margin_v": margin_v,
        "highlight_mode": mode,
        "uppercase": uppercase,
        "note": (
            "Culori ASS: Primary = cuvântul rostit, Secondary = baza "
            + ("(karaoke)." if karaoke else "(fără karaoke, Primary e textul).")
        ),
    }


def subtitle_from_sidecar(video: str | Path) -> dict[str, Any] | None:
    """Find an .ass/.srt next to a reference video and read its subtitle style."""
    path = Path(video)
    candidates: list[Path] = []
    for suffix in (".ass", ".ssa", ".srt", ".vtt"):
        exact = path.with_suffix(suffix)
        if exact.is_file():
            candidates.append(exact)
    if not candidates:
        try:
            siblings = sorted(
                p
                for p in path.parent.iterdir()
                if p.is_file()
                and p.stem.casefold().startswith(path.stem.casefold())
                and p.suffix.casefold() in {".ass", ".ssa", ".srt", ".vtt"}
            )
        except OSError:
            siblings = []
        candidates = siblings[:1]
    if not candidates:
        return None
    sidecar = candidates[0]
    if sidecar.suffix.casefold() in {".ass", ".ssa"}:
        style = subtitle_style_from_ass(sidecar)
        return {
            "source": sidecar.name,
            "kind": "ass",
            "style": style,
            "note": None if style else "ASS fără linie de stil citibilă.",
        }
    return {
        "source": sidecar.name,
        "kind": sidecar.suffix.lstrip(".").casefold(),
        "style": None,
        "note": "Doar timpi; stilul nu poate fi dedus dintr-un SRT/VTT.",
    }


# --------------------------------------------------------------------------- learned library


def default_library_path() -> Path:
    return Path(os.environ.get("FRAMAFLUX_STYLE_LIBRARY") or DEFAULT_LIBRARY_PATH)


def load_library(path: str | Path | None = None) -> dict[str, Any] | None:
    """Read the learned style library (None until the first ``style --learn``)."""
    target = Path(path) if path else default_library_path()
    if not target.is_file():
        return None
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FramaFluxError(f"Nu pot citi biblioteca de stil {target}: {exc}") from exc
    if not isinstance(payload, dict):
        raise FramaFluxError(f"Biblioteca de stil {target} trebuie să fie un obiect JSON.")
    version = payload.get("version")
    if version is not None and int(version) != LIBRARY_VERSION:
        raise FramaFluxError(
            f"Versiune de bibliotecă nesuportată: {version} (aștept {LIBRARY_VERSION})."
        )
    return payload


def save_library(profile: dict[str, Any], path: str | Path | None = None) -> Path:
    target = Path(path) if path else default_library_path()
    return write_json(target, profile)


def merge_learned(
    library: dict[str, Any] | None, profile: dict[str, Any]
) -> dict[str, Any]:
    """Merge a newly measured profile into the learned library.

    Numeric fields blend weighted by how many reference Reels each side saw, so
    the library keeps improving as more model videos are added instead of
    forgetting the old ones. The newest readable subtitle style wins.
    """
    fresh = copy.deepcopy(profile)
    fresh["version"] = LIBRARY_VERSION
    if not library or int(library.get("count") or 0) <= 0:
        fresh["count"] = int(fresh.get("count") or 1)
        fresh["learned_at"] = [_now_iso()]
        fresh["seen"] = [
            ref["fingerprint"]
            for ref in fresh.get("references") or []
            if ref.get("fingerprint")
        ]
        return fresh

    old_count = max(1, int(library.get("count") or 1))
    new_count = max(1, int(fresh.get("count") or 1))
    total = old_count + new_count

    def blend(old: Any, new: Any) -> Any:
        if old is None:
            return new
        if new is None:
            return old
        return round((float(old) * old_count + float(new) * new_count) / total, 4)

    merged = copy.deepcopy(library)
    merged["version"] = LIBRARY_VERSION
    for key in ("motion", "brightness", "flash_rate", "fps", "bpm", "duration_seconds"):
        merged[key] = blend(library.get(key), fresh.get(key))
    merged["beat_seconds"] = (
        round(60.0 / float(merged["bpm"]), 4) if merged.get("bpm") else None
    )
    merged["shots"] = dict(library.get("shots") or {})
    for key in ("median", "fast_ratio", "cuts_per_second"):
        merged["shots"][key] = blend(
            (library.get("shots") or {}).get(key), (fresh.get("shots") or {}).get(key)
        )

    palette_counts: dict[str, float] = {}
    for source, weight in ((library, old_count), (fresh, new_count)):
        for color in source.get("palette") or []:
            palette_counts[color] = palette_counts.get(color, 0.0) + weight
    merged["palette"] = [
        color
        for color, _ in sorted(palette_counts.items(), key=lambda item: (-item[1], item[0]))[:6]
    ]

    votes = dict(library.get("aspect_votes") or {})
    if not votes and library.get("aspect"):
        votes[str(library["aspect"])] = old_count
    aspect = str(fresh.get("aspect") or "9:16")
    votes[aspect] = votes.get(aspect, 0) + new_count
    merged["aspect_votes"] = votes
    merged["aspect"] = max(votes, key=lambda key: votes[key])
    merged["width"], merged["height"] = _size_for_aspect(merged["aspect"])

    subtitle = fresh.get("subtitle")
    if isinstance(subtitle, dict) and subtitle.get("style"):
        merged["subtitle"] = subtitle
    references = list(library.get("references") or []) + list(fresh.get("references") or [])
    merged["references"] = references[-20:]
    # Fingerprints outlive the reference list so a re-added video is never
    # relearned (or double weighted), even after dozens of other videos.
    seen = list(library.get("seen") or [])
    for reference in fresh.get("references") or []:
        fingerprint = reference.get("fingerprint")
        if fingerprint and fingerprint not in seen:
            seen.append(fingerprint)
    merged["seen"] = seen[-1000:]
    learned_at = list(library.get("learned_at") or []) + [_now_iso()]
    merged["learned_at"] = learned_at[-20:]
    merged["count"] = total
    merged["notes"] = fresh.get("notes") or library.get("notes") or []
    return merged


def default_inbox_path() -> Path:
    """Folder watched for new model videos (drop a video in and it is learned)."""
    return Path(os.environ.get("FRAMAFLUX_STYLE_INBOX") or DEFAULT_INBOX_PATH)


def auto_learn(
    inbox: str | Path | None = None,
    library_path: str | Path | None = None,
    *,
    with_beats: bool = True,
    progress: Any = None,
) -> dict[str, Any]:
    """Learn every *new* video in the inbox folder, keeping everything learned before.

    Runs before planning (CLI and Studio), so dropping a model video in the
    folder is enough: it is measured once, merged into the library, and can be
    deleted afterwards. Already-learned videos are recognized by content
    fingerprint and skipped.
    """
    folder = Path(inbox) if inbox else default_inbox_path()
    library = load_library(library_path)
    result: dict[str, Any] = {
        "inbox": str(folder),
        "path": str(Path(library_path) if library_path else default_library_path()),
        "learned": 0,
        "skipped": 0,
        "files": [],
        "library": library,
    }
    if not folder.is_dir():
        return result
    try:
        files = discover_clips(folder)
    except FramaFluxError:
        return result
    known = set((library or {}).get("seen") or [])
    for reference in (library or {}).get("references") or []:
        if reference.get("fingerprint"):
            known.add(reference["fingerprint"])
    for path in files:
        fingerprint = fingerprint_file(path)
        if fingerprint in known:
            result["skipped"] += 1
            continue
        if progress is not None:
            progress(path.name)
        profile = analyze_reference(path, with_beats=with_beats)
        library = merge_learned(library, profile)
        known.add(fingerprint)
        result["files"].append(path.name)
    result["learned"] = len(result["files"])
    result["library"] = library
    if result["learned"]:
        save_library(library, library_path)
    return result


def learn_model(
    source: str | Path,
    library_path: str | Path | None = None,
    *,
    with_beats: bool = True,
    progress: Any = None,
) -> dict[str, Any]:
    """Learn from one video or a folder of model videos (used by --model).

    Same memory as :func:`auto_learn`: a video is learned once (content
    fingerprint), the rest of the library is kept, and the source can be
    deleted afterwards.
    """
    path = Path(source)
    if path.is_dir():
        return auto_learn(
            path, library_path, with_beats=with_beats, progress=progress
        )
    if not path.is_file():
        raise FramaFluxError(f"Video-ul model nu există: {path}")
    library = load_library(library_path)
    known = set((library or {}).get("seen") or [])
    for reference in (library or {}).get("references") or []:
        if reference.get("fingerprint"):
            known.add(reference["fingerprint"])
    fingerprint = fingerprint_file(path)
    result: dict[str, Any] = {
        "inbox": str(path.parent),
        "path": str(Path(library_path) if library_path else default_library_path()),
        "learned": 0,
        "skipped": 1 if fingerprint in known else 0,
        "files": [],
        "library": library,
    }
    if fingerprint in known:
        return result
    if progress is not None:
        progress(path.name)
    profile = analyze_reference(path, with_beats=with_beats)
    library = merge_learned(library, profile)
    save_library(library, library_path)
    result["learned"] = 1
    result["files"] = [path.name]
    result["library"] = library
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
    subtitle = profile.get("subtitle") or {}
    subtitle_style = subtitle.get("style") or {}
    if subtitle_style:
        brand.emit(
            "  "
            + brand.muted("Subtitrare: ")
            + brand.cream(
                f"{subtitle_style.get('font')} {subtitle_style.get('font_size')}px · "
                f"{subtitle_style.get('color')} → {subtitle_style.get('highlight')} · "
                f"{subtitle_style.get('highlight_mode')} · {subtitle_style.get('position')}"
            )
            + brand.muted(f" (din {subtitle.get('source')})")
        )
    elif subtitle.get("note"):
        brand.emit("  " + brand.warn("! " + str(subtitle["note"])))
    for note in profile.get("notes") or []:
        brand.emit("  " + brand.warn("! " + str(note)))
    brand.emit("  " + brand.deep("-" * 86))
    brand.emit()
