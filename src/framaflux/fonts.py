"""Discover installed fonts and check their Romanian diacritics coverage.

Subtitles are only useful if the chosen font can actually draw ``ă â î ș ț``
(and their uppercase forms). This module scans the system font folders plus the
project-local ``assets/fonts/`` and ``studio_data/fonts/`` folders, reports the
family name to use in the ASS style and the glyph coverage. ``fontTools`` is
optional: without it fonts are still listed, but coverage is reported as
unknown and no diacritics validation can be enforced.
"""

from __future__ import annotations

import difflib
import functools
import os
from pathlib import Path
from typing import Any

from .errors import FramaFluxError

ROMANIAN_DIACRITICS = "ăâîșțĂÂÎȘȚ"
LEGACY_DIACRITICS = "şţŞŢ"
FONT_EXTENSIONS = (".ttf", ".otf", ".ttc")
DEFAULT_FONT = "Arial"
# Ordered suggestions the CLI/Studio can show first.
PREFERRED_FAMILIES = (
    "Montserrat",
    "Inter",
    "Poppins",
    "Roboto",
    "Open Sans",
    "Segoe UI",
    "Arial",
    "Verdana",
    "Georgia",
    "Tahoma",
    "Calibri",
    "Trebuchet MS",
)


def font_dirs() -> list[Path]:
    """Existing folders that may contain fonts, in display order."""
    candidates: list[Path] = []
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot")
    if windir:
        candidates.append(Path(windir) / "Fonts")
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(Path(local) / "Microsoft" / "Windows" / "Fonts")
    candidates.extend(
        [
            Path("assets") / "fonts",
            Path("studio_data") / "fonts",
            Path("/usr/share/fonts"),
            Path("/usr/local/share/fonts"),
            Path.home() / ".fonts",
            Path.home() / ".local" / "share" / "fonts",
            Path("/System/Library/Fonts"),
            Path("/Library/Fonts"),
        ]
    )
    seen: set[str] = set()
    result: list[Path] = []
    for path in candidates:
        key = str(path.resolve()).casefold()
        if key in seen or not path.is_dir():
            continue
        seen.add(key)
        result.append(path)
    return result


def _fonttools_available() -> bool:
    try:
        import fontTools.ttLib  # noqa: F401
    except Exception:  # noqa: BLE001  # pragma: no cover - depends on optional extra
        return False
    return True


def has_romanian_glyphs(cmap: dict[int, str] | None) -> bool | None:
    """True when every Romanian diacritic has a glyph; None when unknown."""
    if not cmap:
        return None
    return all(ord(char) in cmap for char in ROMANIAN_DIACRITICS)


def _pick_name(name_table: Any, name_id: int) -> str | None:
    """Read a font name, preferring Windows English entries."""
    try:
        records = list(name_table.names)
    except Exception:  # noqa: BLE001  # pragma: no cover - defensive
        return None
    candidates: list[tuple[int, int, str]] = []
    for record in records:
        if getattr(record, "nameID", None) != name_id:
            continue
        try:
            value = record.toUnicode()
        except Exception:  # noqa: BLE001, S112 - skip unreadable name records
            continue
        value = " ".join(str(value).split())
        if not value:
            continue
        platform = getattr(record, "platformID", 0)
        language = getattr(record, "langID", 0)
        rank = 0 if (platform == 3 and language == 0x409) else 1 if platform == 3 else 2
        candidates.append((rank, len(value), value))
    if not candidates:
        return None
    candidates.sort()
    return candidates[0][2]


def _read_ttfont_meta(font: Any, filename: str) -> dict[str, Any]:
    try:
        name_table = font["name"]
    except KeyError:
        name_table = None
    family = (_pick_name(name_table, 1) if name_table else None) or Path(filename).stem
    style = (_pick_name(name_table, 2) if name_table else None) or "Regular"
    try:
        cmap = font.getBestCmap() or {}
    except Exception:  # noqa: BLE001 - broken cmap means unknown
        cmap = {}
    lowered = style.casefold()
    return {
        "family": family,
        "style": style,
        "file": filename,
        "diacritics": has_romanian_glyphs(cmap),
        "bold": "bold" in lowered or "black" in lowered or "heavy" in lowered,
        "italic": "italic" in lowered or "oblique" in lowered,
    }


def _fallback_meta(filename: str) -> dict[str, Any]:
    stem = Path(filename).stem
    family = stem.split("-")[0].strip() or stem
    lower = stem.casefold()
    return {
        "family": family,
        "style": "Regular",
        "file": filename,
        "diacritics": None,
        "bold": "bold" in lower,
        "italic": "italic" in lower,
    }


