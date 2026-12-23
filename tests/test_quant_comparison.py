import unittest
from modules.quant_comparison import evaluate,simulate,metrics,walk_forward,trade,rolling,tax_simulation,cdi_after_tax,weights,risk_picks,model_family,MODELS,stock_rank_batches,load_stock_ranks,load,ROOT,shift_month
from modules.quant_dynamic_defensive import allocation,simulate as defensive_simulate,PARAMETERS
from modules.quant_provenance import comparison_provenance
from datetime import date,timedelta
from math import prod
from copy import deepcopy
from unittest.mock import Mock, patch
from types import ModuleType, SimpleNamespace
import importlib.util
import sys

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
        self.assertEqual(len(result["rows"]),18)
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

    def test_cdi_regressive_exact_days(self):
        start=date(2024,1,1)
        for days,rate in ((180,22.5),(181,20),(360,20),(361,17.5),(720,17.5),(721,15)):
            with self.subTest(days=days):
                market=[{"execution_date":start.isoformat()},{"execution_date":(start+timedelta(days=days)).isoformat()}]
                result=cdi_after_tax([1.15],market)
                self.assertEqual(result["days"],days)
                self.assertEqual(result["rate_pct"],rate)
                self.assertAlmostEqual(prod(result["factors"])-1,.15*(1-rate/100))
                self.assertAlmostEqual(prod(cdi_after_tax([.95],market)["factors"]),.95)
        self.assertIsNone(cdi_after_tax([1.1],[{"month":"2024-01"},{"month":"2024-07"}]))

    def test_cdi_intermediate_redemption_not_monthly_compounding_tax(self):
        start=date(2024,1,1)
        market=[{"valuation_date":start+timedelta(days=d)} for d in (0,180,361)]
        result=cdi_after_tax([1.07,1.08],market)
        self.assertAlmostEqual(prod(result["factors"]),1+(1.07*1.08-1)*.825)

    def test_greenblatt_deduplication_and_independent_ai_models(self):
        self.assertNotIn("planilha:greenblatt",MODELS["stocks"])
        self.assertIn("teorico:greenblatt",MODELS["stocks"])
        self.assertEqual(model_family("planilha:magic"),model_family("teorico:greenblatt"))
        self.assertEqual(model_family("planilha:magic"),model_family("planilha:greenblatt"))
        rows,market=fixture()
        ranks={x["month"]:x["picks"] for x in rows if x["model"]=="planilha:magic"}
        path=simulate(ranks,market,1,"retain",.0013)
        paths={(model,1,"retain"):path for model in ("planilha:magic","planilha:greenblatt","teorico:greenblatt")}
        result=walk_forward(paths,market,[1.009]*12,.0013,6)
        self.assertTrue(all(c is None for c in result["choices"]))
        paths[("planilha:graham",1,"retain")]=path
        result=walk_forward(paths,market,[1.009]*12,.0013,6)
        self.assertIsNotNone(result["choices"][0])
        self.assertEqual(len({model_family(c["model"]) for c in result["choices"][0]["models"]}),2)

    def test_sector_cap_and_equal_weight(self):
        tickers=[f"A{i}" for i in range(20)]
        sectors={t:str(i//4) for i,t in enumerate(tickers)}
        selected=risk_picks(tickers,sectors,2)
        self.assertEqual(len(selected),10)
        self.assertEqual(selected,["A0","A1","A4","A5","A8","A9","A12","A13","A16","A17"])
        self.assertEqual(len(risk_picks(tickers,{},2)),0)
        self.assertEqual(weights(selected,"equal"),dict.fromkeys(selected,.1))
        self.assertAlmostEqual(weights(selected)[selected[0]],10/55)
        rows,market=fixture()
        ranks={r["month"]:r["picks"] for r in rows if r["model"]=="planilha:magic"}
        self.assertEqual(simulate(ranks,market,1,"retain",0,weighting="equal")["targets"][0],
                         dict.fromkeys(ranks[market[0]["month"]],.1))

    def test_dynamic_defensive_regimes_no_lookahead_and_costs(self):
        tickers=[f"A{i}" for i in range(12)]
        sectors={t:str(i//2) for i,t in enumerate(tickers)}
        def scenario(favorable):
            market=[]
            for i in range(16):
                y,m=2025+i//12,1+i%12
                d=date(y+int(m==12),1 if m==12 else m+1,1)
                prices={t:100*(1.05 if j<favorable else .98)**i for j,t in enumerate(tickers)}
                prices["IVVB11"]=100*1.04**i
                market.append(dict(month=f"{y}-{m:02}",signal_date=(d-timedelta(days=1)).isoformat(),
                    execution_date=d.isoformat(),prices=prices,ibov=100*1.01**i,cdi_factor=1.01 if i else None))
            return market
        cdi=[1.01]*15
        for count,regime in ((12,"Ofensivo"),(4,"Diversificado"),(0,"Defensivo")):
            market=scenario(count)
            decision,reason=allocation(market,cdi,8,tickers,sectors)
            self.assertIsNone(reason)
            self.assertEqual(decision["regime"],regime)
            target=decision["target"]
            self.assertAlmostEqual(sum(target.values()),1.)
            for sector in set(sectors.values()):
                self.assertLessEqual(sum(sectors.get(t)==sector for t in target),2)
            if count==4:
                self.assertEqual(target["IVVB11"],.25)
                self.assertAlmostEqual(target["CDI"],.55)
            if count==0:self.assertEqual(target,{"CDI":1.})
            later=deepcopy(market)
            for row in later[8:]:row["prices"]={t:9000 for t in row["prices"]}
            self.assertEqual(allocation(later,cdi,8,tickers,sectors)[0],decision)
            candidates={row["month"]:tickers for row in market}
            gross=defensive_simulate(market,cdi,8,candidates,sectors,0,100000)
            net=defensive_simulate(market,cdi,8,candidates,sectors,.0013,100000)
            taxed=defensive_simulate(market,cdi,8,candidates,sectors,.0013,100000,False,True)
            self.assertTrue(all(x is not None for x in net["factors"]))
            self.assertTrue(all(int(x["signal_date"][5:7]) in (3,6,9,12) for x in net["decisions"]))
            self.assertGreaterEqual(prod(gross["factors"])+1e-10,prod(net["factors"]))
            self.assertGreater(prod(net["factors"]),prod(taxed["factors"]))
            self.assertGreater(taxed["ir_brl"],0)
        with self.assertRaises(TypeError):
            PARAMETERS["sector_cap"]=3
        market=scenario(12);market[8]["prices"].clear()
        result=defensive_simulate(market,cdi,8,{r["month"]:tickers for r in market},sectors,.0013,100000)
        self.assertIsNone(result["factors"][0])
        self.assertEqual(result["decisions"][0]["reason"],"MISSING_D1_PRICE")

    def test_input_provenance_changes_when_price_changes(self):
        rows,market=fixture()
        first=comparison_provenance(market,rows,{})
        second=comparison_provenance(market,list(reversed(rows)),{})
        self.assertEqual(first["input_sha256"],second["input_sha256"])
        market[0]["prices"]["A0"]+=1
        third=comparison_provenance(market,rows,{})
        self.assertNotEqual(first["market_sha256"],third["market_sha256"])
        self.assertNotEqual(first["price_series_sha256"]["A0"],third["price_series_sha256"]["A0"])
        self.assertEqual(first["cdi_series_sha256"],third["cdi_series_sha256"])

    def test_36_month_partial_coverage_rebases_only_actual_returns_and_benchmarks(self):
        # 44 valuation marks include D+1 warmup. All market data exist, but
        # rankings start in 2025-11, exactly as in the historical coverage gap.
        first=date(2023,4,1);market=[];rows=[]
        a=[f"A{i}" for i in range(10)];b=[f"B{i}" for i in range(10)]
        nav_a=nav_b=100.
        for i in range(44):
            signal_month=shift_month(first,i)
            execution=shift_month(signal_month,1)
            nav_a*=1.04 if i%2 else 1.005
            nav_b*=1.03 if i%3 else .99
            m=signal_month.isoformat()[:7]
            prices={**dict.fromkeys(a,nav_a),**dict.fromkeys(b,nav_b)}
            market.append({"month":m,"signal_date":(execution-timedelta(days=1)).isoformat(),
                "execution_date":execution.isoformat(),"prices":prices,
                "ibov":100*1.005**i,"cdi_factor":1.01 if i else None})
            if m>="2025-11":
                for model,picks in (("planilha:magic",a),("planilha:graham",b),("estrategia_ia",a)):
                    rows.append({"model":model,"month":m,"eligible":10,"picks":picks})
        sectors={t:str(i//2) for i,t in enumerate(a+b)}
        result=evaluate("stocks",rows,market,36,10,sectors=sectors)
        self.assertEqual(result["window"][0],"2023-11")
        self.assertEqual(result["window"][-1],"2026-11")
        full_cdi=result["benchmarks"][0]["after_tax"]
        self.assertEqual(full_cdi["rate_pct"],15)
        self.assertEqual(full_cdi["days"],1096)
        indexed={r["model"]:r for r in result["rows"]}
        for model in ("planilha:magic","planilha:graham","estrategia_ia_legado"):
            r=indexed[model]
            self.assertIsNone(r["metrics"])
            self.assertIsNone(r["gross"])
            self.assertIsNone(r["tax"]["return_pct"])
            self.assertIsNone(r["tax_metrics"])
            self.assertEqual(r["complete_months"],12)
            for basis,key in (("net","points"),("gross","gross_points"),("tax","tax_points")):
                with self.subTest(model=model,basis=basis):
                    c=r["coverage"][basis]
                    self.assertEqual((c["from"],c["to"],c["months"]),("2025-11","2026-11",12))
                    self.assertEqual(c["cdi_days"],365)
                    self.assertEqual(c["cdi_ir_rate_pct"],17.5)
                    self.assertAlmostEqual(c["cdi_pct"],(1.01**12-1)*100,places=5)
                    self.assertAlmostEqual(c["cdi_after_tax_pct"],(1.01**12-1)*82.5,places=5)
                    self.assertAlmostEqual(c["ibov_pct"],(1.005**12-1)*100,places=5)
                    self.assertNotEqual(c["cdi_after_tax_pct"],full_cdi["metrics"]["return_pct"])
                    self.assertTrue(all(p["pct"] is None for p in r[key][:24]))
                    self.assertEqual(r[key][24]["pct"],0.)
                    self.assertEqual(c["return_pct"],r[key][-1]["pct"])
        # The walk-forward candidate paths must recover from the leading gap,
        # yet train on six completed months strictly before the D+1 signal.
        walk=indexed["estrategia_ia"]
        self.assertIsNone(walk["metrics"])
        self.assertEqual(walk["coverage"]["net"]["from"],"2026-06")
        self.assertEqual(walk["coverage"]["net"]["months"],5)
        self.assertEqual(walk["coverage"]["tax"]["months"],5)
        first_choice=next(c for c in walk["choices"] if c)
        self.assertLess(first_choice["training_end"],first_choice["signal_date"])
        self.assertEqual(first_choice["training_start"],"2025-12-01")
        defensive=indexed["ia_dynamic_defensive"]
        for basis in ("net","gross","tax"):
            c=defensive["coverage"][basis]
            self.assertEqual((c["from"],c["to"],c["months"]),("2025-12","2026-11",11))
            self.assertAlmostEqual(c["ibov_pct"],(1.005**11-1)*100,places=5)
            self.assertNotEqual(c["cdi_after_tax_pct"],full_cdi["metrics"]["return_pct"])
        # A 12-month independently initiated window produces the same partial
        # results, but is eligible for the integral metrics of that window.
        short=evaluate("stocks",rows,market,12,10)
        full=next(r for r in short["rows"] if r["model"]=="planilha:magic")
        partial=indexed["planilha:magic"]
        self.assertIsNotNone(full["metrics"])
        self.assertIsNotNone(full["tax_metrics"])
        for basis in ("net","gross","tax"):
            self.assertEqual(full["coverage"][basis],partial["coverage"][basis])
        empty=indexed["teorico:bazin"]
        self.assertIsNone(empty["coverage"]["net"])
        self.assertTrue(all(p["pct"] is None for p in empty["points"]))

    def test_partial_coverage_resumes_after_interior_gap_without_bridging(self):
        rows,market=fixture()
        for i,row in enumerate(market):
            row["valuation_date"]=shift_month(date(2025,1,1),i).isoformat()
        # Rankings are missing at the beginning and again after two actual
        # holding months. Later rankings do not authorize a fictitious bridge.
        rows=[r for r in rows if r["month"] not in ("2025-01","2025-04")]
        result=evaluate("stocks",rows,market,12,10)
        model=next(r for r in result["rows"] if r["model"]=="planilha:magic")
        self.assertIsNone(model["metrics"])
        for basis,key in (("net","points"),("gross","gross_points"),("tax","tax_points")):
            c=model["coverage"][basis]
            self.assertEqual((c["from"],c["to"],c["months"]),("2025-02","2026-01",10))
            self.assertEqual([(x["from"],x["to"],x["months"]) for x in c["segments"]],
                             [("2025-02","2025-04",2),("2025-05","2026-01",8)])
            self.assertIsNone(c["return_pct"])
            self.assertIsNone(c["cdi_after_tax_pct"])
            self.assertIsNone(model[key][0]["pct"])
            self.assertEqual(model[key][1]["pct"],0.)
            self.assertIsNotNone(model[key][3]["pct"])
            self.assertEqual(model[key][4]["pct"],0.)
            self.assertTrue(model[key][4]["segment_start"])
            self.assertTrue(all(p["pct"] is not None for p in model[key][4:]))
            self.assertEqual(c["segments"][0]["cdi_ir_rate_pct"],22.5)
            self.assertAlmostEqual(c["segments"][1]["cdi_pct"],(1.009**8-1)*100,places=5)
        # No synthetic carryover of capital or tax basis: restart matches an
        # independent run on the same interval.
        ranks={r["month"]:r["picks"] for r in rows if r["model"]=="planilha:magic"}
        resumed=simulate(ranks,market,1,"retain",.0013)
        independent=simulate(ranks,market,1,"retain",.0013,4)
        self.assertEqual(resumed["factors"][4:],independent["factors"])
        self.assertEqual(tax_simulation(resumed,market,0,"stocks",.0013)["factors"][4:],
                         tax_simulation(independent,market,4,"stocks",.0013)["factors"])
        # Never turn missing reference data into a flat benchmark.
        market[2]["cdi_factor"]=None
        market[2]["ibov"]=None
        model=next(r for r in evaluate("stocks",rows,market,12,10)["rows"] if r["model"]=="planilha:magic")
        c=model["coverage"]["net"]["segments"][0]
        self.assertIsNotNone(c["return_pct"])
        self.assertIsNone(c["cdi_pct"])
        self.assertIsNone(c["cdi_after_tax_pct"])
        self.assertIsNone(c["ibov_pct"])

    def test_defensive_restarts_only_at_next_quarter(self):
        from modules.quant_dynamic_defensive import CASH
        market=[]
        for i in range(12):
            m=shift_month(date(2025,1,1),i)
            market.append(dict(month=m.isoformat()[:7],signal_date=m.isoformat(),
                execution_date=(m+timedelta(days=1)).isoformat(),prices={}))
        cdi=[1.01]*11;cdi[4]=None
        decision=dict(target={CASH:1.},regime="Defensivo",covered=10,universe=10)
        with patch("modules.quant_dynamic_defensive.allocation",return_value=(decision,None)):
            for tax in (False,True):
                result=defensive_simulate(market,cdi,0,{}, {},.0013,10000.,tax=tax)
                self.assertTrue(all(x is None for x in result["factors"][4:5]))
                self.assertIsNotNone(result["factors"][5])  # June scheduled signal
                independent=defensive_simulate(market,cdi,5,{}, {},.0013,10000.,tax=tax)
                self.assertEqual(result["factors"][5:],independent["factors"])
                self.assertIsNone(result["ir_brl"])

    def test_stock_rank_windows_and_batches(self):
        end=date(2026,12,1)
        for months,expected_start,expected_count in ((12,date(2025,4,1),7),(36,date(2023,4,1),15)):
            with self.subTest(months=months):
                batches=list(stock_rank_batches(end,months,"d1"))
                self.assertEqual(len(batches),expected_count)
                self.assertEqual(batches[0]["batch_start"],expected_start)
                self.assertEqual(batches[-1]["batch_end"],end)
                lengths=[(b["batch_end"].year-b["batch_start"].year)*12+
                    b["batch_end"].month-b["batch_start"].month for b in batches]
                self.assertEqual(sum(lengths),months+1+7)
                self.assertTrue(all(1<=n<=3 for n in lengths))
                self.assertTrue(all(a["batch_end"]==b["batch_start"] for a,b in zip(batches,batches[1:])))
        proxy=list(stock_rank_batches(end,12,"proxy"))
        self.assertEqual(proxy[0]["batch_start"],date(2025,5,1))

    def test_stock_rank_official_reports_require_valid_accounting(self):
        sql=(ROOT/"quant_stocks_ranks.sql").read_text()
        official_reports=sql.split("official_reports AS MATERIALIZED (",1)[1].split("), growth_reports",1)[0]
        self.assertIn("AND s.payload->>'accounting_status' = 'VALID'",official_reports)

    def test_stock_rank_batches_bind_dates_and_collect_results_once(self):
        sql=(ROOT/"quant_stocks_ranks.sql").read_text()
        self.assertNotIn("interval '13 months'",sql)
        self.assertIn("CAST(:batch_start AS date)",sql)
        self.assertIn("CAST(:batch_end AS date)",sql)
        batches=list(stock_rank_batches(date(2026,12,1),36,"d1"))
        conn=Mock()
        rows=[{"model":"z","month":p["batch_start"].isoformat()[:7]} for p in batches]
        def execute(statement,params):
            self.assertEqual(set(statement.compile().params),{"batch_start","batch_end"})
            idx=batches.index(params)
            result=Mock()
            result.mappings.return_value.all.return_value=[rows[idx]]
            return result
        conn.execute.side_effect=execute
        result=load_stock_ranks(conn,sql,batches)
        self.assertEqual(result,rows)
        self.assertEqual(conn.execute.call_count,len(batches))
        self.assertEqual([call.args[1] for call in conn.execute.call_args_list],batches)

    def test_stock_proxy_load_uses_same_window_for_prices_and_ranks(self):
        end=date(2026,12,1)
        rank_results=[]
        conn=Mock()
        engine=Mock()
        engine.begin.return_value.__enter__=Mock(return_value=conn)
        engine.begin.return_value.__exit__=Mock(return_value=False)
        def execute(statement,params=None):
            sql=str(statement)
            result=Mock()
            if sql.startswith("SELECT date_trunc"):
                result.scalar_one.return_value=end
            elif sql.startswith("WITH calendar"):
                self.assertEqual(params,{"tickers":[],"batch_start":date(2023,5,1),"batch_end":end})
                self.assertIn("CAST(:batch_start AS date)",sql)
                self.assertIn("CAST(:batch_end AS date)",sql)
                result.mappings.return_value.all.return_value=[]
            elif "WITH prices AS MATERIALIZED" in sql:
                rank_results.append(params)
                result.mappings.return_value.all.return_value=[]
            return result
        conn.execute.side_effect=execute
        with patch("modules.quant_provenance.evidence_manifest",return_value={}), patch("modules.quant_comparison.evaluate",return_value={"status":"INSUFFICIENT_DATA"}) as evaluate_mock:
            load(engine,"stocks",36,10)
        self.assertEqual(rank_results,list(stock_rank_batches(end,36,"proxy")))
        self.assertEqual(evaluate_mock.call_args.args[:5],("stocks",[],[],36,10))

    def test_stock_d1_load_includes_requested_warmup_calendar(self):
        end=date(2026,12,1)
        benchmark=[{"date":shift_month(end,-n).isoformat()[:7]+"-28"} for n in range(61,0,-1)]
        for months in (12,36):
            with self.subTest(months=months):
                conn=Mock()
                engine=Mock()
                engine.begin.return_value.__enter__=Mock(return_value=conn)
                engine.begin.return_value.__exit__=Mock(return_value=False)
                rank_params=[]
                def execute(statement,params=None):
                    sql=str(statement)
                    result=Mock()
                    if sql.startswith("SELECT date_trunc"):
                        result.scalar_one.return_value=end
                    elif "WITH prices AS MATERIALIZED" in sql:
                        rank_params.append(params)
                        result.mappings.return_value.all.return_value=[]
                    elif "dataset='MONTHLY_BENCHMARK'" in sql:
                        result.scalar.return_value={"monthly":benchmark}
                    elif "dataset='EXECUTION_SESSIONS'" in sql:
                        self.assertEqual(params,{"tickers":["IVVB11"]})
                        result.all.return_value=[("IBOV",{}),("IVVB11",{})]
                    else:
                        result.all.return_value=[]
                    return result
                conn.execute.side_effect=execute
                def build(calendar,assets,signals,rates):
                    self.assertEqual(signals,[r["date"] for r in benchmark[-(months+8):]])
                    self.assertIn("IVVB11",assets)
                    return [{"month":d[:7]} for d in signals]
                with patch("modules.quant_execution_evidence.build_market",side_effect=build) as build_mock, patch("modules.quant_provenance.evidence_manifest",return_value={}), patch("modules.quant_comparison.evaluate",return_value={"status":"INSUFFICIENT_DATA"}) as evaluate_mock:
                    load(engine,"stocks",months,10,execution_mode="d1")
                self.assertEqual(rank_params,list(stock_rank_batches(end,months,"d1")))
                build_mock.assert_called_once()
                self.assertEqual(len(evaluate_mock.call_args.args[2]),months+8)

    def test_quant_endpoint_logs_safe_sqlstate_and_window(self):
        from fastapi import HTTPException
        from sqlalchemy.exc import OperationalError
        from pathlib import Path
        auth=ModuleType("routes.auth")
        auth.get_current_user_from_cookie=lambda:None
        db=ModuleType("database.db_manager")
        db.DatabaseManager=lambda:SimpleNamespace(engine=object())
        bolsai=ModuleType("modules.bolsai_daily")
        bolsai.owner=lambda user:True
        spec=importlib.util.spec_from_file_location("quant_endpoint_test",
            Path(__file__).resolve().parents[1]/"routes/strategy_lab.py")
        route=importlib.util.module_from_spec(spec)
        class DriverError(Exception):
            pgcode="57014"
            diag=SimpleNamespace(message_primary="canceling statement due to statement timeout")
        secret="postgresql://user:SECRET_PASSWORD@host/?token=SECRET_TOKEN"
        errors=[(OperationalError("SELECT "+secret,{"secret":secret},DriverError(secret)),"57014"),
                (RuntimeError(secret),"N/A")]
        with patch.dict(sys.modules,{"routes.auth":auth,"database.db_manager":db,"modules.bolsai_daily":bolsai}):
            spec.loader.exec_module(route)
            for exc,state in errors:
                with self.subTest(state=state), patch("modules.quant_comparison.load",side_effect=exc):
                    with self.assertLogs("quant_endpoint_test",level="ERROR") as logs:
                        with self.assertRaises(HTTPException) as ctx:
                            route.quantitative_comparison("stocks",36,10,"d1",user=object(),
                                weighting="equal",sector_cap=2)
                    self.assertEqual(ctx.exception.status_code,503)
                    self.assertEqual(ctx.exception.detail,"Motor quantitativo indisponível ou dados inconsistentes")
                    entry=" ".join(logs.output)
                    for expected in ("SQLSTATE="+state,"type="+type(exc).__name__,"kind=stocks",
                            "months=36","execution_mode=d1","weighting=equal","sector_cap=2"):
                        self.assertIn(expected,entry)
                    if state=="57014":
                        self.assertIn("canceling statement due to statement timeout",entry)
                    self.assertNotIn("SECRET_PASSWORD",entry)
                    self.assertNotIn("SECRET_TOKEN",entry)
                    self.assertNotIn("SELECT",entry)
                    self.assertIsNone(logs.records[0].exc_info)

    def test_fii_total_return_exempt_income_amortization_and_20pct_ir(self):
        tickers=[f"F{i:02}11" for i in range(10)]
        # Scenario 1: Flat cota (100 -> 100 -> 100) + 1% monthly tax-exempt Rendimento, full reset sale.
        m_rend=[
            dict(month="2025-01",execution_date="2025-02-03",prices={t:100. for t in tickers},
                 distributions={t:{"rend_yield":0.01,"amort_yield":0.0} for t in tickers}),
            dict(month="2025-02",execution_date="2025-03-03",prices={t:100. for t in tickers},
                 distributions={t:{"rend_yield":0.01,"amort_yield":0.0} for t in tickers}),
            dict(month="2025-03",execution_date="2025-04-01",prices={t:100. for t in tickers}),
        ]
        ranks={m["month"]:tickers for m in m_rend}
        path_rend=simulate(ranks,m_rend,1,"reset",0.)
        self.assertAlmostEqual(path_rend["factors"][0],1.01,places=8)
        self.assertAlmostEqual(path_rend["factors"][1],1.01,places=8)
        tax_rend=tax_simulation(path_rend,m_rend,0,"fiis",0.,True,100000.)
        # Rendimento is tax-exempt for PF and increases basis on reinvestment -> 0 IR even on full sale.
        self.assertEqual(tax_rend["ir_brl"],0.0)
        self.assertAlmostEqual(tax_rend["return_pct"],(1.01**2-1)*100,places=5)
        self.assertEqual(tax_rend["ledger"][0]["exempt_income_brl"],1000.0)

        # Scenario 2: +10% price gain + 1% Rendimento, sold at Month 2 even with sales <= R$ 20k and stock_exemption=True.
        m_gain=[
            dict(month="2025-01",execution_date="2025-02-03",prices={t:100. for t in tickers},
                 distributions={t:{"rend_yield":0.01,"amort_yield":0.0} for t in tickers}),
            dict(month="2025-02",execution_date="2025-03-03",prices={t:110. for t in tickers},
                 distributions={t:{"rend_yield":0.0,"amort_yield":0.0} for t in tickers}),
            dict(month="2025-03",execution_date="2025-04-01",prices={t:110. for t in tickers}),
        ]
        path_gain=simulate(ranks,m_gain,1,"reset",0.)
        tax_gain=tax_simulation(path_gain,m_gain,0,"fiis",0.,True,10000.)
        # Capital gain is R$ 1,000 (20% IR = R$ 200); R$ 100 Rendimento is exempt; no R$ 20k stock exemption!
        self.assertAlmostEqual(tax_gain["ir_brl"],200.0,places=2)
        self.assertFalse(tax_gain["ledger"][1]["exempt"])
        self.assertAlmostEqual(tax_gain["return_pct"],9.0,places=5)

        # Scenario 3: Amortizacao abates cost basis -> selling at unchanged cota (100 -> 100) realizes 20% IR on amortized amount!
        m_amort=[
            dict(month="2025-01",execution_date="2025-02-03",prices={t:100. for t in tickers},
                 distributions={t:{"rend_yield":0.0,"amort_yield":0.05} for t in tickers}),
            dict(month="2025-02",execution_date="2025-03-03",prices={t:100. for t in tickers},
                 distributions={t:{"rend_yield":0.0,"amort_yield":0.0} for t in tickers}),
            dict(month="2025-03",execution_date="2025-04-01",prices={t:100. for t in tickers}),
        ]
        path_amort=simulate(ranks,m_amort,1,"reset",0.)
        tax_amort=tax_simulation(path_amort,m_amort,0,"fiis",0.,False,100000.)
        self.assertEqual(tax_amort["ledger"][0]["amortization_brl"],5000.0)
        self.assertAlmostEqual(tax_amort["ir_brl"],1000.0,places=2)
        self.assertAlmostEqual(tax_amort["return_pct"],4.0,places=5)

        # Scenario 4: Pure return-of-capital amortization where cota drops 5% (100 -> 95) + 5% Amortizacao -> 0 gain, 0 IR.
        m_amort_neutral=[
            dict(month="2025-01",execution_date="2025-02-03",prices={t:100. for t in tickers},
                 distributions={t:{"rend_yield":0.0,"amort_yield":0.05} for t in tickers}),
            dict(month="2025-02",execution_date="2025-03-03",prices={t:95. for t in tickers},
                 distributions={t:{"rend_yield":0.0,"amort_yield":0.0} for t in tickers}),
            dict(month="2025-03",execution_date="2025-04-01",prices={t:95. for t in tickers}),
        ]
        path_neutral=simulate(ranks,m_amort_neutral,1,"reset",0.)
        tax_neutral=tax_simulation(path_neutral,m_amort_neutral,0,"fiis",0.,False,100000.)
        self.assertAlmostEqual(tax_neutral["ir_brl"],0.0,places=2)
        self.assertAlmostEqual(tax_neutral["return_pct"],0.0,places=5)

    def test_fii_xfix11_benchmark_and_double_count_guard_end_to_end(self):
        from modules.quant_execution_evidence import compact, build_market, attach_fii_d1_evidence
        tickers=[f"F{i:02}11" for i in range(10)]
        months=[f"2025-{m:02}" for m in range(1,13)]+["2026-01"]+["2026-02"]
        ibov_prices=[];asset_prices={t:[] for t in tickers};xfix_prices=[];signals=[];rates={}
        for idx,m in enumerate(months):
            first_day=f"{m}-02"
            last_day=f"{m}-28"
            ibov_prices.extend([{"trade_date":first_day,"close":100+idx,"adjusted_close":100+idx,"traded_amount":1000},
                                {"trade_date":last_day,"close":100+idx,"adjusted_close":100+idx,"traded_amount":1000}])
            xfix_prices.extend([{"trade_date":first_day,"close":10*(1.01**idx),"adjusted_close":10*(1.01**idx),"traded_amount":1000},
                                {"trade_date":last_day,"close":10*(1.01**idx),"adjusted_close":10*(1.01**idx),"traded_amount":1000}])
            rates[first_day]="0.04";rates[last_day]="0.04"
            if idx<13:
                signals.append(last_day)
            for t in tickers:
                # F0011 has vendor-adjusted prices changing every month (adj != close): guard must prevent double-counting.
                adj=100*(1.01**idx) if t=="F0011" else 100.
                asset_prices[t].extend([{"trade_date":first_day,"close":100.,"adjusted_close":adj,"traded_amount":1000},
                                        {"trade_date":last_day,"close":100.,"adjusted_close":adj,"traded_amount":1000}])
        start_d,end_d=date(2025,1,1),date(2026,2,28)
        cal=compact({"ticker":"IBOV","prices":ibov_prices},"IBOV",start_d,end_d)
        xfix=compact({"ticker":"XFIX11","prices":xfix_prices},"XFIX11",start_d,end_d)
        assets={t:compact({"ticker":t,"prices":p},t,start_d,end_d) for t,p in asset_prices.items()}
        divs={t:{"payments":[{"ex_date":f"{months[idx+1]}-15","value_per_share":"1.00","type":"Rendimento","adjusted":"false"}
                             for idx in range(12)]} for t in tickers}
        market=build_market(cal,assets,signals,rates)
        attach_fii_d1_evidence(market,cal,assets,divs,xfix)
        self.assertTrue(all(r["distributions"]["F0011"]["double_count_guarded"] for r in market[:-1]))
        self.assertTrue(all(not r["distributions"]["F0111"]["double_count_guarded"] for r in market[:-1]))
        rank_rows=[{"model":"bazin_fii","month":m,"eligible":10,"picks":tickers} for m in months[:13]]
        res=evaluate("fiis",rank_rows,market,12,10,False,100000.,"equal")
        self.assertEqual([b["model"] for b in res["benchmarks"]],["CDI","IBOV","XFIX11 (proxy IFIX)"])
        xfix_bm=res["benchmarks"][2]
        self.assertAlmostEqual(xfix_bm["metrics"]["return_pct"],(1.01**12-1)*100,places=4)
        bazin=next(r for r in res["rows"] if r["model"]=="bazin_fii")
        # Both F0011 (1% via adjusted_close, cash guarded) and F0111..F0911 (0% price + 1% unadjusted cash) earn 1%/month gross!
        self.assertAlmostEqual(bazin["gross"]["return_pct"],(1.01**12-1)*100,places=4)

    def test_fii_selection_qualidade_premium_and_magic_fii_guards(self):
        import pandas as pd
        from routes.engines.fiis_engine import apply_fiis_strategy
        sql=(ROOT/"quant_fiis_ranks.sql").read_text(encoding="utf-8")
        self.assertIn("multicategoria",sql)
        self.assertIn("escritórios|escritorios",sql)
        self.assertIn("residencial",sql)
        self.assertIn("títulos|titulos",sql)
        self.assertNotIn("|outros",sql)
        self.assertIn("liq>500000 AND pvp BETWEEN .45 AND 1.50 AND NOT split_pvp_mismatch",sql)
        self.assertIn("ORDER BY (dy*sustain) DESC",sql)
        self.assertIn("h.reference_date>=m.d-interval '270 days'",sql)
        self.assertIn("FROM property_signals WHERE liq>500000 AND vacancy<.10 AND pvp<1.20 AND property_count>3",sql)
        # Ensure stock ranking SQL and VALID accounting guard were untouched.
        stock_sql=(ROOT/"quant_stocks_ranks.sql").read_text(encoding="utf-8")
        self.assertIn("AND s.payload->>'accounting_status' = 'VALID'",stock_sql)

        # Qualidade Premium accepts Multicategoria / Escritórios / Residencial brick FIIs with >500k liquidity,
        # rejects <=500k liquidity and Papel/Recebíveis/Outros.
        rows=[]
        segs=["Multicategoria","Escritórios","Residencial","Logística","Shoppings",
              "Lajes Corporativas","Híbrido","Hospital","Multicategoria","Escritórios",
              "Outros","Títulos e Val. Mob.","Recebíveis Imobiliários","Multicategoria - CRI","Logística"]
        for i,seg in enumerate(segs):
            liq=400_000. if i==14 else 750_000. if i in (8,9) else 1_500_000.
            rows.append(dict(ticker=f"QP{i:02}11",price=100.,dy=.09,pvp=.95,
                             liquidezmediadiaria=liq,vacancia=.04,qtd_imoveis=5,segmento=seg))
        df_qp=pd.DataFrame(rows)
        ranked_qp,_,_=apply_fiis_strategy(df_qp,"qualidade_premium")
        self.assertEqual(len(ranked_qp),10)
        self.assertTrue({"QP0811","QP0911"}.issubset(set(ranked_qp.ticker)))
        self.assertFalse(set(ranked_qp.ticker)&{"QP1011","QP1111","QP1211","QP1311","QP1411"})

        # Magic FII blocks low liquidity (<=500k), split-distorted P/VP, and ranks sustainable DY above yield traps.
        df_magic=pd.DataFrame([
            dict(ticker="SUST11",price=90.,vpa=100.,pvp=0.90,dy=0.11,liquidezmediadiaria=1_000_000.),
            dict(ticker="TRAP11",price=90.,vpa=100.,pvp=0.90,dy=0.25,liquidezmediadiaria=1_000_000.),
            dict(ticker="ILLQ11",price=80.,vpa=100.,pvp=0.80,dy=0.12,liquidezmediadiaria=250_000.),
            dict(ticker="SPLT11",price=10.,vpa=100.,pvp=0.10,dy=0.12,liquidezmediadiaria=2_000_000.),
            dict(ticker="STALE11",price=10.,vpa=100.,pvp=0.85,dy=0.12,liquidezmediadiaria=2_000_000.),
        ])
        ranked_magic,_,_=apply_fiis_strategy(df_magic,"magic_fii")
        self.assertEqual(ranked_magic.ticker.tolist(),["SUST11","TRAP11"])

    def test_fii_d1_load_fetches_xfix11_and_dividends_without_touching_stocks(self):
        from modules.quant_execution_evidence import compact
        tickers=[f"F{i:02}11" for i in range(10)]
        months=[f"2025-{m:02}" for m in range(1,13)]+["2026-01"]+["2026-02"]
        def make_hist(t,step):
            pts=[]
            for idx,m in enumerate(months):
                v=step(idx)
                pts.extend([{"trade_date":f"{m}-02","close":v,"adjusted_close":v,"traded_amount":1000},
                            {"trade_date":f"{m}-28","close":v,"adjusted_close":v,"traded_amount":1000}])
            return compact({"ticker":t,"prices":pts},t,date(2025,1,1),date(2026,2,28))
        cal=make_hist("IBOV",lambda i:100+i)
        xfix=make_hist("XFIX11",lambda i:10*(1.01**i))
        assets={t:make_hist(t,lambda i:100.) for t in tickers}
        divs={t:{"payments":[{"ex_date":f"{months[i+1]}-15","value_per_share":"1.00","type":"Rendimento","adjusted":"false"} for i in range(12)]} for t in tickers}
        ranks=[{"model":"bazin_fii","month":m,"eligible":10,"picks":tickers} for m in months[:13]]
        benchmark={"monthly":[{"date":f"{m}-28"} for m in months[:13]]}
        rates=[]
        for m in months:
            rates.extend([(f"{m}-02","0.04"),(f"{m}-28","0.04")])
        conn=Mock();engine=Mock()
        engine.begin.return_value.__enter__=Mock(return_value=conn)
        engine.begin.return_value.__exit__=Mock(return_value=False)
        def execute(statement,params=None):
            sql=str(statement);res=Mock()
            if "quant_fiis_ranks" in sql or "WITH prices AS (" in sql:
                res.mappings.return_value.all.return_value=ranks
            elif "dataset='EXECUTION_SESSIONS'" in sql:
                self.assertIn("XFIX11",params["tickers"])
                res.all.return_value=[("IBOV",cal),("XFIX11",xfix),*assets.items()]
            elif "dataset='MONTHLY_BENCHMARK'" in sql:
                res.scalar.return_value=benchmark
            elif "financial_reference_rates" in sql:
                res.all.return_value=rates
            elif "dataset='DIVIDENDS'" in sql:
                self.assertEqual(params,{"tickers":sorted(tickers)})
                res.all.return_value=list(divs.items())
            else:
                res.mappings.return_value.all.return_value=[]
            return res
        conn.execute.side_effect=execute
        with patch("modules.quant_provenance.evidence_manifest",return_value={}):
            out=load(engine,"fiis",12,10,execution_mode="d1")
        self.assertEqual(out["status"],"EXPLORATORY_ONLY")
        self.assertEqual([b["model"] for b in out["benchmarks"]],["CDI","IBOV","XFIX11 (proxy IFIX)"])
        bazin=next(r for r in out["rows"] if r["model"]=="bazin_fii")
        self.assertEqual(bazin["complete_months"],12)
        self.assertGreater(bazin["tax"]["return_pct"],10.)
        self.assertEqual(bazin["tax"]["ir_brl"],0.0)

    def test_fii_buy_and_hold_zero_rebalance_sales_zero_turnover_ir_and_basis_reinvestment(self):
        cohort_a=[f"FA{i:02}11" for i in range(10)]
        cohort_b=[f"FB{i:02}11" for i in range(10)]
        all_tickers=cohort_a+cohort_b
        months=[f"2025-{m:02}" for m in range(1,13)]+["2026-01"]
        market=[];rank_rows=[]
        for idx,m in enumerate(months):
            exec_day=shift_month(date(2025,2,1),idx).isoformat()
            # Every FII cota appreciates +2%/month AND pays 1% Rendimento (+ 2% Amortizacao in month 5).
            prices={t:100.*(1.02**idx) for t in all_tickers}
            dists={t:{"rend_yield":0.01,"amort_yield":0.02 if idx==5 else 0.0} for t in all_tickers}
            row={"month":m,"signal_date":f"{m}-28","execution_date":exec_day,"prices":prices,
                 "ibov":100.*(1.008**idx),"xfix11":10.*(1.012**idx),"cdi_factor":1.009 if idx else None}
            if idx<12:
                row["distributions"]=dists
            market.append(row)
            # Rotate rankings every single month between cohort_a and cohort_b!
            rank_rows.append({"model":"bazin_fii","month":m,"eligible":10,"picks":cohort_b if idx%2 else cohort_a})

        for weighting in ("linear","equal"):
            with self.subTest(weighting=weighting):
                monthly=evaluate("fiis",rank_rows,market,12,10,False,100000.,weighting,rebalance_mode="monthly")
                hold=evaluate("fiis",rank_rows,market,12,10,False,100000.,weighting,rebalance_mode="buy_and_hold")
                self.assertEqual(monthly["rebalance_mode"],"monthly")
                self.assertEqual(hold["rebalance_mode"],"buy_and_hold")
                self.assertEqual(hold["risk"]["rebalance_mode"],"buy_and_hold")
                self.assertEqual([b["model"] for b in hold["benchmarks"]],["CDI","IBOV","XFIX11 (proxy IFIX)"])
                self.assertIsNotNone(hold["benchmarks"][0]["after_tax"])

                m_row=next(r for r in monthly["rows"] if r["model"]=="bazin_fii")
                h_row=next(r for r in hold["rows"] if r["model"]=="bazin_fii")

                # Monthly mode rotates cohorts every month -> pays turnover fees and 20% IR on appreciated sales.
                self.assertGreater(m_row["tax"]["rebalance_sales_count"],0)
                self.assertGreater(m_row["tax"]["total_sales_brl"],0.)
                self.assertGreater(m_row["tax"]["ir_brl"],0.)

                # Buy & Hold enters ONCE on first D+1 session and makes ZERO rebalance sales over all 12 months.
                self.assertEqual(h_row["complete_months"],12)
                self.assertEqual(h_row["tax"]["rebalance_sales_count"],0)
                self.assertEqual(h_row["tax"]["total_sales_brl"],0.0)
                self.assertTrue(all(e["sales_brl"]==0.0 for e in h_row["tax"]["ledger"]))
                self.assertEqual(h_row["tax"]["ir_brl"],0.0)

                # Zero ongoing fee/IR drag after initial entry: net return == after-tax return, and beats monthly turnover!
                self.assertAlmostEqual(h_row["metrics"]["return_pct"],h_row["tax"]["return_pct"],places=5)
                self.assertGreater(h_row["metrics"]["return_pct"],m_row["metrics"]["return_pct"])
                self.assertGreater(h_row["tax"]["return_pct"],m_row["tax"]["return_pct"])
                self.assertLess(h_row["metrics"]["turnover_annual_pct"],m_row["metrics"]["turnover_annual_pct"])

                # Verify ongoing monthly Rendimento reinvestment into fiscal basis and Amortizacao abatement:
                # Initial basis = R$ 100,000.00; Rendimento adds to basis, while Amortizacao abates old basis before reinvestment
                # (so net basis growth equals exempt_income_brl, while final_brl includes price gain + Rendimento + Amortizacao).
                self.assertGreater(h_row["tax"]["exempt_income_brl"],10000.)
                self.assertGreater(h_row["tax"]["amortization_brl"],2000.)
                self.assertAlmostEqual(h_row["tax"]["final_basis_brl"],100000.+h_row["tax"]["exempt_income_brl"],places=1)
                self.assertGreater(h_row["tax"]["final_brl"],h_row["tax"]["final_basis_brl"])

        # Confirm simulation-level zero costs and zero turnover in months 2..12 for Buy & Hold.
        ranks_map={r["month"]:r["picks"] for r in rank_rows}
        sim_hold=simulate(ranks_map,market,1,"retain",0.0013,0,weighting="equal",buy_and_hold=True)
        sim_gross=simulate(ranks_map,market,1,"retain",0.0,0,weighting="equal",buy_and_hold=True)
        self.assertEqual(sim_hold["turn"][1:],[0.0]*11)
        self.assertEqual(sim_hold["costs"][1:],[0.0]*11)
        for a,b in zip(sim_hold["factors"][1:],sim_gross["factors"][1:]):
            self.assertAlmostEqual(a,b,places=12)

    def test_buy_and_hold_restricted_for_stocks_and_zero_regression(self):
        rows,market=fixture()
        with self.assertRaises(ValueError):
            evaluate("stocks",rows,market,12,10,rebalance_mode="buy_and_hold")
        with self.assertRaises(ValueError):
            load(Mock(),"stocks",12,10,rebalance_mode="buy_and_hold")
        for kind in ("fiis","etfs"):
            with self.assertRaises(ValueError):
                evaluate(kind,rows,market,12,10,rebalance_mode="invalid_mode")
        # Default evaluate("stocks", ...) is bit-for-bit identical to explicit rebalance_mode="monthly".
        default_res=evaluate("stocks",rows,market,12,10)
        monthly_res=evaluate("stocks",rows,market,12,10,rebalance_mode="monthly")
        self.assertEqual(default_res["rows"],monthly_res["rows"])
        self.assertEqual(default_res["benchmarks"],monthly_res["benchmarks"])

    def test_etf_buy_and_hold_zero_turnover_ir_ndiv11_basis_and_continuous_12m_36m_coverage(self):
        core_a=["NDIV11","BOVA11","IVVB11","PIBB11","B5P211","IRFM11","SPXI11","IMAB11","WRLD11","DIVO11"]
        core_b=["NDIV11","NASD11","GOLD11","SMAL11","ACWI11","XINA11","EURP11","IB5M11","BRAX11","XFIX11"]
        all_etfs=sorted(set(core_a)|set(core_b))
        # 44 boundaries (43 return intervals: 2023-04 .. 2026-11) cover both 12m and 36m + 7m D+1 walk-forward warmup.
        start_month=date(2023,4,1)
        market=[];rank_rows=[]
        for idx in range(44):
            m_date=shift_month(start_month,idx)
            exec_date=shift_month(m_date,1)
            m=m_date.isoformat()[:7]
            prices={t:100.*((1.014 if t in core_a else 1.012)**idx) for t in all_etfs}
            dists={t:{"rend_yield":0.008 if t=="NDIV11" else 0.0,"amort_yield":0.0} for t in all_etfs}
            row={"month":m,"signal_date":(exec_date-timedelta(days=1)).isoformat(),
                 "execution_date":exec_date.isoformat(),"prices":prices,
                 "ibov":100.*(1.008**idx),"cdi_factor":1.009 if idx else None}
            if idx<43:
                row["distributions"]=dists
            market.append(row)
            # Rotate rankings across months so monthly mode incurs turnover and 15% capital-gains IR,
            # while Buy & Hold holds the initial D+1 basket continuously without sales.
            rank_rows.extend([
                {"model":"boglehead","month":m,"eligible":20,"picks":core_b if idx%2 else core_a},
                {"model":"sharpe","month":m,"eligible":20,"picks":core_a if idx%2 else core_b},
                {"model":"momentum","month":m,"eligible":20,"picks":list(reversed(core_a if idx%3 else core_b))},
                {"model":"renda_etf","month":m,"eligible":20,"picks":core_a if idx%4 else core_b},
                {"model":"estrategia_ia","month":m,"eligible":20,"picks":core_b if idx%3 else core_a},
            ])

        for window_months in (12,36):
            with self.subTest(months=window_months):
                # Pass initial_brl=20000 and stock_exemption=True to verify ETFs NEVER receive R$ 20k stock exemption on sales.
                monthly=evaluate("etfs",rank_rows,market,window_months,10,True,20000.,"equal",rebalance_mode="monthly")
                hold=evaluate("etfs",rank_rows,market,window_months,10,True,20000.,"equal",rebalance_mode="buy_and_hold")
                self.assertEqual(hold["status"],"EXPLORATORY_ONLY")
                self.assertEqual(hold["rebalance_mode"],"buy_and_hold")
                self.assertEqual([b["model"] for b in hold["benchmarks"]],["CDI","IBOV"])

                m_idx={r["model"]:r for r in monthly["rows"]}
                h_idx={r["model"]:r for r in hold["rows"]}
                for model_name in ("boglehead","sharpe","momentum","renda_etf","estrategia_ia_legado","estrategia_ia"):
                    with self.subTest(months=window_months,model=model_name):
                        hr=h_idx[model_name]
                        mr=m_idx[model_name]
                        # Continuous full-window coverage (12/12 and 36/36, single segment, no split!).
                        self.assertEqual(hr["complete_months"],window_months)
                        self.assertEqual(mr["complete_months"],window_months)
                        self.assertIsNotNone(hr["metrics"])
                        self.assertIsNotNone(hr["tax_metrics"])
                        for basis_key in ("net","gross","tax"):
                            cov=hr["coverage"][basis_key]
                            self.assertIsNotNone(cov)
                            self.assertEqual(cov["months"],window_months)
                            self.assertNotIn("segments",cov)

                        # Buy & Hold: zero rebalance sales, zero 15% turnover IR, NDIV11 dividends reinvested in basis.
                        self.assertEqual(hr["tax"]["rebalance_sales_count"],0)
                        self.assertEqual(hr["tax"]["total_sales_brl"],0.0)
                        self.assertEqual(hr["tax"]["ir_brl"],0.0)
                        self.assertTrue(all(e["sales_brl"]==0.0 for e in hr["tax"]["ledger"]))
                        self.assertGreater(hr["tax"]["exempt_income_brl"],0.0)
                        self.assertAlmostEqual(hr["tax"]["final_basis_brl"],20000.+hr["tax"]["exempt_income_brl"],places=1)
                        self.assertAlmostEqual(hr["metrics"]["return_pct"],hr["tax"]["return_pct"],places=5)

                        # Monthly mode rotates cohorts -> pays 15% IR (no R$ 20k stock exemption even when sales <= R$ 20k).
                        self.assertGreater(mr["tax"]["rebalance_sales_count"],0)
                        self.assertGreater(mr["tax"]["ir_brl"],0.0)
                        self.assertTrue(all(not e["exempt"] for e in mr["tax"]["ledger"]))
                        self.assertGreater(hr["tax"]["return_pct"],mr["tax"]["return_pct"])

    def test_etf_sql_ranks_contract_d1_load_and_ui_default_buy_and_hold(self):
        from pathlib import Path
        from modules.quant_execution_evidence import compact
        sql=(ROOT/"quant_etfs_ranks.sql").read_text(encoding="utf-8")
        for expected_model in ("'boglehead'","'sharpe'","'momentum'","'renda_etf'","'estrategia_ia'"):
            self.assertIn(expected_model,sql)
        self.assertIn("FROM public.etfs e WHERE e.market='BR'",sql)
        self.assertIn("interval '44 months'",sql)
        self.assertIn("dataset='EXECUTION_SESSIONS'",sql)
        self.assertIn("dataset='DIVIDENDS'",sql)
        self.assertIn("NDIV11",sql)
        # Confirm quant_stocks_ranks.sql and VALID filter remain untouched.
        stock_sql=(ROOT/"quant_stocks_ranks.sql").read_text(encoding="utf-8")
        self.assertIn("AND s.payload->>'accounting_status' = 'VALID'",stock_sql)

        # Confirm UI pre-selects Buy & Hold for both FIIs and ETFs while keeping Stocks locked to monthly.
        js=(Path(__file__).resolve().parents[1]/"static/js/quant_comparison.js").read_text(encoding="utf-8")
        self.assertIn('const canHold=btn.dataset.kind==="fiis"||btn.dataset.kind==="etfs";',js)
        self.assertIn('rebalanceMode.value=canHold?"buy_and_hold":"monthly";rebalanceMode.disabled=!canHold;',js)

        # End-to-end D+1 load() test for ETFs in Buy & Hold mode.
        tickers=["NDIV11","BOVA11","IVVB11","PIBB11","B5P211","IRFM11","SPXI11","IMAB11","WRLD11","DIVO11"]
        months=[f"2025-{m:02}" for m in range(1,13)]+["2026-01"]+["2026-02"]
        def make_hist(t,step):
            pts=[]
            for idx,m in enumerate(months):
                v=step(idx)
                pts.extend([{"trade_date":f"{m}-02","close":v,"adjusted_close":v,"traded_amount":500000},
                            {"trade_date":f"{m}-28","close":v,"adjusted_close":v,"traded_amount":500000}])
            return compact({"ticker":t,"prices":pts},t,date(2025,1,1),date(2026,2,28))
        cal=make_hist("IBOV",lambda i:100+i)
        assets={t:make_hist(t,lambda i:100.*(1.01**i)) for t in tickers}
        divs={"NDIV11":{"payments":[{"ex_date":f"{months[i+1]}-15","value_per_share":"0.75","type":"Dividendo","adjusted":"false"} for i in range(12)]}}
        ranks=[{"model":mdl,"month":m,"eligible":15,"picks":tickers}
               for mdl in ("boglehead","sharpe","momentum","renda_etf","estrategia_ia")
               for m in months[:13]]
        benchmark={"monthly":[{"date":f"{m}-28"} for m in months[:13]]}
        rates=[]
        for m in months:
            rates.extend([(f"{m}-02","0.04"),(f"{m}-28","0.04")])
        conn=Mock();engine=Mock()
        engine.begin.return_value.__enter__=Mock(return_value=conn)
        engine.begin.return_value.__exit__=Mock(return_value=False)
        def execute(statement,params=None):
            s=str(statement);res=Mock()
            if "WITH catalog(ticker" in s:
                res.mappings.return_value.all.return_value=ranks
            elif "dataset='EXECUTION_SESSIONS'" in s:
                self.assertEqual(params,{"tickers":sorted(tickers)})
                res.all.return_value=[("IBOV",cal),*assets.items()]
            elif "dataset='MONTHLY_BENCHMARK'" in s:
                res.scalar.return_value=benchmark
            elif "financial_reference_rates" in s:
                res.all.return_value=rates
            elif "dataset='DIVIDENDS'" in s:
                self.assertEqual(params,{"tickers":sorted(tickers)})
                res.all.return_value=list(divs.items())
            else:
                res.mappings.return_value.all.return_value=[]
            return res
        conn.execute.side_effect=execute
        with patch("modules.quant_provenance.evidence_manifest",return_value={}):
            out=load(engine,"etfs",12,10,execution_mode="d1",rebalance_mode="buy_and_hold")
        self.assertEqual(out["status"],"EXPLORATORY_ONLY")
        self.assertEqual(out["rebalance_mode"],"buy_and_hold")
        self.assertEqual([b["model"] for b in out["benchmarks"]],["CDI","IBOV"])
        for mdl in ("boglehead","sharpe","momentum","renda_etf","estrategia_ia_legado"):
            r=next(x for x in out["rows"] if x["model"]==mdl)
            self.assertEqual(r["complete_months"],12)
            self.assertEqual(r["tax"]["rebalance_sales_count"],0)
            self.assertEqual(r["tax"]["ir_brl"],0.0)
            self.assertGreater(r["tax"]["exempt_income_brl"],0.0)

if __name__=="__main__":unittest.main()


