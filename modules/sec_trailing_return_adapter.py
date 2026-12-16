"""Point-in-time SEC fund return evidence; never assume trading currency or price returns."""
from datetime import date
from decimal import Decimal, InvalidOperation
import hashlib,json,re

def _month_index(d):
    return d.year*12+d.month

def _day(v):
    return v if type(v) is date else date.fromisoformat(v)

def select_window(rows, series_id, class_id, ticker, cutoff, *, max_age_days=120):
    """Select only already available, consecutive 12-month evidence for exact class."""
    valid=[]
    for row in rows:
        if (row["series_id"],row["class_id"],row["ticker"])!=(series_id,class_id,ticker):
            continue
        start,end,available=(_day(row[k]) for k in ("start_month","end_month","available_on"))
        if available>cutoff or end>cutoff or (cutoff-end).days>max_age_days:
            continue
        if (start.day!=1 or end.day!=1 or _month_index(end)-_month_index(start)!=11
                or available<=end or row.get("publication_allowed") is not False
                or row.get("return_basis")!="SEC_NPORT_FUND_REPORTED"):
            raise ValueError("Invalid SEC annual window")
        try:
            factors=[Decimal(str(x)) for x in row["monthly_factors"]]
            declared=Decimal(str(row["trailing_return"]))
        except (InvalidOperation,TypeError,ValueError) as exc:
            raise ValueError("Invalid SEC return") from exc
        if len(factors)!=12 or any(not f.is_finite() or f<=0 for f in factors):
            raise ValueError("Incomplete SEC factors")
        product=Decimal(1)
        for factor in factors:
            product*=factor
        if not declared.is_finite() or abs(product-1-declared)>Decimal("0.00000001"):
            raise ValueError("Inconsistent annual SEC return")
        evidence=dict(series_id=series_id,class_id=class_id,ticker=ticker,
                      start_month=start.isoformat(),end_month=end.isoformat(),
                      available_on=available.isoformat(),return_basis=row["return_basis"],
                      currency=row.get("currency"),trailing_return=str(product-1),
                      monthly_factors=[str(f) for f in factors],publication_allowed=False)
        evidence["derived_digest"]=hashlib.sha256(json.dumps(evidence,sort_keys=True,separators=(",",":")).encode()).hexdigest()
        valid.append((end,evidence))
    if not valid:
        return None
    latest=max(x[0] for x in valid)
    winners=[e for end,e in valid if end==latest]
    if len({e["derived_digest"] for e in winners})!=1:
        raise ValueError("Conflicting SEC annual windows")
    return winners[0]

def attach_sec_evidence(frame, rows, cutoff):
    """Research metadata only. Runner's tradable return metric stays independently verified."""
    required={"series_id","class_id","ticker"}
    if not required.issubset(frame.columns):
        raise ValueError("Exact SEC identity required")
    result=frame.copy()
    indexed={}
    for row in rows:
        indexed.setdefault((row["series_id"],row["class_id"],row["ticker"]),[]).append(row)
    evidence=[select_window(indexed.get((r.series_id,r.class_id,r.ticker),[]),
                              r.series_id,r.class_id,r.ticker,cutoff)
              for r in result.itertuples(index=False)]
    result["sec_fund_reported_evidence"]=evidence
    return result
