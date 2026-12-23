import unittest
from datetime import date
from modules.quant_execution_evidence import compact,execution,build_market,fii_interval_distributions,attach_fii_d1_evidence,attach_fii_proxy_evidence,attach_etf_d1_evidence,attach_etf_proxy_evidence

def fixture(ticker,dates,volume=1000):
    return compact({"ticker":ticker,"prices":[{"trade_date":d,"close":100,"adjusted_close":99,"traded_amount":volume} for d in dates]},ticker,date(2025,8,1),date(2025,10,1))

class ExecutionEvidenceTests(unittest.TestCase):
    def test_next_session_not_same_day(self):
        calendar=fixture("IBOV",["2025-09-02","2025-08-29","2025-09-01"],0)
        asset=fixture("PETR4",["2025-08-29","2025-09-01","2025-09-02"])
        r=execution(calendar,asset,"2025-08-29")
        self.assertEqual(r["execution_date"],"2025-09-01")
        self.assertFalse(r["independently_certified"])
    def test_missing_session_never_filled(self):
        calendar=fixture("IBOV",["2025-08-29","2025-09-01"],0)
        asset=fixture("PETR4",["2025-08-29","2025-09-02"])
        self.assertIsNone(execution(calendar,asset,"2025-08-29"))
        self.assertIsNone(execution(calendar,asset,"2025-08-28"))
    def test_no_traded_volume_blocks(self):
        calendar=fixture("IBOV",["2025-08-29","2025-09-01"],0)
        asset=fixture("PETR4",["2025-08-29","2025-09-01"],0)
        self.assertIsNone(execution(calendar,asset,"2025-08-29"))
    def test_common_execution_boundaries(self):
        calendar=fixture("IBOV",["2025-08-29","2025-09-01","2025-09-30","2025-10-01"],0)
        asset=fixture("PETR4",["2025-08-29","2025-09-01","2025-09-30","2025-10-01"])
        late=fixture("VALE3",["2025-08-29","2025-09-02","2025-09-30","2025-10-01"])
        r=build_market(calendar,{"PETR4":asset,"VALE3":late},["2025-08-29","2025-09-30"],{"2025-09-30":"0.05","2025-10-01":"0.05"})
        self.assertEqual([x["execution_date"] for x in r],["2025-09-01","2025-10-01"])
        self.assertNotIn("VALE3",r[0]["prices"])
        self.assertIn("VALE3",r[1]["prices"])
        self.assertAlmostEqual(float(r[1]["cdi_factor"]),1.0005**2)
        r=build_market(calendar,{"PETR4":asset},["2025-08-29","2025-09-30"],{"2025-10-01":"0.05"})
        self.assertIsNone(r[1]["cdi_factor"])

    def test_duplicate_date(self):
        with self.assertRaises(ValueError):
            fixture("PETR4",["2025-08-29","2025-08-29"])

    def test_fii_distributions_ex_date_boundaries_and_double_count_guard(self):
        payments=[
            {"ex_date":"2025-09-01","value_per_share":"0.90","type":"Rendimento","adjusted":"false"},
            {"ex_date":"2025-09-15","value_per_share":"1.00","type":"Rendimento","adjusted":"false"},
            {"ex_date":"2025-10-01","value_per_share":"0.50","type":"Amortizacao","adjusted":"false"},
            {"ex_date":"2025-10-02","value_per_share":"1.10","type":"Rendimento","adjusted":"false"},
            {"ex_date":"2025-09-20","value_per_share":"0.80","type":"Rendimento","adjusted":"true"},
        ]
        normal=fii_interval_distributions("2025-09-01","2025-10-01","100","100","99","99",payments)
        self.assertFalse(normal["double_count_guarded"])
        self.assertAlmostEqual(normal["rend_yield"],0.01,places=8)
        self.assertAlmostEqual(normal["amort_yield"],0.005,places=8)
        # Pre-split month where a 1:10 split happened later: adj/close is 0.10 at both ends.
        # Unadjusted cash must be divided by raw close (100), not adjusted_close (10).
        presplit=fii_interval_distributions("2025-09-01","2025-10-01","100","10","99","9.9",payments)
        self.assertFalse(presplit["double_count_guarded"])
        self.assertAlmostEqual(presplit["rend_yield"],0.01,places=8)
        self.assertAlmostEqual(presplit["amort_yield"],0.005,places=8)
        # Vendor already adjusted adjusted_close inside the interval: block cash to prevent double count.
        guarded=fii_interval_distributions("2025-09-01","2025-10-01","100","98.5","99","99",payments)
        self.assertTrue(guarded["double_count_guarded"])
        self.assertEqual(guarded["rend_yield"],0.0)
        self.assertEqual(guarded["amort_yield"],0.0)

    def test_attach_fii_d1_and_proxy_evidence_with_xfix11(self):
        calendar=fixture("IBOV",["2025-08-29","2025-09-01","2025-09-30","2025-10-01"],0)
        hglg=fixture("HGLG11",["2025-08-29","2025-09-01","2025-09-30","2025-10-01"])
        xfix=compact({"ticker":"XFIX11","prices":[
            {"trade_date":"2025-08-29","close":10,"adjusted_close":10,"traded_amount":50000},
            {"trade_date":"2025-09-01","close":10.2,"adjusted_close":10.2,"traded_amount":50000},
            {"trade_date":"2025-09-30","close":10.4,"adjusted_close":10.4,"traded_amount":50000},
            {"trade_date":"2025-10-01","close":10.5,"adjusted_close":10.5,"traded_amount":50000},
        ]},"XFIX11",date(2025,8,1),date(2025,10,1))
        divs={"HGLG11":{"payments":[{"ex_date":"2025-09-15","value_per_share":"0.99","type":"Rendimento","adjusted":"false"}]}}
        market=build_market(calendar,{"HGLG11":hglg},["2025-08-29","2025-09-30"],{"2025-09-30":"0.05","2025-10-01":"0.05"})
        attach_fii_d1_evidence(market,calendar,{"HGLG11":hglg},divs,xfix)
        self.assertEqual([r.get("xfix11") for r in market],["10.2","10.5"])
        self.assertAlmostEqual(market[0]["distributions"]["HGLG11"]["rend_yield"],0.0099,places=6)
        proxy=[{"month":"2025-08","valuation_date":"2025-08-29","prices":{"HGLG11":99}},
               {"month":"2025-09","valuation_date":"2025-09-30","prices":{"HGLG11":99}}]
        mp={"HGLG11":{"ticker":"HGLG11","monthly":[{"date":"2025-08-29","close":"100","adjusted_close":"100"},
                                                   {"date":"2025-09-30","close":"100","adjusted_close":"100"}]}}
        xmp={"ticker":"XFIX11","monthly":[{"date":"2025-08-29","close":"10","adjusted_close":"10"},
                                          {"date":"2025-09-30","close":"10.4","adjusted_close":"10.4"}]}
        attach_fii_proxy_evidence(proxy,mp,divs,xmp)
        self.assertEqual([r.get("xfix11") for r in proxy],["10","10.4"])
        self.assertAlmostEqual(proxy[0]["distributions"]["HGLG11"]["rend_yield"],0.0099,places=6)

    def test_etf_distributions_dividendo_and_rendimento_with_double_count_guard(self):
        payments=[
            {"ex_date":"2025-09-10","value_per_share":"0.80","type":"Dividendo","adjusted":"false"},
            {"ex_date":"2025-09-25","value_per_share":"0.20","type":"Rendimento","adjusted":"false"},
            {"ex_date":"2025-09-20","value_per_share":"0.50","type":"Dividendo","adjusted":"true"},
        ]
        # Default FII mode ignores type="Dividendo"; ETF mode (include_dividends=True) includes both.
        fii_only=fii_interval_distributions("2025-09-01","2025-10-01","100","100","101","101",payments)
        self.assertAlmostEqual(fii_only["rend_yield"],0.002,places=8)
        etf_dist=fii_interval_distributions("2025-09-01","2025-10-01","100","100","101","101",payments,include_dividends=True)
        self.assertFalse(etf_dist["double_count_guarded"])
        self.assertAlmostEqual(etf_dist["rend_yield"],0.01,places=8)
        # Double-count guard blocks cash addition if adjusted_close already absorbed the distribution.
        guarded=fii_interval_distributions("2025-09-01","2025-10-01","100","99","101","101",payments,include_dividends=True)
        self.assertTrue(guarded["double_count_guarded"])
        self.assertEqual(guarded["rend_yield"],0.0)

        calendar=fixture("IBOV",["2025-08-29","2025-09-01","2025-09-30","2025-10-01"],0)
        ndiv=compact({"ticker":"NDIV11","prices":[
            {"trade_date":"2025-08-29","close":100,"adjusted_close":100,"traded_amount":500000},
            {"trade_date":"2025-09-01","close":100,"adjusted_close":100,"traded_amount":500000},
            {"trade_date":"2025-09-30","close":101,"adjusted_close":101,"traded_amount":500000},
            {"trade_date":"2025-10-01","close":102,"adjusted_close":102,"traded_amount":500000},
        ]},"NDIV11",date(2025,8,1),date(2025,10,1))
        divs={"NDIV11":{"payments":payments}}
        market=build_market(calendar,{"NDIV11":ndiv},["2025-08-29","2025-09-30"],{"2025-09-30":"0.05","2025-10-01":"0.05"})
        attach_etf_d1_evidence(market,calendar,{"NDIV11":ndiv},divs)
        self.assertNotIn("xfix11",market[0])
        self.assertAlmostEqual(market[0]["distributions"]["NDIV11"]["rend_yield"],0.01,places=8)

        proxy=[{"month":"2025-08","valuation_date":"2025-08-29","prices":{"NDIV11":100}},
               {"month":"2025-09","valuation_date":"2025-09-30","prices":{"NDIV11":101}}]
        mp={"NDIV11":{"ticker":"NDIV11","monthly":[{"date":"2025-08-29","close":"100","adjusted_close":"100"},
                                                   {"date":"2025-09-30","close":"101","adjusted_close":"101"}]}}
        attach_etf_proxy_evidence(proxy,mp,divs)
        self.assertNotIn("xfix11",proxy[0])
        self.assertAlmostEqual(proxy[0]["distributions"]["NDIV11"]["rend_yield"],0.01,places=8)

if __name__=="__main__":unittest.main()
