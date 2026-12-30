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


def default_subtitles_path(plan: dict[str, Any]) -> Path:
    """ASS file used by ``render --subtitles`` when no path is given."""
    slug = plan["project"].get("slug") or "montaj"
    return Path("output") / f"{slug}_subtitles.ass"


def ffmpeg_filter_path(path: str | Path) -> str:
    """Quote a path for an FFmpeg filter option (Windows drive colon escaped)."""
    text = Path(path).resolve().as_posix()
    for char in ("\\", ":", "'", ",", "[", "]", ";"):
        text = text.replace(char, "\\" + char)
    return f"'{text}'"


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


def _is_montage(plan: dict[str, Any]) -> bool:
    return plan.get("mode") == "montage" or (plan.get("timeline") or {}).get("mode") == "montage"


def build_render_command(
    plan: dict[str, Any],
    out_path: str | Path,
    subtitles: str | Path | None = None,
) -> list[str]:
    """Build the FFmpeg argument list. Kept separate so it can be tested.

    ``subtitles`` is an optional ASS file burned into the video with libass
    (the karaoke word colors are already encoded in the ASS events).
    """
    validate_plan(plan)
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FramaFluxError(
            "ffmpeg nu a fost găsit în PATH. Instalează FFmpeg și redeschide terminalul."
        )
    subtitle_file: Path | None = None
    if subtitles:
        subtitle_file = Path(subtitles)
        if not subtitle_file.is_file():
            raise FramaFluxError(
                f"Fișierul de subtitrări nu există: {subtitle_file}. "
                "Rulează mai întâi `framaflux subtitles <plan.json>`."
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
    montage = _is_montage(plan)
    music: Path | None = None
    if not montage:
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
    audio_source = str(audio.get("source") or "source") if montage else "music"
    if montage:
        if audio_source != "source":
            cmd += [
                "-f",
                "lavfi",
                "-t",
                f"{duration:.6f}",
                "-i",
                f"anullsrc=channel_layout=stereo:sample_rate={audio_rate}",
            ]
    else:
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
    video_label = "[vout]"
    if subtitle_file is not None:
        filters.append(f"[vout]ass={ffmpeg_filter_path(subtitle_file)}[vsub]")
        video_label = "[vsub]"

    fade = max(0.0, min(float(audio.get("fade_out", 1.5)), duration))
    lufs = float(audio.get("loudness_lufs", -14.0))
    true_peak = float(audio.get("true_peak", -1.5))
    lra = float(audio.get("lra", 11.0))
    if montage and audio_source != "source":
        # No source audio: keep a real (silent) AAC track so every player and
        # the shared verification pipeline see a normal MP4.
        silence_index = len(segments)
        filters.append(
            f"[{silence_index}:a]atrim=start=0:end={duration:.6f},asetpts=PTS-STARTPTS,"
            f"aresample={audio_rate}[aout]"
        )
    elif montage:
        # Concatenate the original sound of the chosen segments, with tiny edge
        # fades so cuts do not click, then bring it to the same loudness target.
        for i, seg in enumerate(segments):
            seg_duration = float(seg["duration"])
            edge = min(0.015, max(0.0, seg_duration / 4.0))
            chain = (
                f"[{i}:a]atrim=start=0:end={seg_duration:.6f},asetpts=PTS-STARTPTS"
                f",afade=t=in:st=0:d={edge:.4f}"
            )
            if edge > 0 and seg_duration > edge:
                chain += f",afade=t=out:st={seg_duration - edge:.6f}:d={edge:.4f}"
            filters.append(chain + f"[a{i}]")
        audio_inputs = "".join(f"[a{i}]" for i in range(len(segments)))
        filters.append(f"{audio_inputs}concat=n={len(segments)}:v=0:a=1[acat]")
        audio_chain = "[acat]" + _audio_pre_filter(duration, fade)
        audio_chain += (
            f",loudnorm=I={lufs}:TP={true_peak}:LRA={lra},aresample={audio_rate}[aout]"
        )
        filters.append(audio_chain)
    else:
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
        video_label,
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

    if _is_montage(plan) and str(plan["audio"].get("source") or "source") != "source":
        return []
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


def _render_plan_ffmpeg(
    plan: dict[str, Any],
    target: Path,
    subtitles: str | Path | None = None,
) -> dict[str, Any]:
    target.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_render_command(plan, target, subtitles=subtitles)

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
        "subtitles": str(subtitles) if subtitles else None,
    }


