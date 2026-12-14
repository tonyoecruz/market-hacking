"""Free-tier BRAPI internal research cache. No public publication.
One serial request per reservation; count failures and crashes against budget.
"""
import os
import re
import json
from datetime import datetime,timedelta,timezone
from decimal import Decimal,InvalidOperation
from email.utils import parsedate_to_datetime
import requests

DAILY_LIMIT=25
ROLLING_LIMIT=800
SUBTYPES={"stock","unit","fii","etf","bdr"}
PRIORITY={"PETR4","VALE3","ITUB4","WEGE3","MXRF11","BOVA11"}
BASE="https://brapi.dev/api/"
MAX_BYTES=4*1024*1024

class FetchError(RuntimeError):
    def __init__(self,status,delay=0):
        super().__init__(status)
        self.status,self.delay=status,delay

def number(v,positive=False):
    if v is None or isinstance(v,bool): return None
    try: n=Decimal(str(v))
    except (InvalidOperation,ValueError): return None
    return n if n.is_finite() and n<=Decimal("1e18") and (n>0 if positive else n>=0) else None

def symbol(s):
    return isinstance(s,str) and re.fullmatch(r"[A-Z0-9]{4,12}",s) is not None

def timestamp(v):
    if not isinstance(v,str): raise ValueError("timestamp required")
    d=datetime.fromisoformat(v.replace("Z","+00:00"))
    if d.tzinfo is None: raise ValueError("timezone required")
    return d.astimezone(timezone.utc)

def parse_list(data):
    items=data["stocks"]
    if not isinstance(items,list) or not 1<=len(items)<=2000: raise ValueError("invalid listing")
    if data.get("hasNextPage") is True or (data.get("totalCount") is not None and data["totalCount"]>len(items)):
        raise ValueError("partial listing")
    rows={}
    for i in items:
        if not isinstance(i,dict): raise ValueError("invalid listing item")
        t=i.get("stock"); subtype=i.get("subType")
        if not symbol(t) or subtype not in SUBTYPES: continue
        row={"ticker":t,"subtype":subtype,"price":number(i.get("close"),True),"volume":number(i.get("volume"))}
        if t in rows and rows[t]!=row: raise ValueError("conflicting ticker")
        rows[t]=row
    if not rows: raise ValueError("empty supported universe")
    return list(rows.values())

def parse_quote(data,ticker,now):
    rows=data["results"]
    if not isinstance(rows,list) or len(rows)!=1 or rows[0].get("symbol")!=ticker: raise ValueError("quote identity mismatch")
    item=rows[0]
    price=number(item.get("regularMarketPrice"),True)
    as_of=timestamp(item.get("regularMarketTime"))
    if item.get("currency")!="BRL" or price is None or as_of>now:
        raise ValueError("unverified BRL quote")
    return price,as_of

def retry_seconds(value,now):
    try:
        return max(0,int(value))
    except (ValueError,TypeError):
        try: return max(0,int((parsedate_to_datetime(value)-now).total_seconds()))
        except (ValueError,TypeError,OverflowError): return 0

def fetch(endpoint,ticker,token):
    if endpoint not in ("LIST","QUOTE"): raise ValueError("invalid endpoint")
    if endpoint=="QUOTE" and (not symbol(ticker) or not token): raise ValueError("quote configuration")
    headers={"Accept":"application/json","User-Agent":"SCOPE3/2.0"}
    if endpoint=="QUOTE": headers["Authorization"]="Bearer "+token
    url=BASE+("quote/list" if endpoint=="LIST" else "quote/"+ticker)
    try:
        with requests.get(url,headers=headers,timeout=(5,15),allow_redirects=False,stream=True) as r:
            if r.status_code!=200:
                delay=retry_seconds(r.headers.get("Retry-After"),datetime.now(timezone.utc))
                raise FetchError("HTTP_"+str(r.status_code),delay)
            buf=bytearray()
            for chunk in r.iter_content(65536):
                buf.extend(chunk)
                if len(buf)>MAX_BYTES: raise FetchError("OVERSIZE")
            data=json.loads(buf,parse_float=Decimal)
            if not isinstance(data,dict) or data.get("error"): raise FetchError("INVALID_RESPONSE")
            return data
    except requests.RequestException:
        raise FetchError("NETWORK") from None
    except (ValueError,TypeError):
        raise FetchError("INVALID_RESPONSE") from None

