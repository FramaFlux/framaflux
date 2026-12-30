<p align="center">
  <img src="assets/banner.svg" alt="FramaFlux — Edit video at the speed of thought!" width="100%" />
</p>

<p align="center">
  <a href="https://framaflux.github.io/framaflux/"><img src="https://img.shields.io/badge/site-framaflux.github.io-D4AF37?style=for-the-badge&labelColor=050505" alt="Site: framaflux.github.io/framaflux" /></a>
  <img src="https://img.shields.io/badge/repo-public-D4AF37?style=for-the-badge&labelColor=050505" alt="Repo public" />
  <img src="https://img.shields.io/badge/license-TBD-D4AF37?style=for-the-badge&labelColor=050505" alt="License: TBD" />
</p>

<h1 align="center">FramaFlux</h1>

<p align="center">
  <strong>Edit video at the speed of thought!</strong><br />
  Local-first AI video editing, orchestrated from chat.
</p>

> **Black is the stage. Gold is the light.**

---

## Ce este FramaFlux

FramaFlux transformă un folder cu clipuri scurte (de la 30–40 până la peste 130)
și o piesă într-un montaj de aproximativ **60 de secunde**, cu tăieturi
sincronizate pe ritmul muzicii. Când folderul are mai multe cadre decât încap
într-un minut, poți cere un număr țintă (de exemplu **60–70 din 132**): planul
alege cele mai potrivite după scorul de interes și le păstrează în ordinea
filmării. Ritmul tăieturilor este ales din muzică (accente, schimbări de notă și
energie), fiecare clip intră pe porțiunea lui cea mai interesantă, iar ordinea
urmează ora reală a filmării. Totul rulează local, originalele rămân neatinse,
iar rezultatul poate fi predat mai departe în Premiere Pro.

- **Local-first** — fără upload, fără cloud în MVP, fără chei API.
- **Determinist** — planul de montaj este un JSON editabil; același input produce
  același rezultat.
- **Ritmat de muzică** — fiecare tăietură cade pe o bătaie; intervalele (2–8
  bătăi) sunt alese după accent, schimbările muzicale și energie, nu după o
  grilă fixă. Modul fix (`--cut-mode fixed --every N`) rămâne disponibil.
- **Cadre alese** — fiecare clip este analizat, iar planul folosește fereastra
  cea mai interesantă, ferită de începutul și finalul clipului.
- **O filmare sau mai multe** — folderul poate avea un singur video filmat
  cap-coadă sau 2–10 filmări: planul ia bucăți diferite, cât mai puțin
  suprapuse, din fiecare, pe ritmul piesei. Nu trebuie să tai tu clipurile.
- **Alegi tu clipurile** — implicit planul alege cele mai potrivite, dar poți da
  exact lista și ordinea: în Studio (bifezi clipurile din folder și le ordonezi
  cu ↑/↓) sau din CLI (`--clip-order "clip3.mp4,clip1.mp4"`). Restul clipurilor
  nu intră în montaj.
- **Și de pe telefon** — pornești `framaflux studio --host 0.0.0.0` pe calculator
  și deschizi adresa din rețeaua locală pe telefon (aceeași rețea Wi-Fi); încărcarea
  clipurilor și piesei merge din browserul mobil, iar interfața e responsive.
  De departe: Tailscale sau un server propriu (`Dockerfile` +
  `docker-compose.yml` incluse) - vezi [docs/DEPLOY.md](docs/DEPLOY.md).
- **Selecție dintr-un folder mare** — câmpul **Clipuri folosite** din Studio (sau
  `framaflux plan --clips 65`, respectiv `target_clips` în config) păstrează din
  132 de cadre doar cele mai potrivite 60–70, în ordinea filmării; restul sunt
  ignorate, fără să fie șterse sau modificate. `0` = automat (toate clipurile,
  ca înainte).
- **Ordine cronologică** — clipurile sunt așezate după ora filmării din
  metadate (fallback: ordinea din folder), ca să reflecte povestea reală.
- **Stil din video-uri model, învățat permanent** — pui un video nou în
  `media/model/` (sau dai folderul cu `framaflux style <folder>`) și FramaFlux
  măsoară ritmul tăieturilor, lungimea cadrelor, mișcarea, flash-urile, paleta,
  tempo-ul și formatul. Aprenderea se face automat la următorul plan și se
  acumulează în **`style/profile.json` din proiect**: nu se rescrie, nu se uită,
  iar video-ul model poate fi șters după aceea. Stilul învățat se aplică automat
  la plan (oprește cu `--no-style`). Dacă lângă video-ul model există un `.ass`,
  se învață și stilul subtitrării (font, mărime, culori, poziție, mod karaoke).
  Pentru că biblioteca stă în proiect, același stil te așteaptă și pe alt
  calculator sau pe server. Măsurabil și editabil, nu o cutie neagră.
- **Vertical implicit** — randarea implicită este 9:16 (1080×1920), pentru
  Reels/TikTok/Shorts; `--width 1920 --height 1080` revine la orizontal.
