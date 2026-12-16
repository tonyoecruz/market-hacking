import unittest
from datetime import date
import pandas as pd
from modules.sec_trailing_return_adapter import select_window,attach_sec_evidence

class SECAnnualAdapterTests(unittest.TestCase):
    def setUp(self):
        self.row=dict(series_id="S1",class_id="C1",ticker="TEST",start_month="2025-01-01",
                      end_month="2025-12-01",available_on="2026-02-20",currency=None,
                      return_basis="SEC_NPORT_FUND_REPORTED",publication_allowed=False,
                      trailing_return="0.01",monthly_factors=["1"]*11+["1.01"])
    def test_cutoff_and_currency(self):
        self.assertIsNone(select_window([self.row],"S1","C1","TEST",date(2026,2,19)))
        e=select_window([self.row],"S1","C1","TEST",date(2026,2,20))
        self.assertIsNone(e["currency"])
        self.assertEqual(e["trailing_return"],"0.01")
        self.assertIsNone(select_window([self.row],"S1","C2","TEST",date(2026,2,20)))
    def test_no_metric_override(self):
        d=pd.DataFrame([dict(series_id="S1",class_id="C1",ticker="TEST",retorno_12m=.2,currency="USD")])
        out=attach_sec_evidence(d,[self.row],date(2026,2,20))
        self.assertEqual(out.retorno_12m.iloc[0],.2)
        self.assertIsNone(out.sec_fund_reported_evidence.iloc[0]["currency"])
    def test_invalid_window(self):
        for update in (dict(start_month="2025-02-01"),dict(trailing_return=".03"),
                       dict(monthly_factors=["1"]*11),dict(publication_allowed=True)):
            with self.assertRaises(ValueError):
                select_window([dict(self.row,**update)],"S1","C1","TEST",date(2026,2,20))
