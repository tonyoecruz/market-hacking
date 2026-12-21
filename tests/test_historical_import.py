import unittest
from datetime import date,timedelta
import json
from modules.historical_import import parse_cdi,persist,CUTOFFS,canonical
from pathlib import Path
from sqlalchemy import create_engine,text
import os

def synthetic_cdi():
    start=CUTOFFS[0]+timedelta(days=1)
    end=CUTOFFS[-1]
    days=[]
    while start<=end:
        if start.weekday()<5:days.append({"data":start.strftime("%d/%m/%Y"),"valor":"0.05"})
        start+=timedelta(days=1)
    return days

class HistoryImportTests(unittest.TestCase):
    def test_cdi_dates_and_units(self):
        rows,src=parse_cdi(json.dumps(synthetic_cdi()).encode())
        self.assertGreater(len(rows),230)
        self.assertEqual(rows[0]["payload"]["rate_percent_per_day"],"0.05")
        self.assertEqual(len(src),64)
        data=synthetic_cdi();data.append(data[0])
        with self.assertRaises(ValueError):parse_cdi(json.dumps(data).encode())
        with self.assertRaises(ValueError):parse_cdi(b"[]")
    @unittest.skipUnless(os.getenv("SCOPE3_TEST_POSTGRES_URL"),"isolated PostgreSQL required")
    def test_atomic_private_batch_and_replay(self):
        engine=create_engine(os.environ["SCOPE3_TEST_POSTGRES_URL"])
        with engine.begin() as c:
            c.execute(text("CREATE SCHEMA IF NOT EXISTS scope3_market_internal"))
            for role in ("anon","authenticated","service_role"):
                c.execute(text(f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='{role}') THEN CREATE ROLE {role} NOLOGIN; END IF; END $$"))
            c.execute(text(Path("database/sql/history_research_candidate.sql").read_text()))
        rows,src=parse_cdi(json.dumps(synthetic_cdi()).encode())
        self.assertEqual(persist(engine,"ci_cdi","cdi","fixture",rows,src),"SUCCESS")
        self.assertEqual(persist(engine,"ci_cdi","cdi","fixture",rows,src),"EXISTS")
        self.assertEqual(persist(engine,"ci_cdi","cdi","fixture",rows,src,strict_replay=True),"EXISTS")
        with self.assertRaises(ValueError):
            persist(engine,"ci_cdi","cdi","fixture",rows,"f"*64,strict_replay=True)
        with self.assertRaises(ValueError):
            persist(engine,"ci_guard","cdi","fixture",rows,src,strict_replay=True,projected_growth_bytes=350_000_000)
        bad=[dict(rows[0],delivery_date="2027-01-01")]
        with self.assertRaises(Exception):persist(engine,"ci_bad","cdi","fixture",bad,src)
        with engine.connect() as c:
            self.assertEqual(c.execute(text("SELECT count(*) FROM scope3_market_internal.history_research_rows")).scalar(),len(rows))
            self.assertEqual(c.execute(text("SELECT count(*) FROM scope3_market_internal.history_research_batches")).scalar(),1)
            for role in ("anon","authenticated","service_role"):
                self.assertFalse(c.execute(text("SELECT has_table_privilege(:role,'scope3_market_internal.history_research_rows','SELECT,INSERT,UPDATE,DELETE')"),{"role":role}).scalar())
            self.assertTrue(c.execute(text("SELECT relrowsecurity FROM pg_class WHERE oid='scope3_market_internal.history_research_rows'::regclass")).scalar())
        # Review candidate only in disposable CI. No production grants are changed.
        with engine.begin() as c:
            c.execute(text(Path("database/sql/cvm_history_backfill_role_candidate.sql").read_text()))
            c.execute(text("SET LOCAL ROLE scope3_cvm_history_backfill"))
            self.assertEqual(c.execute(text("SELECT count(*) FROM scope3_market_internal.history_research_rows")).scalar(),0)
            self.assertFalse(c.execute(text("SELECT has_table_privilege(current_user,'scope3_market_internal.history_research_rows','UPDATE,DELETE,TRUNCATE')")).scalar())
            c.execute(text("""INSERT INTO scope3_market_internal.history_research_batches
                (batch_id,kind,source,source_digest,row_count)
                VALUES ('cvm_stock_backfill_2023-q2_v1','stocks','fixture',:digest,1)"""),{"digest":src})
            c.execute(text("""INSERT INTO scope3_market_internal.history_research_rows
                (batch_id,cutoff,entity,reference_date,delivery_date,version,source_digest,payload)
                VALUES ('cvm_stock_backfill_2023-q2_v1','2023-04-27','fixture','2022-12-31','2023-04-10',1,:digest,CAST(:payload AS jsonb))"""),{"digest":src,"payload":'{"publication_allowed":false}'})
            self.assertEqual(c.execute(text("SELECT count(*) FROM scope3_market_internal.history_research_rows")).scalar(),1)
        # Continuous operation: existing v1 restrictions remain; v2 only
        # accepts closed, aligned rows corroborated by the private calendar.
        with engine.begin() as c:
            c.execute(text("""CREATE TABLE scope3_market_internal.bolsai_pro_evidence
                (dataset text,ticker text,source_digest text,fetched_at timestamptz,payload jsonb);
                ALTER TABLE scope3_market_internal.bolsai_pro_evidence ENABLE ROW LEVEL SECURITY;
                INSERT INTO scope3_market_internal.bolsai_pro_evidence VALUES
                  ('MONTHLY_BENCHMARK','IBOV',repeat('a',64),'2025-12-03','{"monthly":[{"date":"2025-11-28"}]}'),
                  ('MONTHLY_PRICE','PRIVATE',repeat('b',64),'2025-12-03','{"monthly":[{"date":"2025-11-28"}]}')"""))
            c.execute(text(Path("database/sql/cvm_history_benchmark_reader.sql").read_text()))
            for role in ("anon","authenticated","service_role"):
                self.assertFalse(c.execute(text("SELECT has_table_privilege(:role,'scope3_market_internal.cvm_history_benchmark_calendar','SELECT,INSERT,UPDATE,DELETE')"),{"role":role}).scalar())
            c.execute(text("SET LOCAL ROLE scope3_cvm_history_backfill"))
            self.assertFalse(c.execute(text("SELECT has_table_privilege(current_user,'scope3_market_internal.bolsai_pro_evidence','SELECT')")).scalar())
            self.assertEqual(c.execute(text("SELECT ranking_date,source_digest FROM scope3_market_internal.cvm_history_benchmark_calendar")).all(),[(date(2025,11,28),"a"*64)])
            self.assertFalse(c.execute(text("SELECT has_table_privilege(current_user,'scope3_market_internal.cvm_history_benchmark_calendar','INSERT,UPDATE,DELETE')")).scalar())
            c.execute(text("""INSERT INTO scope3_market_internal.history_research_batches
                (batch_id,kind,source,source_digest,row_count)
                VALUES ('cvm_stock_backfill_2025-11_v2','stocks','fixture',:digest,1)"""),{"digest":src})
            row=dict(cutoff="2025-11-27",entity="fixture",reference_date="2025-09-30",delivery_date="2025-11-25",
                     version=1,source_digest=src,payload={"publication_allowed":False,"accounting_status":"VALID",
                     "ranking_date":"2025-11-28","benchmark_source_sha256":"a"*64})
            stmt=text("""INSERT INTO scope3_market_internal.history_research_rows
                (batch_id,cutoff,entity,reference_date,delivery_date,version,source_digest,payload)
                VALUES ('cvm_stock_backfill_2025-11_v2',:cutoff,:entity,:reference_date,:delivery_date,:version,:source_digest,CAST(:payload AS jsonb))""")
            bad={**row,"entity":"bad","payload":json.dumps({**row["payload"],"benchmark_source_sha256":"b"*64})}
            with self.assertRaises(Exception):
                with c.begin_nested():
                    c.execute(stmt,bad)
            c.execute(stmt,{**row,"payload":json.dumps(row["payload"])})
            self.assertEqual(c.execute(text("SELECT count(*) FROM scope3_market_internal.history_research_rows")).scalar(),2)
        with self.assertRaisesRegex(ValueError,"Aligned ranking already exists"):
            persist(engine,"cvm_stock_backfill_2025-q4_v2","stocks","fixture",[row],src,
                    strict_replay=True,reject_overlapping_rankings=True)
        engine.dispose()

if __name__=="__main__":unittest.main()
