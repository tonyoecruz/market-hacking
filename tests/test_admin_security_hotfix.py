import ast
import hashlib
import os
import unittest
import types
from datetime import datetime,timedelta,timezone
from pathlib import Path
from unittest.mock import MagicMock,patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from routes import admin_auth,admin_safe

PASSWORD="fixture-only-strong-credential"
SALT=b"0123456789abcdef"
HASH="pbkdf2_sha256$600000$"+SALT.hex()+"$"+hashlib.pbkdf2_hmac("sha256",PASSWORD.encode(),SALT,600000).hex()
ORIGIN={"Origin":"https://scope3.com.br"}
class AuthTests(unittest.TestCase):
    def setUp(self):
        admin_auth.admin_sessions.clear()
        admin_auth._attempts.clear()
        self.env=patch.dict(os.environ,{"SCOPE3_ADMIN_PASSWORD_HASH":HASH})
        self.env.start();self.addCleanup(self.env.stop)
        self.db=MagicMock()
        fake_db=types.ModuleType("database.db_manager")
        fake_db.DatabaseManager=lambda:self.db
        fake_scheduler=types.ModuleType("scheduler.scheduler")
        fake_scheduler.get_scheduler_status=lambda:{"status":"fixture"}
        env={}
        with patch.dict("sys.modules",{"database.db_manager":fake_db,"scheduler.scheduler":fake_scheduler}):
            exec(compile(Path("routes/admin.py").read_text(),"routes/admin.py","exec"),env)
        app=FastAPI()
        for router in (admin_auth.router,admin_safe.router,env["router"]):
            app.include_router(router,prefix="/admin")
        self.client=TestClient(app,base_url="https://scope3.com.br")
    def login(self):
        return self.client.post("/admin/login",json={"username":"admin","password":PASSWORD},headers=ORIGIN)
    def test_missing_hash(self):
        with patch.dict(os.environ,{"SCOPE3_ADMIN_PASSWORD_HASH":""}):
            self.assertEqual(self.client.get("/admin/login").status_code,503)
            self.assertEqual(self.login().status_code,503)
            self.assertEqual(self.client.get("/admin/dashboard").status_code,401)
    def test_anonymous(self):
        for path in ("dashboard","status","logs","verify"):
            self.assertEqual(self.client.get("/admin/"+path).status_code,401)
        self.db.get_stats.assert_not_called()
        self.db.get_update_logs.assert_not_called()
    def test_cookie_logout_and_readonly(self):
        r=self.login()
        self.assertEqual(r.status_code,200)
        cookie=";".join(r.headers.get_list("set-cookie")).lower()
        for flag in ("secure","httponly","samesite=strict","path=/admin"):
            self.assertIn(flag,cookie)
        page=self.client.get("/admin/dashboard")
        self.assertEqual(page.status_code,200)
        self.assertIn("no-store",page.headers["cache-control"])
        self.assertIn("default-src 'none'",page.headers["content-security-policy"])
        for path in ("api/users","api/settings","logs/api","logs/view","api/change-password"):
            self.assertEqual(self.client.get("/admin/"+path).status_code,404)
        self.assertEqual(self.client.post("/admin/logout",headers=ORIGIN).status_code,200)
        self.assertEqual(self.client.get("/admin/dashboard").status_code,401)
    def test_native_form_no_external_scripts(self):
        page=self.client.get("/admin/login")
        self.assertEqual(page.status_code,200)
        self.assertNotIn("<script",page.text)
        self.assertIn("form-action 'self'",page.headers["content-security-policy"])
        r=self.client.post("/admin/login",data={"username":"admin","password":PASSWORD},headers=ORIGIN,follow_redirects=False)
        self.assertEqual(r.status_code,303)
        self.assertEqual(r.headers["location"],"/admin/dashboard")
        self.assertEqual(self.client.get("/admin/dashboard").status_code,200)
    def test_origin(self):
        for headers in ({},{"Origin":"https://attacker.invalid"}):
            r=self.client.post("/admin/login",json={"username":"admin","password":PASSWORD},headers=headers)
            self.assertEqual(r.status_code,403)
        self.assertEqual(self.login().status_code,200)
        self.assertEqual(self.client.post("/admin/logout",headers={"Origin":"https://attacker.invalid"}).status_code,403)
        self.assertEqual(self.client.get("/admin/dashboard").status_code,200)
    def test_rotation_expiry_and_role(self):
        self.login()
        token=next(iter(admin_auth.admin_sessions))
        admin_auth.admin_sessions[token]["role"]="viewer"
        self.assertEqual(self.client.get("/admin/dashboard").status_code,403)
        admin_auth.admin_sessions[token]["role"]="super_admin"
        with patch.dict(os.environ,{"SCOPE3_ADMIN_PASSWORD_HASH":HASH[:-2]+("00" if not HASH.endswith("00") else "11")}):
            self.assertEqual(self.client.get("/admin/dashboard").status_code,401)
        self.login()
        token=next(iter(admin_auth.admin_sessions))
        admin_auth.admin_sessions[token]["last_activity"]=datetime.now(timezone.utc)-timedelta(hours=2)
        self.assertEqual(self.client.get("/admin/dashboard").status_code,401)
    def test_attempt_limit_and_body_limit(self):
        for _ in range(5):
            self.assertEqual(self.client.post("/admin/login",json={"username":"admin","password":"wrong"},headers=ORIGIN).status_code,401)
        self.assertEqual(self.login().status_code,429)
        admin_auth._attempts.clear()
        self.assertEqual(self.client.post("/admin/login",content=b"x"*5000,headers=ORIGIN).status_code,413)
    def test_logs_sanitized_and_bounded(self):
        self.login()
        self.db.get_update_logs.return_value=[{"asset_type":"stocks","market":"BR","status":"error","error_message":"fixture secret"}]
        r=self.client.get("/admin/logs?limit=10")
        self.assertEqual(r.status_code,200)
        self.assertNotIn("fixture secret",r.text)
        self.assertEqual(self.client.get("/admin/logs?limit=51").status_code,422)
        self.db.get_update_logs.assert_called_once_with(limit=10)

class WiringTests(unittest.TestCase):
    def test_main_does_not_mount_legacy_admin(self):
        tree=ast.parse(Path("main.py").read_text())
        routers=[]
        for n in ast.walk(tree):
            if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=="include_router" and n.args:
                routers.append(ast.unparse(n.args[0]))
        self.assertIn("admin_safe.router",routers)
        self.assertIn("admin_auth.router",routers)
        self.assertNotIn("admin_panel.router",routers)
        self.assertNotIn("admin_logs.router",routers)
        self.assertIn("auth.router",routers)
        self.assertIn("dashboard.router",routers)

if __name__=="__main__": unittest.main()
