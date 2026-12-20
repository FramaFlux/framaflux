"""Command line entry point for FramaFlux."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import __tagline__, __version__, brand
from .beats import analyze_beats, print_beats
from .config import load_config
from .doctor import run_doctor
from .errors import FramaFluxError
from .plan import build_plan, print_plan, validate_plan
from .premiere import export_premiere
from .render import render_plan
from .report import export_report
from .scan import print_scan, scan_folder, write_json
from .verify import print_verification, save_report, verify_video


def _configure_stdio() -> None:
    """Prefer UTF-8 so the gold wordmark and Romanian text render correctly."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass


def _sub(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
    name: str,
    help_text: str,
) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(name, help=help_text, description=help_text)
    parser.add_argument(
        "--no-color",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Dezactivează culorile în terminal.",
    )
    return parser


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="framaflux",
        description="FramaFlux — local-first AI video editing, orchestrated from chat.",
        epilog="Black is the stage. Gold is the light.",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Dezactivează culorile în terminal.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"FramaFlux {__version__}",
    )

    commands = parser.add_subparsers(dest="command", metavar="comandă")

    _sub(commands, "doctor", "Verifică mediul local (Python, FFmpeg, Git, GPU).")
    _sub(commands, "version", "Afișează versiunea FramaFlux.")

    p_scan = _sub(commands, "scan", "Scanează un folder de clipuri cu ffprobe.")
    p_scan.add_argument("folder", help="Folderul cu clipuri video.")
    p_scan.add_argument("-o", "--out", help="Salvează rezultatul într-un fișier JSON.")

    p_beats = _sub(commands, "beats", "Analizează ritmul unei piese (BPM, bătaie, energie).")
    p_beats.add_argument("music", help="Fișierul audio (mp3, wav, m4a...).")
    p_beats.add_argument("-o", "--out", help="Salvează analiza într-un fișier JSON.")

    p_plan = _sub(commands, "plan", "Construiește planul de montaj (EDL JSON) pe ritm.")
    p_plan.add_argument("folder", help="Folderul cu clipuri video.")
    p_plan.add_argument("--music", required=True, help="Piesa audio (soundtrack).")
    p_plan.add_argument("-o", "--out", help="Fișierul plan JSON (implicit output/<nume>_plan.json).")
    p_plan.add_argument("--name", help="Numele proiectului (implicit numele folderului).")
    p_plan.add_argument("--target", type=float, help="Durata țintă în secunde (implicit 60).")
    p_plan.add_argument(
        "--cut-mode",
        choices=("music", "fixed"),
        help="Mod tăieturi: music (automat după muzică, implicit) sau fixed (la fiecare N bătăi).",
    )
    p_plan.add_argument(
        "--every",
        type=int,
        help="Tăietură la fiecare N bătăi pentru modul fixed; dacă e dat singur activează fixed.",
    )
    p_plan.add_argument("--fade-out", type=float, help="Fade-out audio în secunde (implicit 1.5).")
    p_plan.add_argument("--lufs", type=float, help="Ținta de volum LUFS (implicit -14).")
    p_plan.add_argument("--width", type=int, help="Lățime (implicit 1920).")
    p_plan.add_argument("--height", type=int, help="Înălțime (implicit 1080).")
    p_plan.add_argument("--fps", type=int, help="Cadre pe secundă (implicit 30).")
    p_plan.add_argument(
        "--order",
        choices=("chronological", "folder"),
        help="Ordinea clipurilor: chronological după data filmării (implicit) sau folder.",
    )
    p_plan.add_argument("--config", help="Fișier JSON de configurare care suprascrie default-urile.")

    p_render = _sub(commands, "render", "Randează un plan JSON în MP4 (FFmpeg).")
    p_render.add_argument("plan", help="Fișierul plan JSON generat de `framaflux plan`.")
    p_render.add_argument("-o", "--out", help="Fișierul MP4 de ieșire.")
    p_render.add_argument(
        "--no-verify",
        action="store_true",
        help="Nu rula verificarea automată după randare.",
    )

    p_verify = _sub(commands, "verify", "Verifică un MP4 cu ffprobe și măsoară volumul.")
    p_verify.add_argument("video", help="Fișierul MP4 de verificat.")
    p_verify.add_argument("--plan", help="Planul JSON pentru comparație (durată, tăieturi).")
    p_verify.add_argument("-o", "--out", help="Salvează raportul JSON.")

    p_report = _sub(
        commands,
        "report",
        "Generează raportul Markdown al planului (de citit înainte de randare).",
    )
    p_report.add_argument("plan", help="Fișierul plan JSON generat de `framaflux plan`.")
    p_report.add_argument(
        "-o",
        "--out",
        help="Fișierul Markdown de ieșire (implicit output/<nume>_raport.md).",
    )

    p_premiere = _sub(
        commands,
        "export-premiere",
        "Exportă planul ca timeline FCP7 XML pentru Adobe Premiere Pro.",
    )
    p_premiere.add_argument("plan", help="Fișierul plan JSON generat de `framaflux plan`.")
    p_premiere.add_argument(
        "-o",
        "--out",
        help="Fișierul XML de ieșire (implicit output/<nume>_premiere.xml).",
    )

    p_studio = _sub(commands, "studio", "Pornește interfața web locală FramaFlux Studio.")
    p_studio.add_argument("--host", default="127.0.0.1", help="Adresa de ascultare (implicit 127.0.0.1).")
    p_studio.add_argument("--port", type=int, default=8765, help="Portul HTTP (implicit 8765).")
    p_studio.add_argument("--no-open", action="store_true", help="Nu deschide automat browserul.")
    p_studio.add_argument("--data", help="Folderul de date Studio (implicit studio_data/).")
    p_studio.add_argument(
        "--mode",
        choices=("local", "cloud"),
        default="local",
        help="Modul serverului: local (acces la foldere) sau cloud (doar upload).",
    )
    return parser


