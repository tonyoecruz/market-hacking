import unittest
from html.parser import HTMLParser
from pathlib import Path
from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT=Path(__file__).resolve().parents[1]
class FrameParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.frames=[]
    def handle_starttag(self, tag, attrs):
        if tag=="iframe":
            self.frames.append(dict(attrs))

class MarketChartTests(unittest.TestCase):
    def test_isolated_vendor_widget(self):
        env=Environment(loader=FileSystemLoader(ROOT/"templates"), autoescape=select_autoescape(["html"]))
        for symbol in ("BMFBOVESPA:PETR4","BMFBOVESPA:MXRF11","BMFBOVESPA:BOVA11"):
            markup=env.get_template("components/market_chart.html").render(market_chart_symbol=symbol)
            parser=FrameParser()
            parser.feed(markup)
            self.assertEqual(len(parser.frames),1)
            frame=parser.frames[0]
            self.assertEqual(frame["sandbox"],"allow-scripts allow-popups")
            self.assertNotIn("allow-same-origin",frame["sandbox"])
            self.assertEqual(frame["referrerpolicy"],"no-referrer")
            self.assertIn(symbol,frame["srcdoc"])
            self.assertIn('"allow_symbol_change":true',frame["srcdoc"])
            self.assertIn("https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js",frame["srcdoc"])
            self.assertIn("não alimentam os rankings",markup)
    def test_all_screeners_include_chart(self):
        for page in ("acoes","fiis","etfs"):
            markup=(ROOT/"templates"/"pages"/(page+".html")).read_text(encoding="utf-8")
            self.assertEqual(markup.count('{% include "components/market_chart.html" %}'),1)

from tests.test_scope import ScopeTests  # noqa: F401 — run Scope regression tests after jinja2 install in CI
from tests.test_renda_fixa import RendaFixaTests  # noqa: F401 — run Renda Fixa strategy tests after jinja2 install in CI

if __name__=="__main__":
    unittest.main()
