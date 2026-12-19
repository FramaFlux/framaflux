import shutil
import subprocess
from datetime import UTC, datetime

import pytest

from framaflux.scan import discover_clips, natural_key, parse_recorded_at, probe_clip


def test_natural_key_orders_numbers_by_value() -> None:
    names = ["clip10.mp4", "Clip2.mp4", "clip1.mp4", "clip02.mp4"]
    assert sorted(names, key=natural_key) == ["clip1.mp4", "Clip2.mp4", "clip02.mp4", "clip10.mp4"]


def test_discover_clips_filters_media_and_ignores_hidden(tmp_path) -> None:
    for name in ["b10.mp4", "b2.MOV", "a1.mkv", ".hidden.mp4", "notes.txt", "image.png"]:
        (tmp_path / name).write_bytes(b"x")
    (tmp_path / "subdir.mp4").mkdir()
    found = [p.name for p in discover_clips(tmp_path)]
    assert found == ["a1.mkv", "b2.MOV", "b10.mp4"]


def test_discover_clips_empty_folder_has_clear_error(tmp_path) -> None:
    from framaflux.errors import FramaFluxError

    with pytest.raises(FramaFluxError):
        discover_clips(tmp_path)


def test_parse_recorded_at_handles_camera_formats() -> None:
    iso, timestamp = parse_recorded_at("2026-12-16T07:59:05.000000Z")
    assert iso == "2026-12-16T07:59:05Z"
    assert timestamp == datetime(2026, 12, 16, 7, 59, 5, tzinfo=UTC).timestamp()

    offset_iso, offset_ts = parse_recorded_at("2026-12-16T10:23:48+0200")
    assert offset_iso == "2026-12-16T08:23:48Z"
    assert offset_ts == datetime(2026, 12, 16, 8, 23, 48, tzinfo=UTC).timestamp()

    assert parse_recorded_at("not a date") is None
    assert parse_recorded_at("1970-01-01T00:00:00Z") is None
    assert parse_recorded_at(None) is None


def test_probe_clip_reads_recording_time_metadata(tmp_path) -> None:
    if shutil.which("ffmpeg") is None:
        pytest.skip("FFmpeg lipsește")
    path = tmp_path / "clip.mp4"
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
            "color=c=black:s=64x36:r=12:d=0.5",
            "-metadata",
            "creation_time=2026-12-16T08:23:48Z",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        check=True,
        capture_output=True,
    )
    info = probe_clip(path)
    assert info["recorded_at"] == "2026-12-16T08:23:48Z"
    assert info["recorded_at_ts"] == datetime(2026, 12, 16, 8, 23, 48, tzinfo=UTC).timestamp()
    assert info["recorded_at_source"] == "creation_time"
