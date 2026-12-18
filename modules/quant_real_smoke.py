"""Bounded, opt-in production smoke test against real private market data.
No requests to market providers and no mutation of data or user portfolios.
"""
import logging
import os
from modules.quant_comparison import load

logger=logging.getLogger(__name__)

def run_enabled(engine,shutdown=None):
    if os.getenv("SCOPE3_QUANT_REAL_SMOKE","").lower()!="true":
        return
    for kind,months,mode in (("stocks",3,"d1"),("fiis",3,"d1_pit"),("etfs",3,"d1"),
                             ("etfs",36,"d1"),("stocks",12,"d1_pit")):
        if shutdown is not None and shutdown.is_set():return
        try:
            x=load(engine,kind,months,10,execution_mode=mode)
            rows=x.get("rows",[])
            complete=[r for r in rows if r.get("metrics") is not None]
            fiscal=[r for r in complete if r.get("tax_scenarios",{}).get("taxable",{}).get("metrics") is not None]
            first=fiscal[0] if fiscal else None
            logger.info("QUANT_REAL_SMOKE kind=%s months=%d mode=%s status=%s complete=%d fiscal=%d example=%s gross=%s pre_ir=%s simulated_ir=%s",
                        kind,months,mode,x.get("status"),len(complete),len(fiscal),first["model"] if first else None,
                        (first.get("gross") or {}).get("return_pct") if first else None,
                        first["metrics"]["return_pct"] if first else None,
                        first["tax_scenarios"]["taxable"]["metrics"]["return_pct"] if first else None)
        except Exception as exc:
            logger.warning("QUANT_REAL_SMOKE kind=%s months=%d mode=%s blocked=%s",kind,months,mode,type(exc).__name__)
