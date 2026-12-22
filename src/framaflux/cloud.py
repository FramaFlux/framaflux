"""Cloud mode for FramaFlux Studio: accounts, bearer sessions and the render queue.

Local-first stays the default (`--mode local`). Cloud mode (`--mode cloud`) is
what `framaflux.ro` will run: every request belongs to an account, each account
gets its own data folder (projects, uploads, Whisper cache), local filesystem
paths are refused, and expensive renders go through one persisted queue instead
of starting an FFmpeg process per click.

Storage follows the same no-database MVP as the rest of the Studio: JSON files
under ``studio_data/cloud/`` (accounts, hashed session tokens, queue state),
guarded by locks and written atomically. Passwords are hashed with scrypt
(stdlib) and tokens are stored only as SHA-256 hashes.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .errors import FramaFluxError

TOKEN_TTL_DAYS = 30
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 256
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
MAX_SCRYPT_N = 2**15
QUEUE_VERSION = 1
JOB_STATUSES = ("queued", "running", "done", "error")


class CloudError(FramaFluxError):
    """A user-facing cloud error that also carries its HTTP status."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _timestamp(value: str | None) -> float:
    if not value:
        return 0.0
    try:
        return datetime.fromisoformat(value).timestamp()
    except ValueError:
        return 0.0


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        temp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        # Windows can refuse the replace while another thread reads the file.
        for attempt in range(50):
            try:
                temp.replace(path)
                break
            except PermissionError:
                if attempt == 49:
                    raise
                time.sleep(0.02)
    finally:
        if temp.exists():
            temp.unlink()


def _read_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


# --------------------------------------------------------------------------- passwords


