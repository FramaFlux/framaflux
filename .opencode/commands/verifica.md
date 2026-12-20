---
description: Verifică un MP4 randat FramaFlux (durată, rezoluție, audio, tăieturi pe ritm)
---

Verifică un MP4 randat cu FramaFlux: $ARGUMENTS

Încarcă și respectă `.opencode/skills/framaflux/SKILL.md` (răspunsuri în română; verificarea nu modifică nimic).

- Dacă argumentele conțin calea unui videoclip, folosește-o.
- Dacă nu, alege cel mai recent MP4 randat (din `output/*.mp4` sau `studio_data/projects/*/output.mp4`, după data modificării) și spune-mi ce fișier ai ales.
- Dacă există un plan potrivit (lângă video sau în `studio_data/projects/<id>/project.json`), pasează-l cu `--plan` ca să compare durata și tăieturile.

Pași:
1. Rulează `framaflux verify <video> [--plan <plan.json>]` (dacă `framaflux` nu e în PATH, folosește `.venv\Scripts\framaflux.exe`).
2. Rezumă verificările: câte trec, durata, rezoluția, fps, LUFS, prezența audio și câte tăieturi cad pe ritm. Dacă ceva eșuează, spune exact ce.
