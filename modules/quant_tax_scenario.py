"""Normalized tax sensitivity on synthetic adjusted-price units.

This is not a fiscal ledger of actual shares: adjusted series may embed distributions
and splits. No personal BRL amount is assumed. Stock exemption is a conditional
scenario, not a determination of entitlement. Equity ETFs only, no day trade.
"""
from math import isfinite

RATES={"stocks":.15,"fiis":.20,"etfs":.15}

def tax_due(gain,loss,kind,exempt=False):
    if kind not in RATES or (exempt and kind!="stocks"):
        raise ValueError("invalid tax scenario")
    if not all(isfinite(x) for x in (gain,loss)) or loss<0:
        raise ValueError("invalid gain or loss")
    # Conservative: do not use losses incurred in an assumed exempt month.
    if exempt:return 0.,loss
    if gain<=0:return 0.,loss-gain
    offset=min(loss,gain)
    return (gain-offset)*RATES[kind],loss-offset

def replay(market,orders,fee,kind,exempt=False):
    """Replay frozen retain-policy target orders with normalized average cost.
    Tax is reserved at sale, reducing reinvestment. No terminal liquidation.
    Every buy and sale pays the same per-side estimated operating cost.
    """
    if len(market)!=len(orders)+1 or not 0<=fee<.05:
        raise ValueError("invalid replay")
    holdings={};basis={};cash=1.;loss=0.;total_tax=0.;factors=[];taxes=[]
    valid=True
    for i,order in enumerate(orders):
        if not valid:
            factors.append(None);taxes.append(None);continue
        now=market[i]["prices"];nxt=market[i+1]["prices"]
        def px(p,t):
            v=p.get(t)
            if v is None:return None
            v=float(v)
            return v if isfinite(v) and v>0 else None
        if any(px(now,t) is None for t in holdings):
            valid=False;factors.append(None);taxes.append(None);continue
        before=cash+sum(q*px(now,t) for t,q in holdings.items())
        tax=0.
        if order is not None:
            if not order or any(not isfinite(w) or w<=0 for w in order.values()) or abs(sum(order.values())-1)>1e-8:
                valid=False;factors.append(None);taxes.append(None);continue
            if any(px(now,t) is None for t in order):
                valid=False;factors.append(None);taxes.append(None);continue
            gain=0.
            for t in list(holdings):
                if t not in order:
                    proceeds=holdings.pop(t)*px(now,t)*(1-fee)
                    gain+=proceeds-basis.pop(t)
                    cash+=proceeds
            tax,loss=tax_due(gain,loss,kind,exempt)
            cash-=tax;total_tax+=tax
            entrants={t:w for t,w in order.items() if t not in holdings}
            if entrants:
                den=sum(entrants.values())
                for t,w in entrants.items():
                    spend=cash*w/den
                    holdings[t]=spend/(1+fee)/px(now,t)
                    basis[t]=spend
                cash=0.
        elif not holdings:
            valid=False;factors.append(None);taxes.append(None);continue
        if any(px(nxt,t) is None for t in holdings):
            valid=False;factors.append(None);taxes.append(None);continue
        after=cash+sum(q*px(nxt,t) for t,q in holdings.items())
        factors.append(after/before);taxes.append(tax)
    return {"factors":factors,"tax_paid_pct_initial":total_tax*100 if valid else None,
            "taxes":taxes,"status":"ADJUSTED_UNIT_TAX_SENSITIVITY",
            "rate_pct":RATES[kind]*100,"conditional_exemption":exempt}
