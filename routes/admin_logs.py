"""Retired raw log interface. Use the sanitized Data Health Center instead."""
from fastapi import APIRouter,Depends,HTTPException
from routes.admin_auth import verify_admin_session

router=APIRouter()
@router.get("/logs/view")
@router.get("/logs/api")
@router.post("/logs/clear")
def retired(session:dict=Depends(verify_admin_session)):
    raise HTTPException(status_code=410,detail="Use o Data Health Center",headers={"Cache-Control":"no-store"})
