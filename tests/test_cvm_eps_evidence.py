import unittest
from datetime import date
from fractions import Fraction
from modules.cvm_eps_evidence import reconcile_reported_eps,historical_preview
class EPSEvidenceTests(unittest.TestCase):
    def eps(self,n=1000,e=2,s=500,**kw):
        return reconcile_reported_eps(n,e,s,**dict({"single_class":True,"matched_period":True,"scale_candidate":1},**kw))
    def test_exact(self):
        r=self.eps();self.assertEqual(r["status"],"CLOSING_PROXY_CLOSE");self.assertFalse(r["publication_allowed"])
    def test_scale(self):
        self.assertEqual(self.eps(1000000,2,500,scale_candidate=1000)["status"],"CLOSING_PROXY_CLOSE")
    def test_weighting(self):
        self.assertEqual(self.eps(s=400)["status"],"WEIGHTING_OR_SCOPE_REVIEW")
    def test_loss(self):
        self.assertEqual(self.eps(-1000,-2)["status"],"CLOSING_PROXY_CLOSE")
    def test_sign_and_zero(self):
        self.assertEqual(self.eps(-1000,2)["status"],"SIGN_OR_SCOPE_REVIEW")
        self.assertEqual(self.eps(e=0)["status"],"ZERO_REPORTED_EPS")
    def test_unknown(self):
        for opts in ({"single_class":False},{"matched_period":False},{"scale_candidate":None}):
            self.assertEqual(self.eps(**opts)["status"],"REVIEW")
        self.assertEqual(self.eps(s="NaN")["status"],"REVIEW")
    def test_history(self):
        start=date(2025,1,1);end=date(2026,1,1)
        e=dict(effective_date=date(2025,6,1),security_id="TEST",kind="SPLIT",reviewed=True,document_id="fixture",source_url="https://example.invalid",event_id="1",new_shares=3,old_shares=1)
        self.assertIsNone(historical_preview(10,100,[e],start,end,"TEST"))
        r=historical_preview(10,100,[e],start,end,"TEST",coverage_verified=True)
        self.assertEqual(Fraction(*r["price_fraction"])*Fraction(*r["shares_fraction"]),1000)
        self.assertFalse(r["publication_allowed"])