def _read_font_file(path: Path) -> list[dict[str, Any]]:
    """Return one meta dict per face in a font file (TTC can hold several)."""
    if not _fonttools_available():
        return [_fallback_meta(path.name)]
    try:
        from fontTools.ttLib import TTCollection, TTFont
    except Exception:  # noqa: BLE001  # pragma: no cover
        return [_fallback_meta(path.name)]
    try:
        if path.suffix.casefold() == ".ttc":
            collection = TTCollection(str(path), lazy=True)
            fonts = list(collection.fonts)
            try:
                collection.close()
            except Exception:  # noqa: BLE001, S110 - closing a lazy reader is best-effort
                pass
        else:
            fonts = [TTFont(str(path), lazy=True, fontNumber=0)]
        metas = []
        for font in fonts:
            try:
                metas.append(_read_ttfont_meta(font, path.name))
            finally:
                close = getattr(font, "close", None)
                if close:
                    try:
                        close()
                    except Exception:  # noqa: BLE001, S110 - closing is best-effort
                        pass
        return metas or [_fallback_meta(path.name)]
    except Exception:  # noqa: BLE001 - unreadable font file: fall back to its name
        return [_fallback_meta(path.name)]


def _fold_dirs(dirs: list[Path] | None) -> tuple[str, ...]:
    if dirs is None:
        dirs = font_dirs()
    return tuple(str(Path(d).resolve()) for d in dirs)


@functools.lru_cache(maxsize=8)
def _scan_fonts_cached(dirs_key: tuple[str, ...]) -> tuple[dict[str, Any], ...]:
    cwd = str(Path.cwd()).casefold()
    groups: dict[str, list[dict[str, Any]]] = {}
    for raw_dir in dirs_key:
        directory = Path(raw_dir)
        is_project = str(directory).casefold().startswith(cwd)
        try:
            entries = sorted(
                (p for p in directory.rglob("*") if p.is_file() and p.suffix.casefold() in FONT_EXTENSIONS),
                key=lambda p: p.name.casefold(),
            )
        except OSError:
            continue
        for path in entries:
            for meta in _read_font_file(path):
                family = str(meta.get("family") or "").strip()
                if not family:
                    continue
                groups.setdefault(family.casefold(), []).append(
                    {
                        "family": family,
                        "file": meta["file"],
                        "path": str(path),
                        "diacritics": meta["diacritics"],
                        "bold": meta["bold"],
                        "italic": meta["italic"],
                        "style": meta["style"],
                        "source": "project" if is_project else "system",
                    }
                )
    result: list[dict[str, Any]] = []
    for faces in groups.values():
        # Prefer the plain Regular face, then a project-local (downloaded) face.
        ordered = sorted(faces, key=lambda f: (f["bold"] or f["italic"], f["source"] != "project"))
        base = ordered[0]
        entry = {key: base[key] for key in ("family", "file", "path", "diacritics", "bold", "italic", "source")}
        entry["styles"] = sorted({face["style"] for face in faces})
        result.append(entry)
    result.sort(key=lambda e: e["family"].casefold())
    return tuple(result)


def list_fonts(dirs: list[Path] | None = None, *, refresh: bool = False) -> list[dict[str, Any]]:
    """List font families with their base file, styles and diacritics coverage."""
    key = _fold_dirs(dirs)
    if refresh:
        _scan_fonts_cached.cache_clear()
    return [dict(item) for item in _scan_fonts_cached(key)]


def clear_cache() -> None:
    _scan_fonts_cached.cache_clear()


def _meta_for_path(path: Path) -> dict[str, Any]:
    metas = _read_font_file(path)
    base = next((m for m in metas if not m["bold"] and not m["italic"]), metas[0])
    return {
        "family": base["family"],
        "file": path.name,
        "path": str(path),
        "diacritics": base["diacritics"],
        "bold": base["bold"],
        "italic": base["italic"],
        "source": "custom",
        "styles": sorted({m["style"] for m in metas}),
    }


def resolve_font(name: str | None, *, allow_missing_diacritics: bool = False) -> dict[str, Any]:
    """Resolve a font family name or font file path; enforce Romanian glyphs."""
    raw = (name or "").strip().strip('"').strip("'")
    if not raw:
        raw = DEFAULT_FONT
    candidate_path = Path(os.path.expandvars(os.path.expanduser(raw)))
    if candidate_path.is_file() and candidate_path.suffix.casefold() in FONT_EXTENSIONS:
        info = _meta_for_path(candidate_path.resolve())
    else:
        fonts = list_fonts()
        target = raw.casefold()
        info = next((f for f in fonts if f["family"].casefold() == target), None)
        if info is None:
            info = next(
                (f for f in fonts if Path(f["file"]).stem.casefold() == target),
                None,
            )
        if info is None:
            pool = sorted({f["family"] for f in fonts if f["diacritics"] is not False})
            suggestions = difflib.get_close_matches(raw, pool, n=5, cutoff=0.4)
            hint = (
                " Variante apropiate: " + ", ".join(suggestions) + "."
                if suggestions
                else ""
            )
            raise FramaFluxError(
                f"Fontul „{raw}” nu a fost găsit. Rulează `framaflux fonts` pentru lista "
                f"fonturilor instalate (sau dă calea unui fișier .ttf/.otf).{hint}"
            )
    if info["diacritics"] is False and not allow_missing_diacritics:
        raise FramaFluxError(
            f"Fontul „{info['family']}” nu are toate diacriticele românești "
            f"({ROMANIAN_DIACRITICS}). Alege un font care le suportă "
            "(vezi `framaflux fonts`) sau treci `--allow-missing-diacritics`."
        )
    return info


def font_is_usable(info: dict[str, Any]) -> bool:
    return info.get("diacritics") is not False
