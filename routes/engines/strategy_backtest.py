"""Deterministic monthly strategy backtest. Offline research core; no provider calls.

Inputs must be independently validated total-return factors (including corporate
actions and reinvestment) and dated, immutable ranking snapshots. This module
does not claim to authenticate source evidence, execute orders or reconstruct data.
"""
from dataclasses import dataclass
from datetime import date
import math

class IncompleteHistory(ValueError):
    pass

@dataclass(frozen=True)
class Snapshot:
    as_of: date
    available_on: date
    ids: tuple
    version: str
    evidence: str

def require(condition, message):
    if not condition: raise IncompleteHistory(message)

def validate_snapshot(snapshot, cutoff, version):
    require(snapshot.as_of==cutoff and snapshot.available_on<=cutoff,"Future or wrong-date snapshot")
    require(snapshot.version==version and bool(snapshot.evidence),"Model version or evidence missing")
    require(len(snapshot.ids)==10 and len(set(snapshot.ids))==10 and all(isinstance(x,str) and x for x in snapshot.ids),"Exactly ten unique historical asset identities required")

def weights(equal=False):
    return [0.1]*10 if equal else [i/55 for i in range(10,0,-1)]

def valid_factor(x):
    return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x) and x>=0

def month_index(d): return d.year*12+d.month

def simulate(dates, snapshots, monthly_factors, benchmark_factors, version,
             rebalance=False, equal=False, cost_bps=0):
    """13 month-boundary dates, 12 realized intervals; factors keyed by permanent ID.

    Selection at each cutoff uses only that cutoff snapshot. Input returns must
    represent executable next-session entries/valuation boundaries using a common
    convention; no raw close series accepted as a substitute. Turnover costs
    assessed at entry and each rebalance, not exit. No taxes modeled.
    Missing delisting proceeds must be supplied as an explicitly verified factor,
    including zero for a documented total loss. Missing data never becomes zero.
    """
    require(len(dates)==13 and all(isinstance(d,date) for d in dates),"13 monthly cutoffs required")
    require(all(month_index(b)-month_index(a)==1 and b>a for a,b in zip(dates,dates[1:])),"Consecutive monthly cutoffs required")
    require(len(monthly_factors)==12 and len(benchmark_factors)==12,"Twelve complete intervals required")
    require(all(valid_factor(x) and x>0 for x in benchmark_factors),"Invalid benchmark")
    require(isinstance(cost_bps,(int,float)) and math.isfinite(cost_bps) and 0<=cost_bps<=1000,"Invalid trading cost")
    require(dates[0] in snapshots and dates[-1] in snapshots,"Initial and final rankings required")
    initial=snapshots[dates[0]]; final=snapshots[dates[-1]]
    validate_snapshot(initial,dates[0],version);validate_snapshot(final,dates[-1],version)
    w=weights(equal); initial_weights=dict(zip(initial.ids,w))
    holdings={}; initial_growth={x:1.0 for x in initial.ids}
    nav=1.; peak=1.; max_dd=0.; benchmark_nav=1.; monthly=[]; previous=1.
    total_cost=0.
    for i in range(12):
        cutoff=dates[i]; factors=monthly_factors[i]; bm=benchmark_factors[i]
        require(isinstance(factors,dict),"Missing interval factors")
        if i==0 or rebalance:
            require(cutoff in snapshots,"Rebalance ranking missing")
            snapshot=snapshots[cutoff];validate_snapshot(snapshot,cutoff,version)
            target=dict(zip(snapshot.ids,w))
            old={k:v/nav for k,v in holdings.items()} if nav>0 else {}
            turnover=sum(abs(target.get(k,0)-old.get(k,0)) for k in set(target)|set(old))
            fee=nav*turnover*cost_bps/10000
            nav-=fee;total_cost+=fee
            holdings={k:nav*v for k,v in target.items()}
        start_weights={k:v/nav for k,v in holdings.items()} if nav>0 else {}
        for asset in set(holdings)|set(initial_growth):
            require(asset in factors and valid_factor(factors[asset]),"Missing or invalid asset total-return factor")
        hit=sum(v for k,v in start_weights.items() if factors[k]>bm)
        holdings={k:v*factors[k] for k,v in holdings.items()}
        initial_growth={k:v*factors[k] for k,v in initial_growth.items()}
        nav=sum(holdings.values());benchmark_nav*=bm
        require(math.isfinite(nav) and math.isfinite(benchmark_nav) and all(math.isfinite(v) for v in initial_growth.values()),"Nonfinite portfolio")
        period_return=nav/previous-1 if previous>0 else 0.
        peak=max(peak,nav);max_dd=max(max_dd,1-nav/peak)
        monthly.append({"month":dates[i+1].isoformat(),"return_pct":100*period_return,
                        "cumulative_pct":100*(nav-1),"benchmark_pct":100*(benchmark_nav-1),
                        "weighted_hit_pct":100*hit})
        previous=nav
    # Original cohort hit is independent of any dynamic portfolio rebalancing.
    hit_annual=100*sum(v for k,v in initial_weights.items() if initial_growth[k]>benchmark_nav)
    retention=100*sum(v for k,v in initial_weights.items() if k in final.ids)
    returns=[r["return_pct"] for r in monthly];mean=sum(returns)/12
    volatility=math.sqrt(sum((v-mean)**2 for v in returns)/11)*math.sqrt(12)
    return {"initial_ids":list(initial.ids),"initial_weights":initial_weights,
            "mode":"monthly_rebalance" if rebalance else "initial_cohort",
            "weighted_annual_hit_pct":hit_annual,"retention_pct":retention,
            "mean_monthly_hit_pct":sum(x["weighted_hit_pct"] for x in monthly)/12,
            "total_return_pct":100*(nav-1),"benchmark_return_pct":100*(benchmark_nav-1),
            "excess_return_pp":100*(nav-benchmark_nav),"max_month_end_drawdown_pct":100*max_dd,
            "annualized_monthly_volatility_pct":volatility,"cost_pct_of_initial":100*total_cost,
            "monthly":monthly,"model_version":version,"cost_bps":cost_bps,"equal_weights":equal,"status":"RESEARCH_ONLY"}

def compare(results):
    """Rank comparable complete initial-cohort runs only; caller must use same universe/benchmark."""
    require(bool(results) and all(r["mode"]=="initial_cohort" for r in results.values()),"Initial cohorts required")
    periods={tuple(m["month"] for m in r["monthly"]) for r in results.values()}
    benchmarks={tuple(m["benchmark_pct"] for m in r["monthly"]) for r in results.values()}
    require(len(periods)==1 and len(benchmarks)==1,"Incomparable periods or benchmarks")
    require(len({(r["cost_bps"],r["equal_weights"]) for r in results.values()})==1,"Incomparable cost or weighting assumptions")
    return sorted(results.items(),key=lambda x:(-x[1]["weighted_annual_hit_pct"],-x[1]["excess_return_pp"],x[1]["max_month_end_drawdown_pct"],x[0]))
