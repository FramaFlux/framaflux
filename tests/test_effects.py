"""Tests for E5 effects: cue selection on the beat grid, HTML authoring, project files.

The HyperFrames CLI render is replaced by fakes (or skipped); FFmpeg helpers run
only when FFmpeg is installed.
"""

from __future__ import annotations

import itertools
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from framaflux import effects as effects_mod
from framaflux.cli import build_parser
from framaflux.effects import (
    TRANSITION_STYLES,
    active_effects,
    apply_effects,
    build_hyperframes_html,
    build_hyperframes_project,
    build_hyperframes_render_command,
    describe_effects,
    hyperframes_available,
    hyperframes_command,
    mux_audio,
    normalize_effects,
    prepare_base_video,
    render_hyperframes_project,
    select_effects_cues,
    title_text_for_plan,
)
from framaflux.errors import FramaFluxError
from framaflux.render import render_plan

HAS_FFMPEG = shutil.which("ffmpeg") is not None
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="FFmpeg lipsește")


def _plan(tmp_path: Path, *, duration: float = 8.0, beats: bool = True) -> dict:
    folder = tmp_path / "clips"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "a.mp4").touch()
    (tmp_path / "song.mp3").touch()
    beat_times = [round(0.5 + 0.5 * i, 3) for i in range(int(duration * 2))] if beats else []
    return {
        "version": 1,
        "project": {
            "name": "Efecte Test",
            "slug": "efecte-test",
            "width": 1280,
            "height": 720,
            "fps": 30,
            "aspect": "16:9",
        },
        "timeline": {
            "target_duration": duration,
            "duration": duration,
            "total_frames": int(duration * 30),
            "end_frame": int(duration * 30),
            "cut_mode": "music",
            "order": "folder",
        },
        "audio": {
            "file": str(tmp_path / "song.mp3"),
            "duration": duration,
            "bpm": 120.0,
            "beats": beat_times,
            "beat_energy": [1.0 if i % 4 == 0 else 0.3 for i in range(len(beat_times))],
        },
        "clips": {"folder": str(folder), "count": 1, "order": ["a.mp4"]},
        "segments": [
            {
                "index": 1,
                "clip": "a.mp4",
                "source_in": 0.0,
                "source_out": duration / 2,
                "duration": duration / 2,
                "timeline_start": 0.0,
                "timeline_end": duration / 2,
                "frames": int(duration * 15),
            },
            {
                "index": 2,
                "clip": "a.mp4",
                "source_in": duration / 2,
                "source_out": duration,
                "duration": duration / 2,
                "timeline_start": duration / 2,
                "timeline_end": duration,
                "frames": int(duration * 15),
            },
        ],
        "diagnostics": {"segments": 2, "cuts": 1, "cuts_on_beat": 1, "on_beat_ratio": 1.0, "bpm": 120.0},
    }


def _make_video(path: Path, duration: float = 1.5, size: str = "160x90") -> None:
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
            f"testsrc2=size={size}:rate=30:duration={duration}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=330:sample_rate=48000:duration={duration}",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "30",
            "-g",
            "30",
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


# --------------------------------------------------------------------------- options


def test_defaults_merge_and_boolean_string_sections() -> None:
    defaults = normalize_effects()
    assert defaults["enabled"] is False
    assert defaults["flash"]["color"] == "#FFD24A"
    assert defaults["flash"]["every_beats"] == 4
    assert defaults["zoom"]["scale"] == 1.08
    assert defaults["title"]["font"] == "Playfair Display"
    assert defaults["transitions"]["enabled"] is False
    assert defaults["transitions"]["style"] == "auto"
    assert defaults["transitions"]["at"] == "cuts"

    merged = normalize_effects(
        {
            "enabled": True,
            "flash": False,
            "zoom": {"enabled": False, "scale": 1.2},
            "title": "Crăciun fericit",
        }
    )
    assert merged["enabled"] is True
    assert merged["flash"]["enabled"] is False
    assert merged["flash"]["color"] == "#FFD24A"  # untouched defaults survive
    assert merged["zoom"]["enabled"] is False
    assert merged["zoom"]["scale"] == 1.2
    assert merged["title"]["enabled"] is True
    assert merged["title"]["text"] == "Crăciun fericit"

    assert active_effects({"enabled": True}) == ["flash", "zoom", "title"]
    assert active_effects({"enabled": True, "zoom": {"enabled": False}}) == ["flash", "title"]
    assert active_effects({"enabled": False}) == []
    # Trend transitions are opt-in only.
    assert (
        active_effects({"enabled": True, "transitions": True})
        == ["flash", "zoom", "title", "transitions"]
    )
    assert (
        active_effects(
            {
                "enabled": True,
                "flash": False,
                "zoom": False,
                "title": False,
                "transitions": {"enabled": True, "style": "glitch"},
            }
        )
        == ["transitions"]
    )


