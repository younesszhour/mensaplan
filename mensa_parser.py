from __future__ import annotations

import argparse
import base64
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import html
import io
import json
import os
from pathlib import Path
import re
import shutil
import sys
from typing import TYPE_CHECKING, Any, Mapping

from bs4 import BeautifulSoup
from PIL import Image
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

if TYPE_CHECKING:
    from playwright.sync_api import Page

# --- KONFIGURATION ---
MENSA_URL = "https://www.studierendenwerk-kassel.de/speiseplaene/zentralmensa-arnold-bode-strasse"
ROOT_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT_DIR = ROOT_DIR / "images"
FONTS_DIR = ROOT_DIR / "assets" / "fonts"
WEEKEND_TEMPLATE_PATH = ROOT_DIR / "assets" / "wochenende_template.png"

VIEWPORT_WIDTH = 1448
VIEWPORT_HEIGHT = 1072
MAX_DISHES_PER_DAY = 3

DAYS_MAPPING: dict[str, str] = {
    "Montag": "montag.png",
    "Dienstag": "dienstag.png",
    "Mittwoch": "mittwoch.png",
    "Donnerstag": "donnerstag.png",
    "Freitag": "freitag.png",
    "Samstag": "samstag.png",
}

DAY_METRICS: dict[str, dict[str, int]] = {
    "Montag": {"size": 240, "top": -15, "left": -10},
    "Dienstag": {"size": 230, "top": -14, "left": -10},
    "Mittwoch": {"size": 230, "top": -14, "left": -10},
    "Donnerstag": {"size": 200, "top": -12, "left": -9},
    "Freitag": {"size": 240, "top": -15, "left": -10},
    "Samstag": {"size": 240, "top": -15, "left": -10},
}

# Erkennt Hauptgerichte wie "Essen 1", "Essen 2", "Essen 3" (bzw. historisch "Essen A/B/C")
MAIN_MEAL_HEADING_RE = re.compile(r"^(Essen\s+(?:[1-9]|[A-Z]))\b", re.IGNORECASE)

# Dauerstationen, die nicht als Tagesgericht angezeigt werden sollen
STATIC_STATION_KEYWORDS = (
    "salat",
    "noodle",
    "nudeltheke",
    "nudelbar",
    "beilage",
    "dessert",
)

# Entfernt nur echte Zusatzstoff-/Allergenklammern wie "(1, 3, 30a)" oder "(V 30, 38)",
# lässt aber normale Beschreibungen wie "(ohne Speck)" unberührt.
ADDITIVE_PARENS_RE = re.compile(
    r"\s*\(\s*(?:[VFRSGL]|Kn|Lab|Alk|\d+[a-z]?)(?:\s*,\s*(?:[VFRSGL]|Kn|Lab|Alk|\d+[a-z]?))*\s*\)"
)
REDUNDANT_SIDEDISH_RE = re.compile(
    r",?\s*dazu eine frei wählbare Beilage aus der Vitrine",
    re.IGNORECASE,
)
DATE_EXTRACT_RE = re.compile(r"\b(\d{1,2}\.\d{1,2}\.(?:\d{2,4})?)")

CLOSURE_KEYWORDS = (
    "mensa geschlossen",
    "geschlossen",
    "betriebsferien",
    "weihnachtspause",
    "schließzeit",
    "feiertag",
    "keine speisepläne",
)

FIT_CONTENT_JS = """
async () => {
    await document.fonts.ready;
    const content = document.querySelector('.content');
    const meals = Array.from(document.querySelectorAll('.meal-text'));
    if (!content || meals.length === 0) {
        return { fontSize: 52, scaled: false };
    }
    let size = 52;
    let scaled = false;
    while (content.scrollHeight > content.clientHeight && size > 34) {
        size -= 2;
        scaled = true;
        for (const el of meals) {
            el.style.fontSize = size + 'px';
        }
    }
    return { fontSize: size, scaled };
}
"""


@dataclass
class Dish:
    category: str
    meal: str


