---
description: Randează (FFmpeg) un plan FramaFlux aprobat și rulează verificarea automată
---

Randează planul FramaFlux aprobat: $ARGUMENTS

Încarcă și respectă `.opencode/skills/framaflux/SKILL.md` (originalele rămân neatinse, randarea scrie doar în `output/` sau în folderul indicat, răspunsuri în română).

- Dacă argumentele conțin o cale către un fișier `*_plan.json`, folosește-o.
- Dacă nu, alege cel mai recent `output/*_plan.json` după data modificării și spune-mi care este.
- Dacă nu există niciun plan, spune-mi că mai întâi trebuie generat planul (`/planifica` sau `/montaj`).

Pași:
1. Rulează `framaflux render "<plan.json>"` (dacă `framaflux` nu e în PATH, folosește `.venv\Scripts\framaflux.exe`). Verificarea automată pornește după randare.
2. Raportează: durata randării, calea MP4-ului și rezultatul verificării (x/y verificări, durată, rezoluție, LUFS, câte tăieturi cad pe ritm).
3. Dacă vreo verificare eșuează, spune exact care și ce sugerezi; nu modifica originalele.
