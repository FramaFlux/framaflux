# FramaFlux — Prezentare de proiect

**Document:** v0.3 — plan aprobat, în execuție  
**Data:** 19 decembrie 2026  
**Autor:** echipa de proiect (utilizator + OpenCode)  
**Status:** E0 finalizat · E1 implementat, randat pe material real și verificat (9/9) · E2 finalizat (export FCP7 XML din CLI și Studio, import confirmat în Premiere Pro 2019 inclusiv sunetul clipurilor pe A2, pe mute) · E3 finalizat (skill OpenCode + comenzi din chat + raport de plan Markdown) · E4 finalizat (subtitrări karaoke cu Whisper, fonturi verificate pentru diacritice, ASS/SRT + burn-in în CLI și Studio; flux „Adaugă Subtitrare” după Premiere cu draft editabil, text corectat aliniat pe voce și MP4 nou, sursă neatinsă) · Montaj finalizat (o filmare lungă: taie pauzele / alege momentele bune, fără muzică, cu sunetul original sau silențios) · E5 finalizat (efecte și titluri pe bătaie cu HyperFrames: flash, zoom punch-in, titlu animat, compoziție editabilă, proiect HyperFrames rulat real end-to-end) · E6 implementat local (conturi, izolare pe cont, coadă de randare în modul `cloud`; publicarea pe `framaflux.ro` rămâne de făcut) · FramaFlux Studio local funcțional · repo public + GitHub Pages activ (20 dec 2026)
**Repo:** <https://github.com/FramaFlux/framaflux> (public) · **Site:** <https://framaflux.github.io/framaflux/> (GitHub Pages)

> **Black is the stage. Gold is the light.**  
> *Edit video at the speed of thought!*

---

## 1. Rezumat executiv

**FramaFlux** este un program local care transformă un folder cu clipuri scurte (de la 30–40 până la peste 130) într-un montaj de aproximativ 60 de secunde, cu tăieturi sincronizate pe ritmul unei piese. Când folderul are mai multe cadre decât încap într-un minut, un număr țintă (de exemplu 60–70 din 132) păstrează doar cele mai potrivite, în ordinea filmării. Rezultatul este un fișier MP4 gata de distribuit și, opțional, un timeline care se deschide direct în Adobe Premiere Pro.

Programul este construit pe componente open-source dovedite — FFmpeg pentru prelucrarea video, librosa pentru analiza ritmului, Whisper (faster-whisper) pentru transcriere și libass pentru subtitrări karaoke, iar pentru etapa de efecte HyperFrames — și este controlat din chat printr-un skill dedicat. Nu reinventăm un editor video complet; construim partea care lipsește: **montajul automat, reproductibil și ușor de ajustat**.

**Propunerea de valoare:** din folderul de filmări în montajul final, în câteva minute, cu ritmul dat de muzică, fără upload în cloud și fără muncă manuală repetitivă.

### 1.1. Identitate vizuală

Logo-ul creat de proprietar definește direcția întregului produs:

- litera **F** construită din bandă de film, cu perforații;
- **inel auriu** cu reflex metalic, ca un obiectiv de cameră;
- wordmark uppercase, spațiere largă: **FRAMAFLUX**;
- tagline: **„Edit video at the speed of thought!”**;
- fundal negru profund, accente aurii, fără culori secundare.

Paleta și regulile complete sunt în [`BRAND.md`](BRAND.md). Aplicația, CLI-ul,
README-ul și landing page-ul folosesc aceeași identitate: negru ca scenă, auriu
ca lumină.

---

## 2. Context și problemă

### Situația actuală
- 30–40 de clipuri filmate, de 6–7 secunde fiecare, stau într-un folder.
- Montajul manual presupune selecție, tăiere, aliniere pe muzică și verificare — muncă repetitivă de fiecare dată.
- Instrumentele AI existente sunt orientate spre altceva: talking-head, clipuri lungi tăiate în shorts, generare de video din text sau platforme SaaS cu upload.

### Problema pe care o rezolvăm
> Cum transformăm rapid un set de clipuri brute într-un montaj coerent, ritmat de muzică, care poate fi ajustat în limbaj natural și predat mai departe unui editor profesionist?

### De ce acum
- Componentele necesare sunt mature și gratuite: FFmpeg, HyperFrames, Whisper, librosa.
- Agenții AI pot scrie și rula cod local, deci pot controla un pipeline video fără interfață grafică complexă.
- Laptopul actual are resursele necesare: Node 24, FFmpeg 9, Python 3.14, GPU GTX 1650 4 GB.

---

## 3. Viziune și obiective

### Viziune
> „Pun clipurile într-un folder, spun ce piesă vreau și ce ritm, iar montajul apare gata tăiat — apoi îl rafinez din chat.”

### Obiective măsurabile pentru MVP
| # | Obiectiv | Criteriu de succes |
|---|---|---|
| O1 | Montaj automat dintr-un folder | 30+ clipuri + o piesă → MP4 de 55–65 s, 1080p, fără erori |
| O2 | Sincronizare pe ritm | ≥ 90% dintre tăieturi cad pe o bătaie (toleranță ±1 cadru la 30 fps) |
| O3 | Performanță acceptabilă | Randare ≤ 5 minute pentru un montaj de 60 s pe laptopul actual |
| O4 | Reproductibilitate | Același input + aceleași opțiuni → același plan de montaj |
| O5 | Predare către Premiere | Export XML care se deschide în Premiere Pro CC 2019 fără erori |
| O6 | Control din chat | Cel puțin 5 comenzi naturale: folder, piesă, durată, ritm, ordine |

---

## 4. Ce livrăm

