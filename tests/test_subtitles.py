"""Tests for subtitles: timeline mapping, ASS karaoke colors, fonts, CLI, render."""

from __future__ import annotations

import itertools
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from framaflux import fonts as fonts_mod
from framaflux.cli import main
from framaflux.errors import FramaFluxError
from framaflux.render import build_render_command, render_plan
from framaflux.scan import write_json
from framaflux.subtitles import (
    DEFAULT_STYLE,
    build_ass,
    build_cues,
    build_srt,
    build_subtitles,
    format_ass_time,
    format_srt_time,
    join_tokens,
    karaoke_ass_text,
    normalize_style,
    parse_color,
    subtitle_files,
)

DIACRITICS = "ăâîșțĂÂÎȘȚ"


def _plan(tmp_path: Path, *, slug: str = "sub-test", folder: str | None = None) -> dict:
    folder_path = Path(folder) if folder else tmp_path / "clips"
    folder_path.mkdir(parents=True, exist_ok=True)
    for name in ("a.mp4", "b.mp4"):
        (folder_path / name).touch()
    (tmp_path / "song.mp3").touch()
    return {
        "version": 1,
        "project": {
            "name": "Sub Test",
            "slug": slug,
            "width": 1280,
            "height": 720,
            "fps": 30,
            "aspect": "16:9",
        },
        "timeline": {
            "target_duration": 6.0,
            "duration": 6.0,
            "total_frames": 180,
            "end_frame": 180,
            "cut_mode": "music",
            "order": "folder",
        },
        "audio": {"file": str(tmp_path / "song.mp3"), "duration": 6.0, "bpm": 120.0},
        "clips": {"folder": str(folder_path), "count": 2, "order": ["a.mp4", "b.mp4"]},
        "segments": [
            {
                "index": 1,
                "clip": "a.mp4",
                "source_in": 0.5,
                "source_out": 2.5,
                "duration": 2.0,
                "timeline_start": 0.0,
                "timeline_end": 2.0,
                "frames": 60,
            },
            {
                "index": 2,
                "clip": "b.mp4",
                "source_in": 1.0,
                "source_out": 3.0,
                "duration": 2.0,
                "timeline_start": 2.0,
                "timeline_end": 4.0,
                "frames": 60,
            },
            {
                "index": 3,
                "clip": "a.mp4",
                "source_in": 0.0,
                "source_out": 2.0,
                "duration": 2.0,
                "timeline_start": 4.0,
                "timeline_end": 6.0,
                "frames": 60,
            },
        ],
        "diagnostics": {"segments": 3, "cuts": 2, "cuts_on_beat": 2},
    }


def _words(*items: tuple[float, float, str]) -> list[dict]:
    return [{"start": s, "end": e, "text": t} for s, e, t in items]


def test_ass_karaoke_recolors_each_word_and_uses_chosen_colors() -> None:
    plan = _plan(Path("."))
    # Keep the reused clip's source window away from the spoken words.
    plan["segments"][2].update({"source_in": 3.0, "source_out": 5.0})
    words = {
        "a.mp4": _words(
            (0.9, 1.1, "S"),
            (1.1, 1.25, "-a"),
            (1.3, 1.6, "mai"),
            (1.6, 2.0, "văzut!"),
        ),
        "b.mp4": [],
    }
    style = {
        "font": "Georgia",
        "color": "#FFFFFF",
        "highlight": "#FFD24A",
        "highlight_mode": "jump",
        "lead_in": 0.08,
        "hold": 0.35,
    }
    cues = build_cues(plan, words, style=style)
    # Segment 1 only; clip a's second use (segment 3) has no words in [0,2).
    assert len(cues) == 1
    cue = cues[0]
    # Source 0.9 -> timeline 0.4 (source_in=0.5), lead-in 0.08 => 0.32.
    assert cue["start"] == pytest.approx(0.32, abs=0.001)
    assert cue["end"] == pytest.approx(1.85, abs=0.001)
    assert cue["text"] == "S-a mai văzut!"
    assert cue["segment"] == 1 and cue["clip"] == "a.mp4"

    ass = build_ass(cues, style, 1280, 720)
    assert "PlayResX: 1280" in ass and "PlayResY: 720" in ass
    # PrimaryColour = highlight (spoken), SecondaryColour = base (unspoken).
    assert "Style: FramaFlux,Georgia,62,&H004AD2FF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,4,2,2,60,60,90,1" in ass
    dialogue = next(line for line in ass.splitlines() if line.startswith("Dialogue:"))
    assert dialogue.startswith("Dialogue: 0,0:00:00.32,0:00:01.85,FramaFlux,,0,0,0,,")
    # Karaoke clock: first gap = cue start -> first word (8cs); a word turns to
    # the highlight color when its own karaoke time arrives.
    assert "{\\k8}S{\\k20}-a{\\k20} mai{\\k30} văzut!{\\k75}" in dialogue
    assert "văzut!" in dialogue
    # Karaoke clock fills the whole cue: sum of \\k durations == cue length.
    import re

    durations = [int(v) for v in re.findall(r"\\k(\d+)", dialogue)]
    assert sum(durations) == round((cue["end"] - cue["start"]) * 100)

    srt = build_srt(cues, style)
    assert srt.startswith("1\n00:00:00,320 --> 00:00:01,850\nS-a mai văzut!\n")


