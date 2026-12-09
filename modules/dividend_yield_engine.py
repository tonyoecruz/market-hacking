"""Private dividend history and gross trailing-12-month payment-date yield.

Authorized normalized deliveries only. The delivery must attest coverage,
actual payment dates and corporate-action adjustments. No public-site scraping.
"""
import hashlib
import json
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from zoneinfo import ZoneInfo

MAX_BYTES=8*1024*1024
SOURCE_TYPES={"B3_AUTHORIZED","LICENSED_PROVIDER","VERIFIED_ISSUER"}
CASH_TYPES={"stocks":{"DIVIDEND","JCP"},"fiis":{"RENDIMENTO"}}
ALL_TYPES={"DIVIDEND","JCP","RENDIMENTO","AMORTIZATION","OTHER"}
STATUSES={"PAID","ANNOUNCED","CANCELLED","UNVERIFIED"}

def day(v):
    if not isinstance(v,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",v):
        raise ValueError("ISO date required")
    return date.fromisoformat(v)

def number(v):
    if not isinstance(v,(str,int,Decimal)) or isinstance(v,bool):
        raise ValueError("decimal string required")
    try:
        n=Decimal(v)
    except InvalidOperation:
        raise ValueError("invalid decimal") from None
    if not n.is_finite() or abs(n)>Decimal("1000000000000"):
        raise ValueError("invalid amount")
    return n

def year_before(d):
    try:
        return d.replace(year=d.year-1)
    except ValueError:
        return d.replace(year=d.year-1,day=28)

def identifier(value):
    if not isinstance(value,str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}",value):
        raise ValueError("invalid identifier")
    return value

def compute_snapshot(record, quote):
    """Quote is an independently stored unadjusted B3 closing price.
    Monetary events must supply gross amounts on the current-share basis.
    """
    isin=record["isin"]
    ticker=record["ticker"]
    kind=record["asset_type"]
    if kind not in CASH_TYPES or not re.fullmatch(r"BR[A-Z0-9]{9}[0-9]",isin) or not re.fullmatch(r"[A-Z0-9]{4,12}",ticker):
        raise ValueError("invalid asset identity")
    as_of=day(record["as_of"])
    start=year_before(as_of)
    provider=identifier(record["provider"])
    source=record["source"]
    if source not in SOURCE_TYPES or record.get("currency")!="BRL":
        raise ValueError("authorized BRL source required")
    identifier(record["delivery_id"])
    coverage_start=day(record["coverage_start"])
    coverage_end=day(record["coverage_end"])
    if coverage_start>coverage_end or coverage_end>as_of:
        raise ValueError("invalid coverage dates")
    coverage=(record.get("coverage_complete") is True and
              coverage_start<=start and coverage_end==as_of)
    reasons=[]
    if not coverage: reasons.append("INCOMPLETE_COVERAGE")
    if record.get("corporate_actions_verified") is not True:
        reasons.append("SHARE_BASIS_UNVERIFIED")
    if record.get("identity_verified") is not True:
        reasons.append("IDENTITY_UNVERIFIED")
    quote_price=None
    if quote and (quote.get("ticker"),quote.get("isin"),quote.get("trading_date"))==(ticker,isin,as_of.isoformat()):
        quote_price=number(quote["close_price"])
        if quote_price<=0: quote_price=None
    if quote_price is None: reasons.append("PRICE_UNAVAILABLE")
    events={}
    for e in record["events"]:
        event_id=identifier(e["event_id"])
        if event_id in events:
            raise ValueError("duplicate event identity in delivery")
        events[event_id]=e
        if e["type"] not in ALL_TYPES or e["status"] not in STATUSES or e.get("isin")!=isin:
            raise ValueError("invalid event identity/status")
        if e.get("currency")!="BRL":
            raise ValueError("event currency mismatch")
        if e.get("payment_date") is not None: day(e["payment_date"])
        if e.get("ex_date") is not None: day(e["ex_date"])
        if e.get("gross_amount") is not None and number(e["gross_amount"])<0:
            raise ValueError("negative gross amount")
        if e.get("amount_on_current_share_basis") is not None and number(e["amount_on_current_share_basis"])<0:
            raise ValueError("negative adjusted amount")
    total=Decimal(0)
    paid_count=0
    amortization_count=0
    for e in events.values():
        if e["status"]=="CANCELLED": continue
        payment=day(e["payment_date"]) if e.get("payment_date") else None
        if e["type"]=="AMORTIZATION":
            amortization_count+=1
            continue
        if e["type"] not in CASH_TYPES[kind]:
            # Cash of uncertain classification could affect coverage.
            if payment is None or start<payment<=as_of:
                reasons.append("EVENT_CLASSIFICATION_REVIEW")
            continue
        if payment is not None and not (start<payment<=as_of): continue
        if e["status"]!="PAID" or e.get("payment_date_verified") is not True or payment is None:
            reasons.append("PAYMENT_UNVERIFIED")
            continue
        if e.get("gross_amount") is None or e.get("amount_on_current_share_basis") is None or e.get("share_basis_verified") is not True:
            reasons.append("EVENT_AMOUNT_UNVERIFIED")
            continue
        amount=number(e["amount_on_current_share_basis"])
        if amount<=0:
            reasons.append("EVENT_AMOUNT_UNVERIFIED")
            continue
        total+=amount
        paid_count+=1
    reasons=sorted(set(reasons))
    with localcontext() as ctx:
        ctx.prec=38
        dy=total/quote_price if not reasons else None
    return {"ticker":ticker,"isin":isin,"asset_type":kind,"as_of":as_of.isoformat(),
            "provider":provider,"source":source,"coverage_start":coverage_start.isoformat(),
            "coverage_end":coverage_end.isoformat(),"window_start_exclusive":start.isoformat(),
            "gross_cash_per_current_share_ttm":str(total) if not reasons else None,
            "verified_partial_cash":str(total),"paid_event_count":paid_count,
            "amortization_event_count":amortization_count,
            "close_price":str(quote_price) if quote_price is not None else None,
            "dy_ttm":str(dy) if dy is not None else None,"status":"COMPLETE" if not reasons else "REVIEW",
            "reasons":reasons,"publication_allowed":False}

def persist_delivery(engine, delivery, as_of=None):
    """Atomic private full snapshots, one provider per calculation.
    No implicit combination across providers. Preserve all announced/cancelled events.
    """
    from sqlalchemy import text
    today=as_of or datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    if engine.dialect.name!="postgresql" or not isinstance(delivery,list) or not delivery:
        raise ValueError("nonempty PostgreSQL delivery required")
    keys=set()
    counts={"written":0,"complete":0,"review":0}
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(731029455)"))
        for record in delivery:
            ref=day(record["as_of"])
            if ref>=today: raise ValueError("only prior-day closing prices accepted")
            key=(record["provider"],record["isin"],record["as_of"],record["delivery_id"])
            if key in keys: raise ValueError("duplicate snapshot identity")
            keys.add(key)
            q=conn.execute(text("""SELECT ticker,isin,trading_date,close_price FROM
              scope3_market_internal.b3_history_quotes WHERE trading_date=:d AND ticker=:t AND isin=:i"""),
              {"d":ref,"t":record["ticker"],"i":record["isin"]}).mappings().first()
            quote=dict(q,trading_date=q["trading_date"].isoformat()) if q else None
            result=compute_snapshot(record,quote)
            payload=json.dumps(record,sort_keys=True,separators=(",",":"),allow_nan=False)
            digest=hashlib.sha256(payload.encode()).hexdigest()
            old=conn.execute(text("""SELECT delivery_sha256,result FROM scope3_market_internal.dividend_history_snapshots
                WHERE provider=:p AND isin=:i AND as_of=:d AND delivery_id=:id"""),
                {"p":key[0],"i":key[1],"d":ref,"id":key[3]}).mappings().first()
            if old is not None:
                if old["delivery_sha256"]!=digest: raise ValueError("changed immutable delivery")
                # The same delivery may be recalculated when the matching closing quote arrives.
                if old["result"] != result:
                    conn.execute(text("""UPDATE scope3_market_internal.dividend_history_snapshots
                      SET result=CAST(:result AS jsonb),dy_ttm=:dy,status=:status
                      WHERE provider=:p AND isin=:i AND as_of=:d AND delivery_id=:id"""),
                      {"result":json.dumps(result),"dy":result["dy_ttm"],"status":result["status"],
                       "p":key[0],"i":key[1],"d":ref,"id":key[3]})
                    counts["recalculated"]=counts.get("recalculated",0)+1
                continue
            conn.execute(text("""INSERT INTO scope3_market_internal.dividend_history_snapshots
                (provider,isin,as_of,delivery_id,delivery_sha256,ticker,asset_type,payload,result,dy_ttm,status)
                VALUES (:p,:i,:d,:id,:sha,:ticker,:kind,CAST(:payload AS jsonb),CAST(:result AS jsonb),:dy,:status)"""),
                {"p":key[0],"i":key[1],"d":ref,"id":key[3],"sha":digest,
                 "ticker":record["ticker"],"kind":record["asset_type"],"payload":payload,
                 "result":json.dumps(result),"dy":result["dy_ttm"],"status":result["status"]})
            counts["written"]+=1
            counts["complete" if result["status"]=="COMPLETE" else "review"]+=1
    return dict(counts,publication_allowed=False)

def import_manifest(engine, path, as_of=None):
    path=Path(path).resolve()
    if path.stat().st_size>65536: raise ValueError("manifest too large")
    m=json.loads(path.read_text(encoding="utf-8"))
    name=m["filename"]
    if not isinstance(name,str) or Path(name).name!=name:
        raise ValueError("invalid delivery path")
    target=(path.parent/name).resolve()
    if target.parent!=path.parent or target.stat().st_size>MAX_BYTES:
        raise ValueError("invalid delivery path or size")
    raw=target.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=m["sha256"]:
        raise ValueError("delivery checksum mismatch")
    return persist_delivery(engine,json.loads(raw),as_of)

def refresh_if_configured(db, enabled=False, manifest_path=None):
    if not enabled: return "SKIPPED: dividend intake disabled"
    if not manifest_path: raise ValueError("authorized dividend manifest required")
    return "SUCCESS: "+json.dumps(import_manifest(db.engine,manifest_path),sort_keys=True)
