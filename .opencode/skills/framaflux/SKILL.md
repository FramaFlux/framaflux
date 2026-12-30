---
name: FramaFlux
description: Local-first, beat-synced video montage. Use when the user asks to assemble clips from a folder into a ~60s MP4 on a soundtrack, export a Premiere timeline, add dynamic captions or beat-synced effects and titles (HyperFrames), transcribe a final video locally with an editable draft, align corrected text to speech, burn karaoke subtitles into a new MP4 (source untouched), or run FramaFlux commands such as doctor, scan, beats, plan, report, fonts, transcribe, subtitles, final, burn, effects, render, verify or export-premiere.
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
framaflux auto  "<clip folder>" --music "<music>"  # plan -> report -> render -> verify in one go
framaflux montage "<long recording>" --mode auto --duration 60 --render  # one-recording montage, no music
framaflux report output/<slug>_plan.json            # Markdown plan report (review before render)
framaflux style "<reels folder>" -o output/stil.json  # measurable style profile from 2-3 Reels
framaflux style "<reels folder>" --learn          # accumulate it in the learned library
framaflux style --show                           # print what the project has learned
framaflux plan  "<clip folder>" --music "<music>" --style auto  # apply the learned style
framaflux plan  "<clip folder>" --music "<music>" --style output/stil.json  # or one profile
framaflux fonts [--search X] [--all] [--refresh]    # installed fonts + Romanian diacritics coverage
framaflux transcribe "<video or audio>"            # local Whisper draft: *_transcriere.txt + .ass/.srt/.json
framaflux final "<final video>" --text-file text.txt  # align corrected text to speech + burn *_subtitrari.mp4 (source untouched)
framaflux burn "<video>" "<subtitles.ass>"         # burn any ASS into a new MP4 (source untouched)
framaflux subtitles output/<slug>_plan.json         # legacy plan flow: Whisper -> ASS karaoke + SRT + JSON
framaflux render output/<slug>_plan.json            # MP4 + automatic verify (clean, no captions)
framaflux render output/<slug>_plan.json --subtitles  # burn-in the generated ASS and verify again
framaflux effects output/<slug>_plan.json           # HyperFrames effects + title on the beat (E5)
framaflux effects output/<slug>_plan.json --transitions  # optional trend transitions between clips
framaflux render output/<slug>_plan.json --effects  # render, then apply the HyperFrames effects
framaflux verify output/<slug>_60s.mp4 --plan output/<slug>_plan.json
framaflux export-premiere output/<slug>_plan.json   # FCP7 XML for Premiere
```

Chat commands (`.opencode/commands/`) run these from natural language:

- `/montaj <folder> [piesă] [durată] [ritm] [ordine]` — plan → report → wait
  for explicit approval → render + verify. This is the full end-to-end flow.
- `/planifica <folder> [piesă] [opțiuni]` — plan + Markdown report only, no
  render; use it to review and approve.
- `/randeaza [plan.json] [--subtitrari]` — render an approved plan (latest
  `output/*_plan.json` if no path is given) and report verification; add
  `--subtitrari` to burn the generated ASS into the MP4.
- `/subtitrari [plan.json | final video] [font] [culori] [mod] [text]` — on a
  plan: legacy karaoke subtitles (ASS + SRT + JSON) from clip speech or the
  soundtrack (`--source music`). On a final video returned from Premiere:
  optional local draft (`transcribe`), align the corrected text to speech, burn
  `<label>_subtitrari.mp4` (source untouched).
- `/efecte [plan.json] [opțiuni]` — beat-synced effects and titles with
  HyperFrames (flash, punch-in zoom, animated title) plus optional trend
  transitions on request (`--transitions`); shows the generated project and
  renders optionally. (Style extraction is CLI: `framaflux style`.)
- `/premiere [plan.json]` — export the Premiere FCP7 XML timeline.
- `/verifica [video.mp4] [plan.json]` — verify a rendered MP4.

The natural parameters are: **folder** (clip directory), **piesă**
(soundtrack path or filename), **durată** (`--target`, default 60 s), **ritm**
(`--cut-mode music` default, or `fixed` + `--every N` beats), **ordine**
(`chronological` by recording time default, or `folder`) and optionally
**număr de clipuri** (`--clips N`, default 0 = automatic; e.g. 65 from 132).
The report at `output/<slug>_raport.md` is the human-readable companion of the
plan JSON (summary, per-cut table with reason/salience/beat, rhythm histogram,
clip order, warnings, next commands).

`studio` options: `--port 8765`, `--host 127.0.0.1`, `--no-open`,
`--data studio_data`, `--mode local|cloud`. The browser UI drives the same
pipeline through a REST API (`/api/health`, `/api/defaults`, `/api/fonts`,
`/api/projects`, `/api/uploads`, `/api/projects/{id}/plan|report.md|replan|render|video|download|verify|premiere.xml`,
`POST /api/projects/{id}/subtitles`, `GET /api/projects/{id}/subtitles.ass|.srt|.json`,
`POST /api/projects/{id}/effects`, `GET /api/projects/{id}/effects.json|.html`,
`POST /api/montage/uploads`, `POST /api/projects/montage/local|upload`,
`POST /api/projects/{id}/montage/replan`,
`POST /api/auth/register|login`, `GET /api/auth/me`, `POST /api/auth/logout`,
`GET /api/queue`, `DELETE /api/projects/{id}`, `DELETE /api/final/projects/{id}`
(remove a project and its generated files; refused with 409 while a job runs),
`PUT /api/projects/{id}/pin` and `PUT /api/final/projects/{id}/pin`
(`{"pinned": true|false}` keeps the good project at the top of Recente),
`GET /api/style`, `PUT /api/style/subtitle` (remember the chosen subtitle
style - font, colours, uppercase, position - in `style/profile.json` so every
final form starts from it; the plan view says which model/style was used)
plus the final-video (no timeline) flow: `/api/final/uploads`,
`/api/final/projects[/{id}]` (GET/POST/PATCH), `POST /api/final/projects/{id}/transcribe|subtitles|render`,
`GET /api/final/projects/{id}/draft.txt|.srt|.ass|.json`, `/subtitles.ass|.srt|.json`,
`/source|video|download`).
Project state lives in `studio_data/` (ignored by Git). `--mode cloud` disables
local folder access; it is the switch the future framaflux.ro deployment uses.
The Studio UI has three workflows in the top menu (`.top-menu`):
**Slideshow** (multi-clip plan on music, with effects and Premiere export, no
subtitle options), **Montaj** (one long recording cut automatically; no music,
subtitles, effects or Premiere export), and **Adaugă Subtitrare** (the only
workflow with subtitles; 3 skippable steps: Video final → Text & voce → Stil &
randare). Recent projects and the backend report `workflow: "montage"` vs
`"edit"`; legacy plan-subtitle API endpoints still exist but are not exposed
in the Slideshow UI.

Montage (`framaflux montage <video>`):

```bash
framaflux montage "<recording>" --mode auto --duration 60 --segment 4 \
  --min-silence 0.35 --silence-db -35 --format 9x16-1080 --fps 30 \
  --fade-out 1.5 --loudness -14 --render
```

- `montage.py` analyses the audio with FFmpeg silence detection:
  `detect_silences` and `speech_ranges` feed `build_montage_plan` /
  `montage_plan_from_settings`. Modes: `pauses` (remove silences, keep speech,
  cap at target duration), `highlights` (score windows by audio/video interest),
  `auto` (use pauses when speech/pauses exist and there is meaningful silence,
  otherwise highlights). Plans set `mode: "montage"` (and
  `timeline.mode: "montage"`), `audio.source: "source" | "silent"`, no beats
  (`beats: []`, `bpm: null`), no effects/style; they render through the normal
  `render_plan` / `validate_plan` pipeline. No soundtrack file is required:
  source audio is concatenated with 15 ms edge fades, or an `anullsrc` silent
  track is generated for silent recordings; loudness/conform checks are skipped
  or adapted in `verify.py`. `report.py` and `plan.py` print a montage table and
  summary.
- Montaj is deliberately limited: no subtitles, no HyperFrames effects, no
  Premiere XML. CLI/API errors are in Romanian; in Studio the Montaj workflow
  has its own source panel (`#panelMontage`), settings/replan card and table
  headers, and hides subtitle/effects/Premiere controls. `POST
  /api/projects/{id}/montage/replan` regenerates a montage plan; `/replan`,
  `/subtitles`, `/effects`, `/overlay.mov` and `/premiere-overlay.xml` refuse
  montage projects with 409/422, and `/render` ignores subtitles.
- Montaj form settings: single local path or one uploaded video, name optional,
  mode `auto|pauses|highlights`, target duration 60 s, segment length 4 s, min
  silence 0.35 s, silence threshold -35 dB, format `9x16-1080` / `16x9-1080` /
  `16x9-720`, fps 30, fade-out 1.5 s, loudness -14 LUFS. Projects with a
  montage plan open in the Montaj workflow and carry a `montaj` badge in
  Recente.

`auto` takes the same plan options plus `-o` (MP4), `--plan-out`, `--no-report`,
`--no-verify`, `--effects` (apply the plan's HyperFrames effects) and
`--subtitles` (generate karaoke subtitles from speech and burn them).

`plan` options: `--target 60`, `--cut-mode music|fixed` (default `music`),
`--every N` (fixed-mode spacing, default 2; passing it alone switches to
`fixed`), `--clips N` (target number of clips, default 0 = all/automatic;
keeps the most suitable N clips in shooting/selected order),
`--clip-order "b.mp4,a.mp4"` (exact manual selection and order; unlisted clips
are excluded, unknown names are an error, `target_clips` is ignored), `--fade-out 1.5`,
`--lufs -14`, `--width 1080`, `--height 1920` (default 9:16 vertical; use
`--width 1920 --height 1080` for landscape), `--fps 30`,
`--order chronological|folder` (default `chronological`), `--name "..."`,
`--out output/plan.json`, `--config file.json`, `--model <video or folder>`
(learn it once before planning), `--style <profile|auto>`, `--no-style`.
`render` options: `-o output/custom.mp4`, `--no-verify`,
`--subtitles [ASS]` (no value = `output/<slug>_subtitles.ass`; an explicit path
burns that file; without the flag the render stays clean), `--effects` (apply
the plan's HyperFrames effects; the default output name gains `_efecte`).

Style from reference Reels (`framaflux style`, then `plan --style`):

- It measures, it does not guess taste: FFmpeg scene detection for the cuts,
  small RGB frames at 6 fps for motion/brightness/palette/flash spikes, ffprobe
  for format/duration, and librosa (optional, `--no-beats` skips it) for BPM.
- The profile JSON holds `aspect`, `width`/`height`, `duration_seconds`,
  `bpm`/`beat_seconds`, `shots` (median/cuts_per_second/fast_ratio), `motion`,
  `brightness`, `flash_rate`, `palette`, compact `references` and honest
  `notes` (no OCR: caption style is not learned).
- `apply_style_to_config` (used by `plan --style`) sets the vertical format,
  cut pacing bounds (`min/max_clip_seconds` around the median shot), beats
  between cuts and beat effects (flash only when references flash, zoom scale
  from motion, title duration from the median shot). Explicit CLI flags still
  win because the style is applied before them.
- Plans store the applied profile under `plan["style"]` for reproducibility.
- **Learned library** (`--learn`, `--show`, `plan --style auto`): the profile is
  merged into `style/profile.json` **inside the project** (or `--library` /
  `FRAMAFLUX_STYLE_LIBRARY`), weighted by how many references each side saw, so
  every new model video improves the style instead of replacing it. The newest
  readable subtitle style wins. Because it lives in the project, the style
  travels to another computer or the server with the repo; it holds
  measurements only (no media), so committing it is safe and intended.
- **Manual clip selection**: in the Studio Sources step, tick "Aleg eu clipurile
  și ordinea lor", load the folder's videos (`GET /api/folder/videos`, local mode
  only) and order them with ↑/↓; the order is sent as `settings.clip_order`.
  From the CLI use `--clip-order`. With no manual list the planner picks the
  most suitable clips itself (`--clips N`).
- **From a phone**: `framaflux studio --host 0.0.0.0` prints the LAN URL
  (`http://<ip>:8765/`); the phone on the same Wi-Fi opens it, uploads its
  videos and drives the same pipeline. The responsive UI stacks the columns.
- **Model as an input**: `framaflux plan/auto ... --model "<video or folder>"`,
  or the Studio field "Video model pentru stil", learns that model before
  planning (same memory: one learn per content fingerprint) and then plans
  with it. The Studio stores the model path in the project settings and
  `style_model` in the project JSON; cloud mode refuses local model paths.
- **Automatic learning**: before every `plan` (CLI and Studio), FramaFlux scans
  the inbox (`media/model` by default, `FRAMAFLUX_STYLE_INBOX` to change it),
  learns each *new* video once (content fingerprint, so renames and re-adds are
  skipped), merges it into the library and then applies the learned style
  automatically (`--no-style` opts out, an explicit `--style` wins). Already
  learned videos can be deleted: the measurements stay. Hashing the inbox on
  each plan is cheap; only new videos are analyzed.
- **Subtitle style from the model**: if an `.ass`/`.ssa` sits next to a
  reference video (same stem or stem prefix), FramaFlux reads font, size,
  colours, outline, position, margin, karaoke mode and uppercase from it;
  Primary is the spoken word and Secondary the base when the file has karaoke.
  An `.srt` gives only timings. From a burned-in image no style is learned
  (no OCR) - say so instead of pretending.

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

Subtitles (E4) — final-video workflow (primary) and legacy plan flow:

```bash
framaflux fonts [--all] [--search NAME] [--refresh]   # ✓ fonts have all Romanian diacritics
# 1. optional editable local draft from the final video returned from Premiere
framaflux transcribe "colindatori-sc-96 final.mp4" --model medium --language ro
#    -> colindatori-sc-96 final_transcriere.txt (edit/correct it) + .ass/.srt/.json
# 2. align corrected text to speech and burn a NEW MP4 (source untouched)
framaflux final "colindatori-sc-96 final.mp4" --text-file "text corectat.txt" \
  --name "colindatori-sc-96 final" \
  --font "Georgia" --color "#FFFFFF" --highlight "#FFD24A" --highlight-mode jump
#    -> "colindatori-sc-96 final_subtitrari.mp4/.ass/.srt/.json"; --no-render = files only
framaflux burn "<video>" "<subtitles.ass>"            # burn any ASS into a new MP4

# legacy plan flow
framaflux subtitles <plan.json> \
  --font "Georgia" --color "#FFFFFF" --highlight "#FFD24A" \
  --highlight-mode jump --source clips --model small
framaflux render <plan.json> --subtitles             # burns output/<slug>_subtitles.ass
```

- **Final-video workflow (no timeline, no plan)** — FramaFlux renders the clean
  montage (`colindatori-sc-96_61s.mp4`), the user edits main parts in Premiere
  Pro 2019 and returns the final video. `framaflux transcribe <video|audio>` is
  also a standalone local transcriber: it writes an editable draft
  `<stem>_transcriere.txt` (one line per caption) plus `.ass/.srt/.json`.
  `framaflux final <video> --text ...` / `--text-file ...` aligns the user's
  corrected tokens (diacritics, punctuation, names) word-by-word to the speech
  recognized by Whisper (DP on folded keys; unmatched tokens interpolated
  between anchors; no speech -> uniform spread with an explicit warning), then
  writes `.ass/.srt/.json` and, unless `--no-render`, burns a **new** MP4 with
  libass. Without `--text`/`--text-file`, `final` uses direct local
  transcription. Naming: `suggest_output_label("colindatori-sc-96BT.mp4")` ->
  `colindatori-sc-96 final`; derived files are
  `colindatori-sc-96 final_subtitrari.mp4/.ass/.srt/.json`; the source video is
  never overwritten (`--name` custom label, `--out` explicit base/dir). Text
  files support UTF-8/UTF-16/cp1250; `--text` accepts a literal string or an
  existing .txt/.md path.
- **Transcription** — `faster-whisper` runs locally with word timestamps; audio
  is decoded per file by FFmpeg to 16 kHz mono PCM (avoids the `av`/faster-whisper
  decode incompatibility). `vad_filter` is on by default so music-only clips do
  not hallucinate words (`--no-vad` disables). Default model `medium` (more
  accurate, slower on CPU; `tiny|base|small|medium|large-v3|large-v3-turbo`),
  default language `ro` (`auto`, `en`, `fr`, `de`, `es`, `it`, `pt`, `nl`, `hu`,
  `el`, `tr`, `uk`, `ru` also accepted). GPU is tried first only with
  `--device auto`/`cuda`; on the current laptop CUDA is unusable, so it
  automatically falls back to CPU int8. First run downloads the model once into
  the Hugging Face cache; per-file transcripts are cached in
  `output/.whisper/<sha1>.json` (Studio: `studio_data/.whisper/`), so a new
  style/color does not retranscribe. Install with
  `pip install -e ".[subtitles]"` (faster-whisper, fonttools, numpy).
- **Fonts** — `fonts.py` scans system fonts plus `assets/fonts/` and
  `studio_data/fonts/` (drop custom `.ttf`/`.otf` there). FontTools checks the
  cmap for `ă â î ș ț` and uppercase. `framaflux fonts` lists only complete
  fonts by default (✓; `?` = not verified without fontTools; `--all` shows the
  rest). `resolve_font` accepts a family name, a file stem or a font path and
  errors unless `--allow-missing-diacritics` is passed. Default `Arial`; count
  on the current machine: 440 styles / 130 families, 96 families complete.
- **Caption grouping** ends a caption after a sentence end (`.` `!` `?` `…`,
  ignoring trailing quotes): the next word usually belongs to another speaker
  and starts a new line, on top of the max words/chars/duration/gap rules.
- **Karaoke ASS** — styled ASS generated with libass (no fontconfig needed; FFmpeg
  resolves the font family). `color` is the base color, `highlight` is the
  spoken-word color, `outline_color`/`outline`/`shadow` keep text legible.
  `highlight_mode`: `jump` (classic karaoke, spoken word switches to highlight
  and stays), `sweep` (`\kf` fill), `active` (spoken word turns highlight then
  returns to base). Word timing comes from Whisper, clamped per segment. Other
  style options: `--font-size 62`, `--position bottom|middle|top`, `--position-y 0..1`
(continuous vertical spot, e.g. 0.35 between middle and top; overrides the
preset and margin), `--margin-v`,
  `--bold/--no-bold`, `--italic`, `--uppercase`, `--max-chars 40`,
  `--max-words 6`, `--outline`, `--shadow`. Colours accept `#RRGGBB`.
- **Legacy plan outputs** — `output/<slug>_subtitles.ass`, `.srt`, `.json`
  (style, stats, cues and words); `--out` overrides the base path. Cues carry
  `segment`/`clip` so stats show how many segments have speech. Stats/warnings
  are honest about sparse speech; on the real "Colindători SC 96" footage only
  2/40 segments had recognizable words (short chants), and the music-only
  soundtrack yields nothing with `small` — use `--source music` if the user
  wants sung lyrics and say what was found rather than inventing captions. The
  real returned video `colindatori-sc-96 final` was not present locally, so the
  final flow was verified end-to-end on a synthetic speech clip (draft `small`,
  corrected text aligned 9/9, burn to `colindatori-sc-96 final_subtitrari.mp4`,
  source byte-identical); say so instead of claiming it was run on the real
  final video.
- **Studio** — top menu workflows: **Slideshow** (Surse → Plan with the
  HyperFrames effects card and Premiere export → Randare; no subtitle options),
  **Montaj** (one long recording, own plan/replan/card, no subtitles/effects/
  Premiere), and **Adaugă Subtitrare** (the only workflow with subtitles; 3
  skippable steps: 1 Video final — local path or
  upload, proposed label `colindatori-sc-96 final`; 2 Text & voce — generate a
  local draft, download it, edit/paste corrected text, save; 3 Stil & randare —
  font select grouped by diacritics coverage (fonts without all diacritics
  hidden until show-all; picking one sends `allow_missing_diacritics`), base and
  highlight colour pickers + hex, highlight mode, size, position, uppercase,
  max words, model, language, VAD, live preview, ASS/SRT/JSON links and "Arde
  subtitrările într-un MP4 nou"). API for the final flow:
  `POST /api/final/uploads`, `GET/POST /api/final/projects`,
  `GET/PATCH /api/final/projects/{id}`,
  `POST /api/final/projects/{id}/transcribe|subtitles|render`,
  `GET /api/final/projects/{id}/draft.txt|.srt|.ass|.json`,
  `/subtitles.ass|.srt|.json`, `/source|video|download`. State lives in
  `studio_data/final/projects/<id>/`; uploads in `studio_data/final/uploads/`.
  Draft generation never overwrites manually edited text; changing the text
  marks generated subtitles/render stale and blocks burning (409) until
  regenerated; text edits, transcription, subtitle generation and render are
  refused (409) while a job runs; drafts don't include plan/timeline. Legacy
  The generated final subtitles can be corrected by hand: the Studio shows an
  editable row per caption (start seconds, end seconds, text) and
  `PATCH /api/final/projects/{id}/subtitles` with `{"cues": [{start, end, text}]}`
  rewrites ASS/SRT/JSON (unchanged text keeps its Whisper word timings, scaled to
  the new window; changed text spreads new words) without retranscribing. The
  previously burned MP4 is marked stale: its URL is hidden and `/video` answers
  409 until re-burned - the user previews the new MP4 in the Studio before
  downloading it. `GET /api/final/projects/{id}/preview.png?t=<seconds>`
  renders one source frame with the current ASS (no full burn) and the Studio
  shows four of them under the caption editor. Changing font/colour after
  generating disables the burn button until the user regenerates the
  subtitles (the ASS keeps the old style otherwise). The PATCH also accepts
  `style` (and `allow_missing_diacritics`) to restyle the saved captions
  without retranscribing or losing corrections - Studio shows "Aplică stilul
  pe subtitrarea salvată" exactly then.
  `GET /api/final/projects/{id}/premiere.xml` exports an FCP7 XML of the final
  video (V1 + A1) with one ranged marker per caption (text as the marker name),
  so the edit can continue in Premiere with the subtitles visible.
  `POST /api/final/projects/{id}/subtitles/regroup` re-splits saved captions
  after sentence ends (button "Reîmparte pe propoziții"), keeping the original
  word timings - it applies the caption rule to subtitles made before it.
  `GET /api/final/projects/{id}/premiere.zip` bundles the Premiere timeline XML,
  the editable captions (.ass/.srt/.json), the burned MP4 (or the source) and a
  short readme - one download that moves the whole final to another machine.
  For subtitles on their own track: `GET /api/final/projects/{id}/overlay.mov`
  renders a transparent ProRes 4444 subtitle layer (cached by ASS freshness,
  big file), and `GET /api/final/projects/{id}/premiere-overlay.xml` builds the
  timeline with V1 video, V2 overlay and A1 audio. Premiere imports the MOV as
  an alpha clip: the layer can be toggled/moved, but the text stays the ASS/SRT.
  The legacy plan flow has the same pair through the API: `GET /api/projects/{id}/overlay.mov`
  and `GET /api/projects/{id}/premiere-overlay.xml` (video on V1, subtitles on
  V2, soundtrack on A1), but not in the Slideshow UI. API: `GET /api/fonts`, `POST /api/projects/{id}/subtitles`
  (`style`, `source`, `model`, `language`, `vad`, `allow_missing_diacritics`;
  background job with `subtitles.status` running/done/error and progress),
  `GET /api/projects/{id}/subtitles.ass|.srt|.json`; render/replan are refused
  (409) while transcription runs and replanning clears subtitles.

Effects and titles (E5) — HyperFrames:

```bash
framaflux effects <plan.json>                          # project + render output/<slug>_efecte.mp4
framaflux effects <plan.json> --no-render              # only the editable HyperFrames project
framaflux effects <plan.json> --video base.mp4 -o out.mp4
framaflux effects <plan.json> --no-flash --zoom-scale 1.15 \
  --text "Crăciun fericit" --subtitle "FramaFlux" --title-beat 4 \
  --flash-on cuts --flash-every 2 --quality draft
framaflux effects <plan.json> --transitions --transition-style glitch \
  --transition-at cuts --transition-duration 0.45 --transition-intensity 1.0
framaflux render <plan.json> --effects                 # render, then apply the plan's effects
```

- **Cues on the beat grid** — flash, zoom and title are placed from the plan's
  beat grid (`audio.beats`, energies). `on` picks the moments: `beats`
  (every N beats), `cuts` (each interior cut) or `accents` (beats above the
  mean energy). `max_count` caps each effect (0 = no cap); a cue never overlaps
  the next one of the same effect. The title starts at `--title-start`
  (default 0) or at `--title-beat <index>`; its text defaults to the project
  name and supports `{name}`/`{slug}`. Cues carry `beat_index`, `beat_time`,
  `beat_deviation` and `on_beat`.
- **Editable HyperFrames project** — `output/<slug>_efecte/` holds `index.html`
  (root `data-composition-id="main"` with `data-width/height/fps/duration`, a
  paused GSAP timeline registered in `window.__timelines["main"]`, one
  `#stage` wrapper with the base video, `#flash`, `#title` and, only when
  transitions use those styles, `#leak`/`#glitch` overlays, all with
  `data-start`/`data-duration`), `effects.json` (options, cues, paths),
  `hyperframes.json`, `meta.json` and `assets/base.mp4` + `assets/gsap.min.js`
  (GSAP is bundled locally, no network). Open it with
  `npx hyperframes preview` in that folder; render it manually with
  `npx hyperframes render`.
- **Rendering** — `hyperframes render --quality looks` renders the picture;
  FramaFlux muxes the base video's audio back with FFmpeg (so the loudness
  already verified by FramaFlux is preserved). The base video is re-encoded
  once with a 1 s keyframe interval so HyperFrames can seek every frame.
  HyperFrames resolution: `FRAMAFLUX_HYPERFRAMES_BIN`, then an installed
  `hyperframes` executable, then `npx --yes hyperframes@0.10.59` (first run
  downloads it; Node.js >= 22.19 required). `--quality draft|looks|delivery`.
- **Defaults/limits** — flash `#FFD24A`, intensity 0.55, 0.16 s, every 4 beats,
  max 8; zoom ×1.08, 0.32 s, every 2 beats, max 12; title 2.5 s, centered,
  Playfair Display 96 px, `#F5F1E8` with `#D4AF37` accent. Ranges are validated
  (e.g. intensity 0–1, zoom 1.01–2, title duration 0.21–60 s).
- **Trend transitions (opt-in only)** — `effects.transitions` is disabled by
  default (`enabled: false`); the rest of the pipeline behaves exactly as
  before unless it is enabled. Eight self-contained local styles (no paid
  assets): `whip` (fast pan + skew/blur), `zoomblur` (zoom-through + blur),
  `glitch` (digital jitter + cyan/magenta bands), `lightleak` (warm gradient
  leak), `spin` (rotate + scale pump), `shake` (jitter), `blur` (focus pull),
  `slide` (vertical slide). Options: `style` `auto` (cycles styles
  deterministically with `seed`) or one style, `at` `cuts|beats|both`, `duration`
  0.12–1.6 s (default 0.45), `intensity` 0.2–2.0 (default 1.0), `every_beats`
  (default 4), `max_count` (0 = all), `seed` (default 0). Windows are centred
  on cuts/beats, clamped at timeline edges, kept non-overlapping and skip zoom
  punch-ins that would fight over `#stage`. CLI on `effects` (and `render
  --effects` when the plan/options include transitions): `--transitions`,
  `--transition-style`, `--transition-at`, `--transition-duration`,
  `--transition-intensity`, `--transition-every`, `--transition-max`,
  `--transition-seed`. Cues use `effect: "transition"` with `style`, `time`,
  `cut_time`, `end`, `duration`, `intensity` and beat fields; the HTML adds
  `#leak`/`#glitch` overlay clips (track-index 3/4, `mix-blend-mode: screen`)
  and GSAP `fromTo` tweens on `#stage`/overlays with explicit resets.
- **Studio** — "Efecte pe bătaie" card in the Plan step of the **Slideshow** workflow (enable for render,
  flash/zoom/title toggles, title text/duration, flash color/intensity, zoom
  scale, flash spacing) plus the optional "Tranziții în trend" block
  (`#fxTransition` unchecked by default, style/placement/duration/intensity;
  checking it enables "Aplică la randare"). The render request takes
  `effects: {enabled, flash, zoom, title, transitions}`; `POST
  /api/projects/{id}/effects` builds the project for an already rendered video
  and `GET /api/projects/{id}/effects.json|.html` downloads it. Render refuses
  effects with 422 (invalid/none active) or 503 (HyperFrames missing) and
  replanning drops the effects project. `/api/defaults` exposes `effect_names`,
  `effects` (including `transitions` defaults), `transition_styles`,
  `transition_style_choices` and `transition_placements`.

Cloud mode (E6) — `framaflux studio --mode cloud` (or `FRAMAFLUX_STUDIO_MODE=cloud`):

- **Accounts** — register/login from the UI or the API; passwords are scrypt
  hashes with a per-account salt and session tokens are stored only as SHA-256
  hashes (`cloud/sessions.json`, 30 days, revoked on logout). Every `/api/*`
  request except `/api/health` and `/api/auth/*` needs `Authorization: Bearer
  <token>` (401 otherwise). The UI shows a login/register gate and a user chip.
- **Isolation** — each account writes under
  `studio_data/cloud/users/<id>/data/` (projects, uploads, final-video projects,
  Whisper cache); another account gets 404 for those ids. Local folder paths are
  refused (403) in cloud mode: use `/api/uploads`.
- **Render queue** — `POST /api/projects/{id}/render` enqueues a job
  (`status: queued`, `position`); a persisted FIFO worker renders one job at a
  time (`FRAMAFLUX_CLOUD_RENDER_SLOTS`, default 1). `GET /api/queue` lists the
  account's jobs. A restart marks interrupted jobs as errors instead of leaving
  them stuck. Local mode keeps rendering immediately, as before.
- Never claim `framaflux.ro` is live: cloud mode is implemented locally, but
  hosting/HTTPS/deploy are a separate step.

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
     reusing a clip prefers a non-overlapping window (as long as it is not much
     worse than the best), then the next-best unused in-point. So a folder with
     one continuous filming (or a few long ones) is cut into distinct pieces
     without manual splitting; `target_clips` is ignored for a single video.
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
5. `render` — one FFmpeg pass: per-segment `-ss` + `fps` + scale/crop fill the plan's frame (9:16 by default)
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
8. `effects` — selects flash/zoom/title cues on the plan's beat grid, writes
   an editable HyperFrames project (`output/<slug>_efecte/`), renders it with
   the HyperFrames CLI and muxes the base video's audio back. `render
   --effects` does the base render first (with subtitles if asked), then the
   same step; the default name gains `_efecte` (after `_subtitrari`).

## Defaults

| Setting | Default |
|---|---|
| Aspect / resolution | 9:16 vertical, 1080×1920, 30 fps (pass `--width 1920 --height 1080` for 16:9) |
| Target duration | 60 s (accept 55–65 s) |
| Cut rhythm | `music`: automatic music-driven cuts, ~2–8 beats (fallback `fixed` every 2 beats) |
| Clip order | `chronological` by recording timestamp; fallback folder order |
| Highlight windows | best-interest window inside margins (no clip openings/endings) |
| Clip selection | `target_clips` default 0 = automatic/all; when >0, ranks clips by best interest window for a typical segment, keeps the top N in chronological/selected order, filters clips shorter than the shortest valid beat span (music mode), fills unanalyzed clips last in order, uses each selected clip once when rhythm allows N segments |
| Segment bounds (plan warnings) | 0.5–5.0 s |
| Loudness | -14 LUFS (tolerance ±1.5 LU) |
| Audio fade-out | 1.5 s |
| Video | libx264, CRF 18, preset medium, yuv420p |
| Audio output | AAC 192k, 48 kHz, stereo |
| Premiere export | FCP7 XML (xmeml), Premiere 2019+ (E2) |
| Subtitles | Whisper `medium`, language `ro`, source `clips`, VAD on, CPU fallback, font `Arial` 62 px bold, base `#FFFFFF`, highlight `#FFD24A`, mode `jump`, bottom, margin 90, max 6 words / 40 chars, uppercase off; final-video labels derived as `<label>_subtitrari.*`, source untouched |
| Effects (E5) | Off until enabled (`--effects` / Studio checkbox); flash `#FFD24A` 0.55 every 4 beats (max 8), zoom ×1.08 every 2 beats (max 12), title = project name, 2.5 s, center, Playfair Display 96 px; HyperFrames via installed CLI or `npx --yes hyperframes@0.10.59` |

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
   recording time (e.g. clips lack capture timestamps). When the folder has
   many more clips than fit in the target duration (e.g. 132 clips for ~60 s
   and the user wants 60–70), pass `--clips 65` (or their number): the plan
   scores each clip by its best interest window, keeps the top N in shooting
   order and builds N segments when the music rhythm permits; the rest stay
   untouched in the folder. Studio exposes the same as "Clipuri folosite"
   (`target_clips` in `PlanSettings`, also in the Regenera plan card). In the
   summary, state how many clips were selected from how many and any warnings
   about clips too short or unanalyzed. Plan diagnostics: `clips.count`
   (source total), `clips.selected_count`, `clips.selected`,
   `clips.selection_applied`, `clips.target_clips`.
4. Show the user the plan summary (duration, BPM, segments, cuts on beat,
   spacing range, average interest, clip order, warnings) and the plan JSON
   path — `framaflux report "<plan>"` writes the Markdown report to
   `output/<slug>_raport.md` (Studio: "Raport plan" button,
   `GET /api/projects/{id}/report.md`) — then wait for approval. For changes:
   re-run `plan` with options or edit the JSON segments, then `report` again
   and `render`. Never touch source clips.
5. Run `framaflux render "<plan>"` — or suggest the user open `framaflux studio`
   and upload/point to the same sources if they prefer clicking through. If the
   user wants karaoke captions, first run `framaflux subtitles "<plan>"` with
   their font/colors/mode (see "Subtitles" above; never use a font without
   Romanian diacritics unless they explicitly accept it) and then
   `framaflux render "<plan>" --subtitles` (or use Studio's subtitles card and
   "Randează cu subtitrări"). Report exit status, output path, elapsed time,
   size, whether captions were burned, and the verify summary. If verification
   fails, read the report and report the exact failing check; do not claim
   success.
6. Offer `framaflux export-premiere "<plan>"` (and Studio's "Export Premiere
   XML" button) as a separate optional step. If the user wants beat-synced
   effects or a title, run `framaflux effects "<plan>"` (or
   `framaflux render "<plan>" --effects`) and show the generated HyperFrames
   project path plus the effect/title summary; `/efecte` handles it from chat. Tell the user where the XML was
   written and that importing it in Premiere Pro (File → Import, Ctrl+I)
   references the
   original clips in place. Note: the MP4 loudness/fade-out are render-only;
   the Premiere timeline has the raw soundtrack trimmed to the montage length
   on A1 and each clip's original sound on A2, muted per clip so the user can
   enable selected takes (right-click the audio clip → Enable, or Clip →
   Enable). Audio clips are not linked to the video clips, so enabling sound
   never disables the picture.
7. Final-video subtitles (the user's primary E4 flow): when the user returns the
   edited final video (e.g. `colindatori-sc-96 final.mp4`), do not touch it and
   do not ask for plan/timeline/music. Optional: run `framaflux transcribe
   "<video>"` locally, give the user the editable draft `.txt`, and wait for
   the corrected text (or let them skip it and use direct transcription). Then
   run `framaflux final "<video>" --text-file "<corrected.txt>"` (or `--text`)
   with their chosen font/colors/mode (`--no-render` for files only); it
   writes `<label>_subtitrari.ass/.srt/.json` and a new MP4
   `<label>_subtitrari.mp4` (e.g. `colindatori-sc-96 final_subtitrari.mp4`).
   Report captions/words/alignment stats, warnings and both the new MP4 and
   that the source stayed intact. The same flow is in Studio workflow "Adaugă
   Subtitrare" (3 skippable steps); `/subtitrari <video> [text]` handles it
   from chat. Default model is `medium` (slow on CPU; mention `small`/`base` if
   the user wants speed).
7b. Montage from one long recording (no music, no subtitles): when the user
   wants pauses removed or the best moments kept from a single recording, run
   `framaflux montage "<video>" --mode auto|pauses|highlights --duration N`
   (useful flags: `--segment`, `--min-silence`, `--silence-db`, `--format`,
   `--fps`, `--fade-out`, `--loudness`, `--render`). Show the segment table /
   report and warnings; explain `auto` chose pauses or highlights and whether
   the source audio or a silent track was used. Do not offer subtitles,
   HyperFrames effects or Premiere export for a montage; Studio's **Montaj**
   workflow is the clickable equivalent and keeps the original audio (or
   silence) without a soundtrack.

## Cloud / GitHub notes

- The Studio frontend is a static app and the API is versioned under `/api/*`;
  keep them decoupled so `framaflux.ro` can reuse both. Never hardcode local
  filesystem paths into the frontend.
- Cloud mode (E6) is server-side-ready: accounts + bearer sessions, per-account
  data roots and the persisted render queue (`src/framaflux/cloud.py`). The
  frontend logs in through `/api/auth/*` and shows queue positions. Deployment
  (hosting, HTTPS, secrets) is intentionally out of the local flow.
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
