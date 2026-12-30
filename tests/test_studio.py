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
from framaflux.subtitles import normalize_style, write_subtitle_files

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


def _fake_render(plan: dict, out_path: str | Path | None = None, subtitles=None) -> dict:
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
        "subtitles": str(subtitles) if subtitles else None,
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
    assert payload["config"]["timeline"]["target_clips"] == 0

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


def test_local_project_target_clips_selects_best_count(client: TestClient, tmp_path: Path) -> None:
    folder, music = _make_sources(tmp_path, clips=5)
    settings = {**SETTINGS, "target_clips": 2}
    response = client.post(
        "/api/projects/local",
        json={"folder": str(folder), "music": str(music), "settings": settings},
    )
    assert response.status_code == 200, response.text
    project = response.json()
    plan = project["plan"]
    assert project["settings"]["target_clips"] == 2
    assert plan["clips"]["count"] == 5
    assert plan["clips"]["selected_count"] == 2
    assert plan["clips"]["selected"] == ["clip1.mp4", "clip2.mp4"]
    assert len(plan["segments"]) == 2
    assert [seg["clip"] for seg in plan["segments"]] == ["clip1.mp4", "clip2.mp4"]

    replanned = client.post(
        f"/api/projects/{project['id']}/replan",
        json={"settings": {**SETTINGS, "target_clips": 3}},
    )
    assert replanned.status_code == 200, replanned.text
    assert replanned.json()["plan"]["clips"]["selected_count"] == 3
    assert len(replanned.json()["plan"]["segments"]) == 3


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


def test_cloud_mode_requires_login_and_blocks_local_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(studio_server, "scan_folder", _fake_scan)
    monkeypatch.setattr(studio_server, "analyze_beats", _fake_beats)
    folder, music = _make_sources(tmp_path)
    app = studio_server.create_app(data_dir=tmp_path / "cloud", mode="cloud")
    with TestClient(app) as cloud:
        health = cloud.get("/api/health").json()
        assert health["mode"] == "cloud"
        assert health["auth_required"] is True
        payload = {"folder": str(folder), "music": str(music), "settings": SETTINGS}
        assert cloud.post("/api/projects/local", json=payload).status_code == 401
        assert cloud.get("/api/projects").status_code == 401

        registered = cloud.post(
            "/api/auth/register",
            json={"email": "ana@example.com", "password": "parola-lunga", "name": "Ana"},
        )
        assert registered.status_code == 200, registered.text
        headers = {"Authorization": f"Bearer {registered.json()['token']}"}
        response = cloud.post("/api/projects/local", json=payload, headers=headers)
        assert response.status_code == 403
        assert "cloud" in response.json()["detail"].lower()
        assert cloud.get("/api/projects", headers=headers).status_code == 200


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


