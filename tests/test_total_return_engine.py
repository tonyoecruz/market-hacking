import unittest
from datetime import date
from decimal import Decimal as D
from modules.total_return_engine import DailyObservation, daily_factors, compound

class TotalReturnTests(unittest.TestCase):
    def setUp(self):
        self.days=[date(2025,1,2),date(2025,1,3),date(2025,1,6)]
        self.rows=[DailyObservation(self.days[0],D(100),D(0),D(1),True,"USD"),
                   DailyObservation(self.days[1],D(49),D(2),D(2),True,"USD"),
                   DailyObservation(self.days[2],D(50),D(0),D(1),True,"USD")]
    def test_split_and_cash(self):
        factors=daily_factors(self.rows,self.days,"USD")
        self.assertEqual(factors[self.days[1]],D(1))
        self.assertEqual(compound(list(factors.values())),D(50)/D(49))
    def test_missing_session(self):
        with self.assertRaises(ValueError):
            daily_factors(self.rows[:2],self.days,"USD")
    def test_currency_mismatch(self):
        with self.assertRaises(ValueError):
            daily_factors(self.rows,self.days,"BRL")
    def test_unverified(self):
        self.rows[1]=DailyObservation(self.days[1],D(49),D(2),D(2),False,"USD")
        with self.assertRaises(ValueError):
            daily_factors(self.rows,self.days,"USD")
    def test_invalid_factor(self):
        with self.assertRaises(ValueError):
            compound([D("NaN")])