- **Subtitrări karaoke** — Whisper transcrie local vorbirea, cu timp pe fiecare
  cuvânt (implicit `medium`, fallback CPU dacă GPU-ul nu merge). Alegi fontul
  (catalogul verifică diacriticele românești `ă â î ș ț`), culoarea de bază și
  culoarea cuvântului rostit; cuvântul se colorează exact când este pronunțat
  (karaoke clasic, umplere lină sau doar cuvântul activ). Poziția pe verticală
  e continuă (slider 0–100%, între sus, mijloc și jos), pe lângă preseturi.
  Subtitrările se pot descărca `.ass`/`.srt` sau se ard direct în MP4. În Studio
  subtitrările sunt doar în fluxul **Adaugă Subtitrare**; Slideshow și Montaj
  nu afișează opțiuni de subtitrare.
- **Montaj dintr-o filmare** — pornești de la un singur video lung (predică,
  discurs, vlog) și FramaFlux taie automat pauzele (`pauses`) sau alege
  momentele cele mai interesante (`highlights`), cu strategia `auto` implicită:
  taie pauzele când filmarea are vorbire și liniște relevantă, altfel păstrează
  cele mai bune momente. Nu are nevoie de piesă sau pistă audio; sunetul
  original este păstrat (sau, dacă filmarea e mută, iese un montaj fără audio).
  `framaflux montage <video> --mode auto|pauses|highlights --duration 60 --render`
  sau fluxul **Montaj** din Studio. Fără subtitrări, efecte sau export Premiere.
- **Adaugă Subtitrare (video final după Premiere)** — FramaFlux randează montajul curat; tu îl editezi
  în Premiere Pro 2019 și întorci videoul final. FramaFlux poate genera întâi un
  draft `.txt` editabil, tu îl corectezi (sau lipești textul exact), iar
  programul aliniază cuvintele pe voce și arde subtitrările într-un MP4 **nou**
  (`<nume> final_subtitrari.mp4`), fără să atingă videoul sursă. Pașii sunt
  opționali și pot fi săriți direct. Înainte de descărcare vezi MP4-ul direct în
  player, textul și timpii fiecărui rând pot fi corectați manual în Studio
  (MP4-ul vechi e marcat învechit și ascuns până îl rearzi), iar subtitrarea
  actuală se vede pe cadre fără să arzi tot MP4-ul. Dacă schimbi fontul sau
  culorile după generare, arderea e blocată până regenerezi subtitrarea **sau**
  apeși „Aplică stilul pe subtitrarea salvată" (rescrie ASS-ul cu stilul nou,
  păstrând textul și timpii corectați). Un punct, semn de exclamare sau
  întrebare închide captionul curent: următorul cuvânt (probabil alt vorbitor)
  începe un alineat nou. Pe subtitrările deja generate, butonul „Reîmparte pe
  propoziții" aplică regula păstrând timpii pe cuvinte. Din subtitrările finale poți descărca și un **XML pentru
  Premiere** (videoul pe V1, sunetul pe A1, un marker pe fiecare subtitrare)
  sau un **Pachet Premiere (ZIP)** cu XML-ul, captions editabile (ASS/SRT/JSON),
  MP4-ul final și instrucțiuni — tot ce trebuie ca să continui în Premiere pe
  alt calculator. Pentru subtitrarea pe un **strat separat (V2)** poți descărca
  un MOV transparent ProRes 4444 și XML-ul care o montează pe a doua pistă
  video, peste film, cu sunetul pe A1. La fel și pentru un plan pe ritm: prin
  API-ul proiectului (`overlay.mov`, `premiere-overlay.xml`) descarci stratul
  MOV și XML-ul V2, ca subtitrarea să apară în Premiere exact ca în video-ul
  ars (în Studio, cardul de subtitrări nu mai apare la Slideshow; folosește
  fluxul **Adaugă Subtitrare** pentru subtitrări).
- **Efecte și titluri** — flash, zoom punch-in și titlu animat, puse pe bătaie și
  randate cu HyperFrames (HTML → MP4); proiectul HyperFrames generat rămâne
  editabil. `framaflux effects <plan.json>`, `framaflux render <plan.json> --effects`
  sau din Studio, în fluxul **Slideshow**, înainte de randare.
- **Tranziții în trend (opțional, la cerere)** — 8 stiluri locale, fără active
  plătite, integrate în același proiect HyperFrames: `whip` (pan rapid),
  `zoomblur` (zoom blur), `glitch` (distorsiune digitală), `lightleak`
  (lumină caldă), `spin` (rotire), `shake` (cutremur), `blur` (estompare) și
  `slide` (glisare verticală). Sunt **dezactivate implicit**; se aplică pe
  tăieturile dintre clipuri sau pe bătaie doar când le ceri
  (`--transitions` în CLI, bifa „Tranziții între clipuri” în Studio).
- **Controlat din chat** — skill OpenCode + 7 comenzi (`/montaj`, `/planifica`,
  `/randeaza`, `/subtitrari`, `/efecte`, `/premiere`, `/verifica`): planul și
  raportul lui Markdown sunt arătate înainte de randare.
- **Gata de cloud** — modul `cloud` al Studio are conturi cu sesiuni, date
  separate pe fiecare cont (proiecte, upload-uri, cache Whisper) și o coadă de
  randare persistentă, un job odată; local rămâne fără autentificare.
- **Predare profesională** — export FCP7 XML pentru Premiere Pro 2019.

---

## Status

