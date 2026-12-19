"""Render a FramaFlux plan to an MP4 with FFmpeg (single encode pass)."""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from .errors import FramaFluxError
from .plan import validate_plan

ENCODER_NAMES = {
    "libx264": "libx264",
    "h264": "libx264",
    "libx265": "libx265",
    "hevc": "libx265",
}


def default_output_path(plan: dict[str, Any]) -> Path:
    slug = plan["project"].get("slug") or "montaj"
    seconds = round(float(plan["timeline"]["duration"]))
    return Path("output") / f"{slug}_{seconds}s.mp4"


def _audio_pre_filter(duration: float, fade: float) -> str:
    chain = f"atrim=start=0:end={duration:.6f},asetpts=PTS-STARTPTS"
    if fade > 0:
        chain += f",afade=t=out:st={duration - fade:.6f}:d={fade:.6f}"
    return chain


def measure_loudnorm_stats(
    music: str | Path,
    duration: float,
    fade: float,
    lufs: float,
    true_peak: float,
    lra: float,
) -> dict[str, float] | None:
    """First loudnorm pass: measure the trimmed + faded soundtrack.

    Feeding these measurements into the second pass lets loudnorm normalize in
    linear mode (accurate integrated loudness instead of single-pass guessing).
    """
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FramaFluxError("ffmpeg nu a fost găsit în PATH.")
    chain = (
        _audio_pre_filter(duration, fade)
        + f",loudnorm=I={lufs}:TP={true_peak}:LRA={lra}:print_format=json"
    )
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-nostats",
        "-i",
        str(music),
        "-map",
        "0:a:0",
        "-af",
        chain,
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
            timeout=180,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    blocks = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", proc.stderr or "", flags=re.DOTALL)
    if not blocks:
        return None
    try:
        raw = json.loads(blocks[-1])
        keys = {
            "measured_I": "input_i",
            "measured_TP": "input_tp",
            "measured_LRA": "input_lra",
            "measured_thresh": "input_thresh",
            "offset": "target_offset",
        }
        stats: dict[str, float] = {}
        for target_key, source_key in keys.items():
            value = float(raw[source_key])
            if not math.isfinite(value):
                return None
            stats[target_key] = value
        return stats
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None


def build_render_command(plan: dict[str, Any], out_path: str | Path) -> list[str]:
    """Build the FFmpeg argument list. Kept separate so it can be tested."""
    validate_plan(plan)
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FramaFluxError(
            "ffmpeg nu a fost găsit în PATH. Instalează FFmpeg și redeschide terminalul."
        )

    project = plan["project"]
    timeline = plan["timeline"]
    audio = plan["audio"]
    render_cfg = plan.get("render", {})
    segments = plan["segments"]

    width = int(project["width"])
    height = int(project["height"])
    fps = int(project["fps"])
    if width % 2 or height % 2:
        raise FramaFluxError("Rezoluția trebuie să aibă dimensiuni pare pentru H.264 (ex. 1920x1080).")

    folder = Path(plan["clips"]["folder"])
    music = Path(audio["file"])
    if not music.is_file():
        raise FramaFluxError(f"Piesa audio nu există: {music}")
    for seg in segments:
        clip_path = folder / seg["clip"]
        if not clip_path.is_file():
            raise FramaFluxError(f"Clipul lipsește din folder: {clip_path}")

    codec_name = str(render_cfg.get("video_codec", "libx264"))
    encoder = ENCODER_NAMES.get(codec_name, codec_name)
    crf = int(render_cfg.get("crf", 18))
    preset = str(render_cfg.get("preset", "medium"))
    audio_bitrate = str(render_cfg.get("audio_bitrate", "192k"))
    audio_rate = int(render_cfg.get("audio_rate", 48000))

    total_frames = int(timeline["end_frame"])
    duration = total_frames / fps

    cmd: list[str] = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
    for seg in segments:
        clip_path = folder / seg["clip"]
        cmd += [
            "-ss",
            f"{float(seg['source_in']):.6f}",
            "-t",
            f"{float(seg['duration']) + 0.5:.6f}",
            "-i",
            str(clip_path),
        ]
    cmd += ["-i", str(music)]

    filters: list[str] = []
    for i, seg in enumerate(segments):
        frames = int(seg["frames"])
        filters.append(
            f"[{i}:v]fps={fps},"
            f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={width}:{height},setsar=1,format=yuv420p,"
            f"trim=end_frame={frames},setpts=PTS-STARTPTS[v{i}]"
        )
    concat_inputs = "".join(f"[v{i}]" for i in range(len(segments)))
    filters.append(f"{concat_inputs}concat=n={len(segments)}:v=1:a=0[vout]")

    fade = max(0.0, min(float(audio.get("fade_out", 1.5)), duration))
    lufs = float(audio.get("loudness_lufs", -14.0))
    true_peak = float(audio.get("true_peak", -1.5))
    lra = float(audio.get("lra", 11.0))
    audio_chain = f"[{len(segments)}:a]" + _audio_pre_filter(duration, fade)
    audio_chain += f",loudnorm=I={lufs}:TP={true_peak}:LRA={lra}"
    stats = measure_loudnorm_stats(music, duration, fade, lufs, true_peak, lra)
    if stats:
        audio_chain += (
            f":measured_I={stats['measured_I']}:measured_TP={stats['measured_TP']}"
            f":measured_LRA={stats['measured_LRA']}:measured_thresh={stats['measured_thresh']}"
            f":offset={stats['offset']}:linear=true"
        )
    audio_chain += f",aresample={audio_rate}[aout]"
    filters.append(audio_chain)

    cmd += [
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[vout]",
        "-map",
        "[aout]",
        "-c:v",
        encoder,
        "-preset",
        preset,
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(fps),
        "-c:a",
        "aac",
        "-b:a",
        audio_bitrate,
        "-ar",
        str(audio_rate),
        "-ac",
        "2",
        "-movflags",
        "+faststart",
        "-t",
        f"{duration:.6f}",
        str(out_path),
    ]
    return cmd