@dataclass
class DayMenu:
    day_name: str
    date_label: str = ""
    dishes: list[Dish] = field(default_factory=list)


def load_embedded_font_css(fonts_dir: Path = FONTS_DIR) -> str:
    """Lädt die lokal gebündelte Outfit-Schriftart als Base64-@font-face-CSS (offline & deterministisch)."""
    subsets = [
        (
            "Outfit-Variable-latin-ext.woff2",
            "U+0100-02BA, U+02BD-02C5, U+02C7-02CC, U+02CE-02D7, U+02DD-02FF, U+0304, U+0308, "
            "U+0329, U+1D00-1DBF, U+1E00-1E9F, U+1EF2-1EFF, U+2020, U+20A0-20AB, U+20AD-20C4, "
            "U+2113, U+2C60-2C7F, U+A720-A7FF",
        ),
        (
            "Outfit-Variable-latin.woff2",
            "U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+0304, "
            "U+0308, U+0329, U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, "
            "U+FEFF, U+FFFD",
        ),
    ]
    rules: list[str] = []
    for filename, unicode_range in subsets:
        font_path = fonts_dir / filename
        if not font_path.is_file():
            raise FileNotFoundError(f"Gebündelte Schriftdatei fehlt: {font_path}")
        b64 = base64.b64encode(font_path.read_bytes()).decode("ascii")
        rules.append(
            f"""
            @font-face {{
                font-family: 'Outfit';
                font-style: normal;
                font-weight: 300 800;
                src: url('data:font/woff2;base64,{b64}') format('woff2');
                unicode-range: {unicode_range};
            }}
            """
        )
    return "\n".join(rules)


def fetch_mensa_html(url: str = MENSA_URL, timeout: int = 15) -> str:
    """Ruft die Speiseplan-Webseite mit automatischem Retry bei transienten Fehlern ab."""
    session = requests.Session()
    retry = Retry(
        total=3,
        connect=3,
        read=3,
        backoff_factor=1.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET"]),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
    }
    response = session.get(url, headers=headers, timeout=timeout)
    response.raise_for_status()
    if not response.encoding or response.encoding.lower() == "iso-8859-1":
        response.encoding = "utf-8"
    return response.text


def clean_meal_text(raw_text: str) -> str:
    """Bereinigt Zusatzstoffklammern, Standard-Beilagenhinweise und Mehrfach-Leerzeichen."""
    collapsed = " ".join(raw_text.split())
    cleaned = ADDITIVE_PARENS_RE.sub("", collapsed)
    cleaned = REDUNDANT_SIDEDISH_RE.sub("", cleaned)
    return " ".join(cleaned.split()).strip(" ,")


def _extract_date_label(day_div, day_name: str) -> str:
    """Extrahiert das Tagesdatum (z. B. '14.12.') aus der Tagesüberschrift in div.tab_<Tag>."""
    for heading in day_div.find_all(["h2", "h3", "h4"], recursive=False):
        txt = " ".join(heading.get_text(" ", strip=True).split())
        if day_name.lower() in txt.lower():
            match = DATE_EXTRACT_RE.search(txt)
            if match:
                return match.group(1)
    return ""


def _classify_heading(item, day_name: str) -> str | None:
    """
    Prüft, ob ein <li>-Eintrag ein anzuzeigendes Tagesgericht ist, und gibt das Label zurück
    (z. B. 'ESSEN 1', 'ESSEN 2', 'ESSEN 3') oder None für Dauerstationen (Salate, noodle do, ...).
    """
    headline = item.find(class_="item_head") or item.find(["h3", "h4", "h5"])
    raw_head = " ".join(headline.get_text(" ", strip=True).split()) if headline else ""
    lower_head = raw_head.lower()

    if any(kw in lower_head for kw in STATIC_STATION_KEYWORDS):
        return None

    match = MAIN_MEAL_HEADING_RE.match(raw_head)
    if match:
        return " ".join(match.group(1).upper().split())

    # Fallback für echte Aktions-/Tagesgerichte, die im HTML mit li.tab_<Wochentag> markiert sind
    li_classes = item.get("class") or []
    if f"tab_{day_name}" in li_classes and raw_head:
        # Entferne nachgelagerte Ernährungszusätze wie "(Vegan)" / "(Fleischlos)"
        base = re.sub(r"\s*\((?:vegan|fleischlos|vegetarisch)\)\s*$", "", raw_head, flags=re.IGNORECASE)
        return " ".join(base.upper().split()) or "ESSEN"

    return None


