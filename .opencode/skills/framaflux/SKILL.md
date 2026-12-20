---
name: FramaFlux
description: Local-first, beat-synced video montage. Use when the user asks to assemble clips from a folder into a ~60s MP4 on a soundtrack, export a Premiere timeline, add dynamic captions or effects, or run FramaFlux commands such as doctor, scan, beats, plan, report, render, verify or export-premiere.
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
4. Before rendering, show the plan (segments, duration, cut count, adaptive
   rhythm/spacing, beat alignment, clip order, highlight interest, warnings)
   or its Markdown report (`framaflux report`) and ask for approval.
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
framaflux report output/<slug>_plan.json            # Markdown plan report (review before render)
framaflux render output/<slug>_plan.json            # MP4 + automatic verify
framaflux verify output/<slug>_60s.mp4 --plan output/<slug>_plan.json
framaflux export-premiere output/<slug>_plan.json   # FCP7 XML for Premiere
```

Chat commands (`.opencode/commands/`) run these from natural language:

- `/montaj <folder> [piesă] [durată] [ritm] [ordine]` — plan → report → wait
  for explicit approval → render + verify. This is the full end-to-end flow.
- `/planifica <folder> [piesă] [opțiuni]` — plan + Markdown report only, no
  render; use it to review and approve.
- `/randeaza [plan.json]` — render an approved plan (latest `output/*_plan.json`
  if no path is given) and report verification.
- `/premiere [plan.json]` — export the Premiere FCP7 XML timeline.
- `/verifica [video.mp4] [plan.json]` — verify a rendered MP4.

The five natural parameters are: **folder** (clip directory), **piesă**
(soundtrack path or filename), **durată** (`--target`, default 60 s), **ritm**
(`--cut-mode music` default, or `fixed` + `--every N` beats) and **ordine**
(`chronological` by recording time default, or `folder`). The report at
`output/<slug>_raport.md` is the human-readable companion of the plan JSON
(summary, per-cut table with reason/salience/beat, rhythm histogram, clip
order, warnings, next commands).

`studio` options: `--port 8765`, `--host 127.0.0.1`, `--no-open`,
`--data studio_data`, `--mode local|cloud`. The browser UI drives the same
pipeline through a REST API (`/api/health`, `/api/defaults`,
`/api/projects`, `/api/uploads`, `/api/projects/{id}/plan|report.md|replan|render|video|download|verify|premiere.xml`).
Project state lives in `studio_data/` (ignored by Git). `--mode cloud` disables
local folder access; it is the switch the future framaflux.ro deployment uses.

`plan` options: `--target 60`, `--cut-mode music|fixed` (default `music`),
`--every N` (fixed-mode spacing, default 2; passing it alone switches to
`fixed`), `--fade-out 1.5`, `--lufs -14`, `--width 1920`, `--height 1080`,
`--fps 30`, `--order chronological|folder` (default `chronological`),
`--name "..."`, `--out output/plan.json`, `--config file.json`.
`render` options: `-o output/custom.mp4`, `--no-verify`.

Premiere export (E2):

```bash
framaflux export-premiere <plan.json> [-o output/name.xml]   # FCP7 XML for Premiere 2019+
```

The XML puts the plan segments on one video track (frame-exact `start`/`end`
and `in`/`out`) and a sequence marker at every cut (name includes the music
reason, comment includes time and salience). Audio is stereo per track:
- **A1** — original soundtrack trimmed to the montage length, audible.
- **A2** — each segment's original clip sound, aligned under its video
  segment, with every clipitem **disabled (muted)**; the track itself is
  enabled, so the user can enable just the takes worth hearing (e.g. a wish).
  ffprobe picks the source's channel shape: stereo clips are an exploded
  Left/Right pair (`premiereTrackType="Stereo"`, `currentExplodedTrackIndex`
  0/1, linked to each other only, not to the video); mono clips use the Left
  track with `premiereChannelType="mono"`. Silent clips are skipped.

It uses `file://localhost/...` URLs to the untouched originals; no render is
needed. Studio exposes the same export through the "Export Premiere XML"
buttons (`GET /api/projects/{id}/premiere.xml`).

## How the pipeline works

1. `scan` — ffprobe metadata per clip: duration, display resolution (rotation
   applied), fps, video/audio codecs, has_audio, plus the recording timestamp
   from container tags (`creation_time`, `com.apple.quicktime.creationdate`,
   etc.; stored as UTC `recorded_at`). A tiny 64×36 @ 4 fps FFmpeg proxy is
   decoded per clip to score motion, sharpness, exposure and colorfulness into
   a 0..1 `highlights` interest curve. Natural filename order (`clip2` before
   `clip10`) is kept as scan/folder order.
2. `beats` — librosa BPM, beat grid, normalized per-beat energy plus onset
   strength, onset peak and novelty (chroma/MFCC/centroid/loudness change
   before vs after each beat). Falls back to a uniform 120 BPM grid if no beats
   are detected.
3. `plan` — builds `output/<slug>_plan.json`:
   - default `cut_mode: "music"`: a dynamic program picks the cut beats with
     the highest musical salience (0.40 onset + 0.20 peak + 0.30 novelty +
     0.10 energy) while keeping every segment within bounds (default
     0.5–5.0 s), respecting each assigned clip's duration, and landing the end
     beat inside `target ± duration_tolerance` (60 ± 5 s). Spacing is
     irregular (roughly 2–8 beats) and driven by the song; if no valid music
     selection exists it falls back to fixed spacing and records a warning.
   - `cut_mode: "fixed"` (or `--every N`) keeps the uniform every-N-beats grid
     with the end beat closest to the target.
   - clip order defaults to `chronological` by `recorded_at_ts`; untimed clips
     go last in folder order with a warning, and if no clip has a timestamp it
     falls back to folder order. `order: "folder"` preserves folder order.
   - clips are assigned cyclically in that order; each use picks the
     highest-scoring highlight window inside the clip that stays away from the
     opening/closing edges (`max(0.35 s, 8% duration)`, limited by slack);
     reusing a clip prefers the next-best unused in-point.
   - everything snaps to the frame grid of the project fps; `source_interest`,
     `cut_reason`, spacing and order diagnostics are stored on each segment
     and in `diagnostics`.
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
7. `export-premiere` — builds `output/<slug>_premiere.xml` (FCP7 xmeml,
   `<!DOCTYPE xmeml>`, version 4) directly from the plan: sequence at the
   project fps/size with NDF timecode, one video track with a clipitem per
   segment and a shared `<file>` definition per reused clip (with its audio
   stream declared), stereo soundtrack pair A1 clipped to the sequence length,
   stereo clip-audio pair A2 with every segment's original sound muted
   (`enabled=FALSE`, aligned frame-exact with the video; mono clips left-only),
   and sequence markers for cuts. ffprobe runs in parallel per unique clip to
   discover channel count/sample rate. Paths are URL-encoded
   (`file://localhost/C:/...`); the original clips are referenced in place.
   Import it in Premiere Pro with File → Import (Ctrl+I) or drag & drop into
   the Project panel.

## Defaults

| Setting | Default |
|---|---|
| Aspect / resolution | 16:9, 1920×1080, 30 fps |
| Target duration | 60 s (accept 55–65 s) |
| Cut rhythm | `music`: automatic music-driven cuts, ~2–8 beats (fallback `fixed` every 2 beats) |
| Clip order | `chronological` by recording timestamp; fallback folder order |
| Highlight windows | best-interest window inside margins (no clip openings/endings) |
| Segment bounds (plan warnings) | 0.5–5.0 s |
| Loudness | -14 LUFS (tolerance ±1.5 LU) |
| Audio fade-out | 1.5 s |
| Video | libx264, CRF 18, preset medium, yuv420p |
| Audio output | AAC 192k, 48 kHz, stereo |
| Premiere export | FCP7 XML (xmeml), Premiere 2019+ (E2) |

The defaults live in `src/framaflux/config.py` and mirror `config.example.json`.
Ask before changing them globally; per-run CLI flags are fine.

## Workflow

1. Ensure `.venv` exists with `pip install -e ".[dev,beats]"`, then run
   `framaflux doctor`. If `librosa` is missing, install `.[beats]`.
2. Ask the user for (or confirm) the clip folder and soundtrack path. Run
   `framaflux scan` if the folder looks suspicious (wrong files, vertical clips).
3. Run `framaflux plan`. Read the printed plan and warnings. The default
   `music` mode normally yields a varied rhythm (e.g. 40 clips → ~40 segments
   on a 60 s song, no reuse). Explain that irregular spacing / reason labels
   (`accent`, `schimbare`, `bătaie`) are intentional, not a bug. If the user
   wants a uniform grid, use `--cut-mode fixed --every 4` (~2 s segments) or
   `--every 2` (~1 s segments, some clips reused from different highlight
   windows). Use `--order folder` only if the user prefers folder order over
   recording time (e.g. clips lack capture timestamps).
4. Show the user the plan summary (duration, BPM, segments, cuts on beat,
   spacing range, average interest, clip order, warnings) and the plan JSON
   path — `framaflux report "<plan>"` writes the Markdown report to
   `output/<slug>_raport.md` (Studio: "Raport plan" button,
   `GET /api/projects/{id}/report.md`) — then wait for approval. For changes:
   re-run `plan` with options or edit the JSON segments, then `report` again
   and `render`. Never touch source clips.
5. Run `framaflux render "<plan>"` — or suggest the user open `framaflux studio`
   and upload/point to the same sources if they prefer clicking through.
   Report exit status, output path, elapsed time, size, and the verify summary.
   If verification fails, read the report and report the exact failing check;
   do not claim success.
6. Offer `framaflux export-premiere "<plan>"` (and Studio's "Export Premiere
   XML" button) as a separate optional step. Tell the user where the XML was
   written and that importing it in Premiere Pro (File → Import, Ctrl+I)
   references the
   original clips in place. Note: the MP4 loudness/fade-out are render-only;
   the Premiere timeline has the raw soundtrack trimmed to the montage length
   on A1 and each clip's original sound on A2, muted per clip so the user can
   enable selected takes (right-click the audio clip → Enable, or Clip →
   Enable). Audio clips are not linked to the video clips, so enabling sound
   never disables the picture.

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

> `output/demo_60s.mp4` · 60.2 s · 1920×1080 · 30 fps · -14.0 LUFS · 59 tăieturi, toate pe ritm (2–8 bătăi după muzică) · toate verificările au trecut.
