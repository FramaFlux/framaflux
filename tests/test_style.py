"""Tests for the Reel style profile: measurements, merging, config application, CLI."""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from framaflux.cli import main
from framaflux.config import DEFAULT_CONFIG
from framaflux.errors import FramaFluxError
from framaflux.plan import build_plan
from framaflux.style import (
    analyze_reel,
    analyze_reels,
    apply_style_to_config,
    describe_style,
    detect_scene_cuts,
    flash_rate,
    frame_features,
    load_style,
    merge_profiles,
    motion_score,
    palette_from_frames,
    sample_frames,
    save_style,
    shot_durations,
    summarize_shots,
)

HAS_FFMPEG = shutil.which("ffmpeg") is not None
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="FFmpeg lipsește")


def _profile(**overrides) -> dict:
    base = {
        "file": "reel.mp4",
        "duration": 20.0,
        "width": 1080,
        "height": 1920,
        "aspect": "9:16",
        "fps": 30.0,
        "bpm": 120.0,
        "shots": {
            "count": 40,
            "median": 0.8,
            "mean": 0.9,
            "min": 0.2,
            "max": 2.4,
            "fast_ratio": 0.6,
            "cuts_per_second": 1.95,
        },
        "motion": 0.1,
        "brightness": 0.4,
        "flash_rate": 0.5,
        "palette": ["#D4AF37", "#0B0A08"],
    }
    base.update(overrides)
    return base


def _red_frame(size: int = 16) -> bytes:
    return bytes([255, 0, 0] * (size * size))


def _black_frame(size: int = 16) -> bytes:
    return bytes([0, 0, 0] * (size * size))


# --------------------------------------------------------------------------- pure measurements


def test_shot_durations_and_summary() -> None:
    assert shot_durations([1.0, 2.0], 3.0) == [1.0, 1.0, 1.0]
    # Out-of-range, duplicated and too-close cuts are ignored.
    assert shot_durations([0.0, 0.01, 1.0, 1.0, 5.0, 2.99], 3.0) == [1.0, 2.0]
    assert shot_durations([], 2.5) == [2.5]

    summary = summarize_shots([0.5, 1.0, 2.0, 0.5])
    assert summary["count"] == 4
    assert summary["median"] == 0.75
    assert summary["min"] == 0.5 and summary["max"] == 2.0
    assert summary["fast_ratio"] == 0.5  # 2 of 4 shots are under 1s
    assert summary["cuts_per_second"] == pytest.approx(3 / 4.0, abs=1e-4)
    empty = summarize_shots([])
    assert empty["count"] == 0 and empty["median"] is None


def test_frame_features_motion_and_flashes() -> None:
    red = frame_features(_red_frame())
    assert red["brightness"] == pytest.approx(0.2126, abs=0.002)
    assert red["saturation"] == 1.0
    assert red["dominant"].startswith("#F0")
    black = frame_features(_black_frame())
    assert black["brightness"] == 0.0
    assert frame_features(b"")["dominant"] == "#000000"

    assert motion_score([_black_frame(), _black_frame()]) == 0.0
    assert motion_score([_black_frame(), _red_frame()]) > 0.1
    assert motion_score([]) == 0.0

    assert flash_rate([0.2, 0.9, 0.2, 0.2, 0.9, 0.2], fps=6) == pytest.approx(2.0)
    assert flash_rate([0.3, 0.31, 0.3], fps=6) == 0.0
    assert flash_rate([], fps=6) == 0.0

    palette = palette_from_frames([_red_frame(), _red_frame(), _black_frame()])
    assert palette[0].startswith("#F0") and len(palette) == 2


# --------------------------------------------------------------------------- merge and apply


def test_merge_profiles_combines_references() -> None:
    first = _profile(bpm=120.0, motion=0.1, flash_rate=0.4)
    second = _profile(
        file="reel2.mp4",
        bpm=125.0,
        motion=0.2,
        flash_rate=0.6,
        aspect="9:16",
        palette=["#FFFFFF", "#D4AF37"],
    )
    merged = merge_profiles([first, second])
    assert merged["version"] == 1
    assert merged["count"] == 2
    assert merged["aspect"] == "9:16"
    assert (merged["width"], merged["height"]) == (1080, 1920)
    assert merged["bpm"] == pytest.approx(122.5)
    assert merged["beat_seconds"] == pytest.approx(60 / 122.5, abs=1e-3)
    assert merged["motion"] == pytest.approx(0.15)
    assert merged["shots"]["median"] == pytest.approx(0.8)
    # The palette keeps the colour seen in both references first.
    assert merged["palette"][0] == "#D4AF37"
    assert any("Captions" in note for note in merged["notes"])

    horizontal = merge_profiles([_profile(aspect="16:9", width=1920, height=1080)])
    assert (horizontal["width"], horizontal["height"]) == (1920, 1080)
    with pytest.raises(FramaFluxError, match="niciun Reel"):
        merge_profiles([])


