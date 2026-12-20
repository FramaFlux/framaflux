"""Tests for the FCP7 XML (xmeml) timeline export used by Adobe Premiere Pro."""

from __future__ import annotations

import copy
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote

import pytest

from framaflux.cli import main
from framaflux.config import DEFAULT_CONFIG
from framaflux.errors import FramaFluxError
from framaflux.plan import build_plan
from framaflux.premiere import build_fcp7_xml, export_premiere, path_url
from framaflux.scan import write_json


def _make_plan(tmp_path: Path, *, reuse: bool = False) -> dict:
    folder = tmp_path / "clips"
    folder.mkdir(exist_ok=True)
    files = (
        ["clip1.mp4", "clip2.mp4"]
        if reuse
        else ["clip1.mp4", "clip2.mp4", "clip3.mp4", "clip4.mp4"]
    )
    clips = [
        {
            "file": name,
            "path": str(folder / name),
            "duration": 6.0,
            "width": 1280,
            "height": 720,
            "fps": 30.0,
            "rotation": 0,
            "video_codec": "h264",
            "pix_fmt": "yuv420p",
            "has_audio": False,
            "audio_codec": "",
        }
        for name in files
    ]
    scan = {"folder": str(folder), "clip_count": len(clips), "clips": clips}
    beats_at = [round(0.5 + 0.5 * i, 3) for i in range(60)]
    beats = {
        "file": str(tmp_path / "song.mp3"),
        "duration": 30.0,
        "sample_rate": 22050,
        "bpm": 120.0,
        "beat_count": len(beats_at),
        "beats": beats_at,
        "beat_energy": [0.5] * len(beats_at),
        "warnings": [],
    }
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["project"].update({"width": 1280, "height": 720, "fps": 30})
    cfg["timeline"].update(
        {
            "target_duration": 10.0,
            "duration_tolerance": 1.0,
            "cut_mode": "fixed",
            "cut_every_beats": 2,
            "order": "folder",
        }
    )
    return build_plan(scan, beats, cfg, name="Test Premiere")


def test_xml_sequence_and_video_clipitems_match_plan(tmp_path: Path) -> None:
    plan = _make_plan(tmp_path)
    root = ET.fromstring(build_fcp7_xml(plan))

    assert root.tag == "xmeml"
    assert root.attrib["version"] == "4"
    sequence = root.find("sequence")
    assert sequence is not None
    assert sequence.findtext("name") == "Test Premiere"
    assert int(sequence.findtext("duration") or 0) == plan["timeline"]["total_frames"]
    assert sequence.findtext("rate/timebase") == "30"
    assert sequence.findtext("rate/ntsc") == "FALSE"
    assert sequence.findtext("timecode/string") == "00:00:00:00"
    assert sequence.findtext("media/video/format/samplecharacteristics/width") == "1280"
    assert sequence.findtext("media/video/format/samplecharacteristics/height") == "720"

    items = sequence.findall("media/video/track/clipitem")
    assert len(items) == len(plan["segments"]) >= 4
    folder = Path(plan["clips"]["folder"])
    previous_end = 0
    first_file_id: dict[str, str] = {}
    for index, (item, seg) in enumerate(zip(items, plan["segments"], strict=True), start=1):
        assert item.attrib["id"] == f"clipitem-v-{index}"
        assert item.findtext("name") == seg["clip"]
        assert int(item.findtext("start") or -1) == seg["start_frame"] == previous_end
        assert int(item.findtext("end") or -1) == seg["end_frame"]
        in_frame = int(item.findtext("in") or -1)
        out_frame = int(item.findtext("out") or -1)
        assert in_frame == round(seg["source_in"] * 30)
        assert out_frame == in_frame + seg["frames"]
        assert out_frame - in_frame == seg["end_frame"] - seg["start_frame"]
        assert int(item.findtext("duration") or 0) >= out_frame
        assert item.findtext("sourcetrack/mediatype") == "video"

        file_el = item.find("file")
        assert file_el is not None
        if seg["clip"] in first_file_id:
            assert file_el.attrib["id"] == first_file_id[seg["clip"]]
            assert file_el.findtext("pathurl") is None
        else:
            first_file_id[seg["clip"]] = file_el.attrib["id"]
            assert file_el.findtext("name") == seg["clip"]
            assert file_el.findtext("media/video/samplecharacteristics/width") == "1280"
            url = file_el.findtext("pathurl") or ""
            assert url.startswith("file://localhost/")
            decoded = Path(unquote(url[len("file://localhost/") :])).resolve()
            assert decoded == (folder / seg["clip"]).resolve()
        previous_end = seg["end_frame"]
    assert previous_end == plan["timeline"]["total_frames"]


