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
from framaflux.premiere import (
    AudioInfo,
    build_fcp7_xml,
    build_final_fcp7_xml,
    export_premiere,
    path_url,
)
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
    outputs = audio.findall("outputs/group")
    assert [group.findtext("index") for group in outputs] == ["1", "2"]
    assert [group.findtext("numchannels") for group in outputs] == ["1", "1"]
    assert [group.findtext("channel/index") for group in outputs] == ["1", "2"]

    tracks = audio.findall("track")
    assert len(tracks) == 2
    total_frames = plan["timeline"]["total_frames"]
    for channel, track in enumerate(tracks, start=1):
        assert track.attrib["premiereTrackType"] == "Stereo"
        assert track.attrib["totalExplodedTrackCount"] == "2"
        assert track.attrib["currentExplodedTrackIndex"] == str(channel - 1)
        assert track.findtext("enabled") == "TRUE"
        assert track.findtext("locked") == "FALSE"
        assert track.findtext("outputchannelindex") == str(channel)
    left, right = (track.find("clipitem") for track in tracks)
    assert left is not None and right is not None
    assert left.attrib["id"] == "clipitem-a-1"
    assert right.attrib["id"] == "clipitem-a-2"
    for channel, item in ((1, left), (2, right)):
        assert item.attrib["premiereChannelType"] == "stereo"
        assert item.findtext("name") == "song.mp3"
        assert item.findtext("enabled") == "TRUE"
        assert int(item.findtext("start") or -1) == 0
        assert int(item.findtext("end") or -1) == total_frames
        assert int(item.findtext("in") or -1) == 0
        assert int(item.findtext("out") or -1) == total_frames
        assert item.findtext("sourcetrack/mediatype") == "audio"
        assert item.findtext("sourcetrack/trackindex") == str(channel)
        assert [link.findtext("linkclipref") for link in item.findall("link")] == [
            "clipitem-a-1",
            "clipitem-a-2",
        ]
    file_el = left.find("file")
    assert file_el is not None
    assert right.find("file") is not None
    assert right.find("file").findtext("pathurl") is None
    assert file_el.findtext("media/audio/channelcount") == "2"
    assert file_el.findtext("media/audio/samplecharacteristics/samplerate") == "48000"
    url = file_el.findtext("pathurl") or ""
    decoded = Path(unquote(url[len("file://localhost/") :])).resolve()
    assert decoded == (tmp_path / "song.mp3").resolve()


def test_xml_clip_audio_tracks_are_muted_and_aligned(tmp_path: Path) -> None:
    plan = _make_plan(tmp_path)
    probe = lambda _path: AudioInfo(channels=2, sample_rate=48000)
    root = ET.fromstring(build_fcp7_xml(plan, audio_probe=probe))
    audio = root.find("sequence/media/audio")
    assert audio is not None
    tracks = audio.findall("track")
    assert len(tracks) == 4  # soundtrack L/R + clip audio L/R

    video_items = root.findall("sequence/media/video/track/clipitem")
    first_file = video_items[0].find("file")
    assert first_file is not None
    assert first_file.findtext("media/audio/samplecharacteristics/samplerate") == "48000"
    assert first_file.findtext("media/audio/channelcount") == "2"

    for channel, track in ((1, tracks[2]), (2, tracks[3])):
        assert track.attrib["premiereTrackType"] == "Stereo"
        assert track.attrib["currentExplodedTrackIndex"] == str(channel - 1)
        assert track.findtext("enabled") == "TRUE"
        assert track.findtext("outputchannelindex") == str(channel)
        items = track.findall("clipitem")
        assert len(items) == len(plan["segments"])
        for index, (item, seg, video) in enumerate(
            zip(items, plan["segments"], video_items, strict=True),
            start=1,
        ):
            assert item.attrib["id"] == f"clipitem-ac-{index}-{channel}"
            assert item.attrib["premiereChannelType"] == "stereo"
            assert item.findtext("name") == seg["clip"]
            # Muted clip, enabled track: the user can enable selected takes.
            assert item.findtext("enabled") == "FALSE"
            for tag in ("start", "end", "in", "out", "duration"):
                assert item.findtext(tag) == video.findtext(tag)
            assert item.findtext("sourcetrack/mediatype") == "audio"
            assert item.findtext("sourcetrack/trackindex") == str(channel)
            assert item.find("file").attrib["id"] == video.find("file").attrib["id"]
            assert item.find("file").findtext("pathurl") is None
            assert [link.findtext("linkclipref") for link in item.findall("link")] == [
                f"clipitem-ac-{index}-1",
                f"clipitem-ac-{index}-2",
            ]


