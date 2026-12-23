"""Tests for cloud mode: accounts, bearer sessions, per-account isolation, render queue."""

from __future__ import annotations

import itertools
import json
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from framaflux.cloud import CloudAccounts, CloudError, RenderQueue, verify_password
from framaflux.studio import server as studio_server

SETTINGS = {
    "name": "Cloud Test",
    "target_duration": 6,
    "cut_mode": "music",
    "cut_every_beats": 2,
    "order": "chronological",
    "width": 640,
    "height": 360,
    "fps": 30,
    "fade_out": 1.0,
    "loudness_lufs": -14,
}


# --------------------------------------------------------------------------- helpers


def _fake_scan(folder: str | Path) -> dict:
    root = Path(folder)
    files = sorted(root.glob("*.mp4"))
    clips = [
        {
            "file": p.name,
            "path": str(p),
            "duration": 6.0,
            "width": 640,
            "height": 360,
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
    beats = [round(0.5 + 0.5 * i, 3) for i in range(30)]
    return {
        "file": str(music),
        "duration": 16.0,
        "sample_rate": 22050,
        "bpm": 120.0,
        "beat_count": len(beats),
        "beats": beats,
        "beat_energy": [0.5] * len(beats),
        "warnings": [],
    }


def _fake_render(plan: dict, out_path: str | Path | None = None, subtitles=None, effects=None) -> dict:
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 1024)
    return {
        "output": str(out),
        "elapsed_seconds": 0.1,
        "segments": len(plan["segments"]),
        "frames": int(plan["timeline"]["end_frame"]),
        "size_bytes": out.stat().st_size,
        "loudness_trace": [-14.0],
        "subtitles": str(subtitles) if subtitles else None,
        "effects": None,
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


def _upload_sources(client: TestClient, headers: dict, clips: int = 2) -> str:
    """Cloud projects come from uploads (local folders are refused in cloud mode)."""
    files = [("clips", (f"clip{i}.mp4", b"clip-bytes", "video/mp4")) for i in range(1, clips + 1)]
    files.append(("music", ("song.mp3", b"music-bytes", "audio/mpeg")))
    response = client.post("/api/uploads", files=files, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["upload_id"]


def _create_project(client: TestClient, headers: dict, upload_id: str) -> dict:
    response = client.post(
        "/api/projects/upload",
        json={"upload_id": upload_id, "settings": SETTINGS},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


def _register(client: TestClient, email: str, password: str = "parola-lunga") -> dict:
    response = client.post(
        "/api/auth/register", json={"email": email, "password": password, "name": email.split("@")[0]}
    )
    assert response.status_code == 200, response.text
    return response.json()


def _headers(payload: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {payload['token']}"}


def _wait(client: TestClient, path: str, headers: dict, done_when, timeout: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout
    state: dict = {}
    while time.monotonic() < deadline:
        state = client.get(path, headers=headers).json()
        if done_when(state):
            return state
        time.sleep(0.02)
    return state


# --------------------------------------------------------------------------- accounts


def test_password_hashing_and_verification() -> None:
    from framaflux.cloud import hash_password

    record = hash_password("s3cret-parola")
    assert record["algorithm"] == "scrypt"
    assert "s3cret-parola" not in json.dumps(record)
    assert verify_password("s3cret-parola", record) is True
    assert verify_password("alta-parola", record) is False
    assert verify_password("s3cret-parola", None) is False
    assert verify_password("s3cret-parola", {"algorithm": "plain"}) is False
    assert verify_password("s3cret-parola", {**record, "hash": "zz"}) is False
    assert verify_password("s3cret-parola", {**record, "n": 1}) is False


def test_register_login_tokens_and_expiry(tmp_path: Path) -> None:
    accounts = CloudAccounts(tmp_path / "cloud")
    user, token = accounts.register("Ana@Example.com", "parola-lunga", "Ana")
    assert user["email"] == "Ana@Example.com"
    assert user["name"] == "Ana"
    assert user["id"]
    assert token

    assert accounts.user_for_token(token)["id"] == user["id"]
    # Tokens are stored hashed, never in clear text.
    raw = (tmp_path / "cloud" / "sessions.json").read_text(encoding="utf-8")
    assert token not in raw

    with pytest.raises(CloudError, match="deja"):
        accounts.register("ana@example.com", "parola-lunga")
    with pytest.raises(CloudError, match="Emailul"):
        accounts.register("nu-e-email", "parola-lunga")
    with pytest.raises(CloudError, match="8 caractere"):
        accounts.register("bob@example.com", "scurt")

    logged, token2 = accounts.login("ANA@example.com", "parola-lunga")
    assert logged["id"] == user["id"]
    with pytest.raises(CloudError) as info:
        accounts.login("ana@example.com", "gresit")
    assert info.value.status_code == 401

    assert accounts.revoke(token2) is True
    assert accounts.user_for_token(token2) is None
    assert accounts.revoke(token2) is False

    # Expired sessions are dropped on use.
    sessions = json.loads((tmp_path / "cloud" / "sessions.json").read_text(encoding="utf-8"))
    for record in sessions.values():
        record["expires_at"] = "2000-01-01T00:00:00+00:00"
    (tmp_path / "cloud" / "sessions.json").write_text(json.dumps(sessions), encoding="utf-8")
    assert accounts.user_for_token(token) is None

    # Each account has its own data folder.
    assert accounts.data_root(user["id"]) != accounts.data_root("abcdefabcdef")


# --------------------------------------------------------------------------- queue


def test_render_queue_runs_fifo_and_persists(tmp_path: Path) -> None:
    order: list[str] = []
    gate = threading.Event()
    started = threading.Event()

    def runner(job: dict) -> None:
        if job["project_id"] == "p1":
            started.set()
            gate.wait(60)
        order.append(job["project_id"])

    queue = RenderQueue(tmp_path / "queue", runner)
    first = queue.submit("user-a", "p1")
    assert first["position"] == 1
    assert started.wait(60)
    second = queue.submit("user-b", "p2")
    third = queue.submit("user-a", "p3")
    assert second["position"] == 2  # p1 runs, p2 waits ahead of p3
    assert third["position"] == 3
    assert [job["project_id"] for job in queue.jobs_for("user-a")] == ["p1", "p3"]
    assert [job["project_id"] for job in queue.jobs_for("user-b")] == ["p2"]

    gate.set()
    assert queue.wait_idle(30)
    assert order == ["p1", "p2", "p3"]
    assert all(job["status"] == "done" for job in queue.jobs_for("user-a"))

    # A second queue on the same folder sees the finished history.
    again = RenderQueue(tmp_path / "queue", runner)
    assert [job["status"] for job in again.jobs_for("user-b")] == ["done"]
    again.stop()


def test_render_queue_reports_errors_and_recovers_interrupted_jobs(tmp_path: Path) -> None:
    def failing(job: dict) -> None:
        raise CloudError("FFmpeg a căzut.")

    queue = RenderQueue(tmp_path / "queue", failing)
    queue.submit("user-a", "p1")
    assert queue.wait_idle(30)
    job = queue.jobs_for("user-a")[0]
    assert job["status"] == "error"
    assert "FFmpeg" in job["error"]
    queue.stop()

    # A queued/running job from a previous process is marked as interrupted.
    state = json.loads((tmp_path / "queue" / "queue.json").read_text(encoding="utf-8"))
    state["jobs"][0].update({"status": "running", "error": None})
    (tmp_path / "queue" / "queue.json").write_text(json.dumps(state), encoding="utf-8")
    recovered = RenderQueue(tmp_path / "queue", failing)
    assert recovered.jobs_for("user-a")[0]["status"] == "error"
    assert "întreruptă" in recovered.jobs_for("user-a")[0]["error"]
    recovered.stop()


# --------------------------------------------------------------------------- Studio cloud API


@pytest.fixture
def cloud_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(studio_server, "scan_folder", _fake_scan)
    monkeypatch.setattr(studio_server, "analyze_beats", _fake_beats)
    monkeypatch.setattr(studio_server, "render_plan", _fake_render)
    monkeypatch.setattr(studio_server, "verify_video", _fake_verify)
    app = studio_server.create_app(data_dir=tmp_path / "data", mode="cloud")
    with TestClient(app) as client:
        yield client
        if app.state.queue is not None:
            app.state.queue.stop()


def test_cloud_auth_api_and_account_isolation(
    cloud_client: TestClient, tmp_path: Path
) -> None:
    client = cloud_client
    health = client.get("/api/health").json()
    assert health["mode"] == "cloud" and health["auth_required"] is True
    assert client.get("/api/auth/me").json()["user"] is None
    assert client.get("/api/projects").status_code == 401
    assert client.post("/api/auth/login", json={"email": "none@example.com", "password": "x"}).status_code == 401

    ana = _register(client, "ana@example.com")
    bob = _register(client, "bob@example.com")
    headers_a, headers_b = _headers(ana), _headers(bob)

    me = client.get("/api/auth/me", headers=headers_a).json()
    assert me["user"]["email"] == "ana@example.com"
    assert me["auth_required"] is True

    upload_id = _upload_sources(client, headers_a)
    created = _create_project(client, headers_a, upload_id)
    project_id = created["id"]
    assert client.get(f"/api/projects/{project_id}", headers=headers_a).status_code == 200
    # Another account never sees Ana's project.
    assert client.get(f"/api/projects/{project_id}", headers=headers_b).status_code == 404
    assert client.get("/api/projects", headers=headers_b).json()["projects"] == []
    assert client.get("/api/projects", headers=headers_a).json()["projects"][0]["id"] == project_id
    # Media/download links carry the token in the query (reads only).
    assert client.get(f"/api/projects/{project_id}/plan?token={ana['token']}").status_code == 200
    assert client.get(f"/api/projects/{project_id}/plan?token=gresit").status_code == 401
    assert client.post(f"/api/projects/{project_id}/render?token={ana['token']}").status_code == 401
    # The served page has the account gate and the user chip.
    page = client.get("/")
    assert page.status_code == 200
    assert 'id="authGate"' in page.text and 'id="userChip"' in page.text
    # Data is stored under the account's own folder.
    assert (tmp_path / "data" / "cloud" / "users" / ana["user"]["id"] / "data" / "projects" / project_id).is_dir()

    # Uploads belong to the account that made them.
    stolen = client.post(
        "/api/projects/upload",
        json={"upload_id": upload_id, "settings": SETTINGS},
        headers=headers_b,
    )
    assert stolen.status_code == 404
    # Local folders are refused in cloud mode even when signed in.
    local = client.post(
        "/api/projects/local",
        json={"folder": str(tmp_path), "music": "", "settings": SETTINGS},
        headers=headers_a,
    )
    assert local.status_code == 403
    assert (
        client.get(
            "/api/folder/videos", params={"folder": str(tmp_path)}, headers=headers_a
        ).status_code
        == 403
    )

    # Logout revokes the token.
    assert client.post("/api/auth/logout", headers=headers_a).status_code == 200
    assert client.get("/api/projects", headers=headers_a).status_code == 401

    # Local mode has no accounts.
    app = studio_server.create_app(data_dir=tmp_path / "local", mode="local")
    with TestClient(app) as local:
        assert local.get("/api/health").json()["auth_required"] is False
        assert local.post("/api/auth/register", json={"email": "x@example.com", "password": "parola-lunga"}).status_code == 400
        assert local.get("/api/projects").status_code == 200


def test_cloud_render_goes_through_the_queue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = threading.Event()
    started = threading.Event()
    intervals: list[tuple[float, float]] = []
    lock = threading.Lock()

    def blocking_render(plan, out_path=None, subtitles=None, effects=None):
        begin = time.monotonic()
        if not intervals:
            started.set()
            gate.wait(60)
        with lock:
            intervals.append((begin, time.monotonic()))
        return _fake_render(plan, out_path, subtitles, effects)

    monkeypatch.setattr(studio_server, "scan_folder", _fake_scan)
    monkeypatch.setattr(studio_server, "analyze_beats", _fake_beats)
    monkeypatch.setattr(studio_server, "render_plan", blocking_render)
    monkeypatch.setattr(studio_server, "verify_video", _fake_verify)
    app = studio_server.create_app(data_dir=tmp_path / "data", mode="cloud")
    with TestClient(app) as client:
        ana = _register(client, "ana@example.com")
        bob = _register(client, "bob@example.com")
        headers_a, headers_b = _headers(ana), _headers(bob)
        ids = {}
        for owner, headers in (("ana1", headers_a), ("ana2", headers_a), ("bob1", headers_b)):
            upload_id = _upload_sources(client, headers)
            ids[owner] = _create_project(client, headers, upload_id)["id"]

        first = client.post(f"/api/projects/{ids['ana1']}/render", headers=headers_a)
        assert first.status_code == 200, first.text
        assert first.json()["status"] == "queued"
        assert first.json()["position"] == 1
        assert started.wait(60)

        second = client.post(f"/api/projects/{ids['ana2']}/render", headers=headers_a)
        third = client.post(f"/api/projects/{ids['bob1']}/render", headers=headers_b)
        assert second.json()["position"] == 2
        assert third.json()["position"] == 3

        # Queue view is per account.
        assert [job["project_id"] for job in client.get("/api/queue", headers=headers_a).json()["jobs"]] == [
            ids["ana1"],
            ids["ana2"],
        ]
        assert [job["project_id"] for job in client.get("/api/queue", headers=headers_b).json()["jobs"]] == [
            ids["bob1"]
        ]

        # A queued project is busy: replan and a second render are refused.
        replan = client.post(
            f"/api/projects/{ids['ana2']}/replan", json={"settings": SETTINGS}, headers=headers_a
        )
        assert replan.status_code == 409
        again = client.post(f"/api/projects/{ids['ana1']}/render", headers=headers_a)
        assert again.status_code == 409

        gate.set()
        state = _wait(
            client,
            f"/api/projects/{ids['bob1']}",
            headers_b,
            lambda project: project.get("status") in ("done", "error"),
            timeout=30,
        )
        assert state["status"] == "done", state
        for name, headers in (("ana1", headers_a), ("ana2", headers_a)):
            final = _wait(
                client,
                f"/api/projects/{ids[name]}",
                headers,
                lambda project: project.get("status") in ("done", "error"),
                timeout=30,
            )
            assert final["status"] == "done", final

        # Renders never overlapped (one queue slot).
        intervals.sort()
        assert len(intervals) == 3
        for (_, end), (begin, _) in itertools.pairwise(intervals):
            assert begin >= end - 1e-6
        jobs = client.get("/api/queue", headers=headers_a).json()["jobs"]
        assert all(job["status"] == "done" for job in jobs)
        if app.state.queue is not None:
            app.state.queue.stop()
