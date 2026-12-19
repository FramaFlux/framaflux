# FramaFlux — identitate vizuală

**Black is the stage. Gold is the light.**

---

## 1. Esența brandului

FramaFlux este un instrument de montaj care lucrează rapid și precis, dar se
prezintă ca un studio cinematic. Negrul profund este scena; auriul metalic este
lumina. Nimic nu este colorat degeaba: auriul marchează doar ceea ce contează —
un cadru, o bătaie, un rezultat.

**Tagline:** `Edit video at the speed of thought!`

**Nume:**
- brand: **FramaFlux**
- pachet / CLI: `framaflux`
- alias scurt: `fflux`

---

## 2. Logo-ul

Logo-ul creat de proprietar:
- litera **F** construită din bandă de film, cu perforații pe verticală;
- încadrată într-un **inel auriu** cu reflex luminos;
- gradient metalic cu highlights calde;
- wordmark uppercase, spațiere largă: **FRAMAFLUX**;
- linie subțire aurie sub wordmark;
- tagline centrat, cu literă mică și spațiere aerisită.

### Reguli de utilizare
- Fundal întotdeauna negru sau foarte închis (`#050505`).
- Nu se recolorează în alb, albastru sau alte nuanțe.
- Spațiu liber în jurul logo-ului: minim înălțimea literei F.
- Dimensiune minimă pentru wordmark: 160 px lățime (digital).
- Nu se aplică pe fundal luminos, pattern aglomerat sau imagine cu contrast mare.
- Varianta monocoloră este permisă doar în auriu pe negru.
- Fișierul original se păstrează în `assets/logo.*` (de adăugat de proprietar).

---

## 3. Paletă

| Rol | Hex | Utilizare |
|---|---|---|
| Negru scenă | `#050505` | Fundal principal |
| Negru cald | `#0B0A08` | Suprafețe, carduri |
| Auriu principal | `#D4AF37` | Accente, CTA, linii |
| Auriu lumină | `#F5D76E` | Highlights, hover, focus |
| Auriu highlight | `#FFF1B8` | Strălucire discretă |
| Auriu umbră | `#8C6B1F` | Gradient, separatoare |
| Crem | `#F5F1E8` | Text principal |
| Gri | `#9A9A9A` | Text secundar |
| Eroare | `#E5484D` | Erori |
| Avertisment | `#E0A458` | Atenționări |

### Gradient metalic
```css
linear-gradient(
  135deg,
  #8C6B1F 0%,
  #D4AF37 28%,
  #F5D76E 50%,
  #D4AF37 72%,
  #8C6B1F 100%
);
```

---

## 4. Tipografie

| Rol | Font | Stil |
|---|---|---|
| Wordmark | Montserrat ExtraBold / Michroma | Uppercase, letter-spacing 0.12em |
| Titluri | Montserrat SemiBold | Uppercase pentru secțiuni scurte |
| Text | Inter | 400–500, line-height 1.6 |
| Cod / CLI | JetBrains Mono | 400–500 |

Fallback: `Segoe UI`, `Arial`, `sans-serif`.

### Ierarhie
- H1: 48–72 px, auriu, uppercase.
- H2: 28–36 px, crem, cu linie aurie subțire.
- Body: 16–18 px, crem sau gri.
- Etichete mici: 11–12 px, uppercase, letter-spacing 0.16em, auriu.

---

## 5. Motive grafice

- **Banda de film** cu perforații — metafora cadrelor și a tăieturii.
- **Inelul auriu** — focus, ciclu, „totul se învârte în jurul cadrului”.
- **Linia subțire aurie** — separare elegantă, nu decor încărcat.
- **Glow discret** — numai în jurul elementelor active.
- **Vignetă** — margini întunecate, centru luminos.

---

## 6. Voce și ton

- Precis, calm, încrezător. Ca un editor experimentat, nu ca un robot.
- Propoziții scurte. Verbe la prezent.
- Română pentru interfață și documentație; engleză pentru cod și comenzi.
- Fără exclamări în lanț, fără superlative goale.
- Rezultatele se raportează concret: durată, rezoluție, număr de tăieturi.

---

## 7. Aplicația CLI

- Banner compact: wordmark spațiat + tagline + linie aurie.
- Verificări: `✓` auriu, `✗` roșu, `○` gri.
- Accentele aurii se folosesc pentru rezultat și sfaturi, nu pentru tot textul.
- `NO_COLOR` este respectat; `--no-color` dezactivează explicit culorile.
- Mesaje în română, nume de comenzi în engleză.

---

## 8. Aplicația web / landing

- Fundal negru cu vignetă și glow auriu discret.
- Carduri cu margini fine `rgba(212, 175, 55, 0.18)`.
- Buton principal: gradient auriu, text negru.
- Buton secundar: transparent, bordură aurie, text crem.
- Animații lente (200–400 ms), fără efecte agresive.
- Timeline-ul demonstrativ folosește blocuri aurii pe fundal închis.

---

## 9. Ce evităm

- Albastru corporate, verde neon, gradient roz-violet.
- Umbre mari și blur excesiv.
- Fonturi decorative greu de citit.
- Logo pe fundal alb sau pe fotografii fără tratament.
- Mai mult de două accente aurii într-un ecran.
