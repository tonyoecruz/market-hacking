import unittest
from datetime import date
from modules.cvm_corporate_actions import quantities,reconcile_scale,class_reconciliation,adjustment_candidate,parse_fre_reference
class CorporateActionTests(unittest.TestCase):
    def setUp(self):
        self.start=date(2025,1,1);self.end=date(2026,1,1)
        self.event=dict(effective_date=date(2025,6,1),security_id="ISIN_TEST",kind="SPLIT",reviewed=True,document_id="cvm-fixture",source_url="https://example.invalid",event_id="1",new_shares=3,old_shares=1)
    def test_scale_unit(self):
        self.assertEqual(reconcile_scale((10,5,15),(10,5,15),same_date=True,paid_in=True)["factor"],1)
    def test_scale_thousand(self):
        self.assertEqual(reconcile_scale((10,5,15),(10000,5000,15000),same_date=True,paid_in=True)["factor"],1000)
    def test_no_inference(self):
        for a,b in (((10,5,15),(20,10,30)),((10,5,15),(15000,0,15000))):
            self.assertIsNone(reconcile_scale(a,b,same_date=True,paid_in=True)["factor"])
        self.assertIsNone(reconcile_scale((10,5,15),(10,5,15),same_date=False,paid_in=True)["factor"])
        self.assertIsNone(reconcile_scale((10,5,15),(10,5,15),same_date=True,paid_in=False)["factor"])
    def test_invalid_quantities(self):
        for v in ((1,2,4),(1,-1,0),(1.5,2,3.5),("NaN",0,1)):
            self.assertIsNone(quantities(v))
    def test_classes(self):
        self.assertTrue(class_reconciliation(100,[("A",30),("B",70)]))
        self.assertFalse(class_reconciliation(100,[("A",30),("A",70)]))
        self.assertFalse(class_reconciliation(100,[("A",30)]))
    def test_coverage_gate(self):
        self.assertIsNone(adjustment_candidate([self.event],self.start,self.end,"ISIN_TEST"))
    def test_exact_fraction(self):
        e=dict(self.event,event_id="2",kind="REVERSE_SPLIT",effective_date=date(2025,9,1),new_shares=1,old_shares=2)
        r=adjustment_candidate([e,self.event],self.start,self.end,"ISIN_TEST",coverage_verified=True)
        self.assertEqual((r["factor_numerator"],r["factor_denominator"]),(3,2))
        self.assertFalse(r["publication_allowed"])
    def test_unreviewed_or_duplicate(self):
        for events in ([dict(self.event,reviewed=False)],[self.event,self.event],[dict(self.event,kind="BUYBACK")]):
            self.assertIsNone(adjustment_candidate(events,self.start,self.end,"ISIN_TEST",coverage_verified=True))
    def test_fre_dates(self):
        for value in ("2026-09-30","30/09/2026","2026-09-30 00:00:00"):
            self.assertEqual(parse_fre_reference(value),date(2026,9,30))
        for value in ("2026","2026-02-30","09/2026",""):
            self.assertIsNone(parse_fre_reference(value))
