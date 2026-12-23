import copy

import pytest

from framaflux.config import DEFAULT_CONFIG
from framaflux.errors import FramaFluxError
from framaflux.plan import build_plan, slugify
from framaflux.scan import parse_recorded_at


def make_scan(
    durations: list[float],
    folder: str = r"C:\media\clips",
    recorded: list[str | None] | None = None,
    highlights: list[dict | None] | None = None,
) -> dict:
    clips = []
    for i, d in enumerate(durations):
        recorded_at = recorded[i] if recorded and i < len(recorded) else None
        clip = {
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
        if recorded_at is not None:
            parsed = parse_recorded_at(recorded_at)
            assert parsed is not None
            clip["recorded_at"], clip["recorded_at_ts"] = parsed
        if highlights and i < len(highlights) and highlights[i] is not None:
            clip["highlights"] = highlights[i]
        clips.append(clip)
    return {"folder": folder, "clip_count": len(clips), "clips": clips}


def make_beats(
    interval: float,
    total: float,
    start: float = 0.5,
    accents: set[int] | None = None,
) -> dict:
    beats: list[float] = []
    t = start
    while t <= total + 1e-9:
        beats.append(round(t, 4))
        t += interval
    accent = accents or set()
    return {
        "file": r"C:\media\music.wav",
        "duration": total,
        "sample_rate": 22050,
        "bpm": round(60.0 / interval, 2),
        "beat_count": len(beats),
        "beats": beats,
        "beat_energy": [1.0 if i in accent else 0.4 for i in range(len(beats))],
        "beat_onset": [1.0 if i in accent else 0.1 for i in range(len(beats))],
        "beat_peak": [1.0 if i in accent else 0.1 for i in range(len(beats))],
        "beat_novelty": [1.0 if i in accent else 0.2 for i in range(len(beats))],
        "warnings": [],
    }


def base_cfg(
    target: float = 10.0,
    every: int = 2,
    tolerance: float = 1.0,
    cut_mode: str = "fixed",
) -> dict:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["timeline"]["target_duration"] = target
    cfg["timeline"]["cut_mode"] = cut_mode
    cfg["timeline"]["cut_every_beats"] = every
    cfg["timeline"]["order"] = "folder"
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
    with pytest.raises(FramaFluxError, match="(?i)ordinea"):
        build_plan(make_scan([6.0]), make_beats(0.5, 20.0), cfg)


def test_unknown_cut_mode_is_rejected() -> None:
    cfg = base_cfg()
    cfg["timeline"]["cut_mode"] = "random"
    with pytest.raises(FramaFluxError, match="(?i)modul de tăiere"):
        build_plan(make_scan([6.0]), make_beats(0.5, 20.0), cfg)


def test_slugify_handles_romanian_diacritics() -> None:
    assert slugify("Filmări Vară 2026!") == "filmari-vara-2026"
    assert slugify("") == "montaj"
    assert slugify("***") == "montaj"


def test_music_mode_picks_accented_beats_with_varied_spacing() -> None:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["timeline"].update(
        {
            "target_duration": 12.0,
            "duration_tolerance": 1.5,
            "order": "folder",
            "min_clip_seconds": 0.5,
            "max_clip_seconds": 5.0,
        }
    )
    assert cfg["timeline"]["cut_mode"] == "music"
    scan = make_scan([6.0, 6.5, 7.0, 6.2, 6.8, 7.0, 6.4, 6.6])
    accents = {3, 9, 15, 21}
    beats = make_beats(0.5, 30.0, accents=accents)

    plan = build_plan(scan, beats, cfg, name="Muzică")
    again = build_plan(scan, beats, cfg, name="Muzică")
    assert plan == again

    diag = plan["diagnostics"]
    assert plan["timeline"]["cut_mode"] == "music"
    assert diag["used_cut_mode"] == "music"
    assert diag["cut_fallback"] is False
    assert 10.5 <= plan["timeline"]["duration"] <= 13.5
    assert diag["cuts_on_beat"] == diag["cuts"] == len(plan["segments"]) - 1

    cut_indices = [seg["cut_beat_index"] for seg in plan["segments"][1:]]
    assert accents <= set(cut_indices)
    spacing = diag["cut_spacing_beats"]
    assert len(spacing) == len(plan["segments"])
    assert len(set(spacing)) >= 2
    assert diag["cut_spacing_min"] < diag["cut_spacing_max"]
    for seg in plan["segments"][1:]:
        if seg["cut_beat_index"] in accents:
            assert seg["cut_salience"] > 0.8
            assert seg["cut_reason"] in {"accent", "schimbare", "accent + schimbare"}


def test_music_mode_falls_back_to_fixed_when_no_end_fits_window() -> None:
    cfg = base_cfg(target=5.0, every=2, tolerance=0.05, cut_mode="music")
    scan = make_scan([6.0, 6.0, 6.0])
    beats = make_beats(interval=1.0, total=10.0, start=0.5)
    plan = build_plan(scan, beats, cfg)

    diag = plan["diagnostics"]
    assert diag["cut_mode"] == "music"
    assert diag["used_cut_mode"] == "fixed"
    assert diag["cut_fallback"] is True
    assert any("rezervă" in warning for warning in diag["warnings"])


def test_chronological_order_uses_recording_timestamps() -> None:
    scan = make_scan(
        [6.0, 6.0, 6.0, 6.0],
        recorded=[
            "2026-12-16T08:30:00Z",
            "2026-12-16T07:59:05Z",
            "2026-12-16T08:20:00Z",
            "2026-12-16T08:05:00Z",
        ],
    )
    cfg = base_cfg(target=10.0, every=2, tolerance=1.0)
    cfg["timeline"]["order"] = "chronological"
    plan = build_plan(scan, make_beats(0.5, 20.0), cfg)

    expected = ["clip02.mp4", "clip04.mp4", "clip03.mp4", "clip01.mp4"]
    assert plan["clips"]["order"] == expected
    assert [seg["clip"] for seg in plan["segments"][:4]] == expected
    assert plan["timeline"]["order"] == "chronological"
    diag = plan["diagnostics"]
    assert diag["order_requested"] == "chronological"
    assert diag["order_used"] == "chronological"
    assert diag["clips_with_recorded_time"] == 4
    assert not any("dată de filmare" in warning for warning in diag["warnings"])


def test_chronological_order_puts_untimed_clips_last_or_falls_back_to_folder() -> None:
    cfg = base_cfg(target=10.0, every=2, tolerance=1.0)
    cfg["timeline"]["order"] = "chronological"

    partial = make_scan(
        [6.0, 6.0, 6.0],
        recorded=[None, "2026-12-16T08:00:00Z", "2026-12-16T07:00:00Z"],
    )
    plan = build_plan(partial, make_beats(0.5, 20.0), cfg)
    assert plan["clips"]["order"] == ["clip03.mp4", "clip02.mp4", "clip01.mp4"]
    assert plan["diagnostics"]["clips_with_recorded_time"] == 2
    assert any("nu au dată de filmare" in warning for warning in plan["diagnostics"]["warnings"])

    untimed = make_scan([6.0, 6.0])
    fallback = build_plan(untimed, make_beats(0.5, 20.0), cfg)
    assert fallback["clips"]["order"] == ["clip01.mp4", "clip02.mp4"]
    assert fallback["diagnostics"]["order_used"] == "folder"
    assert fallback["timeline"]["order"] == "folder"
    assert any("ordinea din folder" in warning for warning in fallback["diagnostics"]["warnings"])


def test_plan_prefers_highlighted_windows_away_from_clip_edges() -> None:
    scores = [0.05] * 24
    scores[6:10] = [0.55, 0.6, 0.6, 0.55]
    scores[10:15] = [0.85, 0.95, 1.0, 0.95, 0.85]
    scores[15:19] = [0.5, 0.45, 0.4, 0.35]
    curve = {
        "fps": 4.0,
        "frame_count": 24,
        "scores": scores,
        "max_score": 1.0,
        "mean_score": round(sum(scores) / len(scores), 4),
    }
    scan = make_scan([6.0, 6.0], highlights=[curve, curve])
    cfg = base_cfg(target=8.0, every=2, tolerance=1.0)
    plan = build_plan(scan, make_beats(0.5, 20.0), cfg)
    diag = plan["diagnostics"]

    assert diag["highlighted_clips"] == 2
    assert diag["average_interest"] is not None and diag["average_interest"] >= 0.75
    for seg in plan["segments"]:
        assert seg["source_interest"] is not None
        assert seg["source_in"] >= 0.4
        assert seg["source_out"] <= seg["clip_duration"] - 0.4
    in_points = [seg["source_in"] for seg in plan["segments"] if seg["clip"] == "clip01.mp4"]
    assert len(in_points) >= 2
    assert len(set(in_points)) == len(in_points)


def test_manual_clip_order_is_exact_and_validated() -> None:
    scan = make_scan([6.0, 6.0, 6.0])
    cfg = base_cfg(target=6.0, every=2, tolerance=1.0)
    cfg["timeline"]["clip_order"] = ["clip03.mp4", "clip01.mp4"]
    plan = build_plan(scan, make_beats(0.5, 20.0), cfg)
    assert plan["clips"]["manual_order"] is True
    assert plan["clips"]["order"] == ["clip03.mp4", "clip01.mp4"]
    assert [seg["clip"] for seg in plan["segments"][:2]] == ["clip03.mp4", "clip01.mp4"]
    assert plan["timeline"]["order"] == "manual"
    assert any("nu au fost alese manual" in w for w in plan["diagnostics"]["warnings"])

    # Repeats are collapsed with a warning; unknown names are a hard error.
    cfg["timeline"]["clip_order"] = ["clip02.mp4", "clip02.mp4"]
    repeated = build_plan(scan, make_beats(0.5, 20.0), cfg)
    assert repeated["clips"]["order"] == ["clip02.mp4"]
    assert any("de mai multe ori" in w for w in repeated["diagnostics"]["warnings"])

    cfg["timeline"]["clip_order"] = ["clip02.mp4", "lipsa.mp4"]
    with pytest.raises(FramaFluxError, match="nu există în folder"):
        build_plan(scan, make_beats(0.5, 20.0), cfg)

    from framaflux.cli import build_parser

    args = build_parser().parse_args(
        ["plan", "clips", "--music", "song.mp3", "--clip-order", "b.mp4,a.mp4"]
    )
    assert args.clip_order == "b.mp4,a.mp4"


def _non_overlapping(windows: list[tuple[float, float]]) -> bool:
    import itertools

    ordered = sorted(windows)
    return all(later[0] >= earlier[1] - 1e-6 for earlier, later in itertools.pairwise(ordered))


def test_one_continuous_video_is_cut_into_distinct_pieces() -> None:
    # A single 40 s filming: the plan must take different, non-overlapping parts.
    curve = make_curve(0.8, frames=160)
    scan = make_scan([40.0], highlights=[curve])
    cfg = base_cfg(target=10.0, every=2, tolerance=1.0)
    plan = build_plan(scan, make_beats(0.5, 20.0), cfg)

    assert len(plan["segments"]) >= 4
    assert {seg["clip"] for seg in plan["segments"]} == {"clip01.mp4"}
    windows = [(seg["source_in"], seg["source_out"]) for seg in plan["segments"]]
    assert len(set(windows)) == len(windows)
    assert _non_overlapping(windows)
    # The target clip count is meaningless for one continuous video.
    single_cfg = base_cfg(target=10.0, every=2, tolerance=1.0)
    single_cfg["timeline"]["target_clips"] = 5
    single = build_plan(scan, make_beats(0.5, 20.0), single_cfg)
    assert single["clips"]["selected_count"] == 1
    assert any("video continuu" in w for w in single["diagnostics"]["warnings"])


def test_several_long_videos_share_the_montage_without_repeats() -> None:
    scans = [40.0, 30.0, 25.0]
    curves = [make_curve(0.7, frames=160), make_curve(0.6, frames=120), make_curve(0.5, frames=100)]
    scan = make_scan(scans, highlights=curves)
    cfg = base_cfg(target=12.0, every=2, tolerance=1.0)
    plan = build_plan(scan, make_beats(0.5, 20.0), cfg)

    assert len(plan["segments"]) >= 6
    assert len({seg["clip"] for seg in plan["segments"]}) == 3
    for name in ("clip01.mp4", "clip02.mp4", "clip03.mp4"):
        windows = [
            (seg["source_in"], seg["source_out"]) for seg in plan["segments"] if seg["clip"] == name
        ]
        assert len(windows) >= 2
        assert _non_overlapping(windows)


def make_curve(level: float, frames: int = 24) -> dict:
    return {
        "fps": 4.0,
        "frame_count": frames,
        "scores": [level] * frames,
        "max_score": level,
        "mean_score": level,
    }


def test_target_clips_selects_most_interesting_in_chronological_order() -> None:
    levels = [0.20, 0.95, 0.30, 0.80, 0.70, 0.10, 0.90, 0.60]
    recorded = [
        "2026-12-16T08:00:00Z",
        "2026-12-16T08:50:00Z",
        "2026-12-16T08:10:00Z",
        "2026-12-16T08:20:00Z",
        "2026-12-16T08:30:00Z",
        "2026-12-16T08:40:00Z",
        "2026-12-16T08:05:00Z",
        "2026-12-16T08:15:00Z",
    ]
    scan = make_scan(
        [6.0] * 8,
        recorded=recorded,
        highlights=[make_curve(level) for level in levels],
    )
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["timeline"].update(
        {
            "target_duration": 10.0,
            "duration_tolerance": 2.0,
            "order": "chronological",
            "target_clips": 4,
            "min_clip_seconds": 0.5,
            "max_clip_seconds": 5.0,
        }
    )
    plan = build_plan(scan, make_beats(0.5, 30.0), cfg, name="Selecție")

    assert plan["clips"]["count"] == 8
    assert plan["clips"]["selected_count"] == 4
    assert plan["clips"]["order"] == [
        "clip01.mp4",
        "clip07.mp4",
        "clip03.mp4",
        "clip08.mp4",
        "clip04.mp4",
        "clip05.mp4",
        "clip06.mp4",
        "clip02.mp4",
    ]
    expected = ["clip07.mp4", "clip04.mp4", "clip05.mp4", "clip02.mp4"]
    assert plan["clips"]["selected"] == expected
    assert [seg["clip"] for seg in plan["segments"]] == expected

    diag = plan["diagnostics"]
    assert diag["selection_applied"] is True
    assert diag["target_clips"] == 4
    assert diag["selected_clips"] == 4
    assert diag["available_clips"] == 8
    assert diag["unique_clips_used"] == 4
    assert diag["repeated_uses"] == 0
    assert diag["cuts_on_beat"] == diag["cuts"] == 3
    assert 8.0 <= plan["timeline"]["duration"] <= 12.0
    assert not any("prea scurte" in warning for warning in diag["warnings"])


def test_target_clips_skips_short_clips_and_fills_unanalyzed_last() -> None:
    scan = make_scan(
        [6.0, 6.0, 6.0, 0.3, 6.0],
        highlights=[make_curve(0.3), None, make_curve(0.9), make_curve(1.0), None],
    )
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["timeline"].update(
        {
            "target_duration": 10.0,
            "duration_tolerance": 2.0,
            "order": "folder",
            "target_clips": 3,
        }
    )
    plan = build_plan(scan, make_beats(0.5, 30.0), cfg)
    assert plan["clips"]["selected"] == ["clip01.mp4", "clip02.mp4", "clip03.mp4"]
    assert [seg["clip"] for seg in plan["segments"]] == [
        "clip01.mp4",
        "clip02.mp4",
        "clip03.mp4",
    ]
    warnings = plan["diagnostics"]["warnings"]
    assert any("1 clip este prea scurt" in warning for warning in warnings)
    assert any("1 clip fără analiză de interes" in warning for warning in warnings)
    assert plan["diagnostics"]["selected_clips"] == 3


def test_target_clips_over_source_count_is_capped_with_warning() -> None:
    scan = make_scan([6.0, 6.0, 6.0], highlights=[make_curve(0.5)] * 3)
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["timeline"].update(
        {"target_duration": 10.0, "duration_tolerance": 2.0, "order": "folder", "target_clips": 5}
    )
    plan = build_plan(scan, make_beats(0.5, 30.0), cfg)
    assert plan["clips"]["count"] == 3
    assert plan["clips"]["selected_count"] == 3
    assert plan["clips"]["selected"] == ["clip01.mp4", "clip02.mp4", "clip03.mp4"]
    assert any("Ai cerut 5 clipuri" in warning for warning in plan["diagnostics"]["warnings"])


def test_invalid_target_clips_is_rejected() -> None:
    scan = make_scan([6.0, 6.0])
    beats = make_beats(0.5, 20.0)
    for invalid in (-1, 1.5, True, "multi"):
        cfg = base_cfg(target=10.0)
        cfg["timeline"]["target_clips"] = invalid
        with pytest.raises(FramaFluxError, match="Numărul țintă de clipuri"):
            build_plan(scan, beats, cfg)


def test_music_mode_respects_each_clip_duration_capacity() -> None:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["timeline"].update(
        {
            "target_duration": 12.0,
            "duration_tolerance": 1.5,
            "order": "folder",
            "min_clip_seconds": 0.5,
            "max_clip_seconds": 5.0,
        }
    )
    scan = make_scan([1.5, 6.0, 6.0, 6.0])
    beats = make_beats(0.5, 30.0, accents={5, 11, 17, 23})
    plan = build_plan(scan, beats, cfg)

    assert plan["diagnostics"]["used_cut_mode"] == "music"
    assert plan["diagnostics"]["cut_fallback"] is False
    first = plan["segments"][0]
    assert first["clip"] == "clip01.mp4"
    assert first["duration"] <= 1.5 + 1e-6
    for seg in plan["segments"]:
        assert seg["duration"] <= seg["clip_duration"] + 1e-6
