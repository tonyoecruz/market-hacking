import os,hashlib,base64,unittest
from pathlib import Path
from unittest.mock import patch,MagicMock
from concurrent.futures import ThreadPoolExecutor
from sqlalchemy import create_engine,text
from fastapi import FastAPI
from fastapi.testclient import TestClient
from modules.admin_mfa import configuration,totp,matching_step,AdminStore,token_digest
from routes import admin_auth,admin_safe,data_health

PASSWORD="fixture-only-strong-password"
SEED=b"12345678901234567890" # RFC 6238 test vector, never a production secret
SALT=b"0123456789abcdef"
HASH="pbkdf2_sha256$600000$"+SALT.hex()+"$"+hashlib.pbkdf2_hmac("sha256",PASSWORD.encode(),SALT,600000).hex()
ENV={"SCOPE3_ADMIN_PASSWORD_HASH":HASH,"SCOPE3_ADMIN_TOTP_SECRET":base64.b32encode(SEED).decode()}
ORIGIN={"Origin":"https://scope3.com.br"}

class TotpTests(unittest.TestCase):
    def test_rfc6238(self):
        for t,expected in [(59,"94287082"),(1111111109,"07081804"),(1111111111,"14050471"),(1234567890,"89005924"),(2000000000,"69279037"),(20000000000,"65353130")]:
            self.assertEqual(totp(SEED,t//30,8),expected)
        self.assertIsNone(matching_step(SEED,"abc123",59))
    def test_missing_and_malformed(self):
        with patch.dict(os.environ,ENV):
            self.assertIsNotNone(configuration())
            with patch.dict(os.environ,{"SCOPE3_ADMIN_TOTP_SECRET":"invalid"}): self.assertIsNone(configuration())

class DBTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine=create_engine(os.environ["SCOPE3_TEST_POSTGRES_URL"])
        if cls.engine.url.host not in ("localhost","127.0.0.1") or cls.engine.url.database!="scope3_test": raise RuntimeError("disposable DB only")
        with cls.engine.begin() as c:
            c.execute(text("CREATE SCHEMA IF NOT EXISTS scope3_market_internal"))
            for role in ("anon","authenticated","service_role"):
                c.execute(text("DO $$ BEGIN CREATE ROLE "+role+"; EXCEPTION WHEN duplicate_object THEN NULL; END $$"))
            c.execute(text(Path("database/sql/admin_mfa.sql").read_text()))
            c.execute(text(Path("database/sql/data_health_center.sql").read_text()))
    @classmethod
    def tearDownClass(cls): cls.engine.dispose()
    def setUp(self):
        with self.engine.begin() as c:
            c.execute(text("UPDATE scope3_market_internal.admin_auth_state SET attempts='{}',seed_fingerprint=NULL,last_totp_step=NULL,session_digest=NULL,credential_version=NULL,created_at=NULL,last_activity=NULL"))
        self.env=patch.dict(os.environ,ENV)
        self.env.start();self.addCleanup(self.env.stop)
        self.store=AdminStore(self.engine)
        self.patch=patch("routes.admin_auth.store",return_value=self.store)
        self.patch.start();self.addCleanup(self.patch.stop)
        app=FastAPI()
        for r in (admin_auth.router,admin_safe.router,data_health.router): app.include_router(r,prefix="/admin")
        self.client=TestClient(app,base_url="https://scope3.com.br")
    def code(self,offset=0):
        with self.engine.connect() as c:
            t=c.execute(text("SELECT extract(epoch FROM clock_timestamp())")).scalar()
        return totp(SEED,int(t)//30+offset)
    def login(self,code=None,headers=ORIGIN,password=PASSWORD):
        return self.client.post("/admin/login",json={"username":"admin","password":password,"totp":code if code is not None else self.code()},headers=headers)
    def test_mfa_and_secure_cookie(self):
        self.assertEqual(self.client.get("/admin/data-health").status_code,401)
        self.assertEqual(self.login(code="").status_code,401)
        self.assertEqual(self.login(password="wrong").status_code,401)
        r=self.login()
        self.assertEqual(r.status_code,200)
        for flag in ("secure","httponly","samesite=strict","path=/","__host-scope3-admin"):
            self.assertIn(flag,r.headers["set-cookie"].lower())
        self.assertEqual(self.client.get("/admin/verify").json()["mfa_verified"],True)
        with self.engine.connect() as c:
            stored=c.execute(text("SELECT session_digest FROM scope3_market_internal.admin_auth_state")).scalar()
        self.assertEqual(stored,token_digest(self.client.cookies.get(admin_auth.COOKIE)))
        self.assertNotEqual(stored,self.client.cookies.get(admin_auth.COOKIE))
    def test_atomic_replay_concurrent(self):
        cfg=configuration();code=self.code()
        with ThreadPoolExecutor(max_workers=2) as ex:
            results=list(ex.map(lambda _:AdminStore(self.engine).issue(cfg,code),range(2)))
        self.assertEqual(sum(x is not None for x in results),1)
        self.assertIsNone(AdminStore(self.engine).issue(cfg,code))
    def test_shared_limit(self):
        with ThreadPoolExecutor(max_workers=8) as ex:
            results=list(ex.map(lambda _:AdminStore(self.engine).reserve(),range(8)))
        self.assertEqual(sum(results),5)
        self.assertEqual(self.login().status_code,429)
    def test_session_rotation_expiry_and_logout(self):
        self.assertEqual(self.login().status_code,200)
        old=self.client.cookies.get(admin_auth.COOKIE)
        self.assertEqual(self.login(code=self.code(1)).status_code,200)
        self.assertIsNone(self.store.session(configuration(),old))
        with self.engine.begin() as c:
            c.execute(text("UPDATE scope3_market_internal.admin_auth_state SET last_activity=now()-interval '21 minutes'"))
        self.assertEqual(self.client.get("/admin/verify").status_code,401)
        with self.engine.begin() as c:
            c.execute(text("UPDATE scope3_market_internal.admin_auth_state SET last_totp_step=NULL"))
        self.assertEqual(self.login().status_code,200)
        with patch.dict(os.environ,{"SCOPE3_ADMIN_PASSWORD_HASH":HASH[:-2]+("00" if not HASH.endswith("00") else "11")}):
            self.assertEqual(self.client.get("/admin/verify").status_code,401)
        with self.engine.begin() as c:
            c.execute(text("UPDATE scope3_market_internal.admin_auth_state SET last_totp_step=NULL"))
        self.assertEqual(self.login().status_code,200)
        self.assertEqual(self.client.post("/admin/logout",headers=ORIGIN,follow_redirects=False).status_code,303)
        self.assertEqual(self.client.get("/admin/verify").status_code,401)
    def test_origin_and_no_fallback(self):
        for headers in ({},{"Origin":"https://evil.invalid"},{"Origin":"https://www.scope3.com.br"}):
            self.assertEqual(self.login(headers=headers).status_code,403)
        self.client.cookies.set("admin_session","old-cookie")
        self.assertEqual(self.client.get("/admin/verify").status_code,401)
        with patch.dict(os.environ,{"SCOPE3_ADMIN_TOTP_SECRET":""}):
            self.assertEqual(self.client.get("/admin/login").status_code,503)
            self.assertEqual(self.login().status_code,503)
    def test_health_escaped_and_private(self):
        with patch("routes.data_health.get_health") as load:
            self.assertEqual(self.client.get("/admin/data-health").status_code,401)
            load.assert_not_called()
        self.assertEqual(self.login().status_code,200)
        fixture={"generated_at":"fixture","flags":{},"budget_limits":{"24h":25,"31d":800},
                 "groups":{"cvm":{"status":"AVAILABLE","rows":[{"ticker":"<img src=x onerror=alert(1)>"}]}}}
        with patch("routes.data_health.get_health",return_value=fixture):
            page=self.client.get("/admin/data-health")
            self.assertEqual(page.status_code,200)
            self.assertNotIn("<img src=x",page.text)
            self.assertIn("&lt;img",page.text)
            self.assertIn("default-src 'none'",page.headers["content-security-policy"])
            self.assertIn("no-store",page.headers["cache-control"])
        with self.engine.connect() as c:
            for role in ("anon","authenticated","service_role"):
                for table in ("admin_auth_state","data_health_cycles"):
                    self.assertFalse(c.execute(text("SELECT has_table_privilege(:r,:t,'SELECT')"),{"r":role,"t":"scope3_market_internal."+table}).scalar())
    def test_health_failure_and_absolute_timeout(self):
        self.assertEqual(self.login().status_code,200)
        with patch("routes.data_health.get_health",side_effect=RuntimeError("fixture secret")):
            page=self.client.get("/admin/data-health")
            self.assertEqual(page.status_code,503)
            self.assertNotIn("fixture secret",page.text)
        with self.engine.begin() as c:
            c.execute(text("UPDATE scope3_market_internal.admin_auth_state SET created_at=now()-interval '121 minutes'"))
        self.assertEqual(self.client.get("/admin/verify").status_code,401)
    def test_wrong_role_or_missing_mfa(self):
        self.assertEqual(self.login().status_code,200)
        for session in ({"role":"viewer","mfa_verified":True},{"role":"super_admin","mfa_verified":False}):
            with patch.object(self.store,"session",return_value=session):
                self.assertEqual(self.client.get("/admin/data-health").status_code,403)
    def test_legacy_monitoring_protected(self):
        import types
        db=MagicMock()
        fake_db=types.ModuleType("database.db_manager")
        fake_db.DatabaseManager=lambda:db
        fake_scheduler=types.ModuleType("scheduler.scheduler")
        fake_scheduler.get_scheduler_status=lambda:{"status":"fixture"}
        env={}
        with patch.dict("sys.modules",{"database.db_manager":fake_db,"scheduler.scheduler":fake_scheduler}):
            exec(compile(Path("routes/admin.py").read_text(),"routes/admin.py","exec"),env)
        app=FastAPI()
        app.include_router(env["router"],prefix="/admin")
        client=TestClient(app,base_url="https://scope3.com.br")
        self.assertEqual(client.get("/admin/status").status_code,401)
        self.assertEqual(client.get("/admin/logs").status_code,401)
        db.get_stats.assert_not_called()
        db.get_update_logs.assert_not_called()
        self.assertEqual(self.login().status_code,200)
        client.cookies.set(admin_auth.COOKIE,self.client.cookies.get(admin_auth.COOKIE))
        db.get_update_logs.return_value=[{"asset_type":"stocks","status":"error","error_message":"fixture secret"}]
        result=client.get("/admin/logs?limit=10")
        self.assertEqual(result.status_code,200)
        self.assertNotIn("fixture secret",result.text)
        self.assertEqual(client.get("/admin/logs?limit=51").status_code,422)
    def test_store_outage_fails_closed(self):
        with patch("routes.admin_auth.store",side_effect=RuntimeError("fixture sensitive")):
            r=self.login()
            self.assertEqual(r.status_code,503)
            self.assertNotIn("fixture sensitive",r.text)
    def test_native_form_and_body_limit(self):
        page=self.client.get("/admin/login")
        self.assertNotIn("<script",page.text)
        self.assertIn('name="totp"',page.text)
        self.assertEqual(self.client.post("/admin/login",content=b"x"*5000,headers=ORIGIN).status_code,413)
        r=self.client.post("/admin/login",data={"username":"admin","password":PASSWORD,"totp":self.code()},headers=ORIGIN,follow_redirects=False)
        self.assertEqual(r.status_code,303)

if __name__=="__main__": unittest.main()
