"""Tests for the FramaFlux Studio HTTP API.

The heavy pipeline (scan, librosa, FFmpeg) is replaced by small fakes so the
tests exercise the API contract and the background job state machine quickly
and deterministically.
"""

from __future__ import annotations

import json
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from framaflux.studio import server as studio_server

SETTINGS = {
    "name": "Studio Test",
    "target_duration": 10,
    "cut_mode": "music",
    "cut_every_beats": 2,
    "order": "chronological",
    "width": 1280,
    "height": 720,
    "fps": 30,
    "fade_out": 1.5,
    "loudness_lufs": -14,
}


def _fake_scan(folder: str | Path) -> dict:
    root = Path(folder)
    files = sorted(root.glob("*.mp4"))
    clips = [
        {
            "file": p.name,
            "path": str(p),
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
        for p in files
    ]
    return {"folder": str(root), "clip_count": len(clips), "clips": clips}


def _fake_beats(music: str | Path) -> dict:
    beats = [round(0.5 + 0.5 * i, 3) for i in range(60)]
    return {
        "file": str(music),
        "duration": 30.0,
        "sample_rate": 22050,
        "bpm": 120.0,
        "beat_count": len(beats),
        "beats": beats,
        "beat_energy": [0.5] * len(beats),
        "warnings": [],
    }


def _fake_render(plan: dict, out_path: str | Path | None = None) -> dict:
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 2048)
    return {
        "output": str(out),
        "elapsed_seconds": 0.25,
        "segments": len(plan["segments"]),
        "frames": int(plan["timeline"]["end_frame"]),
        "size_bytes": out.stat().st_size,
        "loudness_trace": [-14.0],
    }


def _fake_verify(video: str | Path, plan: dict) -> dict:
    return {
        "file": str(video),
        "ok": True,
        "checks": [{"name": "Flux video", "ok": True, "detail": "h264"}],
        "measured": {
            "duration": plan["timeline"]["duration"],
            "width": plan["project"]["width"],
            "height": plan["project"]["height"],
            "fps": float(plan["project"]["fps"]),
            "loudness_lufs": -14.0,
            "has_audio": True,
            "audio_sample_rate": 48000,
            "on_beat_ratio": 1.0,
        },
    }


def _make_sources(tmp_path: Path, clips: int = 3) -> tuple[Path, Path]:
    folder = tmp_path / "clips"
    folder.mkdir()
    for i in range(1, clips + 1):
        (folder / f"clip{i}.mp4").write_bytes(b"x")
    music = tmp_path / "song.mp3"
    music.write_bytes(b"y")
    return folder, music


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(studio_server, "scan_folder", _fake_scan)
    monkeypatch.setattr(studio_server, "analyze_beats", _fake_beats)
    monkeypatch.setattr(studio_server, "render_plan", _fake_render)
    monkeypatch.setattr(studio_server, "verify_video", _fake_verify)
    app = studio_server.create_app(data_dir=tmp_path / "data", mode="local")
    with TestClient(app) as test_client:
        yield test_client


def test_health_defaults_and_static_ui(client: TestClient) -> None:
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.json()["mode"] == "local"

    defaults = client.get("/api/defaults")
    assert defaults.status_code == 200
    payload = defaults.json()
    assert payload["mode"] == "local"
    assert {fmt["id"] for fmt in payload["formats"]} >= {"16x9-1080", "9x16-1080"}
    assert payload["config"]["timeline"]["target_duration"] == 60.0

    page = client.get("/")
    assert page.status_code == 200
    assert "FRAMAFLUX" in page.text
    assert client.get("/app.js").status_code == 200
    assert client.get("/styles.css").status_code == 200
    assert client.get("/favicon.svg").status_code == 200


def test_local_project_rejects_missing_paths(client: TestClient, tmp_path: Path) -> None:
    response = client.post(
        "/api/projects/local",
        json={"folder": str(tmp_path / "nope"), "music": str(tmp_path / "nope.mp3"), "settings": SETTINGS},
    )
    assert response.status_code == 400
    assert "nu există" in response.json()["detail"]


def test_local_music_can_be_omitted_or_given_as_filename(client: TestClient, tmp_path: Path) -> None:
    folder, music = _make_sources(tmp_path)
    target = folder / "E Crăciun în suflet... cu lucruri mărunte - negativ cu backing.mp3"
    music.rename(target)

    for raw in ("", "   ", target.name, target.name.upper()):
        response = client.post(
            "/api/projects/local",
            json={"folder": str(folder), "music": raw, "settings": SETTINGS},
        )
        assert response.status_code == 200, response.text
        assert response.json()["source"]["music"] == str(target.resolve())


