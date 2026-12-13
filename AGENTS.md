# AGENTS.md – Technischer Projektkontext (MIS v3.1)

Verbindlicher technischer Kontext für KI-Assistenten bei Weiterentwicklungen am **Mensa-Informationssystem (MIS)**.

---

## 1. Systemarchitektur & Datenfluss

1. **Datenquellen (direktes HTML-Scraping via TYPO3 `tx-stw-mensa`):**
   - **Tagesmensa (Zentralmensa):** `https://www.studierendenwerk-kassel.de/speiseplaene/zentralmensa-arnold-bode-strasse` (OpenMensa ID `2101` liefert keine Daten).
   - **Abendmensa (Das Moritz, Mo–Fr 17–21 Uhr):** `https://www.studierendenwerk-kassel.de/nc/mensahoppergoesmoritz`.
2. **Generator (`mensa_parser.py`):**
   - **Tagesmensa:** Parst `div.tab_<Wochentag>` (`Montag`–`Samstag`), extrahiert Tagesdatum (`DD.MM.`) und Hauptgerichte (`ESSEN 1`–`ESSEN 3`), filtert Dauerstationen (`Salate`, `noodle do`). Bricht bei 0 Gerichten ohne Schließungshinweis ab (`validate_week_menu`).
   - **Abendmensa (Moritz):** Parst `div.speiseplan-moritz` → `.moritz-card__body` (überspringt `moritz-card--image`, entfernt eingebettete `<sup>`-Zusatzstoffe aus `.moritz-card__desc`) und erzeugt ein 1-Seiten-Wochenlayout (`abendmensa.png`, Header `MORITZ`, zentrierte `MO`–`FR`-Spalte in `#e5e5e5`, CAPS-Titel ohne Doppelpunkt, Footer `ABENDMENSA · DD.MM. – DD.MM.`, 3-stufiger Umbruch-/Überlaufschutz mit `flex: 1 1 0`, `31→28px`-Retter und `text-wrap: balance`). `validate_moritz_menu` erlaubt 0 Karten in Ferienpausen, bricht aber ab, wenn `div.speiseplan-moritz` fehlt.
   - **Rendering:** Eine gemeinsame Headless-Chromium-Instanz (`1448×1072`) mit lokal als Base64 eingebetteter Variable-Font `Outfit` (`assets/fonts/*.woff2`), JS-Überlaufschutz und anschließender Pillow-Rotation um `90°` (`1072×1448`, 8-Bit-Graustufen `L`).
3. **CI & Auslieferung (`.github/workflows/mensa_update.yml`):**
   - Extern ausgelöst jeden Sonntag um **05:00 Uhr `Europe/Berlin`** über **`cron-job.org`** (`workflow_dispatch`). Dateiname (`mensa_update.yml`) und Branch (`main`) sind feste Schnittstellen.
   - Publiziert alle 8 PNGs (`montag.png`–`samstag.png`, `wochenende.png`, `abendmensa.png`) sowie `meta.json` als Einzel-Commit per Force-Push auf den Orphan-Branch **`images`**.
   - Automatisches GitHub-Issue-Alerting bei Fehler + Auto-Close bei erfolgreichem Folgelauf.
4. **Kindle-Client (`kindle/`, v3.1):**
   - KUAL-Extension unter `/mnt/us/extensions/mensaplan`.
   - `mensa.sh` unterstützt zwei Modi über `$1`: `tagesmensa` (`bin/launch.sh`) und `abendmensa` (`bin/launch_abend.sh`).
   - Im Modus `abendmensa` werden nur `abendmensa.png` + `wochenende.png` geladen; Anzeige von So 06:00 bis Fr 21:00 Uhr ist `abendmensa.png`, von Fr 21:00 bis So 06:00 Uhr `wochenende.png`.
   - `rtcwake`-Intervalle sind auf max. **24 Stunden (`MAX_RTC_SLEEP=86400`)** begrenzt; bei unverändertem Zielbild wird `eips` übersprungen (kein unnötiger E-Ink-Flash).
   - Nutzt **ISC `ntpd`** (`ntpd -q -g -c /tmp/mensa_ntp.conf`, niemals `-p` verwenden!) und atomare **BusyBox-`wget`**-Downloads über `.tmp`-Dateien.

---

## 2. Zwingende Arbeitsregeln

- **Unix-Zeilenenden (`LF`) für Kindle-Dateien:** Alle Dateien in `kindle/` (`*.sh`, `config.xml`, `menu.json`) müssen zwingend mit `LF` (ohne `CR` und ohne UTF-8-BOM) gespeichert werden. Deployment immer über `scripts/deploy_kindle.ps1`.
- **Keine sensiblen Daten committen:** `younesszhour/mensaplan` ist öffentlich (keine `log.txt`, lokalen Pfade oder Tokens committen).
- **Tests vor Push ausführen:** `python -m unittest discover -s tests -v`.
