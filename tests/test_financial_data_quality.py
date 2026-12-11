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
    def test_small_zero_attribution_not_valid(self):
        from modules.cvm_fundamentals import _income_status
        self.assertEqual(income_diagnostic(1000,0,0),"ZERO_ATTRIBUTION")
        self.assertEqual(_income_status({"consolidated_net_income":D(1000),"parent_net_income":D(0),"noncontrolling_net_income":D(0)}),"INCONSISTENT")
    def test_no_valuation_proxy(self):
        import pandas as pd
        from routes.engines.teorico_engine import _model_valor,_model_rentabilidade
        df=pd.DataFrame({"ticker":["A"],"ev_ebit":[5],"pvp":[1],"roic":[.2],"roe":[.2],"div_pat":[.1]})
        self.assertTrue(_model_valor(df)[0].empty)
        self.assertTrue(_model_rentabilidade(df)[0].empty)
    def test_legacy_us_mapping_and_write_guard(self):
        import ast
        from pathlib import Path
        import pandas as pd
        from unittest.mock import MagicMock
        tree=ast.parse(Path("data_utils.py").read_text())
        node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="get_data_usa")
        requests=MagicMock()
        requests.post.return_value.json.return_value={"data":[{"d":["TEST",10,200000,100000000,5,2,9,15,2,1,10]}]}
        env={"requests":requests,"pd":pd,"logger":MagicMock()}
        exec(compile(ast.Module(body=[node],type_ignores=[]),"legacy_mapping","exec"),env)
        row=env["get_data_usa"]().iloc[0]
        self.assertEqual(row["ev_ebitda"],9)
        self.assertIsNone(row["ev_ebit"])
        self.assertIsNone(row["liquidezmediadiaria"])
        self.assertEqual(row["daily_turnover_proxy"],2000000)
        self.assertIsNone(row["roic"])
        tree=ast.parse(Path("scheduler/data_updater.py").read_text())
        for name in ("update_stocks_us","update_etfs_us"):
            node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==name)
            env={"DataUpdateError":RuntimeError}
            exec(compile(ast.Module(body=[node],type_ignores=[]),"legacy_guard","exec"),env)
            with self.assertRaises(RuntimeError): env[name]()
if __name__=="__main__": unittest.main()
