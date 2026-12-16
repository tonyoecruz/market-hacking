import unittest
from datetime import date
from decimal import Decimal as D
from modules.wallet_performance import series

class WalletPerformanceTests(unittest.TestCase):
    def test_new_capital_does_not_become_return(self):
        days=[date(2026,12,d) for d in (14,15,16)]
        events=[dict(id=1,wallet_id=1,ticker="PETR4",quantity=D(1),effective_date=days[0],kind="stocks"),
                dict(id=2,wallet_id=1,ticker="PETR4",quantity=D(2),effective_date=days[1],kind="stocks")]
        prices={("PETR4",d):D(p) for d,p in zip(days,("10","11","12.1"))}
        result=series(events,prices,{d:D(".04") for d in days},{"1":"Principal"})
        data={s["name"]:s["values"] for s in result["series"]}
        self.assertEqual(data["Principal"],[0.0,10.0,21.0])
        self.assertEqual(data["CDI"],[0.0,0.04,0.080016])
    def test_single_wallet_classes(self):
        days=[date(2026,12,d) for d in (14,15)]
        events=[dict(id=1,wallet_id=1,ticker="PETR4",quantity=D(1),effective_date=days[0],kind="stocks"),
                dict(id=2,wallet_id=2,ticker="VALE3",quantity=D(1),effective_date=days[0],kind="stocks")]
        prices={("PETR4",days[0]):D(10),("PETR4",days[1]):D(9)}
        data=series(events,prices,{d:D(".04") for d in days},{"stocks":"Ações"},{1})
        self.assertEqual(data["series"][0]["name"],"Ações")
        self.assertEqual(data["series"][0]["values"],[0.0,-10.0])
    def test_no_prices_no_fake_return(self):
        d=date(2026,12,14)
        self.assertEqual(series([],{}, {d:D(".04")}, {})["series"],[])