def hash_password(password: str) -> dict[str, Any]:
    """Hash a password with scrypt and a fresh salt (stdlib, no extra deps)."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=32,
    )
    return {
        "algorithm": "scrypt",
        "n": SCRYPT_N,
        "r": SCRYPT_R,
        "p": SCRYPT_P,
        "salt": salt.hex(),
        "hash": digest.hex(),
    }


def verify_password(password: str, record: dict[str, Any] | None) -> bool:
    """Constant-time password check against a stored scrypt record."""
    if not isinstance(record, dict) or record.get("algorithm") != "scrypt":
        return False
    try:
        n = int(record.get("n") or SCRYPT_N)
        r = int(record.get("r") or SCRYPT_R)
        p = int(record.get("p") or SCRYPT_P)
        if n < 2 or n > MAX_SCRYPT_N or r < 1 or p < 1:
            return False
        expected = bytes.fromhex(str(record.get("hash") or ""))
        salt = bytes.fromhex(str(record.get("salt") or ""))
    except (TypeError, ValueError):
        return False
    if not expected or not salt:
        return False
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=len(expected)
    )
    return hmac.compare_digest(digest, expected)


def _session_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _public_user(user: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": user.get("id"),
        "email": user.get("email"),
        "name": user.get("name") or user.get("email"),
        "role": user.get("role") or "user",
        "created_at": user.get("created_at"),
    }


# --------------------------------------------------------------------------- accounts


class CloudAccounts:
    """Accounts and bearer sessions stored as JSON under ``<root>/users``."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.users = self.root / "users"
        self.sessions_path = self.root / "sessions.json"
        self.users.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    # -- users

    def _user_dir(self, user_id: str) -> Path:
        if not re.fullmatch(r"[a-f0-9]{12}", str(user_id)):
            raise CloudError("Contul nu există.", status_code=404)
        return self.users / str(user_id)

    def _user_path(self, user_id: str) -> Path:
        return self._user_dir(user_id) / "user.json"

    def get(self, user_id: str) -> dict[str, Any]:
        path = self._user_path(user_id)
        with self._lock:
            payload = _read_json(path, None)
        if not isinstance(payload, dict):
            raise CloudError("Contul nu există.", status_code=404)
        return payload

    def find_by_email(self, email: str) -> dict[str, Any] | None:
        wanted = email.strip().casefold()
        for path in self.users.glob("*/user.json"):
            payload = _read_json(path, None)
            if isinstance(payload, dict) and str(payload.get("email_key") or "") == wanted:
                return payload
        return None

    def list_users(self) -> list[dict[str, Any]]:
        items = []
        for path in self.users.glob("*/user.json"):
            payload = _read_json(path, None)
            if isinstance(payload, dict):
                items.append(_public_user(payload))
        items.sort(key=lambda item: str(item.get("created_at") or ""))
        return items

    def data_root(self, user_id: str) -> Path:
        return self._user_dir(user_id) / "data"

    def register(
        self, email: str, password: str, name: str | None = None
    ) -> tuple[dict[str, Any], str]:
        email = (email or "").strip()
        if not EMAIL_RE.fullmatch(email):
            raise CloudError("Emailul nu este valid.")
        if len(password or "") < MIN_PASSWORD_LENGTH:
            raise CloudError(
                f"Parola trebuie să aibă cel puțin {MIN_PASSWORD_LENGTH} caractere."
            )
        if len(password) > MAX_PASSWORD_LENGTH:
            raise CloudError(f"Parola poate avea cel mult {MAX_PASSWORD_LENGTH} caractere.")
        with self._lock:
            if self.find_by_email(email) is not None:
                raise CloudError("Există deja un cont cu acest email.", status_code=409)
            user = {
                "id": uuid.uuid4().hex[:12],
                "email": email,
                "email_key": email.casefold(),
                "name": (name or "").strip() or email.split("@")[0],
                "role": "user",
                "created_at": _now(),
                "password": hash_password(password),
            }
            _atomic_write_json(self._user_path(user["id"]), user)
            self.data_root(user["id"]).mkdir(parents=True, exist_ok=True)
            token = self._issue_token(user["id"])
        return _public_user(user), token

    def login(self, email: str, password: str) -> tuple[dict[str, Any], str]:
        with self._lock:
            user = self.find_by_email(email or "")
            if user is None or not verify_password(password or "", user.get("password")):
                raise CloudError("Email sau parolă greșită.", status_code=401)
            token = self._issue_token(str(user["id"]))
        return _public_user(user), token

    # -- sessions

    def _sessions(self) -> dict[str, Any]:
        payload = _read_json(self.sessions_path, {})
        return payload if isinstance(payload, dict) else {}

    def _issue_token(self, user_id: str) -> str:
        token = secrets.token_urlsafe(32)
        sessions = self._sessions()
        now = datetime.now(UTC)
        sessions[_session_hash(token)] = {
            "user_id": user_id,
            "created_at": now.isoformat(timespec="seconds"),
            "expires_at": (now + timedelta(days=TOKEN_TTL_DAYS)).isoformat(timespec="seconds"),
        }
        _atomic_write_json(self.sessions_path, sessions)
        return token

    def user_for_token(self, token: str | None) -> dict[str, Any] | None:
        if not token:
            return None
        with self._lock:
            sessions = self._sessions()
            record = sessions.get(_session_hash(token))
            if not isinstance(record, dict):
                return None
            if _timestamp(record.get("expires_at")) <= datetime.now(UTC).timestamp():
                sessions.pop(_session_hash(token), None)
                _atomic_write_json(self.sessions_path, sessions)
                return None
            try:
                return _public_user(self.get(str(record.get("user_id"))))
            except CloudError:
                return None

    def revoke(self, token: str | None) -> bool:
        if not token:
            return False
        with self._lock:
            sessions = self._sessions()
            removed = sessions.pop(_session_hash(token), None) is not None
            if removed:
                _atomic_write_json(self.sessions_path, sessions)
            return removed


# --------------------------------------------------------------------------- render queue


