import unittest
import os
import json
import hashlib
import tempfile
from pathlib import Path
from datetime import date,datetime,timezone
from decimal import Decimal
from sqlalchemy import create_engine,text
from modules.us_market_data import (company_registry,fund_registry,fundamentals,market_snapshot,
    persist_registry,persist_fundamentals,import_market_delivery,refresh_if_due,market_refresh)

ASOF=date(2026,12,10)
NOW=datetime(2026,12,10,12,tzinfo=timezone.utc)
REF="2026-09-30"
CIK="0000001234"
def fact(val,end=REF,start=None,filed="2026-11-01",form="10-Q"):
    r={"val":val,"end":end,"filed":filed,"form":form,"accn":"0000001234-26-000001"}
    if start: r["start"]=start
    return r
def flow(a,b,c):
    return [fact(a,"2025-12-31","2025-01-01","2026-02-01","10-K"),
            fact(b,REF,"2026-01-01"),fact(c,"2025-09-30","2025-01-01")]
def fixture():
    tags={"Assets":[fact(1000000)],"Liabilities":[fact(600000)],
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest":[fact(400000)],
        "StockholdersEquity":[fact(380000)],
        "RevenueFromContractWithCustomerExcludingAssessedTax":flow(800000,700000,600000),
        "OperatingIncomeLoss":flow(150000,120000,100000),
        "NetIncomeLoss":flow(100000,90000,70000),
        "PaymentsOfDividendsCommonStock":flow(20000,18000,15000)}
    return {"cik":1234,"entityName":"Fixture","facts":{"us-gaap":{k:{"units":{"USD":v}} for k,v in tags.items()}}}
def company():
    return {"fields":["cik","name","ticker","exchange"],"data":[[1234,"Fixture","TEST","Nasdaq"],[1234,"Fixture","TEST.A","NYSE"],[4321,"OTC","OTHER","OTC"]]}
def fund():
    return {"fields":["cik","seriesId","classId","symbol"],"data":[[4321,"S000001","C000001","FUND"],[4321,"S000002","C000002","FUNDX"]]}
def market(**kw):
    return dict({"provider":"fixture","security_id":"test-class","ticker":"TEST","asset_type":"stock",
      "currency":"USD","feed":"SINGLE_EXCHANGE","authorized_use":True,"identity_verified":True,
      "session_verified":True,"unadjusted_close_verified":True,"session_date":"2026-12-09","close":"40",
      "payment_coverage_verified":True,"share_basis_verified":True,"coverage_start":"2025-12-09","coverage_end":"2026-12-09",
      "events":[{"id":"1","security_id":"test-class","currency":"USD","type":"CASH_DIVIDEND","status":"PAID",
       "payment_date":"2026-06-01","payment_verified":True,"share_basis_verified":True,"gross_per_current_share":"2"}]},**kw)
