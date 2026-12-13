from __future__ import annotations

import argparse
import base64
import copy
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import html
import io
import json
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
MORITZ_URL = "https://www.studierendenwerk-kassel.de/nc/mensahoppergoesmoritz"
MORITZ_FILENAME = "abendmensa.png"

ROOT_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT_DIR = ROOT_DIR / "images"
FONTS_DIR = ROOT_DIR / "assets" / "fonts"
WEEKEND_TEMPLATE_PATH = ROOT_DIR / "assets" / "wochenende_template.png"

VIEWPORT_WIDTH = 1448
VIEWPORT_HEIGHT = 1072
MAX_DISHES_PER_DAY = 3
MAX_MORITZ_DAYS = 5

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

MORITZ_HEADER_METRICS: dict[str, int] = {"size": 170, "top": -12, "left": -8}

MORITZ_DAY_SHORT: dict[str, str] = {
    "Montag": "MO",
    "Dienstag": "DI",
    "Mittwoch": "MI",
    "Donnerstag": "DO",
    "Freitag": "FR",
    "Samstag": "SA",
    "Sonntag": "SO",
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
DATE_EXTRACT_RE = re.compile(r"\b(\d{1,2}\.\d{1,2}\.)(?:\d{2,4})?")
WEEKDAY_EXTRACT_RE = re.compile(
    r"\b(Montag|Dienstag|Mittwoch|Donnerstag|Freitag|Samstag|Sonntag)\b",
    re.IGNORECASE,
)

CLOSURE_KEYWORDS = (
    "mensa geschlossen",
    "geschlossen",
    "betriebsferien",
    "weihnachtspause",
    "schließzeit",
    "feiertag",
    "keine speisepläne",
)


def make_fit_content_js(initial_size: int = 52, min_size: int = 34) -> str:
    return f"""
async () => {{
    await document.fonts.ready;
    const content = document.querySelector('.content');
    const meals = Array.from(document.querySelectorAll('.meal-text'));
    if (!content || meals.length === 0) {{
        return {{ fontSize: {initial_size}, scaled: false }};
    }}
    let size = {initial_size};
    let scaled = false;
    while (content.scrollHeight > content.clientHeight && size > {min_size}) {{
        size -= 2;
        scaled = true;
        for (const el of meals) {{
            el.style.fontSize = size + 'px';
        }}
    }}
    return {{ fontSize: size, scaled }};
}}
"""


FIT_CONTENT_JS = make_fit_content_js(52, 34)
FIT_MORITZ_JS = """
async () => {
    await document.fonts.ready;
    const content = document.querySelector('.content');
    const meals = Array.from(document.querySelectorAll('.meal-text'));
    const rows = Array.from(document.querySelectorAll('.day-row'));
    if (!content || meals.length === 0) {
        return { fontSize: 31, scaled: false };
    }

    const countLines = (el) => {
        const lh = parseFloat(getComputedStyle(el).lineHeight);
        return lh > 0 ? Math.max(1, Math.round(el.getBoundingClientRect().height / lh)) : 1;
    };

    let bestSize = 31;
    let bestTotal = meals.map(countLines).reduce((a, b) => a + b, 0);

    // Stufe 1: Sanfter 1-Zeilen-Retter (31 -> max 28px), nur wenn Zeilen eingespart werden
    if (bestTotal > meals.length) {
        for (const candidate of [30, 29, 28]) {
            for (const el of meals) {
                el.style.fontSize = candidate + 'px';
            }
            const total = meals.map(countLines).reduce((a, b) => a + b, 0);
            if (total < bestTotal) {
                bestTotal = total;
                bestSize = candidate;
            }
        }
        for (const el of meals) {
            el.style.fontSize = bestSize + 'px';
        }
    }

    // Stufe 2: Überlaufschutz für Extremfälle (Container- oder Zeilen-Überlauf -> bis min 22px)
    const hasOverflow = () =>
        content.scrollHeight > content.clientHeight ||
        rows.some((r) => r.scrollHeight > r.clientHeight + 2);

    let size = bestSize;
    while (hasOverflow() && size > 22) {
        size -= 2;
        for (const el of meals) {
            el.style.fontSize = size + 'px';
        }
    }

    return { fontSize: size, scaled: size !== 31 };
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


@dataclass
class MoritzEntry:
    day_name: str
    date_label: str
    title: str
    description: str


@dataclass
class MoritzWeekMenu:
    entries: list[MoritzEntry] = field(default_factory=list)

    @property
    def date_range_label(self) -> str:
        dates = [e.date_label for e in self.entries if e.date_label]
        if not dates:
            return ""
        if len(dates) == 1 or dates[0] == dates[-1]:
            return dates[0]
        return f"{dates[0]} – {dates[-1]}"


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
    """Ruft eine Speiseplan-Webseite mit automatischem Retry bei transienten Fehlern ab."""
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
    cleaned = re.sub(r"\s+([,.;:!?])", r"\1", cleaned)
    return " ".join(cleaned.split()).strip(" ,")


def _extract_date_label(day_div: Any, day_name: str) -> str:
    """Extrahiert das kurze Tagesdatum (z. B. '14.12.') aus der Tagesüberschrift in div.tab_<Tag>."""
    for heading in day_div.find_all(["h2", "h3", "h4"], recursive=False):
        txt = " ".join(heading.get_text(" ", strip=True).split())
        if day_name.lower() in txt.lower():
            match = DATE_EXTRACT_RE.search(txt)
            if match:
                return match.group(1)
    return ""


def _classify_heading(item: Any, day_name: str) -> str | None:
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

    li_classes = item.get("class") or []
    if f"tab_{day_name}" in li_classes and raw_head:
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
    """Verhindert stilles Überschreiben gültiger Pläne, falls die Zentralmensa-Website ihr HTML ändert."""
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


def parse_moritz_menu(html_text: str) -> MoritzWeekMenu:
    """Parst das wöchentliche Abendangebot ('Das Moritz', Mo–Fr)."""
    soup = BeautifulSoup(html_text, "html.parser")
    container = soup.find("div", class_="speiseplan-moritz")
    if not container:
        return MoritzWeekMenu()

    entries: list[MoritzEntry] = []
    for body in container.select(".moritz-card__body"):
        date_el = body.find(class_="moritz-card__date")
        title_el = body.find(class_="moritz-card__title")
        desc_el = body.find(class_="moritz-card__desc")

        raw_date = " ".join(date_el.get_text(" ", strip=True).split()) if date_el else ""
        day_match = WEEKDAY_EXTRACT_RE.search(raw_date)
        date_match = DATE_EXTRACT_RE.search(raw_date)
        day_name = day_match.group(1).capitalize() if day_match else (raw_date or "Tag")
        date_label = date_match.group(1) if date_match else ""

        title = clean_meal_text(title_el.get_text(" ", strip=True)) if title_el else ""

        description = ""
        if desc_el:
            # Zusatzstoffe stehen laut Moritz-Template ggf. als <sup> direkt im Beschreibungstext
            desc_clone = copy.copy(desc_el)
            for sup in desc_clone.find_all("sup"):
                sup.decompose()
            description = clean_meal_text(desc_clone.get_text(" ", strip=True))

        if title or description:
            entries.append(
                MoritzEntry(
                    day_name=day_name,
                    date_label=date_label,
                    title=title,
                    description=description,
                )
            )

    return MoritzWeekMenu(entries=entries[:MAX_MORITZ_DAYS])


def validate_moritz_menu(html_text: str, moritz_menu: MoritzWeekMenu, allow_empty: bool = False) -> None:
    """Prüft, ob die erwartete Moritz-Containerstruktur im HTML vorhanden ist (0 Karten in Ferien sind erlaubt)."""
    if len(moritz_menu.entries) > 0 or allow_empty:
        return

    soup = BeautifulSoup(html_text, "html.parser")
    if soup.find("div", class_="speiseplan-moritz") is None:
        raise ValueError(
            "Container 'speiseplan-moritz' fehlt und 0 Abendgerichte gefunden – "
            "vermutlich HTML-Strukturänderung auf der Moritz-Seite."
        )


def build_day_html(day_menu: DayMenu, font_css: str) -> str:
    """Erzeugt das vollständige HTML-Dokument für einen Wochentag der Zentralmensa."""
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


def build_moritz_html(moritz_menu: MoritzWeekMenu, font_css: str) -> str:
    """Erzeugt das 1-Seiten-Wochenlayout für die Abendmensa ('MORITZ', Mo–Fr, Entwurf 9)."""
    metrics = MORITZ_HEADER_METRICS
    date_range = moritz_menu.date_range_label
    footer_text = f"ABENDMENSA &middot; {html.escape(date_range)}" if date_range else "ABENDMENSA"

    if not moritz_menu.entries:
        entries_html = (
            '<div class="empty-message">Derzeit kein Abendangebot verfügbar oder Pause.</div>'
        )
    else:
        blocks = []
        for entry in moritz_menu.entries[:MAX_MORITZ_DAYS]:
            short_day = MORITZ_DAY_SHORT.get(entry.day_name, entry.day_name[:2].upper())
            safe_day = html.escape(short_day)
            safe_title = html.escape(entry.title.upper())
            safe_desc = html.escape(entry.description)

            title_html = f'<div class="dish-title">{safe_title}</div>' if safe_title else ""
            desc_html = f'<p class="meal-text">{safe_desc}</p>' if safe_desc else ""

            blocks.append(
                f"""
                <div class="day-row">
                    <div class="day-col">{safe_day}</div>
                    <div class="meal-col">
                        {title_html}
                        {desc_html}
                    </div>
                </div>
                """
            )
        entries_html = "\n".join(blocks)

    return f"""<!DOCTYPE html>
<html lang="de">
<head>
    <meta charset="utf-8">
    <style>
        {font_css}

        * {{
            box-sizing: border-box;
        }}

        body {{
            margin: 0;
            padding: 0;
            width: {VIEWPORT_WIDTH}px;
            height: {VIEWPORT_HEIGHT}px;
            background-color: #ffffff;
            color: #000000;
            font-family: 'Outfit', -apple-system, sans-serif;
            display: flex;
            flex-direction: column;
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
            letter-spacing: -8px;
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
            padding: 140px 40px 48px 24px;
            overflow: hidden;
        }}

        .day-row {{
            flex: 1 1 0;
            min-height: 0;
            display: flex;
            flex-direction: row;
            align-items: center;
            gap: 20px;
            border-bottom: 2px solid #e6e6e6;
            padding: 6px 0;
        }}

        .day-row:last-child {{
            border-bottom: none;
        }}

        .day-col {{
            width: 172px;
            flex-shrink: 0;
            font-size: 108px;
            font-weight: 800;
            color: #e5e5e5;
            line-height: 0.82;
            letter-spacing: -4px;
            text-transform: uppercase;
            display: flex;
            align-items: center;
            justify-content: center;
            user-select: none;
        }}

        .meal-col {{
            flex: 1;
            min-width: 0;
            display: flex;
            flex-direction: column;
            justify-content: center;
        }}

        .dish-title {{
            font-size: 44px;
            font-weight: 600;
            color: #383838;
            letter-spacing: 0.8px;
            text-transform: uppercase;
            line-height: 1.08;
            margin-bottom: 5px;
        }}

        .meal-text {{
            margin: 0;
            font-size: 31px;
            font-weight: 400;
            line-height: 1.24;
            color: #1f1f1f;
            text-wrap: balance;
        }}

        .footer-tag {{
            position: absolute;
            bottom: 12px;
            left: 44px;
            right: 44px;
            text-align: center;
            font-size: 20px;
            font-weight: 400;
            color: #666666;
            text-transform: uppercase;
            letter-spacing: 6px;
            z-index: 2;
        }}

        .empty-message {{
            font-size: 50px;
            font-weight: 400;
            text-align: center;
            margin-top: 120px;
            color: #444444;
        }}
    </style>
</head>
<body>
    <div class="bleed-header">MORITZ</div>
    <div class="content">
        {entries_html}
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


def _render_html_on_page(
    page: Page,
    html_doc: str,
    fit_js: str,
    output_path: Path,
) -> dict[str, int | bool]:
    page.set_content(html_doc, wait_until="domcontentloaded")
    fit_info = page.evaluate(fit_js)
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


def write_metadata(
    output_dir: Path,
    week_menu: Mapping[str, DayMenu],
    moritz_menu: MoritzWeekMenu | None = None,
) -> Path:
    """Schreibt meta.json mit Zeitstempel, Tagesdaten, Gerichteanzahl und Bild-Prüfsummen."""
    hashes: dict[str, str] = {}
    all_pngs = [*DAYS_MAPPING.values(), "wochenende.png", MORITZ_FILENAME]
    for png_name in all_pngs:
        p = output_dir / png_name
        if p.is_file():
            hashes[png_name] = hashlib.sha256(p.read_bytes()).hexdigest()

    meta: dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_url": MENSA_URL,
        "moritz_url": MORITZ_URL,
        "days": {
            day: {
                "date": menu.date_label,
                "dish_count": len(menu.dishes),
                "categories": [d.category for d in menu.dishes],
            }
            for day, menu in week_menu.items()
        },
        "moritz": {
            "date_range": moritz_menu.date_range_label if moritz_menu else "",
            "day_count": len(moritz_menu.entries) if moritz_menu else 0,
            "days": [
                {"day": e.day_name, "date": e.date_label, "title": e.title}
                for e in (moritz_menu.entries if moritz_menu else [])
            ],
        },
        "sha256": hashes,
    }
    meta_path = output_dir / "meta.json"
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return meta_path