def test_apply_style_to_config_sets_format_pacing_and_effects() -> None:
    profile = merge_profiles([_profile()])
    cfg = apply_style_to_config(copy.deepcopy(DEFAULT_CONFIG), profile)
    assert (cfg["project"]["width"], cfg["project"]["height"]) == (1080, 1920)
    assert cfg["project"]["aspect"] == "9:16"
    assert cfg["timeline"]["cut_mode"] == "music"
    assert cfg["timeline"]["min_clip_seconds"] == pytest.approx(0.48)
    assert cfg["timeline"]["max_clip_seconds"] == pytest.approx(1.44)
    # 0.8s shot at 120 BPM (0.5s beat) -> ~2 beats between cuts.
    assert cfg["timeline"]["cut_every_beats"] == 2
    effects = cfg["effects"]
    assert effects["enabled"] is True
    assert effects["flash"]["enabled"] is True
    # 0.5 flashes/s at 0.5s per beat -> one flash every 4 beats.
    assert effects["flash"]["every_beats"] == 4
    assert effects["zoom"]["scale"] == pytest.approx(1.06)
    assert effects["title"]["duration"] == pytest.approx(1.6)
    assert cfg["style_profile"] is profile

    calm = merge_profiles([_profile(flash_rate=0.0, motion=0.0)])
    calm_cfg = apply_style_to_config(copy.deepcopy(DEFAULT_CONFIG), calm)
    assert calm_cfg["effects"]["flash"]["enabled"] is False
    assert calm_cfg["effects"]["zoom"]["enabled"] is False

    # A reference with no cuts (median = whole video) must not create huge segments.
    no_cuts = merge_profiles(
        [
            _profile(
                shots={"count": 1, "median": 44.5, "mean": 44.5, "min": 44.5, "max": 44.5, "fast_ratio": 0.0, "cuts_per_second": 0.0},
            )
        ]
    )
    clamped = apply_style_to_config(copy.deepcopy(DEFAULT_CONFIG), no_cuts)
    assert clamped["timeline"]["min_clip_seconds"] == DEFAULT_CONFIG["timeline"]["min_clip_seconds"]
    assert clamped["timeline"]["max_clip_seconds"] == DEFAULT_CONFIG["timeline"]["max_clip_seconds"]
    assert clamped["effects"]["title"]["duration"] == DEFAULT_CONFIG["effects"]["title"]["duration"]

    # The profile travels into the plan so a plan stays reproducible.
    folder = Path(".")
    scan = {
        "folder": str(folder),
        "clip_count": 2,
        "clips": [
            {
                "file": f"clip{i}.mp4",
                "duration": 6.0,
                "width": 1080,
                "height": 1920,
                "fps": 30.0,
                "has_audio": False,
            }
            for i in (1, 2)
        ],
    }
    beats = {
        "file": "song.mp3",
        "duration": 20.0,
        "bpm": 120.0,
        "beats": [round(0.5 + 0.5 * i, 3) for i in range(40)],
        "beat_energy": [0.5] * 40,
    }
    plan = build_plan(scan, beats, cfg, name="Stil")
    assert plan["style"]["aspect"] == "9:16"
    assert plan["project"]["aspect"] == "9:16"


def test_style_files_roundtrip_and_validation(tmp_path: Path) -> None:
    profile = merge_profiles([_profile()])
    target = save_style(profile, tmp_path / "style.json")
    assert target.is_file()
    loaded = load_style(target)
    assert loaded["aspect"] == profile["aspect"]
    assert "9:16" in describe_style(loaded)
    assert "BPM" in describe_style(loaded)

    with pytest.raises(FramaFluxError, match="nu există"):
        load_style(tmp_path / "missing.json")
    broken = tmp_path / "broken.json"
    broken.write_text("{x", encoding="utf-8")
    with pytest.raises(FramaFluxError, match="Nu pot citi"):
        load_style(broken)
    wrong = tmp_path / "wrong.json"
    wrong.write_text(json.dumps({"version": 99}), encoding="utf-8")
    with pytest.raises(FramaFluxError, match="Versiune"):
        load_style(wrong)