class ParserTests(unittest.TestCase):
    def test_registry_classes(self):
        self.assertEqual(len(company_registry(company())),2)
        self.assertEqual(company_registry(company())[0]["cik"],CIK)
        self.assertEqual(fund_registry(fund())[0]["classification"],"REGISTERED_FUND_CANDIDATE")
        self.assertNotEqual(fund_registry(fund())[0]["series_id"],fund_registry(fund())[1]["series_id"])
    def test_ambiguous_registry(self):
        d=company();d["data"].append([1235,"Other","TEST","NYSE"])
        with self.assertRaises(ValueError): company_registry(d)
    def test_ttm_and_balance(self):
        r=fundamentals(fixture(),ASOF)
        self.assertEqual(r["balance_status"],"VALID")
        self.assertEqual(r["metrics"]["revenue"]["value"],"900000")
        self.assertEqual(r["metrics"]["operating_income"]["value"],"170000")
        self.assertEqual(r["metrics"]["net_income"]["value"],"120000")
        self.assertEqual(r["metrics"]["dividends_paid_company"]["value"],"23000")
        self.assertTrue(r["dividends_paid_company_not_per_share"])
        self.assertFalse(r["security_level_verified"])
    def test_future_and_same_date_conflict(self):
        d=fixture()
        vals=d["facts"]["us-gaap"]["Assets"]["units"]["USD"]
        vals.append(fact(2000000,filed="2027-01-01"))
        self.assertEqual(fundamentals(d,ASOF)["metrics"]["assets"]["value"],"1000000")
        vals.append(fact(2000000))
        self.assertIsNone(fundamentals(d,ASOF)["metrics"]["assets"])
    def test_concept_conflict_and_missing_prior(self):
        d=fixture(); d["facts"]["us-gaap"]["Revenues"]={"units":{"USD":flow(900000,700000,600000)}}
        self.assertIsNone(fundamentals(d,ASOF)["metrics"]["revenue"])
        d=fixture(); d["facts"]["us-gaap"]["OperatingIncomeLoss"]["units"]["USD"].pop()
        self.assertIsNone(fundamentals(d,ASOF)["metrics"]["operating_income"])
    def test_market_coverage(self):
        self.assertEqual(Decimal(market_snapshot(market(),ASOF)["dy_ttm"]),Decimal(".05"))
        self.assertIsNone(market_snapshot(market(payment_coverage_verified=False),ASOF)["dy_ttm"])
        self.assertFalse(market_snapshot(market(),ASOF)["consolidated_volume_verified"])
        with self.assertRaises(ValueError): market_snapshot(market(asset_type="etf"),ASOF)
        with self.assertRaises(ValueError): market_snapshot(market(session_date="2026-12-10"),ASOF)
    def test_fund_return_of_capital_not_yield(self):
        r=market(asset_type="etf",etf_classification_verified=True)
        r["events"].append(dict(r["events"][0],id="2",type="RETURN_OF_CAPITAL",gross_per_current_share="90"))
        self.assertEqual(Decimal(market_snapshot(r,ASOF)["dy_ttm"]),Decimal(".05"))
    def test_noncalendar_fiscal_ttm(self):
        from modules.us_market_data import ttm, facts
        d=fixture()
        rows=[fact(100,"2025-09-30","2024-10-01","2025-11-01","10-K"),
              fact(90,"2026-06-30","2025-10-01"),fact(70,"2025-06-30","2024-10-01")]
        d["facts"]["us-gaap"]["NetIncomeLoss"]["units"]["USD"]=rows
        self.assertEqual(ttm(facts(d,"NetIncomeLoss",ASOF),"2026-06-30")["value"],"120")
    def test_sec_rate_limit_cooldown(self):
        from unittest.mock import MagicMock,patch
        import requests
        db=MagicMock()
        db.engine.dialect.name="postgresql"
        settings={}
        db.get_setting.side_effect=settings.get
        db.set_setting.side_effect=lambda k,v,*args:settings.__setitem__(k,v)
        response=requests.Response()
        response.status_code=429
        with patch("modules.us_market_data.SecClient") as client:
            client.return_value.registries.side_effect=requests.HTTPError(response=response)
            with self.assertRaises(requests.HTTPError):
                refresh_if_due(db,True,"test@example.invalid",NOW)
            from datetime import timedelta
            self.assertTrue(refresh_if_due(db,True,"test@example.invalid",NOW+timedelta(hours=2)).startswith("SKIPPED: SEC source cooldown"))
            self.assertEqual(client.return_value.registries.call_count,1)
    def test_disabled(self):
        from unittest.mock import MagicMock
        db=MagicMock()
        self.assertTrue(refresh_if_due(db).startswith("SKIPPED"))
        self.assertTrue(market_refresh(db).startswith("SKIPPED"))
        self.assertEqual(db.mock_calls,[])
class DatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine=create_engine(os.environ["SCOPE3_TEST_POSTGRES_URL"])
        if cls.engine.url.host not in ("localhost","127.0.0.1") or cls.engine.url.database!="scope3_test": raise RuntimeError("disposable database only")
        with cls.engine.begin() as c:
            c.execute(text("CREATE SCHEMA IF NOT EXISTS scope3_market_internal"))
            for role in ("anon","authenticated","service_role"):
                c.execute(text("DO $$ BEGIN CREATE ROLE "+role+"; EXCEPTION WHEN duplicate_object THEN NULL; END $$"))
            c.execute(text(Path("database/sql/us_market_data.sql").read_text()))
    @classmethod
    def tearDownClass(cls): cls.engine.dispose()
    def test_registry_and_fundamental_idempotency(self):
        persist_registry(self.engine,company_registry(company()),fund_registry(fund()),NOW)
        persist_registry(self.engine,company_registry(company()),fund_registry(fund()),NOW)
        r=fundamentals(fixture(),ASOF)
        self.assertEqual(persist_fundamentals(self.engine,r,NOW),1)
        self.assertEqual(persist_fundamentals(self.engine,r,NOW),0)
        with self.engine.connect() as c:
            self.assertEqual(c.execute(text("SELECT count(*) FROM scope3_market_internal.us_sec_identity")).scalar(),4)
            self.assertEqual(c.execute(text("SELECT count(*) FROM scope3_market_internal.us_sec_fundamentals WHERE publication_allowed=false")).scalar(),1)
            for role in ("anon","authenticated","service_role"):
                for table in ("us_sec_identity","us_sec_fundamentals","us_authorized_market_history"):
                    self.assertFalse(c.execute(text("SELECT has_table_privilege(:r,:t,'SELECT')"),{"r":role,"t":"scope3_market_internal."+table}).scalar())
    def test_market_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"data.json";m=Path(tmp)/"manifest.json"
            def write(row):
                p.write_text(json.dumps([row]))
                m.write_text(json.dumps({"filename":p.name,"sha256":hashlib.sha256(p.read_bytes()).hexdigest()}))
            write(market())
            self.assertEqual(import_market_delivery(self.engine,m,ASOF),1)
            self.assertEqual(import_market_delivery(self.engine,m,ASOF),0)
            write(market(close="41"))
            with self.assertRaises(ValueError): import_market_delivery(self.engine,m,ASOF)
if __name__=="__main__": unittest.main()
