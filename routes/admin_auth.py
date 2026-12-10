"""Admin authentication: no embedded credentials; fail closed until configured."""
import os
import hashlib
import hmac
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Request, HTTPException, Depends
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

router = APIRouter()
templates = Jinja2Templates(directory="templates")
admin_sessions = {}
_lock = threading.RLock()
_attempts = []
SESSION_TIMEOUT = timedelta(hours=1)
ABSOLUTE_TIMEOUT = timedelta(hours=4)
MAX_SESSIONS = 100

def _credential():
    # PBKDF2-SHA256: 600000 iterations; 16-byte random salt, 32-byte digest (hex).
    raw=os.getenv("SCOPE3_ADMIN_PASSWORD_HASH","").strip()
    try:
        scheme, rounds, salt, digest=raw.split("$")
        if scheme!="pbkdf2_sha256" or rounds!="600000": return None
        salt,digest=bytes.fromhex(salt),bytes.fromhex(digest)
        if len(salt)!=16 or len(digest)!=32: return None
        return salt,digest,hashlib.sha256(raw.encode()).hexdigest()
    except (ValueError,TypeError):
        return None

def verify_password(username,password):
    cred=_credential()
    if not cred or not isinstance(password,str) or len(password)>256: return False
    salt,digest,_=cred
    return hmac.compare_digest(hashlib.pbkdf2_hmac("sha256",password.encode(),salt,600000),digest) and username=="admin"

def _reserve_login():
    now=time.monotonic()
    with _lock:
        _attempts[:]=[x for x in _attempts if x>now-60]
        if len(_attempts)>=5: return False
        _attempts.append(now)
        return True

def create_session(username):
    cred=_credential()
    if not cred or username!="admin": raise HTTPException(status_code=503,detail="Admin indisponível")
    now=datetime.now(timezone.utc)
    with _lock:
        for key in list(admin_sessions):
            if now-admin_sessions[key]["created_at"]>ABSOLUTE_TIMEOUT or now-admin_sessions[key]["last_activity"]>SESSION_TIMEOUT:
                admin_sessions.pop(key,None)
        if len(admin_sessions)>=MAX_SESSIONS: raise HTTPException(status_code=503,detail="Admin indisponível")
        token=secrets.token_urlsafe(32)
        admin_sessions[token]={"username":username,"role":"super_admin","created_at":now,"last_activity":now,"credential_version":cred[2]}
        return token

def get_session(session_id):
    cred=_credential()
    if not cred or not session_id: return None
    with _lock:
        s=admin_sessions.get(session_id)
        if not s: return None
        now=datetime.now(timezone.utc)
        if s["credential_version"]!=cred[2] or now-s["created_at"]>ABSOLUTE_TIMEOUT or now-s["last_activity"]>SESSION_TIMEOUT:
            admin_sessions.pop(session_id,None)
            return None
        s["last_activity"]=now
        return dict(s)

def verify_admin_origin(request:Request):
    if request.method not in ('GET','HEAD','OPTIONS'):
        if request.headers.get('origin') not in ('https://scope3.com.br','https://www.scope3.com.br','https://scope3-app.onrender.com'):
            raise HTTPException(status_code=403,detail='Forbidden',headers={'Cache-Control':'no-store'})


def verify_admin_session(request:Request):
    verify_admin_origin(request)
    session=get_session(request.cookies.get("admin_session"))
    if not session: raise HTTPException(status_code=401,detail="Unauthorized",headers={"Cache-Control":"no-store"})
    if session.get("role")!="super_admin": raise HTTPException(status_code=403,detail="Forbidden",headers={"Cache-Control":"no-store"})
    return session

