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


SPLIT_RATIO_TOLERANCE = Decimal("0.000001")
AMORTIZATION_TYPES = frozenset({"amortizacao", "amortização"})
ETF_INCOME_TYPES = frozenset({"rendimento", "dividendo"})


def fii_interval_distributions(start_date, end_date, start_close, start_adj,
                               end_close, end_adj, payments, *, include_dividends=False):
    """Compute cash yields over (start_date, end_date] by ex_date.

    Keep adjusted_close as the price/split base. Only add unadjusted DIVIDENDS
    when the vendor adjustment ratio (adjusted_close / close) is invariant across
    the interval; if adj/close changed inside the interval, adjusted_close either
    already absorbed the distribution or changed share basis mid-month, so block
    cash addition to prevent double counting or split mis-scaling.
    """
    d0 = date.fromisoformat(str(start_date)[:10])
    d1 = date.fromisoformat(str(end_date)[:10])
    if d1 <= d0:
        raise ValueError("interval end must follow start")
    c0, a0 = Decimal(price(start_close)), Decimal(price(start_adj))
    c1, a1 = Decimal(price(end_close)), Decimal(price(end_adj))
    r0 = a0 / c0
    r1 = a1 / c1
    if abs(r1 / r0 - Decimal(1)) > SPLIT_RATIO_TOLERANCE:
        return {"rend_yield": 0.0, "amort_yield": 0.0, "double_count_guarded": True}
    rend = Decimal(0)
    amort = Decimal(0)
    for item in payments or ():
        if not isinstance(item, dict) or not item.get("ex_date"):
            continue
        adj_flag = item.get("adjusted")
        if not (adj_flag is False or str(adj_flag).strip().lower() == "false"):
            continue
        try:
            ex = date.fromisoformat(str(item["ex_date"])[:10])
        except ValueError:
            continue
        if not (d0 < ex <= d1):
            continue
        raw_val = item.get("value_per_share")
        if raw_val is None or isinstance(raw_val, bool):
            continue
        try:
            amount = Decimal(str(raw_val))
        except (InvalidOperation, ValueError):
            continue
        if not amount.is_finite() or amount <= 0:
            continue
        kind = str(item.get("type") or "").strip()
        if (kind.lower() in ETF_INCOME_TYPES) if include_dividends else (kind == "Rendimento"):
            rend += amount
        elif kind.lower() in AMORTIZATION_TYPES:
            amort += amount
    return {
        "rend_yield": float(rend / c0),
        "amort_yield": float(amort / c0),
        "double_count_guarded": False,
    }


def attach_fii_d1_evidence(market, calendar, assets, dividends=None, xfix_asset=None):
    """Attach FII interval distributions and XFIX11 D+1 marks without altering stock/ETF paths."""
    if not market or not calendar or calendar.get("ticker") != "IBOV":
        return market
    dividends = dividends or {}
    session_quotes = []
    for row in market:
        signal = row.get("signal_date")
        per_asset = {}
        if signal:
            for ticker, asset in (assets or {}).items():
                if not isinstance(asset, dict) or asset.get("ticker") != ticker:
                    continue
                q = execution(calendar, asset, signal)
                if q is not None:
                    per_asset[ticker] = q
            if isinstance(xfix_asset, dict) and xfix_asset.get("ticker") == "XFIX11":
                qx = execution(calendar, xfix_asset, signal)
                if qx is not None:
                    row["xfix11"] = qx["adjusted_close"]
        session_quotes.append(per_asset)
    for i in range(len(market) - 1):
        d0 = market[i].get("execution_date")
        d1 = market[i + 1].get("execution_date")
        if not d0 or not d1:
            continue
        q0 = session_quotes[i]
        q1 = session_quotes[i + 1]
        dists = {}
        for ticker in set(q0) & set(q1):
            payload = dividends.get(ticker)
            payments = payload.get("payments") if isinstance(payload, dict) else None
            dists[ticker] = fii_interval_distributions(
                d0, d1,
                q0[ticker]["close"], q0[ticker]["adjusted_close"],
                q1[ticker]["close"], q1[ticker]["adjusted_close"],
                payments,
            )
        market[i]["distributions"] = dists
    return market


