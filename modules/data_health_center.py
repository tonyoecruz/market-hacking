"""Read-only administrative health metrics, missing tables explicitly distinguished."""
from datetime import datetime,timezone
import logging
import uuid
import json
import re
from sqlalchemy import text

logger=logging.getLogger(__name__)
JOBS=("brapi_market_internal","brapi_pilot","cvm_fii_internal","cvm_stock_internal",
      "b3_internal","dividend_internal","cvm_fii_yield_history","us_sec_internal",
      "us_market_internal","stocks_br","stocks_us","fiis","etfs_br","etfs_us")
FLAGS={"SCOPE3_COLLECTORS_ENABLED":"Chave geral de mercado","AUTO_UPDATE_ENABLED":"Agendador (env)","SCOPE3_INITIAL_UPDATE_ENABLED":"Coleta imediata","SCOPE3_BRAPI_PILOT_ENABLED":"BRAPI piloto","DATA_HEALTH_HISTORY_ENABLED":"Histórico de ciclos","BRAPI_MARKET_ENGINE_ENABLED":"BRAPI mercado","CVM_FII_INTERNAL_ENABLED":"CVM FIIs",
       "CVM_STOCK_INTERNAL_ENABLED":"CVM ações","B3_FILE_INTAKE_ENABLED":"B3",
       "DIVIDEND_FILE_INTAKE_ENABLED":"Proventos","CVM_FII_YIELD_HISTORY_ENABLED":"CVM DY mensal",
       "US_SEC_ENABLED":"SEC","US_MARKET_INTAKE_ENABLED":"EUA preços"}

def outcome(value):
    raw=value.get("status","") if isinstance(value,dict) else value
    if not isinstance(raw,str): return "UNKNOWN"
    prefix=raw.split(":",1)[0].split(" ",1)[0].upper()
    if prefix in ("SUCCESS","PARTIAL","ERROR","SKIPPED","SKIPPED_BUDGET_OR_CACHE","DISABLED","UNAVAILABLE","STALE_OR_CONFLICT","NETWORK","INVALID_RESPONSE","OVERSIZE"): return prefix
    if re.fullmatch(r"HTTP_[1-5][0-9]{2}",prefix): return prefix
    return "UNKNOWN"

def start_cycle(engine):
    ident=str(uuid.uuid4())
    with engine.begin() as c:
        c.execute(text("INSERT INTO scope3_market_internal.data_health_cycles(cycle_id,status) VALUES(CAST(:id AS uuid),'RUNNING')"),{"id":ident})
    return ident

def finish_cycle(engine,ident,results=None):
    clean={k:outcome(v) for k,v in (results or {}).items() if k in JOBS}
    values=list(clean.values())
    errors=[v for v in values if v not in ("SUCCESS","SKIPPED","SKIPPED_BUDGET_OR_CACHE","DISABLED")]
    status=("ERROR" if results is None else "PARTIAL" if errors and "SUCCESS" in values else "ERROR" if errors else "SUCCESS" if "SUCCESS" in values else "UNKNOWN")
    with engine.begin() as c:
        c.execute(text("""UPDATE scope3_market_internal.data_health_cycles
          SET completed_at=now(),status=:s,outcomes=CAST(:o AS jsonb)
          WHERE cycle_id=CAST(:id AS uuid) AND status='RUNNING'"""),{"id":ident,"s":status,"o":json.dumps(clean)})

