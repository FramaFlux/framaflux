---
description: Exportă timeline-ul FCP7 XML pentru Adobe Premiere Pro (piesă pe A1 + sunetul clipurilor pe A2, pe mute)
---

Exportă timeline-ul Premiere pentru planul: $ARGUMENTS

Încarcă și respectă `.opencode/skills/framaflux/SKILL.md` (originalele rămân neatinse, nimic media în Git, răspunsuri în română).

- Dacă argumentele conțin o cale către un fișier `*_plan.json`, folosește-o.
- Dacă nu, alege cel mai recent `output/*_plan.json` după data modificării și spune-mi care este.
- Dacă nu există niciun plan, spune-mi că mai întâi trebuie generat planul (`/planifica` sau `/montaj`).

Pași:
1. Rulează `framaflux export-premiere "<plan.json>"` (dacă `framaflux` nu e în PATH, folosește `.venv\Scripts\framaflux.exe`); acceptă `-o <fișier.xml>` dacă l-am cerut.
2. Spune-mi calea XML-ului generat și ce conține: pistă video cu segmentele planului, marcatoare la fiecare tăietură, **A1** = piesa originală, **A2** = sunetul original al fiecărui clip aliniat sub segmentul lui și **pe mute** (dezactivat individual, ca să pot activa doar bucățile dorite fără să opresc imaginea).
3. Reamintește-mi importul: în Premiere Pro, **File → Import (Ctrl+I)** cu XML-ul; pentru a auzi un clip, click dreapta pe bucata audio din A2 → **Enable**.
