"""Explicit financial quality policies. No inferred scales or publication."""
from decimal import Decimal, InvalidOperation, localcontext

def decimal(v):
    if v is None or isinstance(v,bool): return None
    try:
        n=Decimal(str(v))
        return n if n.is_finite() else None
    except (InvalidOperation,ValueError): return None

def income_diagnostic(total,parent,minority):
    t,p,m=map(decimal,(total,parent,minority))
    if None in (t,p,m): return "MISSING_ATTRIBUTION"
    residual=t-p-m
    if t!=0 and p==m==0: return "ZERO_ATTRIBUTION"
    if abs(residual)<=max(Decimal(2000),abs(t)*Decimal(".00001")):
        return "RECONCILED_EXISTING_TOLERANCE"
    if abs(residual)<=3000: return "SMALL_RESIDUAL_REVIEW"
    return "OTHER_RESIDUAL_REVIEW"

def ratio(value,unit):
    """Canonical decimal ratio: explicit metadata only, not magnitude heuristics."""
    v=decimal(value)
    if unit not in ("DECIMAL","PERCENT_POINTS"): raise ValueError("explicit ratio unit required")
    return None if v is None else v/100 if unit=="PERCENT_POINTS" else v

def cagr(start,end,years,comparable=False):
    a,b,n=map(decimal,(start,end,years))
    if not comparable or None in (a,b,n) or min(a,b,n)<=0: return None
    with localcontext() as ctx:
        ctx.prec=34
        return (b/a)**(Decimal(1)/n)-1

def market_cap(classes,expected_classes,reference,price_date,identity_verified=False,actions_verified=False):
    """Require independently sourced share scale and complete class coverage.
    No units/ADRs counted as additional issued capital.
    """
    if not identity_verified or not actions_verified or not expected_classes or not classes: return None
    if reference>price_date: return None
    expected=set(expected_classes)
    if len(expected)!=len(expected_classes) or any(not isinstance(k,str) or not k for k in expected): return None
    seen=set()
    total=Decimal(0)
    for r in classes:
        k=r.get("class_id")
        if k not in expected or k in seen or r.get("instrument_kind")!="DIRECT_SHARE": return None
        if r.get("capital_date")!=reference or r.get("price_date")!=price_date or r.get("currency_consistent") is not True: return None
        if r.get("scale_verified") is not True or not r.get("scale_evidence"): return None
        issued,treasury,price=map(decimal,(r.get("issued"),r.get("treasury"),r.get("price")))
        scale=r.get("share_scale")
        if None in (issued,treasury,price) or scale not in ("UNIT","THOUSAND"): return None
        if issued<=0 or treasury<0 or treasury>=issued or price<=0: return None
        factor=1000 if scale=="THOUSAND" else 1
        if issued*factor!=int(issued*factor) or treasury*factor!=int(treasury*factor): return None
        total+=(issued-treasury)*factor*price
        seen.add(k)
    return total if seen==expected else None

def valuation(market_cap,debt,cash,noncontrolling_equity,preferred_financing,ebit,
              opening_capital,closing_capital,tax_rate,*,comparable=False,lease_verified=False):
    """EV/EBIT and explicitly scenario-based NOPAT/average capital.
    Negative EBIT ROIC is meaningful; EV/EBIT needs positive EV and EBIT.
    """
    keys=("ev","ev_ebit","roic_tax_scenario")
    result=dict.fromkeys(keys)
    result["publication_allowed"]=False
    if not comparable or not lease_verified: return result
    m,d,c,n,p,e,o,z,t=map(decimal,(market_cap,debt,cash,noncontrolling_equity,preferred_financing,ebit,opening_capital,closing_capital,tax_rate))
    # Preferred financing here means claims not already included in market cap or debt.
    if None not in (m,d,c,n,p) and m>0 and min(d,c,n,p)>=0:
        ev=m+d+n+p-c
        result["ev"]=ev
        if ev>0 and e is not None and e>0: result["ev_ebit"]=ev/e
    if None not in (e,o,z,t) and o>0 and z>0 and 0<=t<=1:
        result["roic_tax_scenario"]=e*(1-t)/((o+z)/2)
    return result