# --------------------------------------------------------------------------- subtitle style


ASS_SAMPLE = """[Script Info]
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Georgia,72,&H004AD2FF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,3,1,2,40,40,90,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\\k20}Salut{\\k30} lume
"""


def test_subtitle_style_from_ass_and_sidecar(tmp_path: Path) -> None:
    from framaflux.style import subtitle_from_sidecar, subtitle_style_from_ass

    ass = tmp_path / "reel.ass"
    ass.write_text(ASS_SAMPLE, encoding="utf-8")
    style = subtitle_style_from_ass(ass)
    assert style is not None
    assert style["font"] == "Georgia"
    assert style["font_size"] == 72
    assert style["font_size_ratio"] == pytest.approx(72 / 1920, abs=1e-4)
    # Karaoke: Primary is the spoken word (gold), Secondary the base (white).
    assert style["color"] == "#FFFFFF"
    assert style["highlight"] == "#FFD24A"
    assert style["outline_color"] == "#000000"
    assert style["position"] == "bottom"
    assert style["margin_v"] == 90
    assert style["bold"] is True and style["italic"] is False
    assert style["highlight_mode"] == "jump"
    assert style["uppercase"] is False

    video = tmp_path / "reel.mp4"
    video.write_bytes(b"x")
    sidecar = subtitle_from_sidecar(video)
    assert sidecar["kind"] == "ass"
    assert sidecar["style"]["font"] == "Georgia"

    srt = tmp_path / "other.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nSalut\n", encoding="utf-8")
    other = tmp_path / "other.mp4"
    other.write_bytes(b"x")
    srt_sidecar = subtitle_from_sidecar(other)
    assert srt_sidecar["kind"] == "srt"
    assert srt_sidecar["style"] is None
    assert "SRT" in srt_sidecar["note"]

    missing = tmp_path / "nope.mp4"
    missing.write_bytes(b"x")
    assert subtitle_from_sidecar(missing) is None

    # A non-karaoke ASS treats Primary as the text colour and detects uppercase.
    plain = tmp_path / "plain.ass"
    plain.write_text(
        ASS_SAMPLE.replace("{\\k20}Salut{\\k30} lume", "SALUT LUME").replace(
            "&H004AD2FF,&H00FFFFFF", "&H0000FF00,&H00FFFFFF"
        ),
        encoding="utf-8",
    )
    plain_style = subtitle_style_from_ass(plain)
    assert plain_style["color"] == "#00FF00"
    assert plain_style["uppercase"] is True


# --------------------------------------------------------------------------- learned library


def test_learned_library_merges_and_roundtrips(tmp_path: Path) -> None:
    from framaflux.style import (
        default_library_path,
        load_library,
        merge_learned,
        save_library,
    )

    first = _profile(bpm=120.0, motion=0.1, flash_rate=0.4)
    first["subtitle"] = {"source": "a.ass", "style": {"font": "Georgia"}}
    learned = merge_learned(None, first)
    assert learned["count"] == 1
    assert learned["version"] == 1
    assert learned["learned_at"]

    second = _profile(bpm=130.0, motion=0.3, flash_rate=0.6, aspect="16:9")
    second["subtitle"] = {"source": "b.ass", "style": {"font": "Inter"}}
    merged = merge_learned(learned, second)
    assert merged["count"] == 2
    assert merged["bpm"] == pytest.approx(125.0)
    assert merged["motion"] == pytest.approx(0.2)
    # The newest readable subtitle style wins.
    assert merged["subtitle"]["style"]["font"] == "Inter"
    # Aspect follows the weighted votes (1 vertical + 1 horizontal -> keep first).
    assert merged["aspect"] == "9:16"
    assert merged["width"] == 1080 and merged["height"] == 1920

    third = merge_learned(merged, _profile(aspect="16:9"))
    assert third["aspect"] == "16:9"  # now 2 horizontal vs 1 vertical
    assert (third["width"], third["height"]) == (1920, 1080)

    target = save_library(third, tmp_path / "style" / "profile.json")
    assert target.is_file()
    assert load_library(target)["count"] == 3
    with pytest.raises(FramaFluxError, match="Nu pot citi"):
        broken = tmp_path / "broken.json"
        broken.write_text("{x", encoding="utf-8")
        load_library(broken)

    monkeypatch_env = {"FRAMAFLUX_STYLE_LIBRARY": str(tmp_path / "custom.json")}
    import os

    old = {key: os.environ.get(key) for key in monkeypatch_env}
    os.environ.update(monkeypatch_env)
    try:
        assert default_library_path() == tmp_path / "custom.json"
        assert load_library() is None
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


