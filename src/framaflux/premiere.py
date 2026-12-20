"""FCP7 XML (xmeml) timeline export for Adobe Premiere Pro 2019+.

The plan JSON stays the single source of truth. This module only translates it
into the Final Cut Pro 7 XML interchange format that Premiere Pro imports as a
new sequence: every video segment keeps the exact frame range chosen by the
plan, the original clips stay untouched, and the soundtrack sits on its own
stereo audio track.
"""

from __future__ import annotations

import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .errors import FramaFluxError
from .plan import validate_plan

AUDIO_SAMPLE_RATE = 48000
AUDIO_DEPTH = 16
MARKER_COLOR_DEFAULT = 4294741314


def _add(parent: ET.Element, tag: str, text: object | None = None, **attrs: str) -> ET.Element:
    node = ET.SubElement(parent, tag, attrs)
    if text is not None:
        node.text = str(text)
    return node


def _add_track_flags(track: ET.Element) -> None:
    _add(track, "enabled", "TRUE")
    _add(track, "locked", "FALSE")


def _add_rate(parent: ET.Element, fps: int) -> ET.Element:
    rate = _add(parent, "rate")
    _add(rate, "timebase", fps)
    _add(rate, "ntsc", "FALSE")
    return rate


def _add_timecode(parent: ET.Element, fps: int) -> ET.Element:
    timecode = _add(parent, "timecode")
    _add_rate(timecode, fps)
    _add(timecode, "string", "00:00:00:00")
    _add(timecode, "frame", 0)
    _add(timecode, "displayformat", "NDF")
    return timecode


def _add_video_samplecharacteristics(
    parent: ET.Element,
    width: int,
    height: int,
    fps: int,
) -> ET.Element:
    sample = _add(parent, "samplecharacteristics")
    _add_rate(sample, fps)
    _add(sample, "width", width)
    _add(sample, "height", height)
    _add(sample, "anamorphic", "FALSE")
    _add(sample, "pixelaspectratio", "square")
    _add(sample, "fielddominance", "none")
    _add(sample, "colordepth", 24)
    return sample


def _add_audio_samplecharacteristics(parent: ET.Element) -> ET.Element:
    sample = _add(parent, "samplecharacteristics")
    _add(sample, "depth", AUDIO_DEPTH)
    _add(sample, "samplerate", AUDIO_SAMPLE_RATE)
    return sample


def _frames(seconds: float, fps: int) -> int:
    return round(max(0.0, float(seconds)) * fps)


def path_url(path: Path | str) -> str:
    """Return the ``file://localhost/...`` URL Premiere expects for local media."""
    posix = Path(path).resolve().as_posix()
    return "file://localhost/" + quote(posix, safe="/:")


def _add_video_clipitem(
    track: ET.Element,
    *,
    segment: dict[str, Any],
    index: int,
    folder: Path,
    width: int,
    height: int,
    fps: int,
    file_ids: dict[str, str],
) -> None:
    clip_name = str(segment["clip"])
    start_frame = int(segment["start_frame"])
    frame_count = int(segment.get("frames") or (int(segment["end_frame"]) - start_frame))
    end_frame = start_frame + frame_count
    in_frame = _frames(float(segment["source_in"]), fps)
    out_frame = in_frame + frame_count
    clip_frames = max(
        out_frame,
        _frames(float(segment.get("clip_duration") or 0), fps),
        1,
    )

    item = _add(track, "clipitem", id=f"clipitem-v-{index}")
    _add(item, "name", clip_name)
    _add(item, "enabled", "TRUE")
    _add(item, "duration", clip_frames)
    _add_rate(item, fps)
    _add(item, "start", start_frame)
    _add(item, "end", end_frame)
    _add(item, "in", in_frame)
    _add(item, "out", out_frame)
    _add(item, "alphatype", "none")
    _add(item, "pixelaspectratio", "square")
    _add(item, "anamorphic", "FALSE")

    file_id = file_ids.get(clip_name)
    if file_id is None:
        file_id = f"file-v-{len(file_ids) + 1}"
        file_ids[clip_name] = file_id
        file_el = _add(item, "file", id=file_id)
        _add(file_el, "name", clip_name)
        _add(file_el, "pathurl", path_url(folder / clip_name))
        _add_rate(file_el, fps)
        _add(file_el, "duration", clip_frames)
        _add_timecode(file_el, fps)
        file_media = _add(file_el, "media")
        file_video = _add(file_media, "video")
        _add_video_samplecharacteristics(file_video, width, height, fps)
    else:
        _add(item, "file", id=file_id)

    source_track = _add(item, "sourcetrack")
    _add(source_track, "mediatype", "video")
    _add(source_track, "trackindex", 1)


