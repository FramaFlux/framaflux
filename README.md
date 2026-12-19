<p align="center">
  <img src="assets/banner.svg" alt="FramaFlux — Edit video at the speed of thought!" width="100%" />
</p>

<p align="center">
  <img src="https://img.shields.io/badge/status-E0%20setup-D4AF37?style=for-the-badge&labelColor=050505" alt="Status: E0 setup" />
  <img src="https://img.shields.io/badge/python-3.11%2B-D4AF37?style=for-the-badge&labelColor=050505" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/node-22.19%2B-D4AF37?style=for-the-badge&labelColor=050505" alt="Node.js 22.19+" />
  <img src="https://img.shields.io/badge/local--first-yes-D4AF37?style=for-the-badge&labelColor=050505" alt="Local-first" />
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
muzicii. Totul rulează local, originalele rămân neatinse, iar rezultatul poate fi
predat mai departe în Premiere Pro.

- **Local-first** — fără upload, fără cloud, fără chei API pentru MVP.
- **Determinist** — planul de montaj este un JSON editabil; același input produce
  același rezultat.
- **Ritmat** — tăieturile cad pe bătaie, nu pe aproximări.
- **Controlat din chat** — un skill OpenCode rulează pipeline-ul și îți arată
  planul înainte de randare.
- **Predare profesională** — export FCP7 XML pentru Premiere Pro 2019.

---

## Status

| Etapă | Ce livrăm | Status |
|---|---|---|
| **E0** | Repo, schelet Python, `doctor`, identitate vizuală | 🟡 În lucru |
| **E1** | `scan`, `beats`, `plan`, `render` — montaj pe ritm | ⚪ Următorul |
| **E2** | Export timeline Premiere (FCP7 XML) | ⚪ Planificat |
| **E3** | Comenzi din chat + raport de plan | ⚪ Planificat |
| **E4** | Subtitrări dinamice cu Whisper | ⚪ Planificat |
| **E5** | Efecte și titluri cu HyperFrames | ⚪ Planificat |

---

## Cum va funcționa

```text
clipuri + muzică
      │
      ▼
   scan (ffprobe) ──▶ beats (librosa) ──▶ plan (JSON) ──▶ aprobare
                                                            │
                                                            ▼
                                              render (FFmpeg) ──▶ MP4
                                                            │
                                                            ▼
                                              export XML (Premiere, opțional)
```

1. **Scan** — metadata fiecărui clip: durată, rezoluție, fps, rotație, audio.
2. **Beats** — BPM, grid de bătaie, energie și secțiuni.
3. **Plan** — ce clip, ce porțiune, la ce bătaie; plan JSON editabil.
4. **Render** — tăiere, concatenare, audio, fade-out, -14 LUFS.
5. **Export** — MP4 final și, opțional, timeline pentru Premiere.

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
pip install -e ".[dev]"
framaflux doctor
```

**macOS / Linux:**

```bash
source .venv/bin/activate
pip install -e ".[dev]"
framaflux doctor
```

`doctor` verifică Python, FFmpeg, ffprobe, libx264, Git, Node.js, GPU și
pachetele opționale. Tot ce este marcat cu `✗` trebuie rezolvat înainte de
primul montaj.

---

## Control din chat

Skill-ul local se află în `.opencode/skills/framaflux/SKILL.md` și este disponibil
doar în acest proiect. Exemple de comenzi:

> „Fă montajul din folderul `media/demo` cu piesa `media/track.mp3`, tăieturi din
> 2 în 2 bătăi, 60 de secunde.”

> „Arată-mi planul înainte să randezi.”

> „Exportă timeline-ul pentru Premiere.”

---

## Structura proiectului

```text
framaflux/
├─ src/framaflux/          # CLI, doctor, brand, pipeline
├─ .opencode/skills/       # skill-uri locale proiectului
├─ assets/                 # banner și identitate vizuală
├─ docs/                   # prezentare, brand, decizii, backlog
├─ tests/                  # teste unitare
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
- [Landing page](docs/index.html) — conceptul vizual black & gold.

---

## Principii

- Media nu se urcă pe GitHub: `media/`, `output/`, `*.mp4`, `*.wav`, `*.mp3` sunt
  ignorate.
- Originalele nu sunt modificate; randările merg în `output/`.
- Fiecare etapă are un demo și un criteriu de acceptare.
- Proiectul este separat de alte repository-uri; skill-urile sunt locale.

---

## Licență

Licența urmează să fie confirmată. Până atunci, repository-ul este privat și
codul nu se distribuie fără acordul proprietarului.
