import unittest
from datetime import date
from decimal import Decimal
from hashlib import sha256
from modules.corporate_action_normalization import normalize_reviewed,build_daily_factors

class CorporateActionNormalization(unittest.TestCase):
    def setUp(self):
        self.doc=b"synthetic reviewed filing"
        self.candidate=dict(protocol="fixture",version="1",source_digest="a"*64,
                            delivery_date="2025-01-02",event_verified=False)
        self.event=dict(protocol="fixture",version="1",source_digest="a"*64,isin="BRTESTACNOR0",
                        identity_verified=True,reviewed=True,document_digest=sha256(self.doc).hexdigest(),
                        event_type="DIVIDEND",ex_date="2025-01-03",announced_on="2025-01-02",
                        payment_date="2025-01-08",currency="BRL",cash_per_old_unit="1",
                        reviewed_at="2025-01-08T12:00:00+00:00")
    def test_cash_return(self):
        e=normalize_reviewed(self.candidate,self.event,self.doc)
        days=[date(2025,1,2),date(2025,1,3)]
        self.assertEqual(build_daily_factors(e["isin"],dict(zip(days,["100","99"])),[e],days,days)[days[1]],Decimal(1))
        with self.assertRaises(ValueError):
            build_daily_factors(e["isin"],dict(zip(days,["100","99"])),[e],days,days[:1])
    def test_unreviewed_mismatch_and_duplicate(self):
        for edit in (dict(reviewed=False),dict(document_digest="b"*64),dict(version="2"),
                     dict(ex_date="2025-01-01"),dict(cash_per_old_unit="NaN")):
            with self.assertRaises(ValueError):
                normalize_reviewed(self.candidate,dict(self.event,**edit),self.doc)
        e=normalize_reviewed(self.candidate,self.event,self.doc)
        days=[date(2025,1,2),date(2025,1,3)]
        with self.assertRaises(ValueError):
            build_daily_factors(e["isin"],dict(zip(days,["100","99"])),[e,e],days,days)
    def test_split(self):
        e=normalize_reviewed(self.candidate,dict(self.event,event_type="SPLIT",cash_per_old_unit=None,
                                                new_units_per_old_unit="2"),self.doc)
        days=[date(2025,1,2),date(2025,1,3)]
        self.assertEqual(build_daily_factors(e["isin"],dict(zip(days,["100","50"])),[e],days,days)[days[1]],Decimal(1))