def render_week_images(
    week_menu: Mapping[str, DayMenu],
    moritz_menu: MoritzWeekMenu | None = None,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    template_path: Path = WEEKEND_TEMPLATE_PATH,
) -> Path:
    """Rendert alle Tagesbilder + Abendmensa in einer einzigen gemeinsamen Chromium-Instanz."""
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
                fit_info = _render_html_on_page(
                    page,
                    build_day_html(day_menu, font_css),
                    FIT_CONTENT_JS,
                    output_path,
                )
                scale_note = (
                    f" [Überlaufschutz: {fit_info['fontSize']}px]"
                    if fit_info.get("scaled")
                    else ""
                )
                print(
                    f"Erstellt: {output_path} "
                    f"({len(day_menu.dishes)} Gerichte, Datum: {day_menu.date_label or '-'}){scale_note}"
                )

            if moritz_menu is not None:
                moritz_path = output_dir / MORITZ_FILENAME
                fit_moritz = _render_html_on_page(
                    page,
                    build_moritz_html(moritz_menu, font_css),
                    FIT_MORITZ_JS,
                    moritz_path,
                )
                scale_note = (
                    f" [Überlaufschutz: {fit_moritz['fontSize']}px]"
                    if fit_moritz.get("scaled")
                    else ""
                )
                print(
                    f"Erstellt: {moritz_path} "
                    f"({len(moritz_menu.entries)} Abendtage, Zeitraum: {moritz_menu.date_range_label or '-'}){scale_note}"
                )

            _prepare_weekend_image(page, font_css, output_dir, template_path=template_path)
        finally:
            browser.close()

    meta_path = write_metadata(output_dir, week_menu, moritz_menu=moritz_menu)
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
        help="Optional: Lokale HTML-Datei für Zentralmensa statt Live-Abruf",
    )
    parser.add_argument(
        "--moritz-html-file",
        type=Path,
        default=None,
        help="Optional: Lokale HTML-Datei für Moritz-Abendmensa statt Live-Abruf",
    )
    parser.add_argument(
        "--allow-empty",
        action="store_true",
        help="Erlaubt das Rendern leerer Pläne ohne erkannten Schließungshinweis",
    )
    args = parser.parse_args(argv)

    try:
        if args.html_file:
            print(f"Lese lokale HTML-Datei (Zentralmensa): {args.html_file}")
            html_text = args.html_file.read_text(encoding="utf-8")
        else:
            print(f"Rufe Zentralmensa-Daten ab: {MENSA_URL}")
            html_text = fetch_mensa_html(MENSA_URL)

        week_menu = parse_week_menu(html_text)
        validate_week_menu(html_text, week_menu, allow_empty=args.allow_empty)

        if args.moritz_html_file:
            print(f"Lese lokale HTML-Datei (Moritz): {args.moritz_html_file}")
            moritz_html = args.moritz_html_file.read_text(encoding="utf-8")
        else:
            print(f"Rufe Abendmensa-Daten (Moritz) ab: {MORITZ_URL}")
            moritz_html = fetch_mensa_html(MORITZ_URL)

        moritz_menu = parse_moritz_menu(moritz_html)
        validate_moritz_menu(moritz_html, moritz_menu, allow_empty=args.allow_empty)

        render_week_images(week_menu, moritz_menu=moritz_menu, output_dir=args.output_dir)
    except Exception as exc:
        print(f"FEHLER: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