### 4.1. În scope — MVP
- Scanarea automată a clipurilor (durată, rezoluție, fps, rotație, audio, ora filmării din metadate).
- Analiza piesei: BPM, bătaie, energie, accente, schimbări de notă/ritm.
- Alegerea automată a momentelor de tăietură după muzică (intervale variate 2–8 bătăi, nu grilă fixă).
- Analiza fiecărui clip pentru fereastra cea mai interesantă, ferită de început și final.
- Așezarea clipurilor în ordine cronologică după ora filmării (fallback: ordinea din folder).
- Generarea unui plan de montaj editabil (fișier JSON).
- Randarea montajului cu tăieturi pe ritm; efecte opționale pe bătaie (flash, zoom, titlu) cu HyperFrames și tranziții în trend opționale, la cerere (8 stiluri locale: whip pan, zoom blur, glitch, light leak, spin, shake, blur, slide).
- Adăugarea coloanei sonore, fade-out și normalizare de volum.
- Interfață web locală **FramaFlux Studio** cu meniu sus în trei fluxuri — **Slideshow** (clipuri multiple + piesă), **Montaj** (o filmare lungă, fără muzică) și **Adaugă Subtitrare** (videoul final + subtitrări) — fiecare cu surse → plan/rezumat → randare → verificare în browser.
- **Montaj dintr-o filmare** — o singură înregistrare lungă (predică, discurs, vlog): FramaFlux taie automat pauzele sau alege momentele cele mai bune, păstrează sunetul original (sau o pistă silențioasă dacă filmarea e mută) și nu cere piesă audio. Fără subtitrări, efecte sau export Premiere.
- Export opțional de timeline pentru Premiere Pro 2019.
- Un skill OpenCode cu 7 comenzi din chat (`/montaj`, `/planifica`, `/randeaza`, `/subtitrari`, `/efecte`, `/premiere`, `/verifica`) și raportul planului în Markdown, arătat înainte de randare.
- Subtitrări karaoke locale: transcriere Whisper cu timp pe fiecare cuvânt, catalog de fonturi verificat pentru diacriticele românești (`ă â î ș ț`), culoare de bază + culoare separată pentru cuvântul rostit (3 moduri de evidențiere), ASS/SRT/JSON și burn-in direct în MP4.
- Flux **Adaugă Subtitrare** (video final după Premiere): montajul curat se editează în Premiere Pro 2019, apoi FramaFlux transcrie local un draft `.txt` editabil (opțional), aliniază textul corectat de utilizator pe voce cuvânt cu cuvânt și arde subtitrările într-un MP4 nou (`<nume> final_subtitrari.mp4`), fără a modifica videoul sursă. Pașii sunt opționali; transcriitorul local (`framaflux transcribe`) poate fi folosit și separat, pe orice video/audio. Subtitrările sunt expuse în Studio doar în acest flux; Slideshow și Montaj nu afișează opțiuni de subtitrare.

### 4.2. În scope — etape ulterioare
- Reframing inteligent pentru vertical 9:16 (formatul, stilul din Reels și efectele pe bătaie sunt gata).
- Voce (TTS) pentru voiceover: local (Kokoro/Piper) sau Edge TTS.
- Descărcare de B-roll/muzică cu yt-dlp (opțional).
- Integrare MCP cu Premiere, dacă se face upgrade la 2020+.
- Publicarea ca serviciu online pe `framaflux.ro`: găzduirea, HTTPS și deploy-ul modului `cloud` deja implementat (conturi, upload, coadă de randare).

### 4.3. În afara scope-ului (deocamdată)
- Generare de video AI (text-to-video, avatare).
- Colaborare în timp real în editor.
- Editor grafic complet cu timeline vizual.
- Recunoaștere vizuală avansată (scene, fețe, obiecte).
- Publicare automată pe rețele sociale.

---

## 5. Fluxul de lucru

```
┌─────────────┐     ┌─────────────┐     ┌─────────────┐     ┌─────────────┐
│   CLIPURI   │────▶│    SCAN     │────▶│    BEATS    │────▶│    PLAN     │
│  + MUZICĂ   │     │  (ffprobe)  │     │  (librosa)  │     │  (EDL JSON) │
└─────────────┘     └─────────────┘     └─────────────┘     └──────┬──────┘
                                                                     │
┌─────────────┐     ┌─────────────┐     ┌─────────────┐     ┌──────▼──────┐
│  PREMIERE   │◀────│   VERIFY    │◀────│   RENDER    │◀────│   APROBARE  │
│  (XML opț.) │     │  (ffprobe)  │     │  (FFmpeg)   │     │   (utiliz.) │
└─────────────┘     └─────────────┘     └─────────────┘     └─────────────┘
```

1. **Input** — folderul cu clipuri și fișierul audio.
2. **Scan** — extragem metadatele fiecărui clip (inclusiv ora filmării) și analizăm cadrele pentru interes.
3. **Beats** — detectăm bătaile, accentele, schimbările muzicale și energia piesei.
4. **Plan** — alegem automat tăieturile după muzică, cea mai interesantă porțiune din fiecare clip și ordinea cronologică după ora filmării.
5. **Raport** — planul devine un raport Markdown lizibil (tabelul tăieturilor cu motiv/saliență/bătaie, histograma ritmului, ordinea clipurilor, avertismente, pașii următori).
6. **Aprobare** — planul și raportul pot fi citite și modificate înainte de randare.
7. **Subtitrări** — pe fluxul **Adaugă Subtitrare**, Whisper transcrie local un draft `.txt` editabil (opțional, `framaflux transcribe` sau pasul Studio „Text & voce”); utilizatorul corectează textul sau lipește textul exact, iar FramaFlux aliniază cuvintele pe vorbirea din video și arde subtitrările karaoke (font ales din catalogul verificat pentru diacritice, culoare de bază + culoare de evidențiere pentru cuvântul rostit) într-un MP4 nou, cu sursa neatinsă. În Studio, Slideshow și Montaj nu au opțiuni de subtitrare. Pe fluxul vechi pe plan rămâne disponibil în CLI: `framaflux subtitles` transcrie vorbirea clipurilor sau a piesei, scrie ASS/SRT/JSON, iar `render --subtitles` arde ASS-ul.
7b. **Montaj** — pentru o filmare lungă, FFmpeg detectează tăcerile și interesul, `montage.py` construiește un plan `mode: "montage"` (taie pauzele sau alege momentele bune; `auto` alege strategia), păstrează sunetul original sau creează o pistă silențioasă, apoi randarea și verificarea urmează fluxul obișnuit. Nu folosește muzică, subtitrări, efecte sau export Premiere.
8. **Render** — FFmpeg taie, concatenă, montează audio, normalizează și, cu `--subtitles`, arde subtitrările în imagine; cu `--effects`, HyperFrames adaugă flash, zoom, titlul pe bătaie și, dacă sunt cerute explicit (`transitions.enabled`), tranzițiile în trend între clipuri sau pe bătaie, apoi sunetul randării de bază este remuxat.
9. **Verify** — verificăm durata, rezoluția, audio și alinierea tăieturilor pe ritm.
10. **Export** — opțional, timeline XML pentru Premiere.
11. **Cloud (opțional)** — în modul `cloud`, fiecare cerere aparține unui cont, datele stau separate pe cont, iar randările trec printr-o coadă persistentă.

