"""One budget-controlled private refresh after a successful login."""
import logging
import os
from modules.production_controls import flag, collectors_enabled

logger = logging.getLogger(__name__)

def refresh_after_login():
    """Run after the redirect is sent; market errors cannot break login."""
    try:
        if os.getenv("BOLSAI_API_KEY", "").strip():
            return  # Dashboard owns the daily refresh.
        if not collectors_enabled() or not flag("BRAPI_MARKET_ENGINE_ENABLED") or not flag("BRAPI_ON_DEMAND_ONLY", True):
            return
        from database.db_manager import DatabaseManager
        from modules.brapi_market_data import refresh
        result = refresh(DatabaseManager().engine, enabled=True,
                         token=os.getenv("BRAPI_TOKEN", "").strip())
        logger.info("Login market refresh: %s", result.get("status", "UNKNOWN"))
    except Exception as exc:
        logger.warning("Login market refresh unavailable: %s", type(exc).__name__)
