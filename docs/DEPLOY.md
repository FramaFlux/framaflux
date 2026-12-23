# Deploy și acces de pe telefon

Aceeași aplicație rulează pe calculator (mod `local`) sau pe un server
(mod `cloud`). Telefonul are nevoie doar de un browser.

## A. Aproape de calculator (aceeași rețea Wi-Fi)

1. Pe calculator:
   ```powershell
   cd "C:\Users\super.man\Documents\Editare Video cu AI"
   .venv\Scripts\framaflux.exe studio --host 0.0.0.0
   ```
   Comanda afișează adresa din rețeaua locală, ex. `http://10.1.11.140:8765/`.
2. Pe telefon, în browser, deschide acea adresă (telefonul și calculatorul în
   aceeași rețea).
3. Dacă nu se deschide:
   - pune rețeaua Wi-Fi pe **Private** (Setări → Network & Internet → Wi-Fi →
     rețeaua ta → Network profile: Private);
   - la primul prompt al Windows Firewall alege **Allow access**;
   - verifică că telefonul e pe Wi-Fi, nu pe date mobile.
4. Pe telefon folosește tabul **Încarcă** (fișierele le alegi din galerie);
   modul cu cale de folder merge doar de pe calculator.

## B. Departe de calculator

Serverul trebuie să fie accesibil din altă rețea. Două variante:

### B1. Tailscale (rapid, fără server) - recomandat pentru început

1. Instalezi [Tailscale](https://tailscale.com) pe calculator și pe telefon,
   intri cu același cont pe amândouă.
2. Pornești Studio cu `--host 0.0.0.0` (ca la A).
3. Pe telefon deschizi IP-ul Tailscale al calculatorului
   (ex. `http://100.101.102.103:8765/`), din orice rețea ai fi.

Calculatorul trebuie să fie pornit.
Notă: în modul local nu există autentificare - Tailscale limitează accesul la
dispozitivele din contul tău, dar nu expune serverul public.

### B2. Server propriu / framaflux.ro (mereu disponibil)

Ai nevoie de un server (VPS) cu Linux, Docker și un domeniu.

```bash
# pe server, o singură dată
git clone https://github.com/FramaFlux/framaflux.git
cd framaflux
docker compose up -d --build
```

Se deschide `http://<ip-server>:8765/`; acolo creezi cont (modul `cloud` are
conturi, izolare pe cont și coadă de randare). Pentru HTTPS, pune Caddy sau
nginx în față pe portul 443 și lasă 8765 doar pe localhost.

Datele (conturi, proiecte, stil învățat) sunt în `studio_data/` - fă backup la
acel folder.

> Docker nu este instalat pe acest calculator, deci `Dockerfile` și
> `docker-compose.yml` nu au fost rulate local. Pe server, `docker compose up`
> construiește imaginea cu FFmpeg inclus.

## C. Domeniul tău: fujestudio.ro pe VPS la Hostinger

Da, îl putem folosi. Recomandarea: **un subdomeniu** (ex. `montaj.fujestudio.ro`),
ca să nu oprești site-ul care rulează deja pe `www.fujestudio.ro`.

1. **Ia datele serverului**: panoul Hostinger → VPS → IP, utilizator (`root`) și
   parola / cheia SSH.
2. **DNS**: Hostinger → Domenii → `fujestudio.ro` → DNS → adaugă un record
   `A` pentru `montaj` către IP-ul VPS-ului. (Doar dacă ai ales subdomeniu.)
3. **Conectează-te**: `ssh root@<ip-vps>`
4. **Docker pe server** (o singură dată):
   ```bash
   curl -fsSL https://get.docker.com | sh
   ```
5. **Deschide porturile 80 și 443** (dacă serverul are firewall):
   ```bash
   ufw allow 22/tcp && ufw allow 80/tcp && ufw allow 443/tcp && ufw --force enable
   ```
6. **Adu proiectul și pornește-l**:
   ```bash
   git clone https://github.com/FramaFlux/framaflux.git /opt/framaflux
   cd /opt/framaflux
   DOMAIN=montaj.fujestudio.ro docker compose -f docker-compose.prod.yml up -d --build
   ```
7. Deschide `https://montaj.fujestudio.ro/` → creează cont → încarcă clipurile
   din telefon → plan → randare. Caddy ia certificatul HTTPS automat.

Observații:
- Pe `www.fujestudio.ro` rulează deja ceva: dacă vrei FramaFlux chiar acolo, oprește
  întâi site-ul existent (Caddy nu poate lua porturile 80/443 ocupate). Subdomeniul evită problema.
- Un VPS mic (2 vCPU / 4 GB) merge pentru montaje scurte; pentru 4K sunt bune 4+ vCPU și 8 GB RAM.
- Backup: `tar czf backup.tgz studio_data style` (conturi, proiecte, stilul învățat).
- Pe server randarea e în coadă, un job odată (`FRAMAFLUX_CLOUD_RENDER_SLOTS`).

## D. Ce alegi

| Situație | Varianta |
|---|---|
| Ești lângă calculator | A (rețea locală) |
| Ești plecat, dar calculatorul e pornit | B1 (Tailscale) |
| Vrei acces oricând, de pe orice dispozitiv | B2 / C (server cu domeniu) |
