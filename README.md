# Mensa-Informationssystem (MIS) v3.1

Automatisierte E-Ink-Speiseplan-Anzeige für das **Studierendenwerk Kassel** auf einem gejailbreakten Kindle (WinterBreak + KUAL) mit zwei wählbaren Betriebsmodi:
1. **Tagesmensa (Zentralmensa Arnold-Bode-Straße):** Täglich wechselnde Anzeige (Mo–Sa + Wochenende).
2. **Abendmensa (Das Moritz, Mo–Fr 17–21 Uhr):** Komplette 5-Tage-Wochenübersicht auf einer Seite (`abendmensa.png`), ab Freitag 21:00 Uhr Übergangsbildschirm (`wochenende.png`).

---

## Architektur

```text
Studierendenwerk Kassel (Zentralmensa + Moritz Abendangebot)
        │  (Scraping mit Retry & Struktur-Validierung: requests + BeautifulSoup)
        ▼
GitHub Actions (.github/workflows/mensa_update.yml auf Branch 'main')
        │  (Trigger: sonntags 05:00 Uhr Europe/Berlin via cron-job.org → workflow_dispatch)
        │  (Unit-Tests → HTML/CSS mit lokaler Outfit-Font → Playwright Chromium 1448×1072
        │   → Überlaufschutz → Pillow 90°-Rotation 1072×1448 + 8-Bit-Graustufen L)
        │  (Fehler-Alerting: automatisches GitHub-Issue bei Fehlschlag + Auto-Close bei Heilung)
        ▼
Orphan-Branch 'images' (immer genau 1 Commit per Force-Push → kein Repo-Wachstum)
        │  https://raw.githubusercontent.com/younesszhour/mensaplan/images/{montag..wochenende,abendmensa}.png
        ▼
Kindle KUAL-Extension (/mnt/us/extensions/mensaplan/mensa.sh, v3.1)
        │  (Modus 'tagesmensa' oder 'abendmensa', atomarer wget-Download, ISC-ntpd, eips, rtcwake ≤ 24h)
```

---

## Verzeichnisstruktur

- `mensa_parser.py` – Scraper, Validator und Playwright/Pillow-Bildgenerator für Zentralmensa & Moritz-Abendmensa
- `assets/fonts/` – Lokal gebündelte Variable-Schriftart `Outfit` (OFL-Lizenz)
- `assets/wochenende_template.png` – Vorlage für `wochenende.png` (`1072×1448`, Graustufen `L`)
- `tests/test_mensa_parser.py` – Unit-Tests für Zentralmensa- & Moritz-Parsing, Filter, Escaping und Struktur-Schutz
- `.github/workflows/mensa_update.yml` – CI/CD-Workflow (Python 3.13, Node-24-Actions `@v7`, Orphan-Push auf `images`, Issue-Alerting)
- `kindle/` – KUAL-Extension v3.1 (`config.xml`, `menu.json`, `mensa.sh`, `mensa_sim.sh`, `bin/launch.sh`, `bin/launch_abend.sh`, `bin/stop.sh`, `bin/show_log.sh`, `bin/launch_sim.sh`)
- `scripts/deploy_kindle.ps1` – Windows-Deployment-Skript auf den per USB verbundenen Kindle (inkl. `LF`-Verifikation, Altlasten-Bereinigung und optionalem Bild-Vorab-Sync)

---

## Betrieb & Wartung

### 1. Wöchentlicher Trigger (`cron-job.org`)
- **Dienst:** `cron-job.org` (*„Mensa Plan Update Trigger“*)
- **Zeitplan:** Jeden Sonntag um **05:00 Uhr (`Europe/Berlin`)** – erzeugt automatisch sowohl die 6 Tagesmensa-Bilder als auch `abendmensa.png` und `wochenende.png`.
- **Ziel-Endpoint:** `POST https://api.github.com/repos/younesszhour/mensaplan/actions/workflows/mensa_update.yml/dispatches` mit Body `{"ref":"main"}`

### 2. Manuelles Auslösen & Tests
```powershell
python -m unittest discover -s tests -v
gh workflow run mensa_update.yml
gh run watch
```

### 3. Kindle aktualisieren (USB angeschlossen)
```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\deploy_kindle.ps1 -TargetDir "D:\extensions\mensaplan" -SyncImages
```

### 4. KUAL-Modi & Anzeigezeiten auf dem Kindle
- **Modus „Tagesmensa starten (Zentralmensa)“:**
  - Mo–Fr ab 15:00 Uhr Wechsel auf Folgetag; Sa ab 15:00 Uhr `wochenende.png`; So ab 06:00 Uhr Download (7 PNGs) + `montag.png`.
- **Modus „Abendmensa starten (Moritz)“:**
  - So ab 06:00 Uhr Download (nur 2 PNGs: `abendmensa.png` + `wochenende.png`) und durchgehende Anzeige von `abendmensa.png` bis **Freitag 21:00 Uhr** (Zwischen-Wakeups alle 24h erfolgen ohne WLAN und ohne E-Ink-Refresh).
  - Ab **Freitag 21:00 Uhr** bis Sonntag 06:00 Uhr Anzeige von `wochenende.png`.
