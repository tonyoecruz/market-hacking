"""Read-only readiness report; no historical performance publication."""
import json
import logging
import re
from math import isfinite
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import text
from routes.auth import get_current_user_from_cookie
from database.db_manager import DatabaseManager
logger=logging.getLogger(__name__)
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
        # Bolsai historical price coverage: a complete 12-month test needs
        # 13 closed monthly observations; momentum needs another 12 months.
        try:
            with db.engine.connect() as conn:
                coverage=conn.execute(text("""WITH universe AS (
                    SELECT ticker FROM public.stocks WHERE :kind='stocks' AND market='BR'
                    UNION ALL SELECT ticker FROM public.fiis WHERE :kind='fiis' AND market='BR'
                    UNION ALL SELECT ticker FROM public.etfs WHERE :kind='etfs' AND market='BR'
                ), boundaries AS (
                    SELECT date_trunc('month',now() AT TIME ZONE 'America/Sao_Paulo')::date AS end_month
                ), counts AS (
                    SELECT e.ticker,
                       count(DISTINCT left(m->>'date',7)) FILTER(WHERE (m->>'date')::date >= b.end_month-interval '13 months' AND (m->>'date')::date < b.end_month) AS months13,
                       count(DISTINCT left(m->>'date',7)) FILTER(WHERE (m->>'date')::date >= b.end_month-interval '25 months' AND (m->>'date')::date < b.end_month) AS months25
                    FROM scope3_market_internal.bolsai_pro_evidence e
                    JOIN (SELECT DISTINCT ticker FROM universe) u USING(ticker)
                    CROSS JOIN boundaries b
                    CROSS JOIN LATERAL jsonb_array_elements(e.payload->'monthly') m
                    WHERE e.dataset='MONTHLY_PRICE'
                    GROUP BY e.ticker
                )
                SELECT (SELECT count(DISTINCT ticker) FROM universe) AS universe,
                    count(*) AS imported,
                    count(*) FILTER(WHERE months13=13) AS complete_12m,
                    count(*) FILTER(WHERE months25=25) AS complete_24m
                FROM counts"""),{"kind":kind}).mappings().one()
                result["bolsai_coverage"]={k:int(v) for k,v in coverage.items()}
                result["bolsai_coverage"]["basis"]="PROVIDER_ADJUSTED_NOT_INDEPENDENTLY_VERIFIED"
                result["bolsai_coverage"]["latest_cdi"]=str(conn.execute(text("SELECT max(observation_date) FROM scope3_market_internal.financial_reference_rates WHERE series='SGS12'")).scalar())
                cycle=conn.execute(text("""SELECT status,attempted,updated,coverage FROM scope3_market_internal.bolsai_cycles WHERE mode='STRATEGY_HISTORY' ORDER BY started_at DESC LIMIT 1""")).mappings().first()
                result["bolsai_history_cycle"]=dict(cycle) if cycle else None
        except Exception:
            result['bolsai_coverage']=None
            result['bolsai_history_cycle']=None
        result["missing"]=[
            "Reconstrução de rankings sem dados futuros, com identidade histórica e divulgação comprovada",
            "Validação dos fatores de retorno ajustado, datas de execução e eventos societários",
            "Execução comparável dos modelos com benchmark e universo elegível"
        ]
        # Persisted research batches are optional until migration and import succeed.
        # Never infer market-return readiness from accounting history or CDI.
        try:
            with db.engine.connect() as conn:
                batches=conn.execute(text("""SELECT b.kind,b.batch_id,b.row_count,b.completed_at,
                      count(r.entity) AS actual_rows,count(DISTINCT r.cutoff) AS periods,
                      min(r.cutoff) AS first_date,max(r.cutoff) AS last_date,
                      count(*) FILTER(WHERE r.payload->>'book_value_status'='VALID') AS validated_book_values
                    FROM scope3_market_internal.history_research_batches b
                    JOIN scope3_market_internal.history_research_rows r USING(batch_id)
                    WHERE b.kind IN (:kind,'cdi') AND NOT b.publication_allowed
                    GROUP BY b.kind,b.batch_id,b.row_count,b.completed_at ORDER BY b.completed_at DESC"""),{"kind":kind}).mappings().all()
                result["persisted_history"]=[{k:(v.isoformat() if hasattr(v,"isoformat") else v) for k,v in row.items()}
                     for row in batches if row["row_count"]==row["actual_rows"]]
        except Exception:
            result["persisted_history"]=[]
        if kind=="etfs":
            try:
                with db.engine.connect() as conn:
                    row=conn.execute(text("""SELECT count(*) AS records,
                       count(DISTINCT reference_date) AS periods,count(DISTINCT entity) AS entities,
                       min(reference_date) AS first_date,max(reference_date) AS last_date
                       FROM scope3_market_internal.history_etf_observations WHERE NOT publication_allowed""")).mappings().one()
                result["etf_retrospective"]={k:(v.isoformat() if hasattr(v,"isoformat") else v) for k,v in row.items()}
            except Exception:
                result["etf_retrospective"]=None
        # Dated, immutable research evidence, not production-persisted rows.
        evidence_path=Path(__file__).resolve().parents[1]/"docs/evidence/cvm_history_20261214.json"
        try:
            evidence=json.loads(evidence_path.read_text(encoding="utf-8"))
            key={"stocks":"stock_snapshots","fiis":"fii_snapshots"}.get(kind)
            if key and evidence.get("status")=="RESEARCH_ONLY":
                result["research_evidence"]={"run_id":evidence["run_id"],"snapshots":evidence[key],
                  "production_persisted":False,"source":"CVM","status":"RESEARCH_ONLY"}
        except (OSError,ValueError,KeyError,TypeError):
            pass
        return JSONResponse(result,headers={"Cache-Control":"no-store, private"})
    except Exception:
        raise HTTPException(503,"Auditoria histórica indisponível") from None

