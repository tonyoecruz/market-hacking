"""Private adapter for existing CVM refresh functions; no public settings access."""
from datetime import date
from sqlalchemy import text
from .cvm_runtime_db import create_cvm_engine

KEYS={
 "cvm_fii_internal_last_reserved_utc":("fii","attempt"),
 "cvm_stock_internal_last_success_utc":("stock","success"),
 "cvm_stock_internal_last_attempt_utc":("stock","attempt"),
 "cvm_monthly_yield_last_success_utc":("yield","success"),
 "cvm_monthly_yield_last_attempt_utc":("yield","attempt"),
}

class CVMCheckpointConflict(RuntimeError): pass

class CVMCollectorDB:
    def __init__(self,engine):
        self.engine=engine
    def get_setting(self,key):
        collector,event=KEYS[key]
        with self.engine.connect() as conn:
            value=conn.execute(text("SELECT max(day) FROM scope3_market_internal.cvm_checkpoints WHERE collector=:c AND event=:e"),{"c":collector,"e":event}).scalar_one()
        return value.isoformat() if value else None
    def set_setting(self,key,value,description=None):
        collector,event=KEYS[key]
        day=date.fromisoformat(value)
        with self.engine.begin() as conn:
            if event=="success" and not conn.execute(text("SELECT EXISTS(SELECT 1 FROM scope3_market_internal.cvm_checkpoints WHERE collector=:c AND event='attempt' AND day=:d)"),{"c":collector,"d":day}).scalar_one():
                raise CVMCheckpointConflict("Missing attempt")
            inserted=conn.execute(text("INSERT INTO scope3_market_internal.cvm_checkpoints(collector,event,day) VALUES (:c,:e,:d) ON CONFLICT DO NOTHING RETURNING day"),{"c":collector,"e":event,"d":day}).scalar_one_or_none()
            if inserted is None and event=="attempt":
                raise CVMCheckpointConflict("Daily attempt already reserved")

def run_isolated(enabled, callback):
    if not enabled:return "SKIPPED: CVM collector disabled"
    engine=create_cvm_engine("writer")
    try:
        return callback(CVMCollectorDB(engine))
    except CVMCheckpointConflict:
        return "SKIPPED: concurrent or invalid CVM checkpoint"
    finally:
        engine.dispose()
