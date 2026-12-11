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

class OtherEngineQualityTests(unittest.TestCase):
    def test_signed_drawdown_remains_rankable(self):
        df = pd.DataFrame({"ticker": ["DEEP", "SMALL", "ZERO", "MISSING"],
                           "market": ["BR"] * 4, "pl": [8] * 4, "pvp": [1] * 4,
                           "queda_maximo": [-35, -10, 0, None],
                           "liquidezmediadiaria": [1000000] * 4})
        ranked, _, size, _ = apply_spreadsheet_mode(df, "baratas")
        self.assertEqual(size, 3)
        self.assertEqual(ranked.ticker.tolist(), ["DEEP", "SMALL", "ZERO"])

    def test_net_cash_is_not_missing(self):
        df = pd.DataFrame({"ticker": ["CASH", "DEBT", "MISSING"],
                           "market": ["BR"] * 3, "div_pat": [-.2, .2, None],
                           "liq_corrente": [2] * 3, "cagr_lucros": [.1] * 3,
                           "liquidezmediadiaria": [1000000] * 3})
        ranked, _, size, _ = apply_spreadsheet_mode(df, "solidas")
        self.assertEqual(size, 2)
        self.assertEqual(ranked.ticker.tolist(), ["CASH", "DEBT"])

    def test_graham_rejects_negative_inputs(self):
        from routes.engines.teorico_engine import apply_teorico_mode
        df = pd.DataFrame({"ticker": ["GOOD", "BAD", "INF"], "price": [10] * 3,
                           "pl": [5] * 3, "pvp": [1] * 3,
                           "lpa": [2, -2, float("inf")], "vpa": [10, -10, 10],
                           "roe": [.2] * 3, "liquidezmediadiaria": [1000000] * 3})
        ranked, _, _ = apply_teorico_mode(df, "graham")
        self.assertEqual(ranked.ticker.tolist(), ["GOOD"])

    def test_fiis_reject_invalid_core_inputs(self):
        from routes.engines.fiis_engine import apply_fiis_strategy
        df = pd.DataFrame({"ticker": ["GOOD", "ZERO", "MISSING", "INF"],
                           "price": [100] * 4, "dy": [.1] * 4,
                           "pvp": [.9, 0, None, float("inf")],
                           "liquidezmediadiaria": [2000000] * 4})
        for strategy in ("renda_constante", "desconto_patrimonial", "bazin_fii",
                         "magic_fii", "qualidade_premium"):
            with self.subTest(strategy=strategy):
                ranked, _, notes = apply_fiis_strategy(df, strategy)
                self.assertEqual(ranked.ticker.tolist(), ["GOOD"])
                self.assertTrue(any("excluídos" in note for note in notes))

class CollectorNullTests(unittest.TestCase):
    def test_missing_values_remain_null_in_legacy_sources(self):
        from unittest.mock import patch
        from modules.statusinvest_extractor import (
            get_br_stocks_statusinvest, get_br_fiis_statusinvest
        )
        rows = [
            {"ticker":"MISSING","price":10,"lucros_cagr5":None,"dy":None,"p_vp":None},
            {"ticker":"ZERO","price":10,"lucros_cagr5":0,"dy":0,"p_vp":1},
        ]
        with patch("modules.statusinvest_extractor._fetch_paginated", return_value=rows):
            stocks = get_br_stocks_statusinvest().set_index("ticker")
            fiis = get_br_fiis_statusinvest().set_index("ticker")
        self.assertTrue(pd.isna(stocks.loc["MISSING","cagr_lucros"]))
        self.assertEqual(stocks.loc["ZERO","cagr_lucros"], 0)
        self.assertTrue(pd.isna(fiis.loc["MISSING","pvp"]))
        self.assertTrue(pd.isna(fiis.loc["MISSING","dy"]))
        self.assertEqual(fiis.loc["ZERO","dy"], 0)

if __name__ == "__main__":
    unittest.main()
