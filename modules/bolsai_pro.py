"""Bolsai Pro: dated current prices and compact historical evidence.
Provider-adjusted prices are retained as evidence; total-return methodology requires confirmation.
Historical fundamentals lack verified publication dates: evidence only.
"""
import hashlib
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import requests
from sqlalchemy import text
from modules import bolsai_daily as daily
from modules.quant_execution_evidence import compact as compact_execution

SCHEMA=daily.SCHEMA

def num(value, positive=False):
    if value is None or isinstance(value,bool):
        return None
    try:
        n=Decimal(str(value))
        return n if n.is_finite() and abs(n)<Decimal("1e18") and (not positive or n>0) else None
    except (InvalidOperation,ValueError):
        return None

def history(payload,ticker,today):
    if payload.get("ticker")!=ticker or not isinstance(payload.get("prices"),list):
        raise ValueError("history identity")
    rows={}
    for r in payload["prices"]:
        d=date.fromisoformat(r["trade_date"])
        if d>today or d in rows:
            raise ValueError("history date")
        close=num(r.get("close"),True)
        adjusted=num(r.get("adjusted_close"),True)
        if close is None or adjusted is None:
            raise ValueError("invalid price")
        amount=num(r.get("traded_amount"))
        rows[d]=(close,adjusted,amount if amount is not None and amount>=0 else None)
    ordered=sorted(rows.items())
    if not ordered or ordered[-1][0]<today-timedelta(days=31):
        raise ValueError("obsolete history")
    months={}
    for i,(d,(c,a,v)) in enumerate(ordered):
        trailing=[x[1][2] for x in ordered[max(0,i-20):i+1]]
        avg=sum(trailing)/21 if len(trailing)==21 and all(x is not None for x in trailing) else None
        months[d.isoformat()[:7]]={"date":d.isoformat(),"close":str(c),"adjusted_close":str(a),
                                   "liquidity_21_sessions":str(avg) if avg is not None else None}
    return ordered[-1][0],ordered[-1][1][0],list(months.values())

def evidence(engine,dataset,ticker,payload,digest):
    with engine.begin() as c:
        c.execute(text(f"""INSERT INTO {SCHEMA}.bolsai_pro_evidence(dataset,ticker,payload,source_digest)
          VALUES(:ds,:ticker,CAST(:payload AS jsonb),:sha)
          ON CONFLICT(dataset,ticker) DO UPDATE SET payload=EXCLUDED.payload,
          source_digest=EXCLUDED.source_digest,fetched_at=now()"""),
          {"ds":dataset,"ticker":ticker,"payload":json.dumps(payload,allow_nan=False),"sha":digest})

def indicators(kind,ticker,p,close,today):
    # Price-dependent ratios must match the exact current class and close.
    if p.get("queried_ticker",p.get("ticker"))!=ticker:
        return {}
    ref=date.fromisoformat(p["reference_date"])
    if ref>today or num(p.get("close_price"),True)!=close:
        return {}
    maps={"stocks":{"lpa":"lpa","vpa":"vpa","pl":"pl","pvp":"pvp","ev_ebit":"ev_ebit",
          "ev_ebitda":"ev_ebitda","div_liq_ebitda":"net_debt_ebitda","liq_corrente":"current_ratio",
          "valor_mercado":"market_cap","p_ebit":"p_ebit","p_sr":"p_sr"},
          "fiis":{"pvp":"pvp"}}
    percentages={"stocks":{"roe":"roe","roa":"roa","roic":"roic","margem_liquida":"net_margin",
          "margem_bruta":"gross_margin","margem_ebit":"ebit_margin","payout":"dividend_payout",
          "cagr_lucros":"cagr_earnings_5y","cagr_receitas":"cagr_revenue_5y"},"fiis":{"dy":"dividend_yield_ttm"}}
    result={k:num(p.get(v)) for k,v in maps.get(kind,{}).items()}
    for k,v in percentages.get(kind,{}).items():
        n=num(p.get(v))
        result[k]=n/100 if n is not None and (k!="dy" or 0<=n<=30) else None
    # Missing provider values explicitly replace obsolete legacy indicators.
    result.update(fundamentals_as_of=ref,fundamentals_source="BOLSAI_CURRENT",
                  fundamentals_fetched_at=datetime.now(timezone.utc))
    return result

