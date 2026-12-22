"""Scan a folder of clips with ffprobe and describe every clip."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import brand
from .errors import FramaFluxError
from .highlights import analyze_folder_highlights

RECORDED_AT_TAGS = (
    "com.apple.quicktime.creationdate",
    "creation_time",
    "date_recorded",
    "date_time_original",
    "recorded_at",
    "date",
)
TIME_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y:%m:%d %H:%M:%S",
    "%Y/%m/%d %H:%M:%S",
    "%Y-%m-%d",
)

VIDEO_EXTENSIONS = {
    ".mp4",
    ".mov",
    ".mkv",
    ".webm",
    ".avi",
    ".m4v",
    ".mts",
    ".m2ts",
    ".mpg",
    ".mpeg",
    ".wmv",
    ".flv",
    ".3gp",
}


def natural_key(name: str) -> list[Any]:
    """Sort key where clip2 comes before clip10, case-insensitively."""
    parts = re.split(r"(\d+)", name.casefold())
    return [int(part) if part.isdigit() else part for part in parts if part]


def _tool(name: str) -> str:
    exe = shutil.which(name)
    if not exe:
        raise FramaFluxError(
            f"{name} nu a fost găsit în PATH. Instalează FFmpeg și redeschide terminalul."
        )
    return exe


def _rate(value: Any) -> float | None:
    """Parse an ffprobe rational like '30000/1001' or '30/1'."""
    if not value or not isinstance(value, str):
        return None
    try:
        if "/" in value:
            num, den = value.split("/", 1)
            den_f = float(den)
            if den_f == 0:
                return None
            result = float(num) / den_f
        else:
            result = float(value)
    except ValueError:
        return None
    return result if result > 0 else None


def _rotation(stream: dict[str, Any]) -> int:
    candidates: list[Any] = []
    tags = stream.get("tags") or {}
    if isinstance(tags, dict):
        candidates.append(tags.get("rotate"))
    for item in stream.get("side_data_list") or []:
        if isinstance(item, dict):
            candidates.append(item.get("rotation"))
            candidates.append(item.get("rotate"))
    for value in candidates:
        try:
            return round(float(value)) % 360
        except (TypeError, ValueError):
            continue
    return 0


def parse_recorded_at(value: Any) -> tuple[str, float] | None:
    """Parse a camera timestamp into (UTC ISO text, epoch seconds)."""
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    candidate = raw
    if candidate.endswith(("Z", "z")):
        candidate = candidate[:-1] + "+00:00"
    offset = re.match(r"^(.*[+-]\d{2})(\d{2})$", candidate)
    if offset:
        candidate = f"{offset.group(1)}:{offset.group(2)}"
    parsed: datetime | None = None
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        for fmt in TIME_FORMATS:
            try:
                parsed = datetime.strptime(candidate, fmt)
                break
            except ValueError:
                continue
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    parsed = parsed.astimezone(UTC)
    if not 1980 <= parsed.year <= 2100:
        return None
    return parsed.isoformat(timespec="seconds").replace("+00:00", "Z"), round(parsed.timestamp(), 3)


def _recording_metadata(data: dict[str, Any]) -> tuple[str | None, float | None, str | None]:
    """Return capture timestamp from format/stream tags when the camera wrote one."""
    sections: list[dict[str, Any]] = [data.get("format") or {}]
    sections.extend(s for s in data.get("streams") or [] if isinstance(s, dict))
    merged: dict[str, str] = {}
    for section in sections:
        tags = section.get("tags") or {}
        if not isinstance(tags, dict):
            continue
        for key, value in tags.items():
            tag = str(key).casefold()
            if tag not in merged and isinstance(value, str) and value.strip():
                merged[tag] = value.strip()
    for tag in RECORDED_AT_TAGS:
        if tag in merged:
            parsed = parse_recorded_at(merged[tag])
            if parsed is not None:
                return parsed[0], parsed[1], tag
    return None, None, None


def probe_clip(path: str | Path) -> dict[str, Any]:
    """Return normalized metadata for one media file using ffprobe."""
    clip_path = Path(path)
    if not clip_path.is_file():
        raise FramaFluxError(f"Fișierul nu există: {clip_path}")

    ffprobe = _tool("ffprobe")
    cmd = [
        ffprobe,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(clip_path),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise FramaFluxError(f"Nu pot rula ffprobe pentru {clip_path.name}: {exc}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or "").strip().splitlines()[-1:] or ["eroare necunoscută"]
        raise FramaFluxError(f"ffprobe nu poate citi {clip_path.name}: {detail[0]}")

    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise FramaFluxError(f"Răspuns ffprobe invalid pentru {clip_path.name}: {exc}") from exc

    streams = data.get("streams") or []
    fmt = data.get("format") or {}
    video = next(
        (
            s
            for s in streams
            if s.get("codec_type") == "video"
            and not (s.get("disposition") or {}).get("attached_pic")
        ),
        None,
    )
    if video is None:
        raise FramaFluxError(f"Fișierul {clip_path.name} nu conține un flux video.")

    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    recorded_at, recorded_at_ts, recorded_at_source = _recording_metadata(data)

    def _float(value: Any) -> float | None:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if number > 0 else None

    duration = _float(fmt.get("duration")) or _float(video.get("duration"))
    if duration is None:
        raise FramaFluxError(f"Nu pot determina durata pentru {clip_path.name}.")

    width = int(video.get("width") or 0)
    height = int(video.get("height") or 0)
    rotation = _rotation(video)
    if rotation % 180 == 90:
        width, height = height, width

    fps = _rate(video.get("avg_frame_rate")) or _rate(video.get("r_frame_rate")) or 0.0

    info: dict[str, Any] = {
        "file": clip_path.name,
        "path": str(clip_path.resolve()),
        "duration": round(duration, 4),
        "width": width,
        "height": height,
        "fps": round(fps, 4),
        "rotation": rotation,
        "video_codec": video.get("codec_name") or "",
        "pix_fmt": video.get("pix_fmt") or "",
        "has_audio": audio is not None,
        "audio_codec": (audio or {}).get("codec_name") or "",
        "size_bytes": int(fmt.get("size") or 0),
        "recorded_at": recorded_at,
        "recorded_at_ts": recorded_at_ts,
        "recorded_at_source": recorded_at_source,
    }
    if audio is not None:
        info["audio_sample_rate"] = int(audio.get("sample_rate") or 0)
        info["audio_channels"] = int(audio.get("channels") or 0)
    return info


def discover_clips(folder: str | Path) -> list[Path]:
    """List video files in a folder in natural filename order (non-recursive)."""
    root = Path(folder)
    if not root.exists():
        raise FramaFluxError(f"Folderul nu există: {root}")
    if not root.is_dir():
        raise FramaFluxError(f"Nu este un folder: {root}")
    files = [
        p
        for p in root.iterdir()
        if p.is_file() and not p.name.startswith(".") and p.suffix.casefold() in VIDEO_EXTENSIONS
    ]
    files.sort(key=lambda p: natural_key(p.name))
    if not files:
        raise FramaFluxError(
            f"Nu am găsit clipuri video în {root}. Extensii acceptate: "
            + ", ".join(sorted(VIDEO_EXTENSIONS))
        )
    return files


def scan_folder(folder: str | Path, analyze_highlights: bool = True) -> dict[str, Any]:
    """Probe every video in the folder and analyze its most interesting moments."""
    root = Path(folder).resolve()
    files = discover_clips(root)
    clips: list[dict[str, Any]] = []
    for path in files:
        info = probe_clip(path)
        # Scan order is the folder order; make it explicit so consumers never re-sort.
        info["path"] = str(path)
        clips.append(info)
    highlighted = analyze_folder_highlights(clips) if analyze_highlights else 0
    return {
        "folder": str(root),
        "clip_count": len(clips),
        "clips": clips,
        "highlighted_clips": highlighted,
    }


def write_json(path: str | Path, payload: Any) -> Path:
    """Write UTF-8 JSON with a trailing newline.

    The file is written next to its target and then atomically replaced, so a
    concurrent reader (the Studio polls project state while jobs update it)
    never sees a half-written document.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    # A unique temp name per writer: two threads writing the same document must
    # not share (and corrupt) one temp file before the atomic replace.
    temp = target.with_name(f"{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        temp.write_text(text, encoding="utf-8")
        # On Windows a concurrent reader can briefly block the replace with
        # "Access is denied"; retry instead of failing the job.
        for attempt in range(50):
            try:
                temp.replace(target)
                break
            except PermissionError:
                if attempt == 49:
                    raise
                time.sleep(0.02)
    finally:
        if temp.exists():
            temp.unlink()
    return target


def print_scan(scan: dict[str, Any]) -> None:
    """Render a compact gold-on-black scan table."""
    brand.emit()
    brand.emit("  " + brand.bright(f"scan · {scan['clip_count']} clipuri"))
    brand.emit("  " + brand.deep("-" * 78))
    header = (
        f"  {'#':>3}  {'Fișier':<34} {'Durată':>8} {'Rezoluție':>10} "
        f"{'FPS':>6} {'Audio':>5} {'Interes':>7}"
    )
    brand.emit(brand.muted(header))
    for idx, clip in enumerate(scan["clips"], start=1):
        name = clip["file"]
        if len(name) > 33:
            name = name[:30] + "..."
        dur = f"{clip['duration']:5.2f}s"
        res = f"{clip['width']}x{clip['height']}"
        fps = f"{clip['fps']:.0f}" if float(clip["fps"]).is_integer() else f"{clip['fps']:.2f}"
        audio = "da" if clip["has_audio"] else "-"
        curve = clip.get("highlights")
        interest = f"{curve['max_score']:.2f}" if isinstance(curve, dict) else "-"
        brand.emit(
            f"  {idx:>3}  {brand.cream(f'{name:<34}')} {dur:>8} {res:>10} "
            f"{fps:>6} {audio:>5} {interest:>7}"
        )
    highlighted = int(scan.get("highlighted_clips") or 0)
    if highlighted:
        brand.emit()
        brand.emit(
            "  "
            + brand.gold(f"{highlighted}/{scan['clip_count']}")
            + brand.muted(" clipuri analizate pentru momentele cele mai interesante.")
        )
    brand.emit()
    brand.emit("  " + brand.muted(f"Folder: {scan['folder']}"))
