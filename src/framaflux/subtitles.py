"""Subtitles for FramaFlux: timeline-mapped captions, ASS karaoke and SRT.

Subtitles come from speech in the clips themselves (or the soundtrack). Each
transcribed clip is mapped onto the timeline through its plan segments, so a
word spoken in a clip appears at the exact moment that clip is on screen.

Styling is explicit and chosen by the user: a font family (validated for
Romanian diacritics in :mod:`framaflux.fonts`), a base text color, a highlight
color and how a spoken word changes color:

``jump``    classic karaoke (``\\k``): each word turns to the highlight color
            when it starts being spoken and stays highlighted;
``sweep``   smooth karaoke fill (``\\kf``) with the same timing;
``active``  only the word currently being spoken is in the highlight color and
            it returns to the base color when the word ends.

The ASS file is the render-ready artifact; the JSON sidecar holds style + cues
and is what the Studio preview and re-exports read.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .errors import FramaFluxError
from .fonts import DEFAULT_FONT, resolve_font
from .plan import slugify, validate_plan
from .transcribe import (
    CACHE_DIR,
    DEFAULT_LANGUAGE,
    DEFAULT_MODEL,
    transcribe_file,
)

SUBTITLES_VERSION = 1
STYLE_NAME = "FramaFlux"
POSITIONS = ("bottom", "middle", "top")
HIGHLIGHT_MODES = ("jump", "sweep", "active")
ALIGNMENTS = {"bottom": 2, "middle": 5, "top": 8}

DEFAULT_STYLE: dict[str, Any] = {
    "font": DEFAULT_FONT,
    "font_size": 62,
    "bold": True,
    "italic": False,
    "color": "#FFFFFF",
    "highlight": "#FFD24A",
    "outline_color": "#000000",
    "outline": 4.0,
    "shadow": 2.0,
    "position": "bottom",
    "position_y": None,
    "margin_v": 90,
    "max_chars": 40,
    "max_words": 6,
    "max_duration": 3.5,
    "highlight_mode": "jump",
    "uppercase": False,
    "lead_in": 0.08,
    "hold": 0.35,
}

_HEX_COLOR = re.compile(r"^#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
_ATTACH_LEADING = set(",.!?;:%)]}»”’…-–—/")
_MIN_WORD_CLIP = 0.03
_MIN_CUE = 0.12
_GAP_SPLIT = 0.7


# --------------------------------------------------------------------------- colors


def parse_color(value: Any, field: str = "culoare") -> tuple[int, int, int]:
    """Parse ``#RGB`` / ``#RRGGBB`` (with or without ``#``) into (r, g, b)."""
    text = str(value or "").strip()
    match = _HEX_COLOR.fullmatch(text)
    if not match:
        raise FramaFluxError(
            f"Culoarea „{text}” pentru {field} nu este validă. Folosește hexazecimal, "
            "de exemplu #FFD24A sau #fff."
        )
    digits = match.group(1)
    if len(digits) == 3:
        digits = "".join(ch * 2 for ch in digits)
    return int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16)


def normalize_color(value: Any, field: str = "culoare") -> str:
    r, g, b = parse_color(value, field)
    return f"#{r:02X}{g:02X}{b:02X}"


def color_bgr(rgb: tuple[int, int, int]) -> str:
    return f"&H{rgb[2]:02X}{rgb[1]:02X}{rgb[0]:02X}&"


def ass_color(rgb: tuple[int, int, int], alpha: int = 0) -> str:
    """ASS colour in &HAABBGGRR form (alpha 00 = opaque)."""
    return f"&H{alpha & 0xFF:02X}{rgb[2]:02X}{rgb[1]:02X}{rgb[0]:02X}"


# --------------------------------------------------------------------------- style


def _number(style: dict[str, Any], key: str, low: float, high: float, *, integer: bool = False) -> Any:
    raw = style.get(key, DEFAULT_STYLE[key])
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise FramaFluxError(f"Valoarea „{raw}” pentru {key} nu este numerică.") from exc
    if not (low <= value <= high):
        raise FramaFluxError(f"{key} trebuie să fie între {low:g} și {high:g} (primit: {value:g}).")
    return round(value) if integer else round(value, 2)