---

## 6. Arhitectură tehnică

### 6.1. Componente

| Componentă | Rol | Tehnologie | De ce |
|---|---|---|---|
| CLI `framaflux` | Interfața principală | Python 3.14 | Simplu de rulat, testat și integrat în chat |
| Scanare | Metadate clipuri | FFmpeg / ffprobe | Standard, rapid, fără dependențe grele |
| Analiză ritm | BPM, bătaie, energie | librosa | Matura, precisă, rulează local |
| Planificare | EDL JSON | Python | Determinism și editare ușoară |
| Raport plan | Tabel tăieturi + ritm (Markdown) | Python | Citire și aprobare înainte de randare; aceeași sursă: planul JSON |
| Montaj | Tăiere pauze / selecție momente bune dintr-o filmare | `montage.py` + FFmpeg silencedetect | Plan editabil fără muzică, cu sunetul original sau silențios |
| Randare | Tăiere, concatenare, audio | FFmpeg | Fiabil, rapid, control precis la cadru |
| Subtitrări | Catalog fonturi + transcriere cu timp pe cuvânt + alinierea textului corectat + ASS karaoke/SRT + burn-in | faster-whisper, fontTools, libass (FFmpeg) | Local, română (și en/fr/de/es/...), diacritice verificate, cuvintele corectate prevalează asupra transcrierii, cuvântul rostit colorat separat, fallback CPU |
| Efecte | Overlay-uri și animații | HyperFrames | HTML → MP4, potrivit pentru agenți |
| Export NLE | Timeline Premiere/DaVinci | FCP7 XML (xmeml) | Compatibil cu Premiere 2019 |
| Studio local | Interfață web + API REST | FastAPI + frontend static | Aceeași interfață merge local acum și pe `framaflux.ro` mai târziu |
| Chat | Comenzi în limbaj natural (`/montaj`, `/planifica`, `/randeaza`, `/subtitrari`, `/efecte`, `/premiere`, `/verifica`) | OpenCode skill + comenzi | Flux controlat, alternativă la Studio |
| Cloud | Conturi, sesiuni, izolare pe cont, coadă de randare | FastAPI + `cloud.py` (scrypt, JSON sub lock) | Fără bază de date în MVP; migrabil la serviciu multi-utilizator |

### 6.2. Principii de design
- **Local-first:** fără upload, fără chei API pentru MVP; în modul `local` clipurile nu pleacă de pe calculator.
- **Pregătit pentru cloud:** frontendul static și API-ul REST sunt separate; modul `cloud` acceptă doar upload, blochează căile locale, cere autentificare, izolează datele pe cont și randează printr-o coadă persistentă.
- **Determinist:** planul JSON este sursa de adevăr; aceleași inputuri produc același rezultat.

### 6.3. API-ul Studio (v1)

| Metodă | Rută | Rol |
|---|---|---|
| `GET` | `/api/health` | Stare, versiune, mod (`local`/`cloud`), dacă cere autentificare, FFmpeg disponibil |
| `POST` | `/api/auth/register` `login` · `GET /api/auth/me` · `POST /api/auth/logout` | Conturi și sesiuni (doar modul `cloud`; token Bearer) |
| `GET` | `/api/queue` | Coada de randare a contului curent (poziție, stare) |
| `GET` | `/api/defaults` | Default-uri, formate predefinite, extensii acceptate |
| `POST` | `/api/uploads` | Încarcă mai multe clipuri + piesa (multipart) |
| `POST` | `/api/projects/local` | Creează proiect Slideshow din folder local (doar modul `local`) |
| `POST` | `/api/projects/upload` | Creează proiect Slideshow din fișiere încărcate |
| `POST` | `/api/montage/uploads` | Încarcă o filmare pentru fluxul Montaj |
| `POST` | `/api/projects/montage/local` · `/api/projects/montage/upload` | Creează proiect Montaj dintr-o cale locală sau un upload |
| `POST` | `/api/projects/{id}/montage/replan` | Regenerează planul Montaj cu alte setări (fără subtitrări/efecte/Premiere) |
| `GET` | `/api/projects` | Lista proiectelor recente |
| `GET` | `/api/projects/{id}` | Starea proiectului (plan, progres, rezultat) |
| `GET` | `/api/projects/{id}/plan` | Planul JSON |
| `GET` | `/api/projects/{id}/report.md` | Raportul planului în Markdown (descărcare) |
| `GET` | `/api/projects/{id}/premiere.xml` | Timeline FCP7 XML pentru Premiere Pro |
| `GET` | `/api/final/projects` | Lista proiectelor „video final” (fără plan/timeline) |
| `POST` | `/api/final/uploads` | Încarcă videoul final în `studio_data/final/uploads/` |
| `POST` | `/api/final/projects` | Creează proiectul „video final” din cale locală sau upload; nume propus `<nume> final` |
| `PATCH` | `/api/final/projects/{id}` | Salvează textul corectat și/sau numele final (marchează subtitrările/randarea drept învechite) |
| `POST` | `/api/final/projects/{id}/transcribe` | Generează local draftul `.txt` editabil (Whisper, job în fundal) |
| `POST` | `/api/final/projects/{id}/subtitles` | Aliniază textul pe voce și scrie ASS/SRT/JSON (job în fundal) |
| `POST` | `/api/final/projects/{id}/render` | Arde subtitrările într-un MP4 nou (job în fundal, sursa neatinsă) |
| `GET` | `/api/final/projects/{id}/draft.txt\|.srt\|.ass\|.json` | Descarcă draftul transcrierii |
| `GET` | `/api/final/projects/{id}/subtitles.ass\|.srt\|.json` | Descarcă subtitrările / metadatele |
| `GET` | `/api/final/projects/{id}/source\|video\|download` | Sursa originală, MP4-ul nou cu subtitrări arse / descărcare |
| `GET` | `/api/fonts` | Catalogul de fonturi + acoperirea diacriticelor românești |
| `POST` | `/api/projects/{id}/subtitles` | Pornește transcrierea + generarea ASS/SRT/JSON (job în fundal) |
| `GET` | `/api/projects/{id}/subtitles.ass` `.srt` `.json` | Descarcă subtitrările / metadatele |
| `POST` | `/api/projects/{id}/replan` | Regenerează planul cu alte setări (invalidează subtitrările) |
| `POST` | `/api/projects/{id}/render` | Pornește randarea + verificarea (în `cloud`: intră în coadă); `burn_subtitles` (implicit `true` dacă există subtitrări) arde ASS-ul; `effects` aplică efectele HyperFrames |
| `POST` | `/api/projects/{id}/effects` · `GET …/effects.json\|.html` | Generează proiectul HyperFrames și descarcă-le fișierele |
| `GET` | `/api/projects/{id}/video` | Stream MP4 pentru player |
| `GET` | `/api/projects/{id}/download` | Descarcă MP4 cu nume prietenos |
| `GET` | `/api/projects/{id}/verify` | Raportul de verificare JSON |
- **Separat de alte proiecte:** repo nou, folder nou, skill-uri locale proiectului.
- **Extensibil:** fiecare etapă adaugă module fără să rescrie miezul.
- **Verificabil:** fiecare randare are un raport de verificare.