def render_plan(
    plan: dict[str, Any],
    out_path: str | Path | None = None,
    subtitles: str | Path | None = None,
    effects: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Render the plan. Returns output path, elapsed seconds and command length.

    With ``effects`` enabled, the clean (or subtitled) base video is rendered
    first, then the beat-synced HyperFrames effects and title are applied and
    the base audio is muxed back. The default output name gets ``_efecte``
    appended (after ``_subtitrari`` when subtitles are also burned).
    """
    from .effects import active_effects, apply_effects, normalize_effects

    normalized_effects = normalize_effects(effects) if effects is not None else None
    effects_active = bool(
        normalized_effects
        and normalized_effects["enabled"]
        and active_effects(normalized_effects)
    )
    if _is_montage(plan) and (subtitles or effects_active):
        raise FramaFluxError(
            "Montajul nu suportă subtitrări sau efecte HyperFrames. "
            "Folosește Adaugă Subtitrare pentru subtitrări."
        )

    if out_path:
        target = Path(out_path)
    else:
        target = default_output_path(plan)
        stem = target.stem
        if subtitles:
            # Keep the clean render intact when burning subtitles.
            stem += "_subtitrari"
        if effects_active:
            stem += "_efecte"
        target = target.with_name(stem + target.suffix)

    if not effects_active:
        return _render_plan_ffmpeg(plan, target, subtitles=subtitles)

    started = time.perf_counter()
    base = target.with_name(target.stem + ".base" + target.suffix)
    base_result = _render_plan_ffmpeg(plan, base, subtitles=subtitles)
    slug = (plan.get("project") or {}).get("slug") or "montaj"
    project_dir = target.parent / f"{slug}_efecte"
    try:
        with_effects = apply_effects(
            plan,
            base,
            target,
            project_dir=project_dir,
            options=normalized_effects,
        )
    finally:
        if base.exists():
            base.unlink()
        base_log = base.with_name(base.name + ".ffmpeg.log")
        if base_log.exists():
            base_log.unlink()

    return {
        **base_result,
        "output": str(target),
        "elapsed_seconds": round(time.perf_counter() - started, 2),
        "size_bytes": target.stat().st_size,
        "effects": {
            key: with_effects.get(key)
            for key in (
                "version",
                "project",
                "index",
                "output",
                "active",
                "options",
                "cues",
                "elapsed_seconds",
                "size_bytes",
            )
        },
    }


# --------------------------------------------------------------------------- final video


def default_final_output_path(
    video: str | Path,
    out: str | Path | None = None,
    name: str | None = None,
) -> Path:
    """Where the subtitled final video is written; the source is never replaced.

    Derived names always carry ``_subtitrari`` (e.g. ``colindatori-sc-96 final``
    -> ``colindatori-sc-96 final_subtitrari.mp4``). An explicit ``out`` file
    path is used as given; a directory gets the derived filename inside.
    """
    from .final import derived_output_stem, safe_output_name, suggest_output_label

    source = Path(video)
    label = safe_output_name(name, source.stem) if name else suggest_output_label(source)
    stem = derived_output_stem(label)
    if out:
        target = Path(out)
        if target.is_dir():
            return target / f"{stem}.mp4"
        if target.suffix.casefold() in {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}:
            return target
        return target.with_name(f"{target.name}.mp4")
    return source.with_name(f"{stem}.mp4")


def build_final_render_command(
    video: str | Path,
    out_path: str | Path,
    subtitles: str | Path,
    *,
    crf: int = 18,
    preset: str = "medium",
    audio_bitrate: str = "192k",
    audio_rate: int = 48000,
) -> list[str]:
    """FFmpeg command that burns an ASS file onto an existing final video."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FramaFluxError(
            "ffmpeg nu a fost găsit în PATH. Instalează FFmpeg și redeschide terminalul."
        )
    source = Path(video)
    subtitle_file = Path(subtitles)
    target = Path(out_path)
    if not source.is_file():
        raise FramaFluxError(f"Videoul final nu există: {source}")
    if not subtitle_file.is_file():
        raise FramaFluxError(
            f"Fișierul de subtitrări nu există: {subtitle_file}. "
            "Generează mai întâi subtitrările."
        )
    try:
        if target.resolve() == source.resolve():
            raise FramaFluxError(
                "Videoul final nu poate fi suprascris. Alege alt nume de ieșire."
            )
    except OSError:
        pass
    return [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(source),
        "-vf",
        f"ass={ffmpeg_filter_path(subtitle_file)}",
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-c:v",
        "libx264",
        "-preset",
        str(preset),
        "-crf",
        str(int(crf)),
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        str(audio_bitrate),
        "-ar",
        str(int(audio_rate)),
        "-ac",
        "2",
        "-movflags",
        "+faststart",
        str(target),
    ]


