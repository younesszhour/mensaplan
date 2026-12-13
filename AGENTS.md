# AGENTS.md – Technischer Projektkontext (MIS v3.0)

Verbindlicher technischer Kontext für KI-Assistenten bei Weiterentwicklungen am **Mensa-Informationssystem (MIS)**.

---

## 1. Systemarchitektur & Datenfluss

1. **Datenquelle:** `https://www.studierendenwerk-kassel.de/speiseplaene/zentralmensa-arnold-bode-strasse` (kein funktionierender OpenMensa-Feed für Standort ID `2101` vorhanden – direktes HTML-Scraping ist erforderlich).
2. **Generator (`mensa_parser.py`):**
   - Parst `div.tab_<Wochentag>` (`Montag`–`Samstag`), liest das Tagesdatum aus `<h2>` (z. B. `14.12.`) und extrahiert ausschließlich reguläre Tagesgerichte (`Essen 1`, `Essen 2`, `Essen 3` über `.item_head` / `li.tab_<Wochentag>`). Dauerstationen (`Salate`, `noodle do`, etc.) werden herausgefiltert.
   - **0-Gerichte-Schutz (`validate_week_menu`):** Bricht mit Fehler ab, falls 0 Gerichte gefunden werden und kein expliziter Schließungshinweis im HTML steht (verhindert stilles Überschreiben bei Website-Relaunch).
   - **Rendering:** Eine gemeinsame Headless-Chromium-Instanz (`1448×1072`) mit lokal als Base64 eingebetteter Variable-Font `Outfit` (`assets/fonts/*.woff2`), automatischem JS-Überlaufschutz ab Container-Überlauf (`52px` → min. `34px`) und Datumsanzeige im Footer (`ZENTRALMENSA · DD.MM.`). Anschließend Pillow-Rotation um `90°` auf `1072×1448` und Konvertierung nach 8-Bit-Graustufen (`L`).
3. **CI & Auslieferung (`.github/workflows/mensa_update.yml`):**
   - Wird jeden Sonntag um **05:00 Uhr `Europe/Berlin`** extern über **`cron-job.org`** per `workflow_dispatch` ausgelöst. Dateiname (`mensa_update.yml`) und Branch (`main`) sind deshalb feste Schnittstellen.
   - Publiziert die 7 PNGs (`montag.png`–`wochenende.png`) sowie `meta.json` per Force-Push als Einzel-Commit auf den Orphan-Branch **`images`** (`raw.githubusercontent.com/younesszhour/mensaplan/images/*.png`). Auf `main` werden keine generierten Bilder committet.
   - Öffnet/aktualisiert bei Fehlschlag automatisch ein GitHub-Issue (`[Alert] Mensa-Speiseplan-Update fehlgeschlagen`) und schließt es beim nächsten erfolgreichen Lauf.
4. **Kindle-Client (`kindle/`):**
   - KUAL-Extension v3.0 unter `/mnt/us/extensions/mensaplan`.
   - Nutzt **ISC `ntpd`** (nicht BusyBox `ntpd`!): Zeitabgleich zwingend über temporäre Konfigurationsdatei (`ntpd -q -g -c /tmp/mensa_ntp.conf`), niemals `-p <host>` verwenden (`-p` ist bei ISC `ntpd` das PID-File!).
   - Nutzt **BusyBox `wget`**: Nur getestete BusyBox-kompatible Flags (`--user-agent`, `--timeout`, `--tries`, `--no-check-certificate`, `-O`) verwenden und immer atomar über `.tmp`-Dateien mit Größenprüfung (`> 1024` Bytes) herunterladen.

---

## 2. Zwingende Arbeitsregeln

- **Unix-Zeilenenden (`LF`) für Kindle-Dateien:** Alle Dateien in `kindle/` (insbesondere `*.sh`, `config.xml`, `menu.json`) müssen zwingend mit `LF` (ohne `CR` und ohne UTF-8-BOM) gespeichert und auf den Kindle übertragen werden. Zum Ausrollen auf einen angeschlossenen Kindle immer `scripts/deploy_kindle.ps1` verwenden.
- **Keine sensiblen Daten committen:** Das Repository `younesszhour/mensaplan` ist öffentlich. Keine Kindle-Laufzeitlogs (`log.txt` enthält lokale WLAN-IPs), lokalen Benutzerpfade oder Tokens ins Repo aufnehmen.
- **Tests vor Push ausführen:** Vor Änderungen am Parser oder HTML-Template `python -m unittest discover -s tests -v` ausführen und bei HTML-Änderungen `tests/test_mensa_parser.py` erweitern.
