# Mensa-Informationssystem (MIS) v3.0

Automatisierte E-Ink-Speiseplan-Anzeige für die **Zentralmensa Arnold-Bode-Straße (Studierendenwerk Kassel)** auf einem gejailbreakten Kindle (WinterBreak + KUAL).

---

## Architektur

```text
Studierendenwerk Kassel (Website)
        │  (Scraping mit Retry & Struktur-Validierung: requests + BeautifulSoup)
        ▼
GitHub Actions (.github/workflows/mensa_update.yml auf Branch 'main')
        │  (Trigger: sonntags 05:00 Uhr Europe/Berlin via cron-job.org → workflow_dispatch)
        │  (Unit-Tests → HTML/CSS mit lokaler Outfit-Font → Playwright Chromium 1448×1072
        │   → Überlaufschutz → Pillow 90°-Rotation 1072×1448 + 8-Bit-Graustufen L)
        │  (Fehler-Alerting: automatisches GitHub-Issue bei Fehlschlag + Auto-Close bei Heilung)
        ▼
Orphan-Branch 'images' (immer genau 1 Commit per Force-Push → kein Repo-Wachstum)
        │  https://raw.githubusercontent.com/younesszhour/mensaplan/images/{montag..wochenende}.png
        ▼
Kindle KUAL-Extension (/mnt/us/extensions/mensaplan/mensa.sh, v3.0)
        │  (Atomarer wget-Download, ISC-ntpd-Zeitabgleich, eips-Anzeige, rtcwake-Tiefschlaf)
```

---

## Verzeichnisstruktur

- `mensa_parser.py` – Scraper, Validator und Playwright/Pillow-Bildgenerator
- `assets/fonts/` – Lokal gebündelte Variable-Schriftart `Outfit` (OFL-Lizenz, kein Google-Fonts-CDN zur Laufzeit)
- `assets/wochenende_template.png` – Vorlage für `wochenende.png` (`1072×1448`, Graustufen `L`)
- `tests/test_mensa_parser.py` – Unit-Tests für HTML-Parsing, Stationsfilter, Textbereinigung, Escaping und 0-Gerichte-Schutz
- `.github/workflows/mensa_update.yml` – CI/CD-Workflow (Python 3.13, Node-24-Actions `@v7`, Orphan-Push auf `images`, Issue-Alerting)
- `kindle/` – KUAL-Extension v3.0 (`config.xml`, `menu.json`, `mensa.sh`, `mensa_sim.sh`, `bin/*.sh`)
- `scripts/deploy_kindle.ps1` – Windows-Deployment-Skript auf den per USB verbundenen Kindle (inkl. `LF`-Verifikation, Altlasten-Bereinigung und optionalem Bild-Vorab-Sync)

---

## Betrieb & Wartung

### 1. Wöchentlicher Trigger (`cron-job.org`)
- **Dienst:** `cron-job.org` (*„Mensa Plan Update Trigger“*)
- **Zeitplan:** Jeden Sonntag um **05:00 Uhr (`Europe/Berlin`)**
- **Ziel-Endpoint:** `POST https://api.github.com/repos/younesszhour/mensaplan/actions/workflows/mensa_update.yml/dispatches` mit Body `{"ref":"main"}`
- **Wichtig:** Der Dateiname `.github/workflows/mensa_update.yml` und der Branch `main` dürfen nicht umbenannt werden, ohne den Cronjob anzupassen. Das hinterlegte GitHub Personal Access Token (Fine-Grained PAT mit `Actions: Read and write` auf dieses Repo) regelmäßig auf Ablaufdatum prüfen.

### 2. Manuelles Auslösen & Tests
```powershell
# Unit-Tests lokal ausführen
python -m unittest discover -s tests -v

# Workflow auf GitHub manuell starten und beobachten
gh workflow run mensa_update.yml
gh run watch
```

### 3. Kindle aktualisieren (USB angeschlossen)
```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\deploy_kindle.ps1 -TargetDir "D:\extensions\mensaplan" -SyncImages
```

### 4. Anzeige- & Schlafzeiten auf dem Kindle
- **Mo–Fr ab 15:00 Uhr:** Wechsel auf das Bild des Folgetags (`dienstag.png`–`samstag.png`)
- **Sa ab 15:00 Uhr:** Wechsel auf `wochenende.png`, Tiefschlaf bis Sonntag 06:00 Uhr
- **So ab 06:00 Uhr:** WLAN-Download aller 7 PNGs + NTP-Zeitabgleich + Anzeige von `montag.png`, anschließend Tiefschlaf direkt bis Montag 15:00 Uhr (bei Offline-Fehler: stündlicher Retry bis 15:00 Uhr, danach automatischer Tages-Retry beim nächsten 15:00-Wechsel)
- **Vorzeitiges Aufwachen (Power-Button / USB):** Beendet das Skript kontrolliert und stellt das Kindle-GUI (`cvm` / `blanket`) über `trap cleanup` wieder her.
