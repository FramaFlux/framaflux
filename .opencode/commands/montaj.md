---
description: Flux complet FramaFlux — folder + piesă → plan pe ritm → raport → aprobare → randare + verificare
---

Rulează fluxul FramaFlux pentru: $ARGUMENTS

Încarcă mai întâi skill-ul local `.opencode/skills/framaflux/SKILL.md` și respectă-i regulile: originalele rămân neatinse, nimic media în Git, iar răspunsurile sunt în română.

Din argumente extrage natural, fără să inventezi:
- folderul cu clipuri (obligatoriu; dacă lipsește, întreabă-mă);
- piesa audio (`--music`; dacă lipsește, folosește singura piesă din folder sau întreabă-mă);
- durata țintă (`--target`, implicit 60 s);
- numărul de clipuri folosite (`--clips N`, opțional; ex. `65` din 132 de cadre, păstrate în ordinea filmării; 0 sau lipsă = automat);
- ritmul tăieturilor: automat după muzică (implicit) sau fix (`--cut-mode fixed` / `--every N` bătăi);
- ordinea clipurilor: cronologică după ora filmării (implicit) sau cea din folder (`--order folder`);
- numele proiectului (`--name`), dacă l-am spus.

Pași:
1. Rulează `framaflux plan ...` cu opțiunile potrivite (dacă `framaflux` nu e în PATH, folosește `.venv\Scripts\framaflux.exe`).
2. Rulează `framaflux report <plan.json>` și citește raportul Markdown generat; arată-mi rezumatul și tabelul tăieturilor.
3. **Oprește-te și cere aprobarea mea explicită înainte de randare.** Nu randa fără confirmarea mea.
4. După aprobare rulează `framaflux render <plan.json>` (verificarea pornește automat) și raportează rezultatul verificării și calea MP4-ului.
5. Menționează opțional că pot adăuga subtitrări karaoke cu `/subtitrari` (font ales, culoare pentru cuvântul rostit), că le pot arde la randare cu `/randeaza --subtitrari`, și că pot exporta timeline-ul Premiere cu `framaflux export-premiere <plan.json>` sau comanda `/premiere`.
