
"""
SCOPE3 - FastAPI Main Application
Modern financial analysis platform with modular architecture
"""
import os as _os
from dotenv import load_dotenv
load_dotenv(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), '.env'))

from fastapi import FastAPI, Request, Depends
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
import uvicorn
import logging

# Import routes
from routes import auth, dashboard, acoes, etfs, scope, fiis, arena, admin, admin_auth, renda_fixa, payment
from routes import admin_safe, data_health

# Import database and scheduler
from database.db_manager import init_database, db_manager
from scheduler import start_scheduler, stop_scheduler, get_scheduler_status, update_all_data

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Initialize FastAPI app
app = FastAPI(
    title="SCOPE3",
    description="Plataforma de Análise Financeira - Graham & Magic Formula",
    version="2.0.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc"
)

# CORS Configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:8000",
        "https://scope3.com.br",
        "https://scope3.onrender.com"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def admin_security_headers(request: Request, call_next):
    response = await call_next(request)
    if request.url.path == "/admin" or request.url.path.startswith("/admin/"):
        response.headers["Cache-Control"] = "no-store, private"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
    return response


# Static files and templates
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

# Include routers
app.include_router(auth.router, prefix="/auth", tags=["Authentication"])
app.include_router(dashboard.router, prefix="/dashboard", tags=["Dashboard"])
from routes import market_refresh, analysis_chat, strategy_lab
app.include_router(strategy_lab.router, prefix="/api/strategy-lab", tags=["Strategy Lab"])
app.include_router(analysis_chat.router, prefix="/api/analysis", tags=["Analysis Chat"])
app.include_router(market_refresh.router, prefix="/api/market", tags=["Market Refresh"])
app.include_router(acoes.router, prefix="/acoes", tags=["Ações"])
app.include_router(etfs.router, prefix="/etfs", tags=["ETFs"])
app.include_router(scope.router, prefix="/scope", tags=["Scope"])
app.include_router(fiis.router, prefix="/fiis", tags=["FIIs"])
app.include_router(arena.router, prefix="/arena", tags=["Arena"])
app.include_router(admin.router, prefix="/admin", tags=["Admin"])
app.include_router(admin_auth.router, prefix="/admin", tags=["Admin Auth"])
# Legacy admin panel and raw-log router quarantined pending output-encoding review.
app.include_router(admin_safe.router, prefix="/admin", tags=["Admin Safe"])
app.include_router(data_health.router, prefix="/admin", tags=["Data Health"])
app.include_router(renda_fixa.router, prefix="/renda-fixa", tags=["Renda Fixa"])
app.include_router(payment.router, prefix="/payment", tags=["Payment"])

# House Flipping Module
from routes import flipping
app.include_router(flipping.router, prefix="/flipping", tags=["House Flipping"])


import asyncio
from concurrent.futures import ThreadPoolExecutor

from modules.production_controls import startup_state
executor = ThreadPoolExecutor(max_workers=2)
shutdown_requested = __import__('threading').Event()


def run_background_startup():
    """Heavy synchronous startup tasks (DB and Scheduler)"""
    try:
        logger.info("📊 Initializing database in background...")
        init_database()
        logger.info("✅ Database initialized successfully")

        # Get and log database stats
        stats = db_manager.get_stats()
        logger.info(f"📈 Database Stats:")
        logger.info(f"   - Total Stocks: {stats['stocks_count']}")
        logger.info(f"   - BR Stocks: {stats['stocks_br_count']}")
        logger.info(f"   - US Stocks: {stats['stocks_us_count']}")
        logger.info(f"   - ETFs: {stats['etfs_count']}")
        logger.info(f"   - FIIs: {stats['fiis_count']}")
        logger.info(f"   - Total Updates: {stats['total_updates']}")
        logger.info(f"   - Last Update: {stats['last_update']}")

        if stats['stocks_count'] == 0:
            logger.warning("⚠️  Database is EMPTY - No market data found!")
        else:
            logger.info("✅ Database contains market data")

        db_manager.init_default_settings()
        db_manager.init_default_investors()
        db_manager.init_default_plan()
        logger.info("✅ Default settings and investor personas initialized")
        if shutdown_requested.is_set(): return
        startup_state.set_ready(True)

    except Exception as e:
        startup_state.set_ready(False)
        logger.error("Database initialization failed: %s",type(e).__name__)
        return

    # Start background scheduler
    try:
        logger.info("⏰ Starting background scheduler...")
        if not shutdown_requested.is_set(): start_scheduler()
        logger.info("✅ Background scheduler started successfully")
    except Exception as e:
        logger.error("Scheduler startup failed: %s",type(e).__name__)

    logger.info("="*80)
    logger.info("✅ SCOPE3 BACKGROUND TASKS READY")
    if not shutdown_requested.is_set():
        try:
            from modules.bolsai_daily import validate_once, bootstrap_pro_once, validate_wallets_once, strategy_history_once, enrich_strategy_once, execution_evidence_once
            validate_once(db_manager.engine)
            bootstrap_pro_once(db_manager.engine)
            validate_wallets_once(db_manager.engine)
            strategy_history_once(db_manager.engine)
            enrich_strategy_once(db_manager.engine)
            execution_evidence_once(db_manager.engine)
        except Exception as exc:
            logger.warning("Bolsai one-time validation unavailable: %s",type(exc).__name__)

    if not shutdown_requested.is_set():
        try:
            from modules.quant_real_smoke import run_enabled as quant_real_smoke
            quant_real_smoke(db_manager.engine,shutdown_requested)
        except Exception as exc:
            logger.warning("QUANT_REAL_SMOKE startup blocked: %s",type(exc).__name__)

    if _os.getenv("SCOPE3_HISTORY_IMPORT_ENABLED","").strip().lower()=="true" and not shutdown_requested.is_set():
        try:
            from modules.historical_import import run_enabled
            run_enabled(db_manager.engine,enabled=True,shutdown=shutdown_requested)
        except Exception as exc:
            logger.warning("Historical import blocked: %s",type(exc).__name__)
    logger.info("="*80)


