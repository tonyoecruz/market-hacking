import unittest
from datetime import date
from decimal import Decimal
from modules.bolsai_pro import history, indicators

class BolsaiProTests(unittest.TestCase):
    def test_history_separates_raw_and_adjusted(self):
        p={"ticker":"PETR4","prices":[{"trade_date":"2026-12-15","close":45,"adjusted_close":44,"traded_amount":100},
          {"trade_date":"2026-11-30","close":40,"adjusted_close":39,"traded_amount":100}]}
        day,close,months=history(p,"PETR4",date(2026,12,16))
        self.assertEqual(day,date(2026,12,15))
        self.assertEqual(close,Decimal("45"))
        self.assertEqual(months[0]["adjusted_close"],"39")
        self.assertEqual(months[1]["close"],"45")
        with self.assertRaises(ValueError):
            history(p,"VALE3",date(2026,12,16))
    def test_indicators_match_quote_and_units(self):
        p={"queried_ticker":"PETR4","reference_date":"2026-09-30","close_price":45,"roe":25,"roic":10,"pl":5}
        v=indicators("stocks","PETR4",p,Decimal("45"),date(2026,12,16))
        self.assertEqual(v["roe"],Decimal(".25"))
        self.assertEqual(v["pl"],Decimal("5"))
        self.assertEqual(indicators("stocks","PETR4",p,Decimal("46"),date(2026,12,16)),{})
if __name__=="__main__":
    unittest.main()