| Etapă | Ce livrăm | Status |
|---|---|---|
| **E0** | Repo, schelet Python, `doctor`, identitate vizuală | ✅ Finalizat |
| **E1** | `scan`, `beats`, `plan`, `render`, `verify` — montaj pe ritm | ✅ Finalizat · real „Colindători SC 96”: 61,27 s, 1920×1080, 30 fps, -13,9 LUFS, 39/39 tăieturi pe ritm, 9/9 verificări |
| **E1.5** | **FramaFlux Studio** — interfață web locală + API REST | ✅ Funcțională în browser · `framaflux studio` · meniu sus cu **Slideshow**, **Montaj**, **Adaugă Subtitrare** |
| **Montaj** | `framaflux montage` — montaj dintr-o filmare lungă, fără muzică | ✅ Finalizat · taie pauzele sau alege momentele bune, păstrează sunetul original, randare + verificare; probat pe filmări sintetice (`lung.mp4`, `tacere.mp4`) |
| **E2** | Export timeline Premiere (FCP7 XML) | ✅ Finalizat · import confirmat în Premiere Pro 2019 · piesa pe A1 + sunetul original al fiecărui clip pe A2 (pe mute, activabil individual) |
| **E3** | Comenzi din chat + raport de plan | ✅ Finalizat · skill OpenCode + 7 comenzi (`/montaj`, `/planifica`, `/randeaza`, `/subtitrari`, `/efecte`, `/premiere`, `/verifica`) + raport Markdown (`framaflux report`, buton Studio „Raport plan”) |
| **E4** | Subtitrări karaoke cu Whisper | ✅ Finalizat · transcriere locală cu timp pe cuvânt (`faster-whisper`, implicit `medium`, fallback CPU), transcriitor standalone (`framaflux transcribe`), catalog de fonturi cu verificarea diacriticelor românești (`framaflux fonts`), ASS/SRT/JSON, 3 moduri de evidențiere (`jump`, `sweep`, `active`), flux „Adaugă Subtitrare” cu text corectat aliniat pe voce + MP4 nou (`framaflux final`, `framaflux burn`), burn-in în randarea pe plan (CLI) și în fluxul Adaugă Subtitrare din Studio |
| **E5** | Efecte și titluri cu HyperFrames | ✅ Finalizat · flash, zoom punch-in și titlu pe bătaie, compoziție HyperFrames editabilă (`framaflux effects`, `render --effects`, card Studio) · 8 tranziții în trend opționale, la cerere (`--transitions`) |
| **E6** | Cloud `framaflux.ro` (conturi, upload, coadă de randare) | ✅ Implementat local · conturi + sesiuni (scrypt, token-uri hash-uite), izolare pe cont, coadă de randare persistentă în modul `cloud`; publicarea pe domeniu rămâne de făcut |

**Verificat local:** 187 de teste trec, inclusiv pipeline complet folder → MP4 → verificare
pe clipuri sintetice (H.264, 48 kHz AAC, -14 LUFS, tăieturi 100% pe bătaie),
alegerea automată a ritmului după muzică, selecția celor mai potrivite clipuri
într-un folder mare (păstrate în ordinea filmării), selecția cadrelor interesante, ordinea
cronologică după metadate, exportul FCP7 XML pentru Premiere, raportul Markdown
al planului, subtitrările karaoke cu diacritice (ASS/SRT, validarea fonturilor,
alinierea textului corectat pe vorbire, burn-in real cu libass) și fluxul complet
din Studio (plan → randare → verificare din browser, plus fluxul „Adaugă
Subtitrare” cu upload/local, draft, text corectat, subtitrări și ardere),
precum și montajul dintr-o filmare lungă (tăiere de pauze, momente bune,
randare și verificare din CLI și din meniul sus al Studio).
**Demo real:** proiectul „Colindători SC 96” randat și verificat automat din Studio —
9/9 verificări trecute, MP4 de 61,27 s descărcabil din interfață. Subtitrările
Whisper pe materialul real au găsit puțină vorbire (2 captions în 2 din 40 de
segmente, cu font Georgia și cuvintele evidențiate auriu); restul filmării este
majoritar fără voce, deci merită folosit și `--source music` pentru versuri.
Randarea reală cu subtitrări arse (`framaflux render ... --subtitles`) a produs
`output/colindatori-sc-96_61s_subtitrari.mp4` (61,27 s, 1920×1080, 30 fps,
-13,9 LUFS) cu 9/9 verificări trecute și cuvintele colorate corect în cadre.
Fluxul „video final” a fost probat real cap-coadă pe un clip scurt sintetic cu
voce (transcriere draft cu `small`, text corectat aliniat 9/9 cuvinte, randare
`colindatori-sc-96 final_subtitrari.mp4` cu 640×360, sursa rămasă identică
bit-cu-bit); videoul real `colindatori-sc-96 final` nu era disponibil local la
implementare, deci pe el trebuie rulat direct în Studio sau CLI.
Efectele E5 au fost rulate real end-to-end: proiect HyperFrames generat dintr-un
plan, randat cu `hyperframes render`, sunetul randării de bază remuxat și
MP4-ul verificat (9/9 verificări, -14.0 LUFS).

**Site public:** <https://framaflux.github.io/framaflux/> · **Repo:** public din 20 dec 2026.

---

## FramaFlux Studio (interfață web locală)

```powershell
framaflux studio                # local, fără autentificare
framaflux studio --mode cloud   # conturi + coadă de randare (ca la framaflux.ro)
```

Se deschide în browser la `http://127.0.0.1:8765/` o interfață black & gold, cu
**trei fluxuri în meniul de sus**:

