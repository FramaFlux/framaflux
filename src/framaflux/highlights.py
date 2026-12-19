"""Find the most interesting moments inside each clip.

The analyzer decodes a tiny RGB proxy of the clip with FFmpeg (64x36 at 4 fps)
and scores every sample from what is visible:

- motion (frame-to-frame change): action, gestures, camera movement;
- sharpness and exposure/contrast: in-focus, well-lit frames;
- colorfulness: vivid, lively frames.

The scores are smoothed into a short interest curve stored in the scan JSON.
The planner then picks the highest-scoring window inside the clip, never its
opening or closing seconds. No model weights and no network access are used.
"""

from __future__ import annotations

import math
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

try:
    import numpy as np
except ImportError:  # pragma: no cover - scan still works without the beats extra
    np = None  # type: ignore[assignment]

ANALYSIS_FPS = 4.0
ANALYSIS_WIDTH = 64
ANALYSIS_HEIGHT = 36
FRAME_BYTES = ANALYSIS_WIDTH * ANALYSIS_HEIGHT * 3


def _normalize(values: np.ndarray, low_q: float = 10.0, high_q: float = 94.0) -> np.ndarray:
    if values.size == 0:
        return values
    low = float(np.percentile(values, low_q))
    high = float(np.percentile(values, high_q))
    if high - low < 1e-9:
        return np.zeros_like(values, dtype=float)
    return np.clip((values - low) / (high - low), 0.0, 1.0)


def _smooth(values: np.ndarray) -> np.ndarray:
    if values.size < 3:
        return values
    pad = np.pad(values, (1, 1), mode="edge")
    return 0.25 * pad[:-2] + 0.50 * pad[1:-1] + 0.25 * pad[2:]


def score_frames(frames: np.ndarray) -> np.ndarray:
    """Return a 0..1 interest score for each RGB frame (n, h, w, 3)."""
    if np is None:
        raise RuntimeError("numpy este necesar pentru analiza cadrelor.")
    data = frames.astype(np.float32)
    red = data[..., 0]
    green = data[..., 1]
    blue = data[..., 2]
    gray = (0.299 * red + 0.587 * green + 0.114 * blue) / 255.0

    brightness = gray.mean(axis=(1, 2))
    contrast = gray.std(axis=(1, 2))
    bright_ok = np.exp(-((brightness - 0.50) / 0.32) ** 2)
    contrast_ok = np.clip(contrast / 0.16, 0.0, 1.0)

    gx = np.abs(np.diff(gray, axis=2))
    gy = np.abs(np.diff(gray, axis=1))
    sharpness = gx.mean(axis=(1, 2)) + gy.mean(axis=(1, 2))

    rg = red - green
    yb = 0.5 * (red + green) - blue
    colorful = (
        np.sqrt(rg.std(axis=(1, 2)) ** 2 + yb.std(axis=(1, 2)) ** 2)
        + 0.3 * np.sqrt(rg.mean(axis=(1, 2)) ** 2 + yb.mean(axis=(1, 2)) ** 2)
    )

    motion = np.zeros(len(gray), dtype=float)
    if len(gray) > 1:
        motion[1:] = np.abs(np.diff(gray, axis=0)).mean(axis=(1, 2))

    motion_n = _normalize(motion)
    sharp_n = _normalize(sharpness)
    color_n = _normalize(colorful)
    quality = 0.5 * bright_ok + 0.5 * contrast_ok
    raw = 0.42 * motion_n + 0.22 * sharp_n + 0.16 * color_n + 0.20 * quality
    return np.clip(_smooth(raw), 0.0, 1.0)


def analyze_clip_highlights(
    path: str | Path,
    fps: float = ANALYSIS_FPS,
    width: int = ANALYSIS_WIDTH,
    height: int = ANALYSIS_HEIGHT,
    timeout: float = 90.0,
) -> dict[str, Any] | None:
    """Decode a tiny proxy with FFmpeg and return the interest curve."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or np is None:
        return None
    video = Path(path)
    if not video.is_file():
        return None
    cmd = [
        ffmpeg,
        "-v",
        "error",
        "-i",
        str(video),
        "-an",
        "-vf",
        f"fps={fps},scale={width}:{height}:flags=area",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-",
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    frame_size = width * height * 3
    count = len(proc.stdout) // frame_size
    if count < 1:
        return None
    frames = np.frombuffer(proc.stdout[: count * frame_size], dtype=np.uint8)
    frames = frames.reshape(count, height, width, 3)
    scores = score_frames(frames)
    rounded = [round(float(v), 4) for v in scores]
    peak = max(rounded)
    return {
        "fps": float(fps),
        "frame_count": count,
        "scores": rounded,
        "max_score": round(peak, 4),
        "mean_score": round(sum(rounded) / len(rounded), 4),
    }


def window_score(
    highlights: dict[str, Any] | None,
    start_seconds: float,
    end_seconds: float,
) -> float | None:
    """Average interest of a source window (mean + peak emphasis)."""
    if not isinstance(highlights, dict):
        return None
    scores = highlights.get("scores") or []
    rate = float(highlights.get("fps") or ANALYSIS_FPS)
    if not scores or rate <= 0 or end_seconds <= start_seconds:
        return None
    if start_seconds >= len(scores) / rate - 1e-9:
        return None
    first = max(0, min(len(scores) - 1, math.floor(start_seconds * rate + 1e-9)))
    last = min(len(scores), math.ceil(end_seconds * rate - 1e-9))
    if last <= first:
        last = min(len(scores), first + 1)
    chunk = scores[first:last]
    mean = sum(chunk) / len(chunk)
    peak = max(chunk)
    return round(0.7 * mean + 0.3 * peak, 4)


def _highlight_for_clip(clip: dict[str, Any]) -> dict[str, Any] | None:
    path = clip.get("path")
    if not path:
        return None
    try:
        return analyze_clip_highlights(path)
    except Exception:  # noqa: BLE001  # analysis must never break a scan
        return None


def analyze_folder_highlights(clips: list[dict[str, Any]]) -> int:
    """Attach interest curves to scanned clips in place (best effort).

    FFmpeg decodes tiny proxies; a few clips are processed in parallel while
    results stay attached in the original folder order. Returns the number of
    clips that could be analyzed.
    """
    if not clips:
        return 0
    workers = min(4, max(1, os.cpu_count() or 1), len(clips))
    if workers == 1:
        curves = [_highlight_for_clip(clip) for clip in clips]
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            curves = list(pool.map(_highlight_for_clip, clips))
    analyzed = 0
    for clip, curve in zip(clips, curves, strict=False):
        clip["highlights"] = curve
        if curve is not None:
            analyzed += 1
    return analyzed
