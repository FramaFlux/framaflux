"""`framaflux doctor` — verify the local toolchain before any editing."""

from __future__ import annotations

import builtins
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import brand


def emit(*values: object) -> None:
    """Print text that is safe for the current console encoding."""
    builtins.print(*(brand.safe(str(value)) for value in values))


@dataclass(frozen=True)
class Check:
    label: str
    ok: bool
    detail: str
    required: bool = True
    hint: str | None = None


def _run(args: list[str], timeout: int = 15) -> tuple[int, str]:
    """Run a command and return (exit code, combined output)."""
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        output = (proc.stdout or "") + (proc.stderr or "")
        return proc.returncode, output.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)


def _first_line(text: str) -> str:
    return text.splitlines()[0].strip() if text else ""


def check_python() -> Check:
    version = sys.version.split()[0]
    ok = sys.version_info >= (3, 11)
    return Check("Python", ok, version, hint="Este nevoie de Python 3.11 sau mai nou.")


def check_ffmpeg() -> Check:
    exe = shutil.which("ffmpeg")
    if not exe:
        return Check("FFmpeg", False, "nu a fost găsit în PATH", hint="Instalează FFmpeg și adaugă-l în PATH.")
    code, out = _run([exe, "-version"])
    line = _first_line(out)
    match = re.search(r"ffmpeg version (\S+)", line)
    version = match.group(1) if match else line or "necunoscut"
    return Check("FFmpeg", code == 0, version, hint="Rulează `ffmpeg -version` pentru detalii.")


def check_ffprobe() -> Check:
    exe = shutil.which("ffprobe")
    if not exe:
        return Check("ffprobe", False, "nu a fost găsit în PATH", hint="Vine împreună cu FFmpeg.")
    code, out = _run([exe, "-version"])
    match = re.search(r"ffprobe version (\S+)", _first_line(out))
    version = match.group(1) if match else "necunoscut"
    return Check("ffprobe", code == 0, version, hint="Vine împreună cu FFmpeg.")


def check_x264() -> Check:
    exe = shutil.which("ffmpeg")
    if not exe:
        return Check("libx264", False, "FFmpeg lipsește", hint="Instalează un build FFmpeg complet.")
    code, out = _run([exe, "-hide_banner", "-encoders"])
    ok = code == 0 and "libx264" in out
    detail = "disponibil" if ok else "indisponibil"
    return Check("libx264", ok, detail, hint="Folosește un build FFmpeg cu encoderul libx264.")


def check_git() -> Check:
    exe = shutil.which("git")
    if not exe:
        return Check("Git", False, "nu a fost găsit în PATH", hint="Instalează Git pentru versionarea proiectului.")
    code, out = _run([exe, "--version"])
    match = re.search(r"git version (\S+)", out)
    version = match.group(1) if match else "necunoscut"
    return Check("Git", code == 0, version)


def check_node() -> Check:
    exe = shutil.which("node")
    if not exe:
        return Check(
            "Node.js",
            False,
            "nu a fost găsit",
            required=False,
            hint="Necesar pentru efectele HyperFrames (E5).",
        )
    code, out = _run([exe, "--version"])
    version = out.strip().lstrip("v")
    try:
        major, minor = (int(x) for x in version.split(".")[:2])
        ok = (major, minor) >= (22, 19)
    except ValueError:
        ok = False
    return Check(
        "Node.js",
        code == 0 and ok,
        version or "necunoscut",
        required=False,
        hint="HyperFrames cere Node.js 22.19 sau mai nou.",
    )


def check_hyperframes() -> Check:
    """HyperFrames CLI for effects (E5): installed binary, else npx."""
    exe = shutil.which("hyperframes")
    if exe:
        code, out = _run([exe, "--version"], timeout=60)
        version = _first_line(out).lstrip("v") or "necunoscut"
        return Check(
            "HyperFrames",
            code == 0,
            version,
            required=False,
            hint="Rulează `hyperframes --version` pentru detalii.",
        )
    npx = shutil.which("npx") or shutil.which("npx.cmd")
    if npx:
        return Check(
            "HyperFrames",
            True,
            "prin npx (se descarcă la prima rulare)",
            required=False,
        )
    return Check(
        "HyperFrames",
        False,
        "nu a fost găsit",
        required=False,
        hint="Necesar pentru efectele E5: instalează Node.js 22.19+ și rulează `npx hyperframes --version`.",
    )