def normalize_style(style: dict[str, Any] | None = None) -> dict[str, Any]:
    """Merge user style over defaults and validate every field."""
    merged = dict(DEFAULT_STYLE)
    if style:
        if not isinstance(style, dict):
            raise FramaFluxError("Stilul de subtitrări trebuie să fie un obiect JSON.")
        for key in DEFAULT_STYLE:
            if key in style and style[key] is not None:
                merged[key] = style[key]
    font = str(merged.get("font") or DEFAULT_FONT).strip() or DEFAULT_FONT
    position = str(merged.get("position") or "bottom").strip().lower()
    if position not in POSITIONS:
        raise FramaFluxError(
            f"Poziția „{position}” nu este acceptată. Alege: {', '.join(POSITIONS)}."
        )
    mode = str(merged.get("highlight_mode") or "jump").strip().lower()
    if mode not in HIGHLIGHT_MODES:
        raise FramaFluxError(
            f"Modul de evidențiere „{mode}” nu este acceptat. Alege: {', '.join(HIGHLIGHT_MODES)}."
        )
    raw_y = merged.get("position_y")
    position_y = (
        None if raw_y is None or raw_y == "" else _number(merged, "position_y", 0.02, 0.98)
    )
    return {
        "font": font,
        "font_size": _number(merged, "font_size", 12, 300, integer=True),
        "bold": bool(merged.get("bold")),
        "italic": bool(merged.get("italic")),
        "color": normalize_color(merged.get("color"), "culoarea de bază"),
        "highlight": normalize_color(merged.get("highlight"), "culoarea de evidențiere"),
        "outline_color": normalize_color(merged.get("outline_color"), "contur"),
        "outline": _number(merged, "outline", 0, 20),
        "shadow": _number(merged, "shadow", 0, 20),
        "position": position,
        "position_y": position_y,
        "margin_v": _number(merged, "margin_v", 0, 2000, integer=True),
        "max_chars": _number(merged, "max_chars", 8, 160, integer=True),
        "max_words": _number(merged, "max_words", 1, 24, integer=True),
        "max_duration": _number(merged, "max_duration", 0.3, 15),
        "highlight_mode": mode,
        "uppercase": bool(merged.get("uppercase")),
        "lead_in": _number(merged, "lead_in", 0, 1),
        "hold": _number(merged, "hold", 0, 2),
    }


def prepare_style(style: dict[str, Any] | None = None, *, allow_missing_diacritics: bool = False) -> dict[str, Any]:
    """Normalize style and resolve/validate the font (Romanian diacritics)."""
    resolved = normalize_style(style)
    font_info = resolve_font(resolved["font"], allow_missing_diacritics=allow_missing_diacritics)
    resolved["font"] = str(font_info["family"])
    return resolved


# --------------------------------------------------------------------------- tokens


def clean_token(text: Any) -> str:
    """One spoken token: collapse whitespace, drop ASS-breaking control chars."""
    value = " ".join(str(text or "").replace("\r", " ").replace("\n", " ").split())
    return value.strip()


def has_letters(token: str) -> bool:
    return any(ch.isalnum() for ch in token)


def token_attaches(token: str) -> bool:
    """True when a token should stick to the previous one (``-a``, ``,da``)."""
    return bool(token) and token[0] in _ATTACH_LEADING


def join_tokens(tokens: list[str]) -> str:
    """Join word tokens with spaces, keeping enclitics attached (S-a, -l, etc.)."""
    out = ""
    for token in tokens:
        if out and not token_attaches(token):
            out += " "
        out += token
    return out


def styled_tokens(words: list[dict[str, Any]], style: dict[str, Any]) -> list[str]:
    upper = bool(style.get("uppercase"))
    return [str(word["text"]).upper() if upper else str(word["text"]) for word in words]


# --------------------------------------------------------------------------- cues