### 6.4. Mediu actual validat
- Windows, Node.js 24.20, npm 11.19.
- FFmpeg 9.0.2 full build, ffprobe disponibil.
- Python 3.14.6, pip 26.1.2.
- Git 2.56.
- NVIDIA GTX 1650, 4 GB.
- `faster-whisper` 1.2.1: runtime-ul CUDA de pe laptop nu este compatibil cu biblioteca curentă, deci transcrierea rulează implicit pe CPU (int8), cu fallback automat; modelul implicit în Studio și CLI este `medium` (mai precis, dar lent pe CPU), iar `small`/`base` sunt mai rapide; rezultatele se cachează pe fișier.
- Adobe Premiere Pro CC 2019 (13.1.3).
- HyperFrames CLI 0.10.59 (rulat prin `npx`; Chrome headless-shell descărcat o singură dată pentru randare).

---

## 7. Tehnologii și licențe

| Componentă | Licență | Utilizare | Observații |
|---|---|---|---|
| FFmpeg (build Gyan) | GPL (build complet) | Executabil separat | Verificăm obligațiile la distribuire |
| HyperFrames | Apache-2.0 | Efecte, subtitrări animate | Permisiv, cu atribuire |
| librosa | ISC | Analiză audio | Permisiv |
| FastAPI / Uvicorn | MIT / BSD | API Studio | Permisiv |
| faster-whisper | MIT | Transcriere | Model Whisper MIT |
| yt-dlp | Unlicense | Descărcare (opțional) | Respectăm termenii platformelor |
| MakeMyClip/editor | MIT | Referință pentru XML/timeline | Nu copiem fără atribuire |
| beat-synced-edit | MIT | Inspirație pentru planificare | Atribuire dacă refolosim cod |
| Pireel | AGPL-3.0 | **Nu** îl folosim ca bază | Licență restrictivă pentru derivare |

**Regulă:** codul nostru rămâne al nostru; unde refolosim idei sau fragmente, adăugăm atribuire și respectăm licența.

---

## 8. Roadmap pe etape

| Etapă | Livrabile | Criterii de acceptare | Estimare orientativă |
|---|---|---|---|
| **E0. Setup** ✅ | Repo nou, schelet proiect, `README`, `.gitignore`, venv, `framaflux doctor` | `framaflux doctor` trece pe laptopul actual (6/6 obligatorii) | 0,5 sesiune |
| **E1. MVP montaj pe ritm** ✅ | `scan`, `beats`, `plan`, `render`, `verify` | MP4 de 55–65 s, tăieturi pe bătaie, audio mixat — verificat pe clipuri sintetice și pe materialul real „Colindători SC 96”: 61,27 s, 39/39 tăieturi pe ritm, 9/9 verificări | 1–2 sesiuni |
| **E1.5. Studio local** ✅ | Interfață web black & gold + API REST (`framaflux studio`) | Flux complet din browser: surse → plan → randare → verificare, pe localhost; meniu sus cu **Slideshow**, **Montaj**, **Adaugă Subtitrare** | 1 sesiune |
| **Montaj** ✅ | `montage.py`, `framaflux montage`, flux Studio **Montaj** | O filmare lungă → taie pauzele sau alege momentele bune → MP4 cu sunetul original sau silențios, verificat automat; fără muzică/subtitrirări/efecte/Premiere; testat pe filmări sintetice | 0,5 sesiune |
| **E2. Export Premiere** ✅ | `export-premiere` + buton Studio „Export Premiere XML” + teste | Timeline-ul se importă în Premiere 2019 (confirmat): 40 segmente + 39 marcatoare, tăieturi/durate identice cu planul JSON; piesa pe A1 + sunetul original al fiecărui clip pe A2 (pe mute, activabil individual) | 0,5–1 sesiune |
| **E3. Chat** ✅ | Skill OpenCode + 7 comenzi (`.opencode/commands/`) + raport de plan Markdown (`framaflux report`, buton Studio „Raport plan”) | Demo end-to-end din chat: plan → raport → aprobare → randare + verificare | 0,5 sesiune |
| **E4. Subtitrări** ✅ | Whisper cu timp pe cuvânt + catalog fonturi cu diacritice + ASS karaoke/SRT/JSON + burn-in (`framaflux transcribe`, `framaflux subtitles`, `framaflux final`, `framaflux burn`, `framaflux fonts`, `framaflux render --subtitles`, card Studio „Subtitrări după voce” + fluxul Studio „Video final” cu 3 pași opționali + API) | Transcriere locală cu fallback CPU și model implicit `medium`; font ales de utilizator verificat pentru `ă â î ș ț`; culoare de bază + culoare separată pentru cuvântul rostit (3 moduri: karaoke clasic, umplere lină, doar cuvântul activ); ASS ars corect în MP4; pe materialul real „Colindători SC 96”: 2 captions în 2/40 segmente cu vorbire, randare cu subtitrări verificată; pe fluxul „video final”: draft `.txt` editabil, text corectat aliniat 9/9 cuvinte pe voce și MP4 nou `… final_subtitrari.mp4` cu sursa identică bit-cu-bit (probat pe clip audio-video sintetic; videoul real `colindatori-sc-96 final` nu era disponibil local) | 1 sesiune |
| **E5. Efecte** ✅ | 3 efecte parametrizabile cu HyperFrames + pachet de tranziții în trend opțional | Flash, zoom, titlu — aplicabile pe bătaie (grid-ul planului, cap pe număr, titlu ancorat pe bătaie); 8 stiluri de tranziții locale (whip, zoomblur, glitch, lightleak, spin, shake, blur, slide), dezactivate implicit, la cerere | 1–2 sesiuni |
| **E6. Cloud framaflux.ro** ✅ (local) | Conturi, upload, coadă de randare pe server, același frontend + API în mod `cloud` | Conturi + sesiuni, izolare pe cont, coadă FIFO persistentă — implementate și testate; publicarea pe domeniu rămâne de făcut | După E2–E5 |
| **E7. Opțional** | Reframing 9:16, TTS, yt-dlp, MCP Premiere | Funcțional, documentat | După E5 |