def reserve(engine,now,token_available,asset_type=None):
    groups={None:sorted(SUBTYPES), 'stocks':['stock','unit'], 'fiis':['fii'], 'etfs':['etf']}
    if asset_type not in groups: raise ValueError('invalid asset type')
    from sqlalchemy import text
    with engine.begin() as c:
        c.execute(text("SELECT pg_advisory_xact_lock(731029457)"))
        state=c.execute(text("SELECT *,next_request_at>:n AS busy,paused_until>:n AS paused FROM scope3_market_internal.brapi_refresh_state WHERE singleton FOR UPDATE"),{"n":now}).mappings().one()
        if state["busy"] or state["paused"]: return None
        counts=c.execute(text("""SELECT count(*) FILTER(WHERE attempted_at>:day) AS daily,
            count(*) AS rolling FROM scope3_market_internal.brapi_request_ledger
            WHERE attempted_at>:rolling"""),{"day":now-timedelta(days=1),"rolling":now-timedelta(days=31)}).one()
        if counts.daily>=DAILY_LIMIT or counts.rolling>=ROLLING_LIMIT: return None
        ticker=None
        if not state["last_list_attempt"] or now-state["last_list_attempt"]>=timedelta(hours=4):
            endpoint="LIST"
            c.execute(text("UPDATE scope3_market_internal.brapi_refresh_state SET last_list_attempt=:n WHERE singleton"),{"n":now})
        elif token_available:
            endpoint="QUOTE"
            ticker=c.execute(text("""SELECT ticker FROM scope3_market_internal.brapi_market_cache
                WHERE subtype=ANY(:subtypes) AND fetched_at>=:fresh AND (next_attempt IS NULL OR next_attempt<=:n)
                ORDER BY CASE WHEN ticker=ANY(:priority) THEN 0 ELSE 1 END,
                last_attempt NULLS FIRST, listed_volume DESC NULLS LAST,ticker LIMIT 1"""),
                {"fresh":now-timedelta(days=2),"n":now,"priority":sorted(PRIORITY) if asset_type is None else [],"subtypes":groups[asset_type]}).scalar()
            if not ticker: return None
            c.execute(text("""UPDATE scope3_market_internal.brapi_market_cache
                SET last_attempt=:n,next_attempt=:next WHERE ticker=:t"""),
                {"n":now,"next":now+timedelta(hours=12 if ticker in PRIORITY else 72),"t":ticker})
        else: return None
        rid=c.execute(text("""INSERT INTO scope3_market_internal.brapi_request_ledger(attempted_at,endpoint,ticker)
            VALUES(:n,:e,:t) RETURNING id"""),{"n":now,"e":endpoint,"t":ticker}).scalar_one()
        c.execute(text("UPDATE scope3_market_internal.brapi_refresh_state SET next_request_at=:next,last_status='RESERVED' WHERE singleton"),
                  {"next":now+timedelta(minutes=5)})
        return rid,endpoint,ticker

def finish(engine,reservation,now,result=None,error=None):
    from sqlalchemy import text
    rid,endpoint,ticker=reservation
    with engine.begin() as c:
        c.execute(text("SELECT pg_advisory_xact_lock(731029457)"))
        status=error.status if error else "SUCCESS"
        if error:
            # Never retry immediately. Authorization or quota errors pause the entire source.
            delay=max(error.delay,86400 if status in ("HTTP_401","HTTP_403","HTTP_429") else 900)
            c.execute(text("""UPDATE scope3_market_internal.brapi_refresh_state
                SET paused_until=GREATEST(paused_until,:until),last_status=:s WHERE singleton"""),
                {"until":now+timedelta(seconds=delay),"s":status})
            if ticker:
                c.execute(text("""UPDATE scope3_market_internal.brapi_market_cache SET failures=failures+1,
                    next_attempt=GREATEST(next_attempt,:until) WHERE ticker=:t"""),
                    {"until":now+timedelta(seconds=max(delay,3600)),"t":ticker})
        elif endpoint=="LIST":
            stmt=text("""INSERT INTO scope3_market_internal.brapi_market_cache AS old
                (ticker,subtype,listed_price,listed_volume,fetched_at)
                SELECT ticker,subtype,price,volume,:n FROM jsonb_to_recordset(CAST(:payload AS jsonb))
                AS incoming(ticker text,subtype text,price numeric,volume numeric)
                ON CONFLICT(ticker) DO UPDATE SET subtype=EXCLUDED.subtype,
                listed_price=EXCLUDED.listed_price,listed_volume=EXCLUDED.listed_volume,
                fetched_at=EXCLUDED.fetched_at,
                quote_price=CASE WHEN old.subtype=EXCLUDED.subtype THEN old.quote_price END,
                quote_as_of=CASE WHEN old.subtype=EXCLUDED.subtype THEN old.quote_as_of END,
                quote_fetched_at=CASE WHEN old.subtype=EXCLUDED.subtype THEN old.quote_fetched_at END
                WHERE old.fetched_at<=EXCLUDED.fetched_at""")
            for start in range(0,len(result),200):
                payload=json.dumps(result[start:start+200],default=str,separators=(",",":"))
                c.execute(stmt,{"payload":payload,"n":now})
            c.execute(text("""UPDATE scope3_market_internal.brapi_refresh_state
                SET last_list_success=:n,list_count=:count,last_status='SUCCESS' WHERE singleton"""),
                {"n":now,"count":len(result)})
        else:
            price,as_of=result
            old=c.execute(text("SELECT quote_price,quote_as_of FROM scope3_market_internal.brapi_market_cache WHERE ticker=:t"),{"t":ticker}).one()
            if old.quote_as_of is not None and (as_of<old.quote_as_of or (as_of==old.quote_as_of and price!=old.quote_price)):
                status="STALE_OR_CONFLICT"
            else:
                c.execute(text("""UPDATE scope3_market_internal.brapi_market_cache
                    SET quote_price=:p,quote_as_of=:a,quote_fetched_at=:n,failures=0 WHERE ticker=:t"""),
                    {"p":price,"a":as_of,"n":now,"t":ticker})
            c.execute(text("UPDATE scope3_market_internal.brapi_refresh_state SET last_status=:s WHERE singleton"),{"s":status})
        c.execute(text("UPDATE scope3_market_internal.brapi_request_ledger SET outcome=:s WHERE id=:id"),{"s":status,"id":rid})
    return status

