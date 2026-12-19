from framaflux.scan import discover_clips, natural_key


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
    import pytest

    from framaflux.errors import FramaFluxError

    with pytest.raises(FramaFluxError):
        discover_clips(tmp_path)
