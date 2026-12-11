"""Integration tests against the disposable PostgreSQL CI service only."""
import copy
import os
import unittest
from pathlib import Path
from sqlalchemy import create_engine, text
from modules.cvm_fii_refresh import persist_snapshots, get_source_url

class FiiPersistenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine(os.environ["SCOPE3_TEST_POSTGRES_URL"])
        if cls.engine.url.host not in ('localhost','127.0.0.1') or cls.engine.url.database != 'scope3_test':
            raise RuntimeError('Refusing to run fixture DDL outside disposable CI database')
        with cls.engine.begin() as conn:
            conn.execute(text("CREATE SCHEMA scope3_market_internal"))
            for role in ("anon","authenticated","service_role"):
                conn.execute(text("CREATE ROLE " + role))
            conn.execute(text(Path("database/sql/cvm_fii_latest.sql").read_text()))

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()

    def row(self):
        return {"cnpj":"12345678000199","reference_date":"2026-10-01",
                "document_version":1,"delivery_date":"2026-11-15",
                "book_value_status":"VALID","publication_allowed":False}

    def save(self, rows):
        return persist_snapshots(self.engine,rows,{"records":len(rows),
                 "year":2026,"source":get_source_url("fii",2026),"publication_allowed":False})

    def test_revision_and_permissions(self):
        row = self.row()
        self.assertEqual(self.save([row]),1)
        self.assertEqual(self.save([row]),0)
        new = dict(row,document_version=2)
        self.assertEqual(self.save([new]),1)
        self.assertEqual(self.save([row]),0)
        with self.assertRaises(ValueError):
            self.save([dict(new,book_value_status="REVIEW")])
        with self.engine.connect() as conn:
            result = conn.execute(text("SELECT document_version, book_value_status, publication_allowed FROM scope3_market_internal.cvm_fii_latest")).one()
            self.assertEqual(tuple(result),(2,"VALID",False))
            for role in ("anon","authenticated","service_role"):
                self.assertFalse(conn.execute(text("SELECT has_table_privilege(:role,'scope3_market_internal.cvm_fii_latest','SELECT')"),{"role":role}).scalar())
            self.assertTrue(conn.execute(text("SELECT relrowsecurity FROM pg_class WHERE oid='scope3_market_internal.cvm_fii_latest'::regclass")).scalar())

    def test_publication_blocked_and_atomic(self):
        first = dict(self.row(),cnpj="12345678000198")
        second = dict(self.row(),cnpj="12345678000197",publication_allowed=True)
        with self.assertRaises(ValueError):
            self.save([first,second])
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(text("SELECT count(*) FROM scope3_market_internal.cvm_fii_latest WHERE cnpj='12345678000198'")).scalar(),0)

    def test_z_live_full_snapshot_roundtrip(self):
        from datetime import datetime, timezone
        from modules.cvm_fii_refresh import collect
        rows, summary = collect(datetime.now(timezone.utc).year)
        self.assertGreater(len(rows), 0)
        self.assertEqual(persist_snapshots(self.engine, rows, summary), len(rows))
        self.assertEqual(persist_snapshots(self.engine, rows, summary), 0)
        with self.engine.connect() as conn:
            count = conn.execute(text("""
                SELECT count(*) FROM scope3_market_internal.cvm_fii_latest
                WHERE cnpj <> '12345678000199'
                AND publication_allowed = false
            """)).scalar()
            self.assertEqual(count, len(rows))

if __name__ == "__main__":
    unittest.main()
