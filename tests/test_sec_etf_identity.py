import unittest
from datetime import date
from dataclasses import replace
from modules.sec_etf_identity import Identity,resolve

class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.day=date(2025,6,1)
        self.m=Identity("S123","C456","TEST",date(2025,1,1),None,date(2025,2,1),"a"*64)
    def test_valid(self):
        self.assertEqual(resolve("S123","C456",self.day,[self.m]),"TEST")
    def test_null_class(self):
        self.assertIsNone(resolve("S123",None,self.day,[self.m]))
    def test_future_evidence(self):
        self.assertIsNone(resolve("S123","C456",date(2025,1,15),[self.m]))
    def test_expired(self):
        self.assertIsNone(resolve("S123","C456",self.day,[replace(self.m,valid_to=date(2025,5,1))]))
    def test_ambiguous(self):
        with self.assertRaises(ValueError):
            resolve("S123","C456",self.day,[self.m,replace(self.m,ticker="OTHER")])
    def test_missing_evidence(self):
        with self.assertRaises(ValueError):
            resolve("S123","C456",self.day,[replace(self.m,evidence_digest="")])
