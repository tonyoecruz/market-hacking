"""
Admin Routes - Monitoring and status endpoints
"""
from fastapi import APIRouter, HTTPException, Depends
from fastapi.responses import JSONResponse
from database.db_manager import DatabaseManager
from scheduler.scheduler import get_scheduler_status
from routes.admin_auth import verify_admin_session
from fastapi import Query

router = APIRouter()
db = DatabaseManager()

@router.get("/status")
async def get_system_status(user: dict = Depends(verify_admin_session)):
    """Status do sistema e estatísticas do banco"""
    try:
        db_stats = db.get_stats()
        scheduler_status = get_scheduler_status()
        
        return JSONResponse({
            'status': 'healthy',
            'database': db_stats,
            'scheduler': scheduler_status
        }, headers={'Cache-Control':'no-store'})
    except Exception as e:
        raise HTTPException(status_code=500, detail='Consulta administrativa indisponível')

@router.get("/logs")
async def get_update_logs(limit: int = Query(20, ge=1, le=50), user: dict = Depends(verify_admin_session)):
    """Logs das últimas atualizações automáticas"""
    try:
        logs = [{k: row.get(k) for k in ('asset_type','market','status','records_updated','started_at','completed_at','duration_seconds')} for row in db.get_update_logs(limit=limit)]
        return JSONResponse({'status': 'success', 'logs': logs}, headers={'Cache-Control':'no-store'})
    except Exception as e:
        raise HTTPException(status_code=500, detail='Consulta administrativa indisponível')