@router.get("/login",response_class=HTMLResponse)
async def admin_login_page(request:Request):
    if get_session(request.cookies.get("admin_session")):
        return RedirectResponse("/admin/dashboard",status_code=302,headers={"Cache-Control":"no-store"})
    if not _credential():
        return HTMLResponse("<!doctype html><html lang='pt-BR'><meta charset='utf-8'><title>SCOPE3 Admin</title><h1>Administração temporariamente indisponível</h1><p>Configuração segura necessária.</p></html>",status_code=503,headers={"Cache-Control":"no-store","Content-Security-Policy":"default-src 'none'; frame-ancestors 'none'"})
    return HTMLResponse("""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>SCOPE3 — Administração</title><style>body{font:16px system-ui;background:#111827;color:#e5e7eb;margin:0;padding:24px}main{max-width:420px;margin:10vh auto}form{display:grid;gap:12px}input,button{font:inherit;padding:12px;border-radius:6px;border:1px solid #6b7280}button{background:#10b981;color:#10251e;cursor:pointer}label{display:block}</style></head><body><main><h1>Administração SCOPE3</h1><p>Acesso administrativo protegido.</p><form method="post" action="/admin/login"><label for="u">Usuário</label><input id="u" name="username" required autocomplete="username" maxlength="64"><label for="p">Senha</label><input id="p" name="password" type="password" required autocomplete="current-password" maxlength="256"><button type="submit">Entrar</button></form></main></body></html>""",headers={"Cache-Control":"no-store","Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"})

@router.post("/login")
async def admin_login(request:Request):
    from starlette.concurrency import run_in_threadpool
    verify_admin_origin(request)
    if not _credential(): raise HTTPException(status_code=503,detail="Admin indisponível")
    if not _reserve_login(): raise HTTPException(status_code=429,detail="Tente novamente mais tarde")
    try:
        raw=bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw)>4096: raise HTTPException(status_code=413,detail="Invalid request")
        import json
        content_type=request.headers.get("content-type","").split(";",1)[0].lower()
        is_form=content_type=="application/x-www-form-urlencoded"
        if is_form:
            from urllib.parse import parse_qs
            fields=parse_qs(raw.decode("utf-8"),strict_parsing=True,max_num_fields=2)
            if set(fields)!={"username","password"} or any(len(v)!=1 for v in fields.values()): raise ValueError()
            data={k:v[0] for k,v in fields.items()}
        elif content_type=="application/json":
            data=json.loads(raw)
        else: raise ValueError()
        if not isinstance(data,dict): raise ValueError()
    except (ValueError,TypeError):
        raise HTTPException(status_code=400,detail="Invalid request")
    if not await run_in_threadpool(verify_password,data.get("username"),data.get("password")):
        raise HTTPException(status_code=401,detail="Invalid credentials")
    with _lock:
        admin_sessions.pop(request.cookies.get("admin_session"),None)
    token=create_session("admin")
    response=RedirectResponse("/admin/dashboard",status_code=303,headers={"Cache-Control":"no-store"}) if is_form else JSONResponse({"status":"success","message":"Login successful","redirect":"/admin/dashboard"},headers={"Cache-Control":"no-store"})
    response.delete_cookie("admin_session",path="/",secure=True,httponly=True,samesite="strict")
    response.set_cookie("admin_session",token,httponly=True,secure=True,max_age=14400,samesite="strict",path="/admin")
    return response

@router.post("/logout")
async def admin_logout(request:Request):
    verify_admin_origin(request)
    with _lock:
        admin_sessions.pop(request.cookies.get("admin_session"),None)
    response=JSONResponse({"status":"success","message":"Logged out successfully"},headers={"Cache-Control":"no-store"})
    response.delete_cookie("admin_session",path="/",secure=True,httponly=True,samesite="strict")
    response.delete_cookie("admin_session",path="/admin",secure=True,httponly=True,samesite="strict")
    return response

@router.get("/verify")
async def verify_session(session:dict=Depends(verify_admin_session)):
    return JSONResponse({"status":"valid","username":session["username"],"role":session["role"]},headers={"Cache-Control":"no-store"})