def test_fonts_catalog_lists_romanian_diacritics_coverage(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_fonts = [
        {
            "family": "Georgia",
            "file": "georgia.ttf",
            "path": "C:/Windows/Fonts/georgia.ttf",
            "diacritics": True,
            "styles": ["Bold", "Regular"],
            "source": "system",
        },
        {
            "family": "Font Sărac",
            "file": "poor.ttf",
            "path": "C:/Windows/Fonts/poor.ttf",
            "diacritics": False,
            "styles": ["Regular"],
            "source": "project",
        },
        {
            "family": "Fără Verificare",
            "file": "unknown.ttf",
            "path": "C:/Windows/Fonts/unknown.ttf",
            "diacritics": None,
            "styles": ["Regular"],
            "source": "system",
        },
    ]
    monkeypatch.setattr(studio_server, "list_fonts", lambda refresh=False: fake_fonts)
    response = client.get("/api/fonts")
    assert response.status_code == 200
    payload = response.json()
    families = {item["family"]: item for item in payload["fonts"]}
    assert families["Georgia"]["diacritics"] is True
    assert families["Font Sărac"]["diacritics"] is False
    assert families["Fără Verificare"]["diacritics"] is None
    # Server-local paths are not part of the API contract.
    assert "path" not in families["Georgia"] and "file" not in families["Georgia"]
    assert payload["default"] == "Georgia"  # Arial is not in this fake catalog
    assert payload["style"]["highlight"] == "#FFD24A"
    assert "ă" in payload["sample"] and "ț" in payload["sample"]


def _fake_subtitle_builder(calls: list[dict] | None = None):
    cues = [
        {
            "start": 0.42,
            "end": 1.8,
            "text": "Salut lume",
            "words": [
                {"start": 0.5, "end": 1.0, "text": "Salut"},
                {"start": 1.05, "end": 1.45, "text": "lume"},
            ],
            "segment": 1,
            "clip": "clip1.mp4",
        }
    ]

    def fake_build(plan: dict, **kwargs):
        if calls is not None:
            calls.append(kwargs)
        progress = kwargs.get("progress")
        if progress:
            progress("transcribe", 1, 2, "clip1.mp4")
        style = normalize_style(kwargs.get("style"))
        stats = {
            "source": kwargs.get("source", "clips"),
            "model": kwargs.get("model", "small"),
            "language": kwargs.get("language", "ro"),
            "device": "cpu",
            "compute_type": "int8",
            "vad": kwargs.get("vad", True),
            "clips_transcribed": 2,
            "clips_with_speech": 1,
            "cached_clips": 0,
            "font": style["font"],
            "diacritics_checked": True,
            "cues": len(cues),
            "words": sum(len(cue["words"]) for cue in cues),
            "segments": len(plan["segments"]),
            "segments_with_speech": 1,
        }
        paths = write_subtitle_files(
            plan,
            cues,
            style,
            out=kwargs.get("out"),
            source=stats["source"],
            model=stats["model"],
            language=stats["language"],
            stats=stats,
        )
        return {
            "paths": {key: str(value) for key, value in paths.items()},
            "style": style,
            "cues": cues,
            "stats": stats,
            "warnings": [],
        }

    return fake_build


def _wait_project(client: TestClient, project_id: str, *, done_when) -> dict:
    deadline = time.monotonic() + 5.0
    state: dict = {}
    while time.monotonic() < deadline:
        state = client.get(f"/api/projects/{project_id}").json()
        if done_when(state):
            return state
        time.sleep(0.02)
    return state


def test_subtitles_generate_download_and_render_burns_ass(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder, music = _make_sources(tmp_path)
    created = client.post(
        "/api/projects/local",
        json={"folder": str(folder), "music": str(music), "settings": SETTINGS},
    )
    assert created.status_code == 200, created.text
    project = created.json()
    project_id = project["id"]
    assert project["subtitles"] is None

    calls: list[dict] = []
    monkeypatch.setattr(studio_server, "build_subtitles", _fake_subtitle_builder(calls))
    monkeypatch.setattr(
        studio_server,
        "prepare_style",
        lambda style=None, allow_missing_diacritics=False: normalize_style(style),
    )

    missing = client.get(f"/api/projects/{project_id}/subtitles.ass")
    assert missing.status_code == 404
    assert client.get(f"/api/projects/{project_id}/overlay.mov").status_code == 409

    started = client.post(
        f"/api/projects/{project_id}/subtitles",
        json={
            "style": {
                "font": "Georgia",
                "color": "#ffffff",
                "highlight": "#FFD24A",
                "highlight_mode": "active",
                "font_size": 54,
            },
            "source": "clips",
            "model": "small",
            "language": "ro",
        },
    )
    assert started.status_code == 200, started.text
    assert started.json()["subtitles"]["status"] == "running"

    state = _wait_project(
        client, project_id, done_when=lambda p: (p.get("subtitles") or {}).get("status") != "running"
    )
    subs = state["subtitles"]
    assert subs["status"] == "done", subs
    assert subs["style"]["font"] == "Georgia"
    assert subs["style"]["color"] == "#FFFFFF"
    assert subs["style"]["highlight"] == "#FFD24A"
    assert subs["style"]["highlight_mode"] == "active"
    assert subs["cues_total"] == 1 and subs["cues"][0]["text"] == "Salut lume"
    assert subs["stats"]["font"] == "Georgia"
    assert subs["ass_url"] == f"/api/projects/{project_id}/subtitles.ass"
    assert subs["srt_url"].endswith("/subtitles.srt")

    # The job received the normalized style and wrote inside the project folder.
    assert len(calls) == 1
    call = calls[0]
    assert call["style"]["highlight_mode"] == "active"
    assert call["style"]["highlight"] == "#FFD24A"
    project_dir = Path(tmp_path / "data" / "projects" / project_id)
    assert Path(call["out"]) == project_dir / "subtitles"
    assert Path(call["cache_dir"]) == Path(tmp_path / "data" / ".whisper")
    assert call["vad"] is True

    ass = client.get(subs["ass_url"])
    assert ass.status_code == 200
    assert ass.headers["content-type"].startswith("text/x-ssa")
    assert 'filename="studio-test_subtitrari.ass"' in ass.headers["content-disposition"]
    text = ass.text
    assert "Style: FramaFlux,Georgia,54,&H004AD2FF,&H00FFFFFF" in text
    assert "Salut" in text and "\\t(" in text  # active mode recolors the spoken word
    srt = client.get(subs["srt_url"])
    assert srt.status_code == 200
    assert "Salut lume" in srt.text
    assert 'filename="studio-test_subtitrari.srt"' in srt.headers["content-disposition"]
    sidecar = client.get(subs["json_url"])
    assert sidecar.status_code == 200
    assert sidecar.json()["style"]["font"] == "Georgia"

    # The subtitle can also leave as a transparent V2 layer for Premiere.
    def fake_overlay(ass_path, target, **kwargs):
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"overlay-bytes")
        return target

    monkeypatch.setattr(studio_server, "build_subtitle_overlay", fake_overlay)
    overlay = client.get(f"/api/projects/{project_id}/overlay.mov")
    assert overlay.status_code == 200
    assert overlay.content == b"overlay-bytes"
    overlay_xml = client.get(f"/api/projects/{project_id}/premiere-overlay.xml")
    assert overlay_xml.status_code == 200
    overlay_root = ET.fromstring(overlay_xml.content)
    assert len(overlay_root.findall("sequence/media/video/track")) == 2
    assert (
        overlay_root.findall("sequence/media/video/track")[1]
        .find("clipitem")
        .findtext("alphatype")
        == "straight"
    )

    # Rendering burns the ASS by default once subtitles exist.
    first_render = client.post(f"/api/projects/{project_id}/render")
    assert first_render.status_code == 200
    assert first_render.json()["burn_subtitles"] is True
    state = _wait_project(client, project_id, done_when=lambda p: p["status"] != "rendering")
    assert state["status"] == "done", state
    assert state["result"]["subtitles"] == str(project_dir / "subtitles.ass")

    # ...and a clean render can still be requested explicitly.
    clean = client.post(f"/api/projects/{project_id}/render", json={"burn_subtitles": False})
    assert clean.status_code == 200
    assert clean.json()["burn_subtitles"] is False
    state = _wait_project(client, project_id, done_when=lambda p: p["status"] != "rendering")
    assert state["status"] == "done", state
    assert state["result"]["subtitles"] is None


def test_subtitles_errors_running_guard_and_replan_invalidation(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = client.app
    store = app.state.store
    folder, music = _make_sources(tmp_path)
    created = client.post(
        "/api/projects/local",
        json={"folder": str(folder), "music": str(music), "settings": SETTINGS},
    )
    project_id = created.json()["id"]
    monkeypatch.setattr(
        studio_server,
        "prepare_style",
        lambda style=None, allow_missing_diacritics=False: normalize_style(style),
    )
    monkeypatch.setattr(studio_server, "build_subtitles", _fake_subtitle_builder())

    bad_color = client.post(
        f"/api/projects/{project_id}/subtitles", json={"style": {"color": "rox"}}
    )
    assert bad_color.status_code == 422
    assert "Culoare" in bad_color.json()["detail"]
    bad_mode = client.post(
        f"/api/projects/{project_id}/subtitles", json={"style": {"highlight_mode": "blink"}}
    )
    assert bad_mode.status_code == 422
    assert client.post("/api/projects/missing/subtitles", json={}).status_code == 404

    started = client.post(f"/api/projects/{project_id}/subtitles", json={})
    assert started.status_code == 200
    state = _wait_project(
        client, project_id, done_when=lambda p: (p.get("subtitles") or {}).get("status") == "done"
    )
    assert state["subtitles"]["status"] == "done"

    # While the transcription job runs, render and replan are refused.
    stored = store.read(project_id)
    stored["subtitles"]["status"] = "running"
    store.write(stored)
    busy_render = client.post(f"/api/projects/{project_id}/render")
    assert busy_render.status_code == 409
    assert "Subtitrările se generează" in busy_render.json()["detail"]
    busy_replan = client.post(
        f"/api/projects/{project_id}/replan", json={"settings": SETTINGS}
    )
    assert busy_replan.status_code == 409
    again = client.post(f"/api/projects/{project_id}/subtitles", json={})
    assert again.status_code == 409

    stored = store.read(project_id)
    stored["subtitles"]["status"] = "done"
    store.write(stored)
    project_dir = store.project_dir(project_id)
    assert (project_dir / "subtitles.ass").is_file()

    # A new plan invalidates the old subtitles and files.
    replanned = client.post(
        f"/api/projects/{project_id}/replan",
        json={"settings": {**SETTINGS, "target_duration": 14}},
    )
    assert replanned.status_code == 200, replanned.text
    assert replanned.json()["subtitles"] is None
    for name in ("subtitles.ass", "subtitles.srt", "subtitles.json"):
        assert not (project_dir / name).exists()
    assert client.get(f"/api/projects/{project_id}/subtitles.ass").status_code == 404

    # A project without a plan cannot generate subtitles.
    empty = store.create(
        {"folder": str(folder), "music": str(music)}, studio_server.PlanSettings()
    )
    no_plan = client.post(f"/api/projects/{empty['id']}/subtitles", json={})
    assert no_plan.status_code == 409
    assert "Planul" in no_plan.json()["detail"]


def test_effects_generate_download_and_replan_invalidation(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder, music = _make_sources(tmp_path)
    created = client.post(
        "/api/projects/local",
        json={"folder": str(folder), "music": str(music), "settings": SETTINGS},
    )
    assert created.status_code == 200, created.text
    project_id = created.json()["id"]

    defaults = client.get("/api/defaults").json()
    assert defaults["effects"]["flash"]["color"] == "#FFD24A"
    assert defaults["effect_names"] == ["flash", "zoom", "title", "transitions"]
    assert defaults["effects"]["transitions"]["enabled"] is False
    assert defaults["transition_styles"] == [
        "whip",
        "zoomblur",
        "glitch",
        "lightleak",
        "spin",
        "shake",
        "blur",
        "slide",
    ]
    assert "cuts" in defaults["effect_beat_modes"]

    # Effects need a rendered video first.
    early = client.post(f"/api/projects/{project_id}/effects", json={"effects": {"enabled": True}})
    assert early.status_code == 409
    assert "Randeaz" in early.json()["detail"]

    started = client.post(f"/api/projects/{project_id}/render")
    assert started.status_code == 200
    state = _wait_project(client, project_id, done_when=lambda p: p["status"] != "rendering")
    assert state["status"] == "done", state

    def fake_build(plan, base_video, directory, options, **kwargs):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "index.html").write_text("<html>hf</html>", encoding="utf-8")
        (directory / "effects.json").write_text('{"cues": []}', encoding="utf-8")
        return {
            "project": str(directory),
            "index": str(directory / "index.html"),
            "active": ["flash", "zoom", "title"],
            "options": options,
            "cues": [],
        }

    monkeypatch.setattr(studio_server, "build_hyperframes_project", fake_build)

    bad = client.post(f"/api/projects/{project_id}/effects", json={"effects": {"flash": {"color": "rox"}}})
    assert bad.status_code == 422
    none_active = client.post(
        f"/api/projects/{project_id}/effects",
        json={"effects": {"flash": False, "zoom": False, "title": False}},
    )
    assert none_active.status_code == 422
    assert "Niciun efect" in none_active.json()["detail"]

    generated = client.post(
        f"/api/projects/{project_id}/effects",
        json={"effects": {"enabled": True, "title": {"text": "Salut"}}},
    )
    assert generated.status_code == 200, generated.text
    effects = generated.json()["effects"]
    assert effects["status"] == "done"
    assert effects["active"] == ["flash", "zoom", "title"]
    assert effects["json_url"] == f"/api/projects/{project_id}/effects.json"
    assert effects["html_url"] == f"/api/projects/{project_id}/effects.html"

    sidecar = client.get(effects["json_url"])
    assert sidecar.status_code == 200
    assert sidecar.json() == {"cues": []}
    page = client.get(effects["html_url"])
    assert page.status_code == 200
    assert "hf" in page.text

    # A new plan drops the effects project and its files.
    project_dir = Path(effects["project"])
    replanned = client.post(
        f"/api/projects/{project_id}/replan", json={"settings": SETTINGS}
    )
    assert replanned.status_code == 200, replanned.text
    assert replanned.json()["effects"] is None
    assert not project_dir.exists()
    assert client.get(effects["json_url"]).status_code == 404


def test_render_with_effects_passes_options_and_validates(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder, music = _make_sources(tmp_path)
    created = client.post(
        "/api/projects/local",
        json={"folder": str(folder), "music": str(music), "settings": SETTINGS},
    )
    project_id = created.json()["id"]
    calls: list[dict] = []

    def fake_render(plan, out_path=None, subtitles=None, effects=None):
        calls.append({"out": str(out_path), "subtitles": subtitles, "effects": effects})
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 128)
        return {
            "output": str(out),
            "elapsed_seconds": 0.5,
            "segments": len(plan["segments"]),
            "frames": int(plan["timeline"]["end_frame"]),
            "size_bytes": out.stat().st_size,
            "loudness_trace": [-14.0],
            "subtitles": None,
            "effects": {
                "project": str(Path(out_path).parent / "proj"),
                "active": ["flash", "title"],
                "options": effects,
                "cues": [{"effect": "flash", "time": 0.5}],
            },
        }

    monkeypatch.setattr(studio_server, "render_plan", fake_render)
    monkeypatch.setattr(studio_server, "hyperframes_available", lambda: False)

    unavailable = client.post(
        f"/api/projects/{project_id}/render",
        json={"burn_subtitles": False, "effects": {"enabled": True}},
    )
    assert unavailable.status_code == 503
    assert "HyperFrames" in unavailable.json()["detail"]
    assert calls == []

    bad = client.post(
        f"/api/projects/{project_id}/render",
        json={"burn_subtitles": False, "effects": {"flash": {"intensity": 7}}},
    )
    assert bad.status_code == 422

    monkeypatch.setattr(studio_server, "hyperframes_available", lambda: True)
    started = client.post(
        f"/api/projects/{project_id}/render",
        json={
            "burn_subtitles": False,
            "effects": {"enabled": True, "flash": {"every_beats": 2}, "zoom": False},
        },
    )
    assert started.status_code == 200, started.text
    assert started.json()["effects"] == ["flash", "title"]
    state = _wait_project(client, project_id, done_when=lambda p: p["status"] != "rendering")
    assert state["status"] == "done", state
    assert len(calls) == 1
    assert calls[0]["effects"]["flash"]["every_beats"] == 2
    assert calls[0]["effects"]["zoom"]["enabled"] is False
    assert calls[0]["effects"]["transitions"]["enabled"] is False
    assert state["result"]["effects"]["active"] == ["flash", "title"]
    assert state["effects"]["status"] == "done"

    # Transitions-only render: opt-in, classic effects off.
    calls.clear()
    started = client.post(
        f"/api/projects/{project_id}/render",
        json={
            "burn_subtitles": False,
            "effects": {
                "enabled": True,
                "flash": False,
                "zoom": False,
                "title": False,
                "transitions": {
                    "enabled": True,
                    "style": "lightleak",
                    "duration": 0.5,
                    "at": "both",
                },
            },
        },
    )
    assert started.status_code == 200, started.text
    assert started.json()["effects"] == ["transitions"]
    state = _wait_project(client, project_id, done_when=lambda p: p["status"] != "rendering")
    assert state["status"] == "done", state
    assert len(calls) == 1
    assert calls[0]["effects"]["transitions"] == {
        "enabled": True,
        "style": "lightleak",
        "duration": 0.5,
        "intensity": 1.0,
        "at": "both",
        "every_beats": 4,
        "max_count": 0,
        "seed": 0,
    }


def test_style_model_is_learned_and_settings_persist(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    learned: list[str] = []

    def fake_learn(path, **kwargs):
        learned.append(str(path))
        return {"learned": 1, "files": ["model.mp4"], "library": {"count": 3}}

    monkeypatch.setattr(studio_server, "learn_model", fake_learn)
    folder, music = _make_sources(tmp_path)
    model_path = str(tmp_path / "model")
    response = client.post(
        "/api/projects/local",
        json={
            "folder": str(folder),
            "music": str(music),
            "settings": {**SETTINGS, "model": model_path},
        },
    )
    assert response.status_code == 200, response.text
    project = response.json()
    assert learned == [model_path]
    assert project["settings"]["model"] == model_path
    assert project["style_model"] == {
        "path": model_path,
        "learned": 1,
        "files": ["model.mp4"],
        "references": 3,
    }

    def boom(path, **kwargs):
        raise studio_server.FramaFluxError("Modelul nu poate fi citit.")

    monkeypatch.setattr(studio_server, "learn_model", boom)
    bad = client.post(
        "/api/projects/local",
        json={
            "folder": str(folder),
            "music": str(music),
            "settings": {**SETTINGS, "model": model_path},
        },
    )
    assert bad.status_code == 422
    assert "Modelul" in bad.json()["detail"]


def test_learned_style_shapes_studio_plans(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library = tmp_path / "style.json"
    library.write_text(
        json.dumps(
            {
                "version": 1,
                "count": 2,
                "aspect": "9:16",
                "width": 1080,
                "height": 1920,
                "bpm": 120.0,
                "shots": {"median": 1.0},
                "flash_rate": 0.5,
                "motion": 0.1,
                "palette": [],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("FRAMAFLUX_STYLE_LIBRARY", str(library))
    folder, music = _make_sources(tmp_path)
    response = client.post(
        "/api/projects/local",
        json={"folder": str(folder), "music": str(music), "settings": SETTINGS},
    )
    assert response.status_code == 200, response.text
    effects = response.json()["plan"]["effects"]
    assert effects["enabled"] is True
    assert effects["flash"]["enabled"] is True
    assert effects["flash"]["every_beats"] == 4  # 0.5 flashes/s at 120 BPM
    assert effects["zoom"]["scale"] == pytest.approx(1.06)
    assert response.json()["plan"]["style"]["count"] == 2


def test_delete_project_removes_files_and_refuses_busy(
    client: TestClient, tmp_path: Path
) -> None:
    folder, music = _make_sources(tmp_path)
    created = client.post(
        "/api/projects/local",
        json={"folder": str(folder), "music": str(music), "settings": SETTINGS},
    )
    assert created.status_code == 200, created.text
    project_id = created.json()["id"]
    store = client.app.state.store
    project_dir = store.project_dir(project_id)
    assert project_dir.is_dir()

    busy = store.read(project_id)
    busy["status"] = "rendering"
    store.write(busy)
    assert client.delete(f"/api/projects/{project_id}").status_code == 409

    busy = store.read(project_id)
    busy["status"] = "ready"
    store.write(busy)
    response = client.delete(f"/api/projects/{project_id}")
    assert response.status_code == 200
    assert response.json() == {"deleted": project_id}
    assert not project_dir.exists()
    assert client.get(f"/api/projects/{project_id}").status_code == 404


def test_subtitle_default_style_endpoint(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library = tmp_path / "library.json"
    monkeypatch.setenv("FRAMAFLUX_STYLE_LIBRARY", str(library))
    monkeypatch.setattr(
        studio_server,
        "prepare_style",
        lambda style=None, allow_missing_diacritics=False: normalize_style(style),
    )
    empty = client.get("/api/style")
    assert empty.status_code == 200 and empty.json()["library"] is None

    saved = client.put(
        "/api/style/subtitle",
        json={
            "style": {
                "font": "Georgia",
                "font_size": 48,
                "color": "#0000FF",
                "highlight": "#00AAFF",
                "uppercase": True,
                "position": "top",
            }
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["style"]["uppercase"] is True
    payload = client.get("/api/style").json()["library"]
    assert payload["subtitle"]["style"]["color"] == "#0000FF"
    assert payload["subtitle"]["style"]["position"] == "top"
    assert payload["subtitle"]["source"] == "manual"
    assert library.is_file()

    bad = client.put("/api/style/subtitle", json={"style": {"color": "albastru"}})
    assert bad.status_code == 422


def test_manual_clip_selection_and_folder_listing(
    client: TestClient, tmp_path: Path
) -> None:
    folder, music = _make_sources(tmp_path)
    listing = client.get("/api/folder/videos", params={"folder": str(folder)})
    assert listing.status_code == 200
    assert listing.json()["videos"] == ["clip1.mp4", "clip2.mp4", "clip3.mp4"]
    missing = client.get("/api/folder/videos", params={"folder": str(tmp_path / "missing")})
    assert missing.status_code == 400

    created = client.post(
        "/api/projects/local",
        json={
            "folder": str(folder),
            "music": str(music),
            "settings": {**SETTINGS, "clip_order": ["clip3.mp4", "clip1.mp4"]},
        },
    )
    assert created.status_code == 200, created.text
    project = created.json()
    assert project["settings"]["clip_order"] == ["clip3.mp4", "clip1.mp4"]
    assert project["plan"]["clips"]["manual_order"] is True
    assert project["plan"]["clips"]["order"] == ["clip3.mp4", "clip1.mp4"]
    assert project["plan"]["segments"][0]["clip"] == "clip3.mp4"


def test_projects_can_be_pinned_to_the_top(client: TestClient, tmp_path: Path) -> None:
    folder, music = _make_sources(tmp_path)
    ids = []
    for name in ("Primul", "Al doilea"):
        created = client.post(
            "/api/projects/local",
            json={
                "folder": str(folder),
                "music": str(music),
                "settings": {**SETTINGS, "name": name},
            },
        )
        assert created.status_code == 200, created.text
        ids.append(created.json()["id"])
    assert all(p["pinned"] is False for p in client.get("/api/projects").json()["projects"])

    pinned = client.put(f"/api/projects/{ids[0]}/pin", json={"pinned": True})
    assert pinned.status_code == 200
    assert pinned.json() == {"id": ids[0], "pinned": True}
    listed = client.get("/api/projects").json()["projects"]
    assert listed[0]["id"] == ids[0] and listed[0]["pinned"] is True

    released = client.put(f"/api/projects/{ids[0]}/pin", json={"pinned": False})
    assert released.json()["pinned"] is False
    assert all(p["pinned"] is False for p in client.get("/api/projects").json()["projects"])
    assert client.put("/api/projects/missing/pin", json={"pinned": True}).status_code == 404


MONTAGE_SETTINGS = {
    "name": "Montaj Studio",
    "mode": "auto",
    "target_duration": 20,
    "segment_length": 4,
    "min_silence": 0.35,
    "silence_db": -35,
    "width": 1280,
    "height": 720,
    "fps": 30,
    "fade_out": 1.5,
    "loudness_lufs": -14,
}


def _fake_montage_probe(video: str | Path) -> dict:
    path = Path(video)
    return {
        "file": path.name,
        "path": str(path),
        "duration": 90.0,
        "width": 1280,
        "height": 720,
        "fps": 30.0,
        "rotation": 0,
        "video_codec": "h264",
        "pix_fmt": "yuv420p",
        "has_audio": False,
        "audio_codec": "",
    }


def test_montage_project_lifecycle_and_workflow_guards(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(studio_server, "probe_clip", _fake_montage_probe)
    video = tmp_path / "filmare lunga.mp4"
    video.write_bytes(b"x")

    created = client.post(
        "/api/projects/montage/local",
        json={"video": str(video), "settings": MONTAGE_SETTINGS},
    )
    assert created.status_code == 200, created.text
    project = created.json()
    project_id = project["id"]
    assert project["workflow"] == "montage"
    assert "premiere_url" not in project
    assert project["plan_url"] == f"/api/projects/{project_id}/plan"
    assert project["report_url"] == f"/api/projects/{project_id}/report.md"
    assert project["status"] == "ready"
    plan = project["plan"]
    assert plan["mode"] == "montage"
    assert plan["timeline"]["mode"] == "montage"
    assert plan["audio"]["source"] == "silent"
    assert plan["audio"]["beats"] == []
    assert plan["audio"]["bpm"] is None
    assert plan["effects"] is None
    assert plan["style"] is None
    assert plan["diagnostics"]["used_cut_mode"] == "highlights"
    assert project["settings"]["target_duration"] == 20
    assert project["settings"]["width"] == 1280
    assert project["scan"]["count"] == 1

    listed = client.get("/api/projects").json()["projects"]
    assert listed[0]["id"] == project_id
    assert listed[0]["workflow"] == "montage"
    assert client.get(f"/api/projects/{project_id}").json()["workflow"] == "montage"

    report = client.get(project["report_url"])
    assert report.status_code == 200
    assert report.text.startswith("# FramaFlux — Raport de montaj: Montaj Studio")
    assert "Adaugă Subtitrare" in report.text

    # Montaj explicitly refuses subtitles, effects, Premiere and Slideshow replanning.
    replan = client.post(
        f"/api/projects/{project_id}/replan", json={"settings": SETTINGS}
    )
    assert replan.status_code == 409
    assert "montaj" in replan.json()["detail"].lower()
    subtitles = client.post(f"/api/projects/{project_id}/subtitles", json={})
    assert subtitles.status_code == 409
    assert "Adaugă Subtitrare" in subtitles.json()["detail"]
    effects = client.post(f"/api/projects/{project_id}/effects", json={})
    assert effects.status_code == 409
    assert "efecte" in effects.json()["detail"]
    premiere = client.get(f"/api/projects/{project_id}/premiere.xml")
    assert premiere.status_code == 422
    assert "Slideshow" in premiere.json()["detail"]
    assert client.get(f"/api/projects/{project_id}/premiere-overlay.xml").status_code == 409
    assert client.get(f"/api/projects/{project_id}/overlay.mov").status_code == 409

    active_effect = {"enabled": True, "flash": True, "zoom": False, "title": False}
    rejected = client.post(
        f"/api/projects/{project_id}/render",
        json={"burn_subtitles": False, "effects": active_effect},
    )
    assert rejected.status_code == 422
    assert "Montajul nu suportă efecte" in rejected.json()["detail"]

    # Rendering a montage ignores burn_subtitles and never burns subtitles.
    started = client.post(
        f"/api/projects/{project_id}/render", json={"burn_subtitles": True}
    )
    assert started.status_code == 200, started.text
    done = _wait_project(
        client, project_id, done_when=lambda p: p["status"] in ("done", "error")
    )
    assert done["status"] == "done", done
    assert done["result"]["subtitles"] is None
    assert done["result"]["report"]["ok"] is True

    replanned = client.post(
        f"/api/projects/{project_id}/montage/replan",
        json={"settings": {**MONTAGE_SETTINGS, "target_duration": 10, "mode": "pauses"}},
    )
    assert replanned.status_code == 200, replanned.text
    updated = replanned.json()
    assert updated["plan"]["mode"] == "montage"
    assert updated["plan"]["diagnostics"]["used_cut_mode"] == "highlights"
    assert any("pistă audio" in w for w in updated["plan"]["diagnostics"]["warnings"])
    assert updated["plan"]["timeline"]["duration"] <= 10.0 + 1e-6
    assert updated["result"] is None
    assert not (client.app.state.store.project_dir(project_id) / "output.mp4").exists()

    # The Slideshow replan endpoint still rejects montage projects.
    assert (
        client.post(
            f"/api/projects/{project_id}/replan", json={"settings": SETTINGS}
        ).status_code
        == 409
    )


def test_montage_upload_and_validation(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(studio_server, "probe_clip", _fake_montage_probe)

    bad = client.post(
        "/api/montage/uploads",
        files=[("file", ("notes.txt", b"hello", "text/plain"))],
    )
    assert bad.status_code == 400
    assert "notes.txt" in bad.json()["detail"]

    uploaded = client.post(
        "/api/montage/uploads",
        files=[("file", ("filmare.mp4", b"video-bytes", "video/mp4"))],
    )
    assert uploaded.status_code == 200, uploaded.text
    upload_id = uploaded.json()["upload_id"]
    assert uploaded.json()["filename"] == "filmare.mp4"

    odd = client.post(
        "/api/projects/montage/upload",
        json={
            "upload_id": upload_id,
            "settings": {**MONTAGE_SETTINGS, "width": 1281},
        },
    )
    assert odd.status_code == 422
    assert "pare" in odd.json()["detail"]

    created = client.post(
        "/api/projects/montage/upload",
        json={"upload_id": upload_id, "settings": MONTAGE_SETTINGS},
    )
    assert created.status_code == 200, created.text
    project = created.json()
    assert project["workflow"] == "montage"
    assert project["source"]["mode"] == "upload"
    assert project["plan"]["mode"] == "montage"

    missing = client.post(
        "/api/projects/montage/upload",
        json={"upload_id": "missing-upload", "settings": MONTAGE_SETTINGS},
    )
    assert missing.status_code == 404

    local_missing = client.post(
        "/api/projects/montage/local",
        json={"video": str(tmp_path / "nope.mp4"), "settings": MONTAGE_SETTINGS},
    )
    assert local_missing.status_code == 400
    assert "nu există" in local_missing.json()["detail"]

    text_file = tmp_path / "nota.txt"
    text_file.write_text("x", encoding="utf-8")
    wrong_ext = client.post(
        "/api/projects/montage/local",
        json={"video": str(text_file), "settings": MONTAGE_SETTINGS},
    )
    assert wrong_ext.status_code == 400
    assert "format video" in wrong_ext.json()["detail"]

    # A normal Slideshow project cannot use the montage replan endpoint.
    folder, music = _make_sources(tmp_path)
    edit = client.post(
        "/api/projects/local",
        json={"folder": str(folder), "music": str(music), "settings": SETTINGS},
    ).json()
    assert edit["workflow"] == "edit"
    wrong_replan = client.post(
        f"/api/projects/{edit['id']}/montage/replan",
        json={"settings": MONTAGE_SETTINGS},
    )
    assert wrong_replan.status_code == 409
    assert "nu este un montaj" in wrong_replan.json()["detail"]


def test_cloud_mode_blocks_local_montage(tmp_path: Path) -> None:
    app = studio_server.create_app(data_dir=tmp_path / "cloud", mode="cloud")
    with TestClient(app) as cloud:
        payload = {"video": str(tmp_path / "film.mp4"), "settings": MONTAGE_SETTINGS}
        assert cloud.post("/api/projects/montage/local", json=payload).status_code == 401
        assert cloud.post("/api/montage/uploads").status_code == 401
        registered = cloud.post(
            "/api/auth/register",
            json={"email": "montaj@example.com", "password": "parola-lunga", "name": "Montaj"},
        )
        assert registered.status_code == 200, registered.text
        headers = {"Authorization": f"Bearer {registered.json()['token']}"}
        blocked = cloud.post("/api/projects/montage/local", json=payload, headers=headers)
        assert blocked.status_code == 403
        assert "cloud" in blocked.json()["detail"].lower()


def test_workflow_ui_static_assets(client: TestClient) -> None:
    page = client.get("/").text
    script = client.get("/app.js").text
    styles = client.get("/styles.css").text

    # Workflow menu lives in the top bar with three entries, in order.
    menu = page.index('class="top-menu"')
    topbar_end = page.index("</header>")
    edit_pos = page.index('id="modeEdit"')
    montage_pos = page.index('id="modeMontage"')
    final_pos = page.index('id="modeFinal"')
    assert menu < edit_pos < montage_pos < final_pos < topbar_end
    assert ">Slideshow</button>" in page
    assert ">Montaj</button>" in page
    assert ">Adaugă Subtitrare</button>" in page
    assert "Montaj pe ritm" not in page
    assert "Video final</button>" not in page
    assert 'class="mode-switch"' not in page

    # Slideshow has no subtitle card or subtitle controls; subtitles live in Adaugă Subtitrare.
    assert 'id="subtitlesCard"' not in page
    assert 'id="subBurn"' not in page
    assert 'id="subGenerateBtn"' not in page
    assert 'id="finalCard2"' in page

    # Montaj panel, steps and replan controls exist; clip selection stays optional.
    assert 'id="panelMontage"' in page
    assert 'id="montageSteps"' in page
    assert 'id="montageReplanCard"' in page
    assert 'id="montageCreateBtn"' in page
    target_input = page[page.index('id="targetClips"') : page.index('id="targetClips"') + 160]
    assert 'value="0"' in target_input
    assert 'id="manualClips"' in page

    # Topbar styling replaces the old rail switch.
    assert ".top-menu {" in styles
    assert ".mode-switch" not in styles

    # JS defaults: automatic multi-clip selection, no leftover subtitle bindings.
    assert 'FORM_KEY = "framaflux.studio.form.v2"' in script
    assert '"#panelMontage"' in script
    assert "burn_subtitles: false" in script
    assert '$("#modeMontage")' in script
    assert '$("#subBurn")' not in script
    assert '$("#subGenerateBtn")' not in script
    assert "populateFontSelect" not in script
    assert "syncSubtitlePreview" not in script
    assert "renderSubtitleJobState" not in script

    # Optional trend transitions live in the effects card, unchecked by default.
    assert 'id="fxTransition"' in page
    assert "Tranziții între clipuri" in page
    assert 'id="fxTransitionStyle"' in page
    assert 'id="fxTransitionAt"' in page
    assert 'value="lightleak"' in page
    assert 'value="glitch"' in page
    assert "transitions: {" in script
    assert '#fxTransition' in script
    assert ".effects-subhead {" in styles