def refresh(engine,enabled=False,token=None,clock=None,transport=fetch,asset_type=None):
    if not enabled: return {"status":"DISABLED"}
    if engine.dialect.name!="postgresql": raise ValueError("PostgreSQL required")
    clock=clock or (lambda:datetime.now(timezone.utc))
    now=clock()
    reservation=reserve(engine,now,bool(token),asset_type)
    if reservation is None: return {"status":"SKIPPED_BUDGET_OR_CACHE"}
    _,endpoint,ticker=reservation
    try:
        data=transport(endpoint,ticker,token)
        fetched=clock()
        result=parse_list(data) if endpoint=="LIST" else parse_quote(data,ticker,fetched)
    except FetchError as e:
        return {"status":finish(engine,reservation,clock(),error=e)}
    except (ValueError,KeyError,TypeError,AttributeError):
        return {"status":finish(engine,reservation,clock(),error=FetchError("INVALID_RESPONSE"))}
    return {"status":finish(engine,reservation,fetched,result=result),"endpoint":endpoint,
            "records":len(result) if endpoint=="LIST" else 1,"publication_allowed":False}

def refresh_coverage(engine, asset_type, now=None):
    """Operational aggregates only; no price, ticker, vendor payload or credentials."""
    groups={"stocks":["stock","unit"],"fiis":["fii"],"etfs":["etf"]}
    if asset_type not in groups:
        raise ValueError("invalid asset type")
    from sqlalchemy import text
    now=now or datetime.now(timezone.utc)
    with engine.connect() as c:
        coverage=c.execute(text("""SELECT count(*) AS catalog,
            count(quote_as_of) AS dated, max(quote_as_of) AS latest_quote,
            max(quote_fetched_at) AS latest_fetch
            FROM scope3_market_internal.brapi_market_cache
            WHERE subtype=ANY(:types)"""),{"types":groups[asset_type]}).mappings().one()
        usage=c.execute(text("""SELECT count(*) FILTER(WHERE attempted_at>:day) AS calls_24h,
            count(*) AS calls_31d FROM scope3_market_internal.brapi_request_ledger
            WHERE attempted_at>:rolling"""),{"day":now-timedelta(days=1),"rolling":now-timedelta(days=31)}).mappings().one()
    return {"catalog":int(coverage["catalog"]),"dated":int(coverage["dated"]),
            "latest_quote":coverage["latest_quote"].isoformat() if coverage["latest_quote"] else None,
            "latest_fetch":coverage["latest_fetch"].isoformat() if coverage["latest_fetch"] else None,
            "calls_24h":int(usage["calls_24h"]),"calls_31d":int(usage["calls_31d"]),
            "daily_cap":DAILY_LIMIT,"rolling_cap":ROLLING_LIMIT}

if __name__=="__main__":
    # One documented public list request, no token, no DB writes.
    from collections import Counter
    data=fetch("LIST",None,None)
    rows=parse_list(data)
    print("[BRAPI MARKET LIST]",json.dumps({
        "returned_items":len(data["stocks"]),"supported_assets":len(rows),
        "by_subtype":dict(Counter(r["subtype"] for r in rows)),
        "with_positive_price":sum(r["price"] is not None for r in rows),
        "per_asset_quote_timestamp_verified":0,"cap_reached":len(data["stocks"])==2000,
        "publication_allowed":False}))