def test_xml_audio_track_spans_sequence_with_soundtrack(tmp_path: Path) -> None:
    plan = _make_plan(tmp_path)
    root = ET.fromstring(build_fcp7_xml(plan))
    audio = root.find("sequence/media/audio")
    assert audio is not None
    assert audio.findtext("numOutputChannels") == "2"
    assert audio.findtext("format/samplecharacteristics/samplerate") == "48000"
    items = audio.findall("track/clipitem")
    assert len(items) == 1
    item = items[0]
    total_frames = plan["timeline"]["total_frames"]
    assert item.findtext("name") == "song.mp3"
    assert int(item.findtext("start") or -1) == 0
    assert int(item.findtext("end") or -1) == total_frames
    assert int(item.findtext("in") or -1) == 0
    assert int(item.findtext("out") or -1) == total_frames
    assert item.findtext("sourcetrack/mediatype") == "audio"
    file_el = item.find("file")
    assert file_el is not None
    assert file_el.findtext("media/audio/channelcount") == "2"
    url = file_el.findtext("pathurl") or ""
    decoded = Path(unquote(url[len("file://localhost/") :])).resolve()
    assert decoded == (tmp_path / "song.mp3").resolve()


def test_xml_adds_cut_markers_with_music_reasons(tmp_path: Path) -> None:
    plan = _make_plan(tmp_path)
    root = ET.fromstring(build_fcp7_xml(plan))
    markers = root.findall("sequence/marker")
    assert len(markers) == len(plan["segments"]) - 1
    for marker, seg in zip(markers, plan["segments"][1:], strict=True):
        assert int(marker.findtext("in") or -1) == seg["start_frame"]
        # Point marker encoded the way Premiere does it: out=-1, plus color.
        assert marker.findtext("out") == "-1"
        assert marker.findtext("pproColor") == "4294741314"
        assert str(seg["cut_reason"]) in (marker.findtext("name") or "")


def test_reused_clip_shares_one_file_definition(tmp_path: Path) -> None:
    plan = _make_plan(tmp_path, reuse=True)
    root = ET.fromstring(build_fcp7_xml(plan))
    items = root.findall("sequence/media/video/track/clipitem")
    names = [item.findtext("name") for item in items]
    assert len(set(names)) == 2
    assert len(names) > 2
    first_id: dict[str, str] = {}
    for item in items:
        name = item.findtext("name") or ""
        file_el = item.find("file")
        assert file_el is not None
        if name in first_id:
            assert file_el.attrib["id"] == first_id[name]
            assert file_el.findtext("pathurl") is None
        else:
            first_id[name] = file_el.attrib["id"]
            assert file_el.findtext("pathurl")


def test_path_url_encodes_spaces_and_unicode(tmp_path: Path) -> None:
    target = tmp_path / "colindatori sc. 96" / "E Crăciun în suflet.mp3"
    url = path_url(target)
    assert url.startswith("file://localhost/")
    assert " " not in url
    assert "%20" in url
    assert "%C4%83" in url
    assert unquote(url[len("file://localhost/") :]) == target.resolve().as_posix()


def test_export_premiere_cli_writes_xml(tmp_path: Path) -> None:
    plan = _make_plan(tmp_path)
    plan_path = tmp_path / "plan.json"
    write_json(plan_path, plan)
    out = tmp_path / "out" / "timeline.xml"
    assert main(["export-premiere", str(plan_path), "-o", str(out)]) == 0
    assert out.is_file()
    text = out.read_text(encoding="utf-8")
    assert text.startswith('<?xml version="1.0" encoding="UTF-8"?>')
    assert "<!DOCTYPE xmeml>" in text
    root = ET.fromstring(text)
    items = root.findall("sequence/media/video/track/clipitem")
    assert len(items) == len(plan["segments"])


def test_export_premiere_default_path_and_invalid_plan(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = _make_plan(tmp_path)
    monkeypatch.chdir(tmp_path)
    out = export_premiere(plan)
    assert out == Path("output") / "test-premiere_premiere.xml"
    assert out.is_file()
    with pytest.raises(FramaFluxError):
        build_fcp7_xml({"version": 999})
