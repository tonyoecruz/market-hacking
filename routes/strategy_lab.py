"""Read-only readiness report; no historical performance publication."""
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import text
from routes.auth import get_current_user_from_cookie
from database.db_manager import DatabaseManager
router=APIRouter()
db=DatabaseManager()

@router.get("/readiness/{kind}",include_in_schema=False)
def readiness(kind:str,user=Depends(get_current_user_from_cookie)):
    if kind not in ("stocks","fiis","etfs"): raise HTTPException(404,"Unknown category")
    try:
        with db.engine.connect() as c:
            quotes=c.execute(text("""SELECT count(*) AS records,count(DISTINCT trading_date) AS days,
              min(trading_date) AS first_date,max(trading_date) AS last_date
              FROM scope3_market_internal.b3_daily_quotes""")).mappings().one()
            fundamentals=c.execute(text("""SELECT count(*) AS records,count(DISTINCT fundamentals_as_of) AS dates
              FROM scope3_market_internal.cvm_fundamentals WHERE asset_type=:kind"""),{"kind":kind}).mappings().one()
        result={"status":"BLOCKED","kind":kind,"market":"BR","months_required":12,
            "b3_quotes":{"records":int(quotes["records"]),"days":int(quotes["days"]),
            "first_date":str(quotes["first_date"]) if quotes["first_date"] else None,
            "last_date":str(quotes["last_date"]) if quotes["last_date"] else None},
            "cvm_fundamentals":{"records":int(fundamentals["records"]),"dates":int(fundamentals["dates"])},
            "missing":["Snapshots com data de divulgação e universo histórico","Retorno total mensal e eventos societários verificados","Benchmark de retorno total e cobertura por ativo","Homologação do conjunto de dados e versões das estratégias"],
            "results":[]}
        return JSONResponse(result,headers={"Cache-Control":"no-store, private"})
    except Exception:
        raise HTTPException(503,"Auditoria histórica indisponível") from None
