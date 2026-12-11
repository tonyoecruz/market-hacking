"""Shadow diagnostics: reported basic EPS is not closing-share EPS."""
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from datetime import date
from .cvm_corporate_actions import adjustment_candidate

def finite(value):
    try:
        if isinstance(value,bool) or value is None:return None
        n=Decimal(str(value))
        return n if n.is_finite() else None
    except (InvalidOperation,ValueError,TypeError):return None

def reconcile_reported_eps(income,reported,closing_shares,*,single_class,matched_period,scale_candidate):
    n,e,s=map(finite,(income,reported,closing_shares))
    result={"status":"REVIEW","implied_weighted_shares":None,"closing_share_eps":None,"publication_allowed":False}
    if not single_class or not matched_period or scale_candidate not in (1,1000) or None in (n,e,s) or s<=0:return result
    if e==0:
        result["status"]="ZERO_REPORTED_EPS";return result
    if n==0 or (n>0)!=(e>0):
        result["status"]="SIGN_OR_SCOPE_REVIEW";return result
    implied=n/e
    proxy=n/(s*scale_candidate)
    result.update(implied_weighted_shares=str(implied),closing_share_eps=str(proxy))
    result["status"]="CLOSING_PROXY_CLOSE" if abs(proxy-e)<=max(Decimal("0.005"),abs(e)*Decimal("0.001")) else "WEIGHTING_OR_SCOPE_REVIEW"
    return result

def historical_preview(price,shares,events,start,end,security_id,*,coverage_verified=False):
    p,s=map(finite,(price,shares))
    if p is None or s is None or p<=0 or s<=0:return None
    a=adjustment_candidate(events,start,end,security_id,coverage_verified=coverage_verified)
    if a is None:return None
    ratio=Fraction(a["factor_numerator"],a["factor_denominator"])
    price_adjusted=Fraction(p)/ratio
    shares_adjusted=Fraction(s)*ratio
    return {"price_fraction":[price_adjusted.numerator,price_adjusted.denominator],"shares_fraction":[shares_adjusted.numerator,shares_adjusted.denominator],"evidence":a,"publication_allowed":False}
