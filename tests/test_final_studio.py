"""Studio API tests for the final-video (no timeline) subtitle workflow.

Whisper, ffprobe and FFmpeg are replaced by deterministic fakes; the tests
drive the real FastAPI routes, background threads and on-disk project state.
"""

from __future__ import annotations

import io
import json
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from framaflux.studio import server as studio_server
from framaflux.subtitles import normalize_style

CADENCE_WORDS = [
    {"start": 0.4, "end": 0.9, "text": "Salut"},
    {"start": 1.0, "end": 1.5, "text": "copii"},
]


def _fake_probe(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    return {
        "duration": 6.0,
        "width": 1280,
        "height": 720,
        "fps": 30.0,
        "has_audio": True,
        "size_bytes": p.stat().st_size if p.is_file() else 1,
    }


def _write_lines(base: Path, text: str) -> dict[str, str]:
    base.parent.mkdir(parents=True, exist_ok=True)
    paths = {}
    for suffix, content in (
        (".txt", (text + "\n") if text else ""),
        (".ass", "[Script Info]\nScriptType: v4.00+\n"),
        (".srt", "1\n00:00:00,400 --> 00:00:01,500\n" + text + "\n"),
        (".json", json.dumps({"text": text, "ok": True})),
    ):
        path = Path(f"{base}{suffix}")
        path.write_text(content, encoding="utf-8")
        paths[suffix.lstrip(".")] = str(path)
    return paths


def _wait_for(
    client: TestClient, url: str, predicate: Any, *, timeout: float = 8.0
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        response = client.get(url)
        assert response.status_code == 200, response.text
        last = response.json()
        if predicate(last):
            return last
        time.sleep(0.02)
    raise AssertionError(f"Timed out waiting for {url}: {last}")


@pytest.fixture
def final_studio(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    calls: dict[str, list[dict[str, Any]]] = {"transcribe": [], "subtitles": [], "render": []}

    def fake_build_transcription(media: str | Path, **kwargs: Any) -> dict[str, Any]:
        out = Path(kwargs["out"])
        text = "Salut copii"
        paths = _write_lines(out, text)
        calls["transcribe"].append(
            {
                "media": str(media),
                "model": kwargs.get("model"),
                "language": kwargs.get("language"),
                "vad": kwargs.get("vad"),
                "out": str(out),
            }
        )
        cues = [
            {
                "start": 0.4,
                "end": 1.6,
                "text": text,
                "words": [dict(word) for word in CADENCE_WORDS],
            }
        ]
        return {
            "paths": paths,
            "style": normalize_style(kwargs.get("style")),
            "cues": cues,
            "stats": {
                "cues": 1,
                "words": 2,
                "model": kwargs.get("model"),
                "language": "ro",
                "requested_language": kwargs.get("language"),
                "device": "cpu",
                "compute_type": "int8",
                "vad": kwargs.get("vad"),
                "recognized_words": 2,
                "duration": 6.0,
            },
            "warnings": [],
            "text": text,
            "words": [dict(word) for word in CADENCE_WORDS],
            "media": {"file": Path(media).name, "duration": 6.0, "width": 1280, "height": 720},
        }

    def fake_build_final_subtitles(video: str | Path, **kwargs: Any) -> dict[str, Any]:
        out = Path(kwargs["out"])
        style = normalize_style(kwargs.get("style"))
        script = str(kwargs.get("text") or "").strip()
        effective = script or "Salut copii"
        tokens = effective.replace("!", "").replace(",", "").split()
        words = [
            {
                "start": round(0.3 + index * 0.3, 3),
                "end": round(0.5 + index * 0.3, 3),
                "text": token,
            }
            for index, token in enumerate(tokens[:4])
        ]
        cues = [{"start": words[0]["start"], "end": words[-1]["end"], "text": effective, "words": words}]
        paths = _write_lines(out, effective)
        alignment = (
            {"script_tokens": len(tokens), "asr_words": 2, "matched": len(tokens), "interpolated": 0}
            if script
            else None
        )
        calls["subtitles"].append(
            {
                "video": str(video),
                "text": script,
                "model": kwargs.get("model"),
                "language": kwargs.get("language"),
                "vad": kwargs.get("vad"),
                "name": kwargs.get("name"),
                "allow_missing_diacritics": kwargs.get("allow_missing_diacritics"),
                "style": style,
                "out": str(out),
            }
        )
        return {
            "paths": paths,
            "base": str(out),
            "style": style,
            "cues": cues,
            "stats": {
                "source": "final+text" if script else "final",
                "model": kwargs.get("model"),
                "language": "ro",
                "requested_language": kwargs.get("language"),
                "device": "cpu",
                "compute_type": "int8",
                "vad": kwargs.get("vad"),
                "cues": 1,
                "words": len(words),
                "recognized_words": 2,
                "duration": 6.0,
                "aligned": alignment,
                "script_tokens": len(tokens) if script else None,
                "font": style["font"],
                "diacritics_checked": True,
            },
            "warnings": [],
            "alignment": alignment,
            "text": effective,
            "video": {"file": Path(video).name, "duration": 6.0, "width": 1280, "height": 720, "fps": 30},
        }

    def fake_render_final(
        video: str | Path, subtitles: str | Path, out_path: str | Path | None = None, **kwargs: Any
    ) -> dict[str, Any]:
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 2048)
        calls["render"].append(
            {
                "video": str(video),
                "subtitles": str(subtitles),
                "out": str(out),
                "crf": kwargs.get("crf"),
                "preset": kwargs.get("preset"),
            }
        )
        return {
            "output": str(out.resolve()),
            "elapsed_seconds": 0.12,
            "size_bytes": out.stat().st_size,
            "crf": kwargs.get("crf"),
            "preset": kwargs.get("preset"),
        }

    monkeypatch.setattr(studio_server, "probe_clip", _fake_probe)
    monkeypatch.setattr(studio_server, "build_transcription", fake_build_transcription)
    monkeypatch.setattr(studio_server, "build_final_subtitles", fake_build_final_subtitles)
    monkeypatch.setattr(studio_server, "render_final_video", fake_render_final)
    app = studio_server.create_app(data_dir=tmp_path / "data", mode="local")
    with TestClient(app) as client:
        yield client, tmp_path, calls


def test_defaults_expose_final_models_and_languages(final_studio) -> None:
    client, _, _ = final_studio
    health = client.get("/api/health").json()
    assert health["status"] == "ok" and "faster_whisper" in health
    payload = client.get("/api/defaults").json()
    final = payload["final"]
    assert final["default_model"] == "medium"
    assert "medium" in final["models"] and "small" in final["models"]
    assert final["default_language"] == "ro"
    codes = [item["code"] for item in final["languages"]]
    for code in ("ro", "en", "fr", "de", "es"):
        assert code in codes
    assert client.get("/api/final/projects").json() == {"projects": []}


def test_final_local_project_flow_matches_naming_and_guards(
    final_studio, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, tmp_path, calls = final_studio
    source = tmp_path / "colindatori-sc-96BT.mp4"
    source.write_bytes(b"source-video-bytes")
    script = "Salut, copii! Azi cântăm colindul vesel."

    created = client.post("/api/final/projects", json={"video": str(source)})
    assert created.status_code == 200, created.text
    project = created.json()
    project_id = project["id"]
    assert project["kind"] == "final" and project["source_mode"] == "local"
    assert project["name"] == "colindatori-sc-96 final"
    assert project["outputs"] == {
        "label": "colindatori-sc-96 final",
        "stem": "colindatori-sc-96 final_subtitrari",
        "video": "colindatori-sc-96 final_subtitrari.mp4",
        "ass": "colindatori-sc-96 final_subtitrari.ass",
        "srt": "colindatori-sc-96 final_subtitrari.srt",
        "json": "colindatori-sc-96 final_subtitrari.json",
        "draft_txt": "colindatori-sc-96BT_transcriere.txt",
        "draft_stem": "colindatori-sc-96BT_transcriere",
    }
    assert project["video"]["file"] == "colindatori-sc-96BT.mp4"
    assert project["video"]["duration"] == 6.0 and project["video"]["has_audio"] is True
    assert project["source_url"].endswith("/source")
    assert "video_url" not in project and "draft" not in project
    assert source.read_bytes() == b"source-video-bytes"

    listed = client.get("/api/final/projects").json()["projects"]
    assert listed[0]["id"] == project_id and listed[0]["kind"] == "final"
    assert listed[0]["name"] == "colindatori-sc-96 final"

    # Text + name round trip (editable draft returned by the user).
    patched = client.patch(f"/api/final/projects/{project_id}", json={"text": script, "name": "colindatori-sc-96 final"})
    assert patched.status_code == 200, patched.text
    assert patched.json()["text"] == script and patched.json()["text_source"] == "manual"
    assert client.get(f"/api/final/projects/{project_id}/text.txt").text == script + "\n"

    # Cannot render before subtitles exist; draft/video downloads are not ready.
    early = client.post(f"/api/final/projects/{project_id}/render", json={})
    assert early.status_code == 409 and "subtitrările" in early.json()["detail"]
    assert client.get(f"/api/final/projects/{project_id}/draft.txt").status_code == 404
    assert client.get(f"/api/final/projects/{project_id}/video").status_code == 404
    assert client.get(f"/api/final/projects/{project_id}/subtitles.ass").status_code == 404

    # Generate subtitles using the attached corrected text and a custom style.
    started = client.post(
        f"/api/final/projects/{project_id}/subtitles",
        json={
            "text": script,
            "model": "small",
            "language": "ro",
            "vad": True,
            "style": {
                "font": "Arial",
                "color": "#FFEEDD",
                "highlight": "#FF00AA",
                "highlight_mode": "sweep",
                "font_size": 54,
            },
        },
    )
    assert started.status_code == 200, started.text
    assert started.json()["subtitles"]["status"] == "running"
    done = _wait_for(
        client,
        f"/api/final/projects/{project_id}",
        lambda p: p["subtitles"]["status"] == "done",
    )
    subs = done["subtitles"]
    assert subs["style"]["highlight"] == "#FF00AA" and subs["style"]["highlight_mode"] == "sweep"
    assert subs["style"]["font"] == "Arial" and subs["style"]["font_size"] == 54
    assert subs["stats"]["source"] == "final+text" and subs["stats"]["model"] == "small"
    assert subs["alignment"] == {"script_tokens": 6, "asr_words": 2, "matched": 6, "interpolated": 0}
    assert subs["stale"] is False and subs["cues_total"] == 1
    for key in ("ass_url", "srt_url", "json_url"):
        assert key in subs and subs[key].startswith(f"/api/final/projects/{project_id}/")
    call = calls["subtitles"][-1]
    assert call["text"] == script and call["name"] == "colindatori-sc-96 final"
    assert call["style"]["highlight"] == "#FF00AA" and call["model"] == "small"
    assert call["video"] == str(source)

    ass = client.get(subs["ass_url"])
    assert ass.status_code == 200 and "[Script Info]" in ass.text
    assert "colindatori-sc-96 final_subtitrari.ass" in ass.headers["content-disposition"]
    srt = client.get(subs["srt_url"])
    assert srt.status_code == 200 and "colindatori-sc-96 final_subtitrari.srt" in srt.headers["content-disposition"]
    assert client.get(subs["json_url"]).json()["text"] == script

    # Premiere timeline of the final video, one marker per caption.
    premiere = client.get(f"/api/final/projects/{project_id}/premiere.xml")
    assert premiere.status_code == 200
    assert premiere.headers["content-type"].startswith("application/xml")
    assert b"<xmeml" in premiere.content
    assert b"<marker>" in premiere.content
    assert "colindatori-sc-96-final.xml" in premiere.headers["content-disposition"]

    # One-click Premiere package: XML + editable captions + the MP4.
    package = client.get(f"/api/final/projects/{project_id}/premiere.zip")
    assert package.status_code == 200
    assert package.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(package.content)) as archive:
        names = archive.namelist()
        assert "colindatori-sc-96 final.xml" in names
        assert "colindatori-sc-96 final_subtitrare.srt" in names
        assert "colindatori-sc-96 final_subtitrare.ass" in names
        assert "CITESTE.txt" in names
        assert any(name.endswith(".mp4") for name in names)
        assert b"<xmeml" in archive.read("colindatori-sc-96 final.xml")

    # Transparent subtitle layer (V2) and the XML that mounts it there.
    def fake_overlay(ass_path: Path, target: str | Path, **kwargs):
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"overlay-bytes")
        return target

    monkeypatch.setattr(studio_server, "build_subtitle_overlay", fake_overlay)
    overlay = client.get(f"/api/final/projects/{project_id}/overlay.mov")
    assert overlay.status_code == 200
    assert overlay.content == b"overlay-bytes"
    assert overlay.headers["content-type"].startswith("video/quicktime")
    overlay_xml = client.get(f"/api/final/projects/{project_id}/premiere-overlay.xml")
    assert overlay_xml.status_code == 200
    overlay_root = ET.fromstring(overlay_xml.content)
    overlay_tracks = overlay_root.findall("sequence/media/video/track")
    assert len(overlay_tracks) == 2
    assert overlay_tracks[1].find("clipitem").findtext("alphatype") == "straight"

    # Frame preview: one source frame with the current ASS burned, no full render.
    class _PreviewProc:
        returncode = 0
        stdout = b"\x89PNG\r\n\x1a\nfake"
        stderr = b""

    def fake_preview_run(cmd, **kwargs):
        vf = cmd[cmd.index("-vf") + 1]
        assert vf.startswith("ass=") and "subtitrari.ass" in vf
        assert float(cmd[cmd.index("-ss") + 1]) == pytest.approx(1.0)
        return _PreviewProc()

    # Scoped: later requests (package, export) run real ffprobe subprocesses.
    with monkeypatch.context() as preview_patch:
        preview_patch.setattr(studio_server.subprocess, "run", fake_preview_run)
        preview = client.get(f"/api/final/projects/{project_id}/preview.png?t=1.0")
    assert preview.status_code == 200
    assert preview.headers["content-type"].startswith("image/png")
    assert preview.content.startswith(b"\x89PNG")

    # Changing the text makes the generated subtitles stale; burning is refused until regenerated.
    edited = client.patch(f"/api/final/projects/{project_id}", json={"text": script + "\nÎncă un vers."})
    assert edited.status_code == 200
    assert edited.json()["subtitles"]["stale"] is True
    stale_render = client.post(f"/api/final/projects/{project_id}/render", json={})
    assert stale_render.status_code == 409 and "regenerează" in stale_render.json()["detail"]

    # Regenerate without sending text: the saved project text is used.
    regen = client.post(
        f"/api/final/projects/{project_id}/subtitles",
        json={"model": "small", "language": "ro", "style": {"font": "Arial", "highlight": "#FFD24A"}},
    )
    assert regen.status_code == 200, regen.text
    done = _wait_for(
        client,
        f"/api/final/projects/{project_id}",
        lambda p: p["subtitles"]["status"] == "done" and p["subtitles"]["stale"] is False,
    )
    assert calls["subtitles"][-1]["text"] == script + "\nÎncă un vers."
    assert calls["render"] == []

    # Burn into a separate MP4; the source stays intact.
    render_start = client.post(f"/api/final/projects/{project_id}/render", json={"crf": 20, "preset": "ultrafast"})
    assert render_start.status_code == 200, render_start.text
    assert render_start.json()["status"] == "rendering"
    rendered = _wait_for(
        client,
        f"/api/final/projects/{project_id}",
        lambda p: p["render"]["status"] == "done" and p["status"] == "done",
    )
    result = rendered["render"]["result"]
    assert result["output"].endswith("final_subtitrari.mp4")
    assert Path(result["output"]).parent == studio_server.FinalStore(tmp_path / "data").project_dir(project_id)
    assert result["crf"] == 20 and result["preset"] == "ultrafast" and result["duration"] == 6.0
    assert calls["render"][-1]["video"] == str(source)
    assert calls["render"][-1]["subtitles"] == str(Path(result["output"]).with_name("subtitrari.ass"))
    video = client.get(rendered["video_url"])
    assert video.status_code == 200 and video.content.startswith(b"\x00\x00\x00\x18ftypmp42")
    download = client.get(rendered["download_url"])
    assert download.status_code == 200
    assert "colindatori-sc-96 final_subtitrari.mp4" in unquote(
        download.headers["content-disposition"]
    )
    assert source.read_bytes() == b"source-video-bytes"

    # Manual corrections: text and timing are editable without retranscribing,
    # and the old MP4 becomes stale (hidden and refused) until re-burned.
    corrected = client.patch(
        f"/api/final/projects/{project_id}/subtitles",
        json={"cues": [{"start": 0.5, "end": 2.0, "text": "Salut, copii corectat!"}]},
    )
    assert corrected.status_code == 200, corrected.text
    corrected_body = corrected.json()
    assert corrected_body["subtitles"]["stats"]["edited"] is True
    assert corrected_body["subtitles"]["cues"][0]["text"] == "Salut, copii corectat!"
    assert corrected_body["subtitles"]["cues"][0]["words"]
    assert corrected_body["subtitles"]["stale"] is False
    assert corrected_body["render"]["stale"] is True
    assert "video_url" not in corrected_body and "download_url" not in corrected_body
    assert client.get(f"/api/final/projects/{project_id}/video").status_code == 409
    corrected_ass = client.get(f"/api/final/projects/{project_id}/subtitles.ass").text
    # The ASS carries karaoke tags between words; the corrected text is inside.
    for word in ("Salut,", "copii", "corectat!"):
        assert word in corrected_ass

    # Restyle the saved captions without retranscribing or losing corrections.
    restyled = client.patch(
        f"/api/final/projects/{project_id}/subtitles",
        json={
            "cues": [{"start": 0.5, "end": 2.0, "text": "Salut, copii corectat!"}],
            "style": {
                "font": "Arial",
                "font_size": 48,
                "color": "#0000FF",
                "highlight": "#00AAFF",
                "uppercase": True,
                "position_y": 0.3,
            },
        },
    )
    assert restyled.status_code == 200, restyled.text
    restyled_body = restyled.json()
    assert restyled_body["subtitles"]["style"]["color"] == "#0000FF"
    assert restyled_body["subtitles"]["style"]["uppercase"] is True
    assert [cue["text"] for cue in restyled_body["subtitles"]["cues"]] == [
        "Salut, copii corectat!"
    ]
    restyled_ass = client.get(f"/api/final/projects/{project_id}/subtitles.ass").text
    style_line = next(line for line in restyled_ass.splitlines() if line.startswith("Style:"))
    fields = style_line.split(",")
    assert fields[3] == "&H00FFAA00"  # Primary = highlight #00AAFF (ASS is BGR)
    assert fields[4] == "&H00FF0000"  # Secondary = base #0000FF
    assert fields[18] == "2"
    assert int(fields[21]) == round(720 * 0.7 - 48 * 0.55)
    for word in ("SALUT,", "COPII", "CORECTAT!"):
        assert word in restyled_ass

    # Regrouping splits at sentence ends while keeping the word timings.
    two_sentences = client.patch(
        f"/api/final/projects/{project_id}/subtitles",
        json={"cues": [{"start": 0.5, "end": 2.5, "text": "Salut. Copii."}]},
    )
    assert two_sentences.status_code == 200
    regrouped = client.post(f"/api/final/projects/{project_id}/subtitles/regroup")
    assert regrouped.status_code == 200, regrouped.text
    assert [cue["text"] for cue in regrouped.json()["subtitles"]["cues"]] == [
        "Salut.",
        "Copii.",
    ]

    reversed_times = client.patch(
        f"/api/final/projects/{project_id}/subtitles",
        json={"cues": [{"start": 3.0, "end": 1.0, "text": "invers"}]},
    )
    assert reversed_times.status_code == 422
    assert "după început" in reversed_times.json()["detail"]
    assert (
        client.patch(f"/api/final/projects/{project_id}/subtitles", json={"cues": []}).status_code
        == 422
    )

    # Re-burning picks up the corrected ASS and clears the stale flag.
    reburn = client.post(
        f"/api/final/projects/{project_id}/render", json={"crf": 20, "preset": "ultrafast"}
    )
    assert reburn.status_code == 200, reburn.text
    reburned = _wait_for(
        client,
        f"/api/final/projects/{project_id}",
        lambda p: p["render"]["status"] == "done" and p["render"].get("stale") is False,
    )
    assert reburned["video_url"].endswith("/video")

    # After burning, the package also carries a timeline of the subtitled film.
    package_after = client.get(f"/api/final/projects/{project_id}/premiere.zip")
    with zipfile.ZipFile(io.BytesIO(package_after.content)) as archive:
        names = archive.namelist()
        assert "colindatori-sc-96 final_subtitrari.xml" in names
        burned_xml = archive.read("colindatori-sc-96 final_subtitrari.xml")
        assert b"<xmeml" in burned_xml and b"final_subtitrari.mp4" in burned_xml

    # Renaming after render changes only the derived output names.
    renamed = client.patch(f"/api/final/projects/{project_id}", json={"name": "colindatori-sc-96 final 2"})
    assert renamed.status_code == 200
    body = renamed.json()
    assert body["outputs"]["video"] == "colindatori-sc-96 final 2_subtitrari.mp4"
    assert body["outputs"]["ass"] == "colindatori-sc-96 final 2_subtitrari.ass"
    redownload = client.get(body["download_url"])
    assert "colindatori-sc-96 final 2_subtitrari.mp4" in unquote(
        redownload.headers["content-disposition"]
    )
    assert source.read_bytes() == b"source-video-bytes"

    # Unknown ids are 404.
    assert client.get("/api/final/projects/nu-există").status_code == 404
    assert client.get("/api/final/projects/bad%20id%21").status_code == 404


def test_final_draft_transcription_upload_and_text_preservation(final_studio) -> None:
    client, tmp_path, calls = final_studio

    # Upload goes into the Studio data folder, never touching an original path.
    uploaded = client.post(
        "/api/final/uploads",
        files={"file": ("colindatori-sc-96BT.mp4", b"uploaded-video-bytes", "video/mp4")},
    )
    assert uploaded.status_code == 200, uploaded.text
    upload = uploaded.json()
    assert upload["filename"] == "colindatori-sc-96BT.mp4" and upload["size_bytes"] == 20
    created = client.post("/api/final/projects", json={"upload_id": upload["upload_id"]})
    assert created.status_code == 200, created.text
    project = created.json()
    project_id = project["id"]
    assert project["source_mode"] == "upload"
    assert project["name"] == "colindatori-sc-96 final"
    stored = Path(project["video"]["path"])
    assert stored.is_file() and stored.read_bytes() == b"uploaded-video-bytes"
    assert (tmp_path / "data" / "final" / "uploads").resolve() in stored.resolve().parents
    assert client.get(project["source_url"]).content == b"uploaded-video-bytes"

    # Generate the initial draft text locally.
    started = client.post(
        f"/api/final/projects/{project_id}/transcribe",
        json={"model": "small", "language": "ro", "vad": True, "device": "auto"},
    )
    assert started.status_code == 200, started.text
    drafted = _wait_for(
        client,
        f"/api/final/projects/{project_id}",
        lambda p: p["transcript"]["status"] == "done",
    )
    assert drafted["text"] == "Salut copii" and drafted["text_source"] == "draft"
    transcript = drafted["transcript"]
    assert transcript["stats"]["cues"] == 1 and transcript["stats"]["model"] == "small"
    assert transcript["cues_total"] == 1 and "Salut" in transcript["cues"][0]["text"]
    for key in ("txt_url", "srt_url", "ass_url", "json_url"):
        assert key in transcript
    assert calls["transcribe"][-1]["model"] == "small" and calls["transcribe"][-1]["language"] == "ro"
    assert client.get(transcript["txt_url"]).text.replace("\r\n", "\n") == "Salut copii\n"
    srt = client.get(transcript["srt_url"])
    assert srt.status_code == 200 and "colindatori-sc-96BT_transcriere.srt" in srt.headers["content-disposition"]
    assert "00:00:00,400 --> 00:00:01,500" in srt.text
    assert client.get(transcript["ass_url"]).text.startswith("[Script Info]")
    assert client.get(transcript["json_url"]).json() == {"text": "Salut copii", "ok": True}

    # A corrected text typed by the user is never overwritten by a new draft.
    manual = "Salut, copii! Text corectat de om."
    assert client.patch(f"/api/final/projects/{project_id}", json={"text": manual}).status_code == 200
    again = client.post(
        f"/api/final/projects/{project_id}/transcribe",
        json={"model": "base", "language": "auto", "vad": False},
    )
    assert again.status_code == 200, again.text
    twice = _wait_for(
        client,
        f"/api/final/projects/{project_id}",
        lambda p: p["transcript"]["status"] == "done" and p["transcript"]["stats"]["model"] == "base",
    )
    assert twice["text"] == manual
    assert any("nu a suprascris" in warning for warning in twice["transcript"]["warnings"])
    assert calls["transcribe"][-1]["language"] == "auto"
    assert calls["transcribe"][-1]["vad"] is False

    # Subtitles fall back to direct local transcription when no text is attached.
    blank = client.patch(f"/api/final/projects/{project_id}", json={"text": ""})
    assert blank.json()["text"] == "" and blank.json()["text_source"] == "none"
    started_subs = client.post(
        f"/api/final/projects/{project_id}/subtitles",
        json={"text": "", "model": "base", "language": "auto", "style": {"font": "Arial"}},
    )
    assert started_subs.status_code == 200, started_subs.text
    direct = _wait_for(
        client,
        f"/api/final/projects/{project_id}",
        lambda p: p["subtitles"]["status"] == "done",
    )
    assert calls["subtitles"][-1]["text"] == ""
    assert direct["subtitles"]["stats"]["source"] == "final"
    assert direct["subtitles"]["alignment"] is None

    # Validation errors.
    bad_upload = client.post(
        "/api/final/uploads", files={"file": ("note.txt", b"nu e video", "text/plain")}
    )
    assert bad_upload.status_code == 400
    assert client.post("/api/final/projects", json={}).status_code == 400
    assert client.post("/api/final/projects", json={"video": str(tmp_path / "lipsă.mp4")}).status_code == 400
    not_video = tmp_path / "nota.txt"
    not_video.write_text("x", encoding="utf-8")
    assert client.post("/api/final/projects", json={"video": str(not_video)}).status_code == 400
    assert client.post("/api/final/projects", json={"upload_id": "20260101-000000-abcd"}).status_code == 404
    bad_lang = client.post(
        f"/api/final/projects/{project_id}/subtitles", json={"language": "xx", "style": {"font": "Arial"}}
    )
    assert bad_lang.status_code == 422
    bad_style = client.post(
        f"/api/final/projects/{project_id}/subtitles", json={"style": {"highlight": "roz"}}
    )
    assert bad_style.status_code == 422


def test_final_busy_guard_and_stale_job_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = threading.Event()
    entered = threading.Event()

    def blocking_transcription(media: str | Path, **kwargs: Any) -> dict[str, Any]:
        entered.set()
        gate.wait(timeout=5)
        paths = _write_lines(Path(kwargs["out"]), "Salut")
        return {
            "paths": paths,
            "style": normalize_style(kwargs.get("style")),
            "cues": [{"start": 0.3, "end": 0.9, "text": "Salut", "words": [{"start": 0.3, "end": 0.9, "text": "Salut"}]}],
            "stats": {"cues": 1, "words": 1, "model": kwargs.get("model"), "language": "ro", "device": "cpu", "compute_type": "int8"},
            "warnings": [],
            "text": "Salut",
            "words": [{"start": 0.3, "end": 0.9, "text": "Salut"}],
            "media": {"file": Path(media).name, "duration": 6.0, "width": 1280, "height": 720},
        }

    monkeypatch.setattr(studio_server, "probe_clip", _fake_probe)
    monkeypatch.setattr(studio_server, "build_transcription", blocking_transcription)
    app = studio_server.create_app(data_dir=tmp_path / "data", mode="local")
    with TestClient(app) as client:
        source = tmp_path / "final.mp4"
        source.write_bytes(b"video")
        project = client.post("/api/final/projects", json={"video": str(source)}).json()
        project_id = project["id"]
        first = client.post(f"/api/final/projects/{project_id}/transcribe", json={"model": "small"})
        assert first.status_code == 200 and first.json()["transcript"]["status"] == "running"
        assert entered.wait(timeout=3), "transcription job did not start"

        # While the job runs, all conflicting actions are refused with 409.
        second = client.post(f"/api/final/projects/{project_id}/transcribe", json={"model": "small"})
        assert second.status_code == 409 and "în curs" in second.json()["detail"]
        subs = client.post(f"/api/final/projects/{project_id}/subtitles", json={"style": {"font": "Arial"}})
        assert subs.status_code == 409 and "în curs" in subs.json()["detail"]
        patch = client.patch(f"/api/final/projects/{project_id}", json={"text": "altceva"})
        assert patch.status_code == 409 and "în curs" in patch.json()["detail"]

        gate.set()
        done = _wait_for(
            client, f"/api/final/projects/{project_id}", lambda p: p["transcript"]["status"] == "done"
        )
        assert done["text"] == "Salut"

    # Simulate a server crash mid-job: the next boot surfaces the error instead of hanging forever.
    stale_dir = tmp_path / "stale"
    project_dir = stale_dir / "final" / "projects" / project_id
    project_dir.mkdir(parents=True)
    stale_project = dict(done)
    stale_project["status"] = "transcribing"
    stale_project["transcript"] = {**done["transcript"], "status": "running", "progress": "Transcriu..."}
    stale_project["subtitles"] = {"status": "running", "progress": "Aliniez..."}
    stale_project["render"] = {"status": "running", "progress": "Ard...", "result": None}
    (project_dir / "final.json").write_text(json.dumps(stale_project), encoding="utf-8")

    app2 = studio_server.create_app(data_dir=stale_dir, mode="local")
    with TestClient(app2) as client2:
        recovered = client2.get(f"/api/final/projects/{project_id}").json()
        assert recovered["status"] == "error"
        for key, label in (("transcript", "Transcrierea"), ("subtitles", "Generarea subtitrărilor"), ("render", "Randarea finală")):
            assert recovered[key]["status"] == "error"
            assert label in recovered[key]["error"]
            assert "întreruptă" in recovered[key]["error"]
            assert recovered[key]["progress"] is None
        # The error is visible but the stored text/draft stay usable.
        assert recovered["text"] == "Salut"


def test_final_project_can_be_deleted(final_studio) -> None:
    client, tmp_path, _ = final_studio
    source = tmp_path / "final.mp4"
    source.write_bytes(b"source-video-bytes")
    created = client.post("/api/final/projects", json={"video": str(source)})
    assert created.status_code == 200, created.text
    project_id = created.json()["id"]
    project_dir = studio_server.FinalStore(tmp_path / "data").project_dir(project_id)
    assert project_dir.is_dir()

    state_path = project_dir / "final.json"
    project = json.loads(state_path.read_text(encoding="utf-8"))
    project["render"] = {"status": "running", "result": None}
    state_path.write_text(json.dumps(project), encoding="utf-8")
    assert client.delete(f"/api/final/projects/{project_id}").status_code == 409

    project["render"] = {"status": "done", "result": {"output": "x.mp4"}}
    state_path.write_text(json.dumps(project), encoding="utf-8")
    response = client.delete(f"/api/final/projects/{project_id}")
    assert response.status_code == 200
    assert response.json() == {"deleted": project_id}
    assert not project_dir.exists()
    assert client.get(f"/api/final/projects/{project_id}").status_code == 404
    assert source.read_bytes() == b"source-video-bytes"


def test_final_projects_can_be_pinned(final_studio) -> None:
    client, tmp_path, _ = final_studio
    source = tmp_path / "final.mp4"
    source.write_bytes(b"x")
    created = client.post("/api/final/projects", json={"video": str(source)})
    assert created.status_code == 200, created.text
    project_id = created.json()["id"]
    pinned = client.put(f"/api/final/projects/{project_id}/pin", json={"pinned": True})
    assert pinned.status_code == 200
    assert pinned.json() == {"id": project_id, "pinned": True}
    listed = client.get("/api/final/projects").json()["projects"]
    assert listed[0]["id"] == project_id and listed[0]["pinned"] is True
    client.put(f"/api/final/projects/{project_id}/pin", json={"pinned": False})
    assert client.get("/api/final/projects").json()["projects"][0]["pinned"] is False