def conform_loudness(out_path: str | Path, plan: dict[str, Any], max_attempts: int = 4) -> list[float | None]:
    """Measure the rendered audio and nudge it to the LUFS target if needed.

    Two-pass loudnorm already handles normal music. For very peaky or quiet
    material it may stop short of the target because of true-peak limiting;
    this audio-only pass (video is stream-copied) closes the gap. Returns the
    measured loudness after each pass.
    """
    from .verify import measure_loudness

    target = float(plan["audio"].get("loudness_lufs", -14.0))
    true_peak = float(plan["audio"].get("true_peak", -1.5))
    render_cfg = plan.get("render", {})
    rate = int(render_cfg.get("audio_rate", 48000))
    bitrate = str(render_cfg.get("audio_bitrate", "192k"))
    duration = int(plan["timeline"]["end_frame"]) / int(plan["project"]["fps"])
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FramaFluxError("ffmpeg nu a fost găsit în PATH.")

    output = Path(out_path)
    measurements: list[float | None] = []
    for _attempt in range(max_attempts):
        measured = measure_loudness(output)
        measurements.append(measured)
        if measured is None:
            break
        delta = target - measured
        if abs(delta) <= 0.4:
            break

        chain = f"volume={delta:.2f}dB"
        if delta > 0:
            limit = min(1.0, max(0.0625, 10.0 ** (true_peak / 20.0)))
            chain += f",alimiter=limit={limit:.4f}:attack=5:release=50:level=false"
        chain += f",aresample={rate}"
        temp = output.with_name(output.stem + ".norm" + output.suffix)
        cmd = [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(output),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-c:v",
            "copy",
            "-af",
            chain,
            "-c:a",
            "aac",
            "-b:a",
            bitrate,
            "-ar",
            str(rate),
            "-ac",
            "2",
            "-t",
            f"{duration:.6f}",
            "-movflags",
            "+faststart",
            str(temp),
        ]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if proc.returncode != 0 or not temp.is_file() or temp.stat().st_size == 0:
            if temp.exists():
                temp.unlink()
            break
        temp.replace(output)
    return measurements


def render_plan(plan: dict[str, Any], out_path: str | Path | None = None) -> dict[str, Any]:
    """Render the plan. Returns output path, elapsed seconds and command length."""
    target = Path(out_path) if out_path else default_output_path(plan)
    target.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_render_command(plan, target)

    started = time.perf_counter()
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
        raise FramaFluxError(f"Nu pot porni FFmpeg: {exc}") from exc

    log_path = target.with_name(target.name + ".ffmpeg.log")
    if proc.returncode != 0:
        log_path.write_text(
            subprocess.list2cmdline(cmd) + "\n\n" + (proc.stderr or ""),
            encoding="utf-8",
        )
        tail = [line for line in (proc.stderr or "").strip().splitlines() if line.strip()][-4:]
        detail = " | ".join(tail) if tail else "fără detalii"
        raise FramaFluxError(f"Randarea a eșuat: {detail} (log: {log_path})")
    if log_path.exists():
        log_path.unlink()

    if not target.is_file() or target.stat().st_size == 0:
        raise FramaFluxError(f"FFmpeg nu a produs fișierul {target}.")

    loudness_trace = conform_loudness(target, plan)
    elapsed = time.perf_counter() - started
    return {
        "output": str(target),
        "elapsed_seconds": round(elapsed, 2),
        "segments": len(plan["segments"]),
        "frames": int(plan["timeline"]["end_frame"]),
        "size_bytes": target.stat().st_size,
        "loudness_trace": loudness_trace,
    }
