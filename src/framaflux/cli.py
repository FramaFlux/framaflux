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
from .effects import (
    DEFAULT_ACCENT_COLOR,
    DEFAULT_EFFECTS,
    DEFAULT_FLASH_COLOR,
    DEFAULT_TITLE_COLOR,
    DEFAULT_TITLE_FONT,
    EFFECT_BEAT_MODES,
    EFFECT_NAMES,
    TITLE_POSITIONS,
    TRANSITION_PLACEMENTS,
    TRANSITION_STYLE_CHOICES,
    TRANSITION_STYLES,
    apply_effects,
    describe_effects,
    normalize_effects,
    select_effects_cues,
)
from .errors import FramaFluxError
from .final import (
    build_final_subtitles,
    build_transcription,
    default_final_base,
    derived_output_stem,
    describe_final,
    describe_transcription,
    read_text_file,
    safe_output_name,
    suggest_output_label,
)
from .fonts import DEFAULT_FONT, list_fonts
from .montage import MONTAGE_MODES, build_montage_plan
from .plan import build_plan, print_plan, slugify, validate_plan
from .premiere import export_premiere
from .render import (
    default_final_output_path,
    default_output_path,
    default_subtitles_path,
    render_final_video,
    render_plan,
)
from .report import export_report
from .scan import print_scan, scan_folder, write_json
from .style import (
    analyze_reels,
    apply_style_to_config,
    auto_learn,
    describe_style,
    learn_model,
    load_library,
    load_style,
    merge_learned,
    print_style,
    save_library,
    save_style,
)
from .subtitles import DEFAULT_STYLE, build_subtitles, describe_subtitles
from .transcribe import DEFAULT_LANGUAGE, DEFAULT_MODEL, LANGUAGES, MODELS
from .verify import print_verification, save_report, verify_video

_FONT_SAMPLE = "Știu că în țară e Crăciun"
_LANGUAGE_CHOICES = ("auto", *LANGUAGES)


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


def _add_plan_arguments(
    parser: argparse.ArgumentParser, *, plan_output: bool = True
) -> None:
    """Options shared by `plan` and `auto` (auto keeps -o for the final MP4)."""
    parser.add_argument("folder", help="Folderul cu clipuri video.")
    parser.add_argument("--music", required=True, help="Piesa audio (soundtrack).")
    if plan_output:
        parser.add_argument(
            "-o",
            "--out",
            dest="plan_out",
            help="Fișierul plan JSON (implicit output/<nume>_plan.json).",
        )
    else:
        parser.add_argument(
            "--plan-out",
            dest="plan_out",
            help="Fișierul plan JSON (implicit output/<nume>_plan.json).",
        )
    parser.add_argument("--name", help="Numele proiectului (implicit numele folderului).")
    parser.add_argument("--target", type=float, help="Durata țintă în secunde (implicit 60).")
    parser.add_argument(
        "--cut-mode",
        choices=("music", "fixed"),
        help="Mod tăieturi: music (automat după muzică, implicit) sau fixed (la fiecare N bătăi).",
    )
    parser.add_argument(
        "--every",
        type=int,
        help="Tăietură la fiecare N bătăi pentru modul fixed; dacă e dat singur activează fixed.",
    )
    parser.add_argument(
        "--clips",
        type=int,
        help="Număr țintă de clipuri folosite (ex. 65): alege cele mai potrivite după interes, în ordinea filmării. 0 = automat.",
    )
    parser.add_argument("--fade-out", type=float, help="Fade-out audio în secunde (implicit 1.5).")
    parser.add_argument("--lufs", type=float, help="Ținta de volum LUFS (implicit -14).")
    parser.add_argument("--width", type=int, help="Lățime (implicit 1080, vertical 9:16).")
    parser.add_argument("--height", type=int, help="Înălțime (implicit 1920, vertical 9:16).")
    parser.add_argument("--fps", type=int, help="Cadre pe secundă (implicit 30).")
    parser.add_argument(
        "--order",
        choices=("chronological", "folder"),
        help="Ordinea clipurilor: chronological după data filmării (implicit) sau folder.",
    )
    parser.add_argument(
        "--clip-order",
        help=(
            "Ordinea exactă a clipurilor, separate prin virgulă "
            '(ex. "clip3.mp4,clip1.mp4"); pornește doar din acestea, în ordinea dată.'
        ),
    )
    parser.add_argument("--config", help="Fișier JSON de configurare care suprascrie default-urile.")
    parser.add_argument(
        "--model",
        help=(
            "Video model (fișier sau folder) din care se învață stilul înainte de plan; "
            "fiecare video se învață o singură dată, iar biblioteca se păstrează."
        ),
    )
    parser.add_argument(
        "--style",
        help=(
            "Profilul de stil JSON extras din Reels (`framaflux style`) sau `auto` "
            "pentru stilul învățat, aplicat planului."
        ),
    )
    parser.add_argument(
        "--no-style",
        action="store_true",
        help="Nu aplica automat stilul învățat din bibliotecă.",
    )


def _add_style_arguments(parser: argparse.ArgumentParser) -> None:
    """Font, colors and karaoke options shared by transcribe/final."""
    parser.add_argument(
        "--font",
        default=DEFAULT_STYLE["font"],
        help=f"Fontul (familie instalată sau cale .ttf/.otf; implicit {DEFAULT_FONT}).",
    )
    parser.add_argument(
        "--font-size",
        type=int,
        default=DEFAULT_STYLE["font_size"],
        help=f"Dimensiunea fontului în pixeli (implicit {DEFAULT_STYLE['font_size']}).",
    )
    parser.add_argument(
        "--bold",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Text îngroșat (implicit da).",
    )
    parser.add_argument("--italic", action="store_true", help="Text cursiv.")
    parser.add_argument(
        "--color", default=DEFAULT_STYLE["color"], help="Culoarea de bază (#RRGGBB, implicit alb)."
    )
    parser.add_argument(
        "--highlight",
        default=DEFAULT_STYLE["highlight"],
        help="Culoarea cuvântului rostit (#RRGGBB, implicit auriul FramaFlux).",
    )
    parser.add_argument(
        "--outline-color", default=DEFAULT_STYLE["outline_color"], help="Culoarea conturului (#RRGGBB)."
    )
    parser.add_argument("--outline", type=float, default=DEFAULT_STYLE["outline"], help="Grosimea conturului.")
    parser.add_argument("--shadow", type=float, default=DEFAULT_STYLE["shadow"], help="Umbra (implicit 2).")
    parser.add_argument(
        "--position", choices=("bottom", "middle", "top"), default=DEFAULT_STYLE["position"], help="Poziția."
    )
    parser.add_argument(
        "--position-y",
        type=float,
        default=None,
        help="Poziția fină pe verticală, 0 (sus) – 1 (jos); ex. 0.35 între mijloc și sus.",
    )
    parser.add_argument(
        "--margin-v", type=int, default=DEFAULT_STYLE["margin_v"], help="Distanța de marginea verticală."
    )
    parser.add_argument(
        "--highlight-mode",
        choices=("jump", "sweep", "active"),
        default=DEFAULT_STYLE["highlight_mode"],
        help="jump (karaoke clasic), sweep (umplere lină) sau active (doar cuvântul rostit).",
    )
    parser.add_argument("--uppercase", action="store_true", help="Text cu majuscule.")
    parser.add_argument("--max-chars", type=int, default=DEFAULT_STYLE["max_chars"], help="Caractere pe rând.")
    parser.add_argument("--max-words", type=int, default=DEFAULT_STYLE["max_words"], help="Cuvinte pe rând.")
    parser.add_argument(
        "--allow-missing-diacritics",
        action="store_true",
        help="Permite un font care nu are toate diacriticele românești.",
    )