# Static SQL only. Each group is isolated so not-yet-deployed tables do not
# make the entire dashboard unavailable. No raw errors, credentials or user data.
QUERIES={
"cvm":"""SELECT asset_type,count(*) total,min(fundamentals_as_of) oldest_reference,max(fundamentals_as_of) latest_reference,
 max(fetched_at) latest_fetch,count(*) FILTER(WHERE fundamentals_as_of<CURRENT_DATE-CASE WHEN asset_type='fiis' THEN 75 ELSE 150 END) age_review
 FROM scope3_market_internal.cvm_fundamentals GROUP BY asset_type ORDER BY asset_type""",
"accounting":"""SELECT payload->'fundamentals'->>'net_income_status' status,count(*) total
 FROM scope3_market_internal.cvm_fundamentals WHERE asset_type='stocks' GROUP BY 1 ORDER BY 2 DESC""",
"valuation":"""SELECT valuation_status status,count(*) total FROM scope3_market_internal.stock_valuation_analytics GROUP BY 1 ORDER BY 2 DESC""",
"coverage":"""SELECT count(*) total,count(pl_preliminar) pl,count(pvp_preliminar) pvp,
 count(graham_preliminar) graham,count(*) FILTER(WHERE publication_allowed) publishable
 FROM scope3_market_internal.stock_valuation_analytics""",
"returns":"""SELECT count(*) total,count(roe_average_2points) roe,count(roa_average_2points) roa,
 count(roic_34pct_scenario) roic,count(*) FILTER(WHERE roic_34pct_scenario IS NOT NULL AND possible_lease_outside_financing) lease_review
 FROM scope3_market_internal.company_roic_analytics""",
"growth":"""SELECT count(*) total,count(payload#>>'{cagr,annual_profit}') annual_profit,
 count(payload#>>'{cagr,ttm_profit}') ttm_profit,count(payload#>>'{cagr,annual_revenue}') annual_revenue,
 count(payload#>>'{cagr,ttm_revenue}') ttm_revenue FROM scope3_market_internal.cvm_growth_history""",
"magic":"""SELECT count(*) total,count(ev_ebit_preliminar) ev_ebit,
 count(roic_34pct_scenario) roic FROM scope3_market_internal.magic_formula_analytics""",
"b3":"""SELECT count(*) total,count(DISTINCT trading_date) sessions,max(trading_date) latest_reference,
 max(imported_at) latest_fetch FROM scope3_market_internal.b3_daily_quotes""",
"brapi_pilot":"""SELECT count(*) total,max(price_as_of) latest_reference,max(price_fetched_at) latest_fetch
 FROM scope3_market_internal.brapi_quotes""",
"cvm_stock_refresh":"""SELECT count(*) total,max(reference_date) latest_reference,max(fetched_at) latest_fetch FROM scope3_market_internal.cvm_stock_latest""",
"cvm_fii_refresh":"""SELECT count(*) total,max(reference_date) latest_reference,max(fetched_at) latest_fetch FROM scope3_market_internal.cvm_fii_latest""",
"b3_history":"""SELECT count(*) total,max(trading_date) latest_reference,max(imported_at) latest_fetch FROM scope3_market_internal.b3_history_sessions""",
"liquidity":"""SELECT count(*) total,count(average_daily_volume_brl) available,max(as_of) latest_reference FROM scope3_market_internal.b3_liquidity_21""",
"dividend":"""SELECT count(*) total,count(dy_ttm) available,max(as_of) latest_reference FROM scope3_market_internal.dividend_history_snapshots""",
"fii_monthly":"""SELECT count(*) total,count(reported_monthly_yield_raw) available,max(reference_date) latest_reference FROM scope3_market_internal.cvm_fii_monthly_yield_history""",
"sec":"""SELECT count(*) total,max(reference_date) latest_reference,max(knowledge_date) knowledge_date FROM scope3_market_internal.us_sec_fundamentals""",
"us_prices":"""SELECT count(*) total,count(dy_ttm) available,max(session_date) latest_reference FROM scope3_market_internal.us_authorized_market_history""",
"brapi_cache":"""SELECT count(*) total,count(quote_as_of) timestamped,max(quote_as_of) latest_reference,
 max(fetched_at) latest_fetch FROM scope3_market_internal.brapi_market_cache""",
"brapi_budget":"""SELECT count(*) FILTER(WHERE attempted_at>now()-interval '24 hours') attempts_24h,
 count(*) attempts_31d,count(*) FILTER(WHERE outcome LIKE 'HTTP_%' OR outcome IN ('NETWORK','INVALID_RESPONSE')) failures_31d
 FROM scope3_market_internal.brapi_request_ledger WHERE attempted_at>now()-interval '31 days'""",
"brapi_state":"""SELECT last_status,CASE WHEN isfinite(paused_until) THEN paused_until END paused_until,last_list_success,list_count
 FROM scope3_market_internal.brapi_refresh_state WHERE singleton""",
"legacy_coverage":"""SELECT market,count(*) total,count(price_as_of) timestamped,count(*) FILTER(WHERE price_as_of IS NULL) unknown_quote_time,
 count(*) FILTER(WHERE price_as_of<now()-interval '5 days') quote_age_review,count(cagr_lucros) cagr,
 count(*) FILTER(WHERE ev_ebit=0) zero_ev,count(*) FILTER(WHERE roic>1) roic_scale_review,
 count(*) FILTER(WHERE dy>1) dy_scale_review FROM public.stocks GROUP BY market ORDER BY market""",
"legacy_fii_coverage":"""SELECT count(*) total,count(price_as_of) timestamped,count(dy) dy_present,
 count(*) FILTER(WHERE dy=0) zero_dy,count(pvp) pvp_present,count(*) FILTER(WHERE pvp=0) zero_pvp FROM public.fiis""",
"legacy_etf_coverage":"""SELECT market,count(*) total,count(price_as_of) timestamped FROM public.etfs GROUP BY market ORDER BY market""",
"blocked_sample":"""SELECT ticker,valuation_status status,share_class FROM scope3_market_internal.stock_valuation_analytics
 WHERE valuation_status IS DISTINCT FROM 'PRELIMINARY_CONSISTENT' ORDER BY ticker LIMIT 50""",
"legacy_history":"""SELECT asset_type,market,status,records_updated,completed_at,duration_seconds,
 CASE WHEN status='error' THEN CASE
 WHEN error_message ILIKE '%403%' THEN 'HTTP_403' WHEN error_message ILIKE '%429%' THEN 'HTTP_429'
 WHEN error_message ILIKE '%timeout%' THEN 'TIMEOUT' WHEN error_message ILIKE '%no data%' THEN 'NO_DATA'
 ELSE 'ERROR' END END AS error_category
 FROM public.update_logs ORDER BY id DESC LIMIT 50""",
"legacy_latest":"""SELECT DISTINCT ON (asset_type,market) asset_type,market,status,completed_at,records_updated
 FROM public.update_logs ORDER BY asset_type,market,id DESC""",
"cycle_latest":"""WITH recent AS (SELECT started_at,completed_at,outcomes FROM scope3_market_internal.data_health_cycles
 WHERE completed_at IS NOT NULL ORDER BY started_at DESC LIMIT 200)
 SELECT DISTINCT ON (o.key) o.key AS collector,o.value AS status,r.completed_at
 FROM recent r CROSS JOIN LATERAL jsonb_each_text(r.outcomes) o ORDER BY o.key,r.started_at DESC""",
"legacy_failures":"""SELECT asset_type,market,count(*) total,max(completed_at) latest
 FROM public.update_logs WHERE status='error' GROUP BY 1,2 ORDER BY 3 DESC""",
"cycles":"""SELECT started_at,completed_at,status,outcomes FROM scope3_market_internal.data_health_cycles
 ORDER BY started_at DESC LIMIT 50"""
}
def snapshot(engine):
    import os
    now=datetime.now(timezone.utc)
    result={"generated_at":now.isoformat(),"groups":{},"flags":{label:os.getenv(k,"true" if k=="AUTO_UPDATE_ENABLED" else "false").strip().lower()=="true" for k,label in FLAGS.items()},
            "budget_limits":{"24h":25,"31d":800},"publication_allowed":False}
    if engine.dialect.name!="postgresql": raise ValueError("PostgreSQL required")
    with engine.connect() as c:
        with c.begin():
            c.execute(text("SET TRANSACTION READ ONLY"))
            c.execute(text("SET LOCAL statement_timeout='1500ms'"))
            for key,sql in QUERIES.items():
                try:
                    with c.begin_nested():
                        rows=[dict(r) for r in c.execute(text(sql)).mappings()]
                    result["groups"][key]={"status":"AVAILABLE","rows":rows}
                except Exception as exc:
                    orig=getattr(exc,"orig",None)
                    state=getattr(orig,"pgcode",None) or getattr(orig,"sqlstate",None)
                    status="NOT_INSTALLED" if state=="42P01" else "UNAVAILABLE"
                    result["groups"][key]={"status":status,"rows":[]}
                    logger.warning("health group %s: %s",key,status)
    return result
