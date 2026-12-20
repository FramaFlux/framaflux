"""FramaFlux Studio — local web interface and API.

The browser UI is a static app. This module serves it and exposes a small REST
API that runs the same scan/beats/plan/render/verify pipeline as the CLI.

The API is deliberately split from the UI so the same frontend can later be
served from framaflux.ro and talk to a cloud backend (uploads, jobs, accounts)
without changing the interface.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import unicodedata
import uuid
import webbrowser
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import __version__
from ..beats import analyze_beats
from ..config import DEFAULT_CONFIG, load_config
from ..errors import FramaFluxError
from ..plan import build_plan, slugify
from ..premiere import build_fcp7_xml
from ..render import render_plan
from ..report import build_plan_report
from ..scan import VIDEO_EXTENSIONS, scan_folder, write_json
from ..verify import verify_video

AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".aiff", ".aif", ".wma"}
PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,80}$")
UPLOAD_ID_RE = PROJECT_ID_RE
MAX_UPLOAD_MB = int(os.environ.get("FRAMAFLUX_MAX_UPLOAD_MB", "4096"))
STATIC_DIR = Path(__file__).parent / "static"

STATUS_READY = "ready"
STATUS_RENDERING = "rendering"
STATUS_DONE = "done"
STATUS_ERROR = "error"


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _clean_path(value: str) -> Path:
    text = value.strip().strip('"').strip("'")
    return Path(os.path.expandvars(os.path.expanduser(text))).resolve()


def _norm_name(name: str) -> str:
    return unicodedata.normalize("NFC", name).strip().casefold()


def _audio_files(directory: Path) -> list[Path]:
    try:
        return sorted(
            p for p in directory.iterdir()
            if p.is_file() and p.suffix.casefold() in AUDIO_EXTENSIONS
        )
    except OSError:
        return []


def _match_audio(directory: Path, wanted: str) -> Path | None:
    target = _norm_name(wanted)
    for candidate in _audio_files(directory):
        if _norm_name(candidate.name) == target:
            return candidate
    return None


def _resolve_music(folder: Path, raw: str) -> Path:
    """Accept a full path, a filename relative to the clips folder, or nothing.

    An empty value (or a folder) auto-selects the single audio track in that
    folder. Filename matching is Unicode-normalized and case-insensitive so
    diacritics copied from different sources still resolve on Windows.
    """
    text = raw.strip().strip('"').strip("'")
    if text:
        raw_path = Path(os.path.expandvars(os.path.expanduser(text)))
        if raw_path.is_file():
            return raw_path.resolve()
        if not raw_path.is_absolute():
            relative = folder / raw_path
            if relative.is_file():
                return relative.resolve()
        name = raw_path.name
        if name:
            for directory in (folder, raw_path.parent):
                matched = _match_audio(directory, name)
                if matched is not None:
                    return matched.resolve()
        if raw_path.is_dir():
            return _pick_only_audio(raw_path)
        found = _audio_files(folder)
        hint = ", ".join(p.name for p in found) if found else "niciun fișier audio"
        raise HTTPException(
            status_code=400,
            detail=(
                f"Piesa audio nu există: {text}. "
                f"În folderul clipurilor am găsit: {hint}. "
                "Scrie doar numele fișierului sau lasă câmpul gol dacă folderul are o singură piesă."
            ),
        )
    return _pick_only_audio(folder)


def _pick_only_audio(directory: Path) -> Path:
    found = _audio_files(directory)
    if len(found) == 1:
        return found[0].resolve()
    if not found:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Nu am găsit nicio piesă audio în folderul {directory}. "
                "Adaugă un fișier MP3/WAV/M4A sau scrie calea completă a piesei."
            ),
        )
    names = ", ".join(p.name for p in found[:5])
    more = f" (+{len(found) - 5})" if len(found) > 5 else ""
    raise HTTPException(
        status_code=400,
        detail=(
            f"Sunt mai multe fișiere audio în folderul {directory}: {names}{more}. "
            "Scrie numele piesei alese în câmpul „Piesa audio”."
        ),
    )


def _safe_filename(name: str | None) -> str:
    base = Path(name or "file").name
    base = re.sub(r"[\x00-\x1f<>:\"/\\|?*]+", "_", base).strip(" .")
    return base or "file"


def _unique_path(folder: Path, filename: str) -> Path:
    candidate = folder / filename
    if not candidate.exists():
        return candidate
    stem, suffix = candidate.stem, candidate.suffix
    for i in range(2, 1000):
        candidate = folder / f"{stem}-{i}{suffix}"
        if not candidate.exists():
            return candidate
    raise HTTPException(status_code=409, detail="Nu pot genera un nume unic pentru fișier.")


class PlanSettings(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    target_duration: float = Field(default=60.0, gt=1, le=600)
    cut_mode: Literal["music", "fixed"] = "music"
    cut_every_beats: int = Field(default=2, ge=1, le=16)
    order: Literal["chronological", "folder"] = "chronological"
    width: int = Field(default=1920, ge=160, le=7680)
    height: int = Field(default=1080, ge=160, le=4320)
    fps: int = Field(default=30, ge=12, le=120)
    fade_out: float = Field(default=1.5, ge=0, le=10)
    loudness_lufs: float = Field(default=-14.0, ge=-40, le=-5)


class LocalProjectRequest(BaseModel):
    folder: str
    music: str = ""
    settings: PlanSettings = Field(default_factory=PlanSettings)


class UploadProjectRequest(BaseModel):
    upload_id: str
    settings: PlanSettings = Field(default_factory=PlanSettings)


class ReplanRequest(BaseModel):
    settings: PlanSettings


class ProjectStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.projects = root / "projects"
        self.uploads = root / "uploads"
        self.projects.mkdir(parents=True, exist_ok=True)
        self.uploads.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def project_dir(self, project_id: str) -> Path:
        if not PROJECT_ID_RE.fullmatch(project_id):
            raise HTTPException(status_code=404, detail="Proiectul nu există.")
        return self.projects / project_id

    def read(self, project_id: str) -> dict[str, Any]:
        path = self.project_dir(project_id) / "project.json"
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Proiectul nu există.")
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=500, detail=f"Proiect corupt: {exc}") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=500, detail="Proiect corupt.")
        return payload

    def write(self, project: dict[str, Any]) -> None:
        project["updated_at"] = _now()
        folder = self.project_dir(str(project["id"]))
        folder.mkdir(parents=True, exist_ok=True)
        write_json(folder / "project.json", project)

    def list(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for path in self.projects.glob("*/project.json"):
            try:
                project = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            plan = project.get("plan") or {}
            timeline = plan.get("timeline") or {}
            project_info = plan.get("project") or {}
            items.append(
                {
                    "id": project.get("id"),
                    "name": project_info.get("name") or project.get("id"),
                    "status": project.get("status"),
                    "created_at": project.get("created_at"),
                    "duration": timeline.get("duration"),
                    "bpm": (plan.get("diagnostics") or {}).get("bpm"),
                    "has_video": bool((project.get("result") or {}).get("output")),
                }
            )
        items.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
        return items[:30]

    def create(self, source: dict[str, Any], settings: PlanSettings) -> dict[str, Any]:
        project_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
        project = {
            "id": project_id,
            "created_at": _now(),
            "updated_at": _now(),
            "status": STATUS_READY,
            "progress": None,
            "error": None,
            "source": source,
            "settings": settings.model_dump(),
            "scan": None,
            "beats": None,
            "plan": None,
            "result": None,
        }
        self.write(project)
        return project

    def recover_stale(self) -> None:
        """A server restart cannot resume an in-flight FFmpeg job."""
        for path in self.projects.glob("*/project.json"):
            try:
                project = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if project.get("status") == STATUS_RENDERING:
                project["status"] = STATUS_ERROR
                project["error"] = "Randarea a fost întreruptă de repornirea motorului."
                project["progress"] = None
                self.write(project)


def _config_from_settings(settings: PlanSettings) -> dict[str, Any]:
    if settings.width % 2 or settings.height % 2:
        raise HTTPException(
            status_code=422,
            detail="Lățimea și înălțimea trebuie să fie numere pare pentru H.264.",
        )
    cfg = load_config()
    cfg["project"].update(
        {
            "name": settings.name,
            "width": settings.width,
            "height": settings.height,
            "fps": settings.fps,
            "aspect": "16:9" if settings.width >= settings.height else "9:16",
        }
    )
    cfg["timeline"].update(
        {
            "target_duration": settings.target_duration,
            "cut_mode": settings.cut_mode,
            "cut_every_beats": settings.cut_every_beats,
            "order": settings.order,
        }
    )
    cfg["audio"].update(
        {
            "fade_out": settings.fade_out,
            "loudness_lufs": settings.loudness_lufs,
        }
    )
    return cfg


def _build_plan_for_project(
    project: dict[str, Any], folder: Path, music: Path, settings: PlanSettings
) -> dict[str, Any]:
    cfg = _config_from_settings(settings)
    scan = scan_folder(folder)
    beat_data = analyze_beats(music)
    plan = build_plan(scan, beat_data, cfg, name=settings.name)
    project["scan"] = scan
    project["beats"] = beat_data
    project["plan"] = plan
    project["settings"] = settings.model_dump()
    project["status"] = STATUS_READY
    project["progress"] = None
    project["error"] = None
    project["result"] = None
    return project


def _public_project(project: dict[str, Any]) -> dict[str, Any]:
    """Add browser-facing URLs without exposing internal paths as the API contract."""
    view = dict(project)
    project_id = project["id"]
    result = project.get("result") or {}
    if result.get("output"):
        view["video_url"] = f"/api/projects/{project_id}/video"
        view["download_url"] = f"/api/projects/{project_id}/download"
    if result.get("report"):
        view["verify_url"] = f"/api/projects/{project_id}/verify"
    if project.get("plan"):
        view["plan_url"] = f"/api/projects/{project_id}/plan"
        view["report_url"] = f"/api/projects/{project_id}/report.md"
        view["premiere_url"] = f"/api/projects/{project_id}/premiere.xml"
    return view


def create_app(
    data_dir: str | Path | None = None,
    mode: Literal["local", "cloud"] | None = None,
) -> FastAPI:
    root = Path(data_dir or os.environ.get("FRAMAFLUX_STUDIO_DATA", "studio_data")).resolve()
    store = ProjectStore(root)
    store.recover_stale()
    studio_mode = mode or os.environ.get("FRAMAFLUX_STUDIO_MODE", "local")
    if studio_mode not in ("local", "cloud"):
        studio_mode = "local"

    app = FastAPI(
        title="FramaFlux Studio",
        version=__version__,
        description="Local-first beat-synced video editing. Black is the stage. Gold is the light.",
    )
    app.state.store = store
    app.state.mode = studio_mode

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=False,
    )

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "mode": studio_mode,
            "ffmpeg": shutil.which("ffmpeg") is not None,
            "max_upload_mb": MAX_UPLOAD_MB,
        }

    @app.get("/api/defaults")
    def defaults() -> dict[str, Any]:
        return {
            "config": DEFAULT_CONFIG,
            "mode": studio_mode,
            "max_upload_mb": MAX_UPLOAD_MB,
            "video_extensions": sorted(VIDEO_EXTENSIONS),
            "audio_extensions": sorted(AUDIO_EXTENSIONS),
            "formats": [
                {"id": "16x9-1080", "label": "16:9 · 1080p", "width": 1920, "height": 1080, "fps": 30},
                {"id": "16x9-720", "label": "16:9 · 720p", "width": 1280, "height": 720, "fps": 30},
                {"id": "9x16-1080", "label": "9:16 · 1080p", "width": 1080, "height": 1920, "fps": 30},
            ],
        }

    @app.get("/api/projects")
    def list_projects() -> dict[str, Any]:
        return {"projects": store.list()}

    @app.get("/api/projects/{project_id}")
    def get_project(project_id: str) -> dict[str, Any]:
        return _public_project(store.read(project_id))

    @app.post("/api/uploads")
    async def upload_files(
        clips: Annotated[list[UploadFile], File()],
        music: Annotated[UploadFile, File()],
    ) -> dict[str, Any]:
        upload_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
        upload_dir = store.uploads / upload_id
        clips_dir = upload_dir / "clips"
        music_dir = upload_dir / "music"
        clips_dir.mkdir(parents=True, exist_ok=True)
        music_dir.mkdir(parents=True, exist_ok=True)
        total = 0
        limit = MAX_UPLOAD_MB * 1024 * 1024
        clip_meta: list[dict[str, Any]] = []

        try:
            for item in clips:
                original = _safe_filename(item.filename)
                if Path(original).suffix.casefold() not in VIDEO_EXTENSIONS:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Fișierul {original} nu este un format video acceptat.",
                    )
                target = _unique_path(clips_dir, original)
                size = 0
                with target.open("wb") as out:
                    while chunk := await item.read(1024 * 1024):
                        total += len(chunk)
                        size += len(chunk)
                        if total > limit:
                            raise HTTPException(
                                status_code=413,
                                detail=f"Uploadul depășește limita de {MAX_UPLOAD_MB} MB.",
                            )
                        out.write(chunk)
                await item.close()
                clip_meta.append({"name": target.name, "size": size})

            original_music = _safe_filename(music.filename)
            if Path(original_music).suffix.casefold() not in AUDIO_EXTENSIONS:
                raise HTTPException(
                    status_code=400,
                    detail=f"Fișierul {original_music} nu este un format audio acceptat.",
                )
            music_target = _unique_path(music_dir, original_music)
            music_size = 0
            with music_target.open("wb") as out:
                while chunk := await music.read(1024 * 1024):
                    total += len(chunk)
                    music_size += len(chunk)
                    if total > limit:
                        raise HTTPException(
                            status_code=413,
                            detail=f"Uploadul depășește limita de {MAX_UPLOAD_MB} MB.",
                        )
                    out.write(chunk)
            await music.close()

            meta = {
                "upload_id": upload_id,
                "created_at": _now(),
                "clips": clip_meta,
                "music": {"name": music_target.name, "size": music_size},
                "total_bytes": total,
                "folder": str(clips_dir),
                "music_path": str(music_target),
            }
            write_json(upload_dir / "meta.json", meta)
            return {
                "upload_id": upload_id,
                "clip_count": len(clip_meta),
                "music": music_target.name,
                "total_bytes": total,
            }
        except Exception:
            shutil.rmtree(upload_dir, ignore_errors=True)
            raise

    def _upload_meta(upload_id: str) -> dict[str, Any]:
        if not UPLOAD_ID_RE.fullmatch(upload_id):
            raise HTTPException(status_code=404, detail="Uploadul nu există.")
        path = store.uploads / upload_id / "meta.json"
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Uploadul nu există.")
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=500, detail=f"Upload corupt: {exc}") from exc
        return meta

    @app.post("/api/projects/local")
    def create_local_project(payload: LocalProjectRequest) -> dict[str, Any]:
        if studio_mode != "local":
            raise HTTPException(
                status_code=403,
                detail="Modul cloud nu permite accesul la foldere locale.",
            )
        folder = _clean_path(payload.folder)
        if not folder.is_dir():
            raise HTTPException(status_code=400, detail=f"Folderul nu există: {folder}")
        music = _resolve_music(folder, payload.music)
        source = {
            "mode": "local",
            "folder": str(folder),
            "music": str(music),
        }
        project = store.create(source, payload.settings)
        try:
            project = _build_plan_for_project(project, folder, music, payload.settings)
        except FramaFluxError as exc:
            project["status"] = STATUS_ERROR
            project["error"] = str(exc)
            store.write(project)
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        store.write(project)
        return _public_project(project)

    @app.post("/api/projects/upload")
    def create_upload_project(payload: UploadProjectRequest) -> dict[str, Any]:
        meta = _upload_meta(payload.upload_id)
        folder = Path(meta["folder"])
        music = Path(meta["music_path"])
        source = {
            "mode": "upload",
            "upload_id": payload.upload_id,
            "folder": str(folder),
            "music": str(music),
        }
        project = store.create(source, payload.settings)
        try:
            project = _build_plan_for_project(project, folder, music, payload.settings)
        except FramaFluxError as exc:
            project["status"] = STATUS_ERROR
            project["error"] = str(exc)
            store.write(project)
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        store.write(project)
        return _public_project(project)

    @app.post("/api/projects/{project_id}/replan")
    def replan(project_id: str, payload: ReplanRequest) -> dict[str, Any]:
        project = store.read(project_id)
        if project.get("status") == STATUS_RENDERING:
            raise HTTPException(status_code=409, detail="Randarea este în curs.")
        source = project.get("source") or {}
        folder = Path(source.get("folder") or "")
        music = Path(source.get("music") or "")
        if not folder.is_dir() or not music.is_file():
            raise HTTPException(
                status_code=409,
                detail="Fișierele sursă nu mai sunt disponibile; creează un proiect nou.",
            )
        try:
            project = _build_plan_for_project(project, folder, music, payload.settings)
        except FramaFluxError as exc:
            project["status"] = STATUS_ERROR
            project["error"] = str(exc)
            store.write(project)
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        # A new plan invalidates the previous render.
        for name in ("output.mp4", "verify.json"):
            stale = store.project_dir(project_id) / name
            if stale.exists():
                stale.unlink()
        store.write(project)
        return _public_project(project)

    def _render_job(project_id: str) -> None:
        try:
            project = store.read(project_id)
            project["progress"] = "Randare video cu FFmpeg..."
            store.write(project)
            output = store.project_dir(project_id) / "output.mp4"
            result = render_plan(project["plan"], output)
            project["progress"] = "Verificare output..."
            store.write(project)
            report = verify_video(output, project["plan"])
            write_json(store.project_dir(project_id) / "verify.json", report)
            project["result"] = {
                "output": str(output),
                "elapsed_seconds": result["elapsed_seconds"],
                "size_bytes": result["size_bytes"],
                "report": report,
            }
            project["status"] = STATUS_DONE if report["ok"] else STATUS_ERROR
            project["progress"] = None
            if not report["ok"]:
                failed = [c["name"] for c in report["checks"] if not c["ok"]]
                project["error"] = "Verificarea a eșuat: " + ", ".join(failed)
        except FramaFluxError as exc:
            project = store.read(project_id)
            project["status"] = STATUS_ERROR
            project["progress"] = None
            project["error"] = str(exc)
        except Exception as exc:  # noqa: BLE001 - a background job must report, not crash silently
            project = store.read(project_id)
            project["status"] = STATUS_ERROR
            project["progress"] = None
            project["error"] = f"Eroare neașteptată: {exc}"
        finally:
            try:
                store.write(project)
            except Exception:  # noqa: BLE001, S110 - never let bookkeeping kill the job thread
                pass

    @app.post("/api/projects/{project_id}/render")
    def render(project_id: str) -> dict[str, Any]:
        project = store.read(project_id)
        if not project.get("plan"):
            raise HTTPException(status_code=409, detail="Planul nu este încă generat.")
        if project.get("status") == STATUS_RENDERING:
            raise HTTPException(status_code=409, detail="Randarea este deja în curs.")
        project["status"] = STATUS_RENDERING
        project["progress"] = "Pornire FFmpeg..."
        project["error"] = None
        project["result"] = None
        store.write(project)
        thread = threading.Thread(target=_render_job, args=(project_id,), daemon=True)
        thread.start()
        return {"id": project_id, "status": STATUS_RENDERING}

    def _rendered_output(project: dict[str, Any]) -> Path:
        if project.get("status") == STATUS_RENDERING:
            raise HTTPException(
                status_code=409,
                detail="Randarea este în curs. Descarcă videoclipul după ce verificarea se încheie.",
            )
        result = project.get("result") or {}
        output = Path(result.get("output") or "")
        if not output.is_file():
            raise HTTPException(status_code=404, detail="Videoul nu este disponibil.")
        return output

    @app.get("/api/projects/{project_id}/video")
    def video(project_id: str) -> FileResponse:
        output = _rendered_output(store.read(project_id))
        return FileResponse(output, media_type="video/mp4")

    @app.get("/api/projects/{project_id}/download")
    def download(project_id: str) -> FileResponse:
        project = store.read(project_id)
        output = _rendered_output(project)
        plan = project.get("plan") or {}
        name = slugify((plan.get("project") or {}).get("name")) + ".mp4"
        return FileResponse(output, media_type="video/mp4", filename=name)

    @app.get("/api/projects/{project_id}/report.md")
    def plan_report(project_id: str) -> Response:
        project = store.read(project_id)
        plan = project.get("plan")
        if not plan:
            raise HTTPException(status_code=409, detail="Planul nu este încă generat.")
        try:
            text = build_plan_report(plan)
        except FramaFluxError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        name = slugify((plan.get("project") or {}).get("name")) + "_raport.md"
        return Response(
            content=text,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    @app.get("/api/projects/{project_id}/premiere.xml")
    def premiere_xml(project_id: str) -> Response:
        project = store.read(project_id)
        plan = project.get("plan")
        if not plan:
            raise HTTPException(status_code=409, detail="Planul nu este încă generat.")
        try:
            xml_text = build_fcp7_xml(plan)
        except FramaFluxError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        name = slugify((plan.get("project") or {}).get("name")) + ".xml"
        return Response(
            content=xml_text,
            media_type="application/xml; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    @app.get("/api/projects/{project_id}/verify")
    def verification(project_id: str) -> dict[str, Any]:
        project = store.read(project_id)
        result = project.get("result") or {}
        if result.get("report"):
            return result["report"]
        path = store.project_dir(project_id) / "verify.json"
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
        raise HTTPException(status_code=404, detail="Raportul nu este disponibil.")

    @app.get("/api/projects/{project_id}/plan")
    def plan_file(project_id: str) -> dict[str, Any]:
        project = store.read(project_id)
        plan = project.get("plan")
        if not plan:
            raise HTTPException(status_code=404, detail="Planul nu este disponibil.")
        return plan

    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="studio-ui")
    return app


def run_studio(
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = True,
    data_dir: str | None = None,
    mode: Literal["local", "cloud"] = "local",
) -> int:
    """Start the local Studio server and optionally open the browser."""
    try:
        import uvicorn
    except ImportError as exc:  # pragma: no cover - depends on optional extra
        raise FramaFluxError(
            'Interfața web necesită pachetele studio. Rulează: pip install -e ".[studio]"'
        ) from exc

    app = create_app(data_dir=data_dir, mode=mode)
    url_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    url = f"http://{url_host}:{port}/"
    if open_browser and host not in ("0.0.0.0", "::"):
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    print(f"FramaFlux Studio: {url}")
    print("Oprește cu Ctrl+C.")
    try:
        uvicorn.run(app, host=host, port=port, log_level="info")
    except KeyboardInterrupt:  # pragma: no cover
        pass
    return 0
