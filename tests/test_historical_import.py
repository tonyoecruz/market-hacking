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

class AccountingLagRegression(unittest.TestCase):
    @unittest.skipUnless(os.getenv("SCOPE3_TEST_POSTGRES_URL"),"isolated PostgreSQL required")
    def test_actual_ctes_fallback_only_from_timely_valid_latest(self):
        # Execute the identical selection CTEs in all three SQL files on
        # synthetic immutable snapshots (no production tables or roles).
        engine=create_engine(os.environ["SCOPE3_TEST_POSTGRES_URL"])
        old={"source":"itr","version":1,"delivered":"2023-11-10","reference":"2023-09-30","document_id":"old"}
        annual={"source":"dfp","version":1,"delivered":"2024-03-20","reference":"2023-12-31","document_id":"new"}
        revised={**old,"version":2,"document_id":"revision","delivered":"2024-03-22"}
        data=[]
        def row(entity,cutoff,ref,delivery,status,docs):
            data.append(dict(batch_id="prior" if cutoff=="2024-02-28" else "current",
                cutoff=cutoff,entity=entity,reference_date=ref,delivery_date=delivery,version=1,
                payload=dict(accounting_status=status,accounting_layout="GENERAL",
                    ranking_date=(date.fromisoformat(cutoff)+timedelta(days=1)).isoformat(),documents=docs)))
        for entity in ("ok","review","missing","prior_review","revised","same_day","already_admissible"):
            row(entity,"2024-02-28","2023-09-30","2023-11-10",
                "REVIEW" if entity=="prior_review" else "VALID",[old])
            if entity=="missing":continue  # tombstone / absent newest record
            row(entity,"2024-03-27","2023-09-30" if entity=="already_admissible" else "2023-12-31",
                "2024-03-28" if entity=="same_day" else "2024-03-20",
                "REVIEW" if entity=="review" else "VALID",
                [revised,annual] if entity=="revised" else [old,annual])
        seed="""WITH fixture_rows AS (
          SELECT * FROM jsonb_to_recordset(CAST(:rows AS jsonb)) AS x(
            batch_id text,cutoff date,entity text,reference_date date,delivery_date date,version int,payload jsonb)
        ), fixture_batches AS (SELECT DISTINCT batch_id,'stocks' AS kind FROM fixture_rows),
        """
        try:
            with engine.connect() as c:
                self.assertEqual(c.execute(text("SELECT date '2024-03-28'-date '2023-12-31'")).scalar(),88)
                for filename,prefix in (("quant_stocks_ranks.sql",""),("stock_research_comparison.sql",""),("ai_v3_hybrid.sql","st_")):
                    sql=Path("database/sql",filename).read_text()
                    a=sql.index(prefix+"stock_snapshots AS MATERIALIZED (")
                    b=sql.index("), "+prefix+"growth_reports AS MATERIALIZED (",a)
                    ct=sql[a:b]+")"
                    ct=ct.replace("scope3_market_internal.history_research_rows","fixture_rows").replace("scope3_market_internal.history_research_batches","fixture_batches")
                    statement=seed+prefix+"months AS (SELECT date '2024-03-28' AS d), "+ct
                    statement+=" SELECT entity,reference_date,cutoff,delivery_date FROM "+prefix+"admissible_reports ORDER BY entity"
                    result=c.execute(text(statement),{"rows":json.dumps(data),"batch_end":date(2024,4,1)}).all()
                    self.assertEqual(result,[
                        ("already_admissible",date(2023,9,30),date(2024,3,27),date(2024,3,20)),
                        ("ok",date(2023,9,30),date(2024,2,28),date(2023,11,10))],filename)
        finally:engine.dispose()

if __name__=="__main__":unittest.main()