def _read_json(path: str | Path, label: str) -> dict[str, Any]:
    source = Path(path)
    if not source.is_file():
        raise FramaFluxError(f"{label} nu există: {source}")
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FramaFluxError(f"Nu pot citi {label.lower()} {source}: {exc}") from exc
    if not isinstance(payload, dict):
        raise FramaFluxError(f"{label} {source} trebuie să fie un obiect JSON.")
    return payload


def _cmd_scan(args: argparse.Namespace) -> int:
    brand.emit(brand.banner())
    scan = scan_folder(args.folder)
    print_scan(scan)
    if args.out:
        saved = write_json(args.out, scan)
        brand.emit("  " + brand.muted("Scanare salvată: ") + brand.gold(str(saved)))
        brand.emit()
    return 0


def _cmd_beats(args: argparse.Namespace) -> int:
    brand.emit(brand.banner())
    analysis = analyze_beats(args.music)
    print_beats(analysis)
    if args.out:
        saved = write_json(args.out, analysis)
        brand.emit("  " + brand.muted("Analiză salvată: ") + brand.gold(str(saved)))
        brand.emit()
    return 0


def _cmd_plan(args: argparse.Namespace) -> int:
    brand.emit(brand.banner())
    cfg = load_config(args.config)
    if args.target is not None:
        cfg["timeline"]["target_duration"] = args.target
    if args.cut_mode is not None:
        cfg["timeline"]["cut_mode"] = args.cut_mode
    if args.every is not None:
        cfg["timeline"]["cut_every_beats"] = args.every
        if args.cut_mode is None:
            cfg["timeline"]["cut_mode"] = "fixed"
    if args.order is not None:
        cfg["timeline"]["order"] = args.order
    if args.fade_out is not None:
        cfg["audio"]["fade_out"] = args.fade_out
    if args.lufs is not None:
        cfg["audio"]["loudness_lufs"] = args.lufs
    if args.width is not None:
        cfg["project"]["width"] = args.width
    if args.height is not None:
        cfg["project"]["height"] = args.height
    if args.fps is not None:
        cfg["project"]["fps"] = args.fps
    if args.name:
        cfg["project"]["name"] = args.name

    brand.emit("  " + brand.muted("› Scanare clipuri și analiza cadrelor interesante..."))
    scan = scan_folder(args.folder)
    highlighted = int(scan.get("highlighted_clips") or 0)
    brand.emit(
        "  "
        + brand.gold("✓")
        + " "
        + brand.cream(
            f"{scan['clip_count']} clipuri scanate · {highlighted} analizate pentru "
            "momentele interesante"
        )
    )
    brand.emit("  " + brand.muted("› Analiză ritm, accente și schimbări muzicale..."))
    beat_data = analyze_beats(args.music)
    bpm_text = f"{beat_data['bpm']:.1f}"
    brand.emit(
        "  "
        + brand.gold("✓")
        + " "
        + brand.cream(f"{bpm_text} BPM · {beat_data['beat_count']} bătăi · {beat_data['duration']:.1f}s")
    )
    plan = build_plan(scan, beat_data, cfg)
    out_path = Path(args.out) if args.out else Path("output") / f"{plan['project']['slug']}_plan.json"
    saved = write_json(out_path, plan)
    print_plan(plan, str(saved))
    brand.emit(
        "  "
        + brand.muted("Următorul pas: ")
        + brand.gold(f'framaflux render "{saved}"')
    )
    brand.emit()
    return 0


def _cmd_render(args: argparse.Namespace) -> int:
    brand.emit(brand.banner())
    plan = _read_json(args.plan, "Planul")
    validate_plan(plan)
    diag = plan["diagnostics"]
    brand.emit(
        "  "
        + brand.muted("Randez ")
        + brand.cream(f"{diag['segments']} segmente")
        + brand.muted(
            f" · {plan['project']['width']}x{plan['project']['height']} · "
            f"{plan['project']['fps']} fps · {plan['timeline']['duration']:.2f}s ..."
        )
    )
    result = render_plan(plan, args.out)
    brand.emit(
        "  "
        + brand.gold("✓")
        + " "
        + brand.cream(f"Randare terminată în {result['elapsed_seconds']:.1f}s")
        + brand.muted(f" · {result['size_bytes'] / (1024 * 1024):.1f} MB")
    )
    brand.emit("  " + brand.muted("Fișier: ") + brand.gold(result["output"]))
    brand.emit()
    if args.no_verify:
        return 0

    out_path = Path(result["output"])
    report = verify_video(out_path, plan)
    report_path = out_path.with_suffix(".verify.json")
    save_report(report, report_path)
    print_verification(report)
    brand.emit("  " + brand.muted("Raport: ") + brand.gold(str(report_path)))
    brand.emit()
    return 0 if report["ok"] else 1