> Estimările sunt orientative și depind de calitatea clipurilor, de piesa aleasă și de numărul de ajustări.

---

## 9. Integrarea cu Adobe Premiere Pro

### Situația detectată
- Pe laptop este instalat **Premiere Pro CC 2019, versiunea 13.1.3**.
- Serverele MCP pentru Premiere cer **Premiere 2020+**, deci nu se conectează direct la 2019.

### Soluția pentru MVP
- Programul generează un **proiect XML FCP7 (xmeml v4)** direct din planul JSON, fără randare:
  - o secvență cu numele proiectului, la fps-ul și rezoluția planului (ex. 30 fps, 1920×1080, timecode NDF);
  - o pistă video cu câte un `clipitem` pentru fiecare segment, cu `start`/`end` pe timeline și `in`/`out` în sursă, pe grid-ul de cadre al planului (segmentele sunt lipite, fără spații);
  - pista audio **A1** (pereche stereo L/R) cu piesa originală, tăiată la durata montajului;
  - pista audio **A2** (pereche stereo L/R) cu sunetul original al fiecărui clip, aliniat sub segmentul video și **pe mute** (clipitem dezactivat, nu pista); utilizatorul poate activa doar clipurile dorite (ex. o urare), fără să oprească imaginea — audio nu este legat de video. Clipurile stereo folosesc perechea L/R, cele mono doar canalul stâng; clipurile fără audio sunt sărite;
  - marcatoare pe secvență la fiecare tăietură: numele conține motivul muzical (`accent`, `schimbare`...), comentariul conține timpul și saliența;
  - căi `file://localhost/C:/...` URL-encodate către clipurile și piesa originale, referite pe loc (nimic copiat, nimic modificat).
- Din CLI: `framaflux export-premiere output/<nume>_plan.json` → `output/<nume>_premiere.xml`.
- Din Studio: butonul **„Export Premiere XML”** (în pasul Plan și în pasul Randare) descarcă XML-ul prin `GET /api/projects/{id}/premiere.xml`.
- Fișierul se importă în Premiere 2019 cu **File → Import** (Ctrl+I) sau prin drag & drop în panoul Project; apare ca bin + secvență, gata de finisat.
- Exportul este un fișier nou; **nu modificăm proiecte Premiere existente**.
- Loudness-ul (-14 LUFS) și fade-out-ul (1,5 s) rămân doar în MP4-ul randat; timeline-ul Premiere are piesa brută tăiată la lungimea montajului și sunetul original al clipurilor pe A2, pe mute.

### Test de acceptare
- ✅ Un timeline real (40 clipuri + piesă) se importă în Premiere 2019 și afișează segmentele pe timeline.
- ✅ Tăieturile și duratele coincid cu planul JSON (40 clipitems video, 39 marcatoare, 1838 cadre = 61,27 s).
- ✅ Sunetul original al tuturor clipurilor apare pe A2, pe mute, aliniat sub fiecare segment; poate fi activat individual (confirmat în Premiere 2019).
- Dacă XML-ul nu se comportă identic, avem fallback pe EDL.

### Perspectivă
- La un upgrade la Premiere 2025/2026, se poate adăuga control direct din chat prin MCP.

---

## 10. Calitate și testare

- **Teste unitare** pentru planificare: tăieturi pe bătaie, ritm variat ales după muzică (programare dinamică), selecția ferestrelor interesante, ordine cronologică după metadate, durată totală, refolosirea clipurilor din porțiuni diferite.
- **187 de teste** automate (unitare + integrare pipeline + raport plan + export Premiere + subtitrări karaoke + flux „Adaugă Subtitrare”/transcriitor + efecte HyperFrames + tranziții în trend + stil din Reels + conturi/coadă cloud + selecția clipurilor + montaj dintr-o filmare + Studio API) trec în acest moment.
- **Test de integrare** cu clipuri sintetice (bare de culoare + metronom), fără media cu drepturi.
- **Verificare automată** a output-ului cu ffprobe: durată, rezoluție, fps, audio, loudness.
- **`--dry-run`** pentru a vedea planul fără randare.
- **Logging** clar pentru fiecare etapă.
- **QA manual** pe un set real de clipuri, înainte de fiecare demo.

---

## 11. Riscuri și mitigări

| Risc | Impact | Măsură de atenuare |
|---|---|---|
| Detectarea ritmului greșită pe piese complexe | Tăieturi nealiniate | Override manual BPM/offset; plan JSON editabil |
| Incompatibilitate Python 3.14 cu unele pachete | Blocaj la instalare | Validăm devreme; fallback pe venv Python 3.12 |
| GPU 4 GB / runtime CUDA incompatibil pentru Whisper | Transcriere lentă sau indisponibilă pe GPU | Model implicit `medium` (mai precis), filtru VAD, fallback automat pe CPU (int8), cache pe fișier; `base`/`small` recomandate pe CPU când viteza contează |
| Muzică fără drepturi de utilizare | Problemă legală | Folosim doar piese deținute/licențiate de utilizator |
| Diferențe de import XML în Premiere 2019 | Timeline incorect | Test devreme; fallback EDL |
| Clipuri nepotrivite ca luminozitate/compunere | Montaj neuniform | Scor de calitate și listă de excluderi (etapă ulterioară) |
| Spațiu pe disc și timp de randare | Frânare | Opțiune de scalare/proxy și curățare temp |
| Diacritice și căi Windows | Erori de encoding | `pathlib`, UTF-8, teste cu nume românești |