@router.get("/exploratory/fiis",include_in_schema=False)
def exploratory_fiis(user=Depends(get_current_user_from_cookie)):
    from modules.bolsai_daily import owner
    from modules.fii_research_comparison import load
    if not owner(user):
        raise HTTPException(403,"Pesquisa privada")
    try:
        return JSONResponse(load(db.engine),headers={"Cache-Control":"no-store, private"})
    except Exception:
        raise HTTPException(503,"Comparação experimental indisponível") from None

@router.get("/exploratory/stocks",include_in_schema=False)
def exploratory_stocks(user=Depends(get_current_user_from_cookie)):
    from modules.bolsai_daily import owner
    from modules.stock_research_comparison import load
    if not owner(user):
        raise HTTPException(403,"Pesquisa privada")
    try:
        return JSONResponse(load(db.engine),headers={"Cache-Control":"no-store, private"})
    except Exception:
        raise HTTPException(503,"Comparação experimental indisponível") from None

@router.get("/exploratory/etfs",include_in_schema=False)
def exploratory_etfs(user=Depends(get_current_user_from_cookie)):
    from modules.bolsai_daily import owner
    from modules.etf_research_comparison import load
    if not owner(user):
        raise HTTPException(403,"Pesquisa privada")
    try:
        return JSONResponse(load(db.engine),headers={"Cache-Control":"no-store, private"})
    except Exception:
        raise HTTPException(503,"Comparação experimental indisponível") from None

@router.get("/results/{kind}",include_in_schema=False)
def comparison_results(kind:str,user=Depends(get_current_user_from_cookie)):
    from modules.bolsai_daily import owner
    if not owner(user):
        raise HTTPException(403,"Comparação experimental privada")
    if kind not in ("stocks","fiis","etfs"):
        raise HTTPException(404,"Categoria desconhecida")
    try:
        with db.engine.connect() as c:
            row=c.execute(text("""SELECT payload,computed_at,source_digest
                FROM scope3_market_internal.strategy_comparison_snapshots
                WHERE kind=:kind ORDER BY period_end DESC LIMIT 1"""),{"kind":kind}).mappings().first()
        if not row:
            raise HTTPException(404,"Sem simulação disponível")
        payload=dict(row["payload"])
        if payload.get("status")!="EXPLORATORY_ONLY" or payload.get("publication_allowed") is not False:
            raise ValueError("invalid research snapshot")
        payload["computed_at"]=row["computed_at"].isoformat()
        payload["source_digest"]=row["source_digest"]
        return JSONResponse(payload,headers={"Cache-Control":"no-store, private"})
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503,"Comparação temporariamente indisponível") from None

@router.get("/quant/{kind}",include_in_schema=False)
def quantitative_comparison(kind:str,months:int=12,spread_bps:int=10,execution_mode:str="proxy",user=Depends(get_current_user_from_cookie),stock_exemption:bool=False,initial_brl:float=100000.,weighting:str="linear",sector_cap:int=0,rebalance_mode:str="monthly"):
    from modules.bolsai_daily import owner
    from modules.quant_comparison import load,MODELS
    if not owner(user):
        raise HTTPException(403,"Comparação privada")
    if kind not in MODELS or months not in (3,12,36,60) or spread_bps not in (5,10,15) or execution_mode not in ("proxy","d1"):
        raise HTTPException(400,"Janela ou custo inválido")
    if not isfinite(initial_brl) or initial_brl<=0:
        raise HTTPException(400,"Capital inicial deve ser positivo e finito")
    if weighting not in ("linear","equal") or not 0<=sector_cap<=10 or (sector_cap and kind!="stocks") or rebalance_mode not in ("monthly","buy_and_hold") or (rebalance_mode!="monthly" and kind not in ("fiis","etfs")):
        raise HTTPException(400,"Controle de risco inválido")
    try:
        risk={}
        if weighting!="linear":risk["weighting"]=weighting
        if sector_cap:risk["sector_cap"]=sector_cap
        if rebalance_mode!="monthly":risk["rebalance_mode"]=rebalance_mode
        return JSONResponse(load(db.engine,kind,months,spread_bps,execution_mode=execution_mode,stock_exemption=stock_exemption,initial_brl=initial_brl,**risk),headers={"Cache-Control":"no-store, private"})
    except Exception as exc:
        # SQLAlchemy wraps driver errors; do not log repr/str, SQL parameters or
        # tracebacks (they can contain connection strings and credentials).
        original=getattr(exc,"orig",None) or exc
        state=getattr(original,"sqlstate",None) or getattr(original,"pgcode",None)
        if not isinstance(state,str) or not re.fullmatch(r"[A-Z0-9]{5}",state):
            state=None
        if state=="57014":
            primary=getattr(getattr(original,"diag",None),"message_primary",None)
            safe_message=("canceling statement due to statement timeout"
                if primary=="canceling statement due to statement timeout" else "query canceled (timeout or cancellation)")
        else:
            safe_message="database error" if state else "quantitative evaluation failed"
        logger.error("Quantitative comparison failed: type=%s driver_type=%s SQLSTATE=%s message=%s kind=%s months=%s execution_mode=%s spread_bps=%s weighting=%s sector_cap=%s stock_exemption=%s",
            type(exc).__name__,type(original).__name__,state or "N/A",safe_message,
            kind,months,execution_mode,spread_bps,weighting,sector_cap,stock_exemption)
        raise HTTPException(503,"Motor quantitativo indisponível ou dados inconsistentes") from None

