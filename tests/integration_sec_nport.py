import os
import unittest
from pathlib import Path
from sqlalchemy import create_engine,text
from test_sec_nport_history import archive
from modules.sec_nport_persistence import persist

class SecPostgresIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine=create_engine(os.environ["TEST_DB"])
        with cls.engine.begin() as c:
            c.execute(text("CREATE SCHEMA IF NOT EXISTS scope3_market_internal"))
            for role in ("anon","authenticated","service_role"):
                c.execute(text("CREATE ROLE "+role+" NOLOGIN"))
            c.execute(text(Path("database/sql/sec_nport_history_candidate.sql").read_text()))
    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()
    def test_persist_and_conflict(self):
        raw=archive(cls="")
        self.assertEqual(persist(self.engine,raw),1)
        self.assertEqual(persist(self.engine,raw),1)
        with self.assertRaises(ValueError):
            persist(self.engine,archive(cls="",returns="4\\t0\\t0".replace("\\t","\t")))
        with self.engine.connect() as c:
            row=c.execute(text("SELECT count(*),count(class_id),bool_or(publication_allowed) FROM scope3_market_internal.sec_nport_history")).one()
            self.assertEqual(tuple(row),(1,0,False))
    def test_roles(self):
        with self.engine.connect() as c:
            for role in ("anon","authenticated","service_role"):
                for privilege in ("SELECT","INSERT","UPDATE","DELETE"):
                    self.assertFalse(c.execute(text("SELECT has_table_privilege(:r,'scope3_market_internal.sec_nport_history',:p)"),{"r":role,"p":privilege}).scalar())
            self.assertTrue(c.execute(text("SELECT relrowsecurity FROM pg_class WHERE oid='scope3_market_internal.sec_nport_history'::regclass")).scalar())