def test_local_music_matches_unicode_normalization(client: TestClient, tmp_path: Path) -> None:
    import unicodedata

    folder, music = _make_sources(tmp_path)
    target = folder / "Piesă în suflet.mp3"
    music.rename(target)
    decomposed = unicodedata.normalize("NFD", target.name)

    response = client.post(
        "/api/projects/local",
        json={"folder": str(folder), "music": decomposed, "settings": SETTINGS},
    )
    assert response.status_code == 200, response.text
    assert response.json()["source"]["music"] == str(target.resolve())


def test_local_music_explains_ambiguous_or_missing_audio(client: TestClient, tmp_path: Path) -> None:
    folder, music = _make_sources(tmp_path)
    music.rename(folder / "prima.mp3")
    (folder / "a doua.mp3").write_bytes(b"z")

    ambiguous = client.post(
        "/api/projects/local",
        json={"folder": str(folder), "music": "", "settings": SETTINGS},
    )
    assert ambiguous.status_code == 400
    assert "mai multe" in ambiguous.json()["detail"]

    missing = client.post(
        "/api/projects/local",
        json={"folder": str(folder), "music": "altă piesă.mp3", "settings": SETTINGS},
    )
    assert missing.status_code == 400
    detail = missing.json()["detail"]
    assert "nu există" in detail
    assert "prima.mp3" in detail


def test_odd_dimensions_are_rejected(client: TestClient, tmp_path: Path) -> None:
    folder, music = _make_sources(tmp_path)
    settings = {**SETTINGS, "width": 1281}
    response = client.post(
        "/api/projects/local",
        json={"folder": str(folder), "music": str(music), "settings": settings},
    )
    assert response.status_code == 422
    assert "pare" in response.json()["detail"]


def test_local_project_plan_replan_render_verify(client: TestClient, tmp_path: Path) -> None:
    folder, music = _make_sources(tmp_path)

    created = client.post(
        "/api/projects/local",
        json={"folder": str(folder), "music": str(music), "settings": SETTINGS},
    )
    assert created.status_code == 200, created.text
    project = created.json()
    project_id = project["id"]
    assert project["status"] == "ready"
    assert project["plan_url"] == f"/api/projects/{project_id}/plan"
    assert "video_url" not in project
    plan = project["plan"]
    assert plan["project"]["name"] == "Studio Test"
    assert plan["project"]["width"] == 1280
    assert 9.0 <= plan["timeline"]["duration"] <= 11.0
    assert plan["diagnostics"]["used_cut_mode"] == "music"
    assert plan["diagnostics"]["cuts_on_beat"] == plan["diagnostics"]["cuts"]

    plan_download = client.get(f"/api/projects/{project_id}/plan")
    assert plan_download.status_code == 200
    assert plan_download.json()["segments"] == plan["segments"]

    listed = client.get("/api/projects").json()["projects"]
    assert listed[0]["id"] == project_id
    assert listed[0]["status"] == "ready"

    replanned = client.post(
        f"/api/projects/{project_id}/replan",
        json={"settings": {**SETTINGS, "target_duration": 14}},
    )
    assert replanned.status_code == 200
    assert 13.0 <= replanned.json()["plan"]["timeline"]["duration"] <= 15.0

    started = client.post(f"/api/projects/{project_id}/render")
    assert started.status_code == 200
    assert started.json()["status"] == "rendering"

    deadline = time.monotonic() + 5.0
    state = None
    while time.monotonic() < deadline:
        state = client.get(f"/api/projects/{project_id}").json()
        if state["status"] != "rendering":
            break
        time.sleep(0.02)

    assert state is not None
    assert state["status"] == "done", state
    assert state["result"]["report"]["ok"] is True
    assert state["video_url"] == f"/api/projects/{project_id}/video"
    assert state["download_url"] == f"/api/projects/{project_id}/download"
    assert state["verify_url"] == f"/api/projects/{project_id}/verify"

    video = client.get(state["video_url"])
    assert video.status_code == 200
    assert video.content.startswith(b"\x00\x00\x00\x18ftyp")
    assert video.headers["content-type"].startswith("video/mp4")

    download = client.get(state["download_url"])
    assert download.status_code == 200
    assert "studio-test.mp4" in download.headers.get("content-disposition", "")

    report = client.get(state["verify_url"])
    assert report.status_code == 200
    assert report.json()["ok"] is True


