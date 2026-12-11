import copy
import hashlib
import json
import os
import tempfile
import unittest
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from sqlalchemy import create_engine,text
from modules.dividend_yield_engine import compute_snapshot,persist_delivery,import_manifest,refresh_if_configured
from modules.cvm_fii_yield_history import collect,persist

REF="2026-12-08"
ISIN="BRTESTACNOR1"

def event(i="a",kind="DIVIDEND",payment="2026-06-01",amount="2",status="PAID",isin=ISIN):
    return {"event_id":i,"type":kind,"status":status,"isin":isin,"currency":"BRL",
            "payment_date":payment,"payment_date_verified":True,"ex_date":"2026-05-01",
            "gross_amount":amount,"amount_on_current_share_basis":amount,"share_basis_verified":True}

def delivery(events=None,**kw):
    r={"provider":"fixture","source":"LICENSED_PROVIDER","delivery_id":"d1",
       "isin":ISIN,"ticker":"TEST3","asset_type":"stocks","as_of":REF,"currency":"BRL",
       "coverage_start":"2025-12-08","coverage_end":REF,"coverage_complete":True,
       "identity_verified":True,"corporate_actions_verified":True,"events":events if events is not None else []}
    return dict(r,**kw)

def quote(**kw):
    return dict({"ticker":"TEST3","isin":ISIN,"trading_date":REF,"close_price":"40"},**kw)

class DividendTests(unittest.TestCase):
    def test_stock_gross_and_boundaries(self):
        events=[event(),event("b","JCP",REF,"1"),event("c",payment="2025-12-08",amount="99"),
                event("d",payment="2026-12-09",status="ANNOUNCED",amount="99"),
                event("e",status="CANCELLED",amount="99")]
        r=compute_snapshot(delivery(events),quote())
        self.assertEqual(Decimal(r["dy_ttm"]),Decimal("0.075"))
        self.assertEqual(r["paid_event_count"],2)
        self.assertFalse(r["publication_allowed"])
    def test_fii_excludes_amortization(self):
        r=compute_snapshot(delivery([event(kind="RENDIMENTO",amount="1"),event("b","AMORTIZATION",amount="9")],asset_type="fiis"),quote())
        self.assertEqual(Decimal(r["dy_ttm"]),Decimal(".025"))
        self.assertEqual(r["amortization_event_count"],1)
    def test_unknown_is_not_zero(self):
        for kw in ({"coverage_complete":False},{"coverage_start":"2026-01-01"},{"coverage_end":"2026-12-01"},{"identity_verified":False},{"corporate_actions_verified":False}):
            self.assertIsNone(compute_snapshot(delivery(**kw),quote())["dy_ttm"])
        self.assertEqual(Decimal(compute_snapshot(delivery(),quote())["dy_ttm"]),0)
    def test_missing_or_wrong_quote(self):
        for q in (None,quote(trading_date="2026-12-07"),quote(isin="BRWRONG00001"),quote(close_price="0")):
            self.assertIsNone(compute_snapshot(delivery([event()]),q)["dy_ttm"])
    def test_unverified_payments(self):
        for e in (event(status="ANNOUNCED"),event(payment=None),dict(event(),payment_date_verified=False),dict(event(),share_basis_verified=False)):
            self.assertIsNone(compute_snapshot(delivery([e]),quote())["dy_ttm"])
    def test_adjustment_basis(self):
        r=compute_snapshot(delivery([dict(event(),amount_on_current_share_basis="1")]),quote())
        self.assertEqual(Decimal(r["dy_ttm"]),Decimal(".025"))
    def test_duplicate_and_cross_class(self):
        for events in ([event(),event()],[event(isin="BRWRONG00001")]):
            with self.assertRaises(ValueError): compute_snapshot(delivery(events),quote())
    def test_leap_year(self):
        from modules.dividend_yield_engine import year_before
        self.assertEqual(year_before(date(2024,2,29)),date(2023,2,28))
    def test_scheduler_disabled(self):
        from unittest.mock import MagicMock
        db=MagicMock()
        self.assertTrue(refresh_if_configured(db).startswith("SKIPPED"))
        self.assertEqual(db.mock_calls,[])

class DividendPersistenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine=create_engine(os.environ["SCOPE3_TEST_POSTGRES_URL"])
        if cls.engine.url.host not in ("localhost","127.0.0.1") or cls.engine.url.database!="scope3_test":
            raise RuntimeError("disposable database only")
        with cls.engine.begin() as c:
            c.execute(text("CREATE SCHEMA IF NOT EXISTS scope3_market_internal"))
            for role in ("anon","authenticated","service_role"):
                c.execute(text("DO $$ BEGIN CREATE ROLE "+role+"; EXCEPTION WHEN duplicate_object THEN NULL; END $$"))
            c.execute(text(Path("database/sql/b3_market_data.sql").read_text()))
            c.execute(text(Path("database/sql/dividend_yield_engine.sql").read_text()))
    @classmethod
    def tearDownClass(cls): cls.engine.dispose()
    def test_delivery_and_recalculation(self):
        ref=date.fromisoformat(REF)
        d=delivery([event()])
        self.assertEqual(persist_delivery(self.engine,[d],ref+timedelta(days=1))["review"],1)
        with self.engine.begin() as c:
            c.execute(text("""INSERT INTO scope3_market_internal.b3_history_sessions
               (trading_date,row_count,session_sha256,file_sha256,source)
               VALUES (:d,1,:h,:h,'B3_COTAHIST_AUTHORIZED_FILE') ON CONFLICT DO NOTHING"""),{"d":ref,"h":"a"*64})
            c.execute(text("""INSERT INTO scope3_market_internal.b3_history_quotes
               (trading_date,ticker,isin,open_price,high_price,low_price,average_price,close_price,trades,quantity_traded,financial_volume,quote_factor,distribution_number,bdi_code,issuer_short_name,instrument_spec)
               VALUES (:d,'TEST3',:i,40,40,40,40,40,1,10,400,1,1,'02','TEST','ON') ON CONFLICT DO NOTHING"""),{"d":ref,"i":ISIN})
        self.assertEqual(persist_delivery(self.engine,[d],ref+timedelta(days=1))["recalculated"],1)
        self.assertEqual(persist_delivery(self.engine,[d],ref+timedelta(days=1))["written"],0)
        with self.assertRaises(ValueError): persist_delivery(self.engine,[dict(d,events=[])],ref+timedelta(days=1))
        with self.engine.connect() as c:
            self.assertEqual(c.execute(text("SELECT dy_ttm FROM scope3_market_internal.dividend_history_snapshots WHERE provider='fixture'")).scalar(),Decimal(".05"))
            self.assertEqual(c.execute(text("SELECT count(*) FROM scope3_market_internal.dividend_event_history WHERE provider='fixture'")).scalar(),1)
            for role in ("anon","authenticated","service_role"):
                for table in ("dividend_history_snapshots","dividend_event_history","cvm_fii_monthly_yield_history"):
                    self.assertFalse(c.execute(text("SELECT has_table_privilege(:r,:t,'SELECT')"),{"r":role,"t":"scope3_market_internal."+table}).scalar())
    def test_manifest_checksum_and_future(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"payload.json";p.write_text(json.dumps([delivery(delivery_id="manifest")]))
            m=Path(tmp)/"manifest.json";m.write_text(json.dumps({"filename":p.name,"sha256":"0"*64}))
            with self.assertRaises(ValueError): import_manifest(self.engine,m,date(2026,12,9))
            m.write_text(json.dumps({"filename":p.name,"sha256":hashlib.sha256(p.read_bytes()).hexdigest()}))
            with self.assertRaises(ValueError): import_manifest(self.engine,m,date(2026,12,8))
            self.assertEqual(import_manifest(self.engine,m,date(2026,12,9))["written"],1)
    def test_z_live_cvm_monthly_history(self):
        year=date.today().year
        rows,summary=collect(year)
        self.assertGreater(len(rows),0)
        self.assertEqual(persist(self.engine,rows),len(rows))
        self.assertEqual(persist(self.engine,rows),0)
        self.assertTrue(all(r["payload"]["not_payment_history"] for r in rows))
        print("[CVM MONTHLY YIELD HISTORY]",json.dumps(summary,ensure_ascii=False))

if __name__=="__main__": unittest.main()
