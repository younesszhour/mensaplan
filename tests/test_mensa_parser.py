from __future__ import annotations

import unittest

from mensa_parser import (
    DayMenu,
    Dish,
    build_day_html,
    build_moritz_html,
    clean_meal_text,
    load_embedded_font_css,
    parse_moritz_menu,
    parse_week_menu,
    validate_moritz_menu,
    validate_week_menu,
)

SAMPLE_LIVE_HTML = """<!DOCTYPE html>
<html lang="de">
<body>
  <div class="tab_Montag">
    <h2>Montag, 14.12.</h2>
    <ul>
      <li class="tab_Montag vegan">
        <h3 class="item_head">Essen 1
          <span class="vegan">(Vegan)</span>
        </h3>
        <p class="essen">
          <strong>Linseneintopf mit Wurzelgemüse &amp; Baguette -ohne Baguette glutenfrei-  </strong>
          <sup><span class="kt">( V 30, 38, 30a, 30c )</span></sup>
        </p>
      </li>
      <li class="tab_Montag fleischlos">
        <h3 class="item_head">Essen 2
          <span class="fleischlos">(Fleischlos)</span>
        </h3>
        <p class="essen">
          <strong>Gebackene Falafelbällchen (ohne Knoblauch) (1, 3, 30a), dazu eine frei wählbare Beilage aus der Vitrine</strong>
        </p>
      </li>
      <li class="tab_Montag ">
        <h3 class="item_head">Essen 3</h3>
        <p class="essen">
          <strong>Hähnchenbrust mit Knoblauch-Sesam-Sojasauce und Kimchi</strong>
        </p>
      </li>
      <li class="">
        <h3 class="item_head">Salate</h3>
        <p class="essen">
          <strong>An der Salatbar knackige Salate zum Selbstmischen oder fertig angerichtet</strong>
        </p>
      </li>
      <li class="">
        <h3 class="item_head">noodle do (Mo-Do)</h3>
        <p class="essen">
          <strong>Nudeltheke im Moritz. Vegan, fleischlos oder fleischhaltig möglich.</strong>
        </p>
      </li>
    </ul>
  </div>

  <div class="tab_Samstag">
    <h2>Samstag, 19.12.</h2>
    <ul>
      <li class="tab_Samstag ">
        <h3 class="item_head">Essen 1</h3>
        <p class="essen">
          <strong>-Noodle Do im Moritz- Pasta mit Pesto, Puten- oder Linsen-Gemüse-Bolognese</strong>
        </p>
      </li>
      <li class="">
        <h3 class="item_head">Salate</h3>
        <p class="essen">
          <strong>An der Salatbar knackige Salate zum Selbstmischen oder fertig angerichtet</strong>
        </p>
      </li>
      <li class="">
        <h3 class="item_head">noodle do (Mo-Do)</h3>
        <p class="essen">
          <strong>Nudeltheke im Moritz. Vegan, fleischlos oder fleischhaltig möglich.</strong>
        </p>
      </li>
    </ul>
  </div>
</body>
</html>
"""

SAMPLE_MORITZ_HTML = """<!DOCTYPE html>
<html lang="de">
<body>
  <div class="speiseplan speiseplan-moritz">
    <div class="moritz-grid">
      <div class="moritz-card moritz-card--image"></div>
      <div class="moritz-card">
        <div class="moritz-card__body">
          <h2 class="moritz-card__date">Montag, 14.12.2026</h2>
          <h3 class="moritz-card__title">Gebackene Köstlichkeiten</h3>
          <p class="moritz-card__desc">Fisch- o. Chicken-Nuggets<sup>30a, 36</sup>, Gemüsekroketten + Dips</p>
          <p class="moritz-card__hinweis">mit + ohne Fleisch oder vegan</p>
          <pre class="moritz-card__price">5,00 Euro für Studierende</pre>
        </div>
      </div>
      <div class="moritz-card">
        <div class="moritz-card__body">
          <h2 class="moritz-card__date">Freitag, 18.12.2026</h2>
          <h3 class="moritz-card__title">Winter-Closing &amp; Finale</h3>
          <p class="moritz-card__desc">Bratwurst, Hähnchen, Pizzaecken und Co.</p>
          <p class="moritz-card__hinweis">mit + ohne Fleisch oder vegan</p>
          <pre class="moritz-card__price">5,00 Euro für Studierende</pre>
        </div>
      </div>
    </div>
  </div>
</body>
</html>
"""


