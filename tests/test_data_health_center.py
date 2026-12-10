import os
import unittest
from pathlib import Path
from sqlalchemy import create_engine,text
from modules.data_health_center import snapshot,start_cycle,finish_cycle,outcome

class DatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine=create_engine(os.environ["SCOPE3_TEST_POSTGRES_URL"])
        if cls.engine.url.host not in ("localhost","127.0.0.1") or cls.engine.url.database!="scope3_test": raise RuntimeError("disposable only")
        with cls.engine.begin() as c:
            c.execute(text("CREATE SCHEMA IF NOT EXISTS scope3_market_internal"))
            for role in ("anon","authenticated","service_role"):
                c.execute(text("DO $$ BEGIN CREATE ROLE "+role+"; EXCEPTION WHEN duplicate_object THEN NULL; END $$"))
            c.execute(text(Path("database/sql/data_health_center.sql").read_text()))
    @classmethod
    def tearDownClass(cls): cls.engine.dispose()
    def test_cycle_and_sanitization(self):
        ident=start_cycle(self.engine)
        finish_cycle(self.engine,ident,{"stocks_br":"ERROR: secret-fixture","cvm_fii_internal":"SUCCESS (5)","other":"secret"})
        with self.engine.connect() as c:
            r=c.execute(text("SELECT status,outcomes FROM scope3_market_internal.data_health_cycles WHERE cycle_id=CAST(:id AS uuid)"),{"id":ident}).one()
            self.assertEqual(r.status,"PARTIAL")
            self.assertEqual(r.outcomes,{"stocks_br":"ERROR","cvm_fii_internal":"SUCCESS"})
            for role in ("anon","authenticated","service_role"):
                self.assertFalse(c.execute(text("SELECT has_table_privilege(:r,'scope3_market_internal.data_health_cycles','SELECT')"),{"r":role}).scalar())
    def test_missing_relation_isolated(self):
        r=snapshot(self.engine)
        self.assertEqual(r["groups"]["cvm"]["status"],"NOT_INSTALLED")
        self.assertEqual(r["groups"]["cycles"]["status"],"AVAILABLE")
        self.assertEqual(r["groups"]["cycle_latest"]["status"],"AVAILABLE")
        self.assertEqual(r["groups"]["brapi_budget"]["status"],"AVAILABLE")
        self.assertFalse(r["publication_allowed"])
    def test_outcomes(self):
        self.assertEqual(outcome({"status":"HTTP_429"}),"HTTP_429")
        self.assertEqual(outcome("ERROR: password"),"ERROR")
        self.assertEqual(outcome("arbitrary secret"),"UNKNOWN")

if __name__=="__main__": unittest.main()
