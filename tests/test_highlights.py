import pytest

np = pytest.importorskip("numpy")

from framaflux.highlights import analyze_folder_highlights, score_frames, window_score


def test_score_frames_prefers_lively_colorful_motion() -> None:
    height, width = 36, 64
    frames = np.zeros((4, height, width, 3), dtype=np.uint8)
    # Frame 0: dark, flat and lifeless.
    frames[0] = 8
    # Frames 1-3: bright, vivid and moving.
    yy, xx = np.mgrid[0:height, 0:width]
    for idx in (1, 2, 3):
        shift = idx * 4
        frames[idx, :, :, 0] = ((xx + shift) * 7 % 256).astype(np.uint8)
        frames[idx, :, :, 1] = ((yy * 9 + shift * 3) % 256).astype(np.uint8)
        frames[idx, :, :, 2] = (((xx + yy) * 5 + shift * 5) % 256).astype(np.uint8)

    scores = score_frames(frames)
    assert scores.shape == (4,)
    assert scores[0] < 0.35
    assert scores[1:].mean() > 0.45
    assert scores[1:].max() > scores[0]


def test_window_score_uses_only_requested_window() -> None:
    curve = {
        "fps": 4.0,
        "scores": [0.0, 0.0, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0],
    }
    assert window_score(curve, 0.5, 1.0) == pytest.approx(1.0)
    assert window_score(curve, 0.0, 0.5) == pytest.approx(0.0)
    assert window_score(curve, 5.0, 6.0) is None
    assert window_score(curve, 2.0, 2.0) is None
    assert window_score(None, 0.0, 1.0) is None


def test_analyze_folder_highlights_is_best_effort(tmp_path) -> None:
    clips = [
        {"file": "missing.mp4", "path": str(tmp_path / "missing.mp4")},
        {"file": "no-path.mp4"},
    ]
    assert analyze_folder_highlights(clips) == 0
    assert clips[0]["highlights"] is None
    assert clips[1]["highlights"] is None