def update_metrics(engine,kind,ticker,day,price,values):
    if not values:
        return
    allowed={"liquidezmediadiaria","dy","lpa","vpa","pl","pvp","ev_ebit","ev_ebitda","div_liq_ebitda","liq_corrente",
             "valor_mercado","p_ebit","p_sr","roe","roa","roic","margem_liquida","margem_bruta","margem_ebit",
             "payout","cagr_lucros","cagr_receitas","fundamentals_as_of","fundamentals_source","fundamentals_fetched_at",
             "valor_justo","margem"}
    if kind not in daily.KINDS or not set(values)<=allowed:
        raise ValueError("metric whitelist")
    with engine.begin() as c:
        c.execute(text(f"""UPDATE public.{kind} SET {','.join(k+'=:'+k for k in values)}
           WHERE market='BR' AND ticker=:ticker AND price=:price
             AND price_source='BOLSAI_DAILY_CLOSE'
             AND (price_as_of AT TIME ZONE 'America/Sao_Paulo')::date=:day"""),
           dict(values,ticker=ticker,price=price,day=day))

def monthly_drawdown(payload,ticker,today):
    # The legacy metric ranks signed distance from the preceding 52-week maximum.
    history(payload,ticker,today)
    ordered=sorted((date.fromisoformat(r["trade_date"]),num(r["adjusted_close"],True)) for r in payload["prices"])
    months={}
    for i,(d,close) in enumerate(ordered):
        if (d-ordered[0][0]).days<364:
            continue
        window=[v for day,v in ordered[max(0,i-270):i+1] if day>=d-timedelta(days=364)]
        if len(window)<230:
            continue
        months[d.isoformat()[:7]]={"date":d.isoformat(),"queda_maximo":str(close/max(window)-1)}
    return list(months.values())

