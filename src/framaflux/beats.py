"""Analyze a soundtrack with librosa: BPM, beat grid and per-beat energy."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import brand
from .errors import FramaFluxError

DEFAULT_SR = 22050
FALLBACK_BPM = 120.0


def analyze_beats(music_path: str | Path, sr: int = DEFAULT_SR) -> dict[str, Any]:
    """Return BPM, beat times (seconds) and normalized per-beat energy."""
    path = Path(music_path)
    if not path.is_file():
        raise FramaFluxError(f"Piesa audio nu există: {path}")
    try:
        import librosa  # imported lazily so scan/doctor work without the beats extra
        import numpy as np
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise FramaFluxError(
            'librosa nu este instalat. Rulează: pip install -e ".[beats]"'
        ) from exc

    try:
        y, sample_rate = librosa.load(str(path), sr=sr, mono=True)
    except Exception as exc:
        raise FramaFluxError(f"Nu pot citi piesa audio {path.name}: {exc}") from exc

    if y is None or len(y) == 0:
        raise FramaFluxError(f"Piesa audio {path.name} este goală.")
    duration = float(len(y)) / float(sample_rate)
    if duration < 1.0:
        raise FramaFluxError(f"Piesa audio {path.name} este prea scurtă ({duration:.2f}s).")

    warnings: list[str] = []
    tempo_value = FALLBACK_BPM
    beat_times: list[float] = []
    try:
        tempo, beat_frames = librosa.beat.beat_track(y=y, sr=sample_rate)
        tempo_array = np.atleast_1d(np.asarray(tempo, dtype=float)).ravel()
        candidate = float(tempo_array[0]) if tempo_array.size else 0.0
        if 30.0 <= candidate <= 300.0:
            tempo_value = candidate
        frames = np.asarray(beat_frames, dtype=int).ravel()
        beat_times = [float(t) for t in librosa.frames_to_time(frames, sr=sample_rate)]
    except Exception as exc:  # noqa: BLE001  # pragma: no cover - depends on audio content
        warnings.append(f"Detecția bătăilor a eșuat ({exc}); folosesc o grilă uniformă.")

    beat_times = [round(t, 4) for t in beat_times if 0.0 <= t <= duration + 1e-6]
    # Remove possible duplicates from rounding.
    beat_times = sorted(set(beat_times))

    if len(beat_times) < 2:
        interval = 60.0 / tempo_value
        grid = []
        t = 0.0
        while t <= duration - interval * 0.25:
            grid.append(round(t, 4))
            t += interval
        beat_times = grid
        warnings.append(
            f"Prea puține bătăi detectate; am generat o grilă uniformă la {tempo_value:.1f} BPM."
        )

    # Per-beat RMS energy, normalized 0..1, to help future plans choose loud moments.
    rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=512)[0]
    rms_times = librosa.frames_to_time(np.arange(len(rms)), sr=sample_rate)
    energies: list[float] = []
    for i, start in enumerate(beat_times):
        if i + 1 < len(beat_times):
            end = beat_times[i + 1]
        else:
            step = start - beat_times[i - 1] if i > 0 else 60.0 / tempo_value
            end = min(duration, start + step)
        mask = (rms_times >= start) & (rms_times < max(end, start + 1e-3))
        energies.append(float(np.mean(rms[mask])) if np.any(mask) else 0.0)
    peak = max(energies) if energies else 0.0
    if peak > 0:
        energies = [round(e / peak, 4) for e in energies]
    else:
        energies = [0.0 for _ in energies]

    return {
        "file": str(path.resolve()),
        "duration": round(duration, 4),
        "sample_rate": int(sample_rate),
        "bpm": round(float(tempo_value), 2),
        "beat_count": len(beat_times),
        "beats": beat_times,
        "beat_energy": energies,
        "warnings": warnings,
    }


def print_beats(analysis: dict[str, Any]) -> None:
    beats = analysis["beats"]
    bpm_text = f"{analysis['bpm']:.2f}"
    brand.emit()
    brand.emit("  " + brand.bright("beats · analiza ritmului"))
    brand.emit("  " + brand.deep("-" * 58))
    brand.emit(f"  {'BPM':<14} {brand.gold(bpm_text)}")
    brand.emit(f"  {'Durată':<14} {analysis['duration']:.2f} s")
    brand.emit(f"  {'Bătăi':<14} {analysis['beat_count']}")
    if beats:
        brand.emit(f"  {'Prima bătaie':<14} {beats[0]:.3f} s")
        brand.emit(f"  {'Ultima bătaie':<14} {beats[-1]:.3f} s")
        preview = " ".join(f"{t:.2f}" for t in beats[:10])
        brand.emit(f"  {'Început grilă':<14} {brand.muted(preview + (' ...' if len(beats) > 10 else ''))}")
    for warning in analysis.get("warnings", []):
        brand.emit("  " + brand.warn("! " + warning))
    brand.emit()
