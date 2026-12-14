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
        bad=[dict(rows[0],delivery_date="2027-01-01")]
        with self.assertRaises(Exception):persist(engine,"ci_bad","cdi","fixture",bad,src)
        with engine.connect() as c:
            self.assertEqual(c.execute(text("SELECT count(*) FROM scope3_market_internal.history_research_rows")).scalar(),len(rows))
            self.assertEqual(c.execute(text("SELECT count(*) FROM scope3_market_internal.history_research_batches")).scalar(),1)
            for role in ("anon","authenticated","service_role"):
                self.assertFalse(c.execute(text("SELECT has_table_privilege(:role,'scope3_market_internal.history_research_rows','SELECT,INSERT,UPDATE,DELETE')"),{"role":role}).scalar())
            self.assertTrue(c.execute(text("SELECT relrowsecurity FROM pg_class WHERE oid='scope3_market_internal.history_research_rows'::regclass")).scalar())
        engine.dispose()

if __name__=="__main__":unittest.main()
