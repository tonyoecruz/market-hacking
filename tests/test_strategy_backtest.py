import unittest
from datetime import date,timedelta
from routes.engines.strategy_backtest import Snapshot,simulate,compare,IncompleteHistory

DATES=[date(2025+(11+i)//12,(11+i)%12+1,14) for i in range(13)]
IDS=tuple("ISIN%02d"%i for i in range(10))
VERSION="test-v1"
def snaps(ids=IDS):
    return {d:Snapshot(d,d,ids,VERSION,"synthetic-fixture") for d in DATES}
def factors(f=1.02):
    return [{k:f for k in IDS} for _ in range(12)]
class BacktestTests(unittest.TestCase):
    def test_compounding(self):
        r=simulate(DATES,snaps(),factors(),[1.01]*12,VERSION)
        self.assertAlmostEqual(r["total_return_pct"],100*(1.02**12-1))
        self.assertAlmostEqual(r["weighted_annual_hit_pct"],100)
        self.assertAlmostEqual(r["retention_pct"],100)
        self.assertAlmostEqual(r["max_month_end_drawdown_pct"],0)
        self.assertEqual(len(r["monthly"]),12)
    def test_rank_weighted_hit_and_retention(self):
        s=snaps();s[DATES[-1]]=Snapshot(DATES[-1],DATES[-1],IDS[1:]+("NEW",),VERSION,"fixture")
        f=factors(1.0)
        for m in f:m[IDS[0]]=1.05
        r=simulate(DATES,s,f,[1.01]*12,VERSION)
        self.assertAlmostEqual(r["weighted_annual_hit_pct"],100*10/55)
        self.assertAlmostEqual(r["retention_pct"],100*45/55)
        self.assertAlmostEqual(r["total_return_pct"],100*10/55*(1.05**12-1))
    def test_monthly_rebalance_and_equal(self):
        f=factors(1.)
        for m in f:m[IDS[0]]=1.1
        a=simulate(DATES,snaps(),f,[1.]*12,VERSION)
        b=simulate(DATES,snaps(),f,[1.]*12,VERSION,rebalance=True)
        c=simulate(DATES,snaps(),f,[1.]*12,VERSION,equal=True)
        self.assertGreater(a["total_return_pct"],b["total_return_pct"])
        self.assertAlmostEqual(b["total_return_pct"],100*((1+0.1*10/55)**12-1))
        self.assertAlmostEqual(c["weighted_annual_hit_pct"],10)
    def test_missing_and_future(self):
        s=snaps();s[DATES[0]]=Snapshot(DATES[0],DATES[0]+timedelta(days=1),IDS,VERSION,"fixture")
        with self.assertRaises(IncompleteHistory):simulate(DATES,s,factors(),[1.]*12,VERSION)
        f=factors();del f[4][IDS[0]]
        with self.assertRaises(IncompleteHistory):simulate(DATES,snaps(),f,[1.]*12,VERSION)
        with self.assertRaises(IncompleteHistory):simulate(DATES,snaps(),factors(),[1.]*11,VERSION)
    def test_explicit_loss_cost_and_compare(self):
        f=factors(1.);f[0][IDS[0]]=0.
        r=simulate(DATES,snaps(),f,[1.]*12,VERSION,cost_bps=10)
        self.assertAlmostEqual(r["total_return_pct"],100*(.999*45/55-1))
        self.assertAlmostEqual(r["max_month_end_drawdown_pct"],-r["total_return_pct"])
        good=simulate(DATES,snaps(),factors(),[1.]*12,VERSION,cost_bps=10)
        self.assertEqual(compare({"loss":r,"good":good})[0][0],"good")
        diff=simulate(DATES,snaps(),factors(),[1.01]*12,VERSION,cost_bps=10)
        with self.assertRaises(IncompleteHistory):compare({"good":good,"diff":diff})
if __name__=="__main__":unittest.main()
