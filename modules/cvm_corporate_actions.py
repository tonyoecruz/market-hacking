"""Internal evidence only. Never infer an event from a share-count change."""
from decimal import Decimal, InvalidOperation
from datetime import date, datetime
import re
from fractions import Fraction
from hashlib import sha256
import json

def parse_fre_reference(value):
    """Accept full unambiguous ISO or Brazilian day/month/year dates.
    Never turn a year-only reference into an invented accounting date.
    """
    value=str(value or "").strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}",value):return date.fromisoformat(value)
        if re.fullmatch(r"\d{2}/\d{2}/\d{4}",value):return datetime.strptime(value,"%d/%m/%Y").date()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d+)?",value):return datetime.fromisoformat(value).date()
    except ValueError:pass
    return None

def quantities(values):
    try:
        if len(values)!=3 or any(isinstance(x,bool) for x in values):return None
        a,b,t=(Decimal(str(x)) for x in values)
        if any(not x.is_finite() or x<0 or x!=x.to_integral_value() for x in (a,b,t)):return None
        return (a,b,t) if a+b==t and t>0 else None
    except (TypeError,ValueError,InvalidOperation):return None

def reconcile_scale(raw,fre,*,same_date,paid_in):
    """Exact issued capital, same reference date and confirmed paid-in type only."""
    a,b=quantities(raw),quantities(fre)
    if not same_date or not paid_in or a is None or b is None:
        return {"status":"REVIEW","factor":None,"publication_allowed":False}
    matches=[k for k in (1,1000) if tuple(x*k for x in a)==b]
    return {"status":"EXACT_SCALE_CANDIDATE" if len(matches)==1 else "MISMATCH","factor":matches[0] if len(matches)==1 else None,"publication_allowed":False}

def class_reconciliation(preferred,classes):
    """Class names are not ticker mappings. Duplicate or missing classes block."""
    try:
        values=[(str(k).strip(),Decimal(str(v))) for k,v in classes]
        expected=Decimal(str(preferred))
        valid=(expected.is_finite() and expected>=0 and expected==expected.to_integral_value()
               and len({k for k,v in values})==len(values)
               and all(k and v.is_finite() and v>=0 and v==v.to_integral_value() for k,v in values)
               and sum((v for k,v in values),Decimal(0))==expected)
        return bool(valid)
    except (TypeError,ValueError,InvalidOperation):return False

def adjustment_candidate(events,start,end,security_id,*,coverage_verified=False):
    """Ratio of new shares to old shares, only for explicitly reviewed split/grouping.
    Do not use for dividends, capital increases or buybacks. No inferred coverage.
    """
    if not coverage_verified or not isinstance(start,date) or not isinstance(end,date) or start>=end or not security_id:return None
    factor=Fraction(1);seen=set();trace=[]
    for e in sorted(events,key=lambda e:e["effective_date"]):
        if not start<e["effective_date"]<=end:continue
        if e.get("security_id")!=security_id:continue
        if (e.get("kind") not in ("SPLIT","REVERSE_SPLIT") or e.get("reviewed") is not True or not e.get("document_id") or not str(e.get("source_url","")).startswith("https://") or not e.get("event_id") or e["event_id"] in seen):return None
        n,d=e.get("new_shares"),e.get("old_shares")
        if type(n) is not int or type(d) is not int or min(n,d)<=0:return None
        if (e["kind"]=="SPLIT" and n<=d) or (e["kind"]=="REVERSE_SPLIT" and n>=d):return None
        seen.add(e["event_id"]);factor*=Fraction(n,d)
        trace.append({k:str(e[k]) for k in ("event_id","document_id","source_url","effective_date","kind","new_shares","old_shares")})
    digest=sha256(json.dumps(trace,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return {"factor_numerator":factor.numerator,"factor_denominator":factor.denominator,"trace":trace,"trace_sha256":digest,"publication_allowed":False}
