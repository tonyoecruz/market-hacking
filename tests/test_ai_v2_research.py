import unittest
from modules.ai_v2_research import summarize

class AIResearchTests(unittest.TestCase):
    def rows(self,factor):
        return [dict(kind="stocks",return_month=f"2026-{i:02d}",policy_factor=factor,breadth_factor=factor,cdi_factor="1.01",covered=20) for i in range(1,13)]
    def test_below_benchmark(self):
        x=summarize(self.rows("1.005"))["stocks"]
        self.assertFalse(x["promotion_allowed"])
        self.assertEqual(x["variants"][0]["status"],"BELOW_OR_EQUAL_CDI")
    def test_outperformance_not_promotion(self):
        x=summarize(self.rows("1.02"))["stocks"]
        self.assertEqual(x["variants"][0]["status"],"RESEARCH_ONLY")
        self.assertFalse(x["promotion_allowed"])
    def test_missing_month(self):
        self.assertEqual(summarize(self.rows("1.02")[:-1])["stocks"]["variants"][0]["status"],"INSUFFICIENT_DATA")
    def test_missing_factor(self):
        self.assertEqual(summarize(self.rows(None))["stocks"]["variants"][0]["status"],"INSUFFICIENT_DATA")

if __name__=="__main__":unittest.main()
