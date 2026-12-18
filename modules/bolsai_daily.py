"""Shared, owner-triggered Bolsai Free closing-price refresh."""
import hashlib
import json
import logging
import os
import re
import uuid
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

import requests
from sqlalchemy import text

logger = logging.getLogger(__name__)
SCHEMA = "scope3_market_internal"
BASE = "https://api.usebolsai.com/api/v1"
KINDS = ("stocks", "fiis", "etfs")
LIMIT = 200
CYCLE_LIMIT = 100

def pro_enabled():
    return os.getenv('BOLSAI_PLAN','FREE').upper() == 'PRO'

def quota_limit():
    return 10000 if pro_enabled() else LIMIT
LOCK = 731029462
LOCAL = ZoneInfo("America/Sao_Paulo")
SYMBOL = re.compile(r"^[A-Z0-9]{4,12}$")

def enabled():
    return bool(os.getenv("BOLSAI_API_KEY", "").strip())

def owner(user):
    expected = os.getenv("BOLSAI_OWNER_USER_ID", "").strip()
    return enabled() and bool(expected) and str(user.get("id")) == expected

def parse_quote(payload, ticker, today):
    if not isinstance(payload, dict) or payload.get("ticker") != ticker:
        raise ValueError("quote identity mismatch")
    day = date.fromisoformat(payload["trade_date"])
    if day > today or day < today-timedelta(days=31):
        raise ValueError("invalid or obsolete session")
    if isinstance(payload["close"], bool):
        raise ValueError("invalid close")
    price = Decimal(str(payload["close"]))
    if not price.is_finite() or not 0 < price < Decimal("10000000"):
        raise ValueError("invalid close")
    return day, price

def choose_candidates(rows, priority, maximum):
    """Prioritize holdings; rotate remaining coverage across asset types."""
    by_kind = {k: [] for k in KINDS}
    seen = set()
    out = []
    for kind, ticker in rows:
        if kind not in KINDS or not SYMBOL.fullmatch(ticker) or ticker in seen:
            continue
        seen.add(ticker)
        if ticker in priority:
            out.append((kind, ticker))
        else:
            by_kind[kind].append((kind, ticker))
    while len(out) < maximum and any(by_kind.values()):
        for k in KINDS:
            if by_kind[k] and len(out)<maximum:
                out.append(by_kind[k].pop(0))
    return out[:maximum]