def _style_from_args(args: argparse.Namespace) -> dict[str, Any]:
    style: dict[str, Any] = {
        "font": args.font,
        "font_size": args.font_size,
        "italic": bool(args.italic),
        "color": args.color,
        "highlight": args.highlight,
        "outline_color": args.outline_color,
        "outline": args.outline,
        "shadow": args.shadow,
        "position": args.position,
        "margin_v": args.margin_v,
        "highlight_mode": args.highlight_mode,
        "max_chars": args.max_chars,
        "max_words": args.max_words,
    }
    if args.bold is not None:
        style["bold"] = args.bold
    if args.position_y is not None:
        style["position_y"] = args.position_y
    if args.uppercase:
        style["uppercase"] = True
    return style


def _add_whisper_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        choices=MODELS,
        help=(
            f"Modelul Whisper (implicit {DEFAULT_MODEL} — mai precis; small/base sunt mai rapide; "
            "large-v3 foarte lent pe CPU)."
        ),
    )
    parser.add_argument(
        "--language",
        default=DEFAULT_LANGUAGE,
        choices=_LANGUAGE_CHOICES,
        help="Limba (implicit ro; en, fr, de, es, it, pt... sau auto).",
    )
    parser.add_argument(
        "--device",
        choices=("auto", "cpu", "cuda"),
        default="auto",
        help="Dispozitivul de transcriere (implicit auto: CUDA dacă merge, altfel CPU).",
    )
    parser.add_argument("--no-vad", action="store_true", help="Dezactivează filtrarea vorbirii (VAD).")


