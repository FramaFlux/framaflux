"""Command line entry point for FramaFlux."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from . import __tagline__, __version__, brand
from .doctor import run_doctor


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
    commands.add_parser("doctor", help="Verifică mediul local (Python, FFmpeg, Git, GPU).")
    commands.add_parser("version", help="Afișează versiunea FramaFlux.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.no_color:
        brand.set_color(False)

    if args.command == "doctor":
        return run_doctor()

    if args.command == "version":
        print(f"{brand.bright('FramaFlux')} {brand.cream(__version__)}")
        print(brand.muted(__tagline__))
        return 0

    print(brand.banner())
    parser.print_help()
    print()
    print("  " + brand.muted("Începe cu: ") + brand.gold("framaflux doctor"))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