def parse_week_menu(html_text: str) -> dict[str, DayMenu]:
    """Parst den HTML-Quelltext der Zentralmensa für Montag bis Samstag."""
    soup = BeautifulSoup(html_text, "html.parser")
    week_menu: dict[str, DayMenu] = {}

    for day_name in DAYS_MAPPING:
        day_div = soup.find("div", class_=f"tab_{day_name}")
        if not day_div:
            week_menu[day_name] = DayMenu(day_name=day_name)
            continue

        date_label = _extract_date_label(day_div, day_name)
        dishes: list[Dish] = []

        for item in day_div.find_all("li"):
            category = _classify_heading(item, day_name)
            if category is None:
                continue

            p_essen = item.find("p", class_="essen")
            if not p_essen:
                continue

            strong_tag = p_essen.find("strong")
            if not strong_tag:
                continue

            meal_clean = clean_meal_text(strong_tag.get_text(" ", strip=True))
            if meal_clean:
                dishes.append(Dish(category=category, meal=meal_clean))

        week_menu[day_name] = DayMenu(
            day_name=day_name,
            date_label=date_label,
            dishes=dishes[:MAX_DISHES_PER_DAY],
        )

    return week_menu


def validate_week_menu(html_text: str, week_menu: Mapping[str, DayMenu], allow_empty: bool = False) -> None:
    """Verhindert stilles Überschreiben gültiger Pläne, falls die Website ihr HTML ändert."""
    total_dishes = sum(len(day.dishes) for day in week_menu.values())
    if total_dishes > 0 or allow_empty:
        return

    soup = BeautifulSoup(html_text, "html.parser")
    has_any_day_tab = any(soup.find("div", class_=f"tab_{day}") is not None for day in DAYS_MAPPING)
    lower_text = soup.get_text(" ", strip=True).lower()
    has_closure_hint = has_any_day_tab and any(kw in lower_text for kw in CLOSURE_KEYWORDS)

    if not has_closure_hint:
        raise ValueError(
            "0 Gerichte geparst und kein Schließungshinweis erkannt – "
            "vermutlich HTML-Strukturänderung auf studierendenwerk-kassel.de."
        )


