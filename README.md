# DevRoom 🎮📌

**DevRoom** je spletna platforma za indie razvijalce iger in igralce – nekakšen *»Pinterest za indie game dev skupnost«*.

## Čemu je namenjen?
Razvijalci lahko na platformi delijo vizualni napredek svojih iger (koncepte, skice, *pixel art* in posnetke uporabniških vmesnikov), igralci in drugi ustvarjalci pa lahko ideje raziskujejo, jih shranjujejo na svoje tematske table (*boards*), ocenjujejo igre ter puščajo natančne povratne informacije na točno določenih mestih na sliki.

### Glavne funkcionalnosti
* **Objava iger in pinov:** Deljenje slik in GIF-ov igralnih konceptov z oznakami.
* **Tematske table (*Boards*):** Shranjevanje in organiziranje zanimivih pinov v lastne zbirke.
* **Prostorski komentarji:** Dodajanje komentarjev na točno določene koordinate `(x, y)` na sliki in razprava v nitih.
* **Ocene in mnenja:** Ocenjevanje iger (1–5) z izpostavljenimi prednostmi in slabostmi.
* **Glasovanje skupnosti:** Označevanje najbolj koristnih komentarjev s »palcem gor«.

## Tehnologije
Aplikacija je zasnovana na preprostem in zanesljivem spletnem skladu:
* **Zaledni del (Backend):** Python, Flask in Gunicorn
* **Podatkovna baza:** PostgreSQL
* **Predpomnilnik in seje:** Redis