def _progress_printer() -> Any:
    last_line = {"text": ""}

    def _progress(stage: str, done: int, total: int, detail: str) -> None:
        if stage not in ("transcribe", "export") or done < total:
            return
        line = f"  {brand.gold('✓')} [{done}/{total}] {brand.cream(detail)}"
        if line != last_line["text"]:
            last_line["text"] = line
            brand.emit(line)

    return _progress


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
    _add_plan_arguments(p_plan)

    p_montage = _sub(
        commands,
        "montage",
        "Montaj dintr-o singură filmare lungă: taie pauzele sau alege momentele bune (fără muzică).",
    )
    p_montage.add_argument("video", help="Filmarea lungă (MP4, MOV, MKV...).")
    p_montage.add_argument("--name", help="Numele proiectului (implicit numele fișierului).")
    p_montage.add_argument(
        "--mode",
        choices=MONTAGE_MODES,
        default="auto",
        help="Strategia: auto (implicit), pauses (taie pauzele) sau highlights (momente bune).",
    )
    p_montage.add_argument(
        "--duration", type=float, default=60.0, help="Durata țintă în secunde (implicit 60)."
    )
    p_montage.add_argument(
        "--segment",
        type=float,
        default=4.0,
        help="Durata unei ferestre pentru modul highlights (implicit 4s).",
    )
    p_montage.add_argument(
        "--min-silence",
        dest="min_silence",
        type=float,
        default=0.35,
        help="Pauza minimă detectată, în secunde (implicit 0.35).",
    )
    p_montage.add_argument(
        "--silence-db",
        dest="silence_db",
        type=float,
        default=-35.0,
        help="Pragul de liniște în dB (implicit -35).",
    )
    p_montage.add_argument(
        "--format",
        choices=("9x16-1080", "16x9-1080", "16x9-720"),
        default="9x16-1080",
        help="Formatul de ieșire (implicit 9:16 vertical 1080x1920).",
    )
    p_montage.add_argument("--fps", type=int, default=30, help="Cadre pe secundă (implicit 30).")
    p_montage.add_argument("--fade-out", dest="fade_out", type=float, default=1.5)
    p_montage.add_argument("--lufs", dest="loudness_lufs", type=float, default=-14.0)
    p_montage.add_argument("--render", action="store_true", help="Randează imediat după plan.")
    p_montage.add_argument("-o", "--out", help="Fișierul MP4 de ieșire (cu --render).")
    p_montage.add_argument("--plan-out", help="Fișierul JSON al planului (implicit output/<nume>_plan.json).")
    p_montage.add_argument("--no-report", action="store_true", help="Nu genera raportul Markdown.")
    p_montage.add_argument("--no-verify", action="store_true", help="Nu rula verificarea după randare.")

    p_auto = _sub(
        commands,
        "auto",
        "Dintr-o suflare: plan → raport → randare → verificare (opțional efecte și subtitrări).",
    )
    _add_plan_arguments(p_auto, plan_output=False)
    p_auto.add_argument("-o", "--out", help="Fișierul MP4 de ieșire.")
    p_auto.add_argument(
        "--no-verify", action="store_true", help="Nu rula verificarea automată după randare."
    )
    p_auto.add_argument(
        "--no-report", action="store_true", help="Nu genera raportul Markdown al planului."
    )
    p_auto.add_argument(
        "--effects",
        action="store_true",
        help="Aplică efectele HyperFrames configurate în plan (stilul învățat le activează).",
    )
    p_auto.add_argument(
        "--subtitles",
        action="store_true",
        help="Generează subtitrările karaoke din vorbire și le arde în MP4.",
    )

    p_style = _sub(
        commands,
        "style",
        "Extrage un profil de stil din 2–3 Reels de referință (ritm, cadre, mișcare, culori).",
    )
    p_style.add_argument(
        "folder", nargs="?", help="Folderul cu Reels (MP4) de referință."
    )
    p_style.add_argument(
        "-o",
        "--out",
        help="Fișierul JSON de stil (implicit output/<folder>_stil.json).",
    )
    p_style.add_argument("--json", action="store_true", help="Afișează profilul JSON brut.")
    p_style.add_argument(
        "--no-beats", action="store_true", help="Nu analiza tempo-ul audio (mai rapid)."
    )
    p_style.add_argument(
        "--learn",
        action="store_true",
        help=(
            "Adaugă profilul în biblioteca de stil învățat "
            "(implicit style/profile.json, în proiect), peste ce știe deja."
        ),
    )
    p_style.add_argument(
        "--show",
        action="store_true",
        help="Afișează stilul învățat până acum din bibliotecă.",
    )
    p_style.add_argument(
        "--library",
        help="Calea bibliotecii de stil (implicit style/profile.json, în proiect).",
    )

    p_render = _sub(commands, "render", "Randează un plan JSON în MP4 (FFmpeg).")
    p_render.add_argument("plan", help="Fișierul plan JSON generat de `framaflux plan`.")
    p_render.add_argument("-o", "--out", help="Fișierul MP4 de ieșire.")
    p_render.add_argument(
        "--no-verify",
        action="store_true",
        help="Nu rula verificarea automată după randare.",
    )
    p_render.add_argument(
        "--subtitles",
        nargs="?",
        const="auto",
        metavar="ASS",
        help=(
            "Arde subtitrările ASS peste video. Fără cale folosește "
            "output/<nume>_subtitrari.ass generat de `framaflux subtitles`."
        ),
    )
    p_render.add_argument(
        "--effects",
        action="store_true",
        help=(
            "Aplică efectele, tranzițiile și titlul HyperFrames (flash, zoom, tranziții, titlu) "
            "după randare; ieșirea implicită primește sufixul _efecte."
        ),
    )

    p_effects = _sub(
        commands,
        "effects",
        "Generează efecte, tranziții și titluri cu HyperFrames (flash, zoom, tranziții, titlu).",
    )
    p_effects.add_argument("plan", help="Planul JSON generat de `framaflux plan`.")
    p_effects.add_argument(
        "--video",
        help="Videoul de bază (implicit MP4-ul randat de FramaFlux pentru plan).",
    )
    p_effects.add_argument(
        "-o",
        "--out",
        help="MP4-ul de ieșire (implicit output/<nume>_efecte.mp4).",
    )
    p_effects.add_argument(
        "--project-dir",
        help="Folderul proiectului HyperFrames (implicit output/<nume>_efecte/).",
    )
    p_effects.add_argument(
        "--no-render",
        action="store_true",
        help="Doar proiectul HyperFrames (HTML + assets), fără randare cu HyperFrames.",
    )
    p_effects.add_argument(
        "--flash",
        action=argparse.BooleanOptionalAction,
        default=bool(DEFAULT_EFFECTS["flash"]["enabled"]),
        help="Flash colorat pe bătaie (implicit activ).",
    )
    p_effects.add_argument(
        "--flash-color",
        default=DEFAULT_FLASH_COLOR,
        help=f"Culoarea flash-ului (#RRGGBB, implicit {DEFAULT_FLASH_COLOR}).",
    )
    p_effects.add_argument(
        "--flash-intensity",
        type=float,
        default=DEFAULT_EFFECTS["flash"]["intensity"],
        help="Intensitatea flash-ului, 0–1 (implicit 0.55).",
    )
    p_effects.add_argument(
        "--flash-duration",
        type=float,
        default=DEFAULT_EFFECTS["flash"]["duration"],
        help="Durata flash-ului în secunde (implicit 0.16).",
    )
    p_effects.add_argument(
        "--flash-every",
        type=int,
        default=DEFAULT_EFFECTS["flash"]["every_beats"],
        help="Flash la fiecare N bătăi (implicit 4).",
    )
    p_effects.add_argument(
        "--flash-max",
        type=int,
        default=DEFAULT_EFFECTS["flash"]["max_count"],
        help="Numărul maxim de flash-uri (implicit 8; 0 = fără limită).",
    )
    p_effects.add_argument(
        "--flash-on",
        choices=EFFECT_BEAT_MODES,
        default=DEFAULT_EFFECTS["flash"]["on"],
        help="Pe ce momente se pune flash-ul: beats, cuts sau accents.",
    )
    p_effects.add_argument(
        "--zoom",
        action=argparse.BooleanOptionalAction,
        default=bool(DEFAULT_EFFECTS["zoom"]["enabled"]),
        help="Zoom punch-in pe bătaie (implicit activ).",
    )
    p_effects.add_argument(
        "--zoom-scale",
        type=float,
        default=DEFAULT_EFFECTS["zoom"]["scale"],
        help="Factorul de zoom, ex. 1.08 (implicit 1.08).",
    )
    p_effects.add_argument(
        "--zoom-duration",
        type=float,
        default=DEFAULT_EFFECTS["zoom"]["duration"],
        help="Durata zoom-ului în secunde (implicit 0.32).",
    )
    p_effects.add_argument(
        "--zoom-every",
        type=int,
        default=DEFAULT_EFFECTS["zoom"]["every_beats"],
        help="Zoom la fiecare N bătăi (implicit 2).",
    )
    p_effects.add_argument(
        "--zoom-max",
        type=int,
        default=DEFAULT_EFFECTS["zoom"]["max_count"],
        help="Numărul maxim de zoom-uri (implicit 12; 0 = fără limită).",
    )
    p_effects.add_argument(
        "--zoom-on",
        choices=EFFECT_BEAT_MODES,
        default=DEFAULT_EFFECTS["zoom"]["on"],
        help="Pe ce momente se pune zoom-ul: beats, cuts sau accents.",
    )
    p_effects.add_argument(
        "--title",
        action=argparse.BooleanOptionalAction,
        default=bool(DEFAULT_EFFECTS["title"]["enabled"]),
        help="Titlu animat la începutul montajului (implicit activ).",
    )
    p_effects.add_argument(
        "--text",
        help="Textul titlului (implicit numele proiectului).",
    )
    p_effects.add_argument(
        "--subtitle",
        default=DEFAULT_EFFECTS["title"]["subtitle"],
        help="Subtitlul titlului (opțional).",
    )
    p_effects.add_argument(
        "--title-start",
        type=float,
        default=DEFAULT_EFFECTS["title"]["start"],
        help="Momentul de început al titlului în secunde (implicit 0).",
    )
    p_effects.add_argument(
        "--title-beat",
        type=int,
        help="Indexul bătăii de la care începe titlul (suprascrie --title-start).",
    )
    p_effects.add_argument(
        "--title-duration",
        type=float,
        default=DEFAULT_EFFECTS["title"]["duration"],
        help="Durata titlului în secunde (implicit 2.5).",
    )
    p_effects.add_argument(
        "--title-position",
        choices=TITLE_POSITIONS,
        default=DEFAULT_EFFECTS["title"]["position"],
        help="Poziția titlului: top, center sau bottom (implicit center).",
    )
    p_effects.add_argument(
        "--font",
        default=DEFAULT_TITLE_FONT,
        help=f"Fontul titlului (implicit {DEFAULT_TITLE_FONT}).",
    )
    p_effects.add_argument(
        "--font-size",
        type=int,
        default=DEFAULT_EFFECTS["title"]["font_size"],
        help="Dimensiunea fontului titlului în pixeli (implicit 96).",
    )
    p_effects.add_argument(
        "--color",
        default=DEFAULT_TITLE_COLOR,
        help=f"Culoarea titlului (#RRGGBB, implicit {DEFAULT_TITLE_COLOR}).",
    )
    p_effects.add_argument(
        "--accent",
        default=DEFAULT_ACCENT_COLOR,
        help=f"Culoarea de accent a titlului (#RRGGBB, implicit {DEFAULT_ACCENT_COLOR}).",
    )
    p_effects.add_argument(
        "--uppercase",
        action="store_true",
        help="Titlul cu majuscule.",
    )
    p_effects.add_argument(
        "--transitions",
        action="store_true",
        help=(
            "Tranziții în trend la tăieturile dintre clipuri (opțional, dezactivat implicit)."
        ),
    )
    p_effects.add_argument(
        "--transition-style",
        choices=TRANSITION_STYLE_CHOICES,
        default=DEFAULT_EFFECTS["transitions"]["style"],
        help=(
            "Stilul tranzițiilor: auto (amestec) sau unul concret: "
            + ", ".join(TRANSITION_STYLES)
            + "."
        ),
    )
    p_effects.add_argument(
        "--transition-duration",
        type=float,
        default=DEFAULT_EFFECTS["transitions"]["duration"],
        help="Durata unei tranziții, în secunde (implicit 0.45).",
    )
    p_effects.add_argument(
        "--transition-intensity",
        type=float,
        default=DEFAULT_EFFECTS["transitions"]["intensity"],
        help="Intensitatea tranzițiilor, 0.2-2.0 (implicit 1.0).",
    )
    p_effects.add_argument(
        "--transition-at",
        choices=TRANSITION_PLACEMENTS,
        default=DEFAULT_EFFECTS["transitions"]["at"],
        help="Unde se aplică tranzițiile: cuts, beats sau both (implicit cuts).",
    )
    p_effects.add_argument(
        "--transition-every",
        type=int,
        default=DEFAULT_EFFECTS["transitions"]["every_beats"],
        help="La câte bătăi se aplică tranzițiile când --transition-at folosește bătăile (implicit 4).",
    )
    p_effects.add_argument(
        "--transition-max",
        type=int,
        default=DEFAULT_EFFECTS["transitions"]["max_count"],
        help="Numărul maxim de tranziții (implicit 0 = toate).",
    )
    p_effects.add_argument(
        "--transition-seed",
        type=int,
        default=DEFAULT_EFFECTS["transitions"]["seed"],
        help="Sămânța pentru ordinea stilurilor la --transition-style auto (implicit 0).",
    )
    p_effects.add_argument(
        "--quality",
        choices=("draft", "looks", "delivery"),
        default="looks",
        help="Calitatea randării HyperFrames (implicit looks).",
    )
    p_effects.add_argument(
        "--hyperframes",
        help=(
            "Executabilul/comanda HyperFrames (implicit: hyperframes dacă există, "
            "altfel npx --yes hyperframes@0.10.59)."
        ),
    )
    p_effects.add_argument(
        "--no-verify",
        action="store_true",
        help="Nu rula verificarea automată după randare.",
    )

    p_fonts = _sub(
        commands,
        "fonts",
        "Listează fonturile instalate și acoperirea diacriticelor românești.",
    )
    p_fonts.add_argument("--all", action="store_true", help="Include și fonturile fără diacritice complete.")
    p_fonts.add_argument("--search", help="Filtrează după numele familiei.")
    p_fonts.add_argument("--refresh", action="store_true", help="Rescanează folderele de fonturi.")

    p_subtitles = _sub(
        commands,
        "subtitles",
        "Generează subtitrări (ASS karaoke + SRT) din vorbirea clipurilor sau a piesei.",
    )
    p_subtitles.add_argument("plan", help="Fișierul plan JSON generat de `framaflux plan`.")
    p_subtitles.add_argument(
        "--source",
        choices=("clips", "music"),
        default="clips",
        help="De unde transcriu: vorbirea din clipuri (implicit) sau vorbirea din piesă.",
    )
    p_subtitles.add_argument(
        "--font",
        default=DEFAULT_STYLE["font"],
        help=f"Fontul (familie instalată sau cale .ttf/.otf; implicit {DEFAULT_FONT}).",
    )
    p_subtitles.add_argument(
        "--font-size",
        type=int,
        default=DEFAULT_STYLE["font_size"],
        help=f"Dimensiunea fontului în pixeli la rezoluția planului (implicit {DEFAULT_STYLE['font_size']}).",
    )
    p_subtitles.add_argument(
        "--bold",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Text îngroșat (implicit da).",
    )
    p_subtitles.add_argument("--italic", action="store_true", help="Text cursiv.")
    p_subtitles.add_argument(
        "--color",
        default=DEFAULT_STYLE["color"],
        help="Culoarea de bază a textului (#RRGGBB, implicit alb).",
    )
    p_subtitles.add_argument(
        "--highlight",
        default=DEFAULT_STYLE["highlight"],
        help="Culoarea de evidențiere pentru cuvântul rostit (#RRGGBB, implicit auriul FramaFlux).",
    )
    p_subtitles.add_argument(
        "--outline-color",
        default=DEFAULT_STYLE["outline_color"],
        help="Culoarea conturului (#RRGGBB, implicit negru).",
    )
    p_subtitles.add_argument(
        "--outline", type=float, default=DEFAULT_STYLE["outline"], help="Grosimea conturului (implicit 4)."
    )
    p_subtitles.add_argument(
        "--shadow", type=float, default=DEFAULT_STYLE["shadow"], help="Umbra (implicit 2)."
    )
    p_subtitles.add_argument(
        "--position",
        choices=("bottom", "middle", "top"),
        default=DEFAULT_STYLE["position"],
        help="Poziția pe verticală (implicit jos).",
    )
    p_subtitles.add_argument(
        "--margin-v", type=int, default=DEFAULT_STYLE["margin_v"], help="Distanța de marginea verticală (implicit 90)."
    )
    p_subtitles.add_argument(
        "--position-y",
        type=float,
        help="Poziția fină pe verticală, 0 (sus) – 1 (jos); ex. 0.35 între mijloc și sus.",
    )
    p_subtitles.add_argument(
        "--highlight-mode",
        choices=("jump", "sweep", "active"),
        default=DEFAULT_STYLE["highlight_mode"],
        help=(
            "Cum se schimbă culoarea: jump (clasic karaoke, cuvântul rămâne evidențiat), "
            "sweep (umplere lină) sau active (doar cuvântul rostit, apoi revine)."
        ),
    )
    p_subtitles.add_argument("--uppercase", action="store_true", help="Text cu majuscule.")
    p_subtitles.add_argument(
        "--max-chars", type=int, default=DEFAULT_STYLE["max_chars"], help="Caractere maxime pe rând (implicit 40)."
    )
    p_subtitles.add_argument(
        "--max-words", type=int, default=DEFAULT_STYLE["max_words"], help="Cuvinte maxime pe rând (implicit 6)."
    )
    p_subtitles.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        choices=MODELS,
        help=(
            f"Modelul Whisper (implicit {DEFAULT_MODEL}; medium/large sunt mai precise "
            "dar mai lente pe CPU)."
        ),
    )
    p_subtitles.add_argument("--language", default="ro", help="Limba (implicit ro).")
    p_subtitles.add_argument(
        "--device",
        choices=("auto", "cpu", "cuda"),
        default="auto",
        help="Dispozitivul de transcriere (implicit auto: CUDA dacă e disponibil, altfel CPU).",
    )
    p_subtitles.add_argument("--no-vad", action="store_true", help="Dezactivează filtrarea vorbirii (VAD).")
    p_subtitles.add_argument(
        "--allow-missing-diacritics",
        action="store_true",
        help="Permite un font care nu are toate diacriticele românești.",
    )
    p_subtitles.add_argument(
        "-o",
        "--out",
        help="Baza fișierelor de ieșire (implicit output/<nume>_subtitrari.ass/.srt/.json).",
    )

    p_transcribe = _sub(
        commands,
        "transcribe",
        "Transcrie local un video sau audio: draft .txt editabil + .ass/.srt/.json.",
    )
    p_transcribe.add_argument("media", help="Fișierul video sau audio de transcris.")
    _add_whisper_arguments(p_transcribe)
    _add_style_arguments(p_transcribe)
    p_transcribe.add_argument(
        "-o",
        "--out",
        help="Baza fișierelor (implicit lângă fișier: <nume>_transcriere.txt/.ass/.srt/.json).",
    )

    p_final = _sub(
        commands,
        "final",
        "Subtitrări karaoke pe videoul final (text corectat opțional) și ardere în MP4 nou.",
    )
    p_final.add_argument("video", help="Videoul final editat (ex. colindatori-sc-96 final.mp4). Sursa rămâne neatinsă.")
    p_final.add_argument(
        "--text",
        help=(
            "Textul corectat (direct între ghilimele) sau calea unui fișier .txt/.md cu textul "
            "exact care se aude în video. Fără el, folosesc transcrierea directă."
        ),
    )
    p_final.add_argument(
        "--text-file",
        dest="text_file",
        help="Fișierul .txt/.md cu textul corectat (UTF-8/UTF-16/cp1250).",
    )
    p_final.add_argument(
        "--name",
        help='Numele final, ex. "colindatori-sc-96 final" → iese "colindatori-sc-96 final_subtitrari.mp4" (+ .ass/.srt/.json).',
    )
    p_final.add_argument(
        "-o",
        "--out",
        help="Baza fișierelor .ass/.srt/.json/.mp4 (implicit lângă video: <nume>_subtitrari.*).",
    )
    p_final.add_argument(
        "--no-render", action="store_true", help="Doar fișierele .ass/.srt/.json, fără arderea MP4."
    )
    p_final.add_argument("--crf", type=int, default=18, help="Calitatea H.264 la ardere (implicit 18).")
    p_final.add_argument(
        "--preset",
        default="medium",
        choices=("ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower"),
        help="Presetul x264 (implicit medium).",
    )
    _add_whisper_arguments(p_final)
    _add_style_arguments(p_final)

    p_burn = _sub(
        commands,
        "burn",
        "Arde un fișier .ass existent într-un video, într-un MP4 nou (sursa rămâne neatinsă).",
    )
    p_burn.add_argument("video", help="Videoul pe care se arde subtitrarea.")
    p_burn.add_argument("ass", help="Fișierul .ass/.ssa cu subtitrări karaoke.")
    p_burn.add_argument("-o", "--out", help="MP4 de ieșire (implicit lângă video: <nume>_subtitrari.mp4).")
    p_burn.add_argument(
        "--name",
        help='Numele de ieșire fără extensie, ex. "colindatori-sc-96 final" → "colindatori-sc-96 final_subtitrari.mp4".',
    )
    p_burn.add_argument("--crf", type=int, default=18, help="Calitatea H.264 (implicit 18).")
    p_burn.add_argument(
        "--preset",
        default="medium",
        choices=("ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower"),
        help="Presetul x264 (implicit medium).",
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


def _plan_from_args(args: argparse.Namespace) -> tuple[dict[str, Any], Path]:
    """Shared by `plan` and `auto`: scan, beats, style and the saved plan JSON."""
    cfg = load_config(args.config)
    # Drop a model video in the inbox and it is learned here, before planning.
    learned = auto_learn(
        progress=lambda name: brand.emit(
            "  " + brand.muted("› Învăț din video-ul model ") + brand.cream(name) + brand.muted(" ...")
        )
    )
    if learned.get("learned"):
        brand.emit(
            "  "
            + brand.gold("✓")
            + " "
            + brand.cream(
                f"{learned['learned']} video-uri model noi învățate din {learned['inbox']}"
            )
            + brand.muted(" · stilul se păstrează")
        )
    if getattr(args, "model", None):
        try:
            same_as_inbox = Path(args.model).resolve() == Path(learned["inbox"]).resolve()
        except OSError:
            same_as_inbox = False
        if same_as_inbox:
            # The inbox step above already learned this folder.
            from_model = learned
        else:
            from_model = learn_model(
                args.model,
                progress=lambda name: brand.emit(
                    "  "
                    + brand.muted("› Învăț din video-ul model ")
                    + brand.cream(name)
                    + brand.muted(" ...")
                ),
            )
        brand.emit(
            "  "
            + brand.muted("› Model: ")
            + brand.cream(str(args.model))
            + brand.muted(
                (
                    f" · {from_model['learned']} video-uri noi învățate"
                    if from_model.get("learned")
                    else " · deja învățat (nu adaug din nou)"
                )
                + f" · {int((from_model.get('library') or {}).get('count') or 0)} referințe în bibliotecă"
            )
        )
        learned["library"] = from_model.get("library") or learned.get("library")
    style_profile: dict[str, Any] | None = None
    if getattr(args, "style", None):
        raw_style = str(args.style).strip()
        if raw_style.casefold() in {"auto", "learned", "invatat", "învățat"}:
            style_profile = load_library()
            if style_profile is None:
                raise FramaFluxError(
                    "Nu există încă un stil învățat. Rulează "
                    '`framaflux style "<folder cu video model>" --learn`.'
                )
            style_label = "biblioteca învățată"
        else:
            style_profile = load_style(raw_style)
            style_label = Path(raw_style).name
        cfg = apply_style_to_config(cfg, style_profile)
        brand.emit(
            "  "
            + brand.muted(f"› Stil aplicat ({style_label}): ")
            + brand.cream(describe_style(style_profile))
        )
    elif not getattr(args, "no_style", False) and isinstance(learned.get("library"), dict):
        style_profile = learned["library"]
        cfg = apply_style_to_config(cfg, style_profile)
        brand.emit(
            "  "
            + brand.muted(
                f"› Stil învățat aplicat automat "
                f"({int(style_profile.get('count') or 0)} referințe): "
            )
            + brand.cream(describe_style(style_profile))
            + brand.muted(" · oprește cu --no-style")
        )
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
    if getattr(args, "clip_order", None):
        cfg["timeline"]["clip_order"] = [
            item.strip() for item in str(args.clip_order).split(",") if item.strip()
        ]
    if args.clips is not None:
        cfg["timeline"]["target_clips"] = args.clips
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
    out_path = (
        Path(args.plan_out)
        if args.plan_out
        else Path("output") / f"{plan['project']['slug']}_plan.json"
    )
    saved = write_json(out_path, plan)
    return plan, saved


def _cmd_plan(args: argparse.Namespace) -> int:
    brand.emit(brand.banner())
    plan, saved = _plan_from_args(args)
    print_plan(plan, str(saved))
    brand.emit(
        "  "
        + brand.muted("Următorul pas: ")
        + brand.gold(f'framaflux render "{saved}"')
    )
    brand.emit()
    return 0


def _cmd_montage(args: argparse.Namespace) -> int:
    brand.emit(brand.banner())
    formats = {
        "9x16-1080": (1080, 1920),
        "16x9-1080": (1920, 1080),
        "16x9-720": (1280, 720),
    }
    width, height = formats[args.format]
    plan = build_montage_plan(
        args.video,
        name=args.name,
        mode=args.mode,
        target_duration=args.duration,
        segment_length=args.segment,
        min_silence=args.min_silence,
        silence_db=args.silence_db,
        width=width,
        height=height,
        fps=args.fps,
        fade_out=args.fade_out,
        loudness_lufs=args.loudness_lufs,
    )
    slug = slugify(plan["project"]["name"]) or "montaj"
    plan_path = Path(args.plan_out) if args.plan_out else Path("output") / f"{slug}_plan.json"
    write_json(plan_path, plan)
    print_plan(plan, str(plan_path))
    if not args.no_report:
        report_path = export_report(plan, None, plan_path=plan_path)
        brand.emit("  " + brand.muted("Raport plan: ") + brand.gold(str(report_path)))
    if not args.render:
        brand.emit(
            "  "
            + brand.muted("Următorul pas: ")
            + brand.gold(f'framaflux render "{plan_path}"')
        )
        brand.emit()
        return 0
    return _render_and_verify(plan, args.out, None, None, args.no_verify)


def _cmd_style(args: argparse.Namespace) -> int:
    # Keep --json machine-readable: no banner mixed into stdout.
    if not args.json:
        brand.emit(brand.banner())
    if args.show:
        library = load_library(args.library)
        if library is None:
            raise FramaFluxError(
                "Nu am încă un stil învățat. Rulează întâi "
                '`framaflux style "<folder cu video model>" --learn`.'
            )
        if args.json:
            print(json.dumps(library, ensure_ascii=False, indent=2))
        else:
            print_style(library)
            brand.emit(
                "  "
                + brand.gold("✓")
                + " "
                + brand.cream(
                    f"Stil învățat din {int(library.get('count') or 0)} referințe"
                )
                + brand.muted(" · se aplică cu ")
                + brand.gold("framaflux plan ... --style auto")
            )
            brand.emit()
        return 0
    if not args.folder:
        raise FramaFluxError(
            'Dă folderul cu video-urile model: `framaflux style "<folder>"` '
            "(sau `--show` pentru stilul învățat)."
        )
    brand.emit(
        "  "
        + brand.muted("› Măsor video-urile de referință din ")
        + brand.cream(str(args.folder))
        + brand.muted(" · tăieturi, cadre, mișcare, culori" + ("" if args.no_beats else ", tempo") + " ...")
    )
    profile = analyze_reels(args.folder, with_beats=not args.no_beats)

    if args.learn:
        library = merge_learned(load_library(args.library), profile)
        saved = save_library(library, args.library)
        if args.json:
            print(json.dumps(library, ensure_ascii=False, indent=2))
        else:
            print_style(library)
            brand.emit(
                "  "
                + brand.gold("✓")
                + " "
                + brand.cream(f"Stil învățat și salvat: {saved}")
                + brand.muted(f" · {int(library.get('count') or 0)} referințe în total")
            )
            brand.emit(
                "  "
                + brand.muted("Următorul pas: ")
                + brand.gold('framaflux plan "<folder clipuri>" --music "<piesa>" --style auto')
            )
            brand.emit()
        return 0

    out_path = (
        Path(args.out)
        if args.out
        else Path("output") / f"{Path(args.folder).resolve().name}_stil.json"
    )
    saved = save_style(profile, out_path)
    if args.json:
        print(json.dumps(profile, ensure_ascii=False, indent=2))
    else:
        print_style(profile)
    brand.emit("  " + brand.gold("✓") + " " + brand.cream(f"Profil de stil salvat: {saved}"))
    brand.emit(
        "  "
        + brand.muted("Următorul pas: ")
        + brand.gold(f'framaflux plan "<folder clipuri>" --music "<piesa>" --style "{saved}"')
        + brand.muted(" · sau învață-l pentru totdeauna: ")
        + brand.gold(f'framaflux style "{args.folder}" --learn')
    )
    brand.emit()
    return 0


def _cmd_fonts(args: argparse.Namespace) -> int:
    brand.emit(brand.banner())
    fonts = list_fonts(refresh=args.refresh)
    query = (args.search or "").strip().casefold()
    if query:
        fonts = [f for f in fonts if query in f["family"].casefold()]
    if not args.all:
        fonts = [f for f in fonts if f["diacritics"] is not False]
    if not fonts:
        raise FramaFluxError(
            "Nu am găsit niciun font pentru filtrele alese. Încearcă `framaflux fonts --all` "
            "(sau adaugă fonturi .ttf/.otf în assets/fonts/)."
        )
    covered = sum(1 for f in fonts if f["diacritics"] is True)
    unknown = sum(1 for f in fonts if f["diacritics"] is None)
    brand.emit(
        "  "
        + brand.bright(f"fonts · {len(fonts)} familii")
        + brand.muted(
            f" · {covered} cu toate diacriticele românești ({_FONT_SAMPLE})"
            + (f" · {unknown} fără verificare (lipsește fontTools)" if unknown else "")
        )
    )
    brand.emit("  " + brand.deep("-" * 96))
    brand.emit(
        brand.muted(
            f"  {'Font':<34} {'Diacritice':<10} {'Sursă':<8} Stiluri"
        )
    )
    for item in fonts:
        mark = (
            brand.style("✓", brand.GOLD_BRIGHT)
            if item["diacritics"] is True
            else brand.warn("?")
            if item["diacritics"] is None
            else brand.error("—")
        )
        name = item["family"]
        if len(name) > 33:
            name = name[:30] + "..."
        extra = " (implicit)" if item["family"].casefold() == DEFAULT_FONT.casefold() else ""
        styles = ", ".join(item.get("styles") or [])
        if len(styles) > 34:
            styles = styles[:31] + "..."
        source = str(item.get("source") or "system")
        brand.emit(
            f"  {brand.cream(f'{name:<34}')} {mark:<10} "
            f"{brand.muted(f'{source:<8}')} {brand.muted(styles)}{brand.gold(extra)}"
        )
    brand.emit("  " + brand.deep("-" * 96))
    brand.emit(
        "  "
        + brand.muted("Folosește un font: ")
        + brand.gold('framaflux subtitles output/<nume>_plan.json --font "Georgia"')
    )
    if not args.all:
        brand.emit(
            "  "
            + brand.muted("Doar fonturile cu diacritice complete; `--all` arată tot.")
        )
    brand.emit("  " + brand.muted("Fonturi proprii: pune fișierele .ttf/.otf în assets/fonts/."))
    brand.emit()
    return 0


def _effects_from_args(args: argparse.Namespace) -> dict[str, Any]:
    """Build the effects options dict from the `effects` subcommand flags."""
    title: dict[str, Any] = {
        "enabled": bool(args.title),
        "text": args.text or "",
        "subtitle": args.subtitle,
        "start": args.title_start,
        "duration": args.title_duration,
        "position": args.title_position,
        "font": args.font,
        "font_size": args.font_size,
        "color": args.color,
        "accent": args.accent,
        "uppercase": bool(args.uppercase),
    }
    if args.title_beat is not None:
        title["beat"] = args.title_beat
    return {
        "enabled": True,
        "flash": {
            "enabled": bool(args.flash),
            "color": args.flash_color,
            "intensity": args.flash_intensity,
            "duration": args.flash_duration,
            "every_beats": args.flash_every,
            "max_count": args.flash_max,
            "on": args.flash_on,
        },
        "zoom": {
            "enabled": bool(args.zoom),
            "scale": args.zoom_scale,
            "duration": args.zoom_duration,
            "every_beats": args.zoom_every,
            "max_count": args.zoom_max,
            "on": args.zoom_on,
        },
        "title": title,
        "transitions": {
            "enabled": bool(args.transitions),
            "style": args.transition_style,
            "duration": args.transition_duration,
            "intensity": args.transition_intensity,
            "at": args.transition_at,
            "every_beats": args.transition_every,
            "max_count": args.transition_max,
            "seed": args.transition_seed,
        },
    }


def _plan_effects(plan: dict[str, Any], enabled: bool) -> dict[str, Any] | None:
    """The plan's HyperFrames effects, normalized, when they are wanted and active."""
    if not enabled:
        return None
    base_effects = plan.get("effects") if isinstance(plan.get("effects"), dict) else {}
    effects = normalize_effects({**base_effects, "enabled": True})
    if not any(effects[name]["enabled"] for name in EFFECT_NAMES):
        return None
    return effects


def _render_and_verify(
    plan: dict[str, Any],
    out: str | Path | None,
    subtitles: Path | None,
    effects: dict[str, Any] | None,
    no_verify: bool,
) -> int:
    """Render, then verify. Shared by `render` and `auto`."""
    diag = plan["diagnostics"]
    brand.emit(
        "  "
        + brand.muted("Randez ")
        + brand.cream(f"{diag['segments']} segmente")
        + brand.muted(
            f" · {plan['project']['width']}x{plan['project']['height']} · "
            f"{plan['project']['fps']} fps · {plan['timeline']['duration']:.2f}s"
            + (" · cu subtitrări arse" if subtitles else "")
            + (" · cu efecte HyperFrames" if effects else "")
            + " ..."
        )
    )
    if subtitles is not None:
        brand.emit("  " + brand.muted("Subtitrări: ") + brand.gold(str(subtitles)))
    if effects is not None:
        brand.emit(
            "  "
            + brand.muted("Efecte: ")
            + brand.cream(", ".join(name for name in EFFECT_NAMES if effects[name]["enabled"]))
            + brand.muted(" (HyperFrames)")
        )
    result = render_plan(plan, out, subtitles=subtitles, effects=effects)
    brand.emit(
        "  "
        + brand.gold("✓")
        + " "
        + brand.cream(f"Randare terminată în {result['elapsed_seconds']:.1f}s")
        + brand.muted(f" · {result['size_bytes'] / (1024 * 1024):.1f} MB")
    )
    brand.emit("  " + brand.muted("Fișier: ") + brand.gold(result["output"]))
    if result.get("effects"):
        brand.emit(
            "  "
            + brand.muted("Proiect HyperFrames: ")
            + brand.cream(str(result["effects"].get("project")))
        )
    brand.emit()
    if no_verify:
        return 0

    out_path = Path(result["output"])
    report = verify_video(out_path, plan)
    report_path = out_path.with_suffix(".verify.json")
    save_report(report, report_path)
    print_verification(report)
    brand.emit("  " + brand.muted("Raport: ") + brand.gold(str(report_path)))
    brand.emit()
    return 0 if report["ok"] else 1


def _cmd_render(args: argparse.Namespace) -> int:
    brand.emit(brand.banner())
    plan = _read_json(args.plan, "Planul")
    validate_plan(plan)
    subtitles: Path | None = None
    if args.subtitles:
        subtitles = (
            default_subtitles_path(plan) if args.subtitles == "auto" else Path(args.subtitles)
        )
    effects = _plan_effects(plan, bool(getattr(args, "effects", False)))
    return _render_and_verify(plan, args.out, subtitles, effects, args.no_verify)


def _cmd_auto(args: argparse.Namespace) -> int:
    """The whole chain in one command: plan, report, (subtitles), render, verify."""
    brand.emit(brand.banner())
    plan, saved = _plan_from_args(args)
    print_plan(plan, str(saved))
    if not args.no_report:
        report_path = export_report(plan, None, plan_path=saved)
        brand.emit("  " + brand.muted("Raport plan: ") + brand.gold(str(report_path)))
    subtitles: Path | None = None
    if args.subtitles:
        brand.emit("  " + brand.muted("› Generez subtitrările karaoke din vorbire..."))
        subtitle_result = build_subtitles(plan)
        subtitles = Path(subtitle_result["paths"]["ass"])
        brand.emit("  " + brand.muted(describe_subtitles(subtitle_result)))
    effects = _plan_effects(plan, bool(args.effects))
    if args.effects and effects is None:
        brand.emit("  " + brand.warn("! Efectele nu sunt active în plan; randez fără ele."))
    return _render_and_verify(plan, args.out, subtitles, effects, args.no_verify)


def _cmd_effects(args: argparse.Namespace) -> int:
    brand.emit(brand.banner())
    plan = _read_json(args.plan, "Planul")
    validate_plan(plan)
    options = normalize_effects(_effects_from_args(args))
    if not any(options[name]["enabled"] for name in EFFECT_NAMES):
        raise FramaFluxError(
            "Niciun efect activat. Activează cel puțin unul dintre: "
            "--flash, --zoom, --title, --transitions."
        )
    base_video = Path(args.video) if args.video else default_output_path(plan)
    if not base_video.is_file():
        raise FramaFluxError(
            f"Videoul de bază nu există: {base_video}. Rulează mai întâi "
            f'`framaflux render "{args.plan}"` sau dă `--video calea.mp4`.'
        )
    cues = select_effects_cues(plan, options)
    active = [name for name in EFFECT_NAMES if options[name]["enabled"]]
    brand.emit(
        "  "
        + brand.muted("› Pregătesc efecte HyperFrames ")
        + brand.cream(f"({', '.join(active)})")
        + brand.muted(
            f" · {len(cues)} momente pe bătaie · videoul sursă rămâne neatins: "
            f"{base_video.name}"
        )
    )
    result = apply_effects(
        plan,
        base_video,
        args.out,
        project_dir=args.project_dir,
        options=options,
        cli=args.hyperframes,
        quality=args.quality,
        render=not args.no_render,
    )
    brand.emit(
        "  "
        + brand.gold("✓")
        + " "
        + brand.cream("Proiect HyperFrames: ")
        + brand.gold(str(result["project"]))
    )
    brand.emit("  " + brand.muted(describe_effects(result)))
    brand.emit(
        "  "
        + brand.muted("Fișiere: ")
        + brand.cream(str(Path(result["project"]) / "index.html"))
        + brand.muted(" · ")
        + brand.cream(str(Path(result["project"]) / "effects.json"))
    )
    if args.no_render:
        brand.emit(
            "  "
            + brand.muted("Randare: ")
            + brand.gold(f'hyperframes render "{result["project"]}" -o output.mp4')
        )
        brand.emit()
        return 0

    brand.emit(
        "  "
        + brand.gold("✓")
        + " "
        + brand.cream(f"Efecte randate în {result['elapsed_seconds']:.1f}s")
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


def _cmd_subtitles(args: argparse.Namespace) -> int:
    brand.emit(brand.banner())
    plan = _read_json(args.plan, "Planul")
    validate_plan(plan)
    style: dict[str, Any] = {}
    if args.font is not None:
        style["font"] = args.font
    if args.font_size is not None:
        style["font_size"] = args.font_size
    if args.bold is not None:
        style["bold"] = args.bold
    if args.italic:
        style["italic"] = True
    if args.color is not None:
        style["color"] = args.color
    if args.highlight is not None:
        style["highlight"] = args.highlight
    if args.outline_color is not None:
        style["outline_color"] = args.outline_color
    if args.outline is not None:
        style["outline"] = args.outline
    if args.shadow is not None:
        style["shadow"] = args.shadow
    if args.position is not None:
        style["position"] = args.position
    if args.margin_v is not None:
        style["margin_v"] = args.margin_v
    if args.position_y is not None:
        style["position_y"] = args.position_y
    if args.highlight_mode is not None:
        style["highlight_mode"] = args.highlight_mode
    if args.uppercase:
        style["uppercase"] = True
    if args.max_chars is not None:
        style["max_chars"] = args.max_chars
    if args.max_words is not None:
        style["max_words"] = args.max_words

    source_text = "vorbirea din clipuri" if args.source == "clips" else "vorbirea din piesă"
    brand.emit(
        "  "
        + brand.muted("› Transcriu ")
        + brand.cream(source_text)
        + brand.muted(
            f" · Whisper {args.model} ({args.language}) · {args.device} · "
            "prima rulare descarcă modelul și poate dura"
        )
    )
    last_line = {"text": ""}

    def _progress(stage: str, done: int, total: int, detail: str) -> None:
        if stage != "transcribe" or done == 0:
            return
        line = f"  {brand.gold('✓')} [{done}/{total}] {brand.cream(detail)}"
        if line != last_line["text"]:
            last_line["text"] = line
            brand.emit(line)

    result = build_subtitles(
        plan,
        style=style,
        source=args.source,
        model=args.model,
        language=args.language,
        vad=not args.no_vad,
        device=args.device,
        out=args.out,
        allow_missing_diacritics=args.allow_missing_diacritics,
        progress=_progress,
    )
    paths = result["paths"]
    stats = result["stats"]
    brand.emit(
        "  "
        + brand.gold("✓")
        + " "
        + brand.cream("Subtitrări generate: ")
        + brand.gold(paths["ass"])
    )
    brand.emit("  " + brand.muted(describe_subtitles(result)))
    if stats.get("cached_clips"):
        brand.emit(
            "  "
            + brand.muted(
                f"{stats['cached_clips']}/{stats['clips_transcribed']} transcrieri din cache "
                f"({stats['clips_with_speech']} cu vorbire)."
            )
        )
    brand.emit(
        "  "
        + brand.muted("SRT: ")
        + brand.cream(paths["srt"])
        + brand.muted(" · JSON: ")
        + brand.cream(paths["json"])
    )
    for warning in result.get("warnings", []):
        brand.emit("  " + brand.warn("! " + warning))
    brand.emit(
        "  "
        + brand.muted("Următorul pas: ")
        + brand.gold(f'framaflux render "{args.plan}" --subtitles')
    )
    brand.emit()
    return 0


def _cmd_transcribe(args: argparse.Namespace) -> int:
    brand.emit(brand.banner())
    source = Path(args.media)
    if not source.is_file():
        raise FramaFluxError(f"Fișierul de transcris nu există: {source}")
    brand.emit(
        "  "
        + brand.muted("› Transcriu local ")
        + brand.cream(source.name)
        + brand.muted(
            f" · Whisper {args.model} ({args.language}) · {args.device} · "
            "prima rulare descarcă modelul și poate dura"
        )
    )
    result = build_transcription(
        source,
        style=_style_from_args(args),
        model=args.model,
        language=args.language,
        vad=not args.no_vad,
        device=args.device,
        out=args.out,
        allow_missing_diacritics=args.allow_missing_diacritics,
        progress=_progress_printer(),
    )
    paths = result["paths"]
    brand.emit(
        "  "
        + brand.gold("✓")
        + " "
        + brand.cream("Draft text editabil: ")
        + brand.gold(paths["txt"])
    )
    brand.emit("  " + brand.muted(describe_transcription(result)))
    brand.emit(
        "  "
        + brand.muted("Karaoke ASS: ")
        + brand.cream(paths["ass"])
        + brand.muted(" · SRT: ")
        + brand.cream(paths["srt"])
        + brand.muted(" · JSON: ")
        + brand.cream(paths["json"])
    )
    for warning in result.get("warnings", []):
        brand.emit("  " + brand.warn("! " + warning))
    brand.emit(
        "  "
        + brand.muted("Următorul pas: corectează textul în orice editor, apoi ")
        + brand.gold(f'framaflux final "{source}" --text "{paths["txt"]}"')
    )
    brand.emit()
    return 0


def _script_from_cli(value: str | None, text_file: str | None) -> tuple[str, str]:
    """Return (script, label) from ``--text-file`` or ``--text`` (path or literal)."""
    if text_file:
        path = Path(text_file)
        return read_text_file(path), path.name
    raw = str(value or "").strip()
    if not raw:
        return "", ""
    candidate = Path(raw)
    if candidate.is_file():
        return read_text_file(candidate), candidate.name
    suffix = candidate.suffix.casefold()
    looks_like_path = suffix in {".txt", ".md", ".text"} or (
        ("/" in raw or "\\" in raw) and " " not in raw and "\n" not in raw
    )
    if looks_like_path and "\n" not in raw:
        raise FramaFluxError(f"Fișierul text nu există: {candidate}")
    return raw, "text lipit direct"


def _cmd_final(args: argparse.Namespace) -> int:
    brand.emit(brand.banner())
    source = Path(args.video)
    if not source.is_file():
        raise FramaFluxError(f"Videoul final nu există: {source}")
    script, text_label = _script_from_cli(args.text, args.text_file)
    label = safe_output_name(args.name, source.stem) if args.name else suggest_output_label(source)
    if args.out and Path(args.out).is_dir():
        base = Path(args.out) / derived_output_stem(label)
    else:
        base = default_final_base(source, out=args.out, name=label)
    if script:
        brand.emit(
            "  "
            + brand.muted("› Aliniez textul corectat (")
            + brand.cream(text_label)
            + brand.muted(") pe vorbirea din ")
            + brand.cream(source.name)
            + brand.muted(f" · Whisper {args.model} ({args.language}) · {args.device}")
        )
    else:
        brand.emit(
            "  "
            + brand.muted("› Transcriu direct ")
            + brand.cream(source.name)
            + brand.muted(
                f" · Whisper {args.model} ({args.language}) · {args.device} · "
                "fără text atașat; pentru text corectat folosește --text"
            )
        )
    brand.emit("  " + brand.muted(f"  Ieșire derivată: {Path(f'{base}.mp4').name} (sursa rămâne neatinsă)"))
    result = build_final_subtitles(
        source,
        text=script or None,
        style=_style_from_args(args),
        model=args.model,
        language=args.language,
        vad=not args.no_vad,
        device=args.device,
        out=base,
        name=label,
        allow_missing_diacritics=args.allow_missing_diacritics,
        progress=_progress_printer(),
    )
    paths = result["paths"]
    brand.emit(
        "  "
        + brand.gold("✓")
        + " "
        + brand.cream("Subtitrări generate: ")
        + brand.gold(paths["ass"])
    )
    brand.emit("  " + brand.muted(describe_final(result)))
    brand.emit(
        "  "
        + brand.muted("SRT: ")
        + brand.cream(paths["srt"])
        + brand.muted(" · JSON: ")
        + brand.cream(paths["json"])
    )
    for warning in result.get("warnings", []):
        brand.emit("  " + brand.warn("! " + warning))
    if not result["cues"]:
        raise FramaFluxError(
            "Nu am găsit vorbire de subtitrat în videoul final; fișierele au rămas goale. "
            "Încearcă alt model Whisper sau dezactivează filtrarea VAD (--no-vad)."
        )
    if args.no_render:
        brand.emit(
            "  "
            + brand.muted("Pentru ardere: ")
            + brand.gold(f'framaflux burn "{source}" "{paths["ass"]}" --name "{label}"')
        )
        brand.emit()
        return 0
    output = Path(f"{base}.mp4")
    brand.emit("  " + brand.muted("› Ard subtitrările într-un MP4 nou (sursa rămâne neatinsă)..."))
    rendered = render_final_video(
        source,
        paths["ass"],
        out_path=output,
        crf=args.crf,
        preset=args.preset,
    )
    brand.emit(
        "  "
        + brand.gold("✓")
        + " "
        + brand.cream(f"Video final cu subtitrări: {rendered['output']}")
        + brand.muted(
            f" · {rendered['size_bytes'] / (1024 * 1024):.1f} MB · "
            f"{rendered['elapsed_seconds']:.1f}s"
        )
    )
    brand.emit("  " + brand.muted("Sursa intactă: ") + brand.cream(str(source)))
    brand.emit()
    return 0


def _cmd_burn(args: argparse.Namespace) -> int:
    brand.emit(brand.banner())
    source = Path(args.video)
    ass_path = Path(args.ass)
    output = default_final_output_path(source, args.out, args.name)
    brand.emit(
        "  "
        + brand.muted("› Ard ")
        + brand.cream(ass_path.name)
        + brand.muted(" în ")
        + brand.cream(source.name)
        + brand.muted(f" -> {output.name} (sursa rămâne neatinsă)")
    )
    rendered = render_final_video(
        source,
        ass_path,
        out_path=output,
        crf=args.crf,
        preset=args.preset,
    )
    brand.emit(
        "  "
        + brand.gold("✓")
        + " "
        + brand.cream(f"Video cu subtitrări: {rendered['output']}")
        + brand.muted(
            f" · {rendered['size_bytes'] / (1024 * 1024):.1f} MB · "
            f"{rendered['elapsed_seconds']:.1f}s"
        )
    )
    brand.emit("  " + brand.muted("Sursa intactă: ") + brand.cream(str(source)))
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

        if args.command == "montage":
            return _cmd_montage(args)

        if args.command == "auto":
            return _cmd_auto(args)

        if args.command == "style":
            return _cmd_style(args)

        if args.command == "render":
            return _cmd_render(args)

        if args.command == "effects":
            return _cmd_effects(args)

        if args.command == "verify":
            return _cmd_verify(args)

        if args.command == "report":
            return _cmd_report(args)

        if args.command == "fonts":
            return _cmd_fonts(args)

        if args.command == "subtitles":
            return _cmd_subtitles(args)

        if args.command == "transcribe":
            return _cmd_transcribe(args)

        if args.command == "final":
            return _cmd_final(args)

        if args.command == "burn":
            return _cmd_burn(args)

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
