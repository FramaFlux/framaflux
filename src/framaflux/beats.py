"""Analyze a soundtrack with librosa: BPM, beat grid, energy, accents, novelty.

Beyond the beat grid, each beat gets three musical signals used by the
automatic cut selector:

- ``beat_onset`` / ``beat_peak``: attack / accent strength (percussion and
  note attacks, i.e. where a new note or rhythm hit lands);
- ``beat_energy``: RMS loudness of the beat window;
- ``beat_novelty``: how much melody, harmony, timbre and energy change between
  the few beats before and after it (section / phrase / chord changes).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import brand
from .errors import FramaFluxError

DEFAULT_SR = 22050
HOP_LENGTH = 512
FALLBACK_BPM = 120.0
NOVELTY_WINDOW = 4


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

    # Per-beat features aligned to the beat windows. All arrays share the same
    # frame grid (hop_length=512).
    onset_env = librosa.onset.onset_strength(y=y, sr=sample_rate, hop_length=HOP_LENGTH)
    rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=HOP_LENGTH)[0]
    mfcc = librosa.feature.mfcc(y=y, sr=sample_rate, n_mfcc=9, hop_length=HOP_LENGTH)
    chroma = librosa.feature.chroma_stft(y=y, sr=sample_rate, hop_length=HOP_LENGTH)
    centroid = librosa.feature.spectral_centroid(y=y, sr=sample_rate, hop_length=HOP_LENGTH)[0]

    frames = min(len(onset_env), len(rms), mfcc.shape[1], chroma.shape[1], len(centroid))
    onset_env = np.asarray(onset_env[:frames], dtype=float)
    rms = np.asarray(rms[:frames], dtype=float)
    mfcc = np.asarray(mfcc[:, :frames], dtype=float)
    chroma = np.asarray(chroma[:, :frames], dtype=float)
    centroid = np.asarray(centroid[:frames], dtype=float)
    frame_times = librosa.times_like(onset_env, sr=sample_rate, hop_length=HOP_LENGTH)

    beat_count = len(beat_times)
    step_default = 60.0 / tempo_value
    windows: list[tuple[float, float]] = []
    for i, start in enumerate(beat_times):
        if i + 1 < beat_count:
            end = beat_times[i + 1]
        else:
            step = start - beat_times[i - 1] if i > 0 else step_default
            end = min(duration, start + step)
        windows.append((start, max(end, start + 1e-3)))

    energies: list[float] = []
    beat_onset: list[float] = []
    beat_peak: list[float] = []
    feature_rows: list[list[float]] = []
    dim = 12 + 8 + 2
    for start, end in windows:
        a = int(np.searchsorted(frame_times, start, side="left"))
        b = int(np.searchsorted(frame_times, end, side="left"))
        if a >= frames:
            a = frames - 1
        if b <= a:
            b = min(frames, a + 1)
        energies.append(float(np.mean(rms[a:b])))
        beat_onset.append(float(np.mean(onset_env[a:b])))
        near_a = max(0, int(np.searchsorted(frame_times, start - 0.07, side="left")))
        near_b = min(frames, max(near_a + 1, int(np.searchsorted(frame_times, start + 0.09, side="left"))))
        beat_peak.append(float(np.max(onset_env[near_a:near_b])))
        row = [0.0] * dim
        row[0:12] = chroma[:, a:b].mean(axis=1).tolist()
        row[12:20] = mfcc[1:9, a:b].mean(axis=1).tolist()
        row[20] = float(np.mean(centroid[a:b])) / 1000.0
        row[21] = energies[-1] * 10.0
        feature_rows.append(row)

    matrix = np.asarray(feature_rows, dtype=float)
    if len(matrix) > 1:
        mean = matrix.mean(axis=0)
        std = matrix.std(axis=0)
        std[std < 1e-8] = 1.0
        z = (matrix - mean) / std
        novelty = np.zeros(len(matrix), dtype=float)
        for i in range(len(matrix)):
            left = z[max(0, i - NOVELTY_WINDOW) : i]
            right = z[i : i + NOVELTY_WINDOW]
            if len(left) and len(right):
                delta = right.mean(axis=0) - left.mean(axis=0)
                novelty[i] = float(np.linalg.norm(delta) / np.sqrt(dim))
        novelty = np.convolve(novelty, np.array([0.25, 0.5, 0.25]), mode="same")
        beat_novelty = [float(v) for v in novelty]
    else:
        beat_novelty = [0.0] * len(matrix)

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
        "beat_onset": [round(v, 4) for v in beat_onset],
        "beat_peak": [round(v, 4) for v in beat_peak],
        "beat_novelty": [round(v, 4) for v in beat_novelty],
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
