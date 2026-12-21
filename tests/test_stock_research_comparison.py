import unittest
from pathlib import Path
from modules.fii_research_comparison import summarize
from modules.stock_research_comparison import MODELS
from routes.engines.historical_strategy_runner import registry

class StockResearchTests(unittest.TestCase):
    def test_stock_research_official_reports_require_valid_accounting(self):
        root=Path(__file__).resolve().parents[1]/"database"/"sql"
        for filename,cte in (("ai_v3_hybrid.sql","st_official_reports"),
                             ("stock_research_comparison.sql","official_reports")):
            with self.subTest(filename=filename):
                sql=(root/filename).read_text(encoding="utf-8")
                reports=sql.split(cte+" AS MATERIALIZED (",1)[1].split("),",1)[0]
                self.assertIn("AND s.payload->>'accounting_status' = 'VALID'",reports)

    def test_model_coverage(self):
        self.assertEqual(set(MODELS),set(registry('stocks')))
        self.assertTrue(set(MODELS)<=set(registry("stocks")))
        self.assertEqual(len(registry("stocks")),18)
    def test_no_fake_missing_months(self):
        rows=[dict(model="teorico:graham",month=f"2025-{i+1:02d}",ranking_months=13,min_eligible=40,fixed_n=10,fixed_nav=1,dynamic_n=10,dynamic_factor=1,cdi_factor=1,sessions=20) for i in range(12)]
        self.assertIn("teorico:graham",summarize(rows,MODELS,[])["blocked"])
    def test_complete_fixed_and_dynamic(self):
        rows=[dict(model="teorico:graham",month=f"{2025+i//12:04d}-{i%12+1:02d}",ranking_months=13,min_eligible=40,fixed_n=10,fixed_nav=1 if i==0 else 1.1,dynamic_n=10,dynamic_factor=1.01,cdi_factor=1.01,sessions=20) for i in range(13)]
        r=summarize(rows,MODELS,[])
        self.assertFalse(r["publication_allowed"])
        self.assertEqual(r["results"][0]["fixed_pct"],10)
        self.assertAlmostEqual(r["results"][0]["dynamic_pct"],(1.01**12-1)*100,places=3)

if __name__=="__main__":
    unittest.main()
