---
description: Doar plan + raport de plan (fără randare) din folder + piesă, cu durată, ritm și ordine
---

Construiește planul FramaFlux și raportul lui, fără randare: $ARGUMENTS

Încarcă și respectă `.opencode/skills/framaflux/SKILL.md` (originalele rămân neatinse, nimic media în Git, răspunsuri în română).

Din argumente extrage natural:
- folderul cu clipuri (obligatoriu; dacă lipsește, întreabă-mă);
- piesa audio (`--music`; dacă lipsește, folosește singura piesă din folder sau întreabă-mă);
- durata țintă (`--target`, implicit 60 s);
- ritmul tăieturilor: automat după muzică (implicit) sau fix (`--cut-mode fixed` / `--every N` bătăi);
- ordinea clipurilor: cronologică după ora filmării (implicit) sau cea din folder (`--order folder`);
- numele proiectului (`--name`), dacă l-am spus.

Pași:
1. Rulează `framaflux plan ...` (dacă `framaflux` nu e în PATH, folosește `.venv\Scripts\framaflux.exe`).
2. Rulează `framaflux report <plan.json>` ca să scrie raportul Markdown.
3. Prezintă-mi pe scurt: durata, numărul de segmente și tăieturi, câte tăieturi cad pe ritm, BPM, ordinea, eventualele avertismente, apoi tabelul tăieturilor și calea raportului.
4. **Nu randa.** Spune-mi că pot continua cu `/randeaza` după ce aprob planul, sau cu `/montaj` pentru fluxul complet.
