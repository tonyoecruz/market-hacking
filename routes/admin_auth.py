"""Administrative login requires password and TOTP. All state is server-side."""
import logging
import json
from urllib.parse import parse_qs
from fastapi import APIRouter,Request,HTTPException,Depends
from fastapi.responses import HTMLResponse,JSONResponse,RedirectResponse
from starlette.concurrency import run_in_threadpool
from modules.admin_mfa import AdminStore,configuration,password_ok

router=APIRouter()
logger=logging.getLogger(__name__)
COOKIE="__Host-scope3-admin"
ORIGINS={"https://scope3.com.br","https://www.scope3.com.br","https://scope3-app.onrender.com"}
HEADERS={"Cache-Control":"no-store, private","Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'","Referrer-Policy":"no-referrer","X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY"}

def store():
    from database.db_manager import db_manager
    return AdminStore(db_manager.engine)

def unavailable():
    return HTTPException(status_code=503,detail="Admin indisponível",headers={"Cache-Control":"no-store"})

def checked(call):
    try: return call()
    except Exception:
        logger.warning("Admin authentication state unavailable")
        raise unavailable() from None

def verify_admin_origin(request:Request):
    if request.method not in ("GET","HEAD","OPTIONS"):
        origin=request.headers.get("origin")
        host=request.headers.get("host","").lower()
        if origin not in ORIGINS or origin!="https://"+host:
            raise HTTPException(status_code=403,detail="Forbidden",headers={"Cache-Control":"no-store"})

def session_for(request):
    config=configuration()
    token=request.cookies.get(COOKIE)
    if not config or not token: return None
    return checked(lambda:store().session(config,token))

def verify_admin_session(request:Request):
    verify_admin_origin(request)
    session=session_for(request)
    if not session: raise HTTPException(status_code=401,detail="Unauthorized",headers={"Cache-Control":"no-store"})
    if session.get("role")!="super_admin" or session.get("mfa_verified") is not True:
        raise HTTPException(status_code=403,detail="Forbidden",headers={"Cache-Control":"no-store"})
    return session

@router.get("/login",response_class=HTMLResponse)
def login_page(request:Request):
    if not configuration():
        return HTMLResponse("<!doctype html><html lang='pt-BR'><meta charset='utf-8'><title>SCOPE3 Admin</title><h1>Administração temporariamente indisponível</h1><p>Configuração segura necessária.</p></html>",status_code=503,headers=HEADERS)
    if session_for(request):
        return RedirectResponse("/admin/dashboard",status_code=302,headers=HEADERS)
    return HTMLResponse("""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>SCOPE3 — Administração</title><style>body{font:16px system-ui;background:#111827;color:#e5e7eb;margin:0;padding:24px}main{max-width:420px;margin:10vh auto}form{display:grid;gap:12px}input,button{font:inherit;padding:12px;border-radius:6px;border:1px solid #6b7280}button{background:#10b981;color:#10251e;cursor:pointer}</style></head><body><main><h1>Administração SCOPE3</h1><p>Senha e código do autenticador obrigatórios.</p><form method="post" action="/admin/login"><label for="u">Usuário</label><input id="u" name="username" required autocomplete="username" maxlength="64"><label for="p">Senha</label><input id="p" name="password" type="password" required autocomplete="current-password" maxlength="256"><label for="t">Código de seis dígitos</label><input id="t" name="totp" required inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]{6}" maxlength="6"><button type="submit">Entrar</button></form></main></body></html>""",headers=HEADERS)

@router.post("/login")
async def login(request:Request):
    verify_admin_origin(request)
    config=configuration()
    if not config: raise unavailable()
    raw=bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw)>4096: raise HTTPException(status_code=413,detail="Invalid request")
    try:
        content_type=request.headers.get("content-type","").split(";",1)[0].lower()
        is_form=content_type=="application/x-www-form-urlencoded"
        if is_form:
            fields=parse_qs(raw.decode("utf-8"),strict_parsing=True,max_num_fields=3)
            if any(len(v)!=1 for v in fields.values()): raise ValueError()
            data={k:v[0] for k,v in fields.items()}
        elif content_type=="application/json": data=json.loads(raw)
        else: raise ValueError()
        if not isinstance(data,dict) or not set(data)<= {"username","password","totp"}: raise ValueError()
    except (ValueError,TypeError):
        raise HTTPException(status_code=400,detail="Invalid request") from None
    def authenticate():
        service=store()
        if not service.reserve(): return "LIMIT",None
        if not password_ok(config,data.get("username"),data.get("password")): return "DENIED",None
        token=service.issue(config,data.get("totp"))
        return ("OK",token) if token else ("DENIED",None)
    status,token=await run_in_threadpool(checked,authenticate)
    if status=="LIMIT": raise HTTPException(status_code=429,detail="Tente novamente mais tarde",headers={"Retry-After":"60"})
    if not token: raise HTTPException(status_code=401,detail="Invalid credentials")
    response=RedirectResponse("/admin/dashboard",status_code=303,headers=HEADERS) if is_form else JSONResponse({"status":"success","redirect":"/admin/dashboard"},headers=HEADERS)
    response.set_cookie(COOKIE,token,httponly=True,secure=True,samesite="strict",path="/",max_age=7200)
    for path in ("/","/admin"):
        response.delete_cookie("admin_session",path=path,secure=True,httponly=True,samesite="strict")
    return response

@router.post("/logout")
def logout(request:Request):
    verify_admin_origin(request)
    token=request.cookies.get(COOKIE)
    if token: checked(lambda:store().revoke(token))
    response=RedirectResponse("/admin/login",status_code=303,headers=HEADERS)
    response.delete_cookie(COOKIE,path="/",secure=True,httponly=True,samesite="strict")
    return response

@router.get("/verify")
def verify(session:dict=Depends(verify_admin_session)):
    return JSONResponse({"status":"valid","username":"admin","role":"super_admin","mfa_verified":True},headers=HEADERS)