class RenderQueue:
    """One persisted FIFO of render jobs processed by worker threads.

    The server owns a single queue; jobs carry the account they belong to so a
    worker can switch the request context before running the render. A job's
    position is 1 + the unfinished jobs created before it, so the UI can show
    „în coadă (poziția N)”.
    """

    def __init__(
        self,
        root: str | Path,
        runner: Callable[[dict[str, Any]], None],
        *,
        slots: int = 1,
    ) -> None:
        self.root = Path(root)
        self.path = self.root / "queue.json"
        self.runner = runner
        self.slots = max(1, int(slots))
        self._condition = threading.Condition(threading.RLock())
        self._jobs: list[dict[str, Any]] = self._load()
        self._worker: threading.Thread | None = None
        self._stop = False
        with self._condition:
            self._recover()
            self._ensure_worker()

    # -- persistence

    def _load(self) -> list[dict[str, Any]]:
        payload = _read_json(self.path, {"version": QUEUE_VERSION, "jobs": []})
        jobs = payload.get("jobs") if isinstance(payload, dict) else None
        if not isinstance(jobs, list):
            return []
        return [job for job in jobs if isinstance(job, dict) and job.get("id")]

    def _save(self) -> None:
        _atomic_write_json(self.path, {"version": QUEUE_VERSION, "jobs": self._jobs})

    def _recover(self) -> None:
        """A server restart kills running renders; surface it instead of hanging."""
        changed = False
        for job in self._jobs:
            if job.get("status") in ("queued", "running"):
                job["status"] = "error"
                job["error"] = "Randarea a fost întreruptă de repornirea motorului."
                job["finished_at"] = _now()
                changed = True
        if changed:
            self._save()

    # -- views

    def _position(self, job: dict[str, Any]) -> int:
        if job.get("status") != "queued":
            return 0
        ahead = 0
        for other in self._jobs:
            if other is job:
                break
            if other.get("status") in ("queued", "running"):
                ahead += 1
        return ahead + 1

    def _view(self, job: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": job.get("id"),
            "kind": job.get("kind"),
            "project_id": job.get("project_id"),
            "status": job.get("status"),
            "position": self._position(job),
            "created_at": job.get("created_at"),
            "started_at": job.get("started_at"),
            "finished_at": job.get("finished_at"),
            "error": job.get("error"),
        }

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._condition:
            job = next((item for item in self._jobs if item.get("id") == job_id), None)
            return self._view(job) if job else None

    def jobs_for(self, user_id: str) -> list[dict[str, Any]]:
        with self._condition:
            jobs = [job for job in self._jobs if job.get("user_id") == user_id]
            return [self._view(job) for job in jobs[-30:]]

    def job_for_project(self, project_id: str) -> dict[str, Any] | None:
        with self._condition:
            job = next(
                (
                    item
                    for item in reversed(self._jobs)
                    if item.get("project_id") == project_id
                    and item.get("status") in ("queued", "running", "done", "error")
                ),
                None,
            )
            return self._view(job) if job else None

    # -- submitting

    def submit(
        self,
        user_id: str,
        project_id: str,
        *,
        kind: str = "render",
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._condition:
            job = {
                "id": uuid.uuid4().hex[:12],
                "user_id": user_id,
                "kind": kind,
                "project_id": project_id,
                "payload": payload or {},
                "status": "queued",
                "created_at": _now(),
                "started_at": None,
                "finished_at": None,
                "error": None,
            }
            self._jobs.append(job)
            self._save()
            self._ensure_worker()
            self._condition.notify_all()
            return self._view(job)

    # -- worker

    def _ensure_worker(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return
        self._worker = threading.Thread(target=self._work, name="framaflux-render-queue", daemon=True)
        self._worker.start()

    def _work(self) -> None:
        while True:
            with self._condition:
                while True:
                    if self._stop:
                        return
                    running = sum(1 for job in self._jobs if job.get("status") == "running")
                    queued = [job for job in self._jobs if job.get("status") == "queued"]
                    if queued and running < self.slots:
                        break
                    self._condition.wait(timeout=1.0)
                job = queued[0]
                job["status"] = "running"
                job["started_at"] = _now()
                self._save()
                current = dict(job)
            error: str | None = None
            try:
                self.runner(current)
            except FramaFluxError as exc:
                error = str(exc)
            except Exception as exc:  # noqa: BLE001 - a worker must never die silently
                error = f"Eroare neașteptată: {exc}"
            with self._condition:
                job["status"] = "error" if error else "done"
                job["error"] = error
                job["finished_at"] = _now()
                self._save()
                self._condition.notify_all()

    def stop(self) -> None:
        with self._condition:
            self._stop = True
            self._condition.notify_all()

    def wait_idle(self, timeout: float = 30.0) -> bool:
        """Test helper: wait until nothing is queued or running."""
        import time

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._condition:
                if not any(job.get("status") in ("queued", "running") for job in self._jobs):
                    return True
            time.sleep(0.02)
        return False
