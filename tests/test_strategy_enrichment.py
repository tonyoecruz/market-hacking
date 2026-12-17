import unittest
from datetime import date,timedelta
from decimal import Decimal
from modules.bolsai_pro import monthly_drawdown
from modules.fii_research_comparison import summarize

class StrategyEnrichmentTests(unittest.TestCase):
    def test_daily_window_and_signed_drawdown(self):
        start=date(2024,1,1); end=date(2025,12,31)
        days=[start+timedelta(days=i) for i in range((end-start).days+1) if (start+timedelta(days=i)).weekday()<5]
        rows=[dict(trade_date=d.isoformat(),close=100 if d<date(2025,7,1) else 80,adjusted_close=100 if d<date(2025,7,1) else 80,traded_amount=1000000) for d in days]
        data=monthly_drawdown({"ticker":"PETR4","prices":rows},"PETR4",end)
        self.assertEqual(Decimal(data[-1]["queda_maximo"]),Decimal("-.2"))
        self.assertGreaterEqual(date.fromisoformat(data[0]["date"]),start+timedelta(days=364))
    def test_etf_missing_dynamic_not_filled(self):
        rows=[dict(model="sharpe",month=f"{2025+i//12:04d}-{i%12+1:02d}",ranking_months=13,min_eligible=11,fixed_n=10,fixed_nav="1.1" if i else "1",dynamic_n=9 if i==2 else 10,dynamic_factor="1.01",cdi_factor="1.01",sessions=20) for i in range(13)]
        r=summarize(rows,("sharpe",),[])
        self.assertEqual(r["results"][0]["fixed_pct"],10)
        self.assertIsNone(r["results"][0]["dynamic_pct"])
        self.assertFalse(r["publication_allowed"])

if __name__=="__main__":
    unittest.main()