- **Slideshow** — mai multe clipuri + piesă, fără subtitrări: **Surse** (folder
  local sau încărcare; opțional alegi manual clipurile și ordinea, altfel
  FramaFlux alege automat cele mai potrivite N clipuri în ordinea filmării) →
  **Plan** (tabelul tăieturilor alese după muzică, raport Markdown, export
  Premiere XML, cardul **Efecte pe bătaie** cu HyperFrames) → **Randare**
  (progres, player video, descărcare MP4, verificările automate).
- **Montaj** — o singură filmare lungă, fără muzică și fără subtitrări: **Surse**
  (cale locală sau upload) → **Plan** (strategia auto / taie pauzele /
  momentele bune, durata țintă, lungimea segmentului, pragul de liniște,
  tabelul segmentelor și raportul Markdown) → **Randare** (păstrează sunetul
  original sau iese fără audio dacă filmarea e mută, apoi verificare automată).
  Nu are carduri de subtitrări, efecte sau export Premiere.
- **Adaugă Subtitrare** — singurul flux cu subtitrări, pentru videoul întors din
  Premiere: **Video final** (cale locală sau upload; numele propus, ex.
  `colindatori-sc-96 final`) → **Text & voce** (generează local un draft `.txt`
  editabil cu Whisper; îl corectezi sau încarci/lipești textul exact) → **Stil &
  randare** (font verificat pentru diacritice, culori, previzualizare karaoke,
  descărcare `.ass/.srt/.json` și ardere într-un MP4 nou
  `<nume>_subtitrari.mp4`). Pașii 2 și 3 sunt opționali: poți sări direct la
  lipirea textului; sursa nu este niciodată modificată.

Proiectele **Slideshow** și **Montaj** apar amândouă în **Recente** (cu eticheta
`montaj` la cele de montaj) și se redeschid în fluxul lor; cele **Adaugă
Subtitrare** au lista lor separată.

