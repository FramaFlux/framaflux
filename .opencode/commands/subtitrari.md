---
description: Subtitrări karaoke FramaFlux cu Whisper — pe videoul final întors din Premiere (draft editabil + text corectat aliniat pe voce) sau pe planul de montaj (font, culori, evidențierea cuvântului rostit)
---

Generează subtitrări karaoke FramaFlux: $ARGUMENTS

Încarcă și respectă `.opencode/skills/framaflux/SKILL.md` (originalele rămân neatinse, nimic media în Git, răspunsuri în română).

Din cerere extrage natural, fără să inventezi:
- **fontul** (`--font "Georgia"`; dacă nu am cerut unul, rulează `framaflux fonts` și propune un font din categoria ✓ cu diacritice românești, implicit `Arial`);
- **culoarea de bază** (`--color "#FFFFFF"`) și **culoarea cuvântului rostit** (`--highlight "#FFD24A"`, implicit auriul FramaFlux; acceptă `#RRGGBB` sau `#RGB`);
- **modul de evidențiere** (`--highlight-mode jump` karaoke clasic implicit, `sweep` umplere lină sau `active` doar cuvântul rostit);
- opțional: mărime (`--font-size`), poziție (`--position bottom|middle|top`), majuscule (`--uppercase`), contur/umbră, cuvinte pe rând (`--max-words`), nume final (`--name`);
- modelul Whisper (implicit `medium`, mai precis dar lent pe CPU; `small`/`base` mai rapide — spune-i asta dacă nu a cerut modelul) și limba (implicit `ro`; acceptă `auto`, `en`, `fr`, `de`, `es`, `it`, `pt`, `nl`, `hu`, `el`, `tr`, `uk`, `ru`).

## A. Dacă argumentele trimit la un video (ex. `... final.mp4`, `.mov`, `.mkv`) — fluxul principal „video final”

Context: FramaFlux a randat montajul curat, eu l-am editat în Premiere Pro 2019 și ți-am întors videoul final. Nu atinge videoul sursă și nu cere plan/timeline/muzică.

1. Verifică dacă am atașat textul exact (cale `.txt`/`.md` sau text între ghilimele).
   - **Am atașat textul:** sari direct la pasul 3.
   - **Nu am atașat textul și nu am cerut transcriere directă:** rulează `framaflux transcribe "<video>" --model <model> --language <limbă> -o <bază_draft>` și oprește-te. Dă-mi calea draftului `.txt` (editabil, câte un rând pe caption) și spune-mi clar: corectează-l sau dă-mi textul exact, apoi îl aliniez pe voce și îl ard. Nu inventa textul și nu arde încă.
   - **Am cerut explicit transcriere directă fără text corectat:** rulează direct `framaflux final "<video>"` fără `--text`/`--text-file` și menționează că subtitrările folosesc transcrierea automată.
2. Dacă draftul generat nu mai există sau am cerut doar draftul, folosește `framaflux transcribe`; draftul scrie `<nume>_transcriere.txt/.ass/.srt/.json` (nu modifică sursa).
3. Rulează `framaflux final "<video>" --text-file "<text.txt>"` (sau `--text "<text>"`) cu opțiunile de stil cerute. Fără `--no-render`, scrie `.ass/.srt/.json` și arde subtitrările într-un **MP4 nou**; adaugă `--no-render` dacă am cerut doar fișierele. Pentru un ASS deja generat potrivit pe alt video, poți arde cu `framaflux burn "<video>" "<subtitrari.ass>"`.
4. Convenția de nume (spune-o clar): sursă `colindatori-sc-96BT.mp4` → nume propus `colindatori-sc-96 final` → fișiere derivate `colindatori-sc-96 final_subtitrari.mp4`, `.ass`, `.srt`, `.json`; sursa rămâne neatinsă. Cu `--name "..."` se schimbă doar numele derivat. Dacă textul nu seamănă cu vorbirea, alinierea interpolează cuvintele nepotrivite și emite avertismente — raportează-le onest, fără să pretinzi sincronizare perfectă.

## B. Dacă argumentele trimit la un `*_plan.json` sau nu există video final — fluxul pe plan (compatibil)

- Dacă argumentele conțin o cale către un fișier `*_plan.json`, folosește-o; altfel alege cel mai recent `output/*_plan.json` după data modificării și spune-mi care este. Dacă nu există niciun plan, spune-mi că mai întâi trebuie generat planul (`/planifica` sau `/montaj`) sau că pot lucra direct pe videoul final (`framaflux final`).

Pași:
1. Dacă fontul cerut nu apare cu ✓ în `framaflux fonts` (folosește `.venv\Scripts\framaflux.exe` dacă `framaflux` nu e în PATH), spune-mi clar că nu acoperă toate diacriticele românești și cere confirmarea înainte de `--allow-missing-diacritics`.
2. Rulează `framaflux subtitles "<plan.json>"` cu opțiunile alese (`--font`, `--color`, `--highlight`, `--highlight-mode`, `--source clips|music`, `--uppercase`, `--max-words`, `--model`, `--language`...). Spune-mi că transcrierea poate dura la prima rulare (descarcă modelul o singură dată) și că merge local, pe CPU dacă GPU-ul nu e compatibil.
3. Raportează: fontul și culorile, modul de evidențiere, numărul de captions și cuvinte, câte segmente au vorbire, avertismentele și căile fișierelor `output/<nume>_subtitrari.ass`, `.srt`, `.json`.
4. Dacă nu s-a găsit vorbire în clipuri, spune-o onest și sugerează `--source music` pentru versurile piesei sau verifică dacă filmarea are voce.
5. Oferă pasul următor: `framaflux render "<plan.json>" --subtitles` (sau `/randeaza --subtitrari`) ca să ardă subtitrările în MP4; fără `--subtitles`, randarea rămâne curată.
