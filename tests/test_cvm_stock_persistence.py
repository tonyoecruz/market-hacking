"""Private stock persistence tests against a disposable PostgreSQL service."""
import copy
import os
import unittest
from pathlib import Path
from datetime import datetime, timezone
from sqlalchemy import create_engine, text
from modules.cvm_stock_refresh import collect, persist_snapshots

class StockPersistenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine(os.environ["SCOPE3_TEST_POSTGRES_URL"])
        if cls.engine.url.host not in ("localhost","127.0.0.1") or cls.engine.url.database != "scope3_test":
            raise RuntimeError("Refusing fixture DDL outside disposable test database")
        with cls.engine.begin() as conn:
            conn.execute(text("CREATE SCHEMA IF NOT EXISTS scope3_market_internal"))
            for role in ("anon","authenticated","service_role"):
                conn.execute(text("DO $$ BEGIN CREATE ROLE " + role + "; EXCEPTION WHEN duplicate_object THEN NULL; END $$"))
            conn.execute(text(Path("database/sql/cvm_stock_latest.sql").read_text()))

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()

    def row(self, cnpj="12345678000199", version=1, base=1):
        return {"cnpj":cnpj,"reference_date":"2026-09-30","source":"CVM_ITR",
                "document_version":version,"annual_base_version":base,"publication_allowed":False,
                "payload":{"fundamentals":{},"indicators":{"publication_allowed":False},
                "provenance":{"primary_reference":"2026-09-30","primary_source":"CVM_ITR",
                              "primary_version":version,"annual_base_version":base},
                "publication_allowed":False}}

    def save(self, rows):
        return persist_snapshots(self.engine,rows,{"records":len(rows),"publication_allowed":False})

    def test_revisions_and_access(self):
        row=self.row()
        self.assertEqual(self.save([row]),1)
        self.assertEqual(self.save([row]),0)
        self.assertEqual(self.save([self.row(base=2)]),1)
        self.assertEqual(self.save([self.row(version=2,base=2)]),1)
        self.assertEqual(self.save([self.row(version=3,base=1)]),0)
        changed=self.row(version=2,base=2)
        changed["payload"]["fundamentals"]["changed"]=True
        with self.assertRaises(ValueError):
            self.save([changed])
        with self.engine.connect() as conn:
            result=conn.execute(text("SELECT document_version,annual_base_version,publication_allowed FROM scope3_market_internal.cvm_stock_latest WHERE cnpj='12345678000199'")).one()
            self.assertEqual(tuple(result),(2,2,False))
            for role in ("anon","authenticated","service_role"):
                self.assertFalse(conn.execute(text("SELECT has_table_privilege(:role,'scope3_market_internal.cvm_stock_latest','SELECT')"),{"role":role}).scalar())
            self.assertTrue(conn.execute(text("SELECT relrowsecurity FROM pg_class WHERE oid='scope3_market_internal.cvm_stock_latest'::regclass")).scalar())

    def test_block_publication_and_duplicate(self):
        first=self.row("12345678000198")
        second=self.row("12345678000197")
        second["payload"]["indicators"]["publication_allowed"]=True
        with self.assertRaises(ValueError):
            self.save([first,second])
        with self.assertRaises(ValueError):
            self.save([first,first])
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(text("SELECT count(*) FROM scope3_market_internal.cvm_stock_latest WHERE cnpj='12345678000198'")).scalar(),0)

    def test_z_live_roundtrip(self):
        rows,summary=collect(datetime.now(timezone.utc).year)
        self.assertGreater(len(rows),0)
        self.assertGreater(summary["coverage"]["parent_net_income_ttm"],0)
        self.assertEqual(persist_snapshots(self.engine,rows,summary),len(rows))
        self.assertEqual(persist_snapshots(self.engine,rows,summary),0)
        with self.engine.connect() as conn:
            count=conn.execute(text("SELECT count(*) FROM scope3_market_internal.cvm_stock_latest WHERE cnpj <> '12345678000199' AND publication_allowed=false")).scalar()
            self.assertEqual(count,len(rows))
        import json
        print("[CVM STOCK LIVE ROUNDTRIP]",json.dumps(summary,ensure_ascii=False))

if __name__ == "__main__":
    unittest.main()
