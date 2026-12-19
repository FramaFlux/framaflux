---
name: FramaFlux
description: Local-first, beat-synced video montage. Use when the user asks to assemble clips from a folder into a ~60s MP4 on a soundtrack, export a Premiere timeline, add dynamic captions or effects, or run FramaFlux commands such as doctor, scan, beats, plan or render.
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
4. Before rendering, show the plan summary (clip count, duration, first/last
   cut, beat alignment) and ask for approval.
5. Keep the brand: black stage, gold light, uppercase wordmark, tagline
   `Edit video at the speed of thought!`. User-facing text in Romanian.

## Current commands

```bash
framaflux doctor     # verify Python, FFmpeg, ffprobe, libx264, Git, Node, GPU
framaflux version    # print the version
```

Planned commands (implemented in order):

```bash
framaflux scan  <folder>                  # ffprobe metadata for every clip
framaflux beats <music>                   # BPM, beat grid, energy sections
framaflux plan  <folder> --music <file>   # editable EDL JSON
framaflux render <plan.json>              # MP4 + audio mix + loudness
framaflux export-premiere <plan.json>     # FCP7 XML for Premiere 2019
```

## Defaults

| Setting | Default |
|---|---|
| Aspect / resolution | 16:9, 1920×1080, 30 fps |
| Target duration | 60 s (accept 55–65 s) |
| Cut rhythm | every 2 beats |
| Clip order | folder order |
| Loudness | -14 LUFS |
| Audio fade-out | 1.5 s |
| Premiere export | FCP7 XML (xmeml), Premiere 2019 compatible |

The defaults live in `config.example.json`. Ask before changing them.

## Workflow

1. Run `framaflux doctor` and fix any required failure.
2. Validate the input folder: count clips, check extensions and durations with
   `ffprobe`, confirm the soundtrack exists.
3. Analyze the soundtrack and build the plan. Show a short table:
   `# | clip | in → out | duration | beat`.
4. Wait for approval. If the user asks for changes, edit the plan, not the
   source clips.
5. Render, then verify the output with `ffprobe` (duration, resolution, fps,
   audio, loudness).
6. Offer the Premiere XML export as a separate, optional step.

## Brand references

- `docs/BRAND.md` — palette, typography, logo usage, tone.
- `docs/PREZENTARE-PROIECT.md` — vision, scope, roadmap, risks.
- `docs/DECISIONS.md` — decisions already made.
- `docs/BACKLOG.md` — ideas parked for later.

## Reporting

Be concise and concrete. Use a small table for the plan and a one-line result
such as:

> `output/demo_60s.mp4` · 60.0 s · 1920×1080 · 30 fps · -14.0 LUFS · 14 tăieturi, 13 pe bătaie.
