import os
import hashlib
import unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
from unittest.mock import patch
from sqlalchemy import create_engine,text
from modules.data_health_center import snapshot,start_cycle,finish_cycle,outcome
from routes import admin_auth,data_health
from fastapi import FastAPI
from fastapi.testclient import TestClient

PASSWORD="fixture-only-not-production"
SALT=b"0123456789abcdef"
HASH="pbkdf2_sha256$600000$"+SALT.hex()+"$"+hashlib.pbkdf2_hmac("sha256",PASSWORD.encode(),SALT,600000).hex()

class AuthTests(unittest.TestCase):
    def setUp(self):
        admin_auth.admin_sessions.clear()
        admin_auth._attempts.clear()
        self.env=patch.dict(os.environ,{"SCOPE3_ADMIN_PASSWORD_HASH":HASH})
        self.env.start()
        self.addCleanup(self.env.stop)
        app=FastAPI()
        app.include_router(admin_auth.router,prefix="/admin")
        app.include_router(data_health.router,prefix="/admin")
        self.client=TestClient(app,base_url="https://testserver")
    def test_anonymous_and_invalid_cookie(self):
        with patch("routes.data_health.get_health") as load:
            self.assertEqual(self.client.get("/admin/data-health").status_code,401)
            self.client.cookies.set("admin_session","invalid")
            self.assertEqual(self.client.get("/admin/data-health").status_code,401)
            load.assert_not_called()
    def test_config_missing_fails_closed(self):
        with patch.dict(os.environ,{"SCOPE3_ADMIN_PASSWORD_HASH":""}):
            self.assertEqual(self.client.post("/admin/login",json={"username":"admin","password":PASSWORD}).status_code,503)
            self.assertEqual(self.client.get("/admin/data-health").status_code,401)
    def test_login_secure_cookie_page_escape_logout(self):
        login=self.client.post("/admin/login",json={"username":"admin","password":PASSWORD})
        self.assertEqual(login.status_code,200)
        cookie=login.headers["set-cookie"].lower()
        for flag in ("httponly","secure","samesite=strict","path=/admin"):
            self.assertIn(flag,cookie)
        result={"generated_at":"2026-12-10T00:00:00+00:00","flags":{"CVM":False},"budget_limits":{"24h":25,"31d":800},
          "groups":{"cvm":{"status":"AVAILABLE","rows":[{"name":"<script>alert(1)</script>","total":446}]},
                    "sec":{"status":"NOT_INSTALLED","rows":[]}}}
        with patch("routes.data_health.get_health",return_value=result):
            page=self.client.get("/admin/data-health")
            self.assertEqual(page.status_code,200)
            self.assertIn("446",page.text)
            self.assertIn("&lt;script&gt;",page.text)
            self.assertNotIn("<script>",page.text)
            self.assertIn("Estrutura não instalada",page.text)
            self.assertIn("no-store",page.headers["cache-control"])
            self.assertIn("frame-ancestors 'none'",page.headers["content-security-policy"])
        self.client.post("/admin/logout")
        self.assertEqual(self.client.get("/admin/data-health").status_code,401)
    def test_wrong_role_and_expired_session(self):
        token=admin_auth.create_session("admin")
        self.client.cookies.set("admin_session",token)
        admin_auth.admin_sessions[token]["role"]="viewer"
        self.assertEqual(self.client.get("/admin/data-health").status_code,403)
        admin_auth.admin_sessions[token]["role"]="super_admin"
        admin_auth.admin_sessions[token]["created_at"]=datetime.now(timezone.utc)-timedelta(hours=5)
        self.assertEqual(self.client.get("/admin/data-health").status_code,401)
    def test_rate_limit_and_rotation(self):
        for _ in range(5):
            self.assertEqual(self.client.post("/admin/login",json={"username":"bad","password":"bad"}).status_code,401)
        self.assertEqual(self.client.post("/admin/login",json={"username":"admin","password":PASSWORD}).status_code,429)
        token=admin_auth.create_session("admin")
        self.client.cookies.set("admin_session",token)
        with patch.dict(os.environ,{"SCOPE3_ADMIN_PASSWORD_HASH":HASH[:-2]+("00" if not HASH.endswith("00") else "11")}):
            self.assertEqual(self.client.get("/admin/data-health").status_code,401)
    def test_database_failure_generic(self):
        token=admin_auth.create_session("admin")
        self.client.cookies.set("admin_session",token)
        with patch("routes.data_health.get_health",side_effect=RuntimeError("secret-fixture")):
            page=self.client.get("/admin/data-health")
            self.assertEqual(page.status_code,503)
            self.assertNotIn("secret-fixture",page.text)
            self.assertIn("no-store",page.headers["cache-control"])

class LegacyRouteTests(unittest.TestCase):
    def test_legacy_status_and_logs_require_admin(self):
        import types
        from unittest.mock import MagicMock
        db=MagicMock()
        fake_db=types.ModuleType("database.db_manager")
        fake_db.DatabaseManager=lambda:db
        fake_scheduler=types.ModuleType("scheduler.scheduler")
        fake_scheduler.get_scheduler_status=MagicMock()
        env={}
        with patch.dict("sys.modules",{"database.db_manager":fake_db,"scheduler.scheduler":fake_scheduler}):
            exec(compile(Path("routes/admin.py").read_text(),"routes/admin.py","exec"),env)
        app=FastAPI()
        app.include_router(env["router"],prefix="/admin")
        client=TestClient(app)
        self.assertEqual(client.get("/admin/status").status_code,401)
        self.assertEqual(client.get("/admin/logs").status_code,401)
        db.get_stats.assert_not_called()
        db.get_update_logs.assert_not_called()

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
