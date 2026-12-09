import unittest
import pandas as pd
from routes.engines.spreadsheet_engine import apply_spreadsheet_mode

class RankingQualityTests(unittest.TestCase):
    def test_missing_growth_does_not_beat_negative_growth(self):
        df = pd.DataFrame({
            "ticker": ["MISSING", "NEGATIVE", "POSITIVE", "INFINITE"],
            "market": ["BR"] * 4,
            "ev_ebit": [5] * 4, "roic": [.2] * 4,
            "cagr_lucros": [None, -.1, .1, float("inf")],
            "liquidezmediadiaria": [1000000] * 4,
        })
        ranked, caveats, size, audit = apply_spreadsheet_mode(df, "magic_lucros")
        self.assertEqual(size, 2)
        self.assertEqual(ranked.ticker.tolist(), ["POSITIVE", "NEGATIVE"])
        self.assertTrue(any("ausentes" in c for c in caveats))

    def test_zero_growth_is_valid(self):
        df = pd.DataFrame({"ticker":["ZERO"],"market":["BR"],"ev_ebit":[5],
                           "roic":[.2],"cagr_lucros":[0.0],"liquidezmediadiaria":[1000000]})
        ranked, _, size, _ = apply_spreadsheet_mode(df, "magic_lucros")
        self.assertEqual(size, 1)
        self.assertEqual(ranked.ticker.tolist(), ["ZERO"])

    def test_missing_column_fails_closed(self):
        df = pd.DataFrame({"ticker":["A"],"market":["BR"],"ev_ebit":[5],
                           "roic":[.2],"liquidezmediadiaria":[1000000]})
        ranked, _, size, _ = apply_spreadsheet_mode(df, "magic_lucros")
        self.assertEqual(size, 0)
        self.assertTrue(ranked.empty)

if __name__ == "__main__":
    unittest.main()