# --------------------------------------------------------------------------- real FFmpeg


def _make_reel(path: Path, seconds: float = 1.0) -> None:
    """Three clearly different scenes (test patterns), one second each."""
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=s=160x90:r=30:d={seconds}",
            "-f",
            "lavfi",
            "-i",
            f"smptebars=s=160x90:r=30:d={seconds}",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=s=160x90:r=30:d={seconds}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:sample_rate=44100:duration={seconds * 3}",
            "-filter_complex",
            "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]",
            "-map",
            "[v]",
            "-map",
            "3:a:0",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "28",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


@needs_ffmpeg
def test_analyze_real_reel_and_folder(tmp_path: Path) -> None:
    folder = tmp_path / "reels"
    folder.mkdir()
    _make_reel(folder / "reel1.mp4")
    _make_reel(folder / "reel2.mp4")

    cuts = detect_scene_cuts(folder / "reel1.mp4")
    assert len(cuts) == 2
    assert cuts[0] == pytest.approx(1.0, abs=0.25)
    assert cuts[1] == pytest.approx(2.0, abs=0.25)

    frames = sample_frames(folder / "reel1.mp4")
    assert 12 <= len(frames) <= 24  # ~3 s at 6 fps
    with pytest.raises(FramaFluxError, match="nu există"):
        detect_scene_cuts(folder / "missing.mp4")

    profile = analyze_reel(folder / "reel1.mp4", with_beats=False)
    assert profile["duration"] == pytest.approx(3.0, abs=0.2)
    assert profile["aspect"] == "16:9"
    assert profile["shots"]["count"] == 3
    assert profile["shots"]["median"] == pytest.approx(1.0, abs=0.25)
    assert profile["bpm"] is None  # no audio in the synthetic reel

    merged = analyze_reels(folder, with_beats=False)
    assert merged["count"] == 2
    assert merged["aspect"] == "16:9"


@needs_ffmpeg
def test_auto_learn_learns_once_and_remembers_after_deletion(tmp_path: Path) -> None:
    from framaflux.style import auto_learn, load_library

    inbox = tmp_path / "inbox"
    inbox.mkdir()
    library = tmp_path / "style" / "profile.json"
    _make_reel(inbox / "model1.mp4")

    first = auto_learn(inbox, library, with_beats=False)
    assert first["learned"] == 1 and first["files"] == ["model1.mp4"]
    assert load_library(library)["count"] == 1

    # Running again (or adding the same file under another name) learns nothing new.
    again = auto_learn(inbox, library, with_beats=False)
    assert again["learned"] == 0 and again["skipped"] == 1
    (inbox / "copie.mp4").write_bytes((inbox / "model1.mp4").read_bytes())
    renamed = auto_learn(inbox, library, with_beats=False)
    assert renamed["learned"] == 0 and renamed["skipped"] == 2

    # Delete the video, add a different one: the old knowledge is kept.
    (inbox / "model1.mp4").unlink()
    (inbox / "copie.mp4").unlink()
    _make_reel(inbox / "model2.mp4", seconds=1.5)
    third = auto_learn(inbox, library, with_beats=False)
    assert third["learned"] == 1 and third["files"] == ["model2.mp4"]
    learned = load_library(library)
    assert learned["count"] == 2
    files = [ref["file"] for ref in learned["references"]]
    assert "model1.mp4" in files and "model2.mp4" in files

    # And with the new video deleted too, the library is still there.
    (inbox / "model2.mp4").unlink()
    assert load_library(library)["count"] == 2