def test_invalid_transition_options_are_rejected() -> None:
    with pytest.raises(FramaFluxError, match="stilul tranzițiilor"):
        normalize_effects({"transitions": {"style": "explode"}})
    with pytest.raises(FramaFluxError, match="durata tranzițiilor"):
        normalize_effects({"transitions": {"duration": 0.01}})
    with pytest.raises(FramaFluxError, match="intensitatea tranzițiilor"):
        normalize_effects({"transitions": {"intensity": 9}})
    with pytest.raises(FramaFluxError, match="locul tranzițiilor"):
        normalize_effects({"transitions": {"at": "middle"}})
    with pytest.raises(FramaFluxError, match="numărul maxim de tranziții"):
        normalize_effects({"transitions": {"max_count": -1}})


def test_invalid_options_are_rejected() -> None:
    with pytest.raises(FramaFluxError, match="culoarea flash"):
        normalize_effects({"flash": {"color": "auriu"}})
    with pytest.raises(FramaFluxError, match="intensitatea flash"):
        normalize_effects({"flash": {"intensity": 2}})
    with pytest.raises(FramaFluxError, match="zoom"):
        normalize_effects({"zoom": {"scale": 0.5}})
    with pytest.raises(FramaFluxError, match="beats, cuts, accents"):
        normalize_effects({"flash": {"on": "drops"}})
    with pytest.raises(FramaFluxError, match="poziția titlului"):
        normalize_effects({"title": {"position": "left"}})
    with pytest.raises(FramaFluxError, match="durata titlului"):
        normalize_effects({"title": {"duration": 0}})
    with pytest.raises(FramaFluxError, match="obiect JSON"):
        normalize_effects(["flash"])