---

## 12. Structura repository-ului

```
framaflux/
├─ README.md
├─ LICENSE
├─ pyproject.toml
├─ .gitignore
├─ config.example.json
├─ src/framaflux/
│  ├─ cli.py
│  ├─ config.py
│  ├─ doctor.py
│  ├─ brand.py
│  ├─ scan.py
│  ├─ beats.py
│  ├─ cuts.py
│  ├─ highlights.py
│  ├─ plan.py
│  ├─ report.py          # raportul Markdown al planului
│  ├─ fonts.py           # catalog fonturi + verificare diacritice românești
│  ├─ transcribe.py      # faster-whisper local (timp pe cuvânt, cache, fallback CPU)
│  ├─ subtitles.py       # captions, ASS karaoke/SRT/JSON, burn-in style
│  ├─ final.py           # video final: draft, aliniere text corectat pe voce, nume derivate
│  ├─ render.py
│  ├─ premiere.py
│  ├─ effects.py        # efecte și titluri pe bătaie: compoziție HyperFrames + randare
│  ├─ cloud.py          # modul cloud: conturi, sesiuni, coadă de randare
│  ├─ style.py          # profil de stil din Reels (tăieturi, mișcare, culori, tempo)
│  ├─ hf_assets/        # GSAP local pentru compozițiile HyperFrames (fără rețea)
│  ├─ verify.py
│  └─ studio/
│     ├─ server.py       # API REST + servirea interfeței
│     └─ static/         # index.html, styles.css, app.js, favicon.svg
├─ .opencode/skills/framaflux/SKILL.md
├─ .opencode/commands/   # montaj.md, planifica.md, randeaza.md, subtitrari.md, efecte.md, premiere.md, verifica.md
├─ assets/
│  └─ banner.svg
├─ style/                # stilul învățat din video-urile model (profile.json)
├─ docs/
│  ├─ PREZENTARE-PROIECT.md
│  ├─ BRAND.md
│  ├─ DECISIONS.md
│  ├─ BACKLOG.md
│  └─ index.html         # landing page (pregătit pentru GitHub Pages / framaflux.ro)
├─ tests/
└─ examples/        # mostre mici, fără media mare
```

**Reguli pentru repo:**
- Media (clipuri, muzică, randări) nu se urcă pe GitHub.
- `.gitignore` exclude `media/`, `output/`, `*.mp4`, `*.wav`, `*.mp3`.
- Fiecare etapă are un commit clar și un demo.

---

## 13. Mod de lucru

- **Iterativ:** o etapă = un livrabil + un demo + acceptare.
- **Transparent:** planul și deciziile sunt documentate în repo.
- **Controlat:** tu aprobi rezultatul; eu propun îmbunătățiri.
- **Separat:** nu atingem proiectul `omnimedia-insights`; repo, folder și skill-uri distincte.
- **Backlog viu:** ideile noi intră în `docs/BACKLOG.md`, nu în mijlocul etapei curente.

---

## 14. Decizii de confirmat

| Decizie | Default propus | Alternativă |
|---|---|---|
| Nume repo | `framaflux` | alt nume ales de tine |
| Vizibilitate | Public (din 20 dec 2026), GitHub Pages activ | Privat până la lansare |
| Cont GitHub | Același cont | Alt cont/organizație |
| Format | 9:16 vertical, 1080p (implicit din 22 dec 2026) | 16:9 orizontal |
| Durată | 60 s (55–65) | altă durată |
| Ritm | Tăieturi alese automat după muzică (accente, schimbări, energie; 2–8 bătăi) | ritm fix la fiecare N bătăi |
| Ordine clipuri | Cronologică după ora filmării din metadate | ordinea din folder |
| Subtitrări | Doar dacă există voce (Whisper local; default sursa: clipurile) | sursa `music` pentru versurile piesei sau titluri/text pe ecran |
| Premiere | Export XML, rămâne 2019 | upgrade + MCP |
| Skill-uri | Locale proiectului | globale |

---

## 15. Următorii pași imediați

