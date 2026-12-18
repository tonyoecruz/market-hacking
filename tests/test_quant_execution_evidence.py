import unittest
from datetime import date
from modules.quant_execution_evidence import compact,execution,build_market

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

if __name__=="__main__":unittest.main()