def test_karaoke_modes_sweep_and_active() -> None:
    words = [
        {"start": 0.1, "end": 0.4, "text": "Știu"},
        {"start": 0.5, "end": 0.9, "text": "că"},
    ]
    sweep = karaoke_ass_text(words, 0.0, 1.2, {**DEFAULT_STYLE, "highlight_mode": "sweep"})
    assert "{\\kf10}Știu{\\kf40} că{\\kf70}" == sweep

    active = karaoke_ass_text(
        words,
        0.0,
        1.2,
        {**DEFAULT_STYLE, "highlight_mode": "active", "color": "#FFFFFF", "highlight": "#FF0000"},
    )
    # Base white, highlight red; each word has an on/off transform pair.
    assert active.count("\\t(") == 4
    assert "{\\1c&HFFFFFF&\\t(100,101,\\1c&H0000FF&)\\t(400,401,\\1c&HFFFFFF&)}Știu" in active
    assert "{\\1c&HFFFFFF&\\t(500,501,\\1c&H0000FF&)\\t(900,901,\\1c&HFFFFFF&)} că" in active


def test_cues_stay_in_segment_and_split_long_sentences() -> None:
    plan = _plan(Path("."))
    # Word cut by source_in (0.5) and by source_out (2.5); plus 7 words in segment 1.
    clip_words = _words(
        (0.1, 0.4, "Înainte"),
        (0.45, 0.6, "tăiat"),
        (0.7, 0.8, "unu"),
        (0.9, 1.0, "doi"),
        (1.1, 1.2, "trei"),
        (1.3, 1.4, "patru"),
        (1.5, 1.6, "cinci"),
        (1.7, 2.3, "șase"),
        (2.4, 2.9, "final"),
        (3.0, 3.5, "după"),
    )
    style = {"max_words": 3, "max_chars": 40, "max_duration": 5.0, "lead_in": 0.0, "hold": 0.0}
    cues = build_cues(plan, {"a.mp4": clip_words}, style=style)
    seg1 = " ".join(c["text"] for c in cues if c["segment"] == 1)
    seg3 = " ".join(c["text"] for c in cues if c["segment"] == 3)
    assert "Înainte" not in seg1  # source 0.1-0.4 is before source_in 0.5
    assert "după" not in seg1  # source >= 2.9 is after source_out 2.5
    assert "tăiat" in seg1  # source 0.45-0.6 is clipped to the segment start
    assert "final" in seg1  # source 2.4-2.9 is clipped to the segment end
    # The clip is reused from source 0.0: the opening words now belong to segment 3,
    # while words past source 2.0 do not.
    assert seg3.startswith("Înainte")
    assert "final" not in seg3 and "după" not in seg3
    assert max(len(c["words"]) for c in cues) <= 3
    for cue in cues:
        seg = plan["segments"][cue["segment"] - 1]
        assert cue["start"] >= seg["timeline_start"] - 1e-6
        assert cue["end"] <= seg["timeline_end"] + 1e-6
    for previous, current in itertools.pairwise(cues):
        assert previous["end"] <= current["start"] + 1e-6


def test_join_tokens_keeps_romanian_enclitics_and_drops_punctuation_only() -> None:
    assert join_tokens(["S", "-a", "mai", "văzut!"]) == "S-a mai văzut!"
    assert join_tokens(["Da,", "bine", "!"]) == "Da, bine!"
    assert join_tokens(["și", "„așa”"]) == "și „așa”"


