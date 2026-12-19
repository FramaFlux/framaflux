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
