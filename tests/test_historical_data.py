import unittest
from datetime import date
from routes.engines.historical_data import Filing,snapshot,total_return_factor
class HistoryTests(unittest.TestCase):
    def test_no_future_revision(self):
        ref=date(2025,9,30)
        a=Filing("A",ref,date(2025,11,10),1,"a"*64,(("profit",10),))
        b=Filing("A",ref,date(2026,2,10),2,"b"*64,(("profit",20),))
        self.assertEqual(snapshot([a,b],date(2025,12,14))["A"],a)
        self.assertEqual(snapshot([a,b],date(2026,3,14))["A"],b)
    def test_conflicting_version(self):
        a=Filing("A",date(2025,9,30),date(2025,11,10),1,"a"*64,(("profit",10),))
        b=Filing("A",a.reference,a.delivered,1,"b"*64,(("profit",20),))
        self.assertEqual(snapshot([a,b],date(2025,12,14)),{})
    def test_future_reference_missing_evidence(self):
        a=Filing("A",date(2026,9,30),date(2025,11,10),1,"a"*64,())
        b=Filing("B",date(2025,9,30),date(2025,11,10),1,"",())
        self.assertEqual(snapshot([a,b],date(2025,12,14)),{})
    def test_events(self):
        self.assertAlmostEqual(total_return_factor(100,50,2,5),1.05)
        self.assertAlmostEqual(total_return_factor(100,95,1,5),1.)
        self.assertEqual(total_return_factor(100,0,0,0),0)
        with self.assertRaises(ValueError):total_return_factor(0,50)
        with self.assertRaises(ValueError):total_return_factor(100,float("nan"))
if __name__=="__main__":unittest.main()
