"""Human-readable plan report (Markdown), shown before rendering.

The plan JSON is the single source of truth for the timeline. This module turns
it into a Markdown report that a person (or the chat agent) can read and
approve: what was chosen, why each cut lands where it does, the clip order,
warnings and the exact next commands. It never touches the source media.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from .errors import FramaFluxError
from .plan import slugify, validate_plan

TAGLINE = (
    "> **Black is the stage. Gold is the light.**  \n"
    "> *Edit video at the speed of thought!*"
)


def _ro(value: float, digits: int = 2) -> str:
    """Format a number with a Romanian decimal comma (no thousands grouping)."""
    return f"{float(value):.{digits}f}".replace(".", ",")


def _cell(value: Any) -> str:
    """Make a value safe inside a Markdown table cell."""
    text = " ".join(str(value).split())
    return text.replace("|", "\\|")


def _code(value: Any) -> str:
    text = " ".join(str(value).split())
    return f"`{text.replace('`', 'ˋ')}`"


def default_report_path(plan: dict[str, Any], out: str | Path | None = None) -> Path:
    if out:
        return Path(out)
    slug = slugify((plan.get("project") or {}).get("name")) or "montaj"
    return Path("output") / f"{slug}_raport.md"


def _cut_mode_text(diag: dict[str, Any], timeline: dict[str, Any]) -> str:
    if diag.get("used_cut_mode") == "music":
        return "automat, după muzică (accent, schimbări de notă/ritm, energie)"
    every = timeline.get("cut_every_beats", 2)
    if diag.get("cut_fallback"):
        return f"fix de rezervă, la fiecare {every} bătăi"
    return f"fix, la fiecare {every} bătăi"


def _order_text(diag: dict[str, Any], clips: dict[str, Any]) -> str:
    if diag.get("order_used") == "chronological":
        return (
            "cronologică după ora filmării "
            f"({diag.get('clips_with_recorded_time', 0)}/{clips.get('count', 0)} clipuri cu timestamp)"
        )
    if diag.get("order_used") == "manual":
        return f"aleasă manual, în ordinea dată ({clips.get('count', 0)} clipuri)"
    return "ordinea din folder"


def _spacing_text(diag: dict[str, Any]) -> str:
    if "cut_spacing_min" not in diag:
        return ""
    return (
        f"{diag['cut_spacing_min']}–{diag['cut_spacing_max']} bătăi "
        f"(medie {_ro(diag.get('cut_spacing_mean', 0.0), 1)} bătăi)"
    )


def _build_montage_report(
    plan: dict[str, Any], *, plan_path: str | Path | None = None
) -> str:
    """Markdown report for a Montaj plan (one long recording, no music)."""
    project = plan["project"]
    timeline = plan["timeline"]
    audio = plan.get("audio") or {}
    clips = plan["clips"]
    diag = plan["diagnostics"]
    segments = plan["segments"]

    name = str(project.get("name") or "Montaj")
    slug = str(project.get("slug") or slugify(name))
    width = project.get("width", 0)
    height = project.get("height", 0)
    fps = project.get("fps", 0)
    duration = float(timeline.get("duration", 0.0))
    target = float(timeline.get("target_duration", 0.0))
    tolerance = float(timeline.get("duration_tolerance", 2.0))
    total_frames = int(timeline.get("total_frames") or timeline.get("end_frame") or 0)
    segment_count = len(segments)
    cuts = int(diag.get("cuts", max(segment_count - 1, 0)))
    used_mode = str(diag.get("used_cut_mode") or timeline.get("cut_mode") or "highlights")
    mode_text = {
        "pauses": "tăierea pauzelor (păstrez intervalele vorbite)",
        "highlights": "momentele cele mai interesante (mișcare, claritate, culoare)",
    }.get(used_mode, used_mode)
    source_name = str((clips.get("order") or [""])[0] or "—")
    audio_text = (
        "sunetul original al filmării, tăiat pe segmente"
        if str(audio.get("source") or "source") == "source"
        else "fără pistă audio (liniște)"
    )
    original_duration = float(diag.get("original_duration") or timeline.get("source_duration") or 0.0)
    silence_seconds = float(diag.get("silence_seconds") or 0.0)
    warnings = [str(w) for w in (diag.get("warnings") or [])]
    interest = diag.get("average_interest")
    plan_file = str(plan_path) if plan_path else f"output/{slug}_plan.json"

    lines: list[str] = []
    add = lines.append
    add(f"# FramaFlux — Raport de montaj: {name}")
    add("")
    add(TAGLINE)
    add("")
    add(
        f"Raport generat din planul JSON {_code(plan_file)} — același plan folosit la "
        "randare și verificare. Filmarea originală rămâne neatinsă."
    )
    add("")
    add("## Pe scurt")
    add("")
    add("| Ce | Valoare |")
    add("|---|---|")
    add(f"| Proiect | {_cell(name)} {_code(slug)} |")
    add(f"| Format | {width}×{height} · {fps} fps · {_cell(project.get('aspect') or '—')} |")
    add(
        f"| Durată | {_ro(duration)} s ({total_frames} cadre) · țintă ≤ "
        f"{_ro(target, 0)} s (+{_ro(tolerance, 0)} s toleranță) |"
    )
    add(f"| Filmare sursă | {_cell(source_name)} · {_ro(original_duration, 1)} s |")
    add(f"| Strategie | {_cell(mode_text)} |")
    add(f"| Audio | {_cell(audio_text)} |")
    add(
        f"| Segmente | {segment_count} · {cuts} tăieturi · "
        f"{_ro(silence_seconds, 1)} s de pauză în filmarea originală |"
    )
    if interest is not None:
        add(f"| Interes mediu al cadrelor | {_ro(float(interest) * 100, 0)}% |")
    add("")
    add(f"## Cele {cuts} de tăieturi și cele {segment_count} de segmente")
    add("")
    add(
        "Fiecare rând este o bucată păstrată din filmare: `In → Out` este porțiunea "
        "din original, `Timeline` este locul ei în montajul final, iar `Motiv` spune "
        "de ce a fost păstrată."
    )
    add("")
    add(
        "| # | In → Out (s) | Durată (s) | Timeline (s) | Cadre | Motiv tăietură | Interes cadru |"
    )
    add("|---:|---:|---:|---|---:|---|---:|")
    for seg in segments:
        salience_cell = seg.get("source_interest")
        interest_text = (
            f"{_ro(float(salience_cell) * 100, 0)}%" if salience_cell is not None else "—"
        )
        add(
            f"| {int(seg.get('index', 0))} | {_ro(seg.get('source_in', 0.0))} → "
            f"{_ro(seg.get('source_out', 0.0))} | {_ro(seg.get('duration', 0.0))} | "
            f"{_ro(seg.get('timeline_start', 0.0))} → {_ro(seg.get('timeline_end', 0.0))} | "
            f"{int(seg.get('frames', 0))} | {_cell(seg.get('cut_reason') or 'segment')} | "
            f"{interest_text} |"
        )
    add("")
    add("## Avertismente")
    add("")
    if warnings:
        for warning in warnings:
            add(f"- ⚠ {_cell(warning)}")
    else:
        add("Niciun avertisment — montajul respectă ținta de durată și structura segmentelor.")
    add("")
    add("## Pași următori")
    add("")
    add(
        "1. **Aprobă sau ajustează** — planul JSON este sursa de adevăr. Poți randa "
        "direct ce este mai jos sau regenera planul cu altă strategie/durată din Studio."
    )
    add("2. **Randare + verificare automată:**")
    add("")
    add("   ```powershell")
    add(f'   framaflux render "{plan_file}"')
    add("   ```")
    add("")
    add(
        "Montajul nu folosește piesă audio, subtitrări, efecte HyperFrames sau export "
        "Premiere. Pentru subtitrări, încarcă videoul randat în fluxul **Adaugă Subtitrare**."
    )
    add("")
    add("Filmarea originală nu este modificată; randarea scrie doar în `output/`.")
    add("")
    return "\n".join(lines)


def build_plan_report(
    plan: dict[str, Any], *, plan_path: str | Path | None = None
) -> str:
    """Render the plan as a Markdown report (Romanian, with diacritics)."""
    validate_plan(plan)
    if plan.get("mode") == "montage" or (plan.get("timeline") or {}).get("mode") == "montage":
        return _build_montage_report(plan, plan_path=plan_path)
    project = plan["project"]
    timeline = plan["timeline"]
    audio = plan.get("audio") or {}
    clips = plan["clips"]
    diag = plan["diagnostics"]
    segments = plan["segments"]

    name = str(project.get("name") or "montaj")
    slug = str(project.get("slug") or slugify(name))
    width = project.get("width", 0)
    height = project.get("height", 0)
    fps = project.get("fps", 0)
    duration = float(timeline.get("duration", 0.0))
    total_frames = int(timeline.get("total_frames") or timeline.get("end_frame") or 0)

    segment_count = len(segments)
    cuts = int(diag.get("cuts", max(segment_count - 1, 0)))
    on_beat = int(diag.get("cuts_on_beat", 0))
    ratio = float(diag.get("on_beat_ratio", 0.0))
    bpm = float(diag.get("bpm", audio.get("bpm", 0.0)))
    unique_used = int(diag.get("unique_clips_used", len({s.get("clip") for s in segments})))
    repeated = int(diag.get("repeated_uses", max(segment_count - unique_used, 0)))
    clip_count = int(clips.get("count", unique_used))
    highlighted = int(diag.get("highlighted_clips", clips.get("highlighted", 0)))
    warnings = [str(w) for w in (diag.get("warnings") or [])]

    plan_file = str(plan_path) if plan_path else f"output/{slug}_plan.json"
    music_name = Path(str(audio.get("file") or "")).name or "—"

    lines: list[str] = []
    add = lines.append
    add(f"# FramaFlux — Raport de plan: {name}")
    add("")
    add(TAGLINE)
    add("")
    add(
        f"Raport generat din planul JSON {_code(plan_file)} — același plan folosit la "
        "randare și la exportul Premiere. Originalele rămân neatinse."
    )
    add("")
    add("## Pe scurt")
    add("")
    add("| Ce | Valoare |")
    add("|---|---|")
    add(f"| Proiect | {_cell(name)} {_code(slug)} |")
    add(f"| Format | {width}×{height} · {fps} fps · {_cell(project.get('aspect') or '—')} |")
    add(
        f"| Durată | {_ro(duration)} s ({total_frames} cadre) · țintă "
        f"{_ro(timeline.get('target_duration', 0.0), 0)} s "
        f"(fereastră ±{_ro(timeline.get('duration_tolerance', 0.0), 0)} s) |"
    )
    add(
        f"| Piesă | {_cell(music_name)} · {_ro(bpm, 1)} BPM · "
        f"{int(diag.get('beat_count', audio.get('beat_count', 0)))} bătăi · "
        f"{_ro(audio.get('duration', 0.0), 1)} s |"
    )
    add(
        f"| Segmente | {segment_count} · {unique_used}/{clip_count} clipuri unice · "
        f"{repeated} refolosiri |"
    )
    add(
        f"| Tăieturi | {cuts} · {on_beat}/{cuts} pe ritm ({_ro(ratio * 100, 0)}%) · "
        f"începutul nu se numără |"
    )
    rhythm = _cut_mode_text(diag, timeline)
    spacing = _spacing_text(diag)
    if spacing:
        rhythm += f" · {spacing}"
    add(f"| Ritm tăieturi | {_cell(rhythm)} |")
    add(f"| Ordine clipuri | {_cell(_order_text(diag, clips))} |")
    selected = int(clips.get("selected_count", clip_count))
    if selected < clip_count and clips.get("selection_applied"):
        add(
            f"| Selecție clipuri | {selected} din {clip_count} cele mai potrivite "
            f"(interes), păstrate în ordinea aleasă |"
        )

    interest = diag.get("average_interest")
    interest_text = (
        f" · interes mediu al cadrelor alese {_ro(float(interest) * 100, 0)}%"
        if interest is not None
        else ""
    )
    add(
        f"| Clipuri analizate | {highlighted}/{clip_count} pentru momentele "
        f"interesante{interest_text} |"
    )
    salience = diag.get("average_cut_salience")
    if salience is not None and cuts:
        add(f"| Saliență medie la tăieturi | {_ro(float(salience) * 100, 0)}% |")
    add("")

    add(f"## Cele {cuts} de tăieturi și cele {segment_count} de segmente")
    add("")
    add(
        "Fiecare rând este o bucată din timeline: `In → Out` este porțiunea aleasă "
        "din clipul original, `Timeline` este locul ei în montaj, iar `Bătaie` este "
        "momentul muzical pe care cade tăietura de la finalul segmentului."
    )
    add("")
    add(
        "| # | Clip | In → Out (s) | Durată (s) | Timeline (s) | Cadre | "
        "Bătaie (s) | Pe ritm | Motiv tăietură | Saliență |"
    )
    add("|---:|---|---:|---:|---|---:|---:|:---:|---|---:|")
    for seg in segments:
        index = int(seg.get("index", 0))
        clip = _cell(seg.get("clip", ""))
        source_in = _ro(seg.get("source_in", 0.0))
        source_out = _ro(seg.get("source_out", 0.0))
        seg_duration = _ro(seg.get("duration", 0.0))
        start = _ro(seg.get("timeline_start", 0.0))
        end = _ro(seg.get("timeline_end", 0.0))
        frames = int(seg.get("frames", 0))
        beat_time = seg.get("cut_beat_time")
        if beat_time is None:
            beat_text = "—"
            mark = "—"
            reason = "început"
        else:
            beat_text = _ro(beat_time)
            if seg.get("on_beat"):
                mark = "✓"
            else:
                deviation = seg.get("cut_deviation")
                if deviation is None:
                    mark = "~"
                else:
                    sign = "+" if float(deviation) >= 0 else "−"
                    mark = f"~ {sign}{_ro(abs(float(deviation)))} s"
            reason = str(seg.get("cut_reason") or "bătaie")
        salience_cell = seg.get("cut_salience")
        salience_text = (
            f"{_ro(float(salience_cell) * 100, 0)}%" if salience_cell is not None else "—"
        )
        add(
            f"| {index} | {clip} | {source_in} → {source_out} | {seg_duration} | "
            f"{start} → {end} | {frames} | {beat_text} | {_cell(mark)} | "
            f"{_cell(reason)} | {salience_text} |"
        )
    add("")

    add("## Ritmul tăieturilor")
    add("")
    spacing_beats = [int(b) for b in (diag.get("cut_spacing_beats") or [])]
    if spacing_beats:
        histogram = Counter(spacing_beats)
        peak = max(histogram.values())
        add(
            "Câte bătăi trec între două tăieturi consecutive (cât de des se schimbă "
            "imaginea, în ritmul piesei):"
        )
        add("")
        add("| Bătăi între tăieturi | Câte tăieturi | Grafic |")
        add("|---:|---:|---|")
        for beats, count in sorted(histogram.items()):
            bar_len = max(1, round(count / peak * 24))
            add(f"| {beats} | {count} | {'█' * bar_len} |")
        add("")
    else:
        add("Planul nu are încă nicio tăietură (un singur segment).")
        add("")

    add("## Ordinea clipurilor")
    add("")
    uses: dict[str, list[int]] = {}
    for seg in segments:
        uses.setdefault(str(seg.get("clip", "")), []).append(int(seg.get("index", 0)))
    add("| Ordine | Clip | Segmente | Folosiri |")
    add("|---:|---|---|---:|")
    for order, (clip, indices) in enumerate(uses.items(), start=1):
        seg_list = ", ".join(str(i) for i in indices)
        add(f"| {order} | {_cell(clip)} | {seg_list} | {len(indices)} |")
    add("")
    if diag.get("order_used") == "chronological":
        add(
            "Ordinea este cronologică după ora filmării din metadatele clipurilor, "
            "ca montajul să urmeze povestea reală a zilei."
        )
    elif diag.get("order_used") == "manual":
        add("Ordinea a fost aleasă manual de tine, exact în ordinea dată.")
    else:
        add("Ordinea urmează ordinea naturală a fișierelor din folder.")
    if repeated:
        add("")
        if clip_count == 1:
            add(
                f"Folderul are un singur video continuu: cele {segment_count} segmente "
                "sunt bucăți tăiate din porțiuni diferite ale aceleiași filmări."
            )
        else:
            add(
                f"{repeated} segmente refolosesc un clip deja folosit, din porțiuni "
                "diferite ale acestuia (ordinea din folder, ciclic)."
            )
    add("")

    add("## Avertismente")
    add("")
    if warnings:
        for warning in warnings:
            add(f"- ⚠ {_cell(warning)}")
    else:
        add("Niciun avertisment — planul respectă toate regulile de durată și ritm.")
    add("")

    add("## Pași următori")
    add("")
    add(
        "1. **Aprobă sau ajustează** — planul JSON este sursa de adevăr. Poți randa "
        "direct ce este mai jos sau regenera planul cu alte opțiuni "
        "(`framaflux plan ...`)."
    )
    add("2. **Randare + verificare automată:**")
    add("")
    add("   ```powershell")
    add(f'   framaflux render "{plan_file}"')
    add("   ```")
    add("")
    add("3. **Timeline Premiere (opțional):**")
    add("")
    add("   ```powershell")
    add(f'   framaflux export-premiere "{plan_file}"')
    add("   ```")
    add("")
    add(
        "   Piesa originală pe A1, sunetul original al fiecărui clip pe A2, pe mute "
        "(poți activa individual doar clipurile dorite)."
    )
    add("")
    add("Originalele nu sunt modificate; randarea scrie doar în `output/`.")
    add("")
    return "\n".join(lines)


def export_report(
    plan: dict[str, Any],
    out: str | Path | None = None,
    *,
    plan_path: str | Path | None = None,
) -> Path:
    """Write the Markdown plan report to disk and return its path."""
    validate_plan(plan)
    target = default_report_path(plan, out)
    text = build_plan_report(plan, plan_path=plan_path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    except OSError as exc:
        raise FramaFluxError(f"Nu pot scrie raportul planului: {exc}") from exc
    return target
