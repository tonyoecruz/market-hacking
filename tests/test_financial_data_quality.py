import unittest
from decimal import Decimal as D
from modules.financial_data_quality import income_diagnostic,ratio,cagr,market_cap,valuation
class QualityTests(unittest.TestCase):
    def test_attribution(self):
        self.assertEqual(income_diagnostic(335244000,0,0),"ZERO_ATTRIBUTION")
        self.assertEqual(income_diagnostic(100000,97000,0),"SMALL_RESIDUAL_REVIEW")
        self.assertEqual(income_diagnostic(100000,None,0),"MISSING_ATTRIBUTION")
        self.assertEqual(income_diagnostic(100000,90000,10000),"RECONCILED_EXISTING_TOLERANCE")
    def test_ratio(self):
        self.assertEqual(ratio("1.2","PERCENT_POINTS"),D(".012"))
        self.assertEqual(ratio("1.2","DECIMAL"),D("1.2"))
        self.assertEqual(ratio("0","DECIMAL"),0)
        self.assertIsNone(ratio("NaN","DECIMAL"))
        with self.assertRaises(ValueError): ratio("1.2","UNKNOWN")
    def test_cagr(self):
        self.assertEqual(cagr(100,100,5,True),0)
        self.assertLess(cagr(100,80,5,True),0)
        self.assertAlmostEqual(cagr(100,"161.051",5,True),D(".1"))
        for a,b in ((0,100),(-10,100),(100,-10),(None,100)):
            self.assertIsNone(cagr(a,b,5,True))
        self.assertIsNone(cagr(100,200,5))
    def test_multiclass(self):
        ref="2026-09-30";quote="2026-12-08"
        def row(k,issued,treasury,price):
            return dict(class_id=k,instrument_kind="DIRECT_SHARE",capital_date=ref,price_date=quote,
                        currency_consistent=True,scale_verified=True,scale_evidence="fixture",
                        share_scale="THOUSAND",issued=issued,treasury=treasury,price=price)
        rows=[row("ON",100,5,10),row("PN",200,10,12)]
        self.assertEqual(market_cap(rows,["ON","PN"],ref,quote,True,True),3230000)
        self.assertIsNone(market_cap(rows[:1],["ON","PN"],ref,quote,True,True))
        self.assertIsNone(market_cap(rows+[dict(rows[0],instrument_kind="UNIT")],["ON","PN"],ref,quote,True,True))
        self.assertIsNone(market_cap([dict(rows[0],scale_verified=False),rows[1]],["ON","PN"],ref,quote,True,True))
        self.assertIsNone(market_cap(rows,["ON","PN"],ref,quote,True,False))
    def test_ev_roic(self):
        r=valuation(1000,300,100,50,0,100,600,800,".34",comparable=True,lease_verified=True)
        self.assertEqual(r["ev"],1250)
        self.assertEqual(r["ev_ebit"],D("12.5"))
        self.assertAlmostEqual(r["roic_tax_scenario"],D(66)/700)
        self.assertIsNone(valuation(1000,300,100,50,0,100,600,800,".34",comparable=True)["ev_ebit"])
        r=valuation(1000,300,100,50,0,-100,600,800,".34",comparable=True,lease_verified=True)
        self.assertIsNone(r["ev_ebit"])
        self.assertLess(r["roic_tax_scenario"],0)
    def test_fii_dy_unit(self):
        import pandas as pd
        from routes.engines.fiis_engine import _dy_pct
        self.assertEqual(_dy_pct(pd.DataFrame({"dy":[.01,1.0,1.2]})).tolist(),[1,100,120])
    def test_cvm_diagnostic_blocks_parent(self):
        from modules.cvm_fundamentals import _income_status,_ttm
        p={"consolidated_net_income":D(335244000),"parent_net_income":D(0),"noncontrolling_net_income":D(0)}
        self.assertEqual(_income_status(p),"INCONSISTENT")
        self.assertIsNone(_ttm("parent_net_income",[p,p,p]))
if __name__=="__main__": unittest.main()