@needs_ffmpeg
def test_learn_model_file_and_folder(tmp_path: Path) -> None:
    from framaflux.style import learn_model, load_library

    model = tmp_path / "model.mp4"
    _make_reel(model, seconds=0.8)
    library = tmp_path / "lib.json"
    first = learn_model(model, library, with_beats=False)
    assert first["learned"] == 1 and first["files"] == ["model.mp4"]
    assert load_library(library)["count"] == 1

    # The same video is never learned twice (content fingerprint).
    again = learn_model(model, library, with_beats=False)
    assert again["learned"] == 0 and again["skipped"] == 1

    models = tmp_path / "models"
    models.mkdir()
    _make_reel(models / "m2.mp4", seconds=1.2)
    batch = learn_model(models, library, with_beats=False)
    assert batch["learned"] == 1
    assert load_library(library)["count"] == 2

    with pytest.raises(FramaFluxError, match="nu există"):
        learn_model(tmp_path / "missing.mp4", library)


@needs_ffmpeg
def test_analyze_reel_reads_tempo_from_mp4_audio(tmp_path: Path) -> None:
    pytest.importorskip("librosa")
    video = tmp_path / "reel.mp4"
    _make_reel(video)
    profile = analyze_reel(video, with_beats=True)
    # The audio is decoded to WAV before librosa, so MP4 references keep a tempo.
    assert profile["bpm"] is not None and profile["bpm"] > 0


def test_cli_parsers_expose_style_options() -> None:
    from framaflux.cli import build_parser

    parser = build_parser()
    plan_args = parser.parse_args(
        ["plan", "clips", "--music", "song.mp3", "--style", "stil.json"]
    )
    assert plan_args.style == "stil.json"
    style_args = parser.parse_args(["style", "reels", "--no-beats", "--json"])
    assert style_args.folder == "reels"
    assert style_args.no_beats is True and style_args.json is True
    assert parser.parse_args(["plan", "clips", "--music", "song.mp3"]).style is None


@needs_ffmpeg
def test_style_cli_writes_profile(tmp_path: Path, monkeypatch) -> None:
    reels = tmp_path / "reels"
    reels.mkdir()
    _make_reel(reels / "reel1.mp4")
    out = tmp_path / "style.json"
    monkeypatch.chdir(tmp_path)
    assert main(["style", str(reels), "--no-beats", "-o", str(out), "--no-color"]) == 0
    profile = json.loads(out.read_text(encoding="utf-8"))
    assert profile["aspect"] == "16:9"
    assert profile["shots"]["median"] is not None


@needs_ffmpeg
def test_style_cli_learns_and_plan_auto_applies(tmp_path: Path, monkeypatch, capsys) -> None:
    reels = tmp_path / "reels"
    reels.mkdir()
    _make_reel(reels / "reel1.mp4")
    library = tmp_path / "style" / "profile.json"
    for _ in range(2):
        assert (
            main(
                [
                    "style",
                    str(reels),
                    "--no-beats",
                    "--learn",
                    "--library",
                    str(library),
                    "--no-color",
                ]
            )
            == 0
        )
    learned = json.loads(library.read_text(encoding="utf-8"))
    assert learned["count"] == 2
    assert learned["aspect"] == "16:9"

    capsys.readouterr()
    assert main(["style", "--show", "--library", str(library), "--json", "--no-color"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["count"] == 2

    # plan --style auto reads the learned library (16:9 here, so landscape).
    clips = tmp_path / "clips"
    clips.mkdir()
    _make_reel(clips / "filmare.mp4")
    song = tmp_path / "song.wav"
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=6",
            str(song),
        ],
        check=True,
        capture_output=True,
    )
    monkeypatch.setenv("FRAMAFLUX_STYLE_LIBRARY", str(library))
    out = tmp_path / "plan.json"
    assert (
        main(
            [
                "plan",
                str(clips),
                "--music",
                str(song),
                "--style",
                "auto",
                "--target",
                "3",
                "-o",
                str(out),
                "--no-color",
            ]
        )
        == 0
    )
    plan = json.loads(out.read_text(encoding="utf-8"))
    assert plan["style"]["count"] == 2
    assert (plan["project"]["width"], plan["project"]["height"]) == (1920, 1080)

    # Without --style, the learned library is applied automatically...
    automatic = tmp_path / "plan_auto.json"
    assert main(["plan", str(clips), "--music", str(song), "--target", "3", "-o", str(automatic), "--no-color"]) == 0
    assert json.loads(automatic.read_text(encoding="utf-8"))["style"]["count"] == 2
    # ...unless the user opts out.
    opt_out = tmp_path / "plan_plain.json"
    assert main(["plan", str(clips), "--music", str(song), "--target", "3", "-o", str(opt_out), "--no-style", "--no-color"]) == 0
    assert json.loads(opt_out.read_text(encoding="utf-8"))["style"] is None
