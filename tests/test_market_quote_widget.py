import json
import re
import unittest
from html.parser import HTMLParser
from pathlib import Path
from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT = Path(__file__).resolve().parents[1]
class Frames(HTMLParser):
    def __init__(self):
        super().__init__()
        self.frames = []
        self.scripts = []
    def handle_starttag(self, tag, attrs):
        if tag == "iframe":
            self.frames.append(dict(attrs))
        if tag == "script":
            self.scripts.append(dict(attrs))

class MarketWidgetTests(unittest.TestCase):
    def test_display_isolated_and_not_a_price_feed(self):
        env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape())
        template = env.get_template("components/market_quote_widget.html")
        for kind in ("stocks", "fiis", "etfs", "dashboard"):
            with self.subTest(kind=kind):
                html = template.render(market_widget_kind=kind)
                p = Frames()
                p.feed(html)
                self.assertEqual(len(p.frames), 1)
                self.assertFalse(p.scripts)
                frame = p.frames[0]
                self.assertEqual(frame["sandbox"], "allow-scripts allow-popups")
                self.assertEqual(frame["referrerpolicy"], "no-referrer")
                self.assertIn("não atualiza os valores nem os rankings", html)
                inner = frame["srcdoc"]
                match = re.search(r"<script[^>]*>(.*?)</script>", inner, re.S)
                config = json.loads(match.group(1))
                self.assertGreaterEqual(len(config["symbols"]), 5)
                self.assertTrue(all(":" in item["proName"] for item in config["symbols"]))
                self.assertIn("https://s3.tradingview.com/external-embedding/embed-widget-ticker-tape.js", inner)
                self.assertIn("TradingView", inner)
    def test_included_in_pages(self):
        for name in ("acoes", "fiis", "etfs", "dashboard"):
            text = (ROOT / "templates" / "pages" / (name + ".html")).read_text(encoding="utf8")
            self.assertEqual(text.count('{% include "components/market_quote_widget.html" %}'), 1)