def test_local_project_fixed_mode_and_order_are_configurable(
    client: TestClient, tmp_path: Path
) -> None:
    folder, music = _make_sources(tmp_path)
    settings = {**SETTINGS, "cut_mode": "fixed", "cut_every_beats": 4, "order": "folder"}
    response = client.post(
        "/api/projects/local",
        json={"folder": str(folder), "music": str(music), "settings": settings},
    )
    assert response.status_code == 200, response.text
    project = response.json()
    plan = project["plan"]
    assert project["settings"]["cut_mode"] == "fixed"
    assert project["settings"]["cut_every_beats"] == 4
    assert project["settings"]["order"] == "folder"
    assert plan["timeline"]["cut_mode"] == "fixed"
    assert plan["timeline"]["cut_every_beats"] == 4
    assert plan["timeline"]["order"] == "folder"
    assert plan["diagnostics"]["used_cut_mode"] == "fixed"
    assert plan["diagnostics"]["cut_fallback"] is False


def test_unknown_and_malformed_project_ids_return_404(client: TestClient) -> None:
    assert client.get("/api/projects/does-not-exist").status_code == 404
    assert client.get("/api/projects/bad%20id%21").status_code == 404
    assert client.post("/api/projects/does-not-exist/render").status_code == 404


def test_download_is_blocked_while_rendering(tmp_path: Path) -> None:
    app = studio_server.create_app(data_dir=tmp_path / "data", mode="local")
    with TestClient(app) as test_client:
        store = app.state.store
        project = store.create(
            {"folder": str(tmp_path), "music": str(tmp_path / "song.mp3")},
            studio_server.PlanSettings(),
        )
        project["status"] = studio_server.STATUS_RENDERING
        project["result"] = None
        store.write(project)

        for path in ("video", "download"):
            response = test_client.get(f"/api/projects/{project['id']}/{path}")
            assert response.status_code == 409
            assert "în curs" in response.json()["detail"]


def test_premiere_xml_endpoint_exports_plan(client: TestClient, tmp_path: Path) -> None:
    folder, music = _make_sources(tmp_path)
    created = client.post(
        "/api/projects/local",
        json={"folder": str(folder), "music": str(music), "settings": SETTINGS},
    )
    assert created.status_code == 200, created.text
    project = created.json()
    project_id = project["id"]
    assert project["premiere_url"] == f"/api/projects/{project_id}/premiere.xml"

    response = client.get(project["premiere_url"])
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/xml")
    assert 'filename="studio-test.xml"' in response.headers["content-disposition"]
    root = ET.fromstring(response.content)
    assert root.tag == "xmeml"
    items = root.findall("sequence/media/video/track/clipitem")
    assert len(items) == len(project["plan"]["segments"])
    audio_tracks = root.findall("sequence/media/audio/track")
    assert len(audio_tracks) == 2  # stereo soundtrack (L/R); test clips are silent
    assert len(audio_tracks[0].findall("clipitem")) == 1
    assert len(audio_tracks[1].findall("clipitem")) == 1
    assert root.findtext("sequence/media/audio/track/clipitem/file/pathurl")


def test_premiere_xml_requires_a_plan(tmp_path: Path) -> None:
    app = studio_server.create_app(data_dir=tmp_path / "data", mode="local")
    with TestClient(app) as test_client:
        store = app.state.store
        project = store.create(
            {"folder": str(tmp_path), "music": str(tmp_path / "song.mp3")},
            studio_server.PlanSettings(),
        )
        assert "premiere_url" not in test_client.get(f"/api/projects/{project['id']}").json()
        response = test_client.get(f"/api/projects/{project['id']}/premiere.xml")
        assert response.status_code == 409


def test_report_markdown_endpoint_exports_plan(client: TestClient, tmp_path: Path) -> None:
    folder, music = _make_sources(tmp_path)
    created = client.post(
        "/api/projects/local",
        json={"folder": str(folder), "music": str(music), "settings": SETTINGS},
    )
    assert created.status_code == 200, created.text
    project = created.json()
    project_id = project["id"]
    assert project["report_url"] == f"/api/projects/{project_id}/report.md"

    response = client.get(project["report_url"])
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/markdown")
    assert 'filename="studio-test_raport.md"' in response.headers["content-disposition"]
    text = response.text
    assert text.startswith("# FramaFlux — Raport de plan: Studio Test")
    assert "## Pe scurt" in text
    assert "## Pași următori" in text
    assert "| 1 | clip1.mp4 |" in text
    assert "## Avertismente" in text
    assert "- ⚠ " in text