def build_subtitle_overlay(
    subtitles: str | Path,
    out_path: str | Path,
    *,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    duration: float,
) -> Path:
    """Transparent subtitle track (ProRes 4444 + alpha) for an NLE overlay.

    Premiere (and Resolve/FCP) import it as a normal clip on a track above the
    video, so the subtitles can be toggled, moved or blended - unlike burned
    subtitles. The text itself is still an image; the SRT sidecar stays the
    editable source.
    """
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FramaFluxError("ffmpeg nu a fost găsit în PATH.")
    ass_file = Path(subtitles)
    if not ass_file.is_file():
        raise FramaFluxError(f"Fișierul de subtitrări nu există: {ass_file}")
    seconds = float(duration)
    if seconds <= 0:
        raise FramaFluxError("Durata pentru stratul de subtitrare trebuie să fie pozitivă.")
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"color=c=black@0.0:s={int(width)}x{int(height)}:r={int(fps)}:d={seconds:.3f}",
        "-vf",
        f"format=yuva444p,ass={ffmpeg_filter_path(ass_file)}",
        "-an",
        "-c:v",
        "prores_ks",
        "-profile:v",
        "4444",
        "-pix_fmt",
        "yuva444p10le",
        "-t",
        f"{seconds:.3f}",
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
        raise FramaFluxError(f"Nu pot porni FFmpeg: {exc}") from exc
    if proc.returncode != 0 or not target.is_file() or target.stat().st_size == 0:
        tail = [line for line in (proc.stderr or "").strip().splitlines() if line.strip()][-3:]
        raise FramaFluxError(
            "Generarea stratului de subtitrare a eșuat: "
            + (" | ".join(tail) if tail else "fără detalii")
        )
    return target


def render_final_video(
    video: str | Path,
    subtitles: str | Path,
    out_path: str | Path | None = None,
    *,
    name: str | None = None,
    crf: int = 18,
    preset: str = "medium",
) -> dict[str, Any]:
    """Burn subtitles into a new MP4; the edited source video stays untouched."""
    source = Path(video)
    target = (
        Path(out_path)
        if out_path
        else default_final_output_path(source, name=name)
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_final_render_command(source, target, subtitles, crf=crf, preset=preset)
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
        raise FramaFluxError(f"Randarea finală a eșuat: {detail} (log: {log_path})")
    if log_path.exists():
        log_path.unlink()
    if not target.is_file() or target.stat().st_size == 0:
        raise FramaFluxError(f"FFmpeg nu a produs fișierul {target}.")
    return {
        "output": str(target),
        "source": str(source),
        "elapsed_seconds": round(time.perf_counter() - started, 2),
        "size_bytes": target.stat().st_size,
        "subtitles": str(subtitles),
    }