def attach_fii_proxy_evidence(market, monthly_prices=None, dividends=None, xfix_monthly=None):
    """Attach FII interval distributions and XFIX11 month-end marks in proxy mode."""
    if not market:
        return market
    monthly_prices = monthly_prices or {}
    dividends = dividends or {}
    def index_monthly(payload, expected_ticker=None):
        if not isinstance(payload, dict):
            return {}
        if expected_ticker and payload.get("ticker") != expected_ticker:
            return {}
        out = {}
        for item in payload.get("monthly") or ():
            if not isinstance(item, dict) or not item.get("date"):
                continue
            try:
                day = str(item["date"])[:10]
                date.fromisoformat(day)
                out[day] = {"close": price(item.get("close")), "adjusted_close": price(item.get("adjusted_close"))}
            except ValueError:
                continue
        return out
    indexed = {t: index_monthly(p, t) for t, p in monthly_prices.items()}
    xfix_idx = index_monthly(xfix_monthly, "XFIX11")
    for row in market:
        vday = str(row.get("valuation_date") or "")[:10]
        if vday and vday in xfix_idx:
            row["xfix11"] = xfix_idx[vday]["adjusted_close"]
    for i in range(len(market) - 1):
        d0 = str(market[i].get("valuation_date") or "")[:10]
        d1 = str(market[i + 1].get("valuation_date") or "")[:10]
        if not d0 or not d1 or d1 <= d0:
            continue
        dists = {}
        for ticker, series in indexed.items():
            if d0 in series and d1 in series:
                payload = dividends.get(ticker)
                payments = payload.get("payments") if isinstance(payload, dict) else None
                dists[ticker] = fii_interval_distributions(
                    d0, d1,
                    series[d0]["close"], series[d0]["adjusted_close"],
                    series[d1]["close"], series[d1]["adjusted_close"],
                    payments,
                )
        market[i]["distributions"] = dists
    return market


def attach_etf_d1_evidence(market, calendar, assets, dividends=None):
    """Attach unadjusted ETF cash distributions (e.g. NDIV11) over D+1 intervals with double-count guard."""
    if not market or not calendar or calendar.get("ticker") != "IBOV":
        return market
    dividends = dividends or {}
    session_quotes = []
    for row in market:
        signal = row.get("signal_date")
        per_asset = {}
        if signal:
            for ticker, asset in (assets or {}).items():
                if not isinstance(asset, dict) or asset.get("ticker") != ticker:
                    continue
                q = execution(calendar, asset, signal)
                if q is not None:
                    per_asset[ticker] = q
        session_quotes.append(per_asset)
    for i in range(len(market) - 1):
        d0 = market[i].get("execution_date")
        d1 = market[i + 1].get("execution_date")
        if not d0 or not d1:
            continue
        q0 = session_quotes[i]
        q1 = session_quotes[i + 1]
        dists = {}
        for ticker in set(q0) & set(q1):
            payload = dividends.get(ticker)
            payments = payload.get("payments") if isinstance(payload, dict) else None
            dists[ticker] = fii_interval_distributions(
                d0, d1,
                q0[ticker]["close"], q0[ticker]["adjusted_close"],
                q1[ticker]["close"], q1[ticker]["adjusted_close"],
                payments,
                include_dividends=True,
            )
        market[i]["distributions"] = dists
    return market


def attach_etf_proxy_evidence(market, monthly_prices=None, dividends=None):
    """Attach unadjusted ETF cash distributions over month-end intervals in proxy mode."""
    if not market:
        return market
    monthly_prices = monthly_prices or {}
    dividends = dividends or {}
    indexed = {}
    for ticker, payload in monthly_prices.items():
        if not isinstance(payload, dict) or payload.get("ticker") != ticker:
            continue
        series = {}
        for item in payload.get("monthly") or ():
            if not isinstance(item, dict) or not item.get("date"):
                continue
            try:
                day = str(item["date"])[:10]
                date.fromisoformat(day)
                series[day] = {"close": price(item.get("close")), "adjusted_close": price(item.get("adjusted_close"))}
            except ValueError:
                continue
        indexed[ticker] = series
    for i in range(len(market) - 1):
        d0 = str(market[i].get("valuation_date") or "")[:10]
        d1 = str(market[i + 1].get("valuation_date") or "")[:10]
        if not d0 or not d1 or d1 <= d0:
            continue
        dists = {}
        for ticker, series in indexed.items():
            if d0 in series and d1 in series:
                payload = dividends.get(ticker)
                payments = payload.get("payments") if isinstance(payload, dict) else None
                dists[ticker] = fii_interval_distributions(
                    d0, d1,
                    series[d0]["close"], series[d0]["adjusted_close"],
                    series[d1]["close"], series[d1]["adjusted_close"],
                    payments,
                    include_dividends=True,
                )
        market[i]["distributions"] = dists
    return market
