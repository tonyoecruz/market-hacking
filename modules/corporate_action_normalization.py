"""Convert explicitly reviewed CVM document evidence into gross return inputs."""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import re
from modules.total_return_engine import DailyObservation, daily_factors

CASH={"DIVIDEND","JCP","AMORTIZATION"}
SHARES={"SPLIT","REVERSE_SPLIT","BONUS"}

def _date(v):
    if type(v) is date:
        return v
    return date.fromisoformat(v)

def _number(v):
    if isinstance(v,bool):
        raise ValueError("Boolean is not a financial amount")
    try:
        x=Decimal(str(v))
    except InvalidOperation as exc:
        raise ValueError("Invalid financial amount") from exc
    if not x.is_finite():
        raise ValueError("Nonfinite amount")
    return x

def normalize_reviewed(candidate, event, document_bytes):
    """Do not extract amounts from titles. Require reviewed document and exact ISIN."""
    if event.get("reviewed") is not True or not isinstance(document_bytes,bytes) or not document_bytes:
        raise ValueError("Reviewed original document required")
    if candidate.get("event_verified") is not False:
        raise ValueError("Expected original candidate evidence")
    for key in ("protocol","version","source_digest"):
        if not candidate.get(key) or event.get(key)!=candidate[key]:
            raise ValueError("Candidate identity mismatch")
    if not re.fullmatch("[0-9a-f]{64}",candidate["source_digest"]):
        raise ValueError("Invalid source digest")
    isin=event["isin"]
    if not re.fullmatch("[A-Z]{2}[A-Z0-9]{9}[0-9]",isin) or event.get("identity_verified") is not True:
        raise ValueError("Reviewed security identity required")
    kind=event["event_type"]
    ex,ann=_date(event["ex_date"]),_date(event["announced_on"])
    payment=_date(event["payment_date"]) if event.get("payment_date") else None
    if ann>ex or _date(candidate["delivery_date"])>ex or (payment and payment<ex) or event.get("currency")!="BRL":
        raise ValueError("Unverified chronology or currency")
    reviewed=datetime.fromisoformat(event["reviewed_at"])
    if reviewed.tzinfo is None or reviewed.date()<_date(candidate["delivery_date"]):
        raise ValueError("Invalid review timestamp")
    cash=ratio=None
    if kind in CASH:
        if event.get("new_units_per_old_unit") is not None:
            raise ValueError("Unexpected split ratio")
        cash=_number(event["cash_per_old_unit"])
        if cash<=0:
            raise ValueError("Nonpositive cash")
    elif kind in SHARES:
        if event.get("cash_per_old_unit") is not None:
            raise ValueError("Unexpected cash")
        ratio=_number(event["new_units_per_old_unit"])
        if ratio<=0 or (kind in ("SPLIT","BONUS") and ratio<=1) or (kind=="REVERSE_SPLIT" and ratio>=1):
            raise ValueError("Invalid share ratio")
    else:
        raise ValueError("Unsupported event type")
    digest=sha256(document_bytes).hexdigest()
    if event.get("document_digest")!=digest:
        raise ValueError("Reviewed document digest mismatch")
    canonical=[isin,kind,ex.isoformat(),str(cash.normalize()) if cash is not None else None,
               str(ratio.normalize()) if ratio is not None else None]
    event_id=sha256(json.dumps(canonical,separators=(",",":")).encode()).hexdigest()
    return dict(event_id=event_id,isin=isin,event_type=kind,ex_date=ex.isoformat(),
                announced_on=ann.isoformat(),payment_date=payment.isoformat() if payment else None,
                currency="BRL",cash_per_old_unit=str(cash) if cash is not None else None,
                new_units_per_old_unit=str(ratio) if ratio is not None else None,
                protocol=candidate["protocol"],version=candidate["version"],source_digest=candidate["source_digest"],
                document_digest=digest,reviewed_at=event["reviewed_at"],publication_allowed=False)

def build_daily_factors(isin, closes, events, sessions, covered_sessions):
    """Only independently attested complete event coverage; ambiguous same-day events block."""
    days=list(sessions)
    if set(covered_sessions)!=set(days) or set(closes)!=set(days):
        raise ValueError("Incomplete price or corporate action coverage")
    byday={}
    seen=set()
    for event in events:
        if event["isin"]!=isin:
            raise ValueError("Mixed security identity")
        day=_date(event["ex_date"])
        if day not in days or day in byday or event["event_id"] in seen:
            raise ValueError("Ambiguous or duplicate event")
        if event.get("publication_allowed") is not False or not re.fullmatch("[0-9a-f]{64}",event["document_digest"]):
            raise ValueError("Missing reviewed evidence")
        seen.add(event["event_id"])
        byday[day]=event
    result=[]
    for day in days:
        e=byday.get(day)
        cash=Decimal(0); ratio=Decimal(1)
        if e:
            kind=e["event_type"]
            if kind in CASH: cash=_number(e["cash_per_old_unit"])
            elif kind in SHARES: ratio=_number(e["new_units_per_old_unit"])
            else: raise ValueError("Unsupported event")
        result.append(DailyObservation(day,_number(closes[day]),cash,ratio,True,"BRL"))
    return daily_factors(result,days,"BRL")

def persist_reviewed(engine, event, document_bytes):
    """Explicit transactional write; fetch original candidate from the private DB.
    An identical retry is accepted; conflicting evidence is rejected. No event
    is published and no candidate is silently upgraded from a title alone.
    """
    from sqlalchemy import text
    fields=("event_id","isin","event_type","ex_date","announced_on","payment_date",
            "currency","cash_per_old_unit","new_units_per_old_unit","protocol",
            "version","source_digest","document_digest","reviewed_at","publication_allowed")
    types={"ex_date":"date","announced_on":"date","payment_date":"date",
           "cash_per_old_unit":"numeric","new_units_per_old_unit":"numeric",
           "reviewed_at":"timestamptz","publication_allowed":"boolean"}
    def param(k):
        return f"CAST(:{k} AS {types[k]})" if k in types else f":{k}"
    with engine.begin() as c:
        candidate=c.execute(text("""
            SELECT protocol,version,source_digest,delivery_date,event_verified
            FROM scope3_market_internal.cvm_ipe_event_candidates
            WHERE protocol=:protocol AND version=:version AND source_digest=:source_digest
            FOR SHARE
        """),{k:event[k] for k in ("protocol","version","source_digest")}).mappings().one_or_none()
        if candidate is None:
            raise ValueError("Original CVM candidate not found")
        normalized=normalize_reviewed(candidate,event,document_bytes)
        inserted=c.execute(text(
            "INSERT INTO scope3_market_internal.verified_corporate_actions ("+",".join(fields)+") "
            "VALUES ("+",".join(param(k) for k in fields)+") ON CONFLICT (event_id) DO NOTHING"
        ),normalized).rowcount
        match=c.execute(text(
            "SELECT count(*) FROM scope3_market_internal.verified_corporate_actions WHERE "+
            " AND ".join(f"{k} IS NOT DISTINCT FROM {param(k)}" for k in fields)
        ),normalized).scalar()
        if match!=1:
            raise ValueError("Conflicting reviewed corporate action")
        return {"event_id":normalized["event_id"],"inserted":inserted==1,
                "publication_allowed":False}