def _add_audio_track(
    media: ET.Element,
    *,
    audio_file: Path,
    total_frames: int,
    audio_frames: int,
    fps: int,
) -> None:
    audio = _add(media, "audio")
    _add(audio, "numOutputChannels", 2)

    audio_format = _add(audio, "format")
    _add_audio_samplecharacteristics(audio_format)

    outputs = _add(audio, "outputs")
    group = _add(outputs, "group")
    _add(group, "index", 1)
    _add(group, "numchannels", 2)
    _add(group, "downmix", 0)
    for channel_index in (1, 2):
        channel = _add(group, "channel")
        _add(channel, "index", channel_index)

    track = _add(audio, "track")
    _add_track_flags(track)
    item = _add(track, "clipitem", id="clipitem-a-1")
    _add(item, "name", audio_file.name)
    _add(item, "enabled", "TRUE")
    _add(item, "duration", audio_frames)
    _add_rate(item, fps)
    _add(item, "start", 0)
    _add(item, "end", total_frames)
    _add(item, "in", 0)
    _add(item, "out", total_frames)

    file_el = _add(item, "file", id="file-a-1")
    _add(file_el, "name", audio_file.name)
    _add(file_el, "pathurl", path_url(audio_file))
    _add_rate(file_el, fps)
    _add(file_el, "duration", audio_frames)
    _add_timecode(file_el, fps)
    file_media = _add(file_el, "media")
    file_audio = _add(file_media, "audio")
    _add_audio_samplecharacteristics(file_audio)
    _add(file_audio, "channelcount", 2)

    source_track = _add(item, "sourcetrack")
    _add(source_track, "mediatype", "audio")
    _add(source_track, "trackindex", 1)


def _add_cut_markers(sequence: ET.Element, segments: list[dict[str, Any]]) -> None:
    for segment in segments[1:]:
        cut_frame = int(segment["start_frame"])
        reason = str(segment.get("cut_reason") or "bătaie")
        marker = _add(sequence, "marker")
        _add(marker, "name", f"{int(segment['index']):02d} · {reason}")
        comment = f"Tăietură la {float(segment['timeline_start']):.2f} s"
        salience = segment.get("cut_salience")
        if salience is not None:
            comment += f" · salience {float(salience):.2f}"
        _add(marker, "comment", comment)
        _add(marker, "in", cut_frame)
        # Premiere exports point markers with out=-1; a marker where out == in
        # violates the FCP7 rule that out must be greater than in.
        _add(marker, "out", -1)
        _add(marker, "pproColor", MARKER_COLOR_DEFAULT)


def build_fcp7_xml(plan: dict[str, Any]) -> str:
    """Translate a FramaFlux plan into an FCP7 XML (xmeml) document."""
    validate_plan(plan)
    project = plan["project"]
    timeline = plan["timeline"]
    segments = plan["segments"]
    try:
        fps = round(float(project["fps"]))
        width = int(project["width"])
        height = int(project["height"])
        folder = Path(plan["clips"]["folder"])
        audio_file = Path(plan["audio"]["file"])
    except (KeyError, TypeError, ValueError) as exc:
        raise FramaFluxError(
            f"Planul nu are datele necesare pentru exportul Premiere: {exc}"
        ) from exc
    if fps <= 0 or width <= 0 or height <= 0:
        raise FramaFluxError("Planul are dimensiuni sau fps invalide pentru exportul Premiere.")

    total_frames = int(timeline.get("total_frames") or _frames(timeline.get("duration", 0), fps))
    total_frames = max(total_frames, int(segments[-1].get("end_frame") or 0), 1)
    audio_seconds = float(plan["audio"].get("duration") or 0)
    audio_frames = max(total_frames, _frames(audio_seconds, fps))

    xmeml = ET.Element("xmeml", {"version": "4"})
    sequence = _add(xmeml, "sequence", id="sequence-1")
    project_name = str(project.get("name") or "FramaFlux")
    sequence_uuid = uuid.uuid5(uuid.NAMESPACE_URL, f"framaflux:{project.get('slug')}:{project_name}")
    _add(sequence, "uuid", str(sequence_uuid).upper())
    _add(sequence, "duration", total_frames)
    _add_rate(sequence, fps)
    _add(sequence, "name", project_name)

    media = _add(sequence, "media")

    video = _add(media, "video")
    video_format = _add(video, "format")
    _add_video_samplecharacteristics(video_format, width, height, fps)
    video_track = _add(video, "track")
    _add_track_flags(video_track)
    file_ids: dict[str, str] = {}
    for index, segment in enumerate(segments, start=1):
        _add_video_clipitem(
            video_track,
            segment=segment,
            index=index,
            folder=folder,
            width=width,
            height=height,
            fps=fps,
            file_ids=file_ids,
        )

    _add_audio_track(
        media,
        audio_file=audio_file,
        total_frames=total_frames,
        audio_frames=audio_frames,
        fps=fps,
    )

    _add_timecode(sequence, fps)
    _add_cut_markers(sequence, segments)

    ET.indent(xmeml, space="  ")
    body = ET.tostring(xmeml, encoding="unicode", short_empty_elements=True)
    return '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n' + body + "\n"


def default_premiere_path(plan: dict[str, Any]) -> Path:
    slug = (plan.get("project") or {}).get("slug") or "montaj"
    return Path("output") / f"{slug}_premiere.xml"


def export_premiere(plan: dict[str, Any], out_path: str | Path | None = None) -> Path:
    """Write the FCP7 XML timeline and return the path of the created file."""
    xml_text = build_fcp7_xml(plan)
    out = Path(out_path) if out_path else default_premiere_path(plan)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(xml_text, encoding="utf-8", newline="\n")
    return out
