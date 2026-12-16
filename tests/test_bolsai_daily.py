import unittest
from datetime import date
from decimal import Decimal
from modules.bolsai_daily import parse_quote, choose_candidates, LIMIT, CYCLE_LIMIT

class BolsaiDailyTests(unittest.TestCase):
    def test_quote_identity_and_session(self):
        data={"ticker":"PETR4","trade_date":"2026-12-15","close":45.67}
        self.assertEqual(parse_quote(data,"PETR4",date(2026,12,16)),(date(2026,12,15),Decimal("45.67")))
        for bad in (dict(data,ticker="VALE3"),dict(data,trade_date="2026-12-17"),dict(data,close="NaN"),dict(data,close=False),dict(data,close=0)):
            with self.assertRaises(ValueError):
                parse_quote(bad,"PETR4",date(2026,12,16))
    def test_budget_and_round_robin(self):
        rows=[("stocks","PETR4"),("stocks","VALE3"),("fiis","MXRF11"),("etfs","BOVA11"),("stocks","ITUB4"),("stocks","bad/path")]
        self.assertEqual(choose_candidates(rows,{"ITUB4"},4),[("stocks","ITUB4"),("stocks","PETR4"),("fiis","MXRF11"),("etfs","BOVA11")])
        self.assertEqual(CYCLE_LIMIT*2,LIMIT)
    def test_empty_and_duplicates(self):
        self.assertEqual(choose_candidates([],set(),100),[])
        self.assertEqual(choose_candidates([("stocks","PETR4"),("stocks","PETR4")],set(),100),[("stocks","PETR4")])

if __name__=="__main__":
    unittest.main()
