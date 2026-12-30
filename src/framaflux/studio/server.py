"""FramaFlux Studio — local web interface and API.

The browser UI is a static app. This module serves it and exposes a small REST
API that runs the same scan/beats/plan/render/verify pipeline as the CLI.

The API is deliberately split from the UI so the same frontend can later be
served from framaflux.ro and talk to a cloud backend (uploads, jobs, accounts)
without changing the interface.
"""

from __future__ import annotations

import contextvars
import importlib.util
import io
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import unicodedata
import uuid
import webbrowser
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import quote

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import __version__
from ..beats import analyze_beats
from ..cloud import CloudAccounts, CloudError, RenderQueue
from ..config import DEFAULT_CONFIG, load_config
from ..effects import (
    DEFAULT_EFFECTS,
    EFFECT_BEAT_MODES,
    EFFECT_NAMES,
    TITLE_POSITIONS,
    TRANSITION_PLACEMENTS,
    TRANSITION_STYLE_CHOICES,
    TRANSITION_STYLES,
    active_effects,
    build_hyperframes_project,
    hyperframes_available,
    normalize_effects,
)
from ..errors import FramaFluxError
from ..final import (
    build_final_subtitles,
    build_transcription,
    output_names,
    safe_output_name,
    suggest_output_label,
)
from ..fonts import DEFAULT_FONT, list_fonts
from ..montage import build_montage_plan
from ..plan import build_plan, slugify
from ..premiere import build_fcp7_xml, build_final_fcp7_xml, probe_clip_audio
from ..render import (
    build_subtitle_overlay,
    ffmpeg_filter_path,
    render_final_video,
    render_plan,
)
from ..report import build_plan_report
from ..scan import VIDEO_EXTENSIONS, discover_clips, probe_clip, scan_folder, write_json
from ..style import apply_style_to_config, learn_model, load_library, save_library
from ..subtitles import DEFAULT_STYLE as DEFAULT_SUBTITLE_STYLE
from ..subtitles import (
    build_subtitles,
    edit_cues,
    prepare_style,
    regroup_cues,
    write_subtitle_bundle,
)
from ..transcribe import DEFAULT_LANGUAGE as DEFAULT_TRANSCRIBE_LANGUAGE
from ..transcribe import DEFAULT_MODEL as DEFAULT_TRANSCRIBE_MODEL
from ..transcribe import LANGUAGES, MODELS, normalize_language
from ..verify import verify_video

AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".aiff", ".aif", ".wma"}
PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,80}$")
UPLOAD_ID_RE = PROJECT_ID_RE
MAX_UPLOAD_MB = int(os.environ.get("FRAMAFLUX_MAX_UPLOAD_MB", "4096"))
STATIC_DIR = Path(__file__).parent / "static"

STATUS_READY = "ready"
STATUS_QUEUED = "queued"
STATUS_RENDERING = "rendering"
STATUS_DONE = "done"
STATUS_ERROR = "error"
BUSY_STATUSES = (STATUS_QUEUED, STATUS_RENDERING)
SUBTITLE_PREVIEW_CUES = 60
FINAL_PREVIEW_CUES = 60
FINAL_MODELS = MODELS
FINAL_STYLE_DEFAULT_MODEL = DEFAULT_TRANSCRIBE_MODEL
RENDER_PRESETS = ("ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower")
SUBTITLE_SUFFIX = {"ass": ".ass", "srt": ".srt", "json": ".json"}
DRAFT_SUFFIX = {"txt": ".txt", "ass": ".ass", "srt": ".srt", "json": ".json"}


_CURRENT_USER: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "framaflux_current_user", default=None
)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _clean_path(value: str) -> Path:
    text = value.strip().strip('"').strip("'")
    return Path(os.path.expandvars(os.path.expanduser(text))).resolve()


def _norm_name(name: str) -> str:
    return unicodedata.normalize("NFC", name).strip().casefold()


def _make_overlay(
    ass_path: Path,
    target: Path,
    *,
    width: int,
    height: int,
    fps: int,
    duration: float,
) -> Path:
    """Transparent subtitle layer, regenerated only when the ASS changed."""
    if target.is_file() and target.stat().st_mtime >= ass_path.stat().st_mtime:
        return target
    try:
        return build_subtitle_overlay(
            ass_path,
            target,
            width=width,
            height=height,
            fps=fps,
            duration=duration,
        )
    except FramaFluxError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _read_text(path: Path, attempts: int = 50) -> str:
    """Read a file that a background job may be atomically replacing.

    On Windows the replace and a concurrent open can briefly exclude each
    other; retrying a few hundred milliseconds turns that race into a wait.
    """
    for attempt in range(attempts):
        try:
            return path.read_text(encoding="utf-8")
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.02)
    raise AssertionError("unreachable")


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


class _StoreRegistry:
    """Per-account project/upload storage in cloud mode, one root in local mode."""

    def __init__(self, root: Path, *, cloud: bool) -> None:
        self.root = root
        self.cloud = cloud
        self._items: dict[str, tuple[ProjectStore, FinalStore]] = {}
        self._lock = threading.Lock()

    def for_user(self, user_id: str | None) -> tuple[ProjectStore, FinalStore]:
        if self.cloud and not user_id:
            raise HTTPException(status_code=401, detail="Autentificare necesară.")
        key = user_id if self.cloud and user_id else "local"
        with self._lock:
            item = self._items.get(key)
            if item is None:
                data_root = (
                    self.root / "cloud" / "users" / key / "data"
                    if self.cloud and user_id
                    else self.root
                )
                item = (ProjectStore(data_root), FinalStore(data_root))
                self._items[key] = item
            return item

    def known_user_roots(self) -> list[Path]:
        if not self.cloud:
            return [self.root]
        users = self.root / "cloud" / "users"
        return sorted(path / "data" for path in users.glob("*") if path.is_dir())

    def recover_all(self) -> None:
        for data_root in self.known_user_roots():
            ProjectStore(data_root).recover_stale()
            FinalStore(data_root).recover_stale()


class _StoreProxy:
    """Delegates to the store of the account in the current request context."""

    def __init__(self, registry: _StoreRegistry, index: int) -> None:
        self._registry = registry
        self._index = index

    def _target(self) -> ProjectStore | FinalStore:
        user = _CURRENT_USER.get()
        return self._registry.for_user(user.get("id") if user else None)[self._index]

    def __getattr__(self, name: str) -> Any:
        return getattr(self._target(), name)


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
    model: str | None = Field(default=None, max_length=2048)
    target_duration: float = Field(default=60.0, gt=1, le=600)
    cut_mode: Literal["music", "fixed"] = "music"
    cut_every_beats: int = Field(default=2, ge=1, le=16)
    target_clips: int = Field(default=0, ge=0, le=2000)
    order: Literal["chronological", "folder"] = "chronological"
    clip_order: list[str] | None = Field(default=None, max_length=2000)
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


class MontageSettings(BaseModel):
    """Settings for the Montaj workflow (one long recording, no music)."""

    name: str | None = Field(default=None, max_length=80)
    mode: Literal["auto", "pauses", "highlights"] = "auto"
    target_duration: float = Field(default=60.0, gt=1, le=600)
    segment_length: float = Field(default=4.0, gt=0.5, le=60)
    min_silence: float = Field(default=0.35, ge=0.05, le=10)
    silence_db: float = Field(default=-35.0, ge=-60, le=-5)
    width: int = Field(default=1080, ge=160, le=7680)
    height: int = Field(default=1920, ge=160, le=4320)
    fps: int = Field(default=30, ge=12, le=120)
    fade_out: float = Field(default=1.5, ge=0, le=10)
    loudness_lufs: float = Field(default=-14.0, ge=-40, le=-5)


class LocalMontageRequest(BaseModel):
    video: str
    settings: MontageSettings = Field(default_factory=MontageSettings)


class UploadMontageRequest(BaseModel):
    upload_id: str
    settings: MontageSettings = Field(default_factory=MontageSettings)


class ReplanMontageRequest(BaseModel):
    settings: MontageSettings


class SubtitleRequest(BaseModel):
    """Subtitle style and transcription choices sent from the Studio."""

    style: dict[str, Any] = Field(default_factory=dict)
    source: Literal["clips", "music"] = "clips"
    model: Literal["tiny", "base", "small", "medium", "large-v3", "large-v3-turbo"] = "medium"
    language: str = Field(default="ro", max_length=12)
    vad: bool = True
    allow_missing_diacritics: bool = False


class RenderRequest(BaseModel):
    burn_subtitles: bool = True
    effects: dict[str, Any] | None = None


class EffectsRequest(BaseModel):
    effects: dict[str, Any] = Field(default_factory=dict)
    quality: Literal["draft", "looks", "delivery"] = "looks"


class FinalProjectRequest(BaseModel):
    """Create a final-video (no timeline) project from a local path or upload."""

    video: str | None = Field(default=None, max_length=2048)
    upload_id: str | None = Field(default=None, max_length=80)
    name: str | None = Field(default=None, max_length=120)


class FinalTextRequest(BaseModel):
    text: str | None = Field(default=None, max_length=200_000)
    name: str | None = Field(default=None, max_length=120)


class CueEdit(BaseModel):
    start: float = Field(ge=0, le=86400)
    end: float = Field(gt=0, le=86400)
    text: str = Field(min_length=1, max_length=500)


class FinalCuesRequest(BaseModel):
    """Manually corrected captions: text and timing, without retranscribing.

    ``style`` optionally restyles the same captions (font, colours, case,
    position) without touching the text or running Whisper again.
    """

    cues: list[CueEdit] = Field(min_length=1, max_length=500)
    style: dict[str, Any] | None = None
    allow_missing_diacritics: bool = False


class SubtitleDefaultRequest(BaseModel):
    """A subtitle style the project should remember as its default."""

    style: dict[str, Any] = Field(default_factory=dict)


class FinalTranscribeRequest(BaseModel):
    model: Literal["tiny", "base", "small", "medium", "large-v3", "large-v3-turbo"] = "medium"
    language: str = Field(default="ro", max_length=12)
    vad: bool = True
    device: Literal["auto", "cpu", "cuda"] = "auto"


class FinalSubtitlesRequest(BaseModel):
    text: str | None = Field(default=None, max_length=200_000)
    style: dict[str, Any] = Field(default_factory=dict)
    model: Literal["tiny", "base", "small", "medium", "large-v3", "large-v3-turbo"] = "medium"
    language: str = Field(default="ro", max_length=12)
    vad: bool = True
    device: Literal["auto", "cpu", "cuda"] = "auto"
    allow_missing_diacritics: bool = False


class FinalRenderRequest(BaseModel):
    crf: int = Field(default=18, ge=0, le=51)
    preset: Literal[
        "ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower"
    ] = "medium"


class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)
    name: str | None = Field(default=None, max_length=80)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class PinRequest(BaseModel):
    """Keep a project at the top of the Recente list (or release it)."""

    pinned: bool = True


class ProjectStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.projects = root / "projects"
        self.uploads = root / "uploads"
        self.montage_uploads = root / "montage_uploads"
        self.projects.mkdir(parents=True, exist_ok=True)
        self.uploads.mkdir(parents=True, exist_ok=True)
        self.montage_uploads.mkdir(parents=True, exist_ok=True)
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
            payload = json.loads(_read_text(path))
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
                project = json.loads(_read_text(path))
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
                    "workflow": (
                        "montage"
                        if plan.get("mode") == "montage" or timeline.get("mode") == "montage"
                        else "edit"
                    ),
                    "has_video": bool((project.get("result") or {}).get("output")),
                    "pinned": bool(project.get("pinned")),
                }
            )
        items.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
        items.sort(key=lambda item: not item.get("pinned"))  # stable: pinned first, newest first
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
            "subtitles": None,
            "effects": None,
        }
        self.write(project)
        return project

    def recover_stale(self) -> None:
        """A server restart cannot resume an in-flight FFmpeg job."""
        for path in self.projects.glob("*/project.json"):
            try:
                project = json.loads(_read_text(path))
            except (OSError, ValueError):
                continue
            if project.get("status") in BUSY_STATUSES:
                project["status"] = STATUS_ERROR
                project["error"] = "Randarea a fost întreruptă de repornirea motorului."
                project["progress"] = None
                self.write(project)