def check_gpu() -> Check:
    exe = shutil.which("nvidia-smi")
    if not exe:
        fallback = Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32" / "nvidia-smi.exe"
        exe = str(fallback) if fallback.exists() else None
    if not exe:
        return Check("GPU", False, "nvidia-smi indisponibil", required=False, hint="Opțional; Whisper poate rula și pe CPU.")
    code, out = _run(
        [exe, "--query-gpu=name,memory.total", "--format=csv,noheader"],
        timeout=10,
    )
    line = _first_line(out)
    if code != 0 or not line:
        return Check("GPU", False, "nu a putut fi citită", required=False)
    parts = [p.strip() for p in line.split(",")]
    name = parts[0] if parts else "GPU"
    memory = parts[1] if len(parts) > 1 else ""
    return Check("GPU", True, f"{name} · {memory}", required=False)


def check_packages() -> list[Check]:
    packages = [
        ("librosa", "librosa", "Analiza ritmului (E1)", "pip install -e .[beats]"),
        ("faster-whisper", "faster_whisper", "Subtitrări (E4)", "pip install -e .[whisper]"),
        ("numpy", "numpy", "Calcul numeric", "pip install -e .[beats]"),
        ("yt-dlp", "yt_dlp", "Descărcare B-roll (opțional)", "pip install yt-dlp"),
    ]
    checks: list[Check] = []
    for label, module, purpose, hint in packages:
        found = importlib.util.find_spec(module) is not None
        checks.append(
            Check(
                label,
                found,
                "instalat" if found else "nu este instalat",
                required=False,
                hint=purpose if found else f"{purpose} — {hint}",
            )
        )
    return checks


def check_workspace() -> Check:
    try:
        with tempfile.NamedTemporaryFile(dir=Path.cwd(), prefix=".framaflux-", delete=True):
            pass
        return Check("Folder de lucru", True, str(Path.cwd()))
    except OSError as exc:
        return Check("Folder de lucru", False, str(exc), hint="Alege un folder cu drept de scriere.")


def check_disk() -> Check:
    try:
        free_gb = shutil.disk_usage(Path.cwd()).free / (1024**3)
    except OSError as exc:
        return Check("Spațiu liber", False, str(exc), required=False)
    ok = free_gb >= 2.0
    return Check(
        "Spațiu liber",
        ok,
        f"{free_gb:.1f} GB",
        required=False,
        hint="Sub 2 GB nu recomandăm randarea." if not ok else None,
    )


def _render(check: Check) -> None:
    if check.ok:
        mark = brand.style(brand.OK, brand.GOLD_BRIGHT)
    elif check.required:
        mark = brand.style(brand.FAIL, brand.ERROR)
    else:
        mark = brand.style(brand.OPTIONAL, brand.MUTED)

    label = f"{check.label:<18}"
    if check.ok:
        label_text = brand.cream(label)
        detail = brand.muted(check.detail)
    elif check.required:
        label_text = brand.cream(label)
        detail = brand.error(check.detail)
    else:
        label_text = brand.muted(label)
        detail = brand.muted(check.detail)

    emit(f"  {mark} {label_text} {detail}")
    if check.hint and not check.ok:
        emit(f"    {brand.deep('└─')} {brand.muted(check.hint)}")


def run_doctor() -> int:
    """Print the environment report and return a process exit code."""
    emit(brand.banner())
    emit(brand.section("doctor · mediul local"))

    checks: list[Check] = [
        check_python(),
        check_ffmpeg(),
        check_ffprobe(),
        check_x264(),
        check_git(),
        check_workspace(),
        check_disk(),
        check_node(),
        check_hyperframes(),
        check_gpu(),
        *check_packages(),
    ]

    for check in checks:
        _render(check)

    required = [c for c in checks if c.required]
    passed = [c for c in required if c.ok]
    emit()
    if len(passed) == len(required):
        emit(
            "  "
            + brand.style(brand.OK, brand.GOLD_BRIGHT)
            + " "
            + brand.cream(f"{len(passed)}/{len(required)} verificări obligatorii au trecut.")
        )
        emit("  " + brand.muted("FramaFlux este gata pentru etapa următoare."))
        return 0

    failed = len(required) - len(passed)
    emit(
        "  "
        + brand.style(brand.FAIL, brand.ERROR)
        + " "
        + brand.error(f"{failed} verificări obligatorii au eșuat.")
    )
    emit("  " + brand.muted("Rezolvă punctele marcate mai sus și rulează din nou `framaflux doctor`."))
    return 1
