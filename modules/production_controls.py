"""Production controls: no supplier requests from health checks."""
import os
import threading

LEGACY_JOBS=frozenset(("stocks_br","stocks_us","fiis","etfs_br","etfs_us"))
def flag(name,default=False):
    return os.getenv(name,"true" if default else "false").strip().lower()=="true"

def collectors_enabled():
    # Fail closed: explicit enable is required even if the DB setting is true.
    return flag("SCOPE3_COLLECTORS_ENABLED") and flag("AUTO_UPDATE_ENABLED",True)

def legacy_allowed(name):
    allowed={s.strip() for s in os.getenv("SCOPE3_LEGACY_COLLECTORS","").split(",") if s.strip()}
    # Unknown configuration blocks legacy collectors rather than silently enabling a subset.
    return collectors_enabled() and allowed<=LEGACY_JOBS and name in allowed

class StartupState:
    def __init__(self):
        self._lock=threading.Lock()
        self._ready=False
    def set_ready(self,value):
        with self._lock: self._ready=bool(value)
    def ready(self):
        with self._lock: return self._ready

startup_state=StartupState()