1. ~~Creez repository-ul nou și scheletul proiectului.~~ ✅ `FramaFlux/framaflux` (privat), E0 finalizat.
2. ~~Rulez `framaflux doctor` și primul test.~~ ✅ 6/6 verificări obligatorii; 103 teste treceau la finalul E1, acum sunt 187.
3. ~~Implementez pipeline-ul E1.~~ ✅ `scan`, `beats`, `plan`, `render`, `verify`.
4. ~~Construiesc interfața web locală.~~ ✅ `framaflux studio` — flux complet din browser, testat end-to-end pe material sintetic.
5. ~~De confirmat vizibilitatea GitHub.~~ ✅ 20 dec 2026: repo public, GitHub Pages activ la <https://framaflux.github.io/framaflux/>.
6. ~~Primești folderul cu clipurile și piesa audio.~~ ✅ Folder real „Colindători SC 96” (40 clipuri + piesă).
7. ~~Rulez `plan` pe materialul real, îți arăt planul și îl aprobi.~~ ✅ Plan generat: 61,3 s, 143,6 BPM, 40 segmente, 39/39 tăieturi pe ritm (2–8 bătăi), 40/40 clipuri analizate, ordine cronologică.
8. ~~Rulez `render` + `verify` după aprobare; obținem primul MP4 de ~60 s din clipurile tale.~~ ✅ MP4 1920×1080 la 30 fps, 61,27 s, -13,9 LUFS, 39/39 tăieturi pe ritm; 9/9 verificări trecute; descărcabil din Studio.
9. ~~E2 — export Premiere FCP7 XML: `export-premiere`, endpoint Studio, butoane în interfață, 12 teste noi.~~ ✅ Import confirmat în Premiere 2019: timeline cu piesa pe A1 și sunetul original al fiecărui clip pe A2 (pe mute, activabil individual).
10. ~~E3 — comenzi din chat + raport de plan: skill OpenCode, comenzi (`/montaj`, `/planifica`, `/randeaza`, `/premiere`, `/verifica`), `framaflux report`, endpoint Studio și buton „Raport plan”, 6 teste noi.~~ ✅ Raport real generat pentru „Colindători SC 96” (40 segmente, 39/39 tăieturi pe ritm).
11. ~~E4 — subtitrări karaoke cu Whisper: `framaflux fonts`, `framaflux subtitles`, `framaflux render --subtitles`, card Studio „Subtitrări după voce”, API `/api/fonts` + `/api/projects/{id}/subtitles`, 3 moduri de evidențiere, ASS/SRT/JSON, 16 teste noi.~~ ✅ Catalog cu 130 de familii (96 cu toate diacriticele românești), ASS karaoke verificat cu libass, randare reală cu subtitrări arse pentru „Colindători SC 96”.
12. ~~E4 revizuit — flux „video final” după Premiere + transcriitor local standalone: `framaflux transcribe`, `framaflux final`, `framaflux burn`, `final.py` (draft `.txt`, alinierea textului corectat pe vorbire, nume derivate `<nume> final_subtitrari.*`, sursă neatinsă), Studio cu două moduri („Montaj pe ritm” și „Video final”, 3 pași opționali, text editabil nesalvat, descărcări, job-uri în fundal), API `/api/final/*`, model implicit `medium`, 22 teste noi.~~ ✅ Atunci 103 teste treceau (acum 187); probă reală pe clip audio-video sintetic: draft `small` → text corectat aliniat 9/9 → `colindatori-sc-96 final_subtitrari.mp4`, sursă identică bit-cu-bit; pe videoul real `colindatori-sc-96 final` (care nu era disponibil local) fluxul se rulează direct din Studio sau CLI.

13. ~~E5 — efecte și titluri cu HyperFrames: `effects.py` (flash, zoom punch-in, titlu animat pe bătaie), `framaflux effects`, `framaflux render --effects`, cardul Studio „Efecte pe bătaie”, API `/api/projects/{id}/effects` + `effects.json`/`effects.html`, GSAP local în pachet, 20 de teste noi pentru efecte + 2 de Studio.~~ ✅ Proiect HyperFrames generat și randat real end-to-end (320×180, 3 s: flash + zoom + titlu, sunetul randării de bază remuxat); ieșirea primește sufixul `_efecte`.

14. ~~E6 (partea de server) — modul cloud: `cloud.py` (conturi cu scrypt, sesiuni hash-uite, coadă de randare FIFO persistentă), autentificare Bearer în Studio, date separate pe cont, interfață de login/înregistrare + afișarea poziției din coadă, 6 teste noi.~~ ✅ Implementat local; publicarea pe `framaflux.ro` (găzduire, HTTPS, deploy) rămâne pasul următor.

15. ~~Stil din Reels + vertical implicit: `style.py` (tăieturi detectate cu FFmpeg, cadre eșantionate, mișcare, flash, paletă, tempo, format), `framaflux style <folder>`, `framaflux plan --style`, format implicit 9:16 1080×1920, 7 teste noi.~~ ✅ Profil măsurabil din 2–3 Reels aplicat planului; randare verticală reală 1080×1920 verificată 9/9.

16. ~~Biblioteca de stil învățat: `framaflux style ... --learn` acumulează profilurile în `studio_data/style/profile.json`, `style --show` le arată, `plan --style auto` le aplică din start; stilul subtitrării se învață din fișierul ASS de lângă video-ul model (font, mărime, culori, poziție, mod karaoke); tempo-ul se citește și din MP4 (audio decodat întâi cu FFmpeg), 5 teste noi.~~ ✅ Proiectul are acum o memorie locală de stil, îmbunătățită cu fiecare video model.

17. ~~Stilul în proiect, învățat automat: `style/profile.json` (versionat, călătorește cu proiectul pe alt calculator/server), învățare automată a video-urilor noi din `media/model` la fiecare plan (amprentă de conținut, fără dubluri), aplicare automată a stilului învățat (`--no-style` oprește), teste de memorie după ștergerea video-urilor.~~ ✅ „Totul în proiect": pe un calculator nou dai doar calea către video-uri, iar stilul învățat e deja acolo.

18. ~~Modelul ca input direct: `--model` la `plan`/`auto` și câmpul „Video model pentru stil" în Studio; învățat o singură dată înainte de plan, stilul aplicat automat, 3 teste noi.~~ ✅ Aceeași linie de cale ca la clipuri și piesă, fără comenzi separate.

19. ~~Corecturi manuale pe subtitrarea finală: rânduri editabile (text + timpi) în Studio, `PATCH /api/final/projects/{id}/subtitles` care rescrie ASS/SRT/JSON fără retranscriere, MP4 vechi marcat învechit și ascuns până la re-ardere, previzualizare în player înainte de descărcare, 1 test nou + extindere.~~ ✅ Utilizatorul poate prinde și corecta greșelile înainte de a descărca.

20. ~~Studio mai prietenos: setările formularelor persistă la refresh (`localStorage`), proiectele generate pot fi șterse din Recente (cu confirmare, refuzat în timpul unui job), 2 teste noi.~~ ✅ Nu mai trebuie reconfigurat totul după o reîncărcare și rămân doar proiectele bune.

21. ~~Previzualizarea subtitrării: `GET /api/final/projects/{id}/preview.png?t=` (un cadru din sursă cu ASS-ul curent), 4 cadre în Studio, ardere blocată dacă stilul din formular nu corespunde subtitrării generate.~~ ✅ Se vede stilul real înainte de ardere/descărcare.

22. ~~Stil implicit de subtitrare + transparență: „Salvează ca stil implicit" (`PUT /api/style/subtitle`) ține minte fontul, culorile, majusculele și poziția în `style/profile.json`; planul afișează ce model/stil a folosit; 1 test nou.~~ ✅ Stilul ales o dată se aplică la toate videoclipurile finale.