def test_style_and_color_validation() -> None:
    assert parse_color("#ffd24a") == (255, 210, 74)
    assert parse_color("fff") == (255, 255, 255)
    style = normalize_style({"color": "#abc", "highlight": "ff0000", "highlight_mode": "ACTIVE"})
    assert style["color"] == "#AABBCC" and style["highlight"] == "#FF0000"
    assert style["highlight_mode"] == "active"
    for bad in (
        {"color": "roșu"},
        {"highlight_mode": "blink"},
        {"position": "left"},
        {"font_size": 4},
        {"max_words": 0},
    ):
        with pytest.raises(FramaFluxError):
            normalize_style(bad)
    with pytest.raises(FramaFluxError):
        parse_color("", "culoare")


def test_font_diacritics_detection_and_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    full = {ord(ch): ch for ch in DIACRITICS + "abc"}
    assert fonts_mod.has_romanian_glyphs(full) is True
    assert fonts_mod.has_romanian_glyphs({k: v for k, v in full.items() if k != ord("ț")}) is False
    assert fonts_mod.has_romanian_glyphs({}) is None

    fake_fonts = [
        {"family": "Font Complet", "file": "full.ttf", "diacritics": True, "styles": ["Regular"]},
        {"family": "Font Sărac", "file": "poor.ttf", "diacritics": False, "styles": ["Regular"]},
    ]
    monkeypatch.setattr(fonts_mod, "list_fonts", lambda refresh=False: fake_fonts)
    ok = fonts_mod.resolve_font("font complet")
    assert ok["family"] == "Font Complet"
    with pytest.raises(FramaFluxError, match="diacriticele românești"):
        fonts_mod.resolve_font("Font Sărac")
    assert fonts_mod.resolve_font("Font Sărac", allow_missing_diacritics=True)["family"] == "Font Sărac"
    with pytest.raises(FramaFluxError, match="nu a fost găsit"):
        fonts_mod.resolve_font("Nu Există Nicăieri")


def test_time_formats() -> None:
    assert format_ass_time(0) == "0:00:00.00"
    assert format_ass_time(61.236) == "0:01:01.24"
    assert format_ass_time(3723.5) == "1:02:03.50"
    assert format_srt_time(61.2364) == "00:01:01,236"
    assert format_srt_time(-1) == "00:00:00,000"


