"""On-demand BRAPI refresh. Never return private market data to the caller."""
import os
import logging
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from modules import bolsai_daily
from routes.auth import get_current_user_from_cookie
from database.db_manager import DatabaseManager
from modules.production_controls import flag,collectors_enabled
from modules.brapi_market_data import refresh, refresh_coverage

router=APIRouter()
logger=logging.getLogger(__name__)
db=DatabaseManager()
ORIGINS={"https://scope3-app.onrender.com","https://scope3.com.br","https://www.scope3.com.br"}
ASSET_TYPES={"stocks","fiis","etfs"}

@router.post("/refresh/{asset_type}",include_in_schema=False)
def request_market_refresh(asset_type:str,request:Request,user=Depends(get_current_user_from_cookie)):
    if request.headers.get("origin") not in ORIGINS:
        raise HTTPException(403,"Origin not allowed")
    if bolsai_daily.enabled():
        return {"status":"CENTRALIZED_IN_DASHBOARD"}
    if asset_type not in ASSET_TYPES:
        raise HTTPException(404,"Unknown asset category")
    if not collectors_enabled() or not flag("BRAPI_MARKET_ENGINE_ENABLED") or not flag("BRAPI_ON_DEMAND_ONLY",True):
        return {"status":"DISABLED"}
    try:
        result=refresh(db.engine,enabled=True,token=os.getenv("BRAPI_TOKEN","").strip(),asset_type=asset_type)
        response = {"status":result["status"],"publication_allowed":False}
        try:
            response["coverage"] = refresh_coverage(db.engine, asset_type)
        except Exception as exc:
            logger.warning("Market coverage unavailable: %s",type(exc).__name__)
        return response
    except Exception as exc:
        logger.warning("On-demand market refresh failed: %s",type(exc).__name__)
        raise HTTPException(503,"Market refresh temporarily unavailable") from None

@router.post("/daily-refresh",include_in_schema=False)
def daily_refresh(request:Request, background:BackgroundTasks, manual:bool=False,
                  user=Depends(get_current_user_from_cookie)):
    if request.headers.get("origin") not in ORIGINS:
        raise HTTPException(403,"Origin not allowed")
    if not bolsai_daily.owner(user):
        return {"status":"DISABLED"}
    try:
        result=bolsai_daily.reserve(db.engine,user["id"],manual=manual)
        if result["status"]=="ACCEPTED":
            background.add_task(bolsai_daily.run,db.engine,result)
        return {k:v for k,v in result.items() if k not in ("candidates","quota_day")}
    except Exception:
        logger.warning("Bolsai reservation failed",exc_info=False)
        raise HTTPException(503,"Market refresh temporarily unavailable") from None

@router.get("/daily-refresh/{cycle_id}",include_in_schema=False)
def daily_refresh_status(cycle_id:str,user=Depends(get_current_user_from_cookie)):
    if not bolsai_daily.owner(user):
        raise HTTPException(403,"Not permitted")
    try:
        return bolsai_daily.status(db.engine,cycle_id)
    except ValueError:
        raise HTTPException(404,"Unknown cycle") from None
