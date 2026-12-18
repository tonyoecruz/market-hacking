"""Compact daily evidence for next-session execution.
A provider IBOV calendar is a reference, not independently certified B3 calendar.
Never substitute the nearest traded price for the required execution day.
"""
from datetime import date
from decimal import Decimal, InvalidOperation

def price(value):
    if isinstance(value,bool) or value is None:raise ValueError("invalid close")
    try:v=Decimal(str(value))
    except (InvalidOperation,ValueError):raise ValueError("invalid close") from None
    if not v.is_finite() or v<=0:raise ValueError("invalid close")
    return str(v)

def compact(payload,ticker,start,today):
    if payload.get("ticker")!=ticker or not isinstance(payload.get("prices"),list):
        raise ValueError("history identity mismatch")
    if start.day!=1 or start>today:raise ValueError("request must start at month boundary")
    seen=set();months={}
    for r in payload["prices"]:
        d=date.fromisoformat(r["trade_date"])
        if d in seen or not start<=d<=today:raise ValueError("history date mismatch")
        seen.add(d)
        close=price(r.get("close"));adj=price(r.get("adjusted_close"))
        volume=r.get("traded_amount")
        liquid=False
        if volume is not None and not isinstance(volume,bool):
            try:
                amount=Decimal(str(volume))
                liquid=amount.is_finite() and amount>0
            except InvalidOperation:pass
        row={"date":d.isoformat(),"close":close,"adjusted_close":adj,"traded":liquid}
        key=d.isoformat()[:7]
        item=months.setdefault(key,{"first":row,"last":row,"sessions":0})
        item["sessions"]+=1
        if row["date"]<item["first"]["date"]:item["first"]=row
        if row["date"]>item["last"]["date"]:item["last"]=row
    if not seen:raise ValueError("empty history")
    return {"ticker":ticker,"currency":"BRL","requested_start":start.isoformat(),
            "last_observed":max(seen).isoformat(),"basis":"PROVIDER_DAILY_CLOSE_UNVERIFIED",
            "months":months,**({"sessions":sorted(d.isoformat() for d in seen)} if ticker=="IBOV" else {})}

def next_month(month):
    y,m=map(int,month.split("-"))
    return f"{y+int(m==12):04d}-{1 if m==12 else m+1:02d}"

def execution(calendar,asset,signal_date):
    """Require the actual first calendar session strictly after the month-end signal.
    Missing or non-traded asset price blocks execution; no same-day fallback.
    """
    if calendar.get("ticker")!="IBOV" or asset.get("ticker")=="IBOV":
        raise ValueError("invalid calendar or asset")
    d=date.fromisoformat(signal_date)
    key=d.isoformat()[:7];nxt=next_month(key)
    month=calendar.get("months",{}).get(key)
    following=calendar.get("months",{}).get(nxt)
    if not month or not following or month["last"]["date"]!=signal_date:
        return None
    day=following["first"]["date"]
    if date.fromisoformat(day)<=d:raise ValueError("execution precedes signal")
    quote=asset.get("months",{}).get(nxt,{}).get("first")
    if not quote or quote["date"]!=day or quote["traded"] is not True:return None
    return {"signal_date":signal_date,"execution_date":day,"close":price(quote["close"]),
            "adjusted_close":price(quote["adjusted_close"]),
            "status":"D1_PROVIDER_SESSION_MATCH",
            "independently_certified":False}


def build_market(calendar,assets,signal_dates,rates):
    """Construct common next-session close boundaries and matched CDI intervals.
    Dates retain the signal month for rank lookup; execution dates are explicit.
    No asset-specific nearest quote, no synthesized cash factors.
    """
    if not calendar or calendar.get("ticker")!="IBOV":
        return []
    sessions=set(calendar.get("sessions",[]))
    if not sessions:
        return []
    out=[]
    for signal in signal_dates:
        key=signal[:7];following=next_month(key)
        a=calendar["months"].get(key);b=calendar["months"].get(following)
        if not a or not b or a["last"]["date"]!=signal:
            continue
        d=b["first"]["date"]
        if d<=signal or min((s for s in sessions if s>signal),default=None)!=d:
            continue
        quotes={}
        for ticker,asset in assets.items():
            if asset.get("ticker")!=ticker:
                continue
            q=execution(calendar,asset,signal)
            if q is not None:
                quotes[ticker]=q["adjusted_close"]
        factor=None
        if out:
            prev=out[-1]["execution_date"]
            days={s for s in sessions if prev<s<=d}
            if days and days<=rates.keys():
                factor=Decimal(1)
                for day in sorted(k for k in rates if prev<k<=d):
                    v=Decimal(str(rates[day]))
                    if not v.is_finite() or v<=-100:raise ValueError("invalid CDI")
                    factor*=1+v/100
        out.append({"month":key,"signal_date":signal,"execution_date":d,
            "ibov":price(b["first"]["close"]),"prices":quotes,"cdi_factor":factor})
    return out
