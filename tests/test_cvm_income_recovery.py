import unittest
from datetime import date
from decimal import Decimal as D
from copy import deepcopy
from modules.cvm_income_recovery import period_candidate,shadow_ttm,COLUMNS

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.key=("12345678901234",date(2025,12,31),1,date(2025,1,1),date(2025,12,31),"ULTIMO")
        self.original=dict(consolidated_net_income=D(100000),parent_net_income=D(0),noncontrolling_net_income=D(0))
        self.rows={("5.01","LUCRO LIQUIDO DO PERIODO"):dict(zip(COLUMNS,({D(90000)},{D(10000)},{D(100000)})))}
        self.record=dict(cnpj=self.key[0],fundamentals_as_of="2025-12-31",document_version=1,net_income_status="INCONSISTENT",consolidated_net_income_ttm=D(100000))
    def candidate(self):
        return period_candidate(self.key,self.original,self.rows,{D(100000)})
    def test_shadow_annual(self):
        before=deepcopy(self.record)
        r=shadow_ttm(self.record,[(self.key,self.original,self.candidate())])
        self.assertEqual(r["values"]["parent_net_income_ttm"],D(90000))
        self.assertFalse(r["publication_allowed"])
        self.assertEqual(before,self.record)
    def test_dra_conflict(self):
        self.assertIsNone(period_candidate(self.key,self.original,self.rows,{D(100000),D(1)}))
    def test_ambiguous_rows(self):
        self.rows[("5.02","LUCRO LIQUIDO DO PERIODO")]=next(iter(self.rows.values()))
        self.assertIsNone(self.candidate())
    def test_unbalanced(self):
        next(iter(self.rows.values()))[COLUMNS[0]]={D(80000)}
        self.assertIsNone(self.candidate())
    def test_tampered_evidence(self):
        c=self.candidate();c["evidence"]["dmpl_account"]="9"
        self.assertIsNone(shadow_ttm(self.record,[(self.key,self.original,c)]))
    def test_wrong_version(self):
        c=self.candidate();k=(*self.key[:2],2,*self.key[3:])
        self.assertIsNone(shadow_ttm(self.record,[(k,self.original,c)]))
    def test_missing_period(self):
        self.assertIsNone(shadow_ttm(self.record,[]))
    def test_quarterly_ttm(self):
        ref=date(2026,9,30); r=dict(self.record,fundamentals_as_of=ref.isoformat(),document_version=2,consolidated_net_income_ttm=D(130000))
        p=lambda t,a,b:dict(zip(("consolidated_net_income","parent_net_income","noncontrolling_net_income"),map(D,(t,a,b))))
        k2=(self.key[0],ref,2,date(2026,1,1),ref,"ULTIMO")
        k3=(self.key[0],ref,2,date(2025,1,1),date(2025,9,30),"PENULTIMO")
        result=shadow_ttm(r,[(self.key,self.original,self.candidate()),(k2,p(110000,95000,15000),None),(k3,p(80000,70000,10000),None)])
        self.assertEqual(result["values"]["parent_net_income_ttm"],D(115000))
        self.assertEqual(result["values"]["noncontrolling_net_income_ttm"],D(15000))
        self.assertIsNone(shadow_ttm(r,[(self.key,self.original,self.candidate()),(k3,p(80000,70000,10000),None),(k2,p(110000,95000,15000),None)]))