class MensaParserTests(unittest.TestCase):
    def test_parse_filters_static_stations_and_normalizes_labels(self) -> None:
        week = parse_week_menu(SAMPLE_LIVE_HTML)

        mon = week["Montag"]
        self.assertEqual(mon.date_label, "14.12.")
        self.assertEqual(len(mon.dishes), 3)
        self.assertEqual([d.category for d in mon.dishes], ["ESSEN 1", "ESSEN 2", "ESSEN 3"])
        self.assertEqual(
            mon.dishes[0].meal,
            "Linseneintopf mit Wurzelgemüse & Baguette -ohne Baguette glutenfrei-",
        )
        self.assertEqual(
            mon.dishes[1].meal,
            "Gebackene Falafelbällchen (ohne Knoblauch)",
        )

        sat = week["Samstag"]
        self.assertEqual(sat.date_label, "19.12.")
        self.assertEqual(len(sat.dishes), 1)
        self.assertEqual(sat.dishes[0].category, "ESSEN 1")

    def test_clean_meal_text_preserves_descriptions_in_parentheses(self) -> None:
        raw = "Curry (1, 3) mit Reis (vegan) (V, 30a), dazu eine frei wählbare Beilage aus der Vitrine"
        self.assertEqual(clean_meal_text(raw), "Curry mit Reis (vegan)")

    def test_validate_rejects_broken_html_without_closure_hint(self) -> None:
        broken_html = "<html><body><div class='completely_new_layout'>Hallo</div></body></html>"
        week = parse_week_menu(broken_html)
        with self.assertRaises(ValueError):
            validate_week_menu(broken_html, week)

    def test_validate_allows_explicit_closure_notice(self) -> None:
        closed_html = "<html><body><div class='tab_Montag'><p>Weihnachtspause: Mensa geschlossen</p></div></body></html>"
        week = parse_week_menu(closed_html)
        validate_week_menu(closed_html, week)

    def test_html_escaping_and_footer_date_and_bundled_fonts(self) -> None:
        font_css = load_embedded_font_css()
        self.assertIn("data:font/woff2;base64,", font_css)

        menu = DayMenu(
            day_name="Montag",
            date_label="14.12.",
            dishes=[Dish(category="ESSEN 1", meal="Mac & Cheese <Spezial>")],
        )
        rendered = build_day_html(menu, font_css)
        self.assertIn("Mac &amp; Cheese &lt;Spezial&gt;", rendered)
        self.assertIn("ZENTRALMENSA &middot; 14.12.", rendered)

    def test_parse_moritz_menu_strips_sup_and_ignores_prices_and_image_card(self) -> None:
        moritz = parse_moritz_menu(SAMPLE_MORITZ_HTML)
        validate_moritz_menu(SAMPLE_MORITZ_HTML, moritz)

        self.assertEqual(len(moritz.entries), 2)
        self.assertEqual(moritz.date_range_label, "14.12. – 18.12.")
        self.assertEqual(moritz.entries[0].day_name, "Montag")
        self.assertEqual(moritz.entries[0].date_label, "14.12.")
        self.assertEqual(moritz.entries[0].title, "Gebackene Köstlichkeiten")
        self.assertEqual(
            moritz.entries[0].description,
            "Fisch- o. Chicken-Nuggets, Gemüsekroketten + Dips",
        )

        font_css = load_embedded_font_css()
        rendered = build_moritz_html(moritz, font_css)
        self.assertIn('<div class="bleed-header">MORITZ</div>', rendered)
        self.assertIn('<div class="day-col">MO</div>', rendered)
        self.assertIn('<div class="day-col">FR</div>', rendered)
        self.assertIn("ABENDMENSA &middot; 14.12. – 18.12.", rendered)
        self.assertIn('<div class="dish-title">WINTER-CLOSING &amp; FINALE</div>', rendered)
        self.assertIn("text-wrap: balance;", rendered)
        self.assertNotIn("5,00 Euro", rendered)

    def test_validate_moritz_allows_pause_with_container_but_rejects_missing_container(self) -> None:
        pause_html = "<html><body><div class='speiseplan speiseplan-moritz'><div class='moritz-grid'></div></div></body></html>"
        pause_menu = parse_moritz_menu(pause_html)
        self.assertEqual(len(pause_menu.entries), 0)
        validate_moritz_menu(pause_html, pause_menu)

        broken_html = "<html><body><div>Neues Layout</div></body></html>"
        broken_menu = parse_moritz_menu(broken_html)
        with self.assertRaises(ValueError):
            validate_moritz_menu(broken_html, broken_menu)


if __name__ == "__main__":
    unittest.main()