def reserve(engine, user_id, manual=False, now=None, validation=False, bootstrap=False, wallet_validation=False, strategy_history=False, enrichment=False, execution_evidence=False):
    now = now or datetime.now(timezone.utc)
    limit = quota_limit()
    pro = pro_enabled() and not validation
    cost = 1 if execution_evidence else 2 if enrichment else 5 if pro else 1
    overhead = 1 if execution_evidence else 0 if enrichment else 8 if pro else 0
    quota_day = now.astimezone(timezone.utc).date()
    local_day = now.astimezone(LOCAL).date()
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": LOCK})
        active = conn.execute(text(f"""SELECT id FROM {SCHEMA}.bolsai_cycles
            WHERE status='RUNNING' AND started_at>:cutoff LIMIT 1"""),
            {"cutoff":now-timedelta(minutes=30)}).scalar()
        if active:
            return {"status":"RUNNING","cycle_id":str(active)}
        conn.execute(text(f"""UPDATE {SCHEMA}.bolsai_cycles SET status='FAILED',finished_at=:now
            WHERE status='RUNNING' AND started_at<=:cutoff"""),
            {"now":now,"cutoff":now-timedelta(minutes=30)})
        used = conn.execute(text(f"SELECT coalesce(sum(CASE WHEN status IN ('SUCCESS','PARTIAL','RATE_LIMIT','AUTH_ERROR') AND finished_at IS NOT NULL THEN attempted ELSE reserved END),0) FROM {SCHEMA}.bolsai_cycles WHERE quota_day=:day"),{"day":quota_day}).scalar_one()
        if conn.execute(text(f"SELECT EXISTS(SELECT 1 FROM {SCHEMA}.bolsai_cycles WHERE quota_day=:day AND status IN ('RATE_LIMIT','AUTH_ERROR'))"),{"day":quota_day}).scalar():
            return {"status":"BLOCKED","remaining":0}
        if execution_evidence and not pro:
            return {"status":"PLAN_UNSUPPORTED"}
        if execution_evidence and conn.execute(text(f"SELECT EXISTS(SELECT 1 FROM {SCHEMA}.bolsai_cycles WHERE mode='EXECUTION_EVIDENCE' AND quota_day=:day)"),{"day":quota_day}).scalar():
            return {"status":"CACHED"}
        if enrichment and conn.execute(text(f"SELECT EXISTS(SELECT 1 FROM {SCHEMA}.bolsai_cycles WHERE mode='STRATEGY_ENRICHMENT')")).scalar():
            return {"status":"CACHED"}
        if strategy_history and conn.execute(text(f"SELECT EXISTS(SELECT 1 FROM {SCHEMA}.bolsai_cycles WHERE mode='STRATEGY_HISTORY')")).scalar():
            return {"status":"CACHED"}
        if wallet_validation and conn.execute(text(f"SELECT EXISTS(SELECT 1 FROM {SCHEMA}.bolsai_cycles WHERE mode='WALLET_VALIDATION')")).scalar():
            return {"status":"CACHED"}
        if bootstrap and conn.execute(text(f"SELECT EXISTS(SELECT 1 FROM {SCHEMA}.bolsai_cycles WHERE mode='PRO_BOOTSTRAP')")).scalar():
            return {"status":"CACHED"}
        if validation and conn.execute(text(f"SELECT EXISTS(SELECT 1 FROM {SCHEMA}.bolsai_cycles WHERE mode='VALIDATION')")).scalar():
            return {"status":"CACHED","remaining":max(0,limit-used)}
        if not manual and not validation and not bootstrap and not wallet_validation and not strategy_history and not enrichment and not execution_evidence and conn.execute(text(f"SELECT EXISTS(SELECT 1 FROM {SCHEMA}.bolsai_cycles WHERE local_day=:day AND mode='AUTO')"),{"day":local_day}).scalar():
            return {"status":"CACHED","remaining":max(0,limit-used)}
        cap = min(3 if validation else 60 if bootstrap else 1600 if pro else CYCLE_LIMIT, max(0,(limit-used-overhead)//cost))
        if cap <= 0:
            return {"status":"BUDGET_EXHAUSTED","remaining":0}
        priority=set(conn.execute(text("SELECT DISTINCT upper(trim(a.ticker)) FROM public.assets a JOIN public.wallets w ON w.id=a.wallet_id WHERE w.user_id=:uid"),{"uid":user_id}).scalars())
        # Existing universe only; exclude symbols ambiguous across asset classes.
        rows=conn.execute(text(f"""WITH universe AS (
            SELECT 'stocks' AS kind,ticker FROM public.stocks WHERE market='BR'
            UNION ALL SELECT 'fiis',ticker FROM public.fiis WHERE market='BR'
            UNION ALL SELECT 'etfs',ticker FROM public.etfs WHERE market='BR'
        ), unambiguous AS (SELECT ticker FROM universe GROUP BY ticker HAVING count(*)=1)
        SELECT u.kind,u.ticker FROM universe u JOIN unambiguous a USING(ticker)
        LEFT JOIN {SCHEMA}.bolsai_quote_cache q ON q.asset_type=u.kind AND q.ticker=u.ticker
        ORDER BY q.fetched_at NULLS FIRST,u.ticker""")).all()
        if execution_evidence:
            supported=set(conn.execute(text(f"""SELECT ticker FROM {SCHEMA}.bolsai_pro_evidence e WHERE dataset='MONTHLY_PRICE' AND NOT EXISTS (SELECT 1 FROM {SCHEMA}.bolsai_pro_evidence d WHERE d.dataset='EXECUTION_SESSIONS' AND d.ticker=e.ticker)""")).scalars())
            candidates=choose_candidates([r for r in rows if r[1] in supported],priority,cap)
        elif enrichment:
            supported=set(conn.execute(text(f"SELECT e.ticker FROM {SCHEMA}.bolsai_pro_evidence e JOIN {SCHEMA}.bolsai_quote_cache q ON q.ticker=e.ticker AND q.asset_type='stocks' WHERE e.dataset='HISTORICAL_FUNDAMENTALS' AND NOT EXISTS (SELECT 1 FROM {SCHEMA}.bolsai_pro_evidence h WHERE h.ticker=e.ticker AND h.dataset='GROWTH_HISTORY')")).scalars())
            candidates=choose_candidates([r for r in rows if r[0]=='stocks' and r[1] in supported],priority,cap)
        elif wallet_validation:
            candidates=choose_candidates([r for r in rows if r[1] in priority],priority,cap)
        elif strategy_history:
            # Focus initial import on the documented vendor universe, plus all BR ETFs.
            covered=set(conn.execute(text(f"SELECT ticker FROM {SCHEMA}.bolsai_pro_evidence WHERE dataset='MONTHLY_PRICE' AND jsonb_array_length(payload->'monthly')>=25")).scalars())
            supported=set(conn.execute(text(f"SELECT DISTINCT x->>'ticker' FROM {SCHEMA}.bolsai_pro_evidence e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'data') x WHERE dataset IN ('SCREENER_stocks','SCREENER_fiis')")).scalars())
            candidates=choose_candidates([r for r in rows if r[1] not in covered and (r[0]=='etfs' or r[1] in supported)],priority,cap)
        elif validation:
            samples={("stocks","PETR4"),("fiis","MXRF11"),("etfs","BOVA11")}
            candidates=[tuple(row) for row in rows if tuple(row) in samples][:cap]
        else:
            if bootstrap:
                priority.update({"PETR4","VALE3","ITUB4","WEGE3","BBAS3","BBDC4","ABEV3","MXRF11","HGLG11","KNRI11","BOVA11","IVVB11"})
            candidates=choose_candidates(rows,priority,cap)
        if not candidates:
            return {"status":"NO_CANDIDATES","remaining":limit-used}
        reserved=len(candidates)*cost+overhead
        cycle_id=str(uuid.uuid4())
        conn.execute(text(f"""INSERT INTO {SCHEMA}.bolsai_cycles
            (id,quota_day,local_day,mode,started_at,reserved,status)
            VALUES (CAST(:id AS uuid),:qd,:ld,:mode,:now,:n,'RUNNING')"""),
            {"id":cycle_id,"qd":quota_day,"ld":local_day,"mode":"EXECUTION_EVIDENCE" if execution_evidence else "STRATEGY_ENRICHMENT" if enrichment else "STRATEGY_HISTORY" if strategy_history else "WALLET_VALIDATION" if wallet_validation else "PRO_BOOTSTRAP" if bootstrap else "VALIDATION" if validation else "MANUAL" if manual else "AUTO","now":now,"n":reserved})
        return {"status":"ACCEPTED","cycle_id":cycle_id,"remaining":limit-used-reserved,"pro":pro,"enrichment":enrichment,"execution_evidence":execution_evidence,"reserved":reserved,
                "quota_day":quota_day,"candidates":candidates}

def persist(engine, kind, ticker, day, price, digest, now):
    if kind not in KINDS:
        raise ValueError("invalid asset type")
    # The provider gives a trading date, not an intraday quote timestamp.
    as_of=datetime.combine(day,time.min,LOCAL)
    with engine.begin() as conn:
        r=conn.execute(text(f"""INSERT INTO {SCHEMA}.bolsai_quote_cache AS old
            (asset_type,ticker,trade_date,close,fetched_at,source_digest)
            VALUES(:kind,:ticker,:day,:price,:now,:digest)
            ON CONFLICT(asset_type,ticker) DO UPDATE SET trade_date=EXCLUDED.trade_date,
            close=EXCLUDED.close,fetched_at=EXCLUDED.fetched_at,source_digest=EXCLUDED.source_digest
            WHERE old.trade_date<=EXCLUDED.trade_date AND old.fetched_at<=EXCLUDED.fetched_at
            RETURNING ticker"""),{"kind":kind,"ticker":ticker,"day":day,"price":price,"now":now,"digest":digest}).scalar()
        conn.execute(text(f"""INSERT INTO {SCHEMA}.wallet_price_history(ticker,trading_date,close,source_digest)
            SELECT :ticker,:day,:price,:digest WHERE EXISTS(SELECT 1 FROM public.assets WHERE ticker=:ticker)
            ON CONFLICT(ticker,trading_date) DO NOTHING"""),{"ticker":ticker,"day":day,"price":price,"digest":digest})
        if not r:
            return False
        # Do not claim newly verified fundamentals or replace a newer price.
        result=conn.execute(text(f"""UPDATE public.{kind} SET price=:price,
            price_as_of=:as_of,price_fetched_at=:now,price_source='BOLSAI_DAILY_CLOSE'
            WHERE market='BR' AND ticker=:ticker AND
            (price_as_of IS NULL OR price_as_of<:as_of OR
             (price_source='BOLSAI_DAILY_CLOSE' AND price_as_of=:as_of AND price_fetched_at<=:now))"""),
            {"price":price,"as_of":as_of,"now":now,"ticker":ticker})
        return result.rowcount==1

def run(engine, reservation):
    try:
        from modules.wallet_performance import refresh_cdi
        refresh_cdi(engine)
    except Exception:
        logger.warning('CDI refresh unavailable')
    if reservation.get('enrichment'):
        from modules.bolsai_pro import run_pro
        return run_pro(engine,reservation)
    if reservation.get('pro'):
        from modules.bolsai_pro import run_pro
        return run_pro(engine,reservation)
    key=os.getenv("BOLSAI_API_KEY","").strip()
    cycle=reservation["cycle_id"]
    attempted=updated=0
    coverage={k:{"attempted":0,"updated":0} for k in KINDS}
    status="FAILED"
    try:
        with requests.Session() as session:
            session.headers.update({"X-API-Key":key,"Accept":"application/json","User-Agent":"SCOPE3/1.0"})
            for kind,ticker in reservation["candidates"]:
                now=datetime.now(timezone.utc)
                # Never spend a prior day's reservation in a new UTC quota window.
                if now.date()!=reservation["quota_day"]:
                    break
                attempted+=1
                coverage[kind]["attempted"]+=1
                try:
                    with session.get(f"{BASE}/stocks/{ticker}/quote",timeout=(3,7),allow_redirects=False,stream=True) as response:
                        if response.status_code==429:
                            status="RATE_LIMIT"
                            break
                        if response.status_code in (401,403):
                            status="AUTH_ERROR"
                            break
                        if response.status_code!=200:
                            continue
                        raw=bytearray()
                        for chunk in response.iter_content(16384):
                            raw.extend(chunk)
                            if len(raw)>262144:
                                raise ValueError("oversized quote")
                        day,price=parse_quote(json.loads(raw),ticker,now.astimezone(LOCAL).date())
                        if persist(engine,kind,ticker,day,price,hashlib.sha256(raw).hexdigest(),now):
                            updated+=1
                            coverage[kind]["updated"]+=1
                        remaining=response.headers.get("X-RateLimit-Remaining")
                        if remaining is not None and remaining.isdigit() and int(remaining)==0:
                            status="RATE_LIMIT"
                            break
                except (requests.RequestException,ValueError,KeyError,TypeError,InvalidOperation):
                    continue
        if status not in ("RATE_LIMIT","AUTH_ERROR"):
            status="SUCCESS" if updated==len(reservation["candidates"]) else "PARTIAL" if updated else "FAILED"
    except Exception:
        logger.warning("Bolsai cycle failed",exc_info=False)
    finally:
        with engine.begin() as conn:
            conn.execute(text(f"""UPDATE {SCHEMA}.bolsai_cycles SET
                finished_at=now(),attempted=:a,updated=:u,status=:s,coverage=CAST(:c AS jsonb)
                WHERE id=CAST(:id AS uuid)"""),
                {"a":attempted,"u":updated,"s":status,"c":json.dumps(coverage),"id":cycle})
        logger.info("BOLSAI_CYCLE status=%s attempted=%d updated=%d coverage=%s",status,attempted,updated,coverage)

def status(engine, cycle_id):
    with engine.connect() as conn:
        row=conn.execute(text(f"""SELECT status,reserved,attempted,updated,coverage
            FROM {SCHEMA}.bolsai_cycles WHERE id=CAST(:id AS uuid)"""),{"id":str(uuid.UUID(cycle_id))}).mappings().first()
    return dict(row) if row else {"status":"NOT_FOUND"}

def validate_once(engine):
    if not enabled() or os.getenv("BOLSAI_VALIDATE_ON_DEPLOY","").lower()!="true":
        return
    user_id=os.getenv("BOLSAI_OWNER_USER_ID","").strip()
    if not user_id.isdigit():
        return
    reservation=reserve(engine,int(user_id),validation=True)
    if reservation["status"]=="ACCEPTED":
        run(engine,reservation)

def bootstrap_pro_once(engine):
    if not enabled() or not pro_enabled() or os.getenv("BOLSAI_PRO_BOOTSTRAP","").lower()!="true":
        return
    user_id=os.getenv("BOLSAI_OWNER_USER_ID","").strip()
    if user_id.isdigit():
        reservation=reserve(engine,int(user_id),bootstrap=True)
        if reservation["status"]=="ACCEPTED":
            run(engine,reservation)

def validate_wallets_once(engine):
    if not enabled() or not pro_enabled() or os.getenv("BOLSAI_WALLET_VALIDATION","").lower()!="true":
        return
    user_id=os.getenv("BOLSAI_OWNER_USER_ID","").strip()
    if user_id.isdigit():
        reservation=reserve(engine,int(user_id),wallet_validation=True)
        if reservation["status"]=="ACCEPTED":
            run(engine,reservation)

def strategy_history_once(engine):
    if not enabled() or not pro_enabled() or os.getenv("BOLSAI_STRATEGY_HISTORY","").lower()!="true":
        return
    uid=os.getenv("BOLSAI_OWNER_USER_ID","").strip()
    if uid.isdigit():
        reservation=reserve(engine,int(uid),strategy_history=True)
        if reservation["status"]=="ACCEPTED":
            run(engine,reservation)

def enrich_strategy_once(engine):
    if not enabled() or not pro_enabled() or os.getenv("BOLSAI_ENRICH_STRATEGY","").lower()!="true":
        return
    uid=os.getenv("BOLSAI_OWNER_USER_ID","").strip()
    if uid.isdigit():
        reservation=reserve(engine,int(uid),enrichment=True)
        if reservation["status"]=="ACCEPTED":
            run(engine,reservation)

def execution_evidence_once(engine):
    if not enabled() or not pro_enabled() or os.getenv("BOLSAI_EXECUTION_EVIDENCE","").lower()!="true":
        return
    uid=os.getenv("BOLSAI_OWNER_USER_ID","").strip()
    if uid.isdigit():
        reservation=reserve(engine,int(uid),execution_evidence=True)
        if reservation["status"]=="ACCEPTED":
            run(engine,reservation)
