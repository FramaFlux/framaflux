---
name: FramaFlux
description: Local-first, beat-synced video montage. Use when the user asks to assemble clips from a folder into a ~60s MP4 on a soundtrack, export a Premiere timeline, add dynamic captions or effects, or run FramaFlux commands such as doctor, scan, beats, plan, render or verify.
---

# FramaFlux

**Edit video at the speed of thought!**

FramaFlux turns a folder of short clips plus one soundtrack into a roughly
60-second montage whose cuts land on the music. It runs locally, keeps the
original footage untouched, and can hand the result to Premiere Pro as an XML
timeline.

## Non-negotiable rules

1. Work only inside this repository. Never read, modify, or push to
   `omnimedia-insights` or any other project.
2. Never commit media. `media/`, `output/`, `renders/`, `*.mp4`, `*.mov`,
   `*.wav`, `*.mp3` are ignored on purpose.
3. Never modify the user's source clips. Write only to `output/` (or a path the
   user explicitly chooses).
4. Before rendering, show the plan (segments, duration, cut count, beat
   alignment, warnings) and ask for approval.
5. Keep the brand: black stage, gold light, uppercase wordmark, tagline
   `Edit video at the speed of thought!`. User-facing text in Romanian.
6. Use the project venv: `.venv\Scripts\framaflux.exe` on Windows,
   `.venv/bin/framaflux` on macOS/Linux. Never install packages globally.

## Commands

```bash
framaflux doctor                                   # environment check (6 required checks)
framaflux version                                  # version + tagline
framaflux studio                                   # local web UI at http://127.0.0.1:8765
framaflux scan  "<clip folder>" -o output/scan.json
framaflux beats "<music file>" -o output/beats.json
framaflux plan  "<clip folder>" --music "<music>"  # scan + beats + EDL JSON
framaflux render output/<slug>_plan.json           # MP4 + automatic verify
framaflux verify output/<slug>_60s.mp4 --plan output/<slug>_plan.json
```

`studio` options: `--port 8765`, `--host 127.0.0.1`, `--no-open`,
`--data studio_data`, `--mode local|cloud`. The browser UI drives the same
pipeline through a REST API (`/api/health`, `/api/defaults`,
`/api/projects`, `/api/uploads`, `/api/projects/{id}/replan|render|video|download|verify`).
Project state lives in `studio_data/` (ignored by Git). `--mode cloud` disables
local folder access; it is the switch the future framaflux.ro deployment uses.

`plan` options: `--target 60`, `--every 2`, `--fade-out 1.5`, `--lufs -14`,
`--width 1920`, `--height 1080`, `--fps 30`, `--order folder`, `--name "..."`,
`--out output/plan.json`, `--config file.json`.
`render` options: `-o output/custom.mp4`, `--no-verify`.

Planned (next stage, E2):

```bash
framaflux export-premiere <plan.json>              # FCP7 XML for Premiere 2019
```

## How the pipeline works

1. `scan` — ffprobe metadata per clip: duration, display resolution (rotation
   applied), fps, video/audio codecs, has_audio. Natural filename order
   (`clip2` before `clip10`).
2. `beats` — librosa BPM, beat grid, normalized per-beat energy. Falls back to
   a uniform 120 BPM grid if no beats are detected.
3. `plan` — builds `output/<slug>_plan.json`:
   - first cut at the first beat at least `min_clip_seconds` (0.5 s) after start;
   - cuts every N beats; final boundary is the beat closest to the target inside
     `target ± duration_tolerance` (default 60 ± 5 s), clamped to the soundtrack;
   - clips are assigned cyclically in folder order; each reuse picks a different
     deterministic in-point (golden-ratio sequence seeded by filename);
   - everything snaps to the frame grid of the project fps.
   The JSON is the single source of truth (project, timeline, audio, render
   settings, segments, diagnostics). Never edit source clips to change a plan.
4. `studio` — FastAPI serves `src/framaflux/studio/static/` (black & gold
   3-step UI: Surse → Plan → Randare) and the REST API. Local folders or
   browser upload, plan table with beat dots, replan, background render with
   polling, inline video player, download, verification card. Install with
   `pip install -e ".[studio]"`; data goes to `studio_data/`. Local mode
   accepts the folder path plus an optional music path: empty selects the
   single audio file in the folder; a bare filename or Unicode-normalized
   name also resolves (diacritics/case insensitive).
