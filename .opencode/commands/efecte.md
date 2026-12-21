---
description: Efecte și titluri FramaFlux pe bătaie cu HyperFrames (flash, zoom punch-in, titlu animat) — proiect editabil + randare opțională
---

Aplică efecte și titluri FramaFlux pe bătaie: $ARGUMENTS

Încarcă și respectă `.opencode/skills/framaflux/SKILL.md` (originalele rămân neatinse, randarea scrie doar în `output/`, răspunsuri în română).

Din cerere extrage natural, fără să inventezi:
- **planul**: calea către `*_plan.json` dacă e dată; altfel cel mai recent `output/*_plan.json` după data modificării (spune care).
- **videoul de bază** (`--video`): dacă am dat o cale/nume de MP4; altfel FramaFlux folosește MP4-ul randat implicit pentru plan (`output/<nume>_<durata>s.mp4`) și îți spune dacă lipsește (atunci randează întâi planul cu `/randeaza`).
- **efectele și parametrii**: flash (`--flash/--no-flash`, `--flash-color`, `--flash-intensity`, `--flash-every`, `--flash-on beats|cuts|accents`), zoom (`--zoom/--no-zoom`, `--zoom-scale`, `--zoom-every`), titlu (`--title/--no-title`, `--text`, `--subtitle`, `--title-beat`, `--title-start`, `--title-duration`, `--title-position top|center|bottom`, `--font`, `--font-size`, `--color`, `--accent`, `--uppercase`).
- dacă am cerut doar proiectul („fă-mi proiectul HyperFrames”, „fără randare”), adaugă `--no-render`.

Pași:
1. Rulează `framaflux effects "<plan.json>"` cu opțiunile extrase (dacă `framaflux` nu e în PATH, folosește `.venv\Scripts\framaflux.exe`). Prima rulare poate descărca HyperFrames prin `npx` și poate dura.
2. Raportează: efectele active, câte flash-uri și zoom-uri au căzut pe bătaie, textul și poziția titlului, calea proiectului HyperFrames (`output/<nume>_efecte/` cu `index.html`, `effects.json`, `assets/base.mp4`) și, dacă s-a randat, calea MP4-ului `output/<nume>_efecte.mp4` plus rezultatul verificării.
3. Spune clar că proiectul HyperFrames rămâne editabil (se poate deschide cu `npx hyperframes preview` în folderul lui) și că originalele nu au fost atinse.
4. Oferă pasul următor: ajustarea parametrilor (ex. `--flash-on cuts --zoom-scale 1.15`) sau randarea directă din plan cu `framaflux render "<plan.json>" --effects`.
