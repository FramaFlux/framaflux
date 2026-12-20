# Decizii de proiect

Jurnalul deciziilor care schimbă direcția proiectului. Fiecare decizie are un
număr, o dată și un motiv.

| # | Data | Decizie | Motiv |
|---|---|---|---|
| D001 | 2026-12-19 | Proiectul se numește **FramaFlux** | Identitatea creată de proprietar |
| D002 | 2026-12-19 | Paletă negru + auriu, tagline „Edit video at the speed of thought!” | Logo-ul și conceptul vizual |
| D003 | 2026-12-19 | Repo nou, separat de `omnimedia-insights` | Evitarea oricărei interferențe |
| D004 | 2026-12-19 | CLI Python + FFmpeg, local-first | Control precis, fără cloud, ușor de testat |
| D005 | 2026-12-19 | Premiere 2019 primește export FCP7 XML (xmeml) | Serverele MCP cer Premiere 2020+ |
| D006 | 2026-12-19 | Skill-uri OpenCode locale proiectului | Nu afectează alte proiecte |
| D007 | 2026-12-19 | Media nu se urcă pe GitHub | Fișiere mari și drepturi de utilizare |
| D008 | 2026-12-19 | Planul de montaj este JSON, sursă de adevăr | Determinism și editare ușoară |
| D009 | 2026-12-19 | MVP fără efecte; doar tăieturi pe ritm | Livrare rapidă și verificabilă |
| D010 | 2026-12-19 | Planul este pe grilă de cadre (30 fps), tăieturi la ≤ 0,5 cadru de bătaie | Randare exactă, verificabilă la cadru |
| D011 | 2026-12-19 | Randare FFmpeg într-o singură trecere (filtre per segment + concat) | Un singur encode video, fișiere intermediare zero |
| D012 | 2026-12-19 | Loudnorm în două trepte + buclă audio-only de conformare LUFS | Ținta -14 LUFS este atinsă și pe material cu vârfuri mari |
| D013 | 2026-12-19 | Clipurile sunt folosite ciclic, din porțiuni diferite, dacă segmentele depășesc numărul de clipuri | Păstrăm ordinea folderului și tăieturile la 2 bătăi fără a modifica originalele |
| D014 | 2026-12-19 | `render` rulează automat `verify` și scrie `*.verify.json` | Fiecare randare are dovada criteriilor îndeplinite |
| D015 | 2026-12-19 | Repo GitHub privat `FramaFlux/framaflux`, branch `main` | Activare rapidă, fără expunere publică până la decizia de licență |
| D016 | 2026-12-19 | Interfața FramaFlux Studio este un frontend static + API REST FastAPI, în `src/framaflux/studio/` | Aceeași interfață poate rula local acum și pe `framaflux.ro` mai târziu, fără rescriere |
| D017 | 2026-12-19 | Studio are două moduri: `local` (citește foldere de pe calculator) și `cloud` (doar upload; blochează căile locale) | Separare clară între uz local și viitorul serviciu public |
| D018 | 2026-12-19 | Proiectele Studio se salvează în `studio_data/` (ignorat de Git), câte un folder per proiect | Persistență simplă, fără bază de date pentru MVP; migrabil la cloud |
| D019 | 2026-12-19 | GitHub Pages rămâne neactivat până la decizia de vizibilitate: planul Free nu permite Pages pe repo privat | Pagina `docs/index.html` este pregătită; publicarea necesită repo public sau plan plătit |
| D020 | 2026-12-19 | Randarea în Studio rulează în fir de execuție separat, cu stare salvată (`rendering`/`done`/`error`) și reluare sigură după repornire | Browserul primește progres prin polling; un job întrerupt este marcat clar, nu rămâne blocat |
| D021 | 2026-12-20 | Repository-ul devine **public**, iar GitHub Pages este activat din `main` / `docs/` la <https://framaflux.github.io/framaflux/> | Decizia proprietarului: interfața/prezentarea să fie vizibilă pe GitHub până la lansarea `framaflux.ro`; planul Free nu permite Pages pe repo privat. Media rămâne exclusă din Git |
| D022 | 2026-12-20 | În Studio (modul local), piesa audio poate fi lăsată goală (se alege singura piesă din folder), dată ca nume de fișier sau ca nume normalizat Unicode | Utilizatorul nu trebuie să copieze calea completă; diacriticele românești și spațiile din nume nu mai blochează crearea proiectului |
| D023 | 2026-12-20 | Tăieturile implicite sunt alese de muzică (programare dinamică pe accent, schimbare și energie; intervale variate 2–8 bătăi), fiecare clip folosește fereastra cea mai interesantă (fără început/final), iar ordinea clipurilor este cronologică după ora filmării din metadate | Ritmul nu mai vine dintr-o grilă fixă; cadrele alese evită startul/sfârșitul plictisitor; ordinea reflectă povestea reală (ex. sosirea copiilor înainte de cântat). Ritmul fix și ordinea din folder rămân opțiuni |
| D024 | 2026-12-20 | Exportul Premiere este FCP7 XML (xmeml v4) generat direct din plan, fără randare: o pistă video cu segmentele planului pe grid-ul de cadre, o pistă audio stereo cu piesa originală tăiată la durata montajului, marcatoare pe secvență la fiecare tăietură (motivul muzical + saliența); căi `file://localhost/` URL-encodate către originalele neatinse; disponibil din CLI (`export-premiere`) și Studio (`GET /api/projects/{id}/premiere.xml`, buton „Export Premiere XML”) | Premiere Pro CC 2019 nu are MCP (cere 2020+), iar XML-ul păstrează un timeline editabil identic cu planul JSON; originalele rămân pe loc. Loudness-ul și fade-out-ul rămân doar în MP4-ul randat |
| D025 | 2026-12-20 | Exportul Premiere păstrează sunetul original al fiecărui clip pe o a doua pistă audio stereo (A2), aliniat sub segmentul video, cu clipitem-urile dezactivate (pe mute) și fără legătură cu video; piesa rămâne pe A1. Fișierele stereo folosesc perechea „explodată” L/R proprie Premiere (`premiereTrackType="Stereo"`, `currentExplodedTrackIndex` 0/1, `outputchannelindex` 1/2, link doar între L și R); cele mono folosesc doar canalul stâng (`premiereChannelType="mono"`). Numărul de canale și sample rate-ul se află cu ffprobe (în paralel, cu cache); clipurile fără audio sunt sărite | Utilizatorul a semnalat că sunetul original lipsea din timeline și vrea să poată alege ce păstrează (ex. urarea copiilor) activând doar anumite clipuri, fără să atingă originalele sau MP4-ul. `<enabled>FALSE</enabled>` pe clipitem (nu pe pistă) face fiecare tăietură audio mutabilă individual, iar lipsa legăturii cu video permite activarea sunetului fără oprirea imaginii |
