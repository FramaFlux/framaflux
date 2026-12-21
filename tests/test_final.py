"""Tests for the final-video subtitle workflow (no timeline) and transcriber.

The heavy parts (Whisper, ffprobe) are replaced by small fakes; the FFmpeg burn
test runs only when FFmpeg is installed.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from framaflux import final as final_mod
from framaflux import transcribe as transcribe_mod
from framaflux.cli import build_parser, main
from framaflux.errors import FramaFluxError
from framaflux.final import (
    align_script,
    build_final_subtitles,
    build_transcription,
    default_final_base,
    derived_output_stem,
    describe_final,
    describe_transcription,
    output_names,
    read_text_file,
    safe_output_name,
    suggest_final_name,
    suggest_output_label,
    tokenize_text,
)
from framaflux.render import default_final_output_path
from framaflux.subtitles import build_srt

SOURCE_NAME = "colindatori-sc-96BT.mp4"


def _words(*items: tuple[float, float, str]) -> list[dict]:
    return [{"start": start, "end": end, "text": text} for start, end, text in items]


def _fake_probe(path: str | Path) -> dict:
    return {
        "duration": 6.0,
        "width": 1280,
        "height": 720,
        "fps": 30.0,
        "has_audio": True,
        "size_bytes": Path(path).stat().st_size if Path(path).is_file() else 1,
    }


def _fake_transcribe(path: str | Path, **kwargs):
    return {
        "words": _words(
            (0.4, 0.9, "Salut"),
            (1.0, 1.5, "copii"),
            (1.7, 2.2, "azi"),
            (2.3, 2.9, "cantam"),
            (3.1, 3.7, "colindul"),
            (4.0, 4.6, "vesel"),
        ),
        "duration": 6.0,
        "detected_language": "ro",
        "cached": False,
        "device": "cpu",
        "compute_type": "int8",
    }


def _make_video(path: Path, duration: float = 2.0) -> None:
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
            f"color=c=0x203040:s=320x180:r=24:d={duration}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=220:sample_rate=48000:duration={duration}",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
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


# --------------------------------------------------------------------------- naming


def test_name_helpers_and_output_names(tmp_path: Path) -> None:
    assert suggest_final_name("colindatori-sc-96BT") == "colindatori-sc-96 final"
    assert suggest_final_name("colindatori-sc-96_bt") == "colindatori-sc-96 final"
    assert suggest_final_name("colindatori-sc-96 final") == "colindatori-sc-96 final"
    assert suggest_final_name("vară 2026") == "vară 2026"
    assert suggest_final_name("") == "final"
    assert suggest_final_name("BT") == "BT"

    assert safe_output_name('  "dir/vară:2026?.mp4"  ', "x") == "vară_2026_"
    assert safe_output_name("", "fallback") == "fallback"
    assert safe_output_name("a/b/c.ass") == "c"
    assert safe_output_name("nume cu final.mp4") == "nume cu final"
    assert derived_output_stem("colindatori-sc-96 final") == "colindatori-sc-96 final_subtitrari"
    assert derived_output_stem("deja_subtitrari") == "deja_subtitrari"
    assert suggest_output_label(Path(SOURCE_NAME)) == "colindatori-sc-96 final"

    source = tmp_path / SOURCE_NAME
    names = output_names(source)
    assert names["label"] == "colindatori-sc-96 final"
    assert names["video"] == "colindatori-sc-96 final_subtitrari.mp4"
    assert names["ass"] == "colindatori-sc-96 final_subtitrari.ass"
    assert names["srt"] == "colindatori-sc-96 final_subtitrari.srt"
    assert names["json"] == "colindatori-sc-96 final_subtitrari.json"
    assert names["draft_txt"] == "colindatori-sc-96BT_transcriere.txt"
    custom = output_names(source, "Colindători SC 96")
    assert custom["video"] == "Colindători SC 96_subtitrari.mp4"

    assert default_final_base(source) == tmp_path / "colindatori-sc-96 final_subtitrari"
    assert default_final_output_path(source) == tmp_path / "colindatori-sc-96 final_subtitrari.mp4"
    assert default_final_output_path(source, name="Alt Nume") == tmp_path / "Alt Nume_subtitrari.mp4"
    assert default_final_output_path(source, tmp_path) == tmp_path / (
        "colindatori-sc-96 final_subtitrari.mp4"
    )
    assert default_final_output_path(source, tmp_path / "explicit.mp4") == tmp_path / "explicit.mp4"
    # The source video is never the output, whatever the name.
    for label in (None, "final", "colindatori-sc-96BT", "colindatori-sc-96 final_subtitrari"):
        assert default_final_output_path(source, name=label) != source
        assert default_final_base(source, name=label) != source


def test_read_text_file_supports_utf8_utf16_and_cp1250(tmp_path: Path) -> None:
    utf8 = tmp_path / "utf8.txt"
    utf8.write_bytes(b"\xef\xbb\xbf" + "Știu că e Crăciun\r\nA doua linie".encode())
    assert read_text_file(utf8) == "Știu că e Crăciun\nA doua linie"
    utf16 = tmp_path / "utf16.txt"
    utf16.write_bytes("țară școală".encode("utf-16"))
    assert read_text_file(utf16) == "țară școală"
    legacy = tmp_path / "cp1250.txt"
    legacy.write_bytes("Sărbători fericite".encode("cp1250"))
    assert read_text_file(legacy) == "Sărbători fericite"
    with pytest.raises(FramaFluxError, match="nu există"):
        read_text_file(tmp_path / "missing.txt")


def test_tokenize_text_keeps_punctuation_and_diacritics() -> None:
    tokens = tokenize_text("„Salut, copii!” — Astăzi cântăm şoldul.")
    assert tokens == ["„Salut,", "copii!”—", "Astăzi", "cântăm", "șoldul."]
    assert all(token.strip() for token in tokens)
    assert tokenize_text("   ") == []


# --------------------------------------------------------------------------- alignment


def test_align_script_uses_corrected_spelling_and_speech_timings() -> None:
    asr = _words(
        (0.40, 0.90, "Salut"),
        (1.00, 1.50, "copii"),
        (1.70, 2.20, "azi"),
        (2.30, 2.90, "cantam"),
        (3.10, 3.70, "colindul"),
        (4.00, 4.60, "vesel"),
    )
    script = "Salut, copii! Azi cântăm colindul vesel."
    result = align_script(script, asr, 6.0)
    words = result["words"]
    assert [w["text"] for w in words] == ["Salut,", "copii!", "Azi", "cântăm", "colindul", "vesel."]
    stats = result["stats"]
    assert stats == {
        "script_tokens": 6,
        "asr_words": 6,
        "matched": 6,
        "interpolated": 0,
    }
    by_text = {w["text"]: w for w in words}
    # Corrected words (diacritics, comma) keep their corrected text but the ASR timing.
    assert (by_text["Azi"]["start"], by_text["Azi"]["end"]) == (1.7, 2.2)
    assert (by_text["cântăm"]["start"], by_text["cântăm"]["end"]) == (2.3, 2.9)
    assert result["warnings"] == []
    # Monotonic timeline.
    assert all(words[i]["end"] <= words[i + 1]["start"] for i in range(len(words) - 1))


def test_align_script_interpolates_unmatched_tokens_between_anchors() -> None:
    asr = _words((0.5, 1.0, "Salut"), (2.0, 2.5, "lume"))
    result = align_script("Salut frumoasă lume", asr, 5.0)
    words = result["words"]
    assert [w["text"] for w in words] == ["Salut", "frumoasă", "lume"]
    assert result["stats"]["matched"] == 2
    assert result["stats"]["interpolated"] == 1
    # The interpolated word fills the gap between the two anchored words.
    assert words[1]["start"] == 1.0
    assert words[1]["end"] == 2.0
    assert words[2]["start"] == 2.0
    # A single interpolated word is normal (corrected name, inflection): no warning.
    assert result["warnings"] == []

    # Many unmatched words trigger an explicit warning, never silent drift.
    sparse = align_script("Salut una doua trei patru", _words((0.5, 1.0, "Salut")), 5.0)
    assert sparse["stats"]["matched"] == 1
    assert any("s-a potrivit" in w for w in sparse["warnings"])
    assert all(0.5 <= w["start"] <= w["end"] <= 5.0 for w in sparse["words"][1:])


def test_align_script_without_speech_spreads_words_and_warns() -> None:
    result = align_script("Unu doi trei", [], 6.0)
    words = result["words"]
    assert len(words) == 3
    assert words[0]["start"] == 0.0
    assert words[-1]["end"] == pytest.approx(6.0, abs=0.01)
    assert all(words[i]["start"] <= words[i + 1]["start"] for i in range(len(words) - 1))
    assert any("repartizate uniform" in w for w in result["warnings"])
    assert result["stats"]["matched"] == 0


def test_align_script_unrelated_script_and_empty_text() -> None:
    asr = _words((0.2, 0.6, "alpha"), (0.8, 1.2, "beta"))
    result = align_script("rezultat complet diferit", asr, 3.0)
    assert len(result["words"]) == 3
    assert result["stats"]["matched"] == 0
    assert any("nu seamănă" in w for w in result["warnings"])
    empty = align_script("   ", asr, 3.0)
    assert empty["words"] == []
    assert empty["stats"]["script_tokens"] == 0


def test_align_script_clamps_out_of_range_and_zero_length_asr_words() -> None:
    asr = _words((9.0, 12.0, "după"), (0.0, 0.0, "Scurt"), (0.2, 0.1, "invers"))
    result = align_script("dupa scurt invers", asr, 4.0)
    words = result["words"]
    assert all(0.0 <= w["start"] <= w["end"] <= 4.0 for w in words)
    assert [w["start"] for w in words] == sorted(w["start"] for w in words)
    # The word starting after the video duration is ignored; the other two are matched.
    assert result["stats"]["asr_words"] == 2
    assert result["stats"]["matched"] == 2


# --------------------------------------------------------------------------- builds


def test_build_transcription_exports_editable_draft_and_bundle(tmp_path: Path) -> None:
    media = tmp_path / "colindatori.mp4"
    media.write_bytes(b"video")
    out = tmp_path / "out" / "draft"
    result = build_transcription(
        media,
        model="small",
        language="ro",
        out=out,
        progress=None,
        transcribe_fn=_fake_transcribe,
        probe_fn=_fake_probe,
    )
    paths = result["paths"]
    assert set(paths) == {"ass", "srt", "json", "txt"}
    for path in paths.values():
        assert Path(path).is_file()
    draft = Path(paths["txt"]).read_text(encoding="utf-8")
    assert draft.split() == ["Salut", "copii", "azi", "cantam", "colindul", "vesel"]
    payload = json.loads(Path(paths["json"]).read_text(encoding="utf-8"))
    assert payload["source"] == "transcribe"
    assert payload["stats"]["cues"] >= 1
    assert payload["stats"]["recognized_words"] == 6
    assert payload["stats"]["device"] == "cpu"
    assert "{\\k" in Path(paths["ass"]).read_text(encoding="utf-8")
    srt = Path(paths["srt"]).read_text(encoding="utf-8")
    assert "-->" in srt
    assert describe_transcription(result)
    # Default base lives next to the media, never over it.
    assert final_mod.default_transcription_base(media) == tmp_path / "colindatori_transcriere"


def test_build_transcription_without_speech_warns_and_writes_empty_txt(tmp_path: Path) -> None:
    media = tmp_path / "mut.mp4"
    media.write_bytes(b"video")

    def silent_transcribe(path, **kwargs):
        return {"words": [], "duration": 3.0, "detected_language": "", "cached": False}

    result = build_transcription(
        media,
        out=tmp_path / "mut",
        transcribe_fn=silent_transcribe,
        probe_fn=_fake_probe,
    )
    assert result["cues"] == []
    assert result["text"] == ""
    assert Path(result["paths"]["txt"]).read_text(encoding="utf-8") == ""
    assert any("Nu am găsit vorbire" in w for w in result["warnings"])


def test_build_final_subtitles_with_corrected_text_and_source_untouched(tmp_path: Path) -> None:
    source = tmp_path / SOURCE_NAME
    source.write_bytes(b"original-video-bytes")
    before = source.read_bytes()
    script = "Salut, copii! Azi cântăm colindul vesel."
    result = build_final_subtitles(
        source,
        text=script,
        style={"font": "Arial", "color": "#FFFFFF", "highlight": "#FFD24A", "highlight_mode": "sweep"},
        model="small",
        language="ro",
        transcribe_fn=_fake_transcribe,
        probe_fn=_fake_probe,
    )
    assert source.read_bytes() == before
    base = tmp_path / "colindatori-sc-96 final_subtitrari"
    for suffix in (".ass", ".srt", ".json"):
        assert Path(f"{base}{suffix}").is_file()
    assert result["stats"]["source"] == "final+text"
    assert result["stats"]["aligned"] == {
        "script_tokens": 6,
        "asr_words": 6,
        "matched": 6,
        "interpolated": 0,
    }
    payload = json.loads((tmp_path / "colindatori-sc-96 final_subtitrari.json").read_text(encoding="utf-8"))
    assert payload["source"] == "final+text"
    assert payload["project"]["name"] == "colindatori-sc-96 final"
    assert payload["style"]["highlight_mode"] == "sweep"
    assert payload["video"]["file"] == SOURCE_NAME
    assert payload["text"] == script
    all_words = [w["text"] for cue in payload["cues"] for w in cue["words"]]
    assert "Azi" in all_words and "cântăm" in all_words
    # Corrected diacritics appear in the ASS/SRT as UTF-8.
    ass = Path(f"{base}.ass").read_text(encoding="utf-8")
    assert "Azi" in ass and "cântăm" in ass and "{\\kf" in ass
    assert "Azi" in build_srt(result["cues"])
    assert "text aliniat 6/6 cuvinte" in describe_final(result)


def test_build_final_subtitles_without_text_uses_direct_transcription(tmp_path: Path) -> None:
    source = tmp_path / "final.mp4"
    source.write_bytes(b"video")
    result = build_final_subtitles(
        source,
        transcribe_fn=_fake_transcribe,
        probe_fn=_fake_probe,
    )
    assert result["stats"]["source"] == "final"
    assert result["alignment"] is None
    assert len(result["cues"]) >= 1
    assert (tmp_path / "final_subtitrari.ass").is_file()
    assert "fără text atașat" in describe_final(result)

    def silent(path, **kwargs):
        return {"words": [], "duration": 6.0, "detected_language": "ro", "cached": False}

    empty = build_final_subtitles(source, out=tmp_path / "empty", transcribe_fn=silent, probe_fn=_fake_probe)
    assert empty["cues"] == []
    assert any("Nu am găsit vorbire" in w for w in empty["warnings"])


def test_build_final_subtitles_with_text_but_no_speech_warns(tmp_path: Path) -> None:
    source = tmp_path / "final.mp4"
    source.write_bytes(b"video")

    def silent(path, **kwargs):
        return {"words": [], "duration": 6.0, "detected_language": "ro", "cached": False}

    result = build_final_subtitles(
        source,
        text="Un text fără voce",
        transcribe_fn=silent,
        probe_fn=_fake_probe,
    )
    # Tokens are still spread over the video duration (so the user sees them) with a warning.
    assert len(result["cues"]) >= 1
    assert any("repartizate uniform" in w for w in result["warnings"])

    empty_text = build_final_subtitles(
        source,
        text="   ",
        out=tmp_path / "blank",
        transcribe_fn=silent,
        probe_fn=_fake_probe,
    )
    assert empty_text["cues"] == []


def test_build_final_subtitles_rejects_zero_duration_and_validates_style(tmp_path: Path) -> None:
    source = tmp_path / "final.mp4"
    source.write_bytes(b"video")

    def zero_probe(path):
        return {"duration": 0.0, "width": 1920, "height": 1080, "fps": 30.0}

    with pytest.raises(FramaFluxError, match="durata"):
        build_final_subtitles(source, probe_fn=zero_probe, transcribe_fn=_fake_transcribe)
    with pytest.raises(FramaFluxError, match="[Cc]uloare"):
        build_final_subtitles(
            source,
            style={"highlight": "nu-e-culoare"},
            probe_fn=_fake_probe,
            transcribe_fn=_fake_transcribe,
        )
    with pytest.raises(FramaFluxError, match="nu există"):
        build_final_subtitles(tmp_path / "missing.mp4", transcribe_fn=_fake_transcribe)


def test_language_and_model_choices_validate() -> None:
    assert transcribe_mod.DEFAULT_MODEL == "medium"
    assert transcribe_mod.normalize_language("ro") == "ro"
    assert transcribe_mod.normalize_language("auto") == ""
    assert transcribe_mod.normalize_language("") == ""
    for code in ("en", "fr", "de", "es", "it", "pt", "nl", "hu"):
        assert transcribe_mod.normalize_language(code) == code
    with pytest.raises(FramaFluxError, match="Limba"):
        transcribe_mod.normalize_language("xx")
    parser = build_parser()
    args = parser.parse_args(["final", "video.mp4", "--language", "fr", "--model", "small"])
    assert args.language == "fr" and args.model == "small"
    default_args = parser.parse_args(["final", "video.mp4"])
    assert default_args.model == "medium" and default_args.language == "ro"
    assert parser.parse_args(["transcribe", "a.mp4"]).model == "medium"
    with pytest.raises(SystemExit):
        parser.parse_args(["final", "video.mp4", "--language", "xx"])


# --------------------------------------------------------------------------- CLI


def test_cli_transcribe_and_final_with_fake_whisper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    media = tmp_path / "interviu.mp4"
    media.write_bytes(b"video")
    monkeypatch.setattr(final_mod, "probe_clip", _fake_probe)
    monkeypatch.setattr(final_mod, "transcribe_file", _fake_transcribe)

    assert main(["transcribe", str(media), "--model", "small", "--no-color", "--no-vad"]) == 0
    out = capsys.readouterr().out
    assert "Draft text editabil" in out and "Draftul" not in out
    base = tmp_path / "interviu_transcriere"
    assert Path(f"{base}.txt").is_file() and "colindul" in Path(f"{base}.txt").read_text(encoding="utf-8")
    assert Path(f"{base}.ass").is_file() and Path(f"{base}.srt").is_file()
    assert json.loads(Path(f"{base}.json").read_text(encoding="utf-8"))["source"] == "transcribe"

    source = tmp_path / SOURCE_NAME
    source.write_bytes(b"original")
    script = tmp_path / "text corectat.txt"
    script.write_text("Salut, copii! Azi cântăm colindul vesel.\n", encoding="utf-8")
    code = main(
        [
            "final",
            str(source),
            "--text",
            str(script),
            "--model",
            "small",
            "--font",
            "Arial",
            "--highlight",
            "#00FF00",
            "--highlight-mode",
            "active",
            "--no-render",
            "--no-color",
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "Subtitrări generate" in out
    assert "colindatori-sc-96 final_subtitrari.ass" in out
    assert source.read_bytes() == b"original"
    bundle = tmp_path / "colindatori-sc-96 final_subtitrari"
    assert Path(f"{bundle}.ass").is_file() and Path(f"{bundle}.srt").is_file()
    payload = json.loads(Path(f"{bundle}.json").read_text(encoding="utf-8"))
    assert payload["text"] == "Salut, copii! Azi cântăm colindul vesel."
    assert payload["style"]["highlight"] == "#00FF00"
    assert payload["style"]["highlight_mode"] == "active"
    assert payload["stats"]["aligned"]["matched"] == 6
    assert not Path("colindatori-sc-96BT_subtitrari.mp4").exists()

    # Explicit --name and --out directory.
    named = tmp_path / "iesiri"
    named.mkdir()
    assert (
        main(
            [
                "final",
                str(source),
                "--name",
                "Colindători SC 96",
                "--out",
                str(named),
                "--no-render",
                "--no-color",
                "--model",
                "small",
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert (named / "Colindători SC 96_subtitrari.ass").is_file()
    named_payload = json.loads((named / "Colindători SC 96_subtitrari.json").read_text(encoding="utf-8"))
    assert named_payload["project"]["name"] == "Colindători SC 96"
    assert named_payload["source"] == "final"

    # Validation errors return code 1 and never touch the source.
    assert main(["final", str(tmp_path / "nope.mp4"), "--no-color"]) == 1
    assert main(["final", str(source), "--highlight", "verde", "--no-color"]) == 1
    capsys.readouterr()
    assert source.read_bytes() == b"original"


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg lipsește")
def test_cli_final_real_ffmpeg_burn_keeps_source_intact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    source = tmp_path / SOURCE_NAME
    _make_video(source, duration=2.5)
    before = source.read_bytes()

    def short_transcribe(path, **kwargs):
        return {
            "words": _words((0.3, 0.8, "Salut"), (0.9, 1.4, "copii"), (1.5, 2.0, "azi")),
            "duration": 2.5,
            "detected_language": "ro",
            "cached": True,
        }

    monkeypatch.setattr(final_mod, "transcribe_file", short_transcribe)
    code = main(
        [
            "final",
            str(source),
            "--text",
            "Salut copii astăzi",
            "--model",
            "small",
            "--font",
            "Georgia",
            "--highlight",
            "#FF0000",
            "--preset",
            "ultrafast",
            "--no-color",
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    output = tmp_path / "colindatori-sc-96 final_subtitrari.mp4"
    assert output.is_file() and output.stat().st_size > 1000
    assert output.read_bytes()[:12].find(b"ftyp") >= 0
    assert source.read_bytes() == before
    assert "Sursa intactă" in out
    assert (tmp_path / "colindatori-sc-96 final_subtitrari.ass").is_file()

    # A second run with a different --name derives a different file, source intact.
    assert (
        main(
            [
                "final",
                str(source),
                "--name",
                "varianta 2",
                "--no-render",
                "--no-color",
                "--model",
                "small",
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert (tmp_path / "varianta 2_subtitrari.ass").is_file()
    assert source.read_bytes() == before


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg lipsește")
def test_cli_burn_command_derives_name_and_never_overwrites(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / SOURCE_NAME
    _make_video(source, duration=1.5)
    ass = tmp_path / "custom.ass"
    ass.write_text(
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 320\nPlayResY: 180\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: Default,Arial,24,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,1,0,2,10,10,10,1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        "Dialogue: 0,0:00:00.10,0:00:01.00,Default,,0,0,0,,{\\k20}Salut {\\k30}copii\n",
        encoding="utf-8",
    )
    before = source.read_bytes()
    assert main(["burn", str(source), str(ass), "--preset", "ultrafast", "--no-color"]) == 0
    capsys.readouterr()
    output = tmp_path / "colindatori-sc-96 final_subtitrari.mp4"
    assert output.is_file() and source.read_bytes() == before
    assert json.loads(json.dumps(str(output))).endswith(".mp4")