def _cmd_verify(args: argparse.Namespace) -> int:
    brand.emit(brand.banner())
    plan = _read_json(args.plan, "Planul") if args.plan else None
    if plan is not None:
        validate_plan(plan)
    report = verify_video(args.video, plan)
    if args.out:
        saved = save_report(report, args.out)
        brand.emit("  " + brand.muted("Raport salvat: ") + brand.gold(str(saved)) if saved else "")
    print_verification(report)
    return 0 if report["ok"] else 1


def _cmd_report(args: argparse.Namespace) -> int:
    brand.emit(brand.banner())
    plan = _read_json(args.plan, "Planul")
    validate_plan(plan)
    out_path = export_report(plan, args.out, plan_path=args.plan)
    diag = plan["diagnostics"]
    timeline = plan["timeline"]
    project = plan["project"]
    brand.emit("  " + brand.gold("✓") + " " + brand.cream(f"Raport plan generat: {out_path}"))
    brand.emit(
        "  "
        + brand.muted(
            f"{diag['segments']} segmente · {diag['cuts']} tăieturi, "
            f"{diag['cuts_on_beat']}/{diag['cuts']} pe ritm "
            f"({diag['on_beat_ratio'] * 100:.0f}%) · {timeline['duration']:.2f}s · "
            f"{project['width']}x{project['height']} · {project['fps']} fps · "
            f"{diag['bpm']:.1f} BPM"
        )
    )
    for warning in diag.get("warnings", []):
        brand.emit("  " + brand.warn("! " + warning))
    brand.emit(
        "  " + brand.muted("Următorul pas: ") + brand.gold(f'framaflux render "{args.plan}"')
    )
    brand.emit()
    return 0


def _cmd_export_premiere(args: argparse.Namespace) -> int:
    brand.emit(brand.banner())
    plan = _read_json(args.plan, "Planul")
    try:
        out_path = export_premiere(plan, args.out)
    except OSError as exc:
        raise FramaFluxError(f"Nu pot scrie timeline-ul Premiere: {exc}") from exc
    project = plan["project"]
    timeline = plan["timeline"]
    brand.emit(
        "  "
        + brand.gold("✓")
        + " "
        + brand.cream(f"Timeline Premiere generat: {out_path}")
    )
    brand.emit(
        "  "
        + brand.muted(
            f"{len(plan['segments'])} segmente · {timeline['duration']:.2f}s · "
            f"{project['width']}x{project['height']} · {project['fps']} fps · "
            "video pe o pistă · piesa pe A1 · sunetul clipurilor pe A2, pe mute"
        )
    )
    brand.emit(
        "  "
        + brand.muted(
            "În Adobe Premiere Pro: File → Import (Ctrl+I) și alege fișierul XML. "
            "Originalele rămân pe loc, neatinse."
        )
    )
    brand.emit()
    return 0


def _cmd_studio(args: argparse.Namespace) -> int:
    from .studio.server import run_studio

    brand.emit(brand.banner())
    brand.emit("  " + brand.muted("› Pornesc FramaFlux Studio..."))
    return run_studio(
        host=args.host,
        port=args.port,
        open_browser=not args.no_open,
        data_dir=args.data,
        mode=args.mode,
    )


def main(argv: Sequence[str] | None = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)

    if getattr(args, "no_color", False):
        brand.set_color(False)

    try:
        if args.command == "doctor":
            return run_doctor()

        if args.command == "version":
            brand.emit(f"{brand.bright('FramaFlux')} {brand.cream(__version__)}")
            brand.emit(brand.muted(__tagline__))
            return 0

        if args.command == "scan":
            return _cmd_scan(args)

        if args.command == "beats":
            return _cmd_beats(args)

        if args.command == "plan":
            return _cmd_plan(args)

        if args.command == "render":
            return _cmd_render(args)

        if args.command == "verify":
            return _cmd_verify(args)

        if args.command == "report":
            return _cmd_report(args)

        if args.command == "export-premiere":
            return _cmd_export_premiere(args)

        if args.command == "studio":
            return _cmd_studio(args)

    except FramaFluxError as exc:
        brand.emit()
        brand.emit("  " + brand.style(brand.FAIL, brand.ERROR) + " " + brand.error(str(exc)))
        brand.emit()
        return 1
    except KeyboardInterrupt:  # pragma: no cover
        brand.emit()
        brand.emit("  " + brand.warn("Întrerupt de utilizator."))
        return 130

    brand.emit(brand.banner())
    parser.print_help()
    brand.emit()
    brand.emit("  " + brand.muted("Începe cu: ") + brand.gold("framaflux doctor"))
    brand.emit()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
