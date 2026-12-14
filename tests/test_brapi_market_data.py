import os
import unittest
from datetime import datetime,timedelta,timezone
from decimal import Decimal
from pathlib import Path
from sqlalchemy import create_engine,text
from modules.brapi_market_data import parse_list,parse_quote,refresh,reserve,finish,FetchError,retry_seconds,refresh_coverage

NOW=datetime(2026,12,10,12,tzinfo=timezone.utc)
LIST={"stocks":[{"stock":"PETR4","subType":"stock","close":40,"volume":1000},
                {"stock":"MXRF11","subType":"fii","close":10,"volume":2000},
                {"stock":"TEST3","subType":"stock","close":20,"volume":100}]}
def quote(t="PETR4",price="40",when=NOW):
    return {"results":[{"symbol":t,"currency":"BRL","regularMarketPrice":price,"regularMarketTime":when.isoformat()}]}
class ParserTests(unittest.TestCase):
    def test_list_does_not_invent_timestamp(self):
        r=parse_list(LIST)
        self.assertEqual(len(r),3)
        self.assertNotIn("price_as_of",r[0])
        self.assertEqual(r[0]["price"],Decimal(40))
    def test_partial_conflict(self):
        with self.assertRaises(ValueError): parse_list(dict(LIST,hasNextPage=True))
        with self.assertRaises(ValueError): parse_list({"stocks":LIST["stocks"]+[dict(LIST["stocks"][0],close=41)]})
    def test_quote_timestamp_identity(self):
        self.assertEqual(parse_quote(quote(),"PETR4",NOW),(Decimal(40),NOW))
        for q in (quote("VALE3"),quote(price="0"),quote(when=NOW+timedelta(seconds=1)),{"results":[{"symbol":"PETR4","currency":"BRL","regularMarketPrice":1,"regularMarketTime":"2026-12-10T12:00:00"}]}):
            with self.assertRaises(ValueError): parse_quote(q,"PETR4",NOW)
    def test_retry_after(self):
        self.assertEqual(retry_seconds("120",NOW),120)
        self.assertEqual(retry_seconds("Thu, 10 Dec 2026 12:10:00 GMT",NOW),600)
        self.assertEqual(retry_seconds(None,NOW),0)
class DatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine=create_engine(os.environ["SCOPE3_TEST_POSTGRES_URL"])
        if cls.engine.url.host not in ("localhost","127.0.0.1") or cls.engine.url.database!="scope3_test": raise RuntimeError("test database only")
        with cls.engine.begin() as c:
            c.execute(text("CREATE SCHEMA IF NOT EXISTS scope3_market_internal"))
            for role in ("anon","authenticated","service_role"):
                c.execute(text("DO $$ BEGIN CREATE ROLE "+role+"; EXCEPTION WHEN duplicate_object THEN NULL; END $$"))
            c.execute(text(Path("database/sql/brapi_market_data.sql").read_text()))
    @classmethod
    def tearDownClass(cls): cls.engine.dispose()
    def setUp(self):
        with self.engine.begin() as c:
            c.execute(text("TRUNCATE scope3_market_internal.brapi_market_cache,scope3_market_internal.brapi_request_ledger,scope3_market_internal.brapi_refresh_state"))
            c.execute(text("INSERT INTO scope3_market_internal.brapi_refresh_state(singleton) VALUES(true)"))
    def run_at(self,when,token="test",data=None,error=None,asset_type=None):
        def transport(e,t,k):
            if error: raise error
            return data if data is not None else LIST if e=="LIST" else quote(t,when=when)
        return refresh(self.engine,True,token,clock=lambda:when,transport=transport,asset_type=asset_type)
    def test_cache_priority_and_serial_reservation(self):
        self.assertEqual(self.run_at(NOW)["records"],3)
        self.assertEqual(self.run_at(NOW)["status"],"SKIPPED_BUDGET_OR_CACHE")
        self.assertEqual(self.run_at(NOW+timedelta(minutes=6))["endpoint"],"QUOTE")
        self.assertEqual(self.run_at(NOW+timedelta(hours=1))["endpoint"],"QUOTE")
        self.assertEqual(self.run_at(NOW+timedelta(hours=2))["endpoint"],"QUOTE")
        self.assertEqual(self.run_at(NOW+timedelta(hours=3))["status"],"SKIPPED_BUDGET_OR_CACHE")
        with self.engine.connect() as c:
            self.assertEqual(c.execute(text("SELECT ticker FROM scope3_market_internal.brapi_request_ledger WHERE endpoint='QUOTE' ORDER BY id")).scalars().all(),["MXRF11","PETR4","TEST3"])
            self.assertEqual(c.execute(text("SELECT count(*) FROM scope3_market_internal.brapi_cache_health WHERE list_price_as_of IS NULL AND quote_as_of IS NOT NULL")).scalar(),3)
    def test_on_demand_category_and_shared_cooldown(self):
        self.assertEqual(self.run_at(NOW,asset_type="fiis")["endpoint"],"LIST")
        self.assertEqual(self.run_at(NOW,asset_type="stocks")["status"],"SKIPPED_BUDGET_OR_CACHE")
        self.assertEqual(self.run_at(NOW+timedelta(minutes=6),asset_type="fiis")["endpoint"],"QUOTE")
        self.assertEqual(self.run_at(NOW+timedelta(minutes=12),asset_type="etfs")["status"],"SKIPPED_BUDGET_OR_CACHE")
        self.assertEqual(self.run_at(NOW+timedelta(minutes=12),asset_type="stocks")["endpoint"],"QUOTE")
        with self.engine.connect() as c:
            self.assertEqual(c.execute(text("SELECT ticker FROM scope3_market_internal.brapi_request_ledger WHERE endpoint='QUOTE' ORDER BY id")).scalars().all(),["MXRF11","PETR4"])
        with self.assertRaises(ValueError): reserve(self.engine,NOW,True,"unknown")
    def test_rate_limit_and_recovery(self):
        self.run_at(NOW)
        self.assertEqual(self.run_at(NOW+timedelta(hours=1),error=FetchError("HTTP_429",3600))["status"],"HTTP_429")
        self.assertEqual(self.run_at(NOW+timedelta(hours=5))["status"],"SKIPPED_BUDGET_OR_CACHE")
        self.assertEqual(self.run_at(NOW+timedelta(hours=26))["endpoint"],"LIST")
        with self.engine.connect() as c:
            self.assertEqual(c.execute(text("SELECT count(*) FROM scope3_market_internal.brapi_request_ledger")).scalar(),3)
    def test_daily_and_rolling_limit(self):
        with self.engine.begin() as c:
            c.execute(text("INSERT INTO scope3_market_internal.brapi_request_ledger(attempted_at,endpoint) SELECT :n,'LIST' FROM generate_series(1,25)"),{"n":NOW-timedelta(hours=1)})
        self.assertIsNone(reserve(self.engine,NOW,True))
        with self.engine.begin() as c:
            c.execute(text("INSERT INTO scope3_market_internal.brapi_request_ledger(attempted_at,endpoint) SELECT :n,'LIST' FROM generate_series(1,775)"),{"n":NOW-timedelta(days=2)})
        self.assertIsNone(reserve(self.engine,NOW+timedelta(days=1),True))
    def test_preserve_quote_on_stale_and_failure(self):
        self.run_at(NOW)
        self.run_at(NOW+timedelta(hours=1))
        self.run_at(NOW+timedelta(hours=5))
        # MXRF11 is due again after 12 hours; PETR4 has not yet been attempted.
        with self.engine.begin() as c:
            c.execute(text("UPDATE scope3_market_internal.brapi_market_cache SET next_attempt=:n WHERE ticker<>'MXRF11'"),{"n":NOW+timedelta(days=5)})
        self.run_at(NOW+timedelta(hours=13))
        self.assertEqual(self.run_at(NOW+timedelta(hours=14),data=quote("MXRF11",price=99,when=NOW))["status"],"STALE_OR_CONFLICT")
        with self.engine.connect() as c:
            self.assertEqual(c.execute(text("SELECT quote_price FROM scope3_market_internal.brapi_market_cache WHERE ticker='MXRF11'")).scalar(),Decimal(40))
    def test_refresh_coverage_aggregates_without_prices(self):
        self.run_at(NOW, asset_type="fiis")
        self.run_at(NOW+timedelta(minutes=6), asset_type="fiis")
        m=refresh_coverage(self.engine,"fiis",NOW+timedelta(minutes=7))
        self.assertEqual((m["catalog"],m["dated"],m["calls_24h"],m["calls_31d"]),(1,1,2,2))
        self.assertEqual((m["daily_cap"],m["rolling_cap"]),(25,800))
        self.assertEqual(m["latest_quote"],(NOW+timedelta(minutes=6)).isoformat())
        self.assertEqual(set(m),{"catalog","dated","latest_quote","latest_fetch","calls_24h","calls_31d","daily_cap","rolling_cap"})
        self.assertEqual(refresh_coverage(self.engine,"etfs",NOW)["catalog"],0)
        with self.assertRaises(ValueError):
            refresh_coverage(self.engine,"unknown",NOW)
    def test_no_token_and_security(self):
        self.run_at(NOW,token="")
        self.assertEqual(self.run_at(NOW+timedelta(hours=1),token="")["status"],"SKIPPED_BUDGET_OR_CACHE")
        with self.engine.connect() as c:
            for role in ("anon","authenticated","service_role"):
                for table in ("brapi_market_cache","brapi_request_ledger","brapi_refresh_state","brapi_cache_health"):
                    self.assertFalse(c.execute(text("SELECT has_table_privilege(:r,:t,'SELECT')"),{"r":role,"t":"scope3_market_internal."+table}).scalar())
if __name__=="__main__": unittest.main()
