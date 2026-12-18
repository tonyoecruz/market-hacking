import unittest
from modules.quant_comparison import evaluate,simulate,metrics,walk_forward,trade,rolling,tax_simulation

def fixture():
    months=[f"2025-{i:02}" for i in range(1,13)]+["2026-01"]
    a=[f"A{i}" for i in range(10)];b=[f"B{i}" for i in range(10)]
    rows=[];market=[]
    for i,m in enumerate(months):
        prices={t:100*(1.02 if i%2 else 1.01)**i for t in a}
        prices.update({t:100*(1.015 if i%2 else 1.005)**i for t in b})
        market.append(dict(month=m,ibov=100*1.01**i,cdi_factor=1.009 if i else None,prices=prices))
        rows.extend([dict(model="planilha:magic",month=m,eligible=10,picks=a),dict(model="planilha:graham",month=m,eligible=10,picks=b)])
    return rows,market

class QuantTests(unittest.TestCase):
    def test_metrics_and_missing(self):
        m=metrics([1.02]*12,[1.01]*12,[1.005]*12,[.5]*12)
        self.assertAlmostEqual(m["return_pct"],(1.02**12-1)*100,places=5)
        self.assertEqual(m["turnover_annual_pct"],600)
        self.assertIsNone(metrics([1.02,None],[1.01,1.01]))
    def test_retention_cost(self):
        rows,market=fixture();r={x["month"]:x["picks"] for x in rows if x["model"]=="planilha:magic"}
        reset=simulate(r,market,1,"reset",.0013);retain=simulate(r,market,1,"retain",.0013)
        self.assertGreater(sum(reset["turn"]),sum(retain["turn"]))
        self.assertTrue(all(v==0 for v in retain["turn"][1:]))
        self.assertGreater(metrics(retain["factors"],[1.009]*12)["return_pct"],metrics(reset["factors"],[1.009]*12)["return_pct"])
    def test_walk_forward_does_not_look_ahead(self):
        rows,market=fixture()
        path={}
        for model in ("planilha:magic","planilha:graham"):
            ranks={r["month"]:r["picks"] for r in rows if r["model"]==model}
            path[(model,1,"retain")]=simulate(ranks,market,1,"retain",.0013)
        cdi=[1.009]*12;first=walk_forward(path,market,cdi,.0013,0)
        self.assertTrue(all(v is None for v in first["factors"][:6]))
        self.assertIsNotNone(first["choices"][6])
        # Change only the return being predicted and later returns. Training and selection must not change.
        for p in path.values():p["factors"][6:]=[.2]*6
        second=walk_forward(path,market,cdi,.0013,0)
        self.assertEqual(first["choices"][6],second["choices"][6])
        self.assertEqual(first["choices"][6]["training_end"],market[6]["month"])
    def test_full_registry_and_windows(self):
        rows,market=fixture()
        result=evaluate("stocks",rows,market,12,10)
        self.assertEqual(len(result["rows"]),19)
        self.assertFalse(result["publication_allowed"])
        self.assertEqual(len(result["benchmarks"]),2)
        ia=next(r for r in result["rows"] if r["model"]=="estrategia_ia")
        self.assertIsNone(ia["metrics"])
        self.assertEqual(ia["partial"]["months"],6)
        self.assertEqual(len(ia["matrix"]),6)
        self.assertEqual(evaluate("stocks",rows,market,36,10)["status"],"INSUFFICIENT_DATA")
        self.assertIsNotNone(next(r for r in evaluate("stocks",rows,market,3,10)["rows"] if r["model"]=="estrategia_ia")["metrics"])
    def test_ai_requested_reset_is_not_overwritten_by_candidate_policy(self):
        rows,market=fixture()
        paths={}
        for model in ("planilha:magic","planilha:graham"):
            ranks={r["month"]:r["picks"] for r in rows if r["model"]==model}
            paths[(model,1,"retain")]=simulate(ranks,market,1,"retain",.0013)
        cdi=[1.009]*12
        retain=walk_forward(paths,market,cdi,.0013,6,1,"retain")
        reset=walk_forward(paths,market,cdi,.0013,6,1,"reset")
        self.assertTrue(all(v is not None for v in reset["turn"]))
        self.assertGreater(sum(reset["turn"]),sum(retain["turn"]))
        self.assertEqual(retain["choices"][0],reset["choices"][0])
        self.assertGreater(metrics(retain["factors"],cdi[6:])["return_pct"],metrics(reset["factors"],cdi[6:])["return_pct"])

    def test_d1_training_excludes_return_ending_after_signal(self):
        rows,market=fixture()
        for i,m in enumerate(market):
            m["signal_date"]=m["month"]+"-28"
            m["execution_date"]=("2026-02" if i==12 else market[i+1]["month"])+"-01"
        paths={}
        for model in ("planilha:magic","planilha:graham"):
            ranks={r["month"]:r["picks"] for r in rows if r["model"]==model}
            paths[(model,1,"retain")]=simulate(ranks,market,1,"retain",.0013)
        cdi=[1.009]*12
        first=walk_forward(paths,market,cdi,.0013,0)
        self.assertIsNone(first["choices"][6])
        self.assertIsNotNone(first["choices"][7])
        self.assertLess(first["choices"][7]["training_end"],first["choices"][7]["signal_date"])
        # Both the post-signal candidate mark and the execution-day target drift
        # are unavailable when the model is selected.
        for p in paths.values():
            p["factors"][6:]=[.2]*6
            p["targets"][7]={"UNAVAILABLE":1}
        second=walk_forward(paths,market,cdi,.0013,0)
        self.assertEqual(first["choices"][7],second["choices"][7])
        self.assertEqual(first["factors"][7],second["factors"][7])

    def test_rolling(self):
        r=rolling([1.02]*12,[1.01]*12)
        self.assertEqual(r["3"]["windows"],10)
        self.assertEqual(r["12"]["beat_pct"],100)
        self.assertIsNone(r["36"]["beat_pct"])
    def test_missing_price_not_filled(self):
        rows,market=fixture();market[3]["prices"].pop("A0")
        r={x["month"]:x["picks"] for x in rows if x["model"]=="planilha:magic"}
        self.assertIsNone(simulate(r,market,1,"retain",.0013)["factors"][2])


    def test_tax_rates_and_stock_exemption(self):
        tickers=[f"A{i}" for i in range(10)]
        market=[dict(month=f"2025-{i+1:02}",prices={t:p for t in tickers}) for i,p in enumerate([100,120,120])]
        ranks={m["month"]:tickers for m in market}
        path=simulate(ranks,market,1,"reset",0)
        for kind,rate in (("stocks",.15),("fiis",.20),("etfs",.15)):
            result=tax_simulation(path,market,0,kind,0,False,10000)
            self.assertAlmostEqual(result["ir_brl"],2000*rate,places=2)
            self.assertAlmostEqual(result["return_pct"],20-20*rate,places=5)
            exempt=tax_simulation(path,market,0,kind,0,True,10000)
            self.assertAlmostEqual(exempt["ir_brl"],0 if kind=="stocks" else 2000*rate,places=2)
        large=tax_simulation(path,market,0,"stocks",0,True,100000)
        self.assertAlmostEqual(large["ir_brl"],3000,places=2)
        self.assertAlmostEqual(large["ledger"][1]["sales_brl"],120000,places=2)

    def test_tax_loss_carry(self):
        tickers=[f"A{i}" for i in range(10)]
        market=[dict(month=f"2025-{i+1:02}",prices={t:p for t in tickers}) for i,p in enumerate([100,80,110,110])]
        path=simulate({m["month"]:tickers for m in market},market,1,"reset",0)
        result=tax_simulation(path,market,0,"stocks",0,False,10000)
        self.assertAlmostEqual(result["ledger"][1]["loss_carry_brl"],2000,places=2)
        self.assertAlmostEqual(result["ir_brl"],150,places=2)

    def test_tax_three_returns_and_capital_validation(self):
        tickers=[f"A{i}" for i in range(10)]
        market=[dict(month=f"2025-{i+1:02}",prices={t:p for t in tickers}) for i,p in enumerate([100,120,130])]
        ranks={m["month"]:tickers for m in market}
        gross=simulate(ranks,market,1,"reset",0)
        net=simulate(ranks,market,1,"reset",.0013)
        taxed=tax_simulation(net,market,0,"fiis",.0013,False,100000)
        g=metrics(gross["factors"],[1,1])["return_pct"]
        n=metrics(net["factors"],[1,1])["return_pct"]
        self.assertGreater(g,n)
        self.assertGreater(n,taxed["return_pct"])
        with self.assertRaises(ValueError):
            tax_simulation(net,market,0,"stocks",.0013,True,0)
        rows,market=fixture()
        result=evaluate("stocks",rows,market,3,10,True,15000)
        self.assertEqual(result["fees"]["initial_brl"],15000)
        self.assertTrue(result["fees"]["stock_exemption"])
        model=next(r for r in result["rows"] if r["model"]=="planilha:magic")
        self.assertIsNotNone(model["tax"]["return_pct"])
        self.assertAlmostEqual(model["metrics"]["return_pct"],model["tax"]["return_pct"],places=5)

if __name__=="__main__":unittest.main()