Totul rulează pe calculatorul tău; clipurile nu pleacă nicăieri în modul local.
Setările alese în formulare rămân salvate la refresh (localStorage), iar proiectele
generate pot fi șterse din lista **Recente** (rămân doar cele bune) sau fixate
sus cu ★, ca proiectul reușit să fie mereu primul. Stilul de
subtitrare ales (font, culori, majuscule, poziție) poate fi salvat ca implicit
pentru proiect („Salvează ca stil implicit"), iar planul arată explicit ce model
de stil a folosit.
În pasul **Surse**, lipește folderul cu clipuri; câmpul **Piesa audio** poate
rămâne gol (se folosește singura piesă audio din folder) sau poți scrie doar
numele fișierului. La **Reglajele tale**, câmpul **Video model pentru stil** (opțional) indică un
video sau un folder din care proiectul învață stilul înainte de plan (o singură
dată per video; stilul rămâne în `style/profile.json`). Câmpul **Clipuri folosite** (0 =
automat) limitează montajul la cele mai potrivite N cadre — de exemplu `65`
dintr-un folder cu 132 — păstrate în ordinea filmării; același câmp apare și în
cardul **Regenerează planul**, ca să încerci rapid alt număr fără reîncărcare.

🌐 **Site public:** <https://framaflux.github.io/framaflux/> (GitHub Pages, din `docs/`)
· 💻 **Cod:** <https://github.com/FramaFlux/framaflux> (public)
· 🚀 **Cloud:** `framaflux.ro` (modul `cloud` e implementat local; domeniul urmează)

Interfața este separată complet de motor printr-un API REST (`/api/health`,
`/api/projects`, `/api/uploads`, `/api/projects/{id}/render`,
`/api/projects/{id}/effects`...). Astăzi rulează
local, în browserul tău; aceeași interfață și același API pot fi găzduite
ulterior pe `framaflux.ro` cu modul `cloud` (doar upload, fără acces la foldere
de pe server) — fără rescriere. Decizia și pașii sunt în `docs/DECISIONS.md`
(D016–D031).

**Modul cloud** (`framaflux studio --mode cloud`) adaugă peste modul local:

- **Conturi și sesiuni** — înregistrare/autentificare din interfață
  (`/api/auth/register|login|me|logout`), parole hash-uite cu scrypt și
  token-uri de sesiune păstrate doar hash-uite (30 de zile, revocate la logout).
- **Izolare pe cont** — fiecare cont are propriul folder de date
  (`studio_data/cloud/users/<id>/data/` cu proiecte, upload-uri și cache-ul
  Whisper); un cont nu vede proiectele sau fișierele altui cont.
- **Coadă de randare** — randările intră într-o coadă FIFO persistentă
  (`/api/queue`, poziție afișată în interfață), rulată de un worker; numărul de
  randări simultane se setează cu `FRAMAFLUX_CLOUD_RENDER_SLOTS` (implicit 1).
  O repornire marchează clar job-urile întrerupte, nu le lasă blocate.
- Căile locale sunt refuzate; totul trece prin upload.
- Linkurile de media/descărcare poartă token-ul în query string (doar cererile
  de citire), fiindcă playerul și linkurile `<a download>` nu pot trimite
  header-e; restul API-ului folosește `Authorization: Bearer`.

Publicarea pe domeniu mai are nevoie de găzduire, HTTPS și un proces de
deploy — restul (conturi, izolare, coadă, interfață) este gata.

| Plan pe bătaie | Randare + verificare |
|---|---|
| ![FramaFlux Studio — plan](docs/screenshots/studio-plan.jpg) | ![FramaFlux Studio — randare](docs/screenshots/studio-render.jpg) |

> Capturile sunt din fluxul real, pe material sintetic de test (fără media reală în repo).

---

## Cum funcționează

```text
clipuri + muzică
      │
      ▼
   scan (ffprobe) ──▶ beats (librosa) ──▶ plan (JSON) ──▶ raport Markdown ──▶ aprobare
                                                                               │
                                                                               ▼
                                                                 render (FFmpeg) ──▶ MP4 + verify
                                                            │
                                                            ▼
                                              export XML (Premiere, FCP7/xmeml)
```

1. **Scan** — metadata fiecărui clip (durată, rezoluție, fps, rotație, audio,
   ora filmării din metadate) și un scor de interes pentru fiecare moment.
2. **Beats** — BPM, grid de bătaie, energie, accente și schimbări muzicale pe
   fiecare bătaie.
3. **Plan** — ce clip, ce porțiune și la ce bătaie se taie; tăieturile sunt
   alese automat după muzică (intervale variate 2–8 bătăi), ferestrele din
   clipuri evită începutul/finalul, iar ordinea este cronologică după ora
   filmării. Dacă setezi **Clipuri folosite** (ex. 65 din 132), planul
   clasează clipurile după interesul celei mai bune ferestre, le păstrează pe
   cele mai potrivite (în ordinea filmării) și construiește exact atâtea
   segmente câte clipuri ai cerut, dacă ritmul piesei permite. Plan JSON
   editabil, cu tăieturi pe grid-ul de cadre și diagnosticul selecției
   (`clips.selected`, `selected_count`, `target_clips`).
4. **Raport** — `framaflux report` scrie `output/<nume>_raport.md`: rezumatul
   planului, tabelul tuturor tăieturilor (clip, in→out, durată, timeline,
   bătaie, motiv, saliență), histograma ritmului, ordinea clipurilor,
   avertismente și comenzile următoare. De citit înainte de randare.
5. **Subtitrări** — `framaflux transcribe` poate transcrie local orice video sau
   audio și scrie un draft `.txt` editabil + `.ass/.srt/.json` (util ca unealtă
   separată). Pe montajul vechi, `framaflux subtitles <plan.json>` decodează
   audio-ul cu FFmpeg, transcrie cu faster-whisper (timp pe fiecare cuvânt,
   filtru VAD, cache pe fișier), grupează cuvintele în captions și scrie
   `output/<nume>_subtitrari.ass` karaoke, `.srt` și `.json`. Pe **videoul final**
   întors din Premiere, `framaflux final <video> --text "<text corectat>"` (sau
   `--text-file fisier.txt`) aliniază exact cuvintele textului pe vorbirea
   detectată, păstrează diacriticele/corecturile tale și scrie
   `<nume> final_subtitrari.ass/.srt/.json`; cu randare (implicit) produce
   `<nume> final_subtitrari.mp4`, lăsând sursa neatinsă. Burn-in-ul folosește
   libass în aceeași trecere FFmpeg.
6. **Render** — tăiere, scalare/crop 16:9, concatenare, loudnorm în două trepte, fade-out, -14 LUFS; cu `--subtitles`, filtrează imaginea cu ASS-ul karaoke înainte de encodare. Pe videoul final, `framaflux burn <video> <subtitrari.ass>` arde orice ASS într-un MP4 nou. Cu `--effects`, după randarea de bază se aplică efectele HyperFrames (flash, zoom, titlu și, dacă e cerut în plan, tranzițiile) pe bătaie, păstrând sunetul randării.
7. **Verify** — ffprobe + măsurare EBU R128: durată, rezoluție, fps, audio, volum, tăieturi pe bătaie. Pentru videoul final, sursa nu se modifică, iar numele de ieșire derivă din numele final.
8. **Export** — opțional, timeline FCP7 XML (xmeml) pentru Premiere Pro 2019:
   o pistă video cu cele 40 de segmente pe grid-ul de cadre al planului,
   piesa originală pe pista audio A1, sunetul original al fiecărui segment pe
   pista audio A2 **pe mute** (poți activa doar clipurile dorite, ex. o urare)
   și marcatoare la fiecare tăietură cu motivul ei. Nu are nevoie de randare;
   se poate face direct din plan.

---

## Quick start

```bash
git clone https://github.com/FramaFlux/framaflux.git
cd framaflux
python -m venv .venv
```

**Windows (PowerShell):**

```powershell
.venv\Scripts\Activate.ps1
pip install -e ".[dev,beats,studio,subtitles]"
framaflux doctor
```

**macOS / Linux:**

```bash
source .venv/bin/activate
pip install -e ".[dev,beats,studio,subtitles]"
framaflux doctor
```

`doctor` verifică Python, FFmpeg, ffprobe, libx264, Git, Node.js, HyperFrames,
GPU și pachetele opționale. Tot ce este marcat cu `✗` trebuie rezolvat înainte de
primul montaj. HyperFrames (efecte, E5) este un CLI Node: dacă nu e instalat
global, `framaflux effects` îl rulează prin `npx --yes hyperframes@0.10.59`
(prima rulare îl descarcă). `librosa` este necesar pentru `plan` și `render`; extra-ul
`studio` instalează FastAPI + Uvicorn pentru interfața web; extra-ul `subtitles`
instalează `faster-whisper`, `fonttools` și `numpy` pentru transcriere și
verificarea diacriticelor. Primul `transcribe`/`final`/`subtitles` descarcă
modelul Whisper ales (implicit `medium`, o singură dată, în cache-ul Hugging
Face). Pe CPU, `small` sau `base` sunt mai rapide; `medium` este mai precis dar
lent, deci poate fi schimbat din interfață sau cu `--model`.

---

## Comenzi

```powershell
# 0. Interfața web locală (recomandat pentru prima folosire)
framaflux studio

# 0b. Sau tot lanțul dintr-o comandă: plan → raport → randare → verificare
framaflux auto "C:\cale\catre\clipuri" --music "C:\cale\catre\piesa.mp3"
#    --effects  aplică efectele HyperFrames din plan (stilul învățat)
#    --subtitles generează și arde subtitrările karaoke
#    -o output\custom.mp4, --plan-out output\plan.json, --no-report, --no-verify

# 1. Verifică mediul
framaflux doctor

# 2. Inspectează clipurile și piesa (opțional, pentru diagnostic)
framaflux scan "C:\cale\catre\clipuri" -o output/scan.json
framaflux beats "C:\cale\catre\piesa.mp3" -o output/beats.json

# 2a. Stil din video-uri model (ritm, cadre, mișcare, culori, tempo)
#     pune video-urile în media/model/ și planul le învață singur la rulare;
#     sau învață-le explicit:
framaflux style "C:\cale\catre\reels" -o output\stil.json
framaflux style "C:\cale\catre\reels" --learn   # acumulează în style/profile.json
framaflux style --show                          # ce s-a învățat până acum
framaflux plan "C:\cale\catre\clipuri" --music "C:\cale\catre\piesa.mp3"
#    stilul învățat se aplică automat; --no-style îl oprește, --style auto îl cere explicit
#    sau aplică un singur profil extras:
framaflux plan "C:\cale\catre\clipuri" --music "C:\cale\catre\piesa.mp3" --style output\stil.json

# 2b. Fonturi disponibile pentru subtitrări (✓ = acoperă ă â î ș ț și majusculele)
framaflux fonts
framaflux fonts --search Georgia --all

# 3. Construiește planul pe ritm (scan + analiză + EDL JSON)
framaflux plan "C:\cale\catre\clipuri" --music "C:\cale\catre\piesa.mp3"
#    folder mare? păstrează doar cele mai potrivite 65 din 130 de cadre, în ordinea filmării:
framaflux plan "C:\cale\catre\clipuri" --music "C:\cale\catre\piesa.mp3" --target 60 --clips 65

# 3b. Raportul planului în Markdown (de citit înainte de randare)
framaflux report output/montaj_plan.json

# 3c. Subtitrări karaoke (ASS + SRT + JSON); alege fontul și culorile
framaflux subtitles output/montaj_plan.json --font "Georgia" --color "#FFFFFF" --highlight "#FFD24A" --highlight-mode jump
#    opțional: --source music (versurile piesei) · --highlight-mode sweep|active
#    · --uppercase · --font-size 62 · --position bottom · --model small

# 3d. Montaj dintr-o filmare lungă (fără muzică): taie pauzele sau alege momentele bune
framaflux montage "C:\cale\catre\filmare.mp4" --mode auto --duration 60 --segment 4
#    --mode pauses | highlights · --min-silence 0.35 --silence-db -35
#    --format 9x16-1080 | 16x9-1080 | 16x9-720 · --fps 30 --fade-out 1.5
#    adaugă --render pentru MP4 + verificare automată

# 4. Randază planul; verificarea pornește automat. Cu --subtitles se arde ASS-ul generat
#    (--subtitles e disponibil doar aici, în CLI; în Studio doar la Adaugă Subtitrare)
framaflux render output/montaj_plan.json --subtitles

# 5. Re-verifică oricând un MP4
framaflux verify output/montaj_60s.mp4 --plan output/montaj_plan.json

# 6. Exportă timeline-ul pentru Adobe Premiere Pro 2019 (FCP7 XML)
framaflux export-premiere output/montaj_plan.json

# 6b. Efecte și titluri pe bătaie cu HyperFrames (flash, zoom, titlu)
framaflux effects output/montaj_plan.json
#    --no-flash / --no-zoom / --no-title · --text "Crăciun fericit" · --flash-every 4
#    --zoom-scale 1.1 · --flash-on cuts|accents · --quality draft|looks|delivery
#    doar proiectul HyperFrames, fără randare: --no-render
#    sau direct la randare: framaflux render output/montaj_plan.json --effects

# 6c. Tranziții în trend între clipuri (opțional, dezactivate implicit)
framaflux effects output/montaj_plan.json --transitions
#    --transition-style auto|whip|zoomblur|glitch|lightleak|spin|shake|blur|slide
#    --transition-at cuts|beats|both · --transition-duration 0.45
#    --transition-intensity 1.0 · --transition-every 4 (bătăi) · --transition-max 0
#    --transition-seed 0 (ordinea stilurilor la auto) · --no-flash --no-zoom --no-title
#    doar tranziții: framaflux render output/montaj_plan.json --effects (cu
#    "transitions": {"enabled": true} în plan sau în setările proiectului Studio)

# 7. Videoul final întors din Premiere: draft local editabil (opțional)
framaflux transcribe "colindatori-sc-96 final.mp4" -o output/colindatori-sc-96-draft
#    corectează output/colindatori-sc-96-draft.txt într-un editor sau lipește textul exact

# 8. Aliniază textul corectat pe voce și arde într-un MP4 nou (sursa rămâne neatinsă)
framaflux final "colindatori-sc-96 final.mp4" \
  --text-file output/colindatori-sc-96-draft.txt \
  --name "colindatori-sc-96 final" \
  --font "Georgia" --color "#FFFFFF" --highlight "#FFD24A" --highlight-mode jump
#    fără --text/--text-file => transcriere directă; --no-render => doar .ass/.srt/.json
#    ieșire: colindatori-sc-96 final_subtitrari.mp4/.ass/.srt/.json
#    arde un ASS existent: framaflux burn "video.mp4" "subtitrari.ass"
```

`framaflux transcribe` scrie `<nume>_transcriere.txt` (draft editabil, câte un
rând pe caption), `.ass`, `.srt` și `.json`, cu cache în `output/.whisper/` și
fallback automat pe CPU. `framaflux final` are convenția de nume:
`colindatori-sc-96BT.mp4` → nume propus `colindatori-sc-96 final` → fișiere
derivate `colindatori-sc-96 final_subtitrari.mp4/.ass/.srt/.json`; sursa nu este
niciodată suprascrisă (nici când `--name` seamănă cu numele sursei). Textul
corectat păstrează diacriticele și punctuația ta; cuvintele care nu se potrivesc
exact cu vorbirea recunoscută sunt interpolate între ancore, iar avertismentele
apar în ieșire și în `.json`.

`framaflux subtitles` (fluxul pe plan) scrie `output/<nume>_subtitrari.ass` (stilurile și
karaoke-ul cuvintelor), `.srt` și `.json` (stilul, statistica și cuvintele cu
timpii lor). Transcrierea folosește `faster-whisper` (extra `subtitles`), cu
cache în `output/.whisper/`; dacă GPU-ul nu are un runtime CUDA compatibil,
rulează automat pe CPU. `framaflux render --subtitles` fără nume de fișier
folosește ASS-ul implicit al planului; `--subtitles cale.ass` acceptă orice ASS.
Fără `--subtitles`, randarea rămâne curată, fără text ars.

Opțiuni utile la `plan`:

| Opțiune | Implicit | Rol |
|---|---|---|
| `--target 60` | 60 s | Durata țintă |
| `--clips 65` | 0 (automat) | Numărul de clipuri folosite; alege cele mai potrivite după interes, păstrate în ordine. Ex. 60–70 din 132 |
| `--cut-mode music` | `music` | Ritm automat după muzică (accente, schimbări, energie) |
| `--cut-mode fixed --every 2` | 2 bătăi | Ritm fix, la fiecare N bătăi (alternativă) |
| `--order chronological` | `chronological` | Ordine după ora filmării din metadate; fallback `folder` |
| `--clip-order "b.mp4,a.mp4"` | — | Ordinea exactă aleasă de tine; ignoră selecția automată |
| `--fade-out 1.5` | 1.5 s | Fade-out pentru soundtrack |
| `--lufs -14` | -14 LUFS | Ținta de volum |
| `--width 1080 --height 1920 --fps 30` | 1080×1920 (9:16), 30 fps | Formatul de ieșire; pentru orizontal: `--width 1920 --height 1080` |
| `--name "Nume"` | numele folderului | Numele proiectului și prefixul fișierelor |
| `--out output/plan.json` | `output/<nume>_plan.json` | Unde se salvează planul JSON |
| `--config fisier.json` | — | Suprascrie default-urile din `config.example.json` |
| `--model cale` | — | Video sau folder model: îl învață o singură dată (stil, culori, efecte) înainte de plan |
| `--style stil.json` | — | Aplică profilul de stil extras din Reels (format, ritm, efecte); `--style auto` folosește stilul învățat din bibliotecă |

Randarea scrie în `output/` (ignorat de Git) atât MP4-ul, cât și raportul
`*.verify.json`. Originalele nu sunt modificate niciodată.

> **Notă:** în modul implicit `music`, planul alege tăieturile cu cel mai mult
> sens muzical (accente, schimbări de notă/ritm, energie) și păstrează fiecare
> segment între 0,5 și 5 s; ritmul rezultat este variat, nu o grilă fixă. Dacă
> numărul de segmente depășește numărul de clipuri, planul reia clipurile din
> porțiuni interesante încă nefolosite. Cu `--clips N`, planul folosește fiecare
> clip ales o singură dată (dacă ritmul permite N segmente); cadrele prea scurte
> pentru segmentul minim sunt sărite cu avertisment, iar clipurile fără analiză
> de interes completează selecția la final, în ordine. Pentru ritm uniform,
> folosește `--cut-mode fixed --every 4` (sau doar `--every 4`).

---

## Control din chat

Skill-ul local se află în `.opencode/skills/framaflux/SKILL.md`, iar comenzile
în `.opencode/commands/` — disponibile doar în acest proiect. Șase comenzi:

| Comandă | Ce face |
|---|---|
| `/montaj <folder> [piesă] [durată] [ritm] [ordine]` | Flux complet: plan → raport → cere aprobarea → randare + verificare |
| `/planifica <folder> [piesă] [opțiuni]` | Doar planul + raportul Markdown, fără randare |
| `/randeaza [plan.json]` | Randează un plan aprobat și arată verificarea (adaugă `--subtitrari` pentru text ars) |
| `/subtitrari [plan.json \| video.mp4] [font] [culori] [mod] [text]` | Pe un plan: subtitrări karaoke (ASS/SRT) din vorbirea clipurilor sau a piesei. Pe un video final: draft local + text corectat aliniat pe voce + MP4 nou cu subtitrări arse |
| `/efecte [plan.json] [opțiuni]` | Efecte și titluri pe bătaie cu HyperFrames (flash, zoom, titlu) plus tranziții în trend opționale, la cerere (`--transitions`); arată proiectul generat și randează opțional |
| `/premiere [plan.json]` | Generează timeline-ul FCP7 XML (A1 piesa, A2 sunetul clipurilor pe mute) |
| `/verifica [video.mp4] [plan.json]` | Verifică un MP4 randat |

Exemple de cereri naturale:

> „Fă montajul din folderul `media/demo` cu piesa `media/track.mp3`, tăieturi din
> 2 în 2 bătăi, 60 de secunde.”

> „Arată-mi planul și raportul înainte să randezi.”

> „Exportă timeline-ul pentru Premiere.”

> „Am terminat montajul în Premiere, ți-am pus videoul final în folder. Fă-mi
> subtitrările cu font Georgia, textul e în `text corectat.txt`.”

> „Am 132 de cadre trase în folder; fă-mi montajul de un minut doar cu cele
> mai potrivite 65, în ordinea filmării.”

> „Transcrie-mi local videoul acesta și dă-mi draftul .txt să-l corectez.”

Raportul planului se poate descărca și din Studio (butonul **„Raport plan”**,
`GET /api/projects/{id}/report.md`) sau direct: `framaflux report <plan.json>`.

---

## Structura proiectului

```text
framaflux/
├─ src/framaflux/          # CLI, doctor, brand, pipeline (scan/beats/plan/render/verify)
│  ├─ cuts.py              # selecția tăieturilor după muzică (programare dinamică)
│  ├─ highlights.py        # analiza cadrelor interesante din fiecare clip
│  ├─ montage.py           # montaj dintr-o filmare: detectare pauze, momente bune, plan
│  ├─ report.py            # raportul Markdown al planului (înainte de randare)
│  ├─ fonts.py             # catalog de fonturi + verificarea diacriticelor românești
│  ├─ transcribe.py        # faster-whisper local, timp pe cuvânt, cache, fallback CPU
│  ├─ subtitles.py         # stiluri, captions, ASS karaoke / SRT / JSON, transcriere
│  ├─ final.py             # video final: draft, alinierea textului corectat pe voce, nume derivate
│  ├─ premiere.py          # export timeline FCP7 XML (xmeml) pentru Premiere Pro
│  ├─ effects.py           # efecte și titluri pe bătaie: compoziție HyperFrames + randare
│  ├─ cloud.py             # modul cloud: conturi, sesiuni, coadă de randare
│  ├─ style.py             # profil de stil din Reels (tăieturi, mișcare, culori, tempo)
│  ├─ hf_assets/           # GSAP local pentru compozițiile HyperFrames (fără rețea)
│  └─ studio/              # FramaFlux Studio: FastAPI + static/ (HTML, CSS, JS)
├─ .opencode/skills/       # skill-uri locale proiectului
├─ .opencode/commands/     # comenzile din chat (/montaj, /planifica, /randeaza, /subtitrari, /efecte, /premiere, /verifica)
├─ assets/                 # banner și identitate vizuală
├─ deploy/                 # Caddyfile pentru HTTPS pe server
├─ Dockerfile              # imaginea serverului (FFmpeg inclus)
├─ docker-compose.yml      # rulare locală/server simplu
├─ docker-compose.prod.yml # server + Caddy (HTTPS) pe domeniu
├─ docs/                   # prezentare, brand, decizii, backlog, deploy, landing page
├─ style/                  # stilul învățat din video-urile model (profile.json)
├─ tests/                  # teste unitare, integrare pipeline + Studio API
├─ config.example.json     # default-uri editabile
└─ pyproject.toml
```

---

## Documentație

- [Prezentarea proiectului](docs/PREZENTARE-PROIECT.md) — viziune, scope, roadmap,
  riscuri.
- [Ghid de brand](docs/BRAND.md) — paletă, tipografie, logo, ton.
- [Decizii](docs/DECISIONS.md) — jurnalul deciziilor.
- [Backlog](docs/BACKLOG.md) — idei pentru etapele următoare.
- [Landing page](https://framaflux.github.io/framaflux/) — site-ul public
  black & gold (sursa: `docs/index.html`).

---

## Principii

- Media nu se urcă pe GitHub: `media/`, `output/`, `*.mp4`, `*.wav`, `*.mp3` sunt
  ignorate.
- Originalele nu sunt modificate; randările merg în `output/`.
- Fiecare etapă are un demo și un criteriu de acceptare.
- Proiectul este separat de alte repository-uri; skill-urile sunt locale.

---

## Licență

Repository-ul este public din 20 decembrie 2026 (transparență, GitHub Pages și
pregătirea lansării). Licența de utilizare și redistribuire urmează să fie
confirmată; până atunci, toate drepturile rămân rezervate proprietarului.
Media utilizatorilor nu este niciodată publicată în repo.