def test_title_text_uses_project_name_and_variables(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    options = normalize_effects({"title": {"enabled": True}})
    assert title_text_for_plan(plan, options) == "Efecte Test"
    options = normalize_effects({"title": {"text": "Colindul {name}!", "uppercase": True}})
    assert title_text_for_plan(plan, options) == "COLINDUL EFECTE TEST!"


# --------------------------------------------------------------------------- cue selection


def test_cues_land_on_beats_with_limits(tmp_path: Path) -> None:
    plan = _plan(tmp_path, duration=8.0)
    cues = select_effects_cues(
        plan,
        {
            "enabled": True,
            "flash": {"every_beats": 4, "max_count": 2},
            "zoom": {"every_beats": 2, "max_count": 3},
            "title": {"enabled": False},
        },
    )
    beats = set(plan["audio"]["beats"])
    flashes = [c for c in cues if c["effect"] == "flash"]
    zooms = [c for c in cues if c["effect"] == "zoom"]
    assert len(flashes) == 2
    assert len(zooms) == 3
    # Every cue sits exactly on a plan beat.
    for cue in cues:
        assert cue["beat_time"] in beats
        assert cue["on_beat"] is True
        assert cue["beat_deviation"] == 0.0
    # Order by time, and no two flash cues overlap.
    times = [c["time"] for c in cues]
    assert times == sorted(times)
    flash_times = [c["time"] for c in flashes]
    for earlier, later in itertools.pairwise(flash_times):
        assert later - earlier >= 0.16


def test_cues_clamp_to_timeline_and_modes(tmp_path: Path) -> None:
    plan = _plan(tmp_path, duration=4.0)
    cuts = select_effects_cues(
        plan,
        {"enabled": True, "flash": {"on": "cuts"}, "zoom": {"enabled": False}, "title": {"enabled": False}},
    )
    # One interior cut at 2.0s.
    assert [c["time"] for c in cuts] == [2.0]
    accents = select_effects_cues(
        plan,
        {
            "enabled": True,
            "flash": {"on": "accents", "max_count": 0, "every_beats": 1},
            "zoom": {"enabled": False},
            "title": {"enabled": False},
        },
    )
    # Accented beats are every 4th beat (energy 1.0); only strong ones pass.
    assert accents and all(c["beat_energy"] >= 0.5 for c in accents)
    # A flash at the very end is shortened to the remaining time.
    late = select_effects_cues(
        plan,
        {
            "enabled": True,
            "flash": {"every_beats": 1, "max_count": 0, "duration": 5.0},
            "zoom": {"enabled": False},
            "title": {"enabled": False},
        },
    )
    assert late
    # Beats start at 0.5s: the first flash runs to the end (3.5s)...
    assert late[0]["duration"] == pytest.approx(3.5, abs=0.01)
    # ...and nothing runs past the timeline.
    assert all(cue["time"] + cue["duration"] <= 4.0 + 1e-6 for cue in late)


def test_title_starts_on_requested_beat_and_can_use_fallback_grid(tmp_path: Path) -> None:
    plan = _plan(tmp_path, duration=8.0)
    cues = select_effects_cues(
        plan,
        {
            "enabled": True,
            "flash": False,
            "zoom": False,
            "title": {"text": "Bun venit", "beat": 3, "duration": 1.5},
        },
    )
    title = cues[0]
    assert title["effect"] == "title"
    assert title["time"] == plan["audio"]["beats"][3]
    assert title["beat_index"] == 3
    assert title["on_beat"] is True

    no_beats = _plan(tmp_path, duration=8.0, beats=False)
    fallback = select_effects_cues(
        no_beats,
        {"enabled": True, "flash": {"max_count": 1}, "zoom": False, "title": {"text": "Salut"}},
    )
    flash = next(cue for cue in fallback if cue["effect"] == "flash")
    assert flash["fallback_grid"] is True
    assert flash["time"] == 0.0  # first segment start

    # Title never runs past the timeline.
    long_title = select_effects_cues(
        plan,
        {
            "enabled": True,
            "flash": False,
            "zoom": False,
            "title": {"text": "Lung", "start": 7.0, "duration": 5.0},
        },
    )
    assert long_title[0]["duration"] == pytest.approx(1.0, abs=0.01)


def test_transition_cues_center_on_cuts_and_skip_zoom(tmp_path: Path) -> None:
    plan = _plan(tmp_path, duration=8.0)
    cues = select_effects_cues(
        plan,
        {
            "enabled": True,
            "flash": False,
            "title": False,
            "zoom": {"enabled": True, "every_beats": 1, "duration": 0.32},
            "transitions": {"enabled": True},
        },
    )
    transitions = [cue for cue in cues if cue["effect"] == "transition"]
    assert len(transitions) == 1
    cue = transitions[0]
    assert cue["cut_time"] == 4.0
    assert cue["style"] == "whip"
    assert cue["intensity"] == 1.0
    assert cue["duration"] == pytest.approx(0.45, abs=0.01)
    assert cue["time"] == pytest.approx(4.0 - 0.225, abs=0.01)
    assert cue["end"] == pytest.approx(4.0 + 0.225, abs=0.01)
    assert cue["on_beat"] is True
    # Zoom punch-ins drive the same #stage transform; none may overlap a transition.
    zooms = [cue for cue in cues if cue["effect"] == "zoom"]
    assert zooms
    assert all(
        zoom["time"] + zoom["duration"] <= cue["time"] - 0.02 + 1e-6
        or zoom["time"] >= cue["end"] + 0.02 - 1e-6
        for zoom in zooms
    )


def test_transition_styles_cycle_on_multiple_cuts_and_respect_limit(tmp_path: Path) -> None:
    plan = _plan(tmp_path, duration=8.0)
    plan["segments"] = [
        {
            "index": index,
            "clip": "a.mp4",
            "source_in": 0.0,
            "source_out": 2.0,
            "duration": 2.0,
            "timeline_start": index * 2.0,
            "timeline_end": (index + 1) * 2.0,
            "frames": 60,
        }
        for index in range(4)
    ]
    plan["diagnostics"].update({"segments": 4, "cuts": 3})
    base = {
        "enabled": True,
        "flash": False,
        "zoom": False,
        "title": False,
        "transitions": {"enabled": True, "style": "auto", "duration": 0.4},
    }
    cues = select_effects_cues(plan, base)
    transitions = [cue for cue in cues if cue["effect"] == "transition"]
    assert [cue["cut_time"] for cue in transitions] == [2.0, 4.0, 6.0]
    assert [cue["style"] for cue in transitions] == ["whip", "zoomblur", "glitch"]

    limited = select_effects_cues(
        plan, {**base, "transitions": {**base["transitions"], "max_count": 2}}
    )
    limited_cuts = [
        cue["cut_time"] for cue in limited if cue["effect"] == "transition"
    ]
    assert limited_cuts == [2.0, 6.0]

    leak = select_effects_cues(
        plan,
        {**base, "transitions": {**base["transitions"], "style": "lightleak", "seed": 4}},
    )
    leak_cues = [cue for cue in leak if cue["effect"] == "transition"]
    assert len(leak_cues) == 3
    assert all(cue["style"] == "lightleak" for cue in leak_cues)


def test_transitions_can_follow_beats_and_cut_edges_are_clamped(tmp_path: Path) -> None:
    plan = _plan(tmp_path, duration=8.0)
    cues = select_effects_cues(
        plan,
        {
            "enabled": True,
            "flash": False,
            "zoom": False,
            "title": False,
            "transitions": {
                "enabled": True,
                "at": "beats",
                "every_beats": 4,
                "style": "glitch",
                "duration": 0.3,
            },
        },
    )
    transitions = [cue for cue in cues if cue["effect"] == "transition"]
    # Beats run 0.5, 1.0 ... 7.5; every 4th beat is 0.5, 2.5, 4.5, 6.5.
    assert [cue["cut_time"] for cue in transitions] == [0.5, 2.5, 4.5, 6.5]
    assert all(cue["style"] == "glitch" for cue in transitions)
    assert all(cue["time"] >= 0.0 and cue["end"] <= 8.0 + 1e-6 for cue in transitions)

    # A single-segment (uncut) timeline has no cuts, so no transitions are placed there.
    plan["segments"] = plan["segments"][:1]
    plan["segments"][0]["timeline_end"] = 8.0
    plan["segments"][0]["duration"] = 8.0
    plan["segments"][0]["source_out"] = 8.0
    cuts_only = select_effects_cues(
        plan,
        {
            "enabled": True,
            "flash": False,
            "zoom": False,
            "title": False,
            "transitions": {"enabled": True, "at": "cuts"},
        },
    )
    assert [cue for cue in cuts_only if cue["effect"] == "transition"] == []


def test_disabled_effects_select_nothing(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    assert select_effects_cues(plan, {"enabled": False}) == []
    assert select_effects_cues(plan, None) == []


# --------------------------------------------------------------------------- HTML


def test_html_is_a_valid_hyperframes_composition(tmp_path: Path) -> None:
    plan = _plan(tmp_path, duration=6.0)
    options = normalize_effects(
        {
            "enabled": True,
            "title": {"text": "Știu că e Crăciun", "subtitle": "FramaFlux", "beat": 2, "position": "top"},
        }
    )
    html = build_hyperframes_html(plan, options)
    assert 'data-composition-id="main"' in html
    assert 'data-duration="6"' in html
    assert 'data-width="1280"' in html and 'data-height="720"' in html
    assert 'data-fps="30"' in html
    assert 'src="assets/gsap.min.js"' in html
    assert 'src="assets/base.mp4"' in html
    assert 'window.__timelines["main"] = tl;' in html
    assert "tl.seek(0);" in html
    assert "Știu că e Crăciun" in html
    assert "FramaFlux" in html
    # Cue times from the plan's beats reach the GSAP timeline.
    assert 'tl.fromTo("#flash"' in html
    assert 'tl.to("#stage"' in html
    # Title on beat 2 (beats start at 0.5s every 0.5s -> 1.5s).
    assert 'tl.fromTo("#title-inner"' in html
    assert "1.5);" in html


def test_html_includes_optional_transition_animations_and_overlays(tmp_path: Path) -> None:
    plan = _plan(tmp_path, duration=8.0)
    plain = normalize_effects(
        {"enabled": True, "flash": False, "zoom": False, "title": False}
    )
    html = build_hyperframes_html(plan, plain)
    assert 'id="leak"' not in html and 'id="glitch"' not in html

    for style in TRANSITION_STYLES:
        options = normalize_effects(
            {
                "enabled": True,
                "flash": False,
                "zoom": False,
                "title": False,
                "transitions": {"enabled": True, "style": style, "duration": 0.4},
            }
        )
        html = build_hyperframes_html(plan, options)
        assert 'window.__timelines["main"] = tl;' in html
        assert 'tl.fromTo("#stage"' in html
        assert "#base-video" in html
        if style == "lightleak":
            assert 'id="leak"' in html
            assert 'tl.fromTo("#leak"' in html
            assert "mix-blend-mode: screen" in html
        if style == "glitch":
            assert 'id="glitch"' in html
            assert 'tl.fromTo("#glitch"' in html
            assert "hue-rotate" in html
        if style not in ("lightleak", "glitch"):
            assert 'id="leak"' not in html and 'id="glitch"' not in html

    mixed = normalize_effects(
        {
            "enabled": True,
            "flash": False,
            "zoom": False,
            "title": False,
            "transitions": {"enabled": True, "style": "auto"},
        }
    )
    mixed_html = build_hyperframes_html(plan, mixed)
    assert 'tl.fromTo("#stage"' in mixed_html
    assert 'id="leak"' not in mixed_html


def test_html_escapes_user_text(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    options = normalize_effects(
        {"enabled": True, "title": {"text": '<script>alert("x")</script>', "font": "Georgia; }"}}
    )
    html = build_hyperframes_html(plan, options)
    assert "<script>alert" not in html
    assert "&lt;script&gt;" in html
    # The style break was stripped, leaving a plain font family.
    assert 'font-family: "Georgia",' in html
    assert 'font-family: "Georgia;' not in html


# --------------------------------------------------------------------------- project files


def test_project_files_are_written(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    base = tmp_path / "base.mp4"
    base.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
    summary = build_hyperframes_project(
        plan, base, tmp_path / "proj", {"enabled": True}, prepare_video=False
    )
    project = tmp_path / "proj"
    assert (project / "index.html").is_file()
    assert (project / "hyperframes.json").is_file()
    assert (project / "meta.json").is_file()
    assert (project / "assets" / "gsap.min.js").is_file()
    assert (project / "assets" / "base.mp4").read_bytes() == base.read_bytes()
    saved = json.loads((project / "effects.json").read_text(encoding="utf-8"))
    assert saved["version"] == 1
    assert saved["active"] == ["flash", "zoom", "title"]
    assert saved["cues"] == summary["cues"]
    assert saved["width"] == 1280 and saved["fps"] == 30
    assert summary["project"] == str(project)


def test_project_requires_active_effects_and_base_video(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    base = tmp_path / "base.mp4"
    base.write_bytes(b"x")
    with pytest.raises(FramaFluxError, match="Niciun efect activat"):
        build_hyperframes_project(
            plan,
            base,
            tmp_path / "proj",
            {"enabled": True, "flash": False, "zoom": False, "title": False},
            prepare_video=False,
        )
    with pytest.raises(FramaFluxError, match="nu există"):
        build_hyperframes_project(
            plan, tmp_path / "missing.mp4", tmp_path / "proj2", {"enabled": True}, prepare_video=False
        )


# --------------------------------------------------------------------------- HyperFrames CLI


def test_hyperframes_command_resolution(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("FRAMAFLUX_HYPERFRAMES_BIN", raising=False)
    monkeypatch.setattr(effects_mod.shutil, "which", lambda name: None)
    with pytest.raises(FramaFluxError, match="HyperFrames CLI"):
        hyperframes_command()
    assert hyperframes_available() is False

    def fake_which(name: str) -> str | None:
        return r"C:\node\npx.cmd" if name == "npx" else None

    monkeypatch.setattr(effects_mod.shutil, "which", fake_which)
    assert hyperframes_command() == [
        r"C:\node\npx.cmd",
        "--yes",
        "hyperframes@0.10.59",
    ]
    assert hyperframes_available() is True

    executable = tmp_path / "hyperframes.cmd"
    executable.write_text("@echo off\n", encoding="utf-8")
    assert hyperframes_command(str(executable)) == [str(executable)]
    monkeypatch.setenv("FRAMAFLUX_HYPERFRAMES_BIN", "node custom-cli.mjs")
    assert hyperframes_command() == ["node", "custom-cli.mjs"]


def test_render_command_shape(tmp_path: Path) -> None:
    cmd = build_hyperframes_render_command(
        tmp_path / "proj", tmp_path / "out.mp4", cli="hyperframes", quality="draft"
    )
    assert cmd == [
        "hyperframes",
        "render",
        "-o",
        str(tmp_path / "out.mp4"),
        "--quality",
        "draft",
        "--quiet",
        str(tmp_path / "proj"),
    ]
    with pytest.raises(FramaFluxError):
        build_hyperframes_render_command(tmp_path, tmp_path / "o.mp4", quality="best")


def _fake_run_factory(behaviour: str):
    def fake_run(cmd, **kwargs):
        out = Path(cmd[cmd.index("-o") + 1])

        class Result:
            returncode = 0
            stdout = "ok"
            stderr = ""

        if behaviour == "write":
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"\x00" * 128)
        elif behaviour == "fail":
            Result.returncode = 1
            Result.stderr = "Render failed: boom"
        return Result()

    return fake_run


def test_render_project_with_fake_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    (project / "index.html").write_text("<html></html>", encoding="utf-8")
    monkeypatch.setattr(effects_mod.subprocess, "run", _fake_run_factory("write"))
    result = render_hyperframes_project(project, tmp_path / "out.mp4", cli="hyperframes")
    assert Path(result["output"]).is_file()
    assert result["size_bytes"] == 128

    monkeypatch.setattr(effects_mod.subprocess, "run", _fake_run_factory("fail"))
    with pytest.raises(FramaFluxError, match="HyperFrames a eșuat"):
        render_hyperframes_project(project, tmp_path / "bad.mp4", cli="hyperframes")
    log = tmp_path / "bad.mp4.hyperframes.log"
    assert log.is_file() and "boom" in log.read_text(encoding="utf-8")

    with pytest.raises(FramaFluxError, match="nu există"):
        render_hyperframes_project(tmp_path / "missing", tmp_path / "o.mp4")


def test_apply_effects_without_render_builds_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = _plan(tmp_path)
    base = tmp_path / "base.mp4"
    base.write_bytes(b"\x00\x00\x00\x18ftypmp42")
    monkeypatch.setattr(
        effects_mod,
        "prepare_base_video",
        lambda source, target, plan_arg: shutil.copyfile(source, Path(target)),
    )
    result = apply_effects(
        plan,
        base,
        tmp_path / "out.mp4",
        project_dir=tmp_path / "proj",
        options={"enabled": True},
        render=False,
    )
    assert result["output"] is None
    assert (tmp_path / "proj" / "index.html").is_file()
    assert result["cues"]
    text = describe_effects(result)
    assert "3 efecte active" in text
    assert "titlu „Efecte Test”" in text

    # The base video is never the output.
    with pytest.raises(FramaFluxError, match="suprascris"):
        apply_effects(
            plan,
            base,
            base,
            project_dir=tmp_path / "proj2",
            options={"enabled": True},
            render=False,
        )


def test_render_plan_with_effects_names_output_and_keeps_base(tmp_path: Path, monkeypatch) -> None:
    plan = _plan(tmp_path)
    base = tmp_path / "base.mp4"
    base.write_bytes(b"\x00\x00\x00\x18ftypmp42")
    calls: dict[str, list] = {"ffmpeg": [], "effects": []}

    def fake_ffmpeg(plan_arg, target, subtitles=None):
        calls["ffmpeg"].append((target, subtitles))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"\x00" * 64)
        return {"output": str(target), "elapsed_seconds": 0.5, "size_bytes": 64}

    def fake_apply(plan_arg, base_video, out_path=None, *, project_dir=None, options=None, **kwargs):
        calls["effects"].append(
            {"base": Path(base_video), "out": Path(out_path), "project_dir": Path(project_dir), "options": options}
        )
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_bytes(b"\x00" * 128)
        return {
            "project": str(project_dir),
            "index": str(Path(project_dir) / "index.html"),
            "active": ["flash", "zoom", "title"],
            "options": options,
            "cues": [{"effect": "flash", "time": 0.5}],
            "elapsed_seconds": 1.0,
            "size_bytes": 128,
        }

    monkeypatch.setattr("framaflux.render._render_plan_ffmpeg", fake_ffmpeg)
    monkeypatch.setattr(effects_mod, "apply_effects", fake_apply)

    result = render_plan(plan, tmp_path / "out.mp4", effects={"enabled": True})
    assert result["output"] == str(tmp_path / "out.mp4")
    assert result["effects"]["active"] == ["flash", "zoom", "title"]
    # The base render was temporary and is cleaned up.
    assert calls["ffmpeg"][0][0] == tmp_path / "out.base.mp4"
    assert not (tmp_path / "out.base.mp4").exists()
    assert calls["effects"][0]["project_dir"] == tmp_path / "efecte-test_efecte"

    # Default output name gets _efecte, after _subtitrari when both are used.
    calls["ffmpeg"].clear()
    calls["effects"].clear()
    monkeypatch.chdir(tmp_path)
    render_plan(plan, None, effects={"enabled": True})
    assert calls["effects"][-1]["out"].name == "efecte-test_8s_efecte.mp4"
    render_plan(plan, None, subtitles=None, effects={"enabled": True})
    assert calls["effects"][-1]["out"].name == "efecte-test_8s_efecte.mp4"

    ass = tmp_path / "subs.ass"
    ass.write_text("[Script Info]\n", encoding="utf-8")
    render_plan(plan, None, subtitles=ass, effects={"enabled": True})
    assert calls["effects"][-1]["out"].name == "efecte-test_8s_subtitrari_efecte.mp4"

    # Disabled effects fall back to the plain FFmpeg path.
    calls["ffmpeg"].clear()
    calls["effects"].clear()
    render_plan(plan, tmp_path / "plain.mp4", effects={"enabled": False})
    assert calls["ffmpeg"] == [(tmp_path / "plain.mp4", None)]
    assert calls["effects"] == []


# --------------------------------------------------------------------------- FFmpeg helpers


@needs_ffmpeg
def test_prepare_base_video_reencodes_for_seeking(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    source = tmp_path / "source.mp4"
    _make_video(source, duration=1.0, size="160x90")
    target = tmp_path / "proj" / "assets" / "base.mp4"
    out = prepare_base_video(source, target, plan)
    assert out == target and target.is_file()
    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=width,height,r_frame_rate",
            "-of",
            "json",
            str(target),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    stream = json.loads(probe.stdout)["streams"][0]
    assert (stream["width"], stream["height"]) == (1280, 720)  # plan format, cropped
    assert stream["r_frame_rate"] == "30/1"


@needs_ffmpeg
def test_mux_audio_restores_soundtrack(tmp_path: Path) -> None:
    video = tmp_path / "video.mp4"
    audio = tmp_path / "audio.mp4"
    _make_video(video)
    _make_video(audio)
    # Strip the audio from the "rendered" video to prove the mux brings it back.
    silent = tmp_path / "silent.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(video), "-an", "-c", "copy", str(silent)],
        check=True,
        capture_output=True,
    )
    out = mux_audio(silent, audio, tmp_path / "muxed.mp4")
    assert out.is_file()
    stream_types = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type",
            "-of",
            "csv=p=0",
            str(out),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert "audio" in stream_types and "video" in stream_types


# --------------------------------------------------------------------------- CLI


def test_cli_parser_effects_defaults() -> None:
    parser = build_parser()
    args = parser.parse_args(["effects", "plan.json"])
    assert args.flash is True and args.zoom is True and args.title is True
    assert args.flash_color == "#FFD24A"
    assert args.zoom_scale == 1.08
    assert args.quality == "looks"
    assert args.no_render is False
    assert args.title_beat is None
    # Transitions stay opt-in.
    assert args.transitions is False
    assert args.transition_style == "auto"
    assert args.transition_duration == 0.45
    assert args.transition_intensity == 1.0
    assert args.transition_at == "cuts"
    assert args.transition_every == 4
    assert args.transition_max == 0
    assert args.transition_seed == 0
    transition_args = parser.parse_args(
        [
            "effects",
            "plan.json",
            "--transitions",
            "--transition-style",
            "glitch",
            "--transition-at",
            "both",
            "--transition-duration",
            "0.6",
            "--transition-intensity",
            "1.4",
            "--transition-every",
            "2",
            "--transition-max",
            "5",
            "--transition-seed",
            "3",
        ]
    )
    assert transition_args.transitions is True
    assert transition_args.transition_style == "glitch"
    assert transition_args.transition_at == "both"
    assert transition_args.transition_duration == 0.6
    assert transition_args.transition_intensity == 1.4
    assert transition_args.transition_every == 2
    assert transition_args.transition_max == 5
    assert transition_args.transition_seed == 3
    custom = parser.parse_args(
        [
            "effects",
            "plan.json",
            "--no-flash",
            "--zoom-scale",
            "1.2",
            "--text",
            "Salut",
            "--title-beat",
            "4",
            "--quality",
            "draft",
            "--no-render",
        ]
    )
    assert custom.flash is False
    assert custom.zoom_scale == 1.2
    assert custom.text == "Salut"
    assert custom.title_beat == 4
    assert custom.quality == "draft"
    assert custom.no_render is True
    render_args = parser.parse_args(["render", "plan.json", "--effects"])
    assert render_args.effects is True


def test_cli_effects_no_render(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from framaflux.cli import main

    plan = _plan(tmp_path)
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    base = tmp_path / "base.mp4"
    base.write_bytes(b"\x00\x00\x00\x18ftypmp42")

    monkeypatch.setattr(
        effects_mod,
        "prepare_base_video",
        lambda source, target, plan_arg: shutil.copyfile(source, Path(target)),
    )
    code = main(
        [
            "effects",
            str(plan_path),
            "--video",
            str(base),
            "--project-dir",
            str(tmp_path / "proj"),
            "--out",
            str(tmp_path / "out.mp4"),
            "--no-render",
            "--no-color",
        ]
    )
    assert code == 0
    assert (tmp_path / "proj" / "index.html").is_file()
    assert not (tmp_path / "out.mp4").exists()  # no render with --no-render

    # Transitions-only project: all classic effects off, transitions on.
    code = main(
        [
            "effects",
            str(plan_path),
            "--video",
            str(base),
            "--project-dir",
            str(tmp_path / "proj_tr"),
            "--out",
            str(tmp_path / "out_tr.mp4"),
            "--no-render",
            "--no-color",
            "--no-flash",
            "--no-zoom",
            "--no-title",
            "--transitions",
            "--transition-style",
            "glitch",
        ]
    )
    assert code == 0
    payload = json.loads(
        (tmp_path / "proj_tr" / "effects.json").read_text(encoding="utf-8")
    )
    assert payload["options"]["transitions"]["enabled"] is True
    assert payload["options"]["transitions"]["style"] == "glitch"
    assert [cue["style"] for cue in payload["cues"] if cue["effect"] == "transition"]

    # A missing base video is a clear error, not a traceback.
    assert main(["effects", str(plan_path), "--video", str(tmp_path / "nope.mp4"), "--no-color"]) == 1
    # No active effect is refused too.
    assert (
        main(
            [
                "effects",
                str(plan_path),
                "--video",
                str(base),
                "--no-flash",
                "--no-zoom",
                "--no-title",
                "--no-color",
            ]
        )
        == 1
    )

