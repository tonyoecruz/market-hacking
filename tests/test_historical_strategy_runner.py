import unittest
from datetime import date,timedelta
import pandas as pd
from routes.engines.historical_strategy_runner import run_comparison,registry
from routes.engines.strategy_backtest import IncompleteHistory
DATES=[date(2025+(11+i)//12,(11+i)%12+1,13) for i in range(13)]
VERSION="a"*40;EVIDENCE="b"*64
def frames():
    return {d:pd.DataFrame([dict(asset_id=f"ID{i}",ticker=f"F{i:03d}11",market="BR",
        available_on=d,evidence_digest=EVIDENCE,data_verified=True,price=100,
        pvp=.75+i*.01,dy=.08+i*.001,liquidezmediadiaria=2e6+i*10000)
        for i in range(12)]) for d in DATES}
def run(fs,strategies):
    return run_comparison("fiis",DATES,fs,[{f"ID{i}":1.01+i/1000 for i in range(12)} for _ in range(12)],
        [1.005]*12,version=VERSION,evidence_digest=EVIDENCE,benchmark_id="synthetic",strategies=strategies)
class RunnerTests(unittest.TestCase):
    def test_real_model_dispatch_to_both_backtests(self):
        r=run(frames(),["magic_fii","estrategia_ia","qualidade_premium"])
        self.assertFalse(r["complete"])
        self.assertFalse(r["publication_allowed"])
        self.assertEqual(len(r["ranking"]),2)
        self.assertEqual(set(r["dynamic"]),{"magic_fii","estrategia_ia"})
        self.assertIn("vacancia",r["blocked"]["qualidade_premium"])
        self.assertEqual(len(r["ranking"][0]["initial_ids"]),10)
        self.assertAlmostEqual(r["ranking"][0]["weighted_annual_hit_pct"],100)
    def test_future_missing_and_anomaly(self):
        f=frames();f[DATES[0]].loc[0,"available_on"]=DATES[0]+timedelta(days=1)
        self.assertIn("Future",run(f,["magic_fii"])["blocked"]["magic_fii"])
        f=frames();f[DATES[0]].loc[0,"dy"]=47.678
        self.assertIn("outlier",run(f,["magic_fii"])["blocked"]["magic_fii"])
        f=frames();f.pop(DATES[-1])
        with self.assertRaises(IncompleteHistory):run(f,["magic_fii"])
    def test_registry(self):
        self.assertEqual(len(registry("stocks")),18)
        self.assertEqual(len(registry("fiis")),6)
        self.assertEqual(len(registry("etfs")),5)
    def test_reference_integration(self):
        from routes.engines.historical_strategy_runner import reference_context
        rows=[dict(series="SGS12",observation_date=d.isoformat(),value="0.05",
                   unit="percent_daily",source_digest=EVIDENCE) for d in DATES[1:]]
        ctx=reference_context(DATES,rows,"BR",expected_sessions=DATES[1:],series="SGS12")
        self.assertEqual(ctx["factors"],[1.0005]*12)
        result=run_comparison("fiis",DATES,frames(),
            [{f"ID{i}":1.01+i/1000 for i in range(12)} for _ in range(12)],None,
            version=VERSION,evidence_digest=EVIDENCE,benchmark_id="SGS12",strategies=["magic_fii"],
            reference_rows=rows,reference_series="SGS12",reference_sessions=DATES[1:])
        self.assertEqual(result["financial_references"]["series"],"SGS12")
        with self.assertRaises(IncompleteHistory):
            reference_context(DATES,rows[:-1],"BR",expected_sessions=DATES[1:],series="SGS12")
        usd=[dict(series="DGS3MO",observation_date=(d-timedelta(days=1)).isoformat(),
                  value="4.2",unit="percent_annual",source_digest=EVIDENCE) for d in DATES]
        ctx=reference_context(DATES,usd,"US")
        self.assertEqual(ctx["kind"],"annual_yield_only")
        self.assertNotIn("factors",ctx)
        with self.assertRaises(IncompleteHistory):
            reference_context(DATES,usd[1:],"US")
if __name__=="__main__":unittest.main()
