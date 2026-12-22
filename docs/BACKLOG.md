# Backlog

Idei și îmbunătățiri care nu intră în etapa curentă. Le discutăm la începutul
următoarei etape, nu în mijlocul unei randări.

## Produs
- [ ] Preview web al planului, cu timeline vizual.
- [ ] Alegerea automată a celui mai bun moment din fiecare clip (focus, mișcare).
- [ ] Excluderi manuale (`exclude.txt`) pentru clipuri nepotrivite.
- [ ] Mod „vertical 9:16” cu reframing inteligent.
- [x] Titluri/hook-uri animate la începutul montajului. ✅ E5
- [x] Subtitrări karaoke cu evidențierea cuvântului rostit. ✅ E4
- [ ] Detectarea secțiunilor piesei (intro, drop, final) pentru montaj pe faze.
- [ ] Export pentru DaVinci Resolve și Final Cut Pro.
- [ ] Integrare MCP cu Premiere 2025+.
- [ ] Descărcare B-roll/muzică cu yt-dlp.
- [ ] Publicare pe YouTube/TikTok/Reels (opțional, cu confirmare).
- [ ] Publicarea modului cloud pe framaflux.ro (găzduire, HTTPS, backup, limite de cont).

## Simplificare pentru utilizator
- [x] O singură comandă `framaflux auto "<folder>" --music "<piesa>"` care face plan → raport → randare → verificare (efectele și subtitrările sunt opt-in: `--effects`, `--subtitles`). ✅ implementată
- [ ] Fără scripturi `.bat`/`.cmd` în repo (declanșează euristici de antivirus): launcherul devine opțiune Python (`framaflux studio --background`).
- [ ] Extras de instalare `all` (sau `framaflux setup`) care instalează tot ce e nevoie dintr-o dată.
- [ ] Ghid scurt de instalare pe un calculator nou (clone → venv → setup → studio).
- [ ] Deploy pe `framaflux.ro` (Docker + CI) ca utilizatorul final să nu instaleze nimic.

## Tehnic
- [ ] Cache pentru analiza audio și metadata clipurilor.
- [ ] Procesare paralelă a clipurilor.
- [ ] Proxy-uri pentru laptopuri slabe.
- [ ] Teste de integrare cu clipuri sintetice și metronom.
- [ ] CI GitHub Actions pentru lint + teste.
- [ ] Împachetare ca executabil standalone (PyInstaller).
- [ ] Suport pentru mai multe piste audio (voce + muzică).
- [ ] Rezolvare automată a rotației și a fps-urilor diferite.