def map_segment_words(
    segment: dict[str, Any],
    words: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Map clip-level word timings into timeline time, clamped to the segment."""
    tl_start = float(segment["timeline_start"])
    tl_end = float(segment["timeline_end"])
    src_in = float(segment["source_in"])
    src_out = float(segment["source_out"])
    span = max(0.0, tl_end - tl_start)
    mapped: list[dict[str, Any]] = []
    for word in words:
        token = clean_token(word.get("text"))
        if not token or not has_letters(token):
            continue
        try:
            start = float(word["start"])
            end = float(word["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if end <= src_in or start >= src_out:
            continue
        start = tl_start + max(0.0, min(span, start - src_in))
        end = tl_start + max(0.0, min(span, end - src_in))
        if end - start < _MIN_WORD_CLIP:
            continue
        mapped.append({"start": round(start, 3), "end": round(end, 3), "text": token})
    mapped.sort(key=lambda w: (w["start"], w["end"]))
    return mapped


def map_timeline_words(words: list[dict[str, Any]], duration: float) -> list[dict[str, Any]]:
    """Map soundtrack-level words directly onto the timeline [0, duration]."""
    mapped: list[dict[str, Any]] = []
    for word in words:
        token = clean_token(word.get("text"))
        if not token or not has_letters(token):
            continue
        try:
            start = max(0.0, float(word["start"]))
            end = min(float(duration), float(word["end"]))
        except (KeyError, TypeError, ValueError):
            continue
        if end - start < _MIN_WORD_CLIP:
            continue
        mapped.append({"start": round(start, 3), "end": round(end, 3), "text": token})
    mapped.sort(key=lambda w: (w["start"], w["end"]))
    return mapped


def _display_length(words: list[dict[str, Any]]) -> int:
    return len(join_tokens([str(w["text"]) for w in words]))


_SENTENCE_END = (".", "!", "?", "…")
_SENTENCE_TRAILERS = "\"')]»”’"


def ends_sentence(text: Any) -> bool:
    """True when a token closes a sentence („sector.”, „Da!”, „…?”)."""
    cleaned = str(text or "").strip().rstrip(_SENTENCE_TRAILERS)
    return bool(cleaned) and cleaned.endswith(_SENTENCE_END)


def _group_segment_words(
    words: list[dict[str, Any]],
    *,
    max_chars: int,
    max_words: int,
    max_duration: float,
) -> list[list[dict[str, Any]]]:
    groups: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for word in words:
        if not current:
            current = [word]
            continue
        previous = current[-1]
        too_many = len(current) >= max_words
        too_long = _display_length([*current, word]) > max_chars
        too_span = word["end"] - current[0]["start"] > max_duration
        big_gap = word["start"] - previous["end"] > _GAP_SPLIT
        # A sentence end usually means another speaker: start a new caption.
        sentence_end = ends_sentence(previous["text"])
        if too_many or too_long or too_span or big_gap or sentence_end:
            groups.append(current)
            current = [word]
        else:
            current.append(word)
    if current:
        groups.append(current)
    return groups


def _cues_for_range(
    words: list[dict[str, Any]],
    range_start: float,
    range_end: float,
    style: dict[str, Any],
) -> list[dict[str, Any]]:
    """Group words into non-overlapping cues inside [range_start, range_end]."""
    if not words:
        return []
    groups = _group_segment_words(
        words,
        max_chars=int(style["max_chars"]),
        max_words=int(style["max_words"]),
        max_duration=float(style["max_duration"]),
    )
    lead_in = float(style["lead_in"])
    hold = float(style["hold"])
    cues: list[dict[str, Any]] = []
    for group in groups:
        start = max(range_start, group[0]["start"] - lead_in)
        end = min(range_end, group[-1]["end"] + hold)
        if end - start < _MIN_CUE:
            start = max(range_start, group[0]["start"])
            end = min(range_end, max(group[-1]["end"], start + _MIN_CUE))
        if end - start < _MIN_WORD_CLIP:
            continue
        cues.append(
            {
                "start": round(start, 3),
                "end": round(end, 3),
                "text": join_tokens([str(w["text"]) for w in group]),
                "words": [
                    {
                        "start": round(float(w["start"]), 3),
                        "end": round(float(w["end"]), 3),
                        "text": str(w["text"]),
                    }
                    for w in group
                ],
            }
        )
    # Never overlap: a cue ends no later than the next cue starts.
    for index in range(len(cues) - 1):
        if cues[index]["end"] > cues[index + 1]["start"]:
            cues[index]["end"] = round(max(cues[index]["start"] + 0.04, cues[index + 1]["start"]), 3)
    return [cue for cue in cues if cue["end"] - cue["start"] >= _MIN_WORD_CLIP]


def timeline_cues(
    words: list[dict[str, Any]],
    duration: float,
    style: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Build karaoke cues directly on a video/audio timeline [0, duration]."""
    st = normalize_style(style)
    span = max(0.0, float(duration))
    mapped = map_timeline_words(words, span)
    return _cues_for_range(mapped, 0.0, span, st)


def build_cues(
    plan: dict[str, Any],
    words_by_file: dict[str, list[dict[str, Any]]],
    *,
    style: dict[str, Any] | None = None,
    source: str = "clips",
) -> list[dict[str, Any]]:
    """Turn per-clip (or soundtrack) word lists into timeline subtitle cues."""
    validate_plan(plan)
    st = normalize_style(style)
    if source == "music":
        duration = float(plan["timeline"]["duration"])
        words = map_timeline_words(words_by_file.get("", []) or [], duration)
        return _cues_for_range(words, 0.0, duration, st)
    if source != "clips":
        raise FramaFluxError("Sursa subtitrărilor trebuie „clips” sau „music”.")
    cues: list[dict[str, Any]] = []
    for segment in plan["segments"]:
        file_words = words_by_file.get(str(segment["clip"])) or []
        if not file_words:
            continue
        mapped = map_segment_words(segment, file_words)
        seg_cues = _cues_for_range(
            mapped,
            float(segment["timeline_start"]),
            float(segment["timeline_end"]),
            st,
        )
        seg_index = int(segment.get("index", 0))
        seg_clip = str(segment.get("clip", ""))
        for cue in seg_cues:
            cue["segment"] = seg_index
            cue["clip"] = seg_clip
        cues.extend(seg_cues)
    cues.sort(key=lambda cue: (cue["start"], cue["end"]))
    return cues


# --------------------------------------------------------------------------- ASS / SRT


def format_ass_time(seconds: float) -> str:
    """ASS timestamp H:MM:SS.cc (centiseconds, rounded)."""
    total_cs = max(0, round(float(seconds) * 100))
    cs = total_cs % 100
    total_s = total_cs // 100
    s = total_s % 60
    m = (total_s // 60) % 60
    h = total_s // 3600
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def format_srt_time(seconds: float) -> str:
    """SRT timestamp HH:MM:SS,mmm."""
    total_ms = max(0, round(float(seconds) * 1000))
    ms = total_ms % 1000
    total_s = total_ms // 1000
    s = total_s % 60
    m = (total_s // 60) % 60
    h = total_s // 3600
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def escape_ass_text(text: str) -> str:
    """Escape literal braces so words stay text and never open override blocks."""
    return clean_token(text).replace("{", "\\{").replace("}", "\\}")


def karaoke_ass_text(
    words: list[dict[str, Any]],
    cue_start: float,
    cue_end: float,
    style: dict[str, Any],
) -> str:
    """ASS dialogue text that recolors every word at the right moment."""
    st = normalize_style(style)
    tokens = styled_tokens(words, st)
    if not tokens:
        return ""
    highlight = color_bgr(parse_color(st["highlight"], "culoarea de evidențiere"))
    base = color_bgr(parse_color(st["color"], "culoarea de bază"))
    mode = st["highlight_mode"]

    def sep_for(index: int) -> str:
        if index == 0:
            return ""
        raw = tokens[index]
        return "" if token_attaches(raw) else " "

    if mode in ("jump", "sweep"):
        tag = "k" if mode == "jump" else "kf"
        total_cs = max(1, round((float(cue_end) - float(cue_start)) * 100))
        parts: list[str] = []
        previous_cs = 0
        for index, (word, token) in enumerate(zip(words, tokens, strict=True)):
            word_cs = round((float(word["start"]) - float(cue_start)) * 100)
            word_cs = max(previous_cs, min(total_cs, word_cs))
            gap = word_cs - previous_cs
            parts.append(f"{{\\{tag}{gap}}}{sep_for(index)}{escape_ass_text(token)}")
            previous_cs = word_cs
        tail = max(0, total_cs - previous_cs)
        if tail:
            parts.append(f"{{\\{tag}{tail}}}")
        return "".join(parts)

    # active: only the word being spoken is highlighted, then it reverts.
    span_ms = max(1, round((float(cue_end) - float(cue_start)) * 1000))
    parts = []
    for index, (word, token) in enumerate(zip(words, tokens, strict=True)):
        start_ms = round((float(word["start"]) - float(cue_start)) * 1000)
        end_ms = round((float(word["end"]) - float(cue_start)) * 1000)
        start_ms = max(0, min(span_ms, start_ms))
        end_ms = max(start_ms + 1, min(span_ms, end_ms))
        block = (
            f"{{\\1c{base}\\t({start_ms},{start_ms + 1},\\1c{highlight})"
            f"\\t({end_ms},{end_ms + 1},\\1c{base})}}"
        )
        parts.append(f"{block}{sep_for(index)}{escape_ass_text(token)}")
    return "".join(parts)


def words_from_text(text: str, start: float, end: float) -> list[dict[str, Any]]:
    """Spread a caption's words over its window, proportionally to their length."""
    tokens = [token for token in str(text).split() if token]
    if not tokens:
        return []
    span = max(0.02, float(end) - float(start))
    weights = [max(1, len(token)) for token in tokens]
    total = float(sum(weights))
    words: list[dict[str, Any]] = []
    cursor = float(start)
    for token, weight in zip(tokens, weights, strict=True):
        length = span * weight / total
        words.append(
            {"start": round(cursor, 3), "end": round(cursor + length, 3), "text": token}
        )
        cursor += length
    words[-1]["end"] = round(float(end), 3)
    return words


def retime_words(words: list[dict[str, Any]], start: float, end: float) -> list[dict[str, Any]]:
    """Scale existing word timings into a new [start, end] window."""
    if not words:
        return words_from_text("", start, end)
    first = float(words[0].get("start") or 0.0)
    last = float(words[-1].get("end") or first)
    span = max(1e-6, last - first)
    target = max(0.02, float(end) - float(start))
    ratio = target / span
    return [
        {
            **word,
            "start": round(float(start) + (float(word.get("start") or first) - first) * ratio, 3),
            "end": round(float(start) + (float(word.get("end") or first) - first) * ratio, 3),
        }
        for word in words
    ]


def edit_cues(
    edits: list[dict[str, Any]],
    old_cues: list[dict[str, Any]] | None = None,
    duration: float | None = None,
) -> list[dict[str, Any]]:
    """Validate user-edited caption rows and rebuild their word timings.

    Each edit is ``{start, end, text}``. When the text of a row is unchanged,
    its Whisper word timings are kept and only scaled to the new window;
    otherwise the words are spread over the window. Rows are returned sorted.
    """
    previous = list(old_cues or [])
    result: list[dict[str, Any]] = []
    for index, edit in enumerate(edits):
        try:
            start = float(edit.get("start"))
            end = float(edit.get("end"))
        except (TypeError, ValueError) as exc:
            raise FramaFluxError(f"Rândul {index + 1}: timpii nu sunt numerici.") from exc
        text = " ".join(str(edit.get("text") or "").split())
        if not text:
            raise FramaFluxError(f"Rândul {index + 1}: textul este gol.")
        if duration:
            end = min(end, float(duration))
            start = min(start, max(0.0, float(duration) - 0.02))
        if end <= start:
            raise FramaFluxError(
                f"Rândul {index + 1}: sfârșitul ({end:.2f}s) trebuie să fie după început ({start:.2f}s)."
            )
        old = previous[index] if index < len(previous) else None
        old_text = " ".join(str((old or {}).get("text") or "").split())
        words = (
            retime_words(list(old.get("words") or []), start, end)
            if old is not None and old_text == text and old.get("words")
            else words_from_text(text, start, end)
        )
        result.append(
            {
                "start": round(start, 3),
                "end": round(end, 3),
                "text": text,
                "words": words,
                "edited": True,
            }
        )
    result.sort(key=lambda cue: (cue["start"], cue["end"]))
    return result


def regroup_cues(
    cues: list[dict[str, Any]], style: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Re-split existing cues into shorter captions, keeping the word timings.

    Useful after generation (or after a manual edit) to apply the sentence-end
    rule to captions that were built before it: the words and their Whisper
    times are untouched, only the caption boundaries change.
    """
    st = normalize_style(style)
    result: list[dict[str, Any]] = []
    for cue in cues:
        words = [word for word in (cue.get("words") or []) if has_letters(clean_token(word.get("text")))]
        if not words:
            result.append(cue)
            continue
        groups = _group_segment_words(
            words,
            max_chars=int(st["max_chars"]),
            max_words=int(st["max_words"]),
            max_duration=float(st["max_duration"]),
        )
        for group in groups:
            result.append(
                {
                    "start": round(float(group[0]["start"]), 3),
                    "end": round(float(group[-1]["end"]), 3),
                    "text": join_tokens([str(word["text"]) for word in group]),
                    "words": [
                        {
                            "start": round(float(word["start"]), 3),
                            "end": round(float(word["end"]), 3),
                            "text": str(word["text"]),
                        }
                        for word in group
                    ],
                    "regrouped": True,
                }
            )
    return result


def _style_line(
    style: dict[str, Any], *, title: str = "", height: int | None = None
) -> str:
    st = normalize_style(style)
    base = parse_color(st["color"], "culoarea de bază")
    highlight = parse_color(st["highlight"], "culoarea de evidențiere")
    outline = parse_color(st["outline_color"], "contur")
    if st.get("position_y") is not None and height:
        # Any vertical spot: keep bottom alignment and push the line up with
        # MarginV, so intermediate positions (e.g. between middle and top) work.
        canvas = max(160, int(height))
        margin = canvas * (1.0 - float(st["position_y"])) - float(st["font_size"]) * 0.55
        margin_v = round(min(max(0.0, margin), canvas - float(st["font_size"])))
        align = 2
    else:
        align = ALIGNMENTS[st["position"]]
        margin_v = int(st["margin_v"])
    return (
        f"Style: {STYLE_NAME},{st['font']},{st['font_size']},{ass_color(highlight)},"
        f"{ass_color(base)},{ass_color(outline)},&H80000000,{-1 if st['bold'] else 0},"
        f"{-1 if st['italic'] else 0},0,0,100,100,0,0,1,{st['outline']:g},{st['shadow']:g},"
        f"{align},60,60,{margin_v},1"
    )


def build_ass(
    cues: list[dict[str, Any]],
    style: dict[str, Any] | None,
    width: int = 1920,
    height: int = 1080,
    *,
    title: str = "FramaFlux",
) -> str:
    """Full ASS script with one FramaFlux style and karaoke-colored cues."""
    st = normalize_style(style)
    width = max(160, int(width))
    height = max(160, int(height))
    lines = [
        "[Script Info]",
        f"Title: {title}",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: TV.709",
        "",
        "[V4+ Styles]",
        (
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
            "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
            "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding"
        ),
        _style_line(st, height=height),
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for cue in cues:
        words = [
            {"start": w["start"], "end": w["end"], "text": str(w["text"])}
            for w in (cue.get("words") or [])
            if has_letters(clean_token(w.get("text")))
        ]
        if not words:
            continue
        start = float(cue["start"])
        end = float(cue["end"])
        if end <= start:
            continue
        text = karaoke_ass_text(words, start, end, st)
        lines.append(
            f"Dialogue: 0,{format_ass_time(start)},{format_ass_time(end)},{STYLE_NAME},,0,0,0,,{text}"
        )
    return "\n".join(lines) + "\n"


def build_srt(cues: list[dict[str, Any]], style: dict[str, Any] | None = None) -> str:
    """Plain SRT companion (no karaoke colors; honors uppercase style)."""
    st = normalize_style(style)
    blocks: list[str] = []
    number = 0
    for cue in cues:
        start = float(cue["start"])
        end = float(cue["end"])
        if end <= start:
            continue
        text = clean_token(cue.get("text") or join_tokens([str(w["text"]) for w in cue.get("words", [])]))
        if not text:
            continue
        if st["uppercase"]:
            text = text.upper()
        number += 1
        blocks.append(
            f"{number}\n{format_srt_time(start)} --> {format_srt_time(end)}\n{text}\n"
        )
    return "\n".join(blocks)


# --------------------------------------------------------------------------- export


def subtitle_base_path(plan: dict[str, Any], out: str | Path | None = None) -> Path:
    """Base path (without extension) for the .ass/.srt/.json subtitle files."""
    if out:
        path = Path(out)
        if path.suffix.casefold() in {".ass", ".srt", ".json"}:
            path = path.with_suffix("")
        return path
    slug = slugify((plan.get("project") or {}).get("name")) or "montaj"
    return Path("output") / f"{slug}_subtitles"


def subtitle_files(plan: dict[str, Any], out: str | Path | None = None) -> dict[str, Path]:
    base = subtitle_base_path(plan, out)
    return {
        "ass": Path(f"{base}.ass"),
        "srt": Path(f"{base}.srt"),
        "json": Path(f"{base}.json"),
    }


def write_subtitle_bundle(
    base: str | Path,
    cues: list[dict[str, Any]],
    style: dict[str, Any] | None,
    *,
    name: str = "montaj",
    slug: str | None = None,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    source: str = "final",
    model: str = DEFAULT_MODEL,
    language: str = DEFAULT_LANGUAGE,
    stats: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Path]:
    """Write the .ass, .srt and .json sidecars for any timeline (plan or media).

    ``base`` is a path without subtitle extension (or one ending in
    .ass/.srt/.json, whose suffix is replaced).
    """
    st = normalize_style(style)
    base_path = Path(base)
    if base_path.suffix.casefold() in {".ass", ".srt", ".json"}:
        base_path = base_path.with_suffix("")
    paths = subtitle_files({"project": {"name": name}}, base_path)
    ass_text = build_ass(cues, st, width, height, title=f"FramaFlux — {name}")
    srt_text = build_srt(cues, st)
    payload: dict[str, Any] = {
        "version": SUBTITLES_VERSION,
        "project": {
            "name": name,
            "slug": str(slug or slugify(name) or "framaflux"),
            "width": int(width),
            "height": int(height),
            "fps": int(fps),
        },
        "source": source,
        "model": model,
        "language": language,
        "style": st,
        "stats": stats or {},
        "warnings": list(warnings or []),
        "cues": cues,
    }
    if extra:
        for key, value in extra.items():
            if key not in payload:
                payload[key] = value
    try:
        paths["ass"].parent.mkdir(parents=True, exist_ok=True)
        paths["ass"].write_text(ass_text, encoding="utf-8")
        paths["srt"].write_text(srt_text, encoding="utf-8")
        paths["json"].write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except OSError as exc:
        raise FramaFluxError(f"Nu pot scrie subtitrările: {exc}") from exc
    return paths


def write_subtitle_files(
    plan: dict[str, Any],
    cues: list[dict[str, Any]],
    style: dict[str, Any],
    *,
    out: str | Path | None = None,
    source: str = "clips",
    model: str = DEFAULT_MODEL,
    language: str = DEFAULT_LANGUAGE,
    stats: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
) -> dict[str, Path]:
    """Write the .ass, .srt and .json sidecar for the given plan cues."""
    validate_plan(plan)
    project = plan.get("project") or {}
    return write_subtitle_bundle(
        subtitle_base_path(plan, out),
        cues,
        style,
        name=str(project.get("name") or "montaj"),
        slug=str(project.get("slug") or ""),
        width=int(project.get("width") or 1920),
        height=int(project.get("height") or 1080),
        fps=int(project.get("fps") or 30),
        source=source,
        model=model,
        language=language,
        stats=stats,
        warnings=warnings,
    )


def read_subtitle_style(path: str | Path) -> dict[str, Any] | None:
    """Read the style from a subtitles JSON sidecar (if it is one)."""
    source = Path(path)
    if source.suffix.casefold() != ".json" or not source.is_file():
        return None
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(payload, dict) and isinstance(payload.get("style"), dict):
        return payload["style"]
    return None


# --------------------------------------------------------------------------- pipeline


def build_subtitles(
    plan: dict[str, Any],
    *,
    style: dict[str, Any] | None = None,
    source: str = "clips",
    model: str = DEFAULT_MODEL,
    language: str = DEFAULT_LANGUAGE or "ro",
    vad: bool = True,
    device: str = "auto",
    compute_type: str = "auto",
    cache_dir: str | Path = CACHE_DIR,
    out: str | Path | None = None,
    allow_missing_diacritics: bool = False,
    progress: Callable[[str, int, int, str], None] | None = None,
    transcribe_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Transcribe the plan's speech, map it to the timeline and export files.

    ``progress(stage, done, total, detail)`` is called while clips are
    transcribed (stage ``transcribe``) and when files are written (``export``).
    """
    validate_plan(plan)
    if source not in ("clips", "music"):
        raise FramaFluxError("Sursa subtitrărilor trebuie „clips” sau „music”.")
    st = prepare_style(style, allow_missing_diacritics=allow_missing_diacritics)
    transcribe = transcribe_fn or transcribe_file
    warnings: list[str] = []
    words_by_file: dict[str, list[dict[str, Any]]] = {}
    loaded_device = device
    loaded_compute = compute_type

    def _loaded(_model: str, used_device: str, used_compute: str, _seconds: float) -> None:
        nonlocal loaded_device, loaded_compute
        loaded_device, loaded_compute = used_device, used_compute

    cached_count = 0
    clips_with_speech = 0
    if source == "clips":
        folder = Path(str((plan.get("clips") or {}).get("folder") or ""))
        files: list[str] = []
        for segment in plan["segments"]:
            name = str(segment["clip"])
            if name not in files:
                files.append(name)
        total = len(files)
        for index, name in enumerate(files, start=1):
            path = folder / name
            if not path.is_file():
                raise FramaFluxError(f"Clipul lipsește din folder: {path}")
            if progress is not None:
                progress("transcribe", index - 1, total, name)
            result = transcribe(
                path,
                model=model,
                language=language,
                vad=vad,
                device=device,
                compute_type=compute_type,
                cache_dir=cache_dir,
                on_loaded=_loaded,
            )
            words = list(result.get("words") or [])
            words_by_file[name] = words
            if result.get("cached"):
                cached_count += 1
            else:
                loaded_device = str(result.get("device") or loaded_device)
                loaded_compute = str(result.get("compute_type") or loaded_compute)
            if words:
                clips_with_speech += 1
            if progress is not None:
                progress("transcribe", index, total, name)
        cues = build_cues(plan, words_by_file, style=st, source="clips")
        transcribed = total
    else:
        music_file = Path(str((plan.get("audio") or {}).get("file") or ""))
        if not music_file.is_file():
            raise FramaFluxError(f"Piesa audio nu există: {music_file}")
        if progress is not None:
            progress("transcribe", 0, 1, music_file.name)
        result = transcribe(
            music_file,
            model=model,
            language=language,
            vad=vad,
            device=device,
            compute_type=compute_type,
            cache_dir=cache_dir,
            on_loaded=_loaded,
        )
        words = list(result.get("words") or [])
        words_by_file[""] = words
        if result.get("cached"):
            cached_count += 1
        else:
            loaded_device = str(result.get("device") or loaded_device)
            loaded_compute = str(result.get("compute_type") or loaded_compute)
        if words:
            clips_with_speech += 1
        cues = build_cues(plan, words_by_file, style=st, source="music")
        transcribed = 1

    if not cues:
        if source == "clips":
            warnings.append(
                "Nu am găsit vorbire în clipuri (niciun cuvânt rostit în segmentele planului); "
                "subtitrările sunt goale."
            )
        else:
            warnings.append(
                "Nu am găsit vorbire în piesă (modelul poate fi prea mic pentru versuri sau piesa "
                "este instrumentală); subtitrările sunt goale."
            )

    segments_with_speech = len(
        {(c.get("segment"), c.get("clip")) for c in cues if c.get("segment") is not None}
    )
    if transcribed and cached_count >= transcribed:
        # Everything came from the on-disk cache: no model ran in this process.
        loaded_device, loaded_compute = "cache", "cache"
    stats = {
        "source": source,
        "model": model,
        "language": language,
        "device": loaded_device,
        "compute_type": loaded_compute,
        "vad": vad,
        "clips_transcribed": transcribed,
        "clips_with_speech": clips_with_speech,
        "cached_clips": cached_count,
        "font": st["font"],
        "diacritics_checked": resolve_font(st["font"]).get("diacritics"),
        "cues": len(cues),
        "words": sum(len(c.get("words") or []) for c in cues),
        "segments": len(plan["segments"]),
        "segments_with_speech": segments_with_speech if source == "clips" else None,
    }
    if progress is not None:
        progress("export", 0, 1, "subtitrări")
    paths = write_subtitle_files(
        plan,
        cues,
        st,
        out=out,
        source=source,
        model=model,
        language=language,
        stats=stats,
        warnings=warnings,
    )
    if progress is not None:
        progress("export", 1, 1, "subtitrări")
    return {
        "paths": {key: str(value) for key, value in paths.items()},
        "style": st,
        "cues": cues,
        "stats": stats,
        "warnings": warnings,
    }


def describe_subtitles(result: dict[str, Any]) -> str:
    """One-line Romanian summary of a subtitle build (used by CLI and Studio)."""
    stats = result["stats"]
    style = result["style"]
    mode_text = {"jump": "karaoke", "sweep": "umplere karaoke", "active": "doar cuvântul rostit"}[
        style["highlight_mode"]
    ]
    segments = (
        f" · {stats['segments_with_speech']}/{stats['segments']} segmente cu vorbire"
        if stats.get("segments_with_speech") is not None
        else ""
    )
    source_text = "vorbirea din clipuri" if stats["source"] == "clips" else "vorbirea din piesă"
    engine_text = (
        "din cache"
        if stats["device"] == "cache"
        else f"{stats['device']}/{stats['compute_type']}"
    )
    return (
        f"{stats['cues']} captions · {stats['words']} cuvinte{segments} · "
        f"font {style['font']} {style['font_size']} px · "
        f"{style['color']} → {style['highlight']} ({mode_text}) · "
        f"sursă: {source_text} ({stats['model']}, {stats['language'] or 'auto'}, "
        f"{engine_text})"
    )