def test_report_markdown_requires_a_plan(tmp_path: Path) -> None:
    app = studio_server.create_app(data_dir=tmp_path / "data", mode="local")
    with TestClient(app) as test_client:
        store = app.state.store
        project = store.create(
            {"folder": str(tmp_path), "music": str(tmp_path / "song.mp3")},
            studio_server.PlanSettings(),
        )
        assert "report_url" not in test_client.get(f"/api/projects/{project['id']}").json()
        response = test_client.get(f"/api/projects/{project['id']}/report.md")
        assert response.status_code == 409


def test_upload_flow_and_extension_validation(client: TestClient, tmp_path: Path) -> None:
    bad = client.post(
        "/api/uploads",
        files=[
            ("clips", ("notes.txt", b"hello", "text/plain")),
            ("music", ("song.mp3", b"audio", "audio/mpeg")),
        ],
    )
    assert bad.status_code == 400
    assert "notes.txt" in bad.json()["detail"]

    uploaded = client.post(
        "/api/uploads",
        files=[
            ("clips", ("a.mp4", b"clip-a", "video/mp4")),
            ("clips", ("b.mov", b"clip-b", "video/quicktime")),
            ("music", ("piesa mea.mp3", b"audio", "audio/mpeg")),
        ],
    )
    assert uploaded.status_code == 200, uploaded.text
    payload = uploaded.json()
    assert payload["clip_count"] == 2
    assert payload["music"] == "piesa mea.mp3"

    created = client.post(
        "/api/projects/upload",
        json={"upload_id": payload["upload_id"], "settings": SETTINGS},
    )
    assert created.status_code == 200, created.text
    project = created.json()
    assert project["source"]["mode"] == "upload"
    assert project["status"] == "ready"
    assert project["plan"]["segments"]

    missing = client.post(
        "/api/projects/upload",
        json={"upload_id": "missing-upload", "settings": SETTINGS},
    )
    assert missing.status_code == 404


def test_upload_preserves_unicode_music_name_and_deduplicates_clip_names(
    client: TestClient,
) -> None:
    uploaded = client.post(
        "/api/uploads",
        files=[
            ("clips", ("clip1.mp4", b"a", "video/mp4")),
            ("clips", ("clip1.mp4", b"b", "video/mp4")),
            ("music", ("Piesă vară.mp3", b"audio", "audio/mpeg")),
        ],
    )
    assert uploaded.status_code == 200, uploaded.text
    payload = uploaded.json()
    assert payload["clip_count"] == 2
    upload_dir = next((Path(client.app.state.store.uploads) / payload["upload_id"]).glob("clips"))
    assert sorted(p.name for p in upload_dir.iterdir()) == ["clip1-2.mp4", "clip1.mp4"]


def test_cloud_mode_blocks_local_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(studio_server, "scan_folder", _fake_scan)
    monkeypatch.setattr(studio_server, "analyze_beats", _fake_beats)
    folder, music = _make_sources(tmp_path)
    app = studio_server.create_app(data_dir=tmp_path / "cloud", mode="cloud")
    with TestClient(app) as cloud:
        assert cloud.get("/api/health").json()["mode"] == "cloud"
        response = cloud.post(
            "/api/projects/local",
            json={"folder": str(folder), "music": str(music), "settings": SETTINGS},
        )
        assert response.status_code == 403
        assert "cloud" in response.json()["detail"].lower()


def test_render_interrupted_by_restart_is_marked_error(tmp_path: Path) -> None:
    data = tmp_path / "data"
    project_dir = data / "projects" / "20260101-000000-abcd"
    project_dir.mkdir(parents=True)
    stale = {
        "id": "20260101-000000-abcd",
        "created_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:00:00+00:00",
        "status": "rendering",
        "progress": "Randare video cu FFmpeg...",
        "error": None,
        "source": {},
        "settings": SETTINGS,
        "scan": None,
        "beats": None,
        "plan": None,
        "result": None,
    }
    (project_dir / "project.json").write_text(json.dumps(stale), encoding="utf-8")

    app = studio_server.create_app(data_dir=data, mode="local")
    with TestClient(app) as client:
        project = client.get(f"/api/projects/{stale['id']}").json()
        assert project["status"] == "error"
        assert "întreruptă" in project["error"]
        assert project["progress"] is None
