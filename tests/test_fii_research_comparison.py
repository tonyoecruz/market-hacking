import unittest
from modules.fii_research_comparison import summarize,MODELS
from routes.engines.historical_strategy_runner import registry

class FIIResearchTests(unittest.TestCase):
    def test_complete_and_incomplete_dynamic(self):
        rows=[]
        for i in range(13):
            month=f"{2025+i//12:04d}-{1+i%12:02d}"
            rows.append(dict(model="magic_fii",month=month,ranking_months=13,min_eligible=50,fixed_n=10,
                fixed_nav=str(1+i*.01),dynamic_n=8 if i==6 else 10,dynamic_factor="1.01",cdi_factor="1.01",sessions=20))
        result=summarize(rows)
        self.assertFalse(result["publication_allowed"])
        self.assertEqual(result["results"][0]["fixed_pct"],12)
        self.assertIsNone(result["results"][0]["dynamic_pct"])
        self.assertIn("bazin_fii",result["blocked"])
        self.assertEqual(len(result["results"][0]["monthly"]),13)

    def test_full_fii_registry(self):
        self.assertEqual(set(MODELS),set(registry('fiis')))

    def test_missing_month_blocks_model(self):
        self.assertEqual(summarize([])["results"],[])
if __name__=="__main__":
    unittest.main()
