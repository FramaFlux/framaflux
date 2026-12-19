import copy

import pytest

from framaflux.config import DEFAULT_CONFIG
from framaflux.errors import FramaFluxError
from framaflux.plan import build_plan, slugify


def make_scan(durations: list[float], folder: str = r"C:\media\clips") -> dict:
    return {
        "folder": folder,
        "clip_count": len(durations),
        "clips": [
            {
                "file": f"clip{i + 1:02d}.mp4",
                "path": folder + rf"\clip{i + 1:02d}.mp4",
                "duration": d,
                "width": 1920,
                "height": 1080,
                "fps": 30.0,
                "rotation": 0,
                "video_codec": "h264",
                "pix_fmt": "yuv420p",
                "has_audio": False,
                "audio_codec": "",
            }
            for i, d in enumerate(durations)
        ],
    }


def make_beats(interval: float, total: float, start: float = 0.5) -> dict:
    beats: list[float] = []
    t = start
    while t <= total + 1e-9:
        beats.append(round(t, 4))
        t += interval
    return {
        "file": r"C:\media\music.wav",
        "duration": total,
        "sample_rate": 22050,
        "bpm": round(60.0 / interval, 2),
        "beat_count": len(beats),
        "beats": beats,
        "beat_energy": [0.5] * len(beats),
        "warnings": [],
    }


def base_cfg(target: float = 10.0, every: int = 2, tolerance: float = 1.0) -> dict:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["timeline"]["target_duration"] = target
    cfg["timeline"]["cut_every_beats"] = every
    cfg["timeline"]["duration_tolerance"] = tolerance
    cfg["timeline"]["min_clip_seconds"] = 0.5
    cfg["timeline"]["max_clip_seconds"] = 5.0
    return cfg


def test_plan_aligns_every_cut_to_a_beat() -> None:
    scan = make_scan([6.0, 6.0, 6.0, 6.0])
    beats = make_beats(interval=0.5, total=20.0)
    plan = build_plan(scan, beats, base_cfg(target=10.0), name="demo")

    timeline = plan["timeline"]
    assert 9.0 <= timeline["duration"] <= 11.0
    assert timeline["duration"] == pytest.approx(plan["segments"][-1]["timeline_end"], abs=1e-4)
    assert plan["segments"][0]["timeline_start"] == 0.0

    beats_set = set(beats["beats"])
    total_frames = 0
    for seg in plan["segments"]:
        total_frames += seg["frames"]
        assert seg["frames"] == seg["end_frame"] - seg["start_frame"]
        assert seg["duration"] == pytest.approx(seg["frames"] / 30.0, abs=1e-4)
        assert seg["source_out"] <= seg["clip_duration"] + 1e-6
        assert 0 <= seg["source_in"] < seg["source_out"]
        if seg["index"] > 1:
            assert seg["on_beat"] is True
            assert seg["cut_beat_time"] in beats_set
            assert abs(seg["timeline_start"] - seg["cut_beat_time"]) <= 1 / 30 + 1e-6
            assert abs(seg["timeline_start"] - seg["cut_beat_time"]) <= 0.5 / 30 + 1e-3
    assert total_frames == timeline["total_frames"]
    assert total_frames == timeline["end_frame"]

    diag = plan["diagnostics"]
    assert diag["segments"] == len(plan["segments"])
    assert diag["cuts"] == len(plan["segments"]) - 1
    assert diag["cuts_on_beat"] == diag["cuts"]
    assert diag["on_beat_ratio"] == 1.0
    assert diag["unique_clips_used"] == 4
    assert diag["repeated_uses"] == len(plan["segments"]) - 4


def test_plan_is_deterministic() -> None:
    scan = make_scan([7.0, 6.5, 6.8, 6.2, 7.0])
    beats = make_beats(interval=0.6, total=30.0, start=0.3)
    first = build_plan(scan, beats, base_cfg(target=12.0, tolerance=2.0))
    second = build_plan(scan, beats, base_cfg(target=12.0, tolerance=2.0))
    assert first == second


def test_repeated_clip_uses_different_in_points() -> None:
    scan = make_scan([6.0, 6.0])
    beats = make_beats(interval=0.5, total=20.0)
    plan = build_plan(scan, beats, base_cfg(target=10.0))
    in_points = [s["source_in"] for s in plan["segments"] if s["clip"] == "clip01.mp4"]
    assert len(in_points) >= 2
    assert len(set(in_points)) == len(in_points)


def test_plan_uses_folder_order_cyclically() -> None:
    scan = make_scan([6.0, 6.0, 6.0])
    beats = make_beats(interval=0.5, total=20.0)
    plan = build_plan(scan, beats, base_cfg(target=5.0))
    names = [s["clip"] for s in plan["segments"]]
    assert names == ["clip01.mp4", "clip02.mp4", "clip03.mp4", "clip01.mp4", "clip02.mp4", "clip03.mp4"][: len(names)]


def test_clip_shorter_than_beat_span_is_rejected() -> None:
    scan = make_scan([0.8, 0.8, 0.8])
    beats = make_beats(interval=1.0, total=10.0, start=0.5)
    cfg = base_cfg(target=6.0, every=2, tolerance=1.0)
    with pytest.raises(FramaFluxError, match="prea scurt"):
        build_plan(scan, beats, cfg)


def test_duration_window_picks_end_near_target() -> None:
    scan = make_scan([7.0] * 8)
    beats = make_beats(interval=0.5, total=70.0)
    cfg = base_cfg(target=60.0, tolerance=5.0)
    plan = build_plan(scan, beats, cfg)
    assert 55.0 <= plan["timeline"]["duration"] <= 65.0
    assert plan["timeline"]["target_duration"] == 60.0
    assert plan["diagnostics"]["cuts_on_beat"] == plan["diagnostics"]["cuts"]
    assert plan["diagnostics"]["bpm"] == pytest.approx(120.0)


def test_short_soundtrack_produces_warning_instead_of_crash() -> None:
    scan = make_scan([7.0] * 6)
    beats = make_beats(interval=0.5, total=20.0)
    cfg = base_cfg(target=60.0, tolerance=5.0)
    plan = build_plan(scan, beats, cfg)
    assert plan["timeline"]["duration"] <= 20.0
    assert any("sub fereastra" in w for w in plan["diagnostics"]["warnings"])


def test_unknown_order_is_rejected() -> None:
    cfg = base_cfg()
    cfg["timeline"]["order"] = "energy"
    with pytest.raises(FramaFluxError, match="ordinea"):
        build_plan(make_scan([6.0]), make_beats(0.5, 20.0), cfg)


def test_slugify_handles_romanian_diacritics() -> None:
    assert slugify("Filmări Vară 2026!") == "filmari-vara-2026"
    assert slugify("") == "montaj"
    assert slugify("***") == "montaj"
