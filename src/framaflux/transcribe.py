"""Local speech transcription with faster-whisper (word-level timestamps).

Every clip is transcribed from its own audio, decoded through FFmpeg to 16 kHz
mono PCM. Results are cached per file (size + mtime + model + language), so
re-running subtitles after a style change is instant. Nothing leaves the
machine and the source clips are never modified.

faster-whisper is an optional dependency (``pip install -e ".[subtitles]"``).
On a machine without a usable CUDA runtime, transcription runs on the CPU in
int8 mode; the caller only sees the effective device in the summary.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .errors import FramaFluxError

DEFAULT_MODEL = "medium"
DEFAULT_LANGUAGE = "ro"
SAMPLE_RATE = 16000
CACHE_DIR = Path("output") / ".whisper"
MODELS = ("tiny", "base", "small", "medium", "large-v3", "large-v3-turbo")
# Romanian first; the rest cover the usual multilingual material. Whisper
# handles all of them with the same local weights.
LANGUAGES: dict[str, str] = {
    "ro": "Română",
    "en": "Engleză",
    "fr": "Franceză",
    "de": "Germană",
    "es": "Spaniolă",
    "it": "Italiană",
    "pt": "Portugheză",
    "nl": "Neerlandeză",
    "hu": "Maghiară",
    "el": "Greacă",
    "tr": "Turcă",
    "uk": "Ucraineană",
    "ru": "Rusă",
}
LANGUAGE_CHOICES = ("ro", "en", "fr", "de", "es", "it", "pt", "auto")


def normalize_language(value: str | None, *, default: str = DEFAULT_LANGUAGE) -> str:
    """Return a Whisper language code, or ``""`` for automatic detection."""
    raw = str(value if value is not None else default).strip().casefold()
    if raw in ("", "auto", "detect"):
        return ""
    if raw not in LANGUAGES:
        supported = ", ".join(LANGUAGES)
        raise FramaFluxError(
            f"Limba „{value}” nu este acceptată. Alege una dintre: {supported} sau auto."
        )
    return raw

_model_lock = threading.Lock()
_models: dict[tuple[str, str, str], Any] = {}
_resolved: dict[tuple[str, str, str], tuple[str, str]] = {}


def _ffmpeg_decode(path: Path) -> bytes:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FramaFluxError(
            "ffmpeg nu a fost găsit în PATH. Instalează FFmpeg și redeschide terminalul."
        )
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(SAMPLE_RATE),
        "-f",
        "s16le",
        "-",
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            timeout=300,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise FramaFluxError(f"Nu pot decoda audio din {path.name}: {exc}") from exc
    if proc.returncode != 0:
        stderr = (proc.stderr or b"").decode("utf-8", errors="replace")
        if "does not contain any stream" in stderr or "matches no streams" in stderr:
            return b""  # clip without an audio track: nothing to transcribe
        tail = stderr.strip().splitlines()[-1:] or ["eroare necunoscută"]
        raise FramaFluxError(f"Nu pot decoda audio din {path.name}: {tail[0]}")
    return proc.stdout or b""


def decode_audio(path: str | Path) -> Any:
    """Decode a media file to a 16 kHz mono float32 numpy array."""
    import numpy as np

    raw = _ffmpeg_decode(Path(path))
    if not raw:
        return np.zeros(0, dtype=np.float32)
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def _import_whisper() -> Any:
    try:
        from faster_whisper import WhisperModel  # type: ignore[import-not-found]
    except Exception as exc:  # pragma: no cover - depends on optional extra
        raise FramaFluxError(
            "Transcrierea locală are nevoie de faster-whisper. "
            'Rulează: pip install -e ".[subtitles]" (sau pip install faster-whisper).'
        ) from exc
    return WhisperModel


def load_model(
    model_name: str = DEFAULT_MODEL,
    device: str = "auto",
    compute_type: str = "auto",
) -> tuple[Any, str, str]:
    """Load (once) a Whisper model; auto tries CUDA then falls back to CPU int8."""
    if model_name not in MODELS:
        raise FramaFluxError(
            f"Model Whisper necunoscut: „{model_name}”. Alege: {', '.join(MODELS)}."
        )
    device = (device or "auto").strip().lower()
    compute_type = (compute_type or "auto").strip().lower()
    if device not in {"auto", "cpu", "cuda"}:
        raise FramaFluxError("Dispozitivul pentru transcriere trebuie auto, cpu sau cuda.")
    WhisperModel = _import_whisper()
    with _model_lock:
        key = (model_name, device, compute_type)
        if key in _models:
            used_device, used_compute = _resolved[key]
            return _models[key], used_device, used_compute
        attempts: list[tuple[str, str]] = []
        if device == "auto":
            attempts = [("cuda", "float16" if compute_type == "auto" else compute_type), ("cpu", "int8")]
        else:
            attempts = [(device, "int8" if device == "cpu" and compute_type == "auto" else ("float16" if compute_type == "auto" else compute_type))]
        errors: list[str] = []
        for attempt_device, attempt_compute in attempts:
            try:
                model = WhisperModel(model_name, device=attempt_device, compute_type=attempt_compute)
            except Exception as exc:  # noqa: BLE001 - CUDA can fail for many driver reasons
                errors.append(f"{attempt_device}/{attempt_compute}: {str(exc).splitlines()[-1]}")
                continue
            _models[key] = model
            _resolved[key] = (attempt_device, attempt_compute)
            return model, attempt_device, attempt_compute
        raise FramaFluxError(
            "Nu pot încărca modelul Whisper: " + " | ".join(errors)
        )


def transcribe_audio(
    model: Any,
    audio: Any,
    *,
    language: str | None = DEFAULT_LANGUAGE,
    vad: bool = True,
    beam_size: int = 5,
) -> dict[str, Any]:
    """Transcribe a float32 16 kHz array into text + word timestamps."""
    if len(audio) == 0:
        return {"text": "", "words": [], "duration": 0.0}
    try:
        with _model_lock:
            segments, info = model.transcribe(
                audio,
                language=language or None,
                beam_size=beam_size,
                vad_filter=vad,
                word_timestamps=True,
                condition_on_previous_text=False,
            )
            texts: list[str] = []
            words: list[dict[str, Any]] = []
            for segment in segments:
                texts.append(str(segment.text).strip())
                for word in segment.words or []:
                    raw = str(word.word)
                    start = round(float(word.start), 3)
                    end = max(start, round(float(word.end), 3))
                    words.append(
                        {
                            "start": start,
                            "end": end,
                            "text": raw,
                            "probability": round(float(getattr(word, "probability", 1.0)), 3),
                        }
                    )
        return {
            "text": " ".join(t for t in texts if t).strip(),
            "words": words,
            "duration": round(float(info.duration or (len(audio) / SAMPLE_RATE)), 3),
            "detected_language": getattr(info, "language", None) or language,
            "language_probability": round(float(getattr(info, "language_probability", 0.0) or 0.0), 3),
        }
    except FramaFluxError:
        raise
    except Exception as exc:
        raise FramaFluxError(f"Transcrierea a eșuat: {exc}") from exc


def _cache_key(path: Path, stat: Any, model_name: str, language: str, vad: bool) -> str:
    payload = "|".join(
        [
            str(path.resolve()),
            str(stat.st_size),
            str(stat.st_mtime_ns),
            model_name,
            language or "auto",
            "vad" if vad else "novad",
        ]
    )
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


def cache_file_for(
    path: str | Path,
    *,
    model: str = DEFAULT_MODEL,
    language: str = DEFAULT_LANGUAGE,
    vad: bool = True,
    cache_dir: str | Path = CACHE_DIR,
) -> Path:
    source = Path(path)
    key = _cache_key(source, source.stat(), model, language or "", vad)
    return Path(cache_dir) / f"{key}.json"


def transcribe_file(
    path: str | Path,
    *,
    model: str = DEFAULT_MODEL,
    language: str = DEFAULT_LANGUAGE,
    vad: bool = True,
    device: str = "auto",
    compute_type: str = "auto",
    cache_dir: str | Path = CACHE_DIR,
    on_loaded: Callable[[str, str, str, float], None] | None = None,
) -> dict[str, Any]:
    """Transcribe one media file with an on-disk cache (keyed on the file)."""
    source = Path(path)
    if not source.is_file():
        raise FramaFluxError(f"Fișierul de transcris nu există: {source}")
    if (language or "").strip().lower() in ("", "auto"):
        language = ""
    cache_path = cache_file_for(source, model=model, language=language, vad=vad, cache_dir=cache_dir)
    if cache_path.is_file():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and isinstance(cached.get("words"), list):
                cached["cached"] = True
                cached.setdefault("detected_language", language or None)
                cached.setdefault("language", language)
                cached.setdefault("model", model)
                cached.setdefault("vad", vad)
                return cached
        except (OSError, ValueError):
            pass

    started = time.perf_counter()
    whisper_model, used_device, used_compute = load_model(model, device, compute_type)
    if on_loaded is not None:
        on_loaded(model, used_device, used_compute, time.perf_counter() - started)
    audio = decode_audio(source)
    result = transcribe_audio(whisper_model, audio, language=language or None, vad=vad)
    detected_language = str(result.get("detected_language") or language or "") or None
    payload: dict[str, Any] = {
        "file": source.name,
        "path": str(source.resolve()),
        "duration": result["duration"],
        "language": language,
        "detected_language": detected_language,
        "language_probability": result.get("language_probability"),
        "model": model,
        "device": used_device,
        "compute_type": used_compute,
        "vad": vad,
        "text": result["text"],
        "words": result["words"],
    }
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        temp = cache_path.with_suffix(".tmp")
        temp.write_text(
            json.dumps({"file": payload["file"], "duration": payload["duration"], "language": language, "detected_language": detected_language, "model": model, "vad": vad, "text": payload["text"], "words": payload["words"]}, ensure_ascii=False),
            encoding="utf-8",
        )
        temp.replace(cache_path)
    except OSError:
        pass  # cache is an optimization only
    payload["cached"] = False
    return payload