def build_day_html(day_menu: DayMenu, font_css: str) -> str:
    """Erzeugt das vollständige HTML-Dokument für einen Wochentag (mit Escaping & Datums-Footer)."""
    metrics = DAY_METRICS.get(day_menu.day_name, {"size": 230, "top": -14, "left": -10})
    safe_day = html.escape(day_menu.day_name)
    footer_text = (
        f"ZENTRALMENSA &middot; {html.escape(day_menu.date_label)}"
        if day_menu.date_label
        else "ZENTRALMENSA"
    )

    if not day_menu.dishes:
        dishes_html = (
            '<div class="empty-message">Keine Live-Daten verfügbar oder Mensa geschlossen.</div>'
        )
    else:
        blocks = []
        for dish in day_menu.dishes[:MAX_DISHES_PER_DAY]:
            safe_cat = html.escape(dish.category)
            safe_meal = html.escape(dish.meal)
            blocks.append(
                f"""
                <div class="dish-block">
                    <div class="label">{safe_cat}</div>
                    <p class="meal-text">{safe_meal}</p>
                </div>
                """
            )
        dishes_html = "\n".join(blocks)

    return f"""<!DOCTYPE html>
<html lang="de">
<head>
    <meta charset="utf-8">
    <style>
        {font_css}

        body {{
            margin: 0;
            padding: 0;
            width: {VIEWPORT_WIDTH}px;
            height: {VIEWPORT_HEIGHT}px;
            background-color: #ffffff;
            color: #111111;
            font-family: 'Outfit', -apple-system, sans-serif;
            display: flex;
            flex-direction: column;
            box-sizing: border-box;
            position: relative;
            overflow: hidden;
        }}

        .bleed-header {{
            position: absolute;
            top: {metrics['top']}px;
            left: {metrics['left']}px;
            font-size: {metrics['size']}px;
            font-weight: 800;
            color: #e5e5e5;
            letter-spacing: -10px;
            line-height: 0.8;
            text-transform: uppercase;
            margin: 0;
            padding: 0;
            z-index: 1;
            user-select: none;
        }}

        .content {{
            position: relative;
            z-index: 2;
            flex: 1;
            min-height: 0;
            display: flex;
            flex-direction: column;
            justify-content: space-evenly;
            gap: 18px;
            padding: 175px 90px 58px 90px;
            box-sizing: border-box;
            overflow: hidden;
        }}

        .footer-tag {{
            position: absolute;
            bottom: 15px;
            left: 90px;
            right: 90px;
            text-align: center;
            font-size: 22px;
            font-weight: 400;
            color: #666666;
            text-transform: uppercase;
            letter-spacing: 6px;
            z-index: 2;
        }}

        .dish-block {{
            display: flex;
            flex-direction: column;
        }}

        .label {{
            font-size: 28px;
            font-weight: 300;
            color: #555555;
            text-transform: uppercase;
            letter-spacing: 3px;
            margin-bottom: 8px;
        }}

        .meal-text {{
            font-size: 52px;
            font-weight: 400;
            line-height: 1.35;
            margin: 0;
            color: #000000;
        }}

        .empty-message {{
            font-size: 54px;
            font-weight: 400;
            text-align: center;
            margin-top: 120px;
            color: #444444;
        }}
    </style>
</head>
<body>
    <div class="bleed-header">{safe_day}</div>
    <div class="content">
        {dishes_html}
    </div>
    <div class="footer-tag">{footer_text}</div>
</body>
</html>
"""


def _save_rotated_grayscale_png(screenshot_bytes: bytes, output_path: Path) -> None:
    """Rotiert 1448x1072 um 90 Grad auf 1072x1448 (Kindle-Framebuffer) in 8-Bit-Graustufen (L)."""
    with Image.open(io.BytesIO(screenshot_bytes)) as img:
        rotated = img.rotate(90, expand=True)
        grayscale = rotated.convert("L")
        grayscale.save(output_path, format="PNG", optimize=True)


def _render_day_on_page(page: Page, day_menu: DayMenu, font_css: str, output_path: Path) -> dict[str, int | bool]:
    html_doc = build_day_html(day_menu, font_css)
    page.set_content(html_doc, wait_until="domcontentloaded")
    fit_info = page.evaluate(FIT_CONTENT_JS)
    screenshot_bytes = page.screenshot(type="png")
    _save_rotated_grayscale_png(screenshot_bytes, output_path)
    return fit_info


def _prepare_weekend_image(
    page: Page | None,
    font_css: str,
    output_dir: Path,
    template_path: Path = WEEKEND_TEMPLATE_PATH,
) -> Path:
    output_path = output_dir / "wochenende.png"
    if template_path.is_file():
        shutil.copyfile(template_path, output_path)
        print(f"Kopiert (Wochenende-Template): {output_path}")
        return output_path

    if page is None:
        raise FileNotFoundError(f"Wochenende-Template fehlt und kein Browser aktiv: {template_path}")

    fallback_html = f"""<!DOCTYPE html>
<html lang="de">
<head>
    <meta charset="utf-8">
    <style>
        {font_css}
        body {{
            margin: 0;
            width: {VIEWPORT_WIDTH}px;
            height: {VIEWPORT_HEIGHT}px;
            background: #ffffff;
            color: #000000;
            font-family: 'Outfit', -apple-system, sans-serif;
            display: flex;
            justify-content: center;
            align-items: center;
        }}
        h1 {{ font-size: 76px; font-weight: 400; margin: 0; }}
    </style>
</head>
<body><h1>Schönes Wochenende!</h1></body>
</html>
"""
    page.set_content(fallback_html, wait_until="domcontentloaded")
    page.evaluate("async () => { await document.fonts.ready; }")
    _save_rotated_grayscale_png(page.screenshot(type="png"), output_path)
    print(f"Erstellt (Playwright-Fallback): {output_path}")
    return output_path


