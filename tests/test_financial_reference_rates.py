import unittest
from datetime import date
from decimal import Decimal
from modules.financial_reference_rates import parse, compound_bcb

class References(unittest.TestCase):
    def test_bcb(self):
        rows=parse(b'[{"data":"02/01/2025","valor":"0.05"},{"data":"03/01/2025","valor":"0.05"}]',"SGS12",date(2025,1,2),date(2025,1,3))
        self.assertEqual(compound_bcb(rows),Decimal("0.00100025"))
    def test_fred(self):
        rows=parse(b"observation_date,DGS3MO\n2025-01-02,4.25\n2025-01-03,.\n","DGS3MO",date(2025,1,2),date(2025,1,3))
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["unit"],"percent_annual")
        with self.assertRaises(ValueError):
            compound_bcb(rows)
    def test_duplicate(self):
        with self.assertRaises(ValueError):
            parse(b"DATE,DGS3MO\n2025-01-02,4\n2025-01-02,5\n","DGS3MO",date(2025,1,2),date(2025,1,3))

    def test_annualized_audit(self):
        from modules.financial_reference_rates import audit_annualized
        start=date(2025,1,2)
        d=parse(b'[{"data":"02/01/2025","valor":"0.05"}]',"SGS11",start,start)
        a=parse(b'[{"data":"02/01/2025","valor":"13.42"}]',"SGS1178",start,start)
        self.assertEqual(audit_annualized(d,a)["count"],1)
        self.assertEqual(audit_annualized(d,a)["mismatches"],0)
        a[0]["value"]="10"
        self.assertEqual(audit_annualized(d,a)["mismatches"],1)
        a[0]["series"]="SGS4389"
        with self.assertRaises(ValueError):
            audit_annualized(d,a)