def test_build_subtitles_exports_ass_srt_json_and_writes_cache_metadata(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    words_by_name = {
        "a.mp4": _words((0.6, 0.9, "Salut"), (1.0, 1.4, "lume")),
        "b.mp4": _words((1.5, 1.9, "Crăciun"), (2.0, 2.2, "fericit")),
    }
    seen: list[str] = []

    def fake_transcribe(path: Path, **kwargs):
        seen.append(Path(path).name)
        return {"words": words_by_name.get(Path(path).name, []), "cached": False, "device": "cpu"}

    result = build_subtitles(
        plan,
        style={"font": "Arial", "uppercase": True, "highlight": "#FFD24A"},
        out=tmp_path / "out" / "subs",
        transcribe_fn=fake_transcribe,
        cache_dir=tmp_path / "cache",
        progress=lambda *a: None,
    )
    assert seen == ["a.mp4", "b.mp4"]  # unique clips in plan order
    paths = result["paths"]
    assert paths["ass"] == str(tmp_path / "out" / "subs.ass")
    ass = Path(paths["ass"]).read_text(encoding="utf-8")
    assert "SALUT" in ass and "LUME" in ass and "CRĂCIUN" in ass and "FERICIT" in ass
    assert "SALUT{\\k" in ass  # karaoke tags sit between words in ASS
    srt = Path(paths["srt"]).read_text(encoding="utf-8")
    assert "SALUT LUME" in srt
    payload = json.loads(Path(paths["json"]).read_text(encoding="utf-8"))
    assert payload["style"]["font"] == "Arial"
    assert payload["style"]["uppercase"] is True
    assert payload["source"] == "clips"
    assert payload["stats"]["cues"] == len(payload["cues"]) == 3  # segments 1, 2 and the reused clip in 3
    assert payload["stats"]["segments_with_speech"] == 3
    assert payload["stats"]["clips_with_speech"] == 2
    # Cue from b.mp4: source 1.5 -> timeline 2.0 + (1.5 - 1.0) = 2.5.
    cue_b = next(c for c in payload["cues"] if c["clip"] == "b.mp4")
    assert cue_b["start"] == pytest.approx(2.42, abs=0.001)
    assert cue_b["text"] == "Crăciun fericit"


def test_build_subtitles_music_source_and_empty_warning(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    music = Path(plan["audio"]["file"])
    music.write_bytes(b"not really audio")

    def fake_transcribe(path: Path, **kwargs):
        assert Path(path) == music
        return {
            "words": _words((0.4, 0.8, "Colind"), (1.0, 1.3, "frumos"), (7.0, 7.5, "tăiat")),
            "cached": False,
        }

    result = build_subtitles(
        plan, source="music", out=tmp_path / "m", transcribe_fn=fake_transcribe
    )
    assert result["stats"]["source"] == "music"
    assert [c["text"] for c in result["cues"]] == ["Colind frumos"]
    assert all(c["end"] <= 6.0 for c in result["cues"])
    assert "segment" not in result["cues"][0]

    empty = build_subtitles(
        plan,
        out=tmp_path / "none",
        transcribe_fn=lambda *a, **k: {"words": [], "cached": True},
    )
    assert empty["cues"] == []
    assert any("Nu am găsit vorbire" in w for w in empty["warnings"])
    assert Path(empty["paths"]["ass"]).read_text(encoding="utf-8").count("Dialogue:") == 0


def test_subtitle_files_default_path_uses_slug(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    plan = _plan(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert subtitle_files(plan) == {
        "ass": Path("output/sub-test_subtitles.ass"),
        "srt": Path("output/sub-test_subtitles.srt"),
        "json": Path("output/sub-test_subtitles.json"),
    }
    assert subtitle_files(plan, "custom/x.ass")["ass"] == Path("custom/x.ass")


def test_render_command_burns_ass_with_escaped_absolute_path(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    ass = tmp_path / "subs 1.ass"
    ass.write_text("[Script Info]\n", encoding="utf-8")
    cmd = build_render_command(plan, tmp_path / "out.mp4", subtitles=ass)
    graph = cmd[cmd.index("-filter_complex") + 1]
    expected = str(ass.resolve()).replace("\\", "/").replace(":", "\\:")
    assert f"[vout]ass='{expected}'[vsub]" in graph
    video_map = cmd.index("-map")
    assert cmd[video_map + 1] == "[vsub]"
    with pytest.raises(FramaFluxError, match="subtitrări nu există"):
        build_render_command(plan, tmp_path / "out.mp4", subtitles=tmp_path / "missing.ass")


def test_cli_subtitles_and_fonts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    plan = _plan(tmp_path)
    plan_file = tmp_path / "plan.json"
    write_json(plan_file, plan)
    monkeypatch.chdir(tmp_path)

    def fake_transcribe(path: Path, **kwargs):
        return {"words": _words((0.6, 0.9, "Salut"), (1.0, 1.4, "lume")), "cached": False}

    monkeypatch.setattr("framaflux.subtitles.transcribe_file", fake_transcribe)
    code = main(
        [
            "subtitles",
            str(plan_file),
            "--font",
            "Georgia",
            "--highlight",
            "#ff0000",
            "--highlight-mode",
            "sweep",
            "--uppercase",
            "--outline",
            "2",
            "--no-color",
        ]
    )
    assert code == 0
    ass = tmp_path / "output" / "sub-test_subtitles.ass"
    assert ass.is_file()
    text = ass.read_text(encoding="utf-8")
    assert "Style: FramaFlux,Georgia,62,&H000000FF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,2,2,2,60,60,90,1" in text
    assert "{\\kf" in text and "SALUT" in text
    payload = json.loads((tmp_path / "output" / "sub-test_subtitles.json").read_text(encoding="utf-8"))
    assert payload["style"]["highlight"] == "#FF0000"
    output = capsys.readouterr().out
    assert "Subtitrări generate" in output

    # Unknown font and invalid color are reported as errors (non-zero exit).
    assert main(["subtitles", str(plan_file), "--font", "NuExistăFontul", "--no-color"]) == 1
    assert main(["subtitles", str(plan_file), "--highlight", "rox", "--no-color"]) == 1

    # `fonts` lists font families (patched so the test does not depend on the machine).
    fake_fonts = [
        {"family": "Georgia", "file": "georgia.ttf", "diacritics": True, "source": "system", "styles": ["Regular", "Bold"]},
        {"family": "Font Sărac", "file": "poor.ttf", "diacritics": False, "source": "system", "styles": ["Regular"]},
    ]
    monkeypatch.setattr("framaflux.cli.list_fonts", lambda refresh=False: fake_fonts)
    assert main(["fonts", "--no-color"]) == 0
    out = capsys.readouterr().out
    assert "Georgia" in out and "Font Sărac" not in out
    assert main(["fonts", "--all", "--no-color"]) == 0
    out = capsys.readouterr().out
    assert "Font Sărac" in out


def _make_color_clip(path: Path, *, duration: float = 3.2) -> None:
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", f"color=c=0x203040:s=640x360:r=24:d={duration}",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", "-pix_fmt", "yuv420p",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


def _make_tone(path: Path, duration: float = 4.0) -> None:
    import numpy as np
    import soundfile as sf

    sr = 48000
    t = np.arange(int(sr * duration)) / sr
    y = 0.2 * np.sin(2 * np.pi * 220 * t)
    sf.write(str(path), y.astype("float32"), sr)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg lipsește")
@pytest.mark.skipif(shutil.which("ffprobe") is None, reason="FFprobe lipsește")
def test_subtitle_overlay_is_transparent_prores(tmp_path: Path) -> None:
    from framaflux.render import build_subtitle_overlay

    cues = [
        {
            "start": 0.0,
            "end": 0.8,
            "text": "Salut",
            "words": _words((0.0, 0.8, "Salut")),
        }
    ]
    ass_path = tmp_path / "subs.ass"
    ass_path.write_text(build_ass(cues, {"font": "Arial"}, 320, 240), encoding="utf-8")
    overlay = build_subtitle_overlay(
        ass_path, tmp_path / "overlay.mov", width=320, height=240, fps=24, duration=1.0
    )
    assert overlay.is_file() and overlay.stat().st_size > 0
    probe = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=codec_name,pix_fmt", "-of", "json", str(overlay),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    stream = json.loads(probe.stdout)["streams"][0]
    assert stream["codec_name"] == "prores"
    assert "a" in stream["pix_fmt"]  # the alpha channel survives
    with pytest.raises(FramaFluxError, match="nu există"):
        build_subtitle_overlay(tmp_path / "missing.ass", tmp_path / "x.mov", duration=1.0)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg lipsește")
def test_render_burns_subtitles_into_video(tmp_path: Path) -> None:
    pytest.importorskip("soundfile")
    clips = tmp_path / "clips"
    clips.mkdir()
    _make_color_clip(clips / "a.mp4")
    _make_color_clip(clips / "b.mp4")
    music = tmp_path / "tone.wav"
    _make_tone(music)
    plan = _plan(tmp_path, folder=str(clips))
    plan["audio"]["file"] = str(music)
    plan["project"]["fps"] = 24
    plan["project"]["width"] = 640
    plan["project"]["height"] = 360
    for seg in plan["segments"]:
        seg["duration"] = 2.0
        seg["frames"] = 48

    def fake_transcribe(path: Path, **kwargs):
        return {
            "words": _words((0.6, 1.0, "Salut"), (1.1, 1.6, "Crăciun")),
            "cached": True,
        }

    result = build_subtitles(
        plan,
        style={"font": "Arial", "highlight": "#FFD24A", "font_size": 46},
        out=tmp_path / "subs",
        transcribe_fn=fake_transcribe,
    )
    out = tmp_path / "burned.mp4"
    rendered = render_plan(plan, out, subtitles=result["paths"]["ass"])
    assert rendered["subtitles"] == result["paths"]["ass"]
    assert out.is_file() and out.stat().st_size > 1000

    # Extract a frame while the subtitle is on screen: the bottom band must
    # contain bright pixels (white text + gold highlight), unlike the same
    # frame from a clean render.
    clean = tmp_path / "clean.mp4"
    render_plan(plan, clean)
    frames = {}
    for label, source in (("burned", out), ("clean", clean)):
        png = tmp_path / f"{label}.png"
        subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-ss", "0.5", "-i", str(source), "-frames:v", "1", str(png),
            ],
            check=True,
            capture_output=True,
        )
        raw = subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(png),
                "-vf", "crop=640:100:0:180", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
            ],
            check=True,
            capture_output=True,
        ).stdout
        frames[label] = raw
    bright_burned = sum(1 for i in range(0, len(frames["burned"]), 3) if frames["burned"][i] > 200)
    bright_clean = sum(1 for i in range(0, len(frames["clean"]), 3) if frames["clean"][i] > 200)
    assert bright_burned > 150
    assert bright_burned > bright_clean + 100


def test_regroup_cues_keeps_word_timings() -> None:
    from framaflux.subtitles import regroup_cues

    words = [
        {"start": 0.0, "end": 0.3, "text": "Salut."},
        {"start": 0.4, "end": 0.8, "text": "Copii"},
        {"start": 0.9, "end": 1.4, "text": "Da!"},
        {"start": 1.5, "end": 1.9, "text": "Perfect"},
    ]
    cue = {"start": 0.0, "end": 1.9, "text": "Salut. Copii Da! Perfect", "words": words}
    result = regroup_cues([cue])
    assert [item["text"] for item in result] == ["Salut.", "Copii Da!", "Perfect"]
    assert result[0]["end"] == 0.3
    assert result[1]["start"] == 0.4 and result[1]["end"] == 1.4
    assert result[2]["words"][0]["start"] == 1.5
    # A cue without words is left as it is.
    plain = {"start": 2.0, "end": 3.0, "text": "fără cuvinte"}
    assert regroup_cues([plain]) == [plain]


def test_sentence_end_starts_a_new_caption() -> None:
    from framaflux.subtitles import ends_sentence, timeline_cues

    assert ends_sentence("sector.") is True
    assert ends_sentence('gata!"') is True
    assert ends_sentence("Da!") is True
    assert ends_sentence("Da") is False
    assert ends_sentence("") is False

    words = _words(
        (0.0, 0.4, "Bună."),
        (0.5, 0.9, "Salut"),
        (1.0, 1.4, "copii"),
        (1.5, 1.9, "Da!"),
        (2.0, 2.4, "Perfect"),
    )
    cues = timeline_cues(words, 3.0)
    # The period (and the exclamation mark) close the caption before the next word.
    assert [cue["text"] for cue in cues] == ["Bună.", "Salut copii Da!", "Perfect"]


def test_position_y_places_subtitles_between_presets() -> None:
    style = {**DEFAULT_STYLE, "position_y": 0.35, "font_size": 60}
    ass = build_ass([], style, 1080, 1920)
    line = next(item for item in ass.splitlines() if item.startswith("Style:"))
    fields = line.split(",")
    assert fields[18] == "2"  # bottom alignment, pushed up by MarginV
    assert int(fields[21]) == round(1920 * (1 - 0.35) - 60 * 0.55)

    # Without position_y the preset alignment and margin are kept.
    preset = build_ass([], {**DEFAULT_STYLE, "position": "middle"}, 1080, 1920)
    preset_line = next(item for item in preset.splitlines() if item.startswith("Style:"))
    assert preset_line.split(",")[18] == "5"

    assert normalize_style({"position_y": 0.2})["position_y"] == 0.2
    with pytest.raises(FramaFluxError, match="position_y"):
        normalize_style({"position_y": 1.5})


def test_edit_cues_rebuilds_words_and_validates() -> None:
    from framaflux.subtitles import edit_cues, retime_words, words_from_text

    words = words_from_text("unu doi", 0.0, 2.0)
    assert [w["text"] for w in words] == ["unu", "doi"]
    assert words[0]["start"] == 0.0 and words[-1]["end"] == 2.0
    assert words[0]["end"] == pytest.approx(1.0)  # equal token lengths -> equal halves
    assert words[0]["end"] == pytest.approx(words[1]["start"])

    old = [{"start": 0.0, "end": 2.0, "text": "unu doi", "words": words}]
    kept = edit_cues([{"start": 1.0, "end": 3.0, "text": "unu doi"}], old)
    assert kept[0]["words"][0]["start"] == pytest.approx(1.0)
    assert kept[0]["words"][-1]["end"] == pytest.approx(3.0)
    changed = edit_cues([{"start": 1.0, "end": 3.0, "text": "altele"}], old)
    assert [w["text"] for w in changed[0]["words"]] == ["altele"]

    with pytest.raises(FramaFluxError, match="gol"):
        edit_cues([{"start": 0, "end": 1, "text": "  "}])
    with pytest.raises(FramaFluxError, match="după început"):
        edit_cues([{"start": 2, "end": 1, "text": "x"}])
    clamped = edit_cues([{"start": 5.5, "end": 9.0, "text": "lung"}], [], duration=6.0)
    assert clamped[0]["end"] == 6.0
    ordered = edit_cues(
        [{"start": 2, "end": 3, "text": "b"}, {"start": 0, "end": 1, "text": "a"}]
    )
    assert [cue["text"] for cue in ordered] == ["a", "b"]
    assert retime_words([], 1.0, 2.0) == []