5. `render` — one FFmpeg pass: per-segment `-ss` + `fps` + scale/crop fill 16:9
   + `trim=end_frame` (exact frame counts) → `concat` → libx264 CRF 18 →
   AAC 48 kHz stereo. Audio: trim to duration, fade-out, two-pass `loudnorm`
   (I=-14, TP=-1.5, LRA=11), then an audio-only LUFS conformity loop if the
   measured integrated loudness is off by more than 0.4 LU. Video is copied
   during that conformity pass.
6. `verify` — ffprobe + `ebur128`: H.264, audio present, resolution, fps,
   duration vs plan (±0.15 s), target window, ≥90% cuts on beats, 48 kHz,
   -14 ±1.5 LUFS. `render` writes `<output>.verify.json` and exits non-zero if a
   check fails. Studio runs the same verification and stores `verify.json`
   next to each project's `output.mp4`.

## Defaults

| Setting | Default |
|---|---|
| Aspect / resolution | 16:9, 1920×1080, 30 fps |
| Target duration | 60 s (accept 55–65 s) |
| Cut rhythm | every 2 beats |
| Clip order | folder order, cyclic if more segments than clips |
| Segment bounds (plan warnings) | 0.5–5.0 s |
| Loudness | -14 LUFS (tolerance ±1.5 LU) |
| Audio fade-out | 1.5 s |
| Video | libx264, CRF 18, preset medium, yuv420p |
| Audio output | AAC 192k, 48 kHz, stereo |
| Premiere export | FCP7 XML (xmeml), Premiere 2019 compatible (E2) |

The defaults live in `src/framaflux/config.py` and mirror `config.example.json`.
Ask before changing them globally; per-run CLI flags are fine.

## Workflow

1. Ensure `.venv` exists with `pip install -e ".[dev,beats]"`, then run
   `framaflux doctor`. If `librosa` is missing, install `.[beats]`.
2. Ask the user for (or confirm) the clip folder and soundtrack path. Run
   `framaflux scan` if the folder looks suspicious (wrong files, vertical clips).
3. Run `framaflux plan`. Read the printed plan and warnings. If BPM is
   double/half-time or clip reuse is high (e.g. 60 segments from 35 clips at
   120 BPM), explain the trade-off of `--every 4` (~2 s segments, each clip
   once) versus `--every 2` (~1 s segments, some clips reused from different
   in-points) and let the user choose.
4. Show the user the plan summary and the plan JSON path, wait for approval.
   For changes: re-run `plan` with options or edit the JSON segments, then
   `render` again. Never touch source clips.
5. Run `framaflux render "<plan>"` — or suggest the user open `framaflux studio`
   and upload/point to the same sources if they prefer clicking through.
   Report exit status, output path, elapsed time, size, and the verify summary.
   If verification fails, read the report and report the exact failing check;
   do not claim success.
6. Offer `export-premiere` (when E2 is available) as a separate optional step.

## Cloud / GitHub notes

- The Studio frontend is a static app and the API is versioned under `/api/*`;
  keep them decoupled so `framaflux.ro` can reuse both. Never hardcode local
  filesystem paths into the frontend.
- The repo is **public** since 2026-12-20 and GitHub Pages is enabled from
  `main` / `docs/` at https://framaflux.github.io/framaflux/ (D021). Keep
  internal `.md` links on the landing page pointing to GitHub blob URLs. Never
  commit media or Studio data (`studio_data/`, `output/`, `*.mp4`...).

## Brand references

- `docs/BRAND.md` — palette, typography, logo usage, tone.
- `docs/PREZENTARE-PROIECT.md` — vision, scope, roadmap, risks.
- `docs/DECISIONS.md` — decisions already made.
- `docs/BACKLOG.md` — ideas parked for later.

## Reporting

Be concise and concrete. Use a small table for the plan if the user asks to see
segments (otherwise the summary line plus warnings is enough) and finish with a
one-line result such as:

> `output/demo_60s.mp4` · 60.2 s · 1920×1080 · 30 fps · -14.0 LUFS · 59 tăieturi, 59 pe bătaie · toate verificările au trecut.
