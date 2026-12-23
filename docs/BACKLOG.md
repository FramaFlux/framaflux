# Backlog

Idei și îmbunătățiri care nu intră în etapa curentă. Le discutăm la începutul
următoarei etape, nu în mijlocul unei randări.

## Produs
- [ ] Reframing inteligent pe 9:16 (urmărirea subiectului când cropul e prea agresiv).
- [ ] Detectarea secțiunilor piesei (intro, drop, final) pentru montaj pe faze.
- [ ] Excluderi manuale (`exclude.txt`) pentru clipuri nepotrivite.
- [ ] Preview web al planului, cu timeline vizual.
- [ ] Export pentru DaVinci Resolve și Final Cut Pro.
- [ ] Integrare MCP cu Premiere 2025+.
- [ ] Descărcare B-roll/muzică cu yt-dlp.
- [ ] Voce (TTS) pentru voiceover: local (Kokoro/Piper) sau Edge TTS.
- [ ] Publicare pe YouTube/TikTok/Reels (opțional, cu confirmare).
- [ ] Publicarea modului cloud pe framaflux.ro (găzduire, HTTPS, backup, limite de cont).

## Simplificare pentru utilizator
- [ ] Fără scripturi `.bat`/`.cmd` în repo (declanșează euristici de antivirus): launcherul devine opțiune Python (`framaflux studio --background`).
- [ ] Extras de instalare `all` (sau `framaflux setup`) care instalează tot ce e nevoie dintr-o dată.
- [ ] Ghid scurt de instalare pe un calculator nou (clone → venv → setup → studio).
- [ ] Deploy pe `framaflux.ro` (Docker + CI) ca utilizatorul final să nu instaleze nimic.

## Tehnic
- [ ] Cache pentru analiza audio și metadata clipurilor.
- [ ] Procesare paralelă a clipurilor.
- [ ] Proxy-uri pentru laptopuri slabe.
- [ ] CI GitHub Actions pentru lint + teste.
- [ ] Împachetare ca executabil standalone (PyInstaller).
- [ ] Suport pentru mai multe piste audio (voce + muzică).
- [ ] Rezolvare automată a rotației și a fps-urilor diferite.
