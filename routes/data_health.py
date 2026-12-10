"""Protected, server-rendered health center. No public health-data endpoint."""
from fastapi import APIRouter,Request,Depends
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from routes.admin_auth import verify_admin_session
from modules.data_health_center import snapshot
import logging

router=APIRouter()
templates=Jinja2Templates(directory="templates")
logger=logging.getLogger(__name__)
HEADERS={"Cache-Control":"no-store, private","Pragma":"no-cache",
         "X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY",
         "Referrer-Policy":"no-referrer",
         "Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"}
LABELS={
"cvm":"CVM — base existente","accounting":"Conciliação de lucros CVM","valuation":"Restrições de valuation",
"coverage":"Cobertura de valuation preliminar","returns":"Retornos e arrendamentos","growth":"CAGR — cobertura",
"magic":"Magic Formula — cobertura","b3":"B3 — base existente","brapi_pilot":"BRAPI — piloto existente",
"cvm_stock_refresh":"CVM — nova coleta de ações","cvm_fii_refresh":"CVM — nova coleta de FIIs","b3_history":"B3 — histórico",
"liquidity":"Liquidez de 21 pregões","dividend":"Proventos — DY TTM","fii_monthly":"CVM — DY mensal declarado",
"sec":"SEC — fundamentos","us_prices":"EUA — preços e proventos","brapi_cache":"BRAPI — cache",
"brapi_budget":"BRAPI — orçamento local de chamadas","brapi_state":"BRAPI — estado operacional",
"legacy_coverage":"Ações — cobertura legada","legacy_fii_coverage":"FIIs — cobertura legada",
"legacy_etf_coverage":"ETFs — cobertura legada","blocked_sample":"Ativos bloqueados — amostra de 50",
"legacy_history":"Histórico legado — últimos 50 registros","legacy_failures":"Falhas legadas — agregadas",
"cycles":"Novos ciclos — últimos 50","legacy_latest":"Último resultado por coletor legado","cycle_latest":"Último resultado por novo coletor"}
def get_health():
    from database.db_manager import db_manager
    return snapshot(db_manager.engine)

@router.get("/data-health",response_class=HTMLResponse,include_in_schema=False)
def data_health(request:Request,session:dict=Depends(verify_admin_session)):
    try:
        data=get_health()
    except Exception:
        logger.warning("Data Health Center unavailable")
        return templates.TemplateResponse(request=request,name="admin/data_health.html",
             context={"data":None,"labels":LABELS},status_code=503,headers=HEADERS)
    return templates.TemplateResponse(request=request,name="admin/data_health.html",
             context={"data":data,"labels":LABELS},headers=HEADERS)