def run_pro(engine,reservation):
    lock=threading.Lock()
    stop=threading.Event()
    counter=0
    updated=0
    outcome=""
    coverage={k:{"attempted":0,"updated":0,"fundamentals":0,"dividends":0} for k in daily.KINDS}
    bulk={}
    bulk_rows={}
    deadline=time.monotonic()+25*60
    def request(path,params=None):
        nonlocal counter,outcome
        with lock:
            if stop.is_set() or counter>=reservation["reserved"] or datetime.now(timezone.utc).date()!=reservation["quota_day"] or time.monotonic()>deadline:
                return None
            counter+=1
        try:
            with requests.get(daily.BASE+path,params=params,headers={"X-API-Key":os.environ["BOLSAI_API_KEY"],
                   "Accept":"application/json","User-Agent":"SCOPE3/1.0"},timeout=(4,15),allow_redirects=False,stream=True) as r:
                if r.status_code in (401,403,429):
                    with lock:
                        outcome="RATE_LIMIT" if r.status_code==429 else "AUTH_ERROR"
                    stop.set()
                    return None
                if r.status_code!=200:
                    return None
                raw=bytearray()
                for chunk in r.iter_content(32768):
                    raw.extend(chunk)
                    if len(raw)>4*1024*1024:
                        return None
                if r.headers.get("X-RateLimit-Remaining")=="0":
                    stop.set()
                    with lock:
                        outcome="RATE_LIMIT"
                return json.loads(raw),hashlib.sha256(raw).hexdigest()
        except (requests.RequestException,ValueError,KeyError):
            return None

    def screener(kind,path):
        offset=0
        seen=set()
        for _ in range(3):
            hit=request(path,{"limit":500,"offset":offset})
            if not hit:
                break
            p,sha=hit
            data=p.get("data")
            if not isinstance(data,list) or p.get("offset")!=offset or p.get("count")!=len(data):
                break
            if any(not daily.SYMBOL.fullmatch(str(x.get("ticker",""))) or x["ticker"] in seen for x in data):
                break
            for x in data:
                seen.add(x["ticker"])
                bulk_rows[(kind,x['ticker'])]=(x,sha)
            evidence(engine,"SCREENER_"+kind,str(offset),p,sha)
            offset+=len(data)
            if not data or offset>=p.get("total",offset):
                break
        bulk[kind]=len(seen)

    def asset(item):
        nonlocal updated
        kind,ticker=item
        if stop.is_set():
            return
        with lock:
            coverage[kind]["attempted"]+=1
        today=datetime.now(daily.LOCAL).date()
        try:
            if reservation.get("execution_evidence"):
                history_start=(today-timedelta(days=5*366)).replace(day=1)
                hit=request("/stocks/"+ticker+"/history",{"start":history_start.isoformat(),"limit":1500})
                if hit:
                    p,sha=hit
                    history(p,ticker,today)
                    evidence(engine,"EXECUTION_SESSIONS",ticker,compact_execution(p,ticker,history_start,today),sha)
                    with lock:
                        updated+=1
                        coverage[kind]["updated"]+=1
                return
            if reservation.get("enrichment"):
                hit=request("/fundamentals/"+ticker+"/history",{"limit":40})
                if hit:
                    p,sha=hit
                    if p.get("queried_ticker",p.get("ticker"))==ticker and isinstance(p.get("history"),list) and p["history"]:
                        evidence(engine,"GROWTH_HISTORY",ticker,p,sha)
                        with lock: coverage[kind]["fundamentals"]+=1
                series=request("/stocks/"+ticker+"/history",{"start":(today-timedelta(days=3*366)).isoformat(),"limit":900})
                if series:
                    p,sha=series
                    rows=monthly_drawdown(p,ticker,today)
                    if rows:
                        evidence(engine,"MONTHLY_DRAWDOWN",ticker,{"ticker":ticker,"monthly":rows,"basis":"VENDOR_ADJUSTED_52_WEEK_CLOSE"},sha)
                        with lock:
                            updated+=1
                            coverage[kind]["updated"]+=1
                return
            quote=request("/stocks/"+ticker+"/quote")
            if quote:
                q,qdigest=quote
                try:
                    day,close=daily.parse_quote(q,ticker,today)
                except (ValueError,KeyError,TypeError,InvalidOperation):
                    quote=None
                if quote and daily.persist(engine,kind,ticker,day,close,qdigest,datetime.now(timezone.utc)):
                    with lock:
                        updated+=1
                        coverage[kind]["updated"]+=1
            history_start=(today-timedelta(days=5*366)).replace(day=1)
            hit=request("/stocks/"+ticker+"/history",{"start":history_start.isoformat(),"limit":1500})
            if not hit:
                return
            p,sha=hit
            history_day,history_close,months=history(p,ticker,today)
            evidence(engine,"EXECUTION_SESSIONS",ticker,compact_execution(p,ticker,history_start,today),sha)
            from modules.wallet_performance import import_held_history
            import_held_history(engine,ticker,p,sha,today)
            evidence(engine,"MONTHLY_PRICE",ticker,{"ticker":ticker,"currency":"BRL","return_basis":"PROVIDER_ADJUSTED_UNVERIFIED_TOTAL_RETURN",
                    "monthly":months},sha)
            if not quote:
                day,close=history_day,history_close
                if not daily.persist(engine,kind,ticker,day,close,sha,datetime.now(timezone.utc)):
                    return
                with lock:
                    updated+=1
                    coverage[kind]['updated']+=1
            elif history_day != day or history_close != close:
                return
            values={}
            if months[-1]["liquidity_21_sessions"] is not None:
                values["liquidezmediadiaria"]=Decimal(months[-1]["liquidity_21_sessions"])
            if kind!="etfs":
                hit=bulk_rows.get((kind,ticker))
                if hit is None or not hit[0].get("reference_date") or num(hit[0].get("close_price"),True)!=close:
                    hit=request(("/fundamentals/" if kind=="stocks" else "/fiis/")+ticker)
                if hit:
                    p,sha=hit
                    evidence(engine,"CURRENT_FUNDAMENTALS",ticker,p,sha)
                    current=indicators(kind,ticker,p,close,today)
                    if current:
                        values.update(current)
                        with lock:
                            coverage[kind]["fundamentals"]+=1
                        if kind=="stocks":
                            l,v=current.get("lpa"),current.get("vpa")
                            fair=(Decimal("22.5")*l*v).sqrt() if l and v and l>0 and v>0 else None
                            values.update(valor_justo=fair,margem=fair/close-1 if fair else None)
            hit=request("/dividends/"+ticker,{"years":5})
            if hit:
                p,sha=hit
                if p.get("ticker")==ticker and isinstance(p.get("payments"),list):
                    evidence(engine,"DIVIDENDS",ticker,p,sha)
                    with lock:
                        coverage[kind]["dividends"]+=1
                    # Use provider TTM ratio only if its price matches our closing price.
                    y=num(p.get("dividend_yield_ttm"))
                    if kind!="etfs" and num(p.get("current_price"),True)==close and y is not None and 0<=y<=30:
                        values["dy"]=y/100
            update_metrics(engine,kind,ticker,day,close,values)
            if kind in ("stocks","fiis"):
                with engine.connect() as conn:
                    existing=conn.execute(text(f"SELECT 1 FROM {SCHEMA}.bolsai_pro_evidence WHERE dataset='HISTORICAL_FUNDAMENTALS' AND ticker=:t AND fetched_at>now()-interval '30 days'"),{"t":ticker}).scalar()
                if not existing:
                    hit=request(("/fundamentals/" if kind=="stocks" else "/fiis/")+ticker+"/history",{"limit":40 if kind=="stocks" else 60})
                    if hit:
                        p,sha=hit
                        if p.get("queried_ticker",p.get("ticker"))==ticker and isinstance(p.get("history"),list):
                            evidence(engine,"HISTORICAL_FUNDAMENTALS",ticker,p,sha)
        except Exception as exc:
            daily.logger.warning("Bolsai Pro asset skipped %s %s",ticker,type(exc).__name__)
    try:
        if reservation.get("execution_evidence"):
            today=datetime.now(daily.LOCAL).date()
            history_start=(today-timedelta(days=5*366)).replace(day=1)
            hit=request("/stocks/IBOV/history",{"start":history_start.isoformat(),"limit":1500})
            if hit:
                p,sha=hit
                history(p,"IBOV",today)
                evidence(engine,"EXECUTION_SESSIONS","IBOV",compact_execution(p,"IBOV",history_start,today),sha)
        elif not reservation.get("enrichment"):
            screener("stocks","/screener/")
            screener("fiis","/fiis/screener")
            today=datetime.now(daily.LOCAL).date()
            history_start=(today-timedelta(days=5*366)).replace(day=1)
            hit=request("/stocks/IBOV/history",{"start":history_start.isoformat(),"limit":1500})
            if hit:
                p,sha=hit
                _,_,months=history(p,"IBOV",today)
                evidence(engine,"EXECUTION_SESSIONS","IBOV",compact_execution(p,"IBOV",history_start,today),sha)
                evidence(engine,"MONTHLY_BENCHMARK","IBOV",{"ticker":"IBOV","currency":"BRL","monthly":months},sha)
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(asset,reservation["candidates"]))
    except Exception as exc:
        daily.logger.warning("Bolsai Pro cycle error %s",type(exc).__name__)
    finally:
        status=outcome or ("SUCCESS" if updated==len(reservation["candidates"]) else "PARTIAL" if updated else "FAILED")
        coverage["screeners"]=bulk
        with engine.begin() as c:
            c.execute(text(f"""UPDATE {SCHEMA}.bolsai_cycles SET finished_at=now(),attempted=:a,
                 updated=:u,status=:s,coverage=CAST(:c AS jsonb) WHERE id=CAST(:id AS uuid)"""),
                 {"a":counter,"u":updated,"s":status,"c":json.dumps(coverage),"id":reservation["cycle_id"]})
        daily.logger.info("BOLSAI_PRO status=%s requests=%s updated=%s coverage=%s",status,counter,updated,coverage)