class FinalStore:
    """Storage for final-video (BT) projects, independent of timeline projects."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.projects = root / "final" / "projects"
        self.uploads = root / "final" / "uploads"
        self.cache = root / ".whisper"
        self.projects.mkdir(parents=True, exist_ok=True)
        self.uploads.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def project_dir(self, project_id: str) -> Path:
        if not PROJECT_ID_RE.fullmatch(project_id):
            raise HTTPException(status_code=404, detail="Proiectul final nu există.")
        return self.projects / project_id

    def read(self, project_id: str) -> dict[str, Any]:
        path = self.project_dir(project_id) / "final.json"
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Proiectul final nu există.")
        with self._lock:
            try:
                payload = json.loads(_read_text(path))
            except (OSError, ValueError) as exc:
                raise HTTPException(status_code=500, detail=f"Proiect final corupt: {exc}") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=500, detail="Proiect final corupt.")
        return payload

    def write(self, project: dict[str, Any]) -> None:
        with self._lock:
            project["updated_at"] = _now()
            folder = self.project_dir(str(project["id"]))
            folder.mkdir(parents=True, exist_ok=True)
            write_json(folder / "final.json", project)

    def update(self, project_id: str, mutate: Any) -> dict[str, Any]:
        with self._lock:
            project = self.read(project_id)
            replaced = mutate(project)
            if isinstance(replaced, dict):
                project = replaced
            self.write(project)
            return project

    def list(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for path in self.projects.glob("*/final.json"):
            try:
                project = json.loads(_read_text(path))
            except (OSError, ValueError):
                continue
            if not isinstance(project, dict):
                continue
            video = project.get("video") or {}
            items.append(
                {
                    "id": project.get("id"),
                    "kind": "final",
                    "name": project.get("name") or video.get("file") or "Video final",
                    "status": project.get("status"),
                    "created_at": project.get("created_at"),
                    "duration": video.get("duration"),
                    "width": video.get("width"),
                    "height": video.get("height"),
                    "source_mode": project.get("source_mode"),
                    "has_subtitles": bool((project.get("subtitles") or {}).get("stats")),
                    "has_video": bool(((project.get("render") or {}).get("result") or {}).get("output")),
                    "pinned": bool(project.get("pinned")),
                }
            )
        items.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
        items.sort(key=lambda item: not item.get("pinned"))  # stable: pinned first, newest first
        return items[:30]

    def recover_stale(self) -> None:
        """Jobs cannot survive a server restart; surface that clearly."""
        labels = {
            "transcript": "Transcrierea",
            "subtitles": "Generarea subtitrărilor",
            "render": "Randarea finală",
        }
        for path in self.projects.glob("*/final.json"):
            try:
                project = json.loads(_read_text(path))
            except (OSError, ValueError):
                continue
            if not isinstance(project, dict):
                continue
            changed = False
            for key, label in labels.items():
                state = project.get(key)
                if isinstance(state, dict) and state.get("status") == "running":
                    state.update(
                        {
                            "status": "error",
                            "progress": None,
                            "error": f"{label} a fost întreruptă de repornirea motorului.",
                            "updated_at": _now(),
                        }
                    )
                    changed = True
            if changed:
                project["status"] = "error"
                project["progress"] = None
                self.write(project)

    def upload_meta(self, upload_id: str) -> dict[str, Any]:
        if not UPLOAD_ID_RE.fullmatch(upload_id):
            raise HTTPException(status_code=404, detail="Uploadul nu există.")
        path = self.uploads / upload_id / "meta.json"
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Uploadul nu există.")
        try:
            meta = json.loads(_read_text(path))
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=500, detail=f"Upload corupt: {exc}") from exc
        if not isinstance(meta, dict):
            raise HTTPException(status_code=500, detail="Upload corupt.")
        return meta


def _config_from_settings(settings: PlanSettings) -> dict[str, Any]:
    if settings.width % 2 or settings.height % 2:
        raise HTTPException(
            status_code=422,
            detail="Lățimea și înălțimea trebuie să fie numere pare pentru H.264.",
        )
    cfg = load_config()
    # The style the project has learned travels with it and shapes new plans;
    # explicit Studio settings still win for everything the user controls.
    learned = load_library()
    if learned:
        cfg = apply_style_to_config(cfg, learned)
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
            "target_clips": settings.target_clips,
            "order": settings.order,
            "clip_order": settings.clip_order or None,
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
    project: dict[str, Any],
    folder: Path,
    music: Path,
    settings: PlanSettings,
    mode: str = "local",
) -> dict[str, Any]:
    model_info: dict[str, Any] | None = None
    if settings.model:
        if mode != "local":
            raise HTTPException(
                status_code=403,
                detail="Modul cloud nu permite accesul la video-uri model locale; încarcă materialul.",
            )
        try:
            learned = learn_model(settings.model)
        except FramaFluxError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        model_info = {
            "path": settings.model,
            "learned": learned.get("learned", 0),
            "files": learned.get("files") or [],
            "references": int((learned.get("library") or {}).get("count") or 0),
        }
    cfg = _config_from_settings(settings)
    scan = scan_folder(folder)
    beat_data = analyze_beats(music)
    plan = build_plan(scan, beat_data, cfg, name=settings.name)
    project["scan"] = scan
    project["beats"] = beat_data
    project["plan"] = plan
    project["style_model"] = model_info
    project["settings"] = settings.model_dump()
    project["status"] = STATUS_READY
    project["progress"] = None
    project["error"] = None
    project["result"] = None
    return project


def _is_montage_plan(plan: dict[str, Any] | None) -> bool:
    if not isinstance(plan, dict):
        return False
    return plan.get("mode") == "montage" or (plan.get("timeline") or {}).get("mode") == "montage"


def _montage_settings_payload(settings: MontageSettings) -> dict[str, Any]:
    if settings.width % 2 or settings.height % 2:
        raise HTTPException(
            status_code=422,
            detail="Lățimea și înălțimea trebuie să fie numere pare pentru H.264.",
        )
    return settings.model_dump()


def _build_montage_plan_for_project(
    project: dict[str, Any],
    video: Path,
    settings: MontageSettings,
) -> dict[str, Any]:
    payload = _montage_settings_payload(settings)
    if not video.is_file():
        raise FramaFluxError(f"Filmarea nu există: {video}")
    if video.suffix.casefold() not in VIDEO_EXTENSIONS:
        raise FramaFluxError(f"Fișierul {video.name} nu este un format video acceptat.")
    info = probe_clip(video)
    plan = build_montage_plan(
        video,
        info=info,
        name=payload["name"],
        mode=payload["mode"],
        target_duration=payload["target_duration"],
        segment_length=payload["segment_length"],
        min_silence=payload["min_silence"],
        silence_db=payload["silence_db"],
        width=payload["width"],
        height=payload["height"],
        fps=payload["fps"],
        fade_out=payload["fade_out"],
        loudness_lufs=payload["loudness_lufs"],
    )
    project["workflow"] = "montage"
    project["scan"] = {"folder": str(video.parent), "count": 1, "clips": [info]}
    project["beats"] = None
    project["plan"] = plan
    project["style_model"] = None
    project["settings"] = payload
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
    plan = project.get("plan")
    montage = _is_montage_plan(plan)
    view["workflow"] = "montage" if montage else "edit"
    if result.get("output"):
        view["video_url"] = f"/api/projects/{project_id}/video"
        view["download_url"] = f"/api/projects/{project_id}/download"
    if result.get("report"):
        view["verify_url"] = f"/api/projects/{project_id}/verify"
    if plan:
        view["plan_url"] = f"/api/projects/{project_id}/plan"
        view["report_url"] = f"/api/projects/{project_id}/report.md"
        if not montage:
            view["premiere_url"] = f"/api/projects/{project_id}/premiere.xml"
    subtitles = project.get("subtitles")
    if isinstance(subtitles, dict) and subtitles.get("status") == "done":
        view["subtitles"] = {
            **subtitles,
            "ass_url": f"/api/projects/{project_id}/subtitles.ass",
            "srt_url": f"/api/projects/{project_id}/subtitles.srt",
            "json_url": f"/api/projects/{project_id}/subtitles.json",
        }
    effects = project.get("effects")
    if isinstance(effects, dict) and effects.get("status") == "done":
        view["effects"] = {
            **effects,
            "json_url": f"/api/projects/{project_id}/effects.json",
            "html_url": f"/api/projects/{project_id}/effects.html",
        }
    return view


FINAL_JOB_LABELS = (
    ("transcript", "Transcrierea"),
    ("subtitles", "Generarea subtitrărilor"),
    ("render", "Randarea finală"),
)


def _attachment_headers(filename: str) -> dict[str, str]:
    ascii_name = unicodedata.normalize("NFKD", filename).encode("ascii", "ignore").decode("ascii")
    ascii_name = re.sub(r"[^A-Za-z0-9._ -]+", "_", ascii_name).strip(" .") or "download"
    return {
        "Content-Disposition": (
            f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(filename, safe="")}'
        )
    }


def _final_running(project: dict[str, Any]) -> list[str]:
    running: list[str] = []
    for key, label in FINAL_JOB_LABELS:
        state = project.get(key)
        if isinstance(state, dict) and state.get("status") == "running":
            running.append(label)
    return running


def _final_not_busy(project: dict[str, Any]) -> None:
    running = _final_running(project)
    if running:
        raise HTTPException(
            status_code=409,
            detail=f"{running[0]} este în curs. Așteaptă finalizarea înainte de altă acțiune.",
        )


def _normalize_final_text(text: str | None) -> str:
    return str(text or "").replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")


def _set_job_field(project: dict[str, Any], key: str, **values: Any) -> dict[str, Any]:
    state = project.get(key)
    if not isinstance(state, dict):
        state = {}
    state.update(values)
    state["updated_at"] = _now()
    project[key] = state
    return project


def _mark_final_job_error(
    final_store: FinalStore, project_id: str, key: str, message: str
) -> None:
    def mark(project: dict[str, Any]) -> dict[str, Any]:
        _set_job_field(
            project,
            key,
            status="error",
            progress=None,
            error=message,
            updated_at=_now(),
        )
        project["status"] = "error" if key == "render" else "ready"
        return project

    try:
        final_store.update(project_id, mark)
    except Exception:  # noqa: BLE001, S110 - never let bookkeeping kill the job thread
        pass


def _final_public(project: dict[str, Any]) -> dict[str, Any]:
    """Add browser-facing URLs to a final-video project."""
    view = dict(project)
    project_id = project["id"]
    outputs = project.get("outputs") or {}
    view["source_url"] = f"/api/final/projects/{project_id}/source"
    view["text_url"] = f"/api/final/projects/{project_id}/text.txt"
    view["text_filename"] = f"{outputs.get('label') or 'final'}.txt"
    transcript = project.get("transcript")
    if isinstance(transcript, dict) and transcript.get("status") == "done":
        view["transcript"] = {
            **transcript,
            "txt_url": f"/api/final/projects/{project_id}/draft.txt",
            "srt_url": f"/api/final/projects/{project_id}/draft.srt",
            "ass_url": f"/api/final/projects/{project_id}/draft.ass",
            "json_url": f"/api/final/projects/{project_id}/draft.json",
        }
    subtitles = project.get("subtitles")
    if isinstance(subtitles, dict) and subtitles.get("status") == "done":
        view["subtitles"] = {
            **subtitles,
            "ass_url": f"/api/final/projects/{project_id}/subtitles.ass",
            "srt_url": f"/api/final/projects/{project_id}/subtitles.srt",
            "json_url": f"/api/final/projects/{project_id}/subtitles.json",
        }
    render = project.get("render")
    if (
        isinstance(render, dict)
        and render.get("status") == "done"
        and not render.get("stale")
        and (render.get("result") or {}).get("output")
    ):
        view["video_url"] = f"/api/final/projects/{project_id}/video"
        view["download_url"] = f"/api/final/projects/{project_id}/download"
    return view


def _final_transcribe_job(
    final_store: FinalStore, project_id: str, request: FinalTranscribeRequest
) -> None:
    try:
        project = final_store.read(project_id)
        video_path = Path(project["video"]["path"])
        lang = normalize_language(request.language)
        out_base = final_store.project_dir(project_id) / "transcriere"

        def on_progress(stage: str, done: int, total: int, detail: str) -> None:
            try:
                if stage == "export":
                    text = "Scriu draftul text și fișierele SRT/ASS/JSON..."
                elif stage == "transcribe":
                    text = (
                        f"Transcriu local cu Whisper: {detail}"
                        if done < total
                        else "Finalizez transcrierea..."
                    )
                else:
                    text = detail
                final_store.update(
                    project_id, lambda p: _set_job_field(p, "transcript", progress=text)
                )
            except Exception:  # noqa: BLE001, S110 - progress is best-effort
                pass

        result = build_transcription(
            video_path,
            model=request.model,
            language=lang or "auto",
            vad=request.vad,
            device=request.device,
            cache_dir=final_store.cache,
            out=out_base,
            progress=on_progress,
        )

        def finish(project_state: dict[str, Any]) -> dict[str, Any]:
            old_state = project_state.get("transcript") or {}
            old_draft = str(old_state.get("text") or "").strip()
            current_text = str(project_state.get("text") or "").strip()
            draft = str(result.get("text") or "")
            overwrite = (not current_text) or (current_text == old_draft)
            warnings = list(result.get("warnings") or [])
            if overwrite:
                changed = (project_state.get("text") or "") != draft
                project_state["text"] = draft
                project_state["text_source"] = "draft" if draft.strip() else "none"
                if changed:
                    for key in ("subtitles", "render"):
                        if (project_state.get(key) or {}).get("status") == "done":
                            project_state[key]["stale"] = True
            elif draft.strip():
                warnings.append(
                    "Draftul nou nu a suprascris textul editat în casetă; "
                    "descarcă draftul .txt dacă vrei să revii la el."
                )
            project_state["transcript"] = {
                "status": "done",
                "progress": None,
                "error": None,
                "settings": request.model_dump(),
                "stats": result["stats"],
                "warnings": warnings,
                "cues": list(result["cues"])[:FINAL_PREVIEW_CUES],
                "cues_total": len(result["cues"]),
                "text": draft,
                "updated_at": _now(),
            }
            project_state["status"] = "ready"
            return project_state

        final_store.update(project_id, finish)
    except FramaFluxError as exc:
        _mark_final_job_error(final_store, project_id, "transcript", str(exc))
    except Exception as exc:  # noqa: BLE001 - background jobs must report, never crash
        _mark_final_job_error(final_store, project_id, "transcript", f"Eroare neașteptată: {exc}")


def _final_subtitles_job(
    final_store: FinalStore,
    project_id: str,
    request: FinalSubtitlesRequest,
    lang: str,
    text_value: str,
) -> None:
    try:
        project = final_store.read(project_id)
        video_path = Path(project["video"]["path"])
        out_dir = final_store.project_dir(project_id)
        base = out_dir / "subtitrari"
        label = str(project.get("name") or suggest_output_label(video_path))

        def on_progress(stage: str, done: int, total: int, detail: str) -> None:
            try:
                if stage == "export":
                    text = "Scriu fișierele .ass/.srt/.json..."
                elif stage == "transcribe":
                    text = (
                        "Transcriu / aliniez textul pe vorbirea din video..."
                        if done == 0
                        else "Aplic stilul și construiesc captions..."
                    )
                else:
                    text = detail
                final_store.update(
                    project_id, lambda p: _set_job_field(p, "subtitles", progress=text)
                )
            except Exception:  # noqa: BLE001, S110
                pass

        result = build_final_subtitles(
            video_path,
            text=text_value.strip() or None,
            style=request.style,
            model=request.model,
            language=lang or "auto",
            vad=request.vad,
            device=request.device,
            cache_dir=final_store.cache,
            out=base,
            name=label,
            allow_missing_diacritics=request.allow_missing_diacritics,
            progress=on_progress,
        )

        def finish(project_state: dict[str, Any]) -> dict[str, Any]:
            old_output = ((project_state.get("render") or {}).get("result") or {}).get("output")
            candidates = [out_dir / "final_subtitrari.mp4"]
            if old_output:
                candidates.append(Path(old_output))
            for candidate in candidates:
                try:
                    if (
                        candidate.is_file()
                        and candidate.resolve().parent == out_dir.resolve()
                    ):
                        candidate.unlink()
                except OSError:
                    pass
            project_state["render"] = None
            project_state["text"] = text_value
            project_state["text_source"] = "manual" if text_value.strip() else "none"
            project_state["subtitles"] = {
                "status": "done",
                "progress": None,
                "error": None,
                "style": result["style"],
                "settings": request.model_dump(exclude={"text", "style"}),
                "stats": result["stats"],
                "warnings": list(result.get("warnings") or []),
                "cues": list(result["cues"])[:FINAL_PREVIEW_CUES],
                "cues_total": len(result["cues"]),
                "alignment": result.get("alignment"),
                "text": result.get("text") or "",
                "stale": False,
                "updated_at": _now(),
            }
            project_state["status"] = "ready"
            return project_state

        final_store.update(project_id, finish)
    except FramaFluxError as exc:
        _mark_final_job_error(final_store, project_id, "subtitles", str(exc))
    except Exception as exc:  # noqa: BLE001
        _mark_final_job_error(final_store, project_id, "subtitles", f"Eroare neașteptată: {exc}")


def _final_render_job(
    final_store: FinalStore, project_id: str, request: FinalRenderRequest
) -> None:
    out_dir = final_store.project_dir(project_id)
    output = out_dir / "final_subtitrari.mp4"
    ass_path = out_dir / "subtitrari.ass"
    try:
        project = final_store.read(project_id)
        video_path = Path(project["video"]["path"])
        final_store.update(
            project_id,
            lambda p: _set_job_field(
                p, "render", progress="Ard subtitrările în video nou cu FFmpeg..."
            ),
        )
        rendered = render_final_video(
            video_path,
            ass_path,
            out_path=output,
            crf=request.crf,
            preset=request.preset,
        )
        measured = probe_clip(output)
        result = {
            **rendered,
            "duration": measured["duration"],
            "width": measured["width"],
            "height": measured["height"],
            "fps": measured["fps"],
            "has_audio": measured.get("has_audio", False),
        }

        def finish(project_state: dict[str, Any]) -> dict[str, Any]:
            project_state["render"] = {
                "status": "done",
                "progress": None,
                "error": None,
                "result": result,
                "stale": False,
                "updated_at": _now(),
            }
            project_state["status"] = "done"
            return project_state

        final_store.update(project_id, finish)
    except FramaFluxError as exc:
        _mark_final_job_error(final_store, project_id, "render", str(exc))
    except Exception as exc:  # noqa: BLE001
        _mark_final_job_error(final_store, project_id, "render", f"Eroare neașteptată: {exc}")


def create_app(
    data_dir: str | Path | None = None,
    mode: Literal["local", "cloud"] | None = None,
) -> FastAPI:
    root = Path(data_dir or os.environ.get("FRAMAFLUX_STUDIO_DATA", "studio_data")).resolve()
    studio_mode = mode or os.environ.get("FRAMAFLUX_STUDIO_MODE", "local")
    if studio_mode not in ("local", "cloud"):
        studio_mode = "local"
    cloud_accounts = CloudAccounts(root / "cloud") if studio_mode == "cloud" else None
    registry = _StoreRegistry(root, cloud=studio_mode == "cloud")
    registry.recover_all()
    store: Any = _StoreProxy(registry, 0)
    final_store: Any = _StoreProxy(registry, 1)

    app = FastAPI(
        title="FramaFlux Studio",
        version=__version__,
        description="Local-first beat-synced video editing. Black is the stage. Gold is the light.",
    )
    app.state.store = store
    app.state.final_store = final_store
    app.state.mode = studio_mode
    app.state.registry = registry
    app.state.cloud = cloud_accounts
    cloud_queue: RenderQueue | None = None

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=False,
    )

    def _bearer(header: str | None) -> str | None:
        if not header:
            return None
        scheme, _, token = header.partition(" ")
        if scheme.casefold() != "bearer" or not token.strip():
            return None
        return token.strip()

    def _current_user() -> dict[str, Any] | None:
        return _CURRENT_USER.get()

    def _current_user_id() -> str | None:
        user = _CURRENT_USER.get()
        return str(user["id"]) if user else None

    def _start_job(target: Any, *args: Any) -> threading.Thread:
        """Run a background job with the request context (account) copied."""
        context = contextvars.copy_context()
        thread = threading.Thread(target=context.run, args=(target, *args), daemon=True)
        thread.start()
        return thread

    @app.middleware("http")
    async def cloud_auth(request: Any, call_next: Any) -> Any:
        if studio_mode != "cloud" or cloud_accounts is None:
            return await call_next(request)
        path = request.url.path
        if request.method == "OPTIONS":
            return await call_next(request)
        token = _bearer(request.headers.get("authorization"))
        if not token and request.method in ("GET", "HEAD"):
            # Media and download links (video player, <a download>) cannot send
            # headers; a query token is accepted for reads only.
            token = request.query_params.get("token") or None
        user = cloud_accounts.user_for_token(token) if token else None
        public = (
            not path.startswith("/api")
            or path == "/api/health"
            or path.startswith("/api/auth/")
        )
        if not public and user is None:
            return JSONResponse(
                {"detail": "Autentificare necesară. Intră în cont."},
                status_code=401,
                headers={"Access-Control-Allow-Origin": "*"},
            )
        reset = _CURRENT_USER.set(user)
        try:
            return await call_next(request)
        finally:
            _CURRENT_USER.reset(reset)

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "mode": studio_mode,
            "auth_required": studio_mode == "cloud",
            "ffmpeg": shutil.which("ffmpeg") is not None,
            "faster_whisper": importlib.util.find_spec("faster_whisper") is not None,
            "hyperframes": hyperframes_available(),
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
            "effects": DEFAULT_EFFECTS,
            "effect_names": list(EFFECT_NAMES),
            "effect_beat_modes": list(EFFECT_BEAT_MODES),
            "effect_title_positions": list(TITLE_POSITIONS),
            "transition_styles": list(TRANSITION_STYLES),
            "transition_style_choices": list(TRANSITION_STYLE_CHOICES),
            "transition_placements": list(TRANSITION_PLACEMENTS),
            "formats": [
                {"id": "9x16-1080", "label": "9:16 · vertical · 1080p", "width": 1080, "height": 1920, "fps": 30},
                {"id": "16x9-1080", "label": "16:9 · 1080p", "width": 1920, "height": 1080, "fps": 30},
                {"id": "16x9-720", "label": "16:9 · 720p", "width": 1280, "height": 720, "fps": 30},
            ],
            "final": {
                "models": list(FINAL_MODELS),
                "default_model": FINAL_STYLE_DEFAULT_MODEL,
                "languages": [
                    {"code": code, "label": label} for code, label in LANGUAGES.items()
                ],
                "default_language": DEFAULT_TRANSCRIBE_LANGUAGE,
                "preview_cues": FINAL_PREVIEW_CUES,
            },
        }

    @app.get("/api/fonts")
    def font_catalog() -> dict[str, Any]:
        """Installed font families with their Romanian diacritics coverage."""
        items = list_fonts()
        catalog = [
            {
                "family": item["family"],
                "diacritics": item.get("diacritics"),
                "styles": list(item.get("styles") or []),
                "source": item.get("source") or "system",
            }
            for item in items
        ]
        default = next(
            (
                f["family"]
                for f in catalog
                if f["family"].casefold() == DEFAULT_FONT.casefold()
            ),
            next((f["family"] for f in catalog if f["diacritics"] is True), DEFAULT_FONT),
        )
        return {
            "fonts": catalog,
            "default": default,
            "sample": "Știu că în țară e Crăciun",
            "style": DEFAULT_SUBTITLE_STYLE,
        }

    # ── Accounts (cloud mode; local mode needs no login) ──────────────────

    @app.post("/api/auth/register")
    def register(payload: RegisterRequest) -> dict[str, Any]:
        if cloud_accounts is None:
            raise HTTPException(
                status_code=400,
                detail="Conturile sunt disponibile doar în modul cloud (`framaflux studio --mode cloud`).",
            )
        try:
            user, token = cloud_accounts.register(payload.email, payload.password, payload.name)
        except CloudError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        return {"user": user, "token": token, "mode": "cloud"}

    @app.post("/api/auth/login")
    def login(payload: LoginRequest) -> dict[str, Any]:
        if cloud_accounts is None:
            raise HTTPException(
                status_code=400,
                detail="Conturile sunt disponibile doar în modul cloud (`framaflux studio --mode cloud`).",
            )
        try:
            user, token = cloud_accounts.login(payload.email, payload.password)
        except CloudError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        return {"user": user, "token": token, "mode": "cloud"}

    @app.get("/api/auth/me")
    def me() -> dict[str, Any]:
        return {
            "user": _current_user(),
            "mode": studio_mode,
            "auth_required": studio_mode == "cloud",
        }

    @app.post("/api/auth/logout")
    def logout(request: Request) -> dict[str, Any]:
        if cloud_accounts is not None:
            cloud_accounts.revoke(_bearer(request.headers.get("authorization")))
        return {"ok": True}

    @app.get("/api/queue")
    def render_queue_state() -> dict[str, Any]:
        user_id = _current_user_id()
        if cloud_queue is None or user_id is None:
            return {"jobs": []}
        return {"jobs": cloud_queue.jobs_for(user_id)}

    @app.get("/api/folder/videos")
    def folder_videos(folder: str) -> dict[str, Any]:
        """List a local folder's video files (manual clip selection in the Studio)."""
        if studio_mode != "local":
            raise HTTPException(
                status_code=403,
                detail="Modul cloud nu permite accesul la foldere locale; încarcă fișierele.",
            )
        root = _clean_path(folder)
        if not root.is_dir():
            raise HTTPException(status_code=400, detail=f"Folderul nu există: {root}")
        try:
            files = discover_clips(root)
        except FramaFluxError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"folder": str(root), "videos": [path.name for path in files]}

    @app.get("/api/style")
    def get_style_library() -> dict[str, Any]:
        return {"library": load_library()}

    @app.put("/api/style/subtitle")
    def set_default_subtitle_style(payload: SubtitleDefaultRequest) -> dict[str, Any]:
        """Remember a subtitle style (font, colours, case, position...) for every final."""
        try:
            style = prepare_style(payload.style, allow_missing_diacritics=True)
        except FramaFluxError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        library = load_library() or {"version": 1, "count": 0}
        library["subtitle"] = {
            "source": "manual",
            "kind": "manual",
            "style": style,
            "learned_at": _now(),
        }
        saved = save_library(library)
        return {"saved": str(saved), "style": style}

    @app.get("/api/projects")
    def list_projects() -> dict[str, Any]:
        return {"projects": store.list()}

    @app.get("/api/projects/{project_id}")
    def get_project(project_id: str) -> dict[str, Any]:
        return _public_project(store.read(project_id))

    @app.put("/api/projects/{project_id}/pin")
    def pin_project(project_id: str, payload: PinRequest) -> dict[str, Any]:
        project = store.read(project_id)
        project["pinned"] = payload.pinned
        store.write(project)
        return {"id": project_id, "pinned": payload.pinned}

    @app.delete("/api/projects/{project_id}")
    def delete_project(project_id: str) -> dict[str, Any]:
        project = store.read(project_id)
        if project.get("status") in BUSY_STATUSES or (project.get("subtitles") or {}).get(
            "status"
        ) == "running":
            raise HTTPException(
                status_code=409,
                detail="Proiectul are un job în curs; așteaptă finalizarea înainte de ștergere.",
            )
        directory = store.project_dir(project_id)
        try:
            shutil.rmtree(directory)
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"Nu pot șterge proiectul: {exc}") from exc
        return {"deleted": project_id}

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
            meta = json.loads(_read_text(path))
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
            project = _build_plan_for_project(project, folder, music, payload.settings, studio_mode)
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
            project = _build_plan_for_project(project, folder, music, payload.settings, studio_mode)
        except FramaFluxError as exc:
            project["status"] = STATUS_ERROR
            project["error"] = str(exc)
            store.write(project)
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        store.write(project)
        return _public_project(project)

    @app.post("/api/montage/uploads")
    async def upload_montage_video(file: Annotated[UploadFile, File()]) -> dict[str, Any]:
        upload_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
        upload_dir = store.montage_uploads / upload_id
        video_dir = upload_dir / "video"
        video_dir.mkdir(parents=True, exist_ok=True)
        limit = MAX_UPLOAD_MB * 1024 * 1024
        total = 0
        try:
            original = _safe_filename(file.filename)
            if Path(original).suffix.casefold() not in VIDEO_EXTENSIONS:
                raise HTTPException(
                    status_code=400,
                    detail=f"Fișierul {original} nu este un format video acceptat.",
                )
            target = _unique_path(video_dir, original)
            with target.open("wb") as out:
                while chunk := await file.read(1024 * 1024):
                    total += len(chunk)
                    if total > limit:
                        raise HTTPException(
                            status_code=413,
                            detail=f"Uploadul depășește limita de {MAX_UPLOAD_MB} MB.",
                        )
                    out.write(chunk)
            await file.close()
            meta = {
                "upload_id": upload_id,
                "created_at": _now(),
                "video": {"name": target.name, "size": total},
                "video_path": str(target),
                "total_bytes": total,
            }
            write_json(upload_dir / "meta.json", meta)
            return {
                "upload_id": upload_id,
                "filename": target.name,
                "total_bytes": total,
            }
        except Exception:
            shutil.rmtree(upload_dir, ignore_errors=True)
            raise

    def _montage_upload_meta(upload_id: str) -> dict[str, Any]:
        if not UPLOAD_ID_RE.fullmatch(upload_id):
            raise HTTPException(status_code=404, detail="Uploadul nu există.")
        path = store.montage_uploads / upload_id / "meta.json"
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Uploadul nu există.")
        try:
            meta = json.loads(_read_text(path))
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=500, detail=f"Upload corupt: {exc}") from exc
        if not isinstance(meta, dict):
            raise HTTPException(status_code=500, detail="Upload corupt.")
        return meta

    @app.post("/api/projects/montage/local")
    def create_local_montage(payload: LocalMontageRequest) -> dict[str, Any]:
        if studio_mode != "local":
            raise HTTPException(
                status_code=403,
                detail="Modul cloud nu permite accesul la fișiere locale; încarcă filmarea.",
            )
        video = _clean_path(payload.video)
        if not video.is_file():
            raise HTTPException(status_code=400, detail=f"Filmarea nu există: {video}")
        if video.suffix.casefold() not in VIDEO_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"Fișierul {video.name} nu este un format video acceptat.",
            )
        source = {
            "mode": "local",
            "workflow": "montage",
            "video": str(video),
        }
        project = store.create(source, payload.settings)
        try:
            project = _build_montage_plan_for_project(project, video, payload.settings)
        except FramaFluxError as exc:
            project["status"] = STATUS_ERROR
            project["error"] = str(exc)
            store.write(project)
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        store.write(project)
        return _public_project(project)

    @app.post("/api/projects/montage/upload")
    def create_upload_montage(payload: UploadMontageRequest) -> dict[str, Any]:
        meta = _montage_upload_meta(payload.upload_id)
        video = Path(str(meta.get("video_path") or ""))
        if not video.is_file():
            raise HTTPException(status_code=404, detail="Filmarea încărcată nu există.")
        source = {
            "mode": "upload",
            "workflow": "montage",
            "upload_id": payload.upload_id,
            "video": str(video),
        }
        project = store.create(source, payload.settings)
        try:
            project = _build_montage_plan_for_project(project, video, payload.settings)
        except FramaFluxError as exc:
            project["status"] = STATUS_ERROR
            project["error"] = str(exc)
            store.write(project)
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        store.write(project)
        return _public_project(project)

    @app.post("/api/projects/{project_id}/montage/replan")
    def montage_replan(project_id: str, payload: ReplanMontageRequest) -> dict[str, Any]:
        project = store.read(project_id)
        if not _is_montage_plan(project.get("plan")):
            raise HTTPException(status_code=409, detail="Proiectul nu este un montaj.")
        if project.get("status") in BUSY_STATUSES:
            raise HTTPException(status_code=409, detail="Randarea este în curs.")
        source = project.get("source") or {}
        video = Path(str(source.get("video") or ""))
        if not video.is_file():
            raise HTTPException(
                status_code=409,
                detail="Filmarea sursă nu mai este disponibilă; creează un proiect nou.",
            )
        try:
            project = _build_montage_plan_for_project(project, video, payload.settings)
        except FramaFluxError as exc:
            project["status"] = STATUS_ERROR
            project["error"] = str(exc)
            store.write(project)
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        project["subtitles"] = None
        project["effects"] = None
        for name in ("output.mp4", "verify.json"):
            stale = store.project_dir(project_id) / name
            if stale.exists():
                stale.unlink()
        store.write(project)
        return _public_project(project)

    @app.post("/api/projects/{project_id}/replan")
    def replan(project_id: str, payload: ReplanRequest) -> dict[str, Any]:
        project = store.read(project_id)
        if _is_montage_plan(project.get("plan")):
            raise HTTPException(
                status_code=409,
                detail="Proiectul este un montaj; folosește setările de montaj pentru regenerare.",
            )
        if project.get("status") in BUSY_STATUSES:
            raise HTTPException(status_code=409, detail="Randarea este în curs.")
        current_subtitles = project.get("subtitles") or {}
        if current_subtitles.get("status") == "running":
            raise HTTPException(
                status_code=409,
                detail="Subtitrările se generează încă. Așteaptă finalizarea înainte de a regenera planul.",
            )
        source = project.get("source") or {}
        folder = Path(source.get("folder") or "")
        music = Path(source.get("music") or "")
        if not folder.is_dir() or not music.is_file():
            raise HTTPException(
                status_code=409,
                detail="Fișierele sursă nu mai sunt disponibile; creează un proiect nou.",
            )
        try:
            project = _build_plan_for_project(project, folder, music, payload.settings, studio_mode)
        except FramaFluxError as exc:
            project["status"] = STATUS_ERROR
            project["error"] = str(exc)
            store.write(project)
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        # A new plan invalidates the previous render, its subtitles and effects.
        project["subtitles"] = None
        old_effects = project.get("effects") or {}
        if old_effects.get("project"):
            shutil.rmtree(Path(str(old_effects["project"])), ignore_errors=True)
        project["effects"] = None
        for name in (
            "output.mp4",
            "verify.json",
            "subtitles.ass",
            "subtitles.srt",
            "subtitles.json",
        ):
            stale = store.project_dir(project_id) / name
            if stale.exists():
                stale.unlink()
        store.write(project)
        return _public_project(project)

    def _write_subtitles_state(project_id: str, state: dict[str, Any]) -> None:
        current = store.read(project_id)
        current["subtitles"] = state
        store.write(current)

    def _subtitles_job(project_id: str, request: SubtitleRequest) -> None:
        state: dict[str, Any] = {
            "status": "running",
            "progress": "Pregătesc transcrierea...",
            "error": None,
            "style": request.style,
            "settings": request.model_dump(),
            "stats": None,
            "warnings": [],
            "cues": [],
            "cues_total": 0,
            "updated_at": _now(),
        }
        try:
            project = store.read(project_id)
            plan = project["plan"]
            base = store.project_dir(project_id) / "subtitles"

            def on_progress(stage: str, done: int, total: int, detail: str) -> None:
                if stage == "transcribe":
                    text = (
                        f"Transcriu vorbirea {done}/{total}: {detail}"
                        if total > 1
                        else f"Transcriu {detail}..."
                    )
                elif stage == "export":
                    text = "Scriu fișierele ASS/SRT..."
                else:
                    text = detail
                state["progress"] = text
                _write_subtitles_state(project_id, dict(state))

            result = build_subtitles(
                plan,
                style=request.style,
                source=request.source,
                model=request.model,
                language=request.language,
                vad=request.vad,
                out=base,
                cache_dir=store.root / ".whisper",
                allow_missing_diacritics=request.allow_missing_diacritics,
                progress=on_progress,
            )
            cues = list(result["cues"])
            state.update(
                {
                    "status": "done",
                    "progress": None,
                    "error": None,
                    "style": result["style"],
                    "stats": result["stats"],
                    "warnings": list(result.get("warnings") or []),
                    "cues": cues[:SUBTITLE_PREVIEW_CUES],
                    "cues_total": len(cues),
                    "updated_at": _now(),
                }
            )
        except FramaFluxError as exc:
            state.update(
                {"status": "error", "progress": None, "error": str(exc), "updated_at": _now()}
            )
        except Exception as exc:  # noqa: BLE001 - a background job must report, not crash silently
            state.update(
                {
                    "status": "error",
                    "progress": None,
                    "error": f"Eroare neașteptată: {exc}",
                    "updated_at": _now(),
                }
            )
        try:
            _write_subtitles_state(project_id, state)
        except Exception:  # noqa: BLE001, S110 - never let bookkeeping kill the job thread
            pass

    @app.post("/api/projects/{project_id}/subtitles")
    def generate_subtitles(project_id: str, payload: SubtitleRequest) -> dict[str, Any]:
        project = store.read(project_id)
        if not project.get("plan"):
            raise HTTPException(status_code=409, detail="Planul nu este încă generat.")
        if _is_montage_plan(project.get("plan")):
            raise HTTPException(
                status_code=409,
                detail=(
                    "Montajul nu are subtitrări. Randă montajul, apoi încarcă videoul "
                    "în fluxul Adaugă Subtitrare."
                ),
            )
        if project.get("status") in BUSY_STATUSES:
            raise HTTPException(
                status_code=409,
                detail="Randarea este în curs. Așteaptă finalizarea ei înainte de subtitrări.",
            )
        current = project.get("subtitles") or {}
        if current.get("status") == "running":
            raise HTTPException(status_code=409, detail="Subtitrările se generează deja.")
        try:
            style = prepare_style(
                payload.style,
                allow_missing_diacritics=payload.allow_missing_diacritics,
            )
        except FramaFluxError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        normalized = payload.model_copy(update={"style": style})
        project["subtitles"] = {
            "status": "running",
            "progress": "Pregătesc transcrierea...",
            "error": None,
            "style": style,
            "settings": normalized.model_dump(),
            "stats": None,
            "warnings": [],
            "cues": [],
            "cues_total": 0,
            "updated_at": _now(),
        }
        store.write(project)
        _start_job(_subtitles_job, project_id, normalized)
        return _public_project(project)

    def _subtitle_file(project_id: str, suffix: str) -> Path:
        project = store.read(project_id)
        state = project.get("subtitles") or {}
        if state.get("status") == "running":
            raise HTTPException(status_code=409, detail="Subtitrările se generează încă.")
        path = store.project_dir(project_id) / f"subtitles{suffix}"
        if state.get("status") != "done" or not path.is_file():
            raise HTTPException(
                status_code=404,
                detail="Subtitrările nu au fost generate. Rulează mai întâi generarea din pasul Plan.",
            )
        return path

    def _subtitle_response(project_id: str, suffix: str, media_type: str) -> Response:
        project = store.read(project_id)
        path = _subtitle_file(project_id, suffix)
        slug = slugify(((project.get("plan") or {}).get("project") or {}).get("name")) or "framaflux"
        headers: dict[str, str] = {}
        if suffix != ".json":
            headers["Content-Disposition"] = f'attachment; filename="{slug}_subtitrari{suffix}"'
        return Response(content=path.read_bytes(), media_type=media_type, headers=headers)

    @app.get("/api/projects/{project_id}/subtitles.ass")
    def subtitles_ass(project_id: str) -> Response:
        return _subtitle_response(project_id, ".ass", "text/x-ssa; charset=utf-8")

    @app.get("/api/projects/{project_id}/subtitles.srt")
    def subtitles_srt(project_id: str) -> Response:
        return _subtitle_response(project_id, ".srt", "application/x-subrip; charset=utf-8")

    @app.get("/api/projects/{project_id}/subtitles.json")
    def subtitles_json(project_id: str) -> Response:
        return _subtitle_response(project_id, ".json", "application/json; charset=utf-8")

    def _plan_overlay(project_id: str) -> tuple[dict[str, Any], Path]:
        project = store.read(project_id)
        plan = project.get("plan")
        if not plan:
            raise HTTPException(status_code=409, detail="Planul nu este încă generat.")
        if _is_montage_plan(plan):
            raise HTTPException(
                status_code=409,
                detail="Montajul nu are strat de subtitrare. Folosește fluxul Adaugă Subtitrare.",
            )
        subs = project.get("subtitles") or {}
        if subs.get("status") != "done":
            raise HTTPException(
                status_code=409,
                detail="Generează întâi subtitrările, apoi poți exporta stratul lor.",
            )
        ass_path = store.project_dir(project_id) / "subtitles.ass"
        if not ass_path.is_file():
            raise HTTPException(status_code=404, detail="Fișierul ASS lipsește; regenerează subtitrările.")
        overlay = _make_overlay(
            ass_path,
            store.project_dir(project_id) / "subtitles_overlay.mov",
            width=int(plan["project"]["width"]),
            height=int(plan["project"]["height"]),
            fps=int(plan["project"]["fps"]),
            duration=float(plan["timeline"]["duration"]),
        )
        return project, overlay

    @app.get("/api/projects/{project_id}/overlay.mov")
    def project_overlay_mov(project_id: str) -> FileResponse:
        """Transparent subtitle track for the montage (drop it on V2 in Premiere)."""
        project, overlay = _plan_overlay(project_id)
        name = slugify(((project.get("plan") or {}).get("project") or {}).get("name"))
        return FileResponse(
            overlay,
            media_type="video/quicktime",
            filename=f"{name}_strat_subtitrare.mov",
        )

    @app.get("/api/projects/{project_id}/premiere-overlay.xml")
    def project_premiere_overlay(project_id: str) -> Response:
        """FCP7 XML of the montage with the subtitle layer already on V2."""
        project, overlay = _plan_overlay(project_id)
        try:
            xml_text = build_fcp7_xml(project["plan"], overlay=overlay)
        except FramaFluxError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        name = slugify(((project.get("plan") or {}).get("project") or {}).get("name"))
        return Response(
            content=xml_text,
            media_type="application/xml; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}_cu_strat.xml"'},
        )

    def _render_job(
        project_id: str,
        subtitles: Path | None = None,
        effects: dict[str, Any] | None = None,
    ) -> None:
        try:
            project = store.read(project_id)
            if effects:
                project["progress"] = (
                    "Randare video cu FFmpeg (subtitrări arse) + efecte HyperFrames..."
                    if subtitles is not None
                    else "Randare video cu FFmpeg + efecte HyperFrames..."
                )
            else:
                project["progress"] = (
                    "Randare video cu FFmpeg (subtitrări arse)..."
                    if subtitles is not None
                    else "Randare video cu FFmpeg..."
                )
            store.write(project)
            output = store.project_dir(project_id) / "output.mp4"
            if effects:
                result = render_plan(
                    project["plan"], output, subtitles=subtitles, effects=effects
                )
            else:
                result = render_plan(project["plan"], output, subtitles=subtitles)
            project["progress"] = "Verificare output..."
            store.write(project)
            report = verify_video(output, project["plan"])
            write_json(store.project_dir(project_id) / "verify.json", report)
            effect_info = result.get("effects")
            project["result"] = {
                "output": str(output),
                "elapsed_seconds": result["elapsed_seconds"],
                "size_bytes": result["size_bytes"],
                "report": report,
                "subtitles": result.get("subtitles"),
                "effects": (
                    {key: effect_info.get(key) for key in ("active", "project", "cues")}
                    if effect_info
                    else None
                ),
            }
            if effect_info and effect_info.get("project"):
                project["effects"] = {
                    "status": "done",
                    "project": effect_info.get("project"),
                    "active": effect_info.get("active"),
                    "options": effect_info.get("options"),
                    "cues": effect_info.get("cues") or [],
                    "updated_at": _now(),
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

    def _run_queued_render(job: dict[str, Any]) -> None:
        """Queue worker body: restore the account, then run the usual render job."""
        user = cloud_accounts.get(str(job.get("user_id"))) if cloud_accounts else None
        token = _CURRENT_USER.set(user)
        try:
            payload = job.get("payload") or {}
            subtitles = Path(payload["subtitles"]) if payload.get("subtitles") else None
            _render_job(str(job.get("project_id")), subtitles, payload.get("effects") or None)
            project = store.read(str(job.get("project_id")))
            if project.get("status") == STATUS_ERROR:
                raise FramaFluxError(project.get("error") or "Randarea din coadă a eșuat.")
        finally:
            _CURRENT_USER.reset(token)

    if studio_mode == "cloud":
        try:
            render_slots = max(1, int(os.environ.get("FRAMAFLUX_CLOUD_RENDER_SLOTS", "1") or 1))
        except ValueError:
            render_slots = 1
        cloud_queue = RenderQueue(
            root / "cloud" / "queue", _run_queued_render, slots=render_slots
        )
    app.state.queue = cloud_queue

    @app.post("/api/projects/{project_id}/render")
    def render(project_id: str, payload: RenderRequest | None = None) -> dict[str, Any]:
        project = store.read(project_id)
        if not project.get("plan"):
            raise HTTPException(status_code=409, detail="Planul nu este încă generat.")
        if project.get("status") in BUSY_STATUSES:
            raise HTTPException(status_code=409, detail="Randarea este deja în curs.")
        montage = _is_montage_plan(project.get("plan"))
        subs = project.get("subtitles") or {}
        if not montage and subs.get("status") == "running":
            raise HTTPException(
                status_code=409,
                detail="Subtitrările se generează încă. Așteaptă finalizarea înainte de randare.",
            )
        burn = (not montage) and (True if payload is None else payload.burn_subtitles)
        subtitle_file: Path | None = None
        if burn and subs.get("status") == "done" and (subs.get("stats") or {}).get("cues"):
            candidate = store.project_dir(project_id) / "subtitles.ass"
            if candidate.is_file():
                subtitle_file = candidate
        effects_payload: dict[str, Any] | None = None
        if payload is not None and payload.effects is not None:
            try:
                normalized_effects = normalize_effects(payload.effects)
            except FramaFluxError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            if montage and normalized_effects["enabled"] and active_effects(normalized_effects):
                raise HTTPException(
                    status_code=422,
                    detail=(
                        "Montajul nu suportă efecte HyperFrames. "
                        "Folosește Slideshow pentru efecte sau Adaugă Subtitrare pentru subtitrări."
                    ),
                )
            if normalized_effects["enabled"]:
                if not active_effects(normalized_effects):
                    raise HTTPException(
                        status_code=422,
                        detail=(
                            "Niciun efect activat. Activează cel puțin unul dintre: "
                            "flash, zoom, title, tranziții."
                        ),
                    )
                if not hyperframes_available():
                    raise HTTPException(
                        status_code=503,
                        detail=(
                            "HyperFrames CLI nu este disponibil. Instalează Node.js 22.19+ "
                            "și rulează `npx hyperframes --version`."
                        ),
                    )
                effects_payload = normalized_effects
        project["error"] = None
        project["result"] = None
        project["effects"] = None
        active = active_effects(effects_payload) if effects_payload else []
        if cloud_queue is not None:
            user_id = _current_user_id()
            if user_id is None:
                raise HTTPException(status_code=401, detail="Autentificare necesară.")
            job = cloud_queue.submit(
                user_id,
                project_id,
                payload={
                    "subtitles": str(subtitle_file) if subtitle_file else None,
                    "effects": effects_payload,
                },
            )
            project["status"] = STATUS_QUEUED
            project["progress"] = f"În coadă la randare (poziția {job['position']})..."
            store.write(project)
            return {
                "id": project_id,
                "status": STATUS_QUEUED,
                "position": job["position"],
                "job_id": job["id"],
                "burn_subtitles": subtitle_file is not None,
                "effects": active,
            }

        project["status"] = STATUS_RENDERING
        if effects_payload:
            project["progress"] = (
                "Pornire FFmpeg (subtitrări arse) + efecte HyperFrames..."
                if subtitle_file
                else "Pornire FFmpeg + efecte HyperFrames..."
            )
        else:
            project["progress"] = (
                "Pornire FFmpeg (cu subtitrări arse)..." if subtitle_file else "Pornire FFmpeg..."
            )
        store.write(project)
        _start_job(_render_job, project_id, subtitle_file, effects_payload)
        return {
            "id": project_id,
            "status": STATUS_RENDERING,
            "burn_subtitles": subtitle_file is not None,
            "effects": active,
        }

    def _rendered_output(project: dict[str, Any]) -> Path:
        if project.get("status") in BUSY_STATUSES:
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

    @app.post("/api/projects/{project_id}/effects")
    def generate_effects(
        project_id: str, payload: EffectsRequest | None = None
    ) -> dict[str, Any]:
        """Build the editable HyperFrames project for an already rendered video."""
        project = store.read(project_id)
        plan = project.get("plan")
        if not plan:
            raise HTTPException(status_code=409, detail="Planul nu este încă generat.")
        if _is_montage_plan(plan):
            raise HTTPException(
                status_code=409,
                detail=(
                    "Montajul nu suportă efecte HyperFrames. "
                    "Folosește Slideshow pentru efecte."
                ),
            )
        if project.get("status") in BUSY_STATUSES:
            raise HTTPException(
                status_code=409,
                detail="Randarea este în curs. Așteaptă finalizarea ei înainte de efecte.",
            )
        result = project.get("result") or {}
        base_video = Path(str(result.get("output") or ""))
        if not base_video.is_file():
            raise HTTPException(
                status_code=409,
                detail="Randează întâi videoul (fără efecte) pentru a genera proiectul HyperFrames.",
            )
        raw = dict((payload.effects if payload else {}) or {})
        raw.setdefault("enabled", True)
        try:
            normalized = normalize_effects(raw)
        except FramaFluxError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if not active_effects(normalized):
            raise HTTPException(
                status_code=422,
                detail=(
                    "Niciun efect activat. Activează cel puțin unul dintre: "
                    "flash, zoom, title, tranziții."
                ),
            )
        slug = (plan.get("project") or {}).get("slug") or "montaj"
        directory = store.project_dir(project_id) / f"{slug}_efecte"
        try:
            summary = build_hyperframes_project(plan, base_video, directory, normalized)
        except FramaFluxError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        project["effects"] = {
            "status": "done",
            "project": summary["project"],
            "active": summary["active"],
            "options": summary["options"],
            "cues": summary["cues"],
            "updated_at": _now(),
        }
        store.write(project)
        return _public_project(project)

    def _effects_file(project_id: str, filename: str) -> Path:
        project = store.read(project_id)
        state = project.get("effects") or {}
        directory = Path(str(state.get("project") or ""))
        path = directory / filename
        if state.get("status") != "done" or not path.is_file():
            raise HTTPException(
                status_code=404,
                detail="Proiectul HyperFrames nu a fost generat.",
            )
        return path

    @app.get("/api/projects/{project_id}/effects.json")
    def effects_json(project_id: str) -> Response:
        path = _effects_file(project_id, "effects.json")
        return Response(
            content=path.read_bytes(),
            media_type="application/json; charset=utf-8",
        )

    @app.get("/api/projects/{project_id}/effects.html")
    def effects_html(project_id: str) -> Response:
        path = _effects_file(project_id, "index.html")
        return Response(
            content=path.read_bytes(),
            media_type="text/html; charset=utf-8",
        )

    @app.get("/api/projects/{project_id}/verify")
    def verification(project_id: str) -> dict[str, Any]:
        project = store.read(project_id)
        result = project.get("result") or {}
        if result.get("report"):
            return result["report"]
        path = store.project_dir(project_id) / "verify.json"
        if path.is_file():
            return json.loads(_read_text(path))
        raise HTTPException(status_code=404, detail="Raportul nu este disponibil.")

    @app.get("/api/projects/{project_id}/plan")
    def plan_file(project_id: str) -> dict[str, Any]:
        project = store.read(project_id)
        plan = project.get("plan")
        if not plan:
            raise HTTPException(status_code=404, detail="Planul nu este disponibil.")
        return plan

    # ── Final-video (BT) subtitles: no timeline, no plan, source untouched ──

    @app.get("/api/final/projects")
    def list_final_projects() -> dict[str, Any]:
        return {"projects": final_store.list()}

    @app.post("/api/final/uploads")
    async def upload_final_video(file: Annotated[UploadFile, File()]) -> dict[str, Any]:
        original = _safe_filename(file.filename)
        if Path(original).suffix.casefold() not in VIDEO_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"Fișierul {original} nu este un format video acceptat.",
            )
        upload_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
        upload_dir = final_store.uploads / upload_id
        upload_dir.mkdir(parents=True, exist_ok=True)
        target = upload_dir / original
        size = 0
        limit = MAX_UPLOAD_MB * 1024 * 1024
        try:
            with target.open("wb") as out:
                while chunk := await file.read(1024 * 1024):
                    size += len(chunk)
                    if size > limit:
                        raise HTTPException(
                            status_code=413,
                            detail=f"Uploadul depășește limita de {MAX_UPLOAD_MB} MB.",
                        )
                    out.write(chunk)
            meta = {
                "upload_id": upload_id,
                "created_at": _now(),
                "file": target.name,
                "path": str(target.resolve()),
                "size_bytes": size,
            }
            write_json(upload_dir / "meta.json", meta)
            return {"upload_id": upload_id, "filename": target.name, "size_bytes": size}
        except Exception:
            shutil.rmtree(upload_dir, ignore_errors=True)
            raise
        finally:
            await file.close()

    @app.post("/api/final/projects")
    def create_final_project(payload: FinalProjectRequest) -> dict[str, Any]:
        if payload.upload_id:
            meta = final_store.upload_meta(payload.upload_id)
            video_path = Path(meta["path"]).resolve()
            source_mode = "upload"
        elif payload.video:
            if studio_mode != "local":
                raise HTTPException(
                    status_code=403,
                    detail="Modul cloud nu permite accesul la fișiere locale; încarcă videoul.",
                )
            video_path = _clean_path(payload.video)
            source_mode = "local"
        else:
            raise HTTPException(
                status_code=400, detail="Alege un video local sau încarcă un fișier video."
            )
        if not video_path.is_file():
            raise HTTPException(status_code=400, detail=f"Videoul final nu există: {video_path}")
        if video_path.suffix.casefold() not in VIDEO_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"Formatul {video_path.suffix or '?'} nu este un video acceptat.",
            )
        try:
            info = probe_clip(video_path)
        except FramaFluxError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        project_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
        default_label = suggest_output_label(video_path)
        requested = (payload.name or "").strip()
        label = safe_output_name(requested, default_label) if requested else default_label
        outputs = output_names(video_path, label)
        project = {
            "id": project_id,
            "kind": "final",
            "created_at": _now(),
            "updated_at": _now(),
            "status": "ready",
            "source_mode": source_mode,
            "video": {
                "file": video_path.name,
                "path": str(video_path),
                "duration": info["duration"],
                "width": info["width"],
                "height": info["height"],
                "fps": info["fps"],
                "has_audio": bool(info.get("has_audio")),
                "size_bytes": int(info.get("size_bytes") or video_path.stat().st_size),
            },
            "name": outputs["label"],
            "outputs": outputs,
            "text": "",
            "text_source": "none",
            "transcript": None,
            "subtitles": None,
            "render": None,
        }
        final_store.write(project)
        return _final_public(project)

    @app.get("/api/final/projects/{project_id}")
    def get_final_project(project_id: str) -> dict[str, Any]:
        return _final_public(final_store.read(project_id))

    @app.put("/api/final/projects/{project_id}/pin")
    def pin_final_project(project_id: str, payload: PinRequest) -> dict[str, Any]:
        def mutate(state: dict[str, Any]) -> dict[str, Any]:
            state["pinned"] = payload.pinned
            return state

        final_store.update(project_id, mutate)
        return {"id": project_id, "pinned": payload.pinned}

    @app.delete("/api/final/projects/{project_id}")
    def delete_final_project(project_id: str) -> dict[str, Any]:
        project = final_store.read(project_id)
        running = _final_running(project)
        if running:
            raise HTTPException(
                status_code=409,
                detail=f"{running[0]} este în curs; așteaptă finalizarea înainte de ștergere.",
            )
        directory = final_store.project_dir(project_id)
        try:
            shutil.rmtree(directory)
        except OSError as exc:
            raise HTTPException(
                status_code=500, detail=f"Nu pot șterge proiectul final: {exc}"
            ) from exc
        return {"deleted": project_id}

    @app.patch("/api/final/projects/{project_id}")
    def update_final_project(project_id: str, payload: FinalTextRequest) -> dict[str, Any]:
        current = final_store.read(project_id)
        _final_not_busy(current)

        def mutate(project: dict[str, Any]) -> dict[str, Any]:
            source_path = Path(project["video"]["path"])
            if payload.name is not None:
                requested = payload.name.strip()
                label = (
                    safe_output_name(requested, suggest_output_label(source_path))
                    if requested
                    else suggest_output_label(source_path)
                )
                project["outputs"] = output_names(source_path, label)
                project["name"] = project["outputs"]["label"]
            if payload.text is not None:
                new_text = _normalize_final_text(payload.text)
                if new_text != (project.get("text") or ""):
                    project["text"] = new_text
                    project["text_source"] = "manual" if new_text.strip() else "none"
                    for key in ("subtitles", "render"):
                        state = project.get(key)
                        if isinstance(state, dict) and state.get("status") == "done":
                            state["stale"] = True
            return project

        return _final_public(final_store.update(project_id, mutate))

    @app.get("/api/final/projects/{project_id}/preview.png")
    def final_preview_frame(project_id: str, t: float = 0.0) -> Response:
        """One frame of the source video with the *current* ASS burned on top.

        Lets the user see the subtitle style, text and timing before burning
        (or downloading) the whole MP4.
        """
        project = final_store.read(project_id)
        if _final_running(project):
            raise HTTPException(
                status_code=409, detail="Un job rulează; previzualizarea e disponibilă după el."
            )
        video_info = project.get("video") or {}
        source = Path(str(video_info.get("path") or ""))
        if not source.is_file():
            raise HTTPException(status_code=404, detail="Videoul sursă nu mai este disponibil.")
        duration = float(video_info.get("duration") or 0.0)
        moment = max(0.0, min(float(t), max(0.0, duration - 0.05)))
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise HTTPException(status_code=503, detail="FFmpeg nu este disponibil.")
        filters: list[str] = []
        ass_path = final_store.project_dir(project_id) / "subtitrari.ass"
        if ass_path.is_file():
            filters.append(f"ass={ffmpeg_filter_path(ass_path)}")
        if not filters:
            filters.append("null")
        cmd = [
            ffmpeg,
            "-v",
            "error",
            "-ss",
            f"{moment:.3f}",
            "-i",
            str(source),
            "-frames:v",
            "1",
            "-vf",
            ",".join(filters),
            "-f",
            "image2pipe",
            "-vcodec",
            "png",
            "-",
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=120, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            raise HTTPException(
                status_code=500, detail=f"Previzualizarea a eșuat: {exc}"
            ) from exc
        if proc.returncode != 0 or not proc.stdout:
            detail = (proc.stderr or b"").decode("utf-8", "replace").strip().splitlines()[-1:]
            raise HTTPException(
                status_code=500,
                detail=f"Previzualizarea a eșuat: {detail[0] if detail else 'fără detalii'}",
            )
        return Response(content=proc.stdout, media_type="image/png")

    def _rewrite_final_captions(
        project_id: str,
        project: dict[str, Any],
        cues: list[dict[str, Any]],
        style: dict[str, Any],
        *,
        edited: bool = False,
        regrouped: bool = False,
    ) -> dict[str, Any]:
        """Write ASS/SRT/JSON for new captions and mark the burned MP4 stale."""
        video = project.get("video") or {}
        subs = project.get("subtitles") or {}
        stats = dict(subs.get("stats") or {})
        stats.update(
            {
                "cues": len(cues),
                "words": sum(len(cue.get("words") or []) for cue in cues),
                "font": style.get("font"),
                "highlight_mode": style.get("highlight_mode"),
            }
        )
        if edited:
            stats["edited"] = True
        if regrouped:
            stats["regrouped"] = True
        outputs = project.get("outputs") or {}
        try:
            write_subtitle_bundle(
                final_store.project_dir(project_id) / "subtitrari",
                cues,
                style,
                name=str(outputs.get("label") or project.get("name") or "final"),
                width=int(video.get("width") or 1920),
                height=int(video.get("height") or 1080),
                fps=round(float(video.get("fps") or 30)) or 30,
                source="manual" if edited else "regrouped",
                model=str(stats.get("model") or ""),
                language=str(stats.get("language") or ""),
                stats=stats,
                warnings=[],
            )
        except FramaFluxError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        def mutate(state: dict[str, Any]) -> dict[str, Any]:
            current = state.get("subtitles") or {}
            update: dict[str, Any] = {
                "cues": cues,
                "cues_total": len(cues),
                "style": style,
                "stats": stats,
                "stale": False,
                "updated_at": _now(),
            }
            if edited:
                update["edited_at"] = _now()
            if regrouped:
                update["regrouped_at"] = _now()
            current.update(update)
            state["subtitles"] = current
            render_state = state.get("render")
            if isinstance(render_state, dict) and render_state.get("status") == "done":
                render_state["stale"] = True
            return state

        return _final_public(final_store.update(project_id, mutate))

    @app.patch("/api/final/projects/{project_id}/subtitles")
    def edit_final_subtitles(project_id: str, payload: FinalCuesRequest) -> dict[str, Any]:
        """Rewrite ASS/SRT/JSON from manually corrected text and timings."""
        project = final_store.read(project_id)
        _final_not_busy(project)
        subs = project.get("subtitles") or {}
        if subs.get("status") != "done":
            raise HTTPException(
                status_code=409,
                detail="Generează întâi subtitrările, apoi corectează-le.",
            )
        video = project.get("video") or {}
        duration = float(video.get("duration") or 0.0)
        style = subs.get("style") or {}
        if payload.style is not None:
            try:
                style = prepare_style(
                    payload.style,
                    allow_missing_diacritics=payload.allow_missing_diacritics,
                )
            except FramaFluxError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        try:
            cues = edit_cues(
                [cue.model_dump() for cue in payload.cues],
                subs.get("cues") or [],
                duration or None,
            )
        except FramaFluxError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _rewrite_final_captions(project_id, project, cues, style, edited=True)

    @app.post("/api/final/projects/{project_id}/subtitles/regroup")
    def regroup_final_subtitles(project_id: str) -> dict[str, Any]:
        """Re-split saved captions after sentence ends, keeping word timings."""
        project = final_store.read(project_id)
        _final_not_busy(project)
        subs = project.get("subtitles") or {}
        if subs.get("status") != "done":
            raise HTTPException(
                status_code=409, detail="Generează întâi subtitrările, apoi reîmparte-le."
            )
        style = subs.get("style") or {}
        cues = regroup_cues(subs.get("cues") or [], style)
        if not cues:
            raise HTTPException(status_code=422, detail="Nu am ce reîmpărți pe propoziții.")
        return _rewrite_final_captions(project_id, project, cues, style, regrouped=True)

    @app.post("/api/final/projects/{project_id}/transcribe")
    def transcribe_final_project(
        project_id: str, payload: FinalTranscribeRequest
    ) -> dict[str, Any]:
        project = final_store.read(project_id)
        _final_not_busy(project)
        try:
            normalize_language(payload.language)
        except FramaFluxError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        state = {
            "status": "running",
            "progress": "Pregătesc transcrierea locală (Whisper)...",
            "error": None,
            "settings": payload.model_dump(),
            "stats": None,
            "warnings": [],
            "cues": [],
            "cues_total": 0,
            "text": "",
            "updated_at": _now(),
        }

        def start(project_state: dict[str, Any]) -> dict[str, Any]:
            project_state["status"] = "transcribing"
            project_state["transcript"] = state
            return project_state

        updated = final_store.update(project_id, start)
        _start_job(_final_transcribe_job, final_store, project_id, payload)
        return _final_public(updated)

    @app.post("/api/final/projects/{project_id}/subtitles")
    def build_final_project_subtitles(
        project_id: str, payload: FinalSubtitlesRequest
    ) -> dict[str, Any]:
        project = final_store.read(project_id)
        _final_not_busy(project)
        try:
            lang = normalize_language(payload.language)
            style = prepare_style(
                payload.style, allow_missing_diacritics=payload.allow_missing_diacritics
            )
        except FramaFluxError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        text_value = (
            _normalize_final_text(payload.text)
            if payload.text is not None
            else str(project.get("text") or "")
        )
        state = {
            "status": "running",
            "progress": "Transcriu vorbirea local (Whisper) și aliniez textul...",
            "error": None,
            "style": style,
            "settings": payload.model_dump(exclude={"text", "style"}),
            "stats": None,
            "warnings": [],
            "cues": [],
            "cues_total": 0,
            "stale": False,
            "updated_at": _now(),
        }

        def start(project_state: dict[str, Any]) -> dict[str, Any]:
            project_state["status"] = "subtitling"
            project_state["subtitles"] = state
            if payload.text is not None:
                project_state["text"] = text_value
                project_state["text_source"] = "manual" if text_value.strip() else "none"
            return project_state

        updated = final_store.update(project_id, start)
        _start_job(_final_subtitles_job, final_store, project_id, payload, lang, text_value)
        return _final_public(updated)

    @app.post("/api/final/projects/{project_id}/render")
    def render_final_project(
        project_id: str, payload: FinalRenderRequest | None = None
    ) -> dict[str, Any]:
        request = payload or FinalRenderRequest()
        project = final_store.read(project_id)
        _final_not_busy(project)
        subs = project.get("subtitles") or {}
        if subs.get("status") != "done" or not (subs.get("stats") or {}).get("cues"):
            raise HTTPException(
                status_code=409,
                detail="Generează mai întâi subtitrările (cu cel puțin un cuvânt rostit).",
            )
        if subs.get("stale"):
            raise HTTPException(
                status_code=409,
                detail=(
                    "Textul s-a schimbat după generarea subtitrărilor; "
                    "regenerează-le înainte de ardere."
                ),
            )
        out_dir = final_store.project_dir(project_id)
        ass_path = out_dir / "subtitrari.ass"
        if not ass_path.is_file():
            raise HTTPException(
                status_code=409, detail="Fișierul .ass lipsește; regenerează subtitrările."
            )
        output = out_dir / "final_subtitrari.mp4"
        try:
            if output.is_file():
                output.unlink()
        except OSError:
            pass
        state = {
            "status": "running",
            "progress": "Ard subtitrările în video nou cu FFmpeg...",
            "error": None,
            "result": None,
            "stale": False,
            "updated_at": _now(),
        }

        def start(project_state: dict[str, Any]) -> dict[str, Any]:
            project_state["status"] = "rendering"
            project_state["render"] = state
            return project_state

        updated = final_store.update(project_id, start)
        _start_job(_final_render_job, final_store, project_id, request)
        return _final_public(updated)

    def _final_draft_response(project_id: str, suffix: str, media_type: str) -> Response:
        project = final_store.read(project_id)
        state = project.get("transcript") or {}
        if state.get("status") == "running":
            raise HTTPException(status_code=409, detail="Transcrierea este încă în curs.")
        path = final_store.project_dir(project_id) / f"transcriere{suffix}"
        if state.get("status") != "done" or not path.is_file():
            raise HTTPException(
                status_code=404,
                detail="Draftul nu este disponibil. Rulează transcrierea locală mai întâi.",
            )
        outputs = project.get("outputs") or {}
        ext = suffix.lstrip(".")
        if ext == "txt":
            name = outputs.get("draft_txt") or f"transcriere{suffix}"
        else:
            stem = outputs.get("draft_stem") or "transcriere"
            name = f"{stem}.{ext}"
        headers = {} if suffix == ".json" else _attachment_headers(str(name))
        return Response(content=path.read_bytes(), media_type=media_type, headers=headers)

    @app.get("/api/final/projects/{project_id}/draft.txt")
    def final_draft_txt(project_id: str) -> Response:
        return _final_draft_response(project_id, ".txt", "text/plain; charset=utf-8")

    @app.get("/api/final/projects/{project_id}/draft.srt")
    def final_draft_srt(project_id: str) -> Response:
        return _final_draft_response(project_id, ".srt", "application/x-subrip; charset=utf-8")

    @app.get("/api/final/projects/{project_id}/draft.ass")
    def final_draft_ass(project_id: str) -> Response:
        return _final_draft_response(project_id, ".ass", "text/x-ssa; charset=utf-8")

    @app.get("/api/final/projects/{project_id}/draft.json")
    def final_draft_json(project_id: str) -> Response:
        return _final_draft_response(project_id, ".json", "application/json; charset=utf-8")

    def _final_subtitle_response(project_id: str, ext: str, media_type: str) -> Response:
        project = final_store.read(project_id)
        state = project.get("subtitles") or {}
        if state.get("status") == "running":
            raise HTTPException(status_code=409, detail="Subtitrările se generează încă.")
        path = final_store.project_dir(project_id) / f"subtitrari.{ext}"
        if state.get("status") != "done" or not path.is_file():
            raise HTTPException(
                status_code=404,
                detail="Subtitrările nu au fost generate. Rulează generarea mai întâi.",
            )
        outputs = project.get("outputs") or {}
        name = outputs.get(ext) or f"subtitrari.{ext}"
        headers = {} if ext == "json" else _attachment_headers(str(name))
        return Response(content=path.read_bytes(), media_type=media_type, headers=headers)

    @app.get("/api/final/projects/{project_id}/subtitles.ass")
    def final_subtitles_ass(project_id: str) -> Response:
        return _final_subtitle_response(project_id, "ass", "text/x-ssa; charset=utf-8")

    @app.get("/api/final/projects/{project_id}/subtitles.srt")
    def final_subtitles_srt(project_id: str) -> Response:
        return _final_subtitle_response(project_id, "srt", "application/x-subrip; charset=utf-8")

    @app.get("/api/final/projects/{project_id}/subtitles.json")
    def final_subtitles_json(project_id: str) -> Response:
        return _final_subtitle_response(project_id, "json", "application/json; charset=utf-8")

    @app.get("/api/final/projects/{project_id}/premiere.xml")
    def final_premiere_xml(project_id: str) -> Response:
        """FCP7 XML of the final video with one marker per subtitle cue."""
        project = final_store.read(project_id)
        video = project.get("video") or {}
        source = Path(str(video.get("path") or ""))
        if not source.is_file():
            raise HTTPException(status_code=404, detail="Videoul sursă nu mai este disponibil.")
        subs = project.get("subtitles") or {}
        cues = subs.get("cues") or []
        try:
            xml_text = build_final_fcp7_xml(
                source,
                name=str(project.get("name") or source.stem),
                width=int(video.get("width") or 1920),
                height=int(video.get("height") or 1080),
                fps=round(float(video.get("fps") or 30)) or 30,
                duration=float(video.get("duration") or 0),
                cues=cues,
                audio_info=probe_clip_audio(source),
            )
        except FramaFluxError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        name = slugify(str(project.get("name") or source.stem)) + ".xml"
        return Response(
            content=xml_text,
            media_type="application/xml; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    def _overlay_for(project_id: str, project: dict[str, Any]) -> Path:
        """Transparent subtitle layer (ProRes 4444), cached by ASS freshness."""
        project_dir = final_store.project_dir(project_id)
        ass_path = project_dir / "subtitrari.ass"
        if not ass_path.is_file():
            raise HTTPException(status_code=409, detail="Generează întâi subtitrările.")
        video = project.get("video") or {}
        return _make_overlay(
            ass_path,
            project_dir / "subtitrari_overlay.mov",
            width=int(video.get("width") or 1080),
            height=int(video.get("height") or 1920),
            fps=round(float(video.get("fps") or 30)) or 30,
            duration=float(video.get("duration") or 0),
        )

    @app.get("/api/final/projects/{project_id}/overlay.mov")
    def final_overlay_mov(project_id: str) -> FileResponse:
        """Transparent subtitle track (ProRes 4444 + alpha) to drop on V2."""
        project = final_store.read(project_id)
        if _final_running(project):
            raise HTTPException(
                status_code=409, detail="Un job rulează; previzualizarea e disponibilă după el."
            )
        path = _overlay_for(project_id, project)
        outputs = project.get("outputs") or {}
        return FileResponse(
            path,
            media_type="video/quicktime",
            filename=f"{outputs.get('label') or 'final'}_strat_subtitrare.mov",
        )

    @app.get("/api/final/projects/{project_id}/premiere-overlay.xml")
    def final_premiere_overlay_xml(project_id: str) -> Response:
        """FCP7 XML with V1 video, V2 transparent subtitle layer and A1 audio."""
        project = final_store.read(project_id)
        video = project.get("video") or {}
        source = Path(str(video.get("path") or ""))
        if not source.is_file():
            raise HTTPException(status_code=404, detail="Videoul sursă nu mai este disponibil.")
        if _final_running(project):
            raise HTTPException(status_code=409, detail="Un job rulează; reîncearcă după el.")
        overlay = _overlay_for(project_id, project)
        subs = project.get("subtitles") or {}
        label = str((project.get("outputs") or {}).get("label") or project.get("name") or source.stem)
        try:
            xml_text = build_final_fcp7_xml(
                source,
                name=label,
                width=int(video.get("width") or 1920),
                height=int(video.get("height") or 1080),
                fps=round(float(video.get("fps") or 30)) or 30,
                duration=float(video.get("duration") or 0),
                cues=subs.get("cues") or [],
                audio_info=probe_clip_audio(source),
                overlay=overlay,
            )
        except FramaFluxError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        name = slugify(label) + "_cu_strat.xml"
        return Response(
            content=xml_text,
            media_type="application/xml; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    @app.get("/api/final/projects/{project_id}/premiere.zip")
    def final_premiere_package(project_id: str) -> Response:
        """Everything Premiere needs: timeline XML, editable captions and the MP4."""
        project = final_store.read(project_id)
        video = project.get("video") or {}
        source = Path(str(video.get("path") or ""))
        if not source.is_file():
            raise HTTPException(status_code=404, detail="Videoul sursă nu mai este disponibil.")
        subs = project.get("subtitles") or {}
        outputs = project.get("outputs") or {}
        label = str(outputs.get("label") or project.get("name") or source.stem)
        try:
            xml_text = build_final_fcp7_xml(
                source,
                name=label,
                width=int(video.get("width") or 1920),
                height=int(video.get("height") or 1080),
                fps=round(float(video.get("fps") or 30)) or 30,
                duration=float(video.get("duration") or 0),
                cues=subs.get("cues") or [],
                audio_info=probe_clip_audio(source),
            )
        except FramaFluxError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        project_dir = final_store.project_dir(project_id)
        render = project.get("render") or {}
        burned = Path(str((render.get("result") or {}).get("output") or ""))
        include_burned = burned.is_file() and not render.get("stale")
        burned_xml: str | None = None
        if include_burned:
            # A second timeline that already contains the burned film (video +
            # audio with the subtitles in the image), so the package is complete
            # after burning too.
            try:
                burned_xml = build_final_fcp7_xml(
                    burned,
                    name=f"{label} subtitrat",
                    width=int(video.get("width") or 1920),
                    height=int(video.get("height") or 1080),
                    fps=round(float(video.get("fps") or 30)) or 30,
                    duration=float(video.get("duration") or 0),
                    cues=subs.get("cues") or [],
                    audio_info=probe_clip_audio(burned),
                )
            except FramaFluxError:
                burned_xml = None
        instructions = [
            "Pachet Premiere Pro - FramaFlux",
            "",
            "Fisiere:",
            f"- {label}.xml: timeline FCP7 (videoul pe V1, sunetul pe A1, un marker pe fiecare subtitrare).",
            *(
                [
                    f"- {label}_subtitrari.xml: timeline cu filmul deja subtitrat (subtitrari arse in imagine),",
                    "  pentru cand vrei doar sa montezi/vezi rezultatul.",
                ]
                if burned_xml
                else []
            ),
            f"- {label}_subtitrare.srt: subtitrarea ca captions editabile.",
            f"- {label}_subtitrare.ass: subtitrarea karaoke (pentru re-ardere cu FramaFlux).",
            (
                f"- {label}_subtitrari.mp4: videoul cu subtitrari arse."
                if include_burned
                else f"- {source.name}: videoul sursa (fara subtitrari arse)."
            ),
            "",
            "In Adobe Premiere Pro:",
            "1. File > Import (Ctrl+I) si alege fisierul .xml.",
            "   Apare o secventa: videoul pe V1, sunetul pe A1, iar sus markerii cu textul fiecarei subtitrari.",
            "   Markerii sunt repere (click = sare la momentul respectiv, dublu-click = editezi textul),",
            "   dar nu apar in imagine: nu exista captions active in formatul XML FCP7.",
            "2. File > Import si alege fisierul _subtitrare.srt.",
            "3. Trage elementul Captions rezultat pe timeline, deasupra lui V1:",
            "   Premiere creeaza pista de captions, cu textul vizibil si editabil.",
            "4. Dublu-click pe o subtitrare ca sa ii schimbi textul sau timpii.",
            "",
            "Daca vrei doar filmul gata, cu subtitrarile arse in imagine, deschide MP4-ul: nu mai e nevoie de captions.",
            "Originalele nu sunt modificate. Subtitrarea se poate corecta in FramaFlux Studio.",
        ]
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(f"{label}.xml", xml_text)
            if burned_xml:
                archive.writestr(f"{label}_subtitrari.xml", burned_xml)
            for suffix in (".ass", ".srt", ".json"):
                path = project_dir / f"subtitrari{suffix}"
                if path.is_file():
                    archive.write(path, f"{label}_subtitrare{suffix}")
            if include_burned:
                archive.write(burned, f"{label}_subtitrari.mp4")
            else:
                archive.write(source, source.name)
            archive.writestr("CITESTE.txt", "\n".join(instructions) + "\n")
        return Response(
            content=buffer.getvalue(),
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="{slugify(label)}_premiere.zip"'
            },
        )

    @app.get("/api/final/projects/{project_id}/text.txt")
    def final_text_txt(project_id: str) -> Response:
        project = final_store.read(project_id)
        outputs = project.get("outputs") or {}
        name = f"{outputs.get('label') or 'final'}.txt"
        text = str(project.get("text") or "")
        return Response(
            content=(text + "\n") if text else "",
            media_type="text/plain; charset=utf-8",
            headers=_attachment_headers(name),
        )

    @app.get("/api/final/projects/{project_id}/source")
    def final_source_video(project_id: str) -> FileResponse:
        project = final_store.read(project_id)
        path = Path(str((project.get("video") or {}).get("path") or ""))
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Videoul sursă nu mai este disponibil.")
        return FileResponse(path)

    def _final_rendered_output(project: dict[str, Any]) -> Path:
        render = project.get("render") or {}
        if render.get("status") == "running":
            raise HTTPException(status_code=409, detail="Randarea finală este în curs.")
        if render.get("stale"):
            raise HTTPException(
                status_code=409,
                detail="Subtitrările au fost corectate după ardere; re-arde MP4-ul.",
            )
        result = render.get("result") or {}
        output = Path(str(result.get("output") or ""))
        if render.get("status") != "done" or not result.get("output") or not output.is_file():
            raise HTTPException(
                status_code=404,
                detail="Videoul cu subtitrări nu este disponibil. Rulează arderea mai întâi.",
            )
        return output

    @app.get("/api/final/projects/{project_id}/video")
    def final_rendered_video(project_id: str) -> FileResponse:
        project = final_store.read(project_id)
        output = _final_rendered_output(project)
        return FileResponse(output, media_type="video/mp4")

    @app.get("/api/final/projects/{project_id}/download")
    def final_rendered_download(project_id: str) -> FileResponse:
        project = final_store.read(project_id)
        output = _final_rendered_output(project)
        outputs = project.get("outputs") or {}
        name = str(outputs.get("video") or "final_subtitrari.mp4")
        return FileResponse(output, media_type="video/mp4", filename=name)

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
    if host in ("0.0.0.0", "::"):
        try:
            lan_ips = socket.gethostbyname_ex(socket.gethostname())[2]
        except OSError:
            lan_ips = []
        lan_ips = [ip for ip in dict.fromkeys(lan_ips) if not ip.startswith("127.")]
        if lan_ips:
            print("De pe telefon (aceeași rețea Wi-Fi):")
            for ip in lan_ips:
                print(f"  http://{ip}:{port}/")
        else:
            print("De pe telefon: folosește adresa IPv4 a calculatorului din aceeași rețea.")
    if mode == "cloud":
        print(
            "Mod cloud: conturi, upload și coadă de randare. "
            "Datele fiecărui cont stau separat în studio_data/cloud/users/."
        )
    print("Oprește cu Ctrl+C.")
    try:
        uvicorn.run(app, host=host, port=port, log_level="info")
    except KeyboardInterrupt:  # pragma: no cover
        pass
    return 0
