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

FramaFlux transformă un folder cu 30–40 de clipuri scurte și o piesă într-un
montaj de aproximativ **60 de secunde**, cu tăieturi sincronizate pe ritmul
muzicii. Ritmul tăieturilor este ales din muzică (accente, schimbări de notă și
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
- **Ordine cronologică** — clipurile sunt așezate după ora filmării din
  metadate (fallback: ordinea din folder), ca să reflecte povestea reală.
- **Controlat din chat** — skill OpenCode + 5 comenzi (`/montaj`, `/planifica`,
  `/randeaza`, `/premiere`, `/verifica`): planul și raportul lui Markdown sunt
  arătate înainte de randare.
- **Predare profesională** — export FCP7 XML pentru Premiere Pro 2019.

---

## Status

| Etapă | Ce livrăm | Status |
|---|---|---|
| **E0** | Repo, schelet Python, `doctor`, identitate vizuală | ✅ Finalizat |
| **E1** | `scan`, `beats`, `plan`, `render`, `verify` — montaj pe ritm | ✅ Finalizat · real „Colindători SC 96”: 61,27 s, 1920×1080, 30 fps, -13,9 LUFS, 39/39 tăieturi pe ritm, 9/9 verificări |
| **E1.5** | **FramaFlux Studio** — interfață web locală + API REST | ✅ Funcțională în browser · `framaflux studio` |
| **E2** | Export timeline Premiere (FCP7 XML) | ✅ Finalizat · import confirmat în Premiere Pro 2019 · piesa pe A1 + sunetul original al fiecărui clip pe A2 (pe mute, activabil individual) |
| **E3** | Comenzi din chat + raport de plan | ✅ Finalizat · skill OpenCode + 5 comenzi (`/montaj`, `/planifica`, `/randeaza`, `/premiere`, `/verifica`) + raport Markdown (`framaflux report`, buton Studio „Raport plan”) |
| **E4** | Subtitrări dinamice cu Whisper | ⚪ Planificat |
| **E5** | Efecte și titluri cu HyperFrames | ⚪ Planificat |
| **E6** | Cloud public `framaflux.ro` (conturi, upload, randare pe server) | ⚪ Planificat · arhitectura e pregătită (UI + API separate, mod `cloud`) |

**Verificat local:** 65 de teste trec, inclusiv pipeline complet folder → MP4 → verificare
pe clipuri sintetice (H.264, 48 kHz AAC, -14 LUFS, tăieturi 100% pe bătaie),
alegerea automată a ritmului după muzică, selecția cadrelor interesante, ordinea
cronologică după metadate, exportul FCP7 XML pentru Premiere, raportul Markdown
al planului și fluxul complet din Studio (plan → randare → verificare
din browser).
**Demo real:** proiectul „Colindători SC 96” randat și verificat automat din Studio —
9/9 verificări trecute, MP4 de 61,27 s descărcabil din interfață.

**Site public:** <https://framaflux.github.io/framaflux/> · **Repo:** public din 20 dec 2026.

---

## FramaFlux Studio (interfață web locală)

```powershell
framaflux studio
```

Se deschide în browser la `http://127.0.0.1:8765/` o interfață black & gold, în
trei pași: **Surse** (folder local sau încărcare) → **Plan** (tabelul tăieturilor alese după muzică, cu posibilitatea de a regenera planul, de a descărca raportul planului în Markdown și de a exporta timeline-ul Premiere XML) → **Randare** (progres, player
video, descărcare MP4, export Premiere XML și verificările automate). Totul rulează pe calculatorul
tău; clipurile nu pleacă nicăieri în modul local. În pasul **Surse**, lipește
folderul cu clipuri; câmpul **Piesa audio** poate rămâne gol (se folosește
singura piesă audio din folder) sau poți scrie doar numele fișierului.

🌐 **Site public:** <https://framaflux.github.io/framaflux/> (GitHub Pages, din `docs/`)
· 💻 **Cod:** <https://github.com/FramaFlux/framaflux> (public)
· 🚀 **Cloud planificat:** `framaflux.ro` (aceeași interfață + API)

Interfața este separată complet de motor printr-un API REST (`/api/health`,
`/api/projects`, `/api/uploads`, `/api/projects/{id}/render`...). Astăzi rulează
local, în browserul tău; aceeași interfață și același API pot fi găzduite
ulterior pe `framaflux.ro` cu modul `cloud` (doar upload, fără acces la foldere
de pe server) — fără rescriere. Decizia și pașii sunt în `docs/DECISIONS.md`
(D016–D026).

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
   filmării. Plan JSON editabil, cu tăieturi pe grid-ul de cadre.
4. **Raport** — `framaflux report` scrie `output/<nume>_raport.md`: rezumatul
   planului, tabelul tuturor tăieturilor (clip, in→out, durată, timeline,
   bătaie, motiv, saliență), histograma ritmului, ordinea clipurilor,
   avertismente și comenzile următoare. De citit înainte de randare.
5. **Render** — tăiere, scalare/crop 16:9, concatenare, loudnorm în două trepte, fade-out, -14 LUFS.
6. **Verify** — ffprobe + măsurare EBU R128: durată, rezoluție, fps, audio, volum, tăieturi pe bătaie.
7. **Export** — opțional, timeline FCP7 XML (xmeml) pentru Premiere Pro 2019:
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
pip install -e ".[dev,beats,studio]"
framaflux doctor
```

**macOS / Linux:**

```bash
source .venv/bin/activate
pip install -e ".[dev,beats,studio]"
framaflux doctor
```

`doctor` verifică Python, FFmpeg, ffprobe, libx264, Git, Node.js, GPU și
pachetele opționale. Tot ce este marcat cu `✗` trebuie rezolvat înainte de
primul montaj. `librosa` este necesar pentru `plan` și `render`; extra-ul
`studio` instalează FastAPI + Uvicorn pentru interfața web.

---

## Comenzi

```powershell
# 0. Interfața web locală (recomandat pentru prima folosire)
framaflux studio

# 1. Verifică mediul
framaflux doctor

# 2. Inspectează clipurile și piesa (opțional, pentru diagnostic)
framaflux scan "C:\cale\catre\clipuri" -o output/scan.json
framaflux beats "C:\cale\catre\piesa.mp3" -o output/beats.json

# 3. Construiește planul pe ritm (scan + analiză + EDL JSON)
framaflux plan "C:\cale\catre\clipuri" --music "C:\cale\catre\piesa.mp3"

# 3b. Raportul planului în Markdown (de citit înainte de randare)
framaflux report output/montaj_plan.json

# 4. Randază planul; verificarea pornește automat
framaflux render output/montaj_plan.json

# 5. Re-verifică oricând un MP4
framaflux verify output/montaj_60s.mp4 --plan output/montaj_plan.json

# 6. Exportă timeline-ul pentru Adobe Premiere Pro 2019 (FCP7 XML)
framaflux export-premiere output/montaj_plan.json
```

Opțiuni utile la `plan`:

| Opțiune | Implicit | Rol |
|---|---|---|
| `--target 60` | 60 s | Durata țintă |
| `--cut-mode music` | `music` | Ritm automat după muzică (accente, schimbări, energie) |
| `--cut-mode fixed --every 2` | 2 bătăi | Ritm fix, la fiecare N bătăi (alternativă) |
| `--order chronological` | `chronological` | Ordine după ora filmării din metadate; fallback `folder` |
| `--fade-out 1.5` | 1.5 s | Fade-out pentru soundtrack |
| `--lufs -14` | -14 LUFS | Ținta de volum |
| `--width 1920 --height 1080 --fps 30` | 1920×1080, 30 fps | Formatul de ieșire |
| `--name "Nume"` | numele folderului | Numele proiectului și prefixul fișierelor |
| `--out output/plan.json` | `output/<nume>_plan.json` | Unde se salvează planul JSON |
| `--config fisier.json` | — | Suprascrie default-urile din `config.example.json` |

Randarea scrie în `output/` (ignorat de Git) atât MP4-ul, cât și raportul
`*.verify.json`. Originalele nu sunt modificate niciodată.

> **Notă:** în modul implicit `music`, planul alege tăieturile cu cel mai mult
> sens muzical (accente, schimbări de notă/ritm, energie) și păstrează fiecare
> segment între 0,5 și 5 s; ritmul rezultat este variat, nu o grilă fixă. Dacă
> numărul de segmente depășește numărul de clipuri, planul reia clipurile din
> porțiuni interesante încă nefolosite. Pentru ritm uniform, folosește
> `--cut-mode fixed --every 4` (sau doar `--every 4`).

---

## Control din chat

Skill-ul local se află în `.opencode/skills/framaflux/SKILL.md`, iar comenzile
în `.opencode/commands/` — disponibile doar în acest proiect. Cinci comenzi:

| Comandă | Ce face |
|---|---|
| `/montaj <folder> [piesă] [durată] [ritm] [ordine]` | Flux complet: plan → raport → cere aprobarea → randare + verificare |
| `/planifica <folder> [piesă] [opțiuni]` | Doar planul + raportul Markdown, fără randare |
| `/randeaza [plan.json]` | Randează un plan aprobat și arată verificarea |
| `/premiere [plan.json]` | Generează timeline-ul FCP7 XML (A1 piesa, A2 sunetul clipurilor pe mute) |
| `/verifica [video.mp4] [plan.json]` | Verifică un MP4 randat |

Exemple de cereri naturale:

> „Fă montajul din folderul `media/demo` cu piesa `media/track.mp3`, tăieturi din
> 2 în 2 bătăi, 60 de secunde.”

> „Arată-mi planul și raportul înainte să randezi.”

> „Exportă timeline-ul pentru Premiere.”

Raportul planului se poate descărca și din Studio (butonul **„Raport plan”**,
`GET /api/projects/{id}/report.md`) sau direct: `framaflux report <plan.json>`.

---

## Structura proiectului

```text
framaflux/
├─ src/framaflux/          # CLI, doctor, brand, pipeline (scan/beats/plan/render/verify)
│  ├─ cuts.py              # selecția tăieturilor după muzică (programare dinamică)
│  ├─ highlights.py        # analiza cadrelor interesante din fiecare clip
│  ├─ report.py            # raportul Markdown al planului (înainte de randare)
│  ├─ premiere.py          # export timeline FCP7 XML (xmeml) pentru Premiere Pro
│  └─ studio/              # FramaFlux Studio: FastAPI + static/ (HTML, CSS, JS)
├─ .opencode/skills/       # skill-uri locale proiectului
├─ .opencode/commands/     # comenzile din chat (/montaj, /planifica, /randeaza, /premiere, /verifica)
├─ assets/                 # banner și identitate vizuală
├─ docs/                   # prezentare, brand, decizii, backlog, landing page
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
