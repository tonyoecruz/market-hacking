import unittest
from modules.ai_v4_research import summarize

class V4ResearchTests(unittest.TestCase):
    def test_outperformance_not_approved(self):
        r=summarize([dict(return_month="2025-01",relative_factor="1.02",cdi_factor="1.01")], "relative_factor",1)
        self.assertEqual(r["status"],"RESEARCH_ONLY")
        self.assertFalse(r["promotion_allowed"])
    def test_gap_not_filled(self):
        rows=[dict(return_month=m,relative_factor="1.02",cdi_factor="1.01") for m in ("2025-01","2025-03")]
        self.assertIsNone(summarize(rows,"relative_factor",2)["return_pct"])
    def test_missing_factor(self):
        r=summarize([dict(return_month="2025-01",relative_factor=None,cdi_factor="1.01")],"relative_factor",1)
        self.assertEqual(r["status"],"INSUFFICIENT_DATA")
    def test_nonpositive(self):
        with self.assertRaises(ValueError):
            summarize([dict(return_month="2025-01",relative_factor=0,cdi_factor=1.01)],"relative_factor",1)

if __name__=="__main__":
    unittest.main()