@app.on_event("startup")
async def startup_event():
    """Fast API startup event"""
    logger.info("="*80)
    logger.info("🚀 SCOPE3 API IS STARTING (Port Binding)...")
    logger.info("="*80)

    # Run heavy initialization in a background thread
    # to prevent blocking Uvicorn's port binding
    loop = asyncio.get_event_loop()
    loop.run_in_executor(executor, run_background_startup)


@app.on_event("shutdown")
async def shutdown_event():
    """Stop scheduler on app shutdown"""
    logger.info("⏹️  Shutting down SCOPE3 application...")
    shutdown_requested.set()
    startup_state.set_ready(False)
    stop_scheduler()
    executor.shutdown(wait=False, cancel_futures=True)


@app.get("/", response_class=HTMLResponse)
async def root(request: Request):
    """
    Root endpoint - redirects to login or dashboard
    """

    # FIX: Compatibility with current Starlette TemplateResponse
    return templates.TemplateResponse(
        request=request,
        name="auth/login.html",
        context={}
    )


@app.get("/health")
async def health_check():
    """Health check endpoint for monitoring"""
    return {
        "status": "healthy",
        "version": "2.0.0",
        "service": "SCOPE3"
    }


@app.get("/ready", include_in_schema=False)
async def readiness_check():
    """Startup readiness, not a live DB or vendor probe."""
    ready = startup_state.ready() and not shutdown_requested.is_set()
    return JSONResponse({"status":"ready" if ready else "not_ready"},status_code=200 if ready else 503,headers={"Cache-Control":"no-store"})


@app.get("/api/info")
async def api_info():
    """API information endpoint"""
    return {
        "name": "SCOPE3 API",
        "version": "2.0.0",
        "description": "Financial Analysis Platform",
        "endpoints": {
            "auth": "/auth",
            "dashboard": "/dashboard",
            "acoes": "/acoes",
            "etfs": "/etfs",
            "elite_mix": "/elite-mix",
            "fiis": "/fiis",
            "arena": "/arena"
        }
    }


# ==================== UPGRADE/PLANS PAGE ====================
from routes.auth import get_optional_user


@app.get("/upgrade", response_class=HTMLResponse)
async def upgrade_page(request: Request, user: dict = Depends(get_optional_user)):

    # FIX: Compatibility with current Starlette TemplateResponse
    return templates.TemplateResponse(
        request=request,
        name="pages/upgrade.html",
        context={"user": user}
    )


# ==================== GLOBAL TTS ENDPOINT ====================
from fastapi.responses import FileResponse
import data_utils as _du


@app.post("/api/tts")
async def text_to_speech(request: Request):
    """Generate TTS audio from text"""
    try:
        body = await request.json()
        text = body.get("text", "")
        key = body.get("key", "general")
        investor_name = body.get("investor", "")

        if not text or len(text) < 5:
            return {"status": "error", "message": "Texto muito curto"}

        # Truncate very long text
        if len(text) > 5000:
            text = text[:5000] + "..."

        # Determine voice from investor persona
        voice_override = None
        if investor_name:
            inv = db_manager.get_investor_by_name(investor_name)
            if inv and inv.get('voice_id'):
                voice_override = inv['voice_id']

        filepath = _du.generate_audio(
            text,
            key_suffix=key,
            voice_override=voice_override
        )

        if filepath and not str(filepath).startswith("ERROR") and os.path.exists(filepath):
            return FileResponse(filepath, media_type="audio/mpeg")
        else:
            return {"status": "error", "message": "Falha ao gerar áudio"}

    except Exception as e:
        logger.error(f"TTS error: {e}", exc_info=True)
        return {"status": "error", "message": str(e)}


# ==================== INVESTOR PERSONA API ====================
@app.get("/api/investors")
async def get_investors():
    """Get all available investor personas"""
    try:
        investors = db_manager.get_investors()
        return {"status": "success", "investors": investors}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.get("/api/plans")
async def get_plans_public():
    """Get all active subscription plans"""
    try:
        plans = db_manager.get_active_plans()
        return {"status": "success", "plans": plans}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.post("/api/validate-promo")
async def validate_promo(request: Request):
    """Validate a promo code"""
    try:
        data = await request.json()
        code = data.get("code", "")
        promo = db_manager.validate_promo_code(code)

        if promo:
            return {"status": "success", "promo": promo}

        return {"status": "error", "message": "Codigo invalido ou expirado"}

    except Exception as e:
        return {"status": "error", "message": str(e)}


import os

if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
        log_level="info"
    )
