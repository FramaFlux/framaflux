"""FCP7 XML (xmeml) timeline export for Adobe Premiere Pro 2019+.

The plan JSON stays the single source of truth. This module only translates it
into the Final Cut Pro 7 XML interchange format that Premiere Pro imports as a
new sequence: every video segment keeps the exact frame range chosen by the
plan, the original clips stay untouched, and the soundtrack sits on its own
stereo audio track.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import uuid
import xml.etree.ElementTree as ET
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import quote

from .errors import FramaFluxError
from .plan import validate_plan

AUDIO_SAMPLE_RATE = 48000
AUDIO_DEPTH = 16
MARKER_COLOR_DEFAULT = 4294741314


class AudioInfo(NamedTuple):
    """Shape of the first audio stream of a clip."""

    channels: int
    sample_rate: int


AudioProbe = Callable[[Path], "AudioInfo | None"]


def probe_clip_audio(path: str | Path) -> AudioInfo | None:
    """Inspect a clip's first audio stream with ffprobe.

    Returns ``None`` when the file is missing, silent or cannot be probed.
    Phone clips are mono or stereo, which are the two shapes the FCP7 XML
    audio declaration supports cleanly.
    """
    clip_path = Path(path)
    if not clip_path.is_file():
        return None
    ffprobe = shutil.which("ffprobe")
    if ffprobe is None:
        return None
    cmd = [
        ffprobe,
        "-v",
        "error",
        "-select_streams",
        "a:0",
        "-show_entries",
        "stream=channels,sample_rate",
        "-of",
        "json",
        str(clip_path),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    try:
        streams = json.loads(proc.stdout or "{}").get("streams") or []
    except json.JSONDecodeError:
        return None
    if not streams:
        return None
    stream = streams[0]
    try:
        channels = int(stream.get("channels") or 0)
        sample_rate = int(stream.get("sample_rate") or 0)
    except (TypeError, ValueError):
        return None
    if channels <= 0:
        return None
    channels = 1 if channels == 1 else 2
    if sample_rate <= 0:
        sample_rate = AUDIO_SAMPLE_RATE
    return AudioInfo(channels=channels, sample_rate=sample_rate)


@lru_cache(maxsize=512)
def _probe_cached(path: str, mtime_ns: int, size: int) -> AudioInfo | None:
    return probe_clip_audio(path)


def _probe_audio(path: Path) -> AudioInfo | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return _probe_cached(str(path), stat.st_mtime_ns, stat.st_size)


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


def _add_audio_samplecharacteristics(
    parent: ET.Element,
    sample_rate: int = AUDIO_SAMPLE_RATE,
) -> ET.Element:
    sample = _add(parent, "samplecharacteristics")
    _add(sample, "depth", AUDIO_DEPTH)
    _add(sample, "samplerate", sample_rate)
    return sample


def _frames(seconds: float, fps: int) -> int:
    return round(max(0.0, float(seconds)) * fps)


def _add_overlay_track(
    video: ET.Element,
    overlay: str | Path,
    *,
    total_frames: int,
    fps: int,
    width: int,
    height: int,
) -> None:
    """Second video track (V2) with a transparent subtitle layer."""
    overlay_path = Path(overlay)
    if not overlay_path.is_file():
        raise FramaFluxError(f"Stratul de subtitrare nu există: {overlay_path}")
    track = _add(video, "track")
    _add_track_flags(track)
    item = _add(track, "clipitem", id="clipitem-v2-1")
    _add(item, "name", overlay_path.name)
    _add(item, "enabled", "TRUE")
    _add(item, "duration", total_frames)
    _add_rate(item, fps)
    _add(item, "start", 0)
    _add(item, "end", total_frames)
    _add(item, "in", 0)
    _add(item, "out", total_frames)
    _add(item, "alphatype", "straight")
    file_el = _add(item, "file", id="file-2")
    _add(file_el, "name", overlay_path.name)
    _add(file_el, "pathurl", path_url(overlay_path))
    _add_rate(file_el, fps)
    _add(file_el, "duration", total_frames)
    _add_timecode(file_el, fps)
    file_media = _add(file_el, "media")
    file_video = _add(file_media, "video")
    _add_video_samplecharacteristics(file_video, width, height, fps)
    source_track = _add(item, "sourcetrack")
    _add(source_track, "mediatype", "video")
    _add(source_track, "trackindex", 1)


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
    audio_info: AudioInfo | None,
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
        if audio_info is not None:
            file_audio = _add(file_media, "audio")
            _add_audio_samplecharacteristics(file_audio, audio_info.sample_rate)
            _add(file_audio, "channelcount", audio_info.channels)
    else:
        _add(item, "file", id=file_id)

    source_track = _add(item, "sourcetrack")
    _add(source_track, "mediatype", "video")
    _add(source_track, "trackindex", 1)


def _add_audio_track(audio: ET.Element, *, exploded_index: int) -> ET.Element:
    """Add one channel of a Premiere stereo audio track pair.

    Premiere stores a stereo track as two exploded tracks (left and right)
    sharing ``premiereTrackType="Stereo"`` and ``totalExplodedTrackCount=2``.
    """
    track = _add(
        audio,
        "track",
        currentExplodedTrackIndex=str(exploded_index),
        totalExplodedTrackCount="2",
        premiereTrackType="Stereo",
    )
    _add_track_flags(track)
    _add(track, "outputchannelindex", exploded_index + 1)
    return track


def _add_audio_links(
    item: ET.Element,
    *,
    left_id: str,
    right_id: str,
    left_track: int,
    right_track: int,
) -> None:
    """Link the left and right clipitems of one stereo audio clip."""
    for ref_id, track_index in ((left_id, left_track), (right_id, right_track)):
        link = _add(item, "link")
        _add(link, "linkclipref", ref_id)
        _add(link, "mediatype", "audio")
        _add(link, "trackindex", track_index)
        _add(link, "clipindex", 1)
        _add(link, "groupindex", 1)


def _add_audio_clipitem(
    track: ET.Element,
    *,
    item_id: str,
    clip_name: str,
    enabled: bool,
    clip_frames: int,
    fps: int,
    start_frame: int,
    end_frame: int,
    in_frame: int,
    out_frame: int,
    file_id: str,
    channel: int,
    channel_type: str,
) -> ET.Element:
    item = _add(track, "clipitem", id=item_id, premiereChannelType=channel_type)
    _add(item, "name", clip_name)
    _add(item, "enabled", "TRUE" if enabled else "FALSE")
    _add(item, "duration", clip_frames)
    _add_rate(item, fps)
    _add(item, "start", start_frame)
    _add(item, "end", end_frame)
    _add(item, "in", in_frame)
    _add(item, "out", out_frame)
    _add(item, "file", id=file_id)
    source_track = _add(item, "sourcetrack")
    _add(source_track, "mediatype", "audio")
    _add(source_track, "trackindex", channel)
    return item


def _add_soundtrack_tracks(
    audio: ET.Element,
    *,
    audio_file: Path,
    total_frames: int,
    audio_frames: int,
    fps: int,
) -> None:
    left_track = _add_audio_track(audio, exploded_index=0)
    right_track = _add_audio_track(audio, exploded_index=1)
    left_id = "clipitem-a-1"
    right_id = "clipitem-a-2"

    left_item = _add_audio_clipitem(
        left_track,
        item_id=left_id,
        clip_name=audio_file.name,
        enabled=True,
        clip_frames=audio_frames,
        fps=fps,
        start_frame=0,
        end_frame=total_frames,
        in_frame=0,
        out_frame=total_frames,
        file_id="file-a-1",
        channel=1,
        channel_type="stereo",
    )
    file_el = left_item.find("file")
    assert file_el is not None
    _add(file_el, "name", audio_file.name)
    _add(file_el, "pathurl", path_url(audio_file))
    _add_rate(file_el, fps)
    _add(file_el, "duration", audio_frames)
    _add_timecode(file_el, fps)
    file_media = _add(file_el, "media")
    file_audio = _add(file_media, "audio")
    _add_audio_samplecharacteristics(file_audio)
    _add(file_audio, "channelcount", 2)

    right_item = _add_audio_clipitem(
        right_track,
        item_id=right_id,
        clip_name=audio_file.name,
        enabled=True,
        clip_frames=audio_frames,
        fps=fps,
        start_frame=0,
        end_frame=total_frames,
        in_frame=0,
        out_frame=total_frames,
        file_id="file-a-1",
        channel=2,
        channel_type="stereo",
    )
    for item in (left_item, right_item):
        _add_audio_links(
            item,
            left_id=left_id,
            right_id=right_id,
            left_track=1,
            right_track=2,
        )


def _add_clip_audio_tracks(
    audio: ET.Element,
    *,
    segments: list[dict[str, Any]],
    audio_infos: dict[str, AudioInfo | None],
    file_ids: dict[str, str],
    fps: int,
) -> None:
    """Place every clip's original sound under its video segment, muted.

    Audio clipitems are imported disabled (``enabled=FALSE``) while the audio
    track stays enabled, so the editor can enable just the takes worth hearing.
    Stereo sources get the usual exploded Left/Right pair; mono sources use
    only the Left clipitem with ``premiereChannelType="mono"``.
    """
    if not any(audio_infos.get(str(segment["clip"])) is not None for segment in segments):
        return

    left_track = _add_audio_track(audio, exploded_index=0)
    right_track = _add_audio_track(audio, exploded_index=1)
    for index, segment in enumerate(segments, start=1):
        clip_name = str(segment["clip"])
        info = audio_infos.get(clip_name)
        file_id = file_ids.get(clip_name)
        if info is None or file_id is None:
            continue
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
        stereo = info.channels > 1
        channel_type = "stereo" if stereo else "mono"
        left_id = f"clipitem-ac-{index}-1"
        right_id = f"clipitem-ac-{index}-2"
        left_item = _add_audio_clipitem(
            left_track,
            item_id=left_id,
            clip_name=clip_name,
            enabled=False,
            clip_frames=clip_frames,
            fps=fps,
            start_frame=start_frame,
            end_frame=end_frame,
            in_frame=in_frame,
            out_frame=out_frame,
            file_id=file_id,
            channel=1,
            channel_type=channel_type,
        )
        if not stereo:
            continue
        right_item = _add_audio_clipitem(
            right_track,
            item_id=right_id,
            clip_name=clip_name,
            enabled=False,
            clip_frames=clip_frames,
            fps=fps,
            start_frame=start_frame,
            end_frame=end_frame,
            in_frame=in_frame,
            out_frame=out_frame,
            file_id=file_id,
            channel=2,
            channel_type=channel_type,
        )
        for item in (left_item, right_item):
            _add_audio_links(
                item,
                left_id=left_id,
                right_id=right_id,
                left_track=3,
                right_track=4,
            )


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


def build_fcp7_xml(
    plan: dict[str, Any],
    *,
    audio_probe: AudioProbe | None = None,
    overlay: str | Path | None = None,
) -> str:
    """Translate a FramaFlux plan into an FCP7 XML (xmeml) document."""
    validate_plan(plan)
    if plan.get("mode") == "montage" or (plan.get("timeline") or {}).get("mode") == "montage":
        raise FramaFluxError(
            "Montajul nu are piesă audio și nu are export Premiere. "
            "Exportul XML este disponibil pentru Slideshow."
        )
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

    clip_names = list(dict.fromkeys(str(segment["clip"]) for segment in segments))
    audio_infos: dict[str, AudioInfo | None] = {}
    if audio_probe is not None:
        audio_infos = {name: audio_probe(folder / name) for name in clip_names}
    elif len(clip_names) > 1:
        # ffprobe is a separate process per clip; probing a handful in parallel
        # keeps the Studio export and CLI responsive for 40-clip plans.
        with ThreadPoolExecutor(max_workers=min(8, len(clip_names))) as pool:
            results = list(pool.map(_probe_audio, (folder / name for name in clip_names)))
        audio_infos = dict(zip(clip_names, results, strict=True))
    elif clip_names:
        audio_infos[clip_names[0]] = _probe_audio(folder / clip_names[0])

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
            audio_info=audio_infos.get(str(segment["clip"])),
        )

    if overlay is not None:
        # Optional transparent subtitle layer above the montage (V2).
        _add_overlay_track(
            video,
            overlay,
            total_frames=total_frames,
            fps=fps,
            width=width,
            height=height,
        )

    audio = _add(media, "audio")
    _add(audio, "numOutputChannels", 2)
    audio_format = _add(audio, "format")
    _add_audio_samplecharacteristics(audio_format)
    outputs = _add(audio, "outputs")
    for channel_index in (1, 2):
        group = _add(outputs, "group")
        _add(group, "index", channel_index)
        _add(group, "numchannels", 1)
        _add(group, "downmix", 0)
        channel = _add(group, "channel")
        _add(channel, "index", channel_index)

    _add_soundtrack_tracks(
        audio,
        audio_file=audio_file,
        total_frames=total_frames,
        audio_frames=audio_frames,
        fps=fps,
    )
    _add_clip_audio_tracks(
        audio,
        segments=segments,
        audio_infos=audio_infos,
        file_ids=file_ids,
        fps=fps,
    )

    _add_timecode(sequence, fps)
    _add_cut_markers(sequence, segments)

    ET.indent(xmeml, space="  ")
    body = ET.tostring(xmeml, encoding="unicode", short_empty_elements=True)
    return '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n' + body + "\n"


def build_final_fcp7_xml(
    video: str | Path,
    *,
    name: str | None = None,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    duration: float | None = None,
    cues: list[dict[str, Any]] | None = None,
    audio_info: AudioInfo | None = None,
    overlay: str | Path | None = None,
) -> str:
    """FCP7 XML for an already edited final video, with a marker per caption.

    Premiere imports it as a sequence with the final video on V1, its sound on
    A1 and every subtitle cue as a ranged sequence marker (the caption text is
    the marker name), so the user can refine the edit in Premiere and still see
    exactly where each subtitle goes.
    """
    source = Path(video)
    if not source.is_file():
        raise FramaFluxError(f"Videoul final nu există: {source}")
    try:
        fps = round(float(fps)) or 30
        width = int(width)
        height = int(height)
    except (TypeError, ValueError) as exc:
        raise FramaFluxError(f"Date video invalide pentru exportul Premiere: {exc}") from exc
    if fps <= 0 or width <= 0 or height <= 0:
        raise FramaFluxError("Dimensiunile și fps-ul trebuie să fie pozitive.")
    seconds = float(duration or 0.0)
    if seconds <= 0 and cues:
        seconds = max(float(cue.get("end") or 0.0) for cue in cues)
    if seconds <= 0:
        raise FramaFluxError("Nu pot determina durata videoului final pentru exportul Premiere.")
    total_frames = max(1, _frames(seconds, fps))
    label = name or source.stem

    xmeml = ET.Element("xmeml", {"version": "4"})
    sequence = _add(xmeml, "sequence", id="sequence-1")
    sequence_uuid = uuid.uuid5(uuid.NAMESPACE_URL, f"framaflux:final:{label}:{total_frames}")
    _add(sequence, "uuid", str(sequence_uuid).upper())
    _add(sequence, "duration", total_frames)
    _add_rate(sequence, fps)
    _add(sequence, "name", label)

    media = _add(sequence, "media")
    video_el = _add(media, "video")
    video_format = _add(video_el, "format")
    _add_video_samplecharacteristics(video_format, width, height, fps)
    video_track = _add(video_el, "track")
    _add_track_flags(video_track)
    video_item = _add(video_track, "clipitem", id="clipitem-v-1")
    _add(video_item, "name", source.name)
    _add(video_item, "enabled", "TRUE")
    _add(video_item, "duration", total_frames)
    _add_rate(video_item, fps)
    _add(video_item, "start", 0)
    _add(video_item, "end", total_frames)
    _add(video_item, "in", 0)
    _add(video_item, "out", total_frames)
    _add(video_item, "alphatype", "none")
    video_file = _add(video_item, "file", id="file-1")
    _add(video_file, "name", source.name)
    _add(video_file, "pathurl", path_url(source))
    _add_rate(video_file, fps)
    _add(video_file, "duration", total_frames)
    _add_timecode(video_file, fps)
    file_media = _add(video_file, "media")
    file_video = _add(file_media, "video")
    _add_video_samplecharacteristics(file_video, width, height, fps)
    if audio_info is not None:
        file_audio = _add(file_media, "audio")
        _add_audio_samplecharacteristics(file_audio, audio_info.sample_rate)
        _add(file_audio, "channelcount", audio_info.channels)
    source_track = _add(video_item, "sourcetrack")
    _add(source_track, "mediatype", "video")
    _add(source_track, "trackindex", 1)

    if overlay is not None:
        # Second video track = V2 in Premiere: transparent subtitle layer.
        _add_overlay_track(
            video_el,
            overlay,
            total_frames=total_frames,
            fps=fps,
            width=width,
            height=height,
        )

    if audio_info is not None:
        audio_el = _add(media, "audio")
        _add(audio_el, "numOutputChannels", 2)
        audio_format = _add(audio_el, "format")
        _add_audio_samplecharacteristics(audio_format)
        audio_track = _add(audio_el, "track")
        _add_track_flags(audio_track)
        audio_item = _add(audio_track, "clipitem", id="clipitem-a-1")
        _add(audio_item, "name", source.name)
        _add(audio_item, "enabled", "TRUE")
        _add(audio_item, "duration", total_frames)
        _add_rate(audio_item, fps)
        _add(audio_item, "start", 0)
        _add(audio_item, "end", total_frames)
        _add(audio_item, "in", 0)
        _add(audio_item, "out", total_frames)
        _add(audio_item, "file", id="file-1")
        audio_source_track = _add(audio_item, "sourcetrack")
        _add(audio_source_track, "mediatype", "audio")
        _add(audio_source_track, "trackindex", 1)

    _add_timecode(sequence, fps)
    for cue in cues or []:
        start_frame = max(0, _frames(float(cue.get("start") or 0.0), fps))
        end_frame = max(start_frame + 1, _frames(float(cue.get("end") or 0.0), fps))
        marker = _add(sequence, "marker")
        text = " ".join(str(cue.get("text") or "").split())
        _add(marker, "name", text[:80] or "Subtitrare")
        _add(
            marker,
            "comment",
            f"Subtitrare {float(cue.get('start') or 0):.2f}–{float(cue.get('end') or 0):.2f} s",
        )
        _add(marker, "in", start_frame)
        _add(marker, "out", end_frame)
        _add(marker, "pproColor", MARKER_COLOR_DEFAULT)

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