def test_xml_mono_clip_audio_uses_single_left_track(tmp_path: Path) -> None:
    plan = _make_plan(tmp_path)
    probe = lambda _path: AudioInfo(channels=1, sample_rate=44100)
    root = ET.fromstring(build_fcp7_xml(plan, audio_probe=probe))
    audio = root.find("sequence/media/audio")
    assert audio is not None
    tracks = audio.findall("track")
    assert len(tracks) == 4
    left_items = tracks[2].findall("clipitem")
    right_items = tracks[3].findall("clipitem")
    assert len(left_items) == len(plan["segments"])
    assert right_items == []
    first_file = root.find("sequence/media/video/track/clipitem/file")
    assert first_file is not None
    assert first_file.findtext("media/audio/samplecharacteristics/samplerate") == "44100"
    assert first_file.findtext("media/audio/channelcount") == "1"
    for item in left_items:
        assert item.attrib["premiereChannelType"] == "mono"
        assert item.findtext("enabled") == "FALSE"
        assert item.findtext("sourcetrack/trackindex") == "1"
        assert item.findall("link") == []


def test_xml_reused_clip_audio_shares_video_file_definition(tmp_path: Path) -> None:
    plan = _make_plan(tmp_path, reuse=True)
    probe = lambda _path: AudioInfo(channels=2, sample_rate=48000)
    root = ET.fromstring(build_fcp7_xml(plan, audio_probe=probe))
    video_items = root.findall("sequence/media/video/track/clipitem")
    video_file_ids = {item.findtext("name"): item.find("file").attrib["id"] for item in video_items}
    audio_items = root.findall("sequence/media/audio/track")[2].findall("clipitem")
    assert len(audio_items) == len(plan["segments"]) > len(video_file_ids)
    for item in audio_items:
        assert item.find("file").attrib["id"] == video_file_ids[item.findtext("name")]
        assert item.find("file").findtext("pathurl") is None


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


def test_final_video_xml_has_clip_audio_and_caption_markers(tmp_path: Path) -> None:
    video = tmp_path / "final.mp4"
    video.write_bytes(b"x")
    cues = [
        {"start": 0.0, "end": 1.3, "text": "Pune?i un deget"},
        {"start": 1.3, "end": 2.92, "text": "jos daca a?i"},
    ]
    root = ET.fromstring(
        build_final_fcp7_xml(
            video,
            name="Final Test",
            width=1080,
            height=1920,
            fps=30,
            duration=3.0,
            cues=cues,
            audio_info=AudioInfo(2, 48000),
        )
    )
    sequence = root.find("sequence")
    assert sequence.findtext("duration") == "90"
    assert sequence.findtext("name") == "Final Test"

    video_items = sequence.findall("media/video/track/clipitem")
    assert len(video_items) == 1
    assert video_items[0].findtext("start") == "0"
    assert video_items[0].findtext("end") == "90"
    assert unquote(video_items[0].findtext("file/pathurl")).endswith("final.mp4")
    sample = video_items[0].find("file/media/video/samplecharacteristics")
    assert sample.findtext("width") == "1080" and sample.findtext("height") == "1920"

    audio_items = sequence.findall("media/audio/track/clipitem")
    assert len(audio_items) == 1
    assert audio_items[0].find("file").get("id") == "file-1"

    markers = sequence.findall("marker")
    assert [marker.findtext("name") for marker in markers] == [
        "Pune?i un deget",
        "jos daca a?i",
    ]
    assert markers[0].findtext("in") == "0" and markers[0].findtext("out") == "39"
    assert markers[1].findtext("in") == "39" and markers[1].findtext("out") == "88"
    assert "1.30" in markers[1].findtext("comment")

    # An optional transparent subtitle layer becomes the second video track (V2).
    overlay = tmp_path / "overlay.mov"
    overlay.write_bytes(b"x")
    with_overlay = ET.fromstring(
        build_final_fcp7_xml(
            video,
            duration=3.0,
            cues=cues,
            audio_info=AudioInfo(2, 48000),
            overlay=overlay,
        )
    )
    tracks = with_overlay.find("sequence").findall("media/video/track")
    assert len(tracks) == 2
    overlay_item = tracks[1].find("clipitem")
    assert overlay_item.findtext("alphatype") == "straight"
    assert unquote(overlay_item.findtext("file/pathurl")).endswith("overlay.mov")
    assert overlay_item.findtext("start") == "0" and overlay_item.findtext("end") == "90"

    with pytest.raises(FramaFluxError, match="nu exist"):
        build_final_fcp7_xml(tmp_path / "missing.mp4", duration=1.0)
    with pytest.raises(FramaFluxError, match="durata"):
        build_final_fcp7_xml(video)
    with pytest.raises(FramaFluxError, match="Stratul"):
        build_final_fcp7_xml(video, duration=1.0, overlay=tmp_path / "missing.mov")


def test_plan_xml_with_subtitle_overlay(tmp_path: Path) -> None:
    plan = _make_plan(tmp_path)
    overlay = tmp_path / "overlay.mov"
    overlay.write_bytes(b"x")
    root = ET.fromstring(
        build_fcp7_xml(plan, audio_probe=lambda path: None, overlay=overlay)
    )
    tracks = root.findall("sequence/media/video/track")
    assert len(tracks) == 2
    overlay_item = tracks[1].find("clipitem")
    assert overlay_item.findtext("alphatype") == "straight"
    assert unquote(overlay_item.findtext("file/pathurl")).endswith("overlay.mov")
    with pytest.raises(FramaFluxError, match="Stratul"):
        build_fcp7_xml(plan, overlay=tmp_path / "missing.mov")