23. ~~Poziție verticală continuă a subtitrării: `position_y` în stil, `--position-y` în CLI, slider în Studio, ASS cu aliniere jos + MarginV calculat; 1 test nou.~~ ✅ Orice poziție între sus, mijloc și jos.

24. ~~Restilizare fără pierderea corecturilor: `PATCH .../subtitles` cu `style` rescrie ASS/SRT/JSON peste captions-urile corectate, butonul „Aplică stilul pe subtitrarea salvată" apare când stilul diferă, arderea nu mai e blocată.~~ ✅ Poți schimba fontul/culorile fără să regenerezi și fără să pierzi textul corectat.

25. ~~Export Premiere pentru videoul final: `build_final_fcp7_xml` (V1 video, A1 sunet, marker pe fiecare subtitrare) + `GET /api/final/projects/{id}/premiere.xml` + link în Studio; test nou.~~ ✅

26. ~~Regulă de alineat: un punct (sau `!`/`?`) închide captionul, următorul cuvânt începe rândul nou (probabil alt vorbitor); test nou.~~ ✅

27. ~~Reîmpărțire pe propoziții pentru subtitrările deja făcute: `POST .../subtitles/regroup`, helper comun `_rewrite_final_captions` cu editarea manuală, buton în editor; test nou.~~ ✅ Regula se aplică și pe captions-urile vechi, fără să piardă corecturile.

28. ~~Pachet Premiere: `GET /api/final/projects/{id}/premiere.zip` cu XML, captions ASS/SRT/JSON, MP4 final și instrucțiuni, link în Studio.~~ ✅ Un singur fișier duce totul în Premiere, pe orice calculator.

29. ~~Recente organizate: fixare ★ pe proiectele reușite (apar primele, persistă în proiect) + ștergere ✕ vizibilă permanent; 2 teste noi.~~ ✅ Alegi proiectul final bun și dispare haosul din listă.

30. ~~Selecție manuală a clipurilor: `clip_order` în plan, `--clip-order` în CLI, listă bifabilă cu ordonare ↑/↓ în Studio (`GET /api/folder/videos`), validare strictă; 2 teste noi. ✅ Alegi exact ce și în ce ordine intră în montaj, sau lași planul să aleagă.

31. ~~De pe telefon: `studio --host 0.0.0.0` afișează adresa LAN, interfața responsive merge în browserul mobil cu upload.~~ ✅

32. ~~Strat de subtitrare pe V2: `overlay.mov` (ProRes 4444 transparent, cache) + `premiere-overlay.xml` (V1 video, V2 subtitrare, A1 audio), linkuri în Studio; test real pe proiect.~~ ✅ Subtitrarea apare ca pistă separată în Premiere, peste film.

33. ~~Selecție automată dintr-un folder mare: câmpul „Clipuri folosite” (`target_clips` / `--clips N`) clasifică clipurile după interesul celei mai bune ferestre, păstrează cele mai potrivite N în ordinea filmării și construiește N segmente când ritmul permite; clipurile prea scurte sunt sărite cu avertisment, cele fără analiză completează selecția în ordine.~~ ✅ Cu 132 de cadre și țintă 60–70, montajul folosește doar cadrele alese, restul rămân neatinse în folder.

34. ~~Editor de subtitrări în Studio: text și timpi la milisecundă, adăugare/ștergere rânduri, regrupare pe propoziții, restilizare fără pierderea corecturilor, pachet Premiere (XML + captions + MP4 + instrucțiuni) într-un singur ZIP.~~ ✅ Corecturile se pot face direct în interfață, iar pachetul se deschide în Premiere.

35. ~~Deploy cloud documentat: `Dockerfile`, `docker-compose.yml`, `docker-compose.prod.yml` cu Caddy HTTPS și ghid pentru VPS (Hostinger / subdomeniu propriu); modul `cloud` testat local cu autentificare, izolare pe cont și coadă FIFO.~~ ✅ Publicarea efectivă pe domeniu rămâne de făcut când există accesul la server și DNS.

36. ~~Meniu sus cu trei fluxuri și montaj dintr-o filmare: butoanele din bara laterală s-au mutat în `.top-menu` — **Slideshow** (redenumit din „Montaj pe ritm”, fără opțiuni de subtitrare), **Montaj** (o filmare lungă: taie pauzele / momente bune, fără muzică, subtitrări, efecte sau Premiere) și **Adaugă Subtitrare** (redenumit din „Video final”, singurul flux cu subtitrări); `montage.py`, `framaflux montage`, API `/api/projects/montage/*` + `/api/projects/{id}/montage/replan`, plan/tablou/raport/verificare dedicate; 13 teste noi.~~ ✅ Butoanele sunt în partea de sus ca meniu, iar montajul dintr-o filmare lungă merge din CLI și din Studio, cu protecții pentru subtitrări/efecte/Premiere.

37. ~~Tranziții în trend opționale, la cerere: pachetul `transitions` în `effects.py` (8 stiluri locale: whip, zoomblur, glitch, lightleak, spin, shake, blur, slide; `auto` cu `seed`; ferestre centrate pe tăieturi/bătaie, fără suprapunere și fără conflict cu zoom punch-in), overlay-uri `#leak`/`#glitch` și animații GSAP pe `#stage` în compoziția HyperFrames, bifă și setări în cardul Studio (dezactivate implicit), flag-uri CLI (`--transitions`, `--transition-style|at|duration|intensity|every|max|seed`), metadate în `/api/defaults`, 5 teste noi.~~ ✅ Dezactivate implicit; randate real toate cele 8 stiluri pe un plan sintetic cu 9 clipuri și verificate pe cadre (fără margini negre, cu resetare corectă după fiecare tranziție).

---

## 16. Glosar

- **BPM** — bătăi pe minut; viteza piesei.
- **Beat grid** — lista momentelor (în secunde) în care cade fiecare bătaie.
- **EDL** — edit decision list; planul care spune ce clip, ce porțiune și unde se pune.
- **LUFS** — unitate de măsurare a volumului perceput; platformele cer aproximativ -14 LUFS.
- **xmeml** — formatul XML de timeline folosit de Final Cut Pro 7, importat și de Premiere.
- **MCP** — protocol prin care un agent AI controlează o aplicație externă.
