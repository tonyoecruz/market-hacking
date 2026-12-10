"""Temporary, read-only admin landing page during security containment."""
from fastapi import APIRouter,Depends
from fastapi.responses import HTMLResponse
from routes.admin_auth import verify_admin_session

router=APIRouter()
@router.get("/dashboard",response_class=HTMLResponse,include_in_schema=False)
def dashboard(session:dict=Depends(verify_admin_session)):
    return HTMLResponse("""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>SCOPE3 Administração</title></head><body><main><h1>SCOPE3 — Administração segura</h1><p>Modo temporário de contenção. O painel legado e as operações de escrita permanecem desabilitados até a revisão de segurança.</p><p><a href="/admin/data-health">Data Health Center</a> | <a href="/admin/status">Status do sistema</a> | <a href="/admin/logs">Histórico resumido</a></p><form method="post" action="/admin/logout"><button type="submit">Encerrar sessão</button></form></main></body></html>""",headers={"Cache-Control":"no-store, private","Content-Security-Policy":"default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