def write_metadata(output_dir: Path, week_menu: Mapping[str, DayMenu]) -> Path:
    """Schreibt meta.json mit Zeitstempel, Tagesdaten, Gerichteanzahl und Bild-Prüfsummen."""
    hashes: dict[str, str] = {}
    for png_name in [*DAYS_MAPPING.values(), "wochenende.png"]:
        p = output_dir / png_name
        if p.is_file():
            hashes[png_name] = hashlib.sha256(p.read_bytes()).hexdigest()

    meta = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_url": MENSA_URL,
        "days": {
            day: {
                "date": menu.date_label,
                "dish_count": len(menu.dishes),
                "categories": [d.category for d in menu.dishes],
            }
            for day, menu in week_menu.items()
        },
        "sha256": hashes,
    }
    meta_path = output_dir / "meta.json"
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return meta_path


def render_week_images(
    week_menu: Mapping[str, DayMenu],
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    template_path: Path = WEEKEND_TEMPLATE_PATH,
) -> Path:
    """Rendert alle Tagesbilder in einer einzigen gemeinsamen Chromium-Instanz."""
    from playwright.sync_api import sync_playwright

    output_dir.mkdir(parents=True, exist_ok=True)
    font_css = load_embedded_font_css()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": VIEWPORT_WIDTH, "height": VIEWPORT_HEIGHT})
            for day_name, filename in DAYS_MAPPING.items():
                day_menu = week_menu.get(day_name, DayMenu(day_name=day_name))
                output_path = output_dir / filename
                fit_info = _render_day_on_page(page, day_menu, font_css, output_path)
                scale_note = (
                    f" [Überlaufschutz: {fit_info['fontSize']}px]"
                    if fit_info.get("scaled")
                    else ""
                )
                print(
                    f"Erstellt: {output_path} "
                    f"({len(day_menu.dishes)} Gerichte, Datum: {day_menu.date_label or '-'}){scale_note}"
                )

            _prepare_weekend_image(page, font_css, output_dir, template_path=template_path)
        finally:
            browser.close()

    meta_path = write_metadata(output_dir, week_menu)
    print(f"Metadaten geschrieben: {meta_path}")
    return meta_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mensa-Speiseplan-Scraper & E-Ink-Bildgenerator")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Zielverzeichnis für die generierten PNGs und meta.json",
    )
    parser.add_argument(
        "--html-file",
        type=Path,
        default=None,
        help="Optional: Lokale HTML-Datei statt Live-Abruf verwenden (für Offline-Tests)",
    )
    parser.add_argument(
        "--allow-empty",
        action="store_true",
        help="Erlaubt das Rendern leerer Pläne ohne erkannten Schließungshinweis",
    )
    args = parser.parse_args(argv)

    try:
        if args.html_file:
            print(f"Lese lokale HTML-Datei: {args.html_file}")
            html_text = args.html_file.read_text(encoding="utf-8")
        else:
            print(f"Rufe Mensa-Daten ab: {MENSA_URL}")
            html_text = fetch_mensa_html(MENSA_URL)

        week_menu = parse_week_menu(html_text)
        validate_week_menu(html_text, week_menu, allow_empty=args.allow_empty)
        render_week_images(week_menu, output_dir=args.output_dir)
    except Exception as exc:
        print(f"FEHLER: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
