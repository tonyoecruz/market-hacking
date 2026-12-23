"""Quantitative comparison using monthly research ranks, not certified execution.
No currency notional, no future returns in selection. All fees per traded side.
"""
from pathlib import Path
from datetime import date
from math import prod,sqrt,isfinite
from statistics import mean,stdev

ROOT=Path(__file__).resolve().parents[1]/"database/sql"
MODELS={
 "stocks":("planilha:magic","planilha:graham","planilha:magic_lucros","planilha:baratas","planilha:solidas","planilha:mix","planilha:dividendos","teorico:greenblatt","teorico:valor","teorico:rentabilidade","teorico:graham","teorico:bazin","teorico:dividendos","teorico:gordon","teorico:small_caps","teorico:crescimento","estrategia_ia"),
 "fiis":("bazin_fii","desconto_patrimonial","magic_fii","renda_constante","qualidade_premium","estrategia_ia"),
 "etfs":("boglehead","sharpe","momentum","renda_etf","estrategia_ia")
}
CONFIGS=[(f,p) for f in (1,3,12) for p in ("reset","retain")]
FEE=.0003
TRAIN=6
def positive(x):
    try:return isfinite(float(x)) and float(x)>0
    except (ValueError,TypeError):return False
def pct(x):return round(x*100,6)
def month_index(m):return int(m[:4])*12+int(m[5:7])
def metrics(factors,cdi,ibov=None,turn=None):
    n=len(factors)
    if not n or len(cdi)!=n or any(not positive(x) for x in factors+cdi):
        return None
    nav=peak=1.;dd=0.
    for f in factors:
        nav*=f;peak=max(peak,nav);dd=min(dd,nav/peak-1)
    c=prod(cdi)-1;ret=nav-1
    excess=[f-b for f,b in zip(factors,cdi)]
    vol=stdev([f-1 for f in factors])*sqrt(12) if n>1 else None
    sd=stdev(excess) if n>1 else 0
    sharpe=mean(excess)*sqrt(12)/sd if sd>1e-12 else None
    beta=alpha=None
    if ibov and len(ibov)==n and n>=3 and all(positive(x) for x in ibov):
        bx=[x-b for x,b in zip(ibov,cdi)]
        vx=sum((x-mean(bx))**2 for x in bx)
        if vx>1e-12:
            beta=sum((x-mean(bx))*(y-mean(excess)) for x,y in zip(bx,excess))/vx
            alpha=12*(mean(excess)-beta*mean(bx))
    return {"alpha_ibov_annual_pct":pct(alpha) if alpha is not None else None,"beta_ibov":round(beta,5) if beta is not None else None,"return_pct":pct(ret),"cagr_pct":pct(nav**(12/n)-1),
        "cdi_pct":pct(c),"pct_cdi":round(100*ret/c,4) if c>0 else None,
        "excess_cdi_pp":pct(ret-c),"excess_ibov_pp":pct(ret-(prod(ibov)-1)) if ibov and len(ibov)==n and all(positive(x) for x in ibov) else None,
        "drawdown_pct":pct(dd),"volatility_pct":pct(vol) if vol is not None else None,
        "sharpe":round(sharpe,5) if sharpe is not None else None,
        "turnover_annual_pct":pct(sum(turn)*12/n) if turn is not None and len(turn)==n else None}

# Different eligibility filters do not make these versions independent signals.
MODEL_FAMILY={"planilha:magic":"greenblatt","planilha:greenblatt":"greenblatt","teorico:greenblatt":"greenblatt"}
def model_family(model):
    return MODEL_FAMILY.get(model,model)

def risk_picks(tickers,sectors=None,sector_cap=0):
    """Rank-order selection; unknown sectors fail closed when cap is enabled."""
    chosen=[];counts={}
    for t in tickers:
        if t in chosen:continue
        if sector_cap:
            sector=(sectors or {}).get(t)
            if not sector or counts.get(sector,0)>=sector_cap:continue
            counts[sector]=counts.get(sector,0)+1
        chosen.append(t)
        if len(chosen)==10:break
    return chosen

def weights(tickers,weighting="linear"):
    if weighting not in ("linear","equal"):raise ValueError("invalid weighting")
    if len(tickers)!=10 or len(set(tickers))!=10:return None
    return {t:(.1 if weighting=="equal" else (10-i)/55) for i,t in enumerate(tickers)}


def trade(holdings,target,fee,reset=False):
    """Holdings in units of NAV value; target sums to one. Initial empty portfolio has cash 1."""
    old=dict(holdings);total=sum(old.values()) if old else 1.
    if not target or abs(sum(target.values())-1)>1e-8:raise ValueError("invalid allocation")
    if reset:
        sold=sum(old.values());remaining=total-sold*fee
        bought=remaining/(1+fee);new={t:bought*w for t,w in target.items()}
    else:
        # Solve proportional transaction costs with no negative cash.
        new_total=total
        for _ in range(30):
            amount=sum(abs(target.get(t,0)*new_total-old.get(t,0)) for t in set(old)|set(target))
            next_total=total-fee*amount
            if abs(next_total-new_total)<1e-13:break
            new_total=next_total
        new={t:next_total*w for t,w in target.items() if w>0}
        sold=sum(max(old.get(t,0)-new.get(t,0),0) for t in old)
        bought=sum(max(new.get(t,0)-old.get(t,0),0) for t in new)
    return new,(sold+bought)/(2*total), (sold+bought)*fee/total

def retain_target(holdings,target):
    if not holdings:return target
    total=sum(holdings.values())
    keep={t:v/total for t,v in holdings.items() if t in target}
    incoming={t:w for t,w in target.items() if t not in keep}
    if not incoming:return keep
    free=max(0,1-sum(keep.values()));denom=sum(incoming.values())
    return {**keep,**{t:free*w/denom for t,w in incoming.items()}}

def advance(h,now,nxt,distributions=None):
    out={}
    for t,v in h.items():
        a,b=now.get(t),nxt.get(t)
        if not positive(a) or not positive(b):return None
        dist=(distributions or {}).get(t) if isinstance(distributions,dict) else None
        cash_yield=0.
        if isinstance(dist,dict):
            rend=dist.get("rend_yield",0.)
            amort=dist.get("amort_yield",0.)
            try:
                ry=0. if rend is None else float(rend)
                ay=0. if amort is None else float(amort)
            except (ValueError,TypeError):
                return None
            if not isfinite(ry) or not isfinite(ay) or ry<0 or ay<0:
                return None
            cash_yield=ry+ay
        if cash_yield==0.:
            out[t]=v*float(b)/float(a)
        else:
            factor=float(b)/float(a)+cash_yield
            if not positive(factor):return None
            out[t]=v*factor
    return out

def tax_simulation(path,market,start,kind,fee,stock_exemption=False,initial_brl=100000.):
    """Indicative realized-gain simulation using adjusted-price marks as proxies.
    For FIIs, tax-exempt Rendimento distributions are reinvested into cost basis,
    Amortizacao abates cost basis (taxing any excess above basis at 20%), and 20%
    IR applies only to net realized capital gains on sales (no R$ 20k exemption).
    """
    if kind not in MODELS or not positive(initial_brl) or not isinstance(stock_exemption,bool):
        raise ValueError("invalid tax parameters")
    rate=.20 if kind=="fiis" else .15
    h={};basis={};loss=0.;paid=0.;factors=[];ledger=[];failed=False
    for j,step in enumerate(path["trades"]):
        if step is None or not positive(path["factors"][j]):
            factors.append(None)
            h={};basis={};loss=0.;failed=False
            continue
        if failed and step["before"]:
            factors.append(None);continue
        if not step["before"]:
            h={};basis={};loss=0.;failed=False
        i=start+j
        old=sum(h.values()) if h else float(initial_brl)
        pre=step["before"];post=step["after"];reset=step["reset"]
        sold=0.;gain=0.
        for t,v in list(h.items()):
            sale=v if reset else v*max(0.,min(1.,1-post.get(t,0.)/pre[t])) if pre.get(t,0.)>0 else 0.
            if sale>0:
                allocated=basis[t]*sale/v
                gain+=sale*(1-fee)-allocated
                sold+=sale
                basis[t]-=allocated
                h[t]-=sale
        cash=(old if not pre else sold*(1-fee))
        exempt=kind=="stocks" and stock_exemption and sold<=20000.
        tax=0.
        if gain<0:loss-=gain
        elif not exempt:
            offset=min(loss,gain);loss-=offset;tax=(gain-offset)*rate
        paid+=tax
        cash-=tax
        purchases={t:(v if reset else max(0.,v-pre.get(t,0.))) for t,v in post.items()}
        needed=sum(purchases.values())*(1+fee)
        if cash < -1e-8:
            failed=True;h={};basis={};loss=0.;factors.append(None);continue
        ratio=max(0.,cash/needed) if needed else 0.
        for t,v in purchases.items():
            buy=v*ratio
            if buy>0:
                h[t]=h.get(t,0.)+buy;basis[t]=basis.get(t,0.)+buy*(1+fee)
        h={t:v for t,v in h.items() if v>1e-9};basis={t:basis[t] for t in h}
        # If the reference path is unchanged, there are no transactions.
        if not h:
            failed=True;h={};basis={};loss=0.;factors.append(None);continue
        dists=market[i].get("distributions") if kind in ("fiis","etfs") and isinstance(market[i],dict) else None
        exempt_income=0.;amort_total=0.
        if isinstance(dists,dict):
            nxt={};next_basis={};amort_tax_total=0.;amort_excess_total=0.;step_ok=True
            for t,v in h.items():
                a,b=market[i]["prices"].get(t),market[i+1]["prices"].get(t)
                if not positive(a) or not positive(b):
                    step_ok=False;break
                dist=dists.get(t) or {}
                try:
                    ry=0. if dist.get("rend_yield") is None else float(dist.get("rend_yield",0.))
                    ay=0. if dist.get("amort_yield") is None else float(dist.get("amort_yield",0.))
                except (ValueError,TypeError):
                    step_ok=False;break
                if not isfinite(ry) or not isfinite(ay) or ry<0 or ay<0:
                    step_ok=False;break
                rend_brl=v*ry
                amort_brl=v*ay
                cur_basis=basis[t]
                amort_used=min(cur_basis,amort_brl)
                cur_basis-=amort_used
                amort_excess=amort_brl-amort_used
                amort_tax=0.
                if amort_excess>0:
                    offset=min(loss,amort_excess)
                    loss-=offset
                    amort_tax=(amort_excess-offset)*rate
                net_amort=amort_brl-amort_tax
                new_val=(v*float(b)/float(a)) if (rend_brl==0. and net_amort==0.) else (v*(float(b)/float(a))+rend_brl+net_amort)
                if not positive(new_val):
                    step_ok=False;break
                nxt[t]=new_val
                next_basis[t]=cur_basis+rend_brl+net_amort
                exempt_income+=rend_brl
                amort_total+=amort_brl
                amort_excess_total+=amort_excess
                amort_tax_total+=amort_tax
            if not step_ok:
                failed=True;h={};basis={};loss=0.;factors.append(None);continue
            paid+=amort_tax_total
            tax+=amort_tax_total
            gain+=amort_excess_total
            basis=next_basis
        else:
            nxt=advance(h,market[i]["prices"],market[i+1]["prices"])
            if nxt is None:
                failed=True;h={};basis={};loss=0.;factors.append(None);continue
        h=nxt;factors.append(sum(h.values())/old)
        entry={"month":str(market[i].get("execution_date") or market[i]["month"])[:7],"sales_brl":round(sold,2),"realized_gain_brl":round(gain,2),"ir_brl":round(tax,2),"loss_carry_brl":round(loss,2),"exempt":exempt}
        if kind in ("fiis","etfs"):
            entry["exempt_income_brl"]=round(exempt_income,2)
            entry["amortization_brl"]=round(amort_total,2)
        ledger.append(entry)
    complete=bool(factors) and all(positive(f) for f in factors)
    sales_count=sum(1 for e in ledger if e["sales_brl"]>0)
    total_sales=round(sum(e["sales_brl"] for e in ledger),2)
    out={"status":"ESTIMATE_ADJUSTED_PRICE_PROXY" if complete else "INSUFFICIENT_DATA",
         "return_pct":pct(prod(factors)-1) if complete else None,
         "factors":factors,
         "ir_brl":round(paid,2) if complete else None,
         "final_brl":round(sum(h.values()),2) if complete else None,
         "final_basis_brl":round(sum(basis.values()),2) if complete else None,
         "rebalance_sales_count":sales_count,
         "total_sales_brl":total_sales,
         "ledger":ledger}
    if kind in ("fiis","etfs"):
        out["exempt_income_brl"]=round(sum(e.get("exempt_income_brl",0.) for e in ledger),2) if complete else None
        out["amortization_brl"]=round(sum(e.get("amortization_brl",0.) for e in ledger),2) if complete else None
    return out

def simulate(ranks,market,freq,policy,fee,start=0,end=None,weighting="linear",buy_and_hold=False):
    end=len(market)-1 if end is None else end
    # Each missing interval ends the independent simulation. Resume only
    # at the next covered scheduled rebalance with fresh capital.
    h={};factors=[];turn=[];targets=[];costs=[];trades=[];valid=True;began=False
    if buy_and_hold:
        first_target=None
        signal_targets=[]
        for j in range(start,end):
            if first_target is None:
                first_target=weights(ranks.get(market[j]["month"],[]),weighting)
            signal_targets.append(first_target)
    else:
        signal_targets=[weights(ranks.get(market[start+((j-start)//freq)*freq]["month"],[]),weighting) for j in range(start,end)]
    for i in range(start,end):
        if not valid or (not began and not buy_and_hold and (i-start)%freq!=0):
            trades.append(None);factors.append(None);turn.append(None);targets.append(None);costs.append(None);continue
        old=sum(h.values()) if h else 1.
        before=dict(h);tx=cost=0.
        do_rebalance=(not began) if buy_and_hold else ((i-start)%freq==0)
        if do_rebalance:
            target=weights(ranks.get(market[i]["month"],[]),weighting)
            if target is None:valid=False
            else:
                if policy=="retain" and weighting=="equal":
                    h,tx,cost=trade(h,target,fee)
                elif policy=="retain":
                    target=retain_target(h,target)
                    # Retain common positions exactly; fund entrants from net proceeds.
                    keep={t:v for t,v in h.items() if t in target}
                    sold=sum(v for t,v in h.items() if t not in target)
                    available=(sold*(1-fee) if h else 1.)/(1+fee)
                    entrants={t:w for t,w in target.items() if t not in keep}
                    if entrants:
                        den=sum(entrants.values())
                        h={**keep,**{t:available*w/den for t,w in entrants.items()}}
                        tx=(sold+available)/(2*old);cost=(sold+available)*fee/old
                    elif keep:
                        h=keep
                    else:valid=False
                else:h,tx,cost=trade(h,target,fee,True)
        if not valid:
            valid=True;began=False;h={}
            trades.append(None);factors.append(None);turn.append(None);targets.append(None);costs.append(None);continue
        h2=advance(h,market[i]["prices"],market[i+1]["prices"],market[i].get("distributions"))
        if h2 is None:
            valid=True;began=False;h={}
            trades.append(None);factors.append(None);turn.append(None);targets.append(None);costs.append(None);continue
        trades.append({"before":before,"after":dict(h),"reset":(not buy_and_hold) and policy=="reset" and (i-start)%freq==0})
        total=sum(h.values());targets.append({t:v/total for t,v in h.items()})
        began=True
        factors.append(sum(h2.values())/old);turn.append(tx);costs.append(cost);h=h2
    return {"factors":factors,"turn":turn,"targets":targets,"signal_targets":signal_targets,"costs":costs,"trades":trades}

def walk_forward(paths,market,cdi,fee,start,frequency=1,policy='retain',weighting='linear',sectors=None,sector_cap=0,buy_and_hold=False):
    """Choose two distinct models on strictly preceding six realized months.
    Candidate weights for the next holding month are combined; actual portfolio pays own turnover.
    """
    h={};factors=[];turn=[];choices=[];costs=[];trades=[];began=False;last_rebalance=None
    for i in range(start,len(market)-1):
        rebalance=(not began) if buy_and_hold else (last_rebalance is None or i-last_rebalance>=frequency)
        if began and not rebalance:
            trades.append({"before":dict(h),"after":dict(h),"reset":False})
            old=sum(h.values());h2=advance(h,market[i]['prices'],market[i+1]['prices'],market[i].get('distributions'))
            if h2 is None:
                trades[-1]=None;h={};began=False;last_rebalance=None
            factors.append(sum(h2.values())/old if h2 is not None else None);turn.append(0. if h2 is not None else None);choices.append(None);costs.append(0. if h2 is not None else None)
            if h2 is not None:h=h2
            continue
        ranked=[]
        d1=bool(market[i].get("execution_date"))
        train_end=i-1 if d1 else i
        if train_end>=TRAIN:
            for (model,freq,candidate_policy),path in paths.items():
                # Training ends at entry date, never uses factor i or later.
                m=metrics(path["factors"][train_end-TRAIN:train_end],cdi[train_end-TRAIN:train_end])
                known=path["signal_targets"][i] if d1 else path["targets"][i]
                if m and m["sharpe"] is not None and known is not None:
                    ranked.append((m["sharpe"],model,freq,candidate_policy))
        chosen=[]
        for _,model,freq,candidate_policy in sorted(ranked,key=lambda x:(-x[0],x[1],x[2],x[3])):
            if model_family(model) not in [model_family(c[0]) for c in chosen]:chosen.append((model,freq,candidate_policy))
            if len(chosen)==2:break
        if len(chosen)!=2:
            h={};began=False;last_rebalance=None
            trades.append(None);factors.append(None);turn.append(None);choices.append(None);costs.append(None);continue
        target={}
        for key in chosen:
            for t,w in paths[key]["signal_targets" if d1 else "targets"][i].items():target[t]=target.get(t,0)+w/2
        order=sorted(target,key=lambda t:(-target[t],t))
        selected=risk_picks(order,sectors,sector_cap)
        if len(selected)!=10:
            h={};began=False;last_rebalance=None
            trades.append(None);factors.append(None);turn.append(None);choices.append(None);costs.append(None);continue
        target={t:target[t] for t in selected}
        den=sum(target.values());target={t:(.1 if weighting=="equal" else w/den) for t,w in target.items()}
        old=sum(h.values()) if h else 1.
        before=dict(h)
        if policy=='reset':h,tx,cost=trade(h,target,fee,True)
        elif weighting=='equal':h,tx,cost=trade(h,target,fee)
        elif h:
            keep={t:v for t,v in h.items() if t in target};sold=sum(v for t,v in h.items() if t not in target)
            entrants={t:w for t,w in target.items() if t not in keep}
            if entrants:
                if sold>0:
                    bought=sold*(1-fee)/(1+fee);den=sum(entrants.values());h={**keep,**{t:bought*w/den for t,w in entrants.items()}};tx=(sold+bought)/(2*old);cost=(sold+bought)*fee/old
                else:h,tx,cost=trade(h,target,fee)
            elif len(keep)==len(h):h=keep;tx=cost=0.
            else:h,tx,cost=trade(h,target,fee)
        else:h,tx,cost=trade(h,target,fee)
        h2=advance(h,market[i]["prices"],market[i+1]["prices"],market[i].get("distributions"))
        if h2 is None:
            h={};began=False;last_rebalance=None
            trades.append(None);choices.append(None);factors.append(None);turn.append(None);costs.append(None);continue
        trades.append({"before":before,"after":dict(h),"reset":policy=="reset"})
        began=True;last_rebalance=i
        choices.append({"entry":market[i]["month"],"training_start":market[train_end-TRAIN].get("execution_date",market[train_end-TRAIN]["month"]),"training_end":market[train_end].get("execution_date",market[train_end]["month"]),"signal_date":market[i].get("signal_date"),"execution_date":market[i].get("execution_date"),"models":[{"model":m,"frequency":f,"policy":p} for m,f,p in chosen]})
        factors.append(sum(h2.values())/old);turn.append(tx);costs.append(cost);h=h2
    return {"factors":factors,"turn":turn,"choices":choices,"costs":costs,"trades":trades}

def regime_summary(factors,cdi,ibov):
    groups={"Bolsa em queda":[],"Bolsa em alta/estável":[],"CDI mensal elevado (>=1%)":[]}
    for f,b,i in zip(factors,cdi,ibov):
        if not all(positive(x) for x in (f,b,i)):continue
        groups["Bolsa em queda" if i<1 else "Bolsa em alta/estável"].append(f-b)
        if b>=1.01:groups["CDI mensal elevado (>=1%)"].append(f-b)
    valid=[(k,mean(v),len(v)) for k,v in groups.items() if len(v)>=2]
    if not valid:return "Sem amostra suficiente para atribuir desempenho por regime."
    k,v,n=min(valid,key=lambda x:x[1])
    return f"Menor excesso médio mensal: {k}, {pct(v):+.2f} p.p. ({n} observações); associação, não causalidade."

def rolling(path,cdi):
    out={}
    for n in (3,12,36):
        valid=[(prod(path[i:i+n]),prod(cdi[i:i+n])) for i in range(len(path)-n+1)
            if all(positive(x) for x in path[i:i+n]+cdi[i:i+n])]
        out[str(n)]={"windows":len(valid),"beat_pct":pct(sum(a>b for a,b in valid)/len(valid)) if valid else None}
    return out

def line(factors,months,allow_delayed=False):
    """A missing holding interval splits the curve; never compound across it."""
    nav=1.;points=[{"month":months[0],"pct":None if allow_delayed else 0.}]
    started=False;broken=False
    for i,f in enumerate(factors):
        if not positive(f):
            points.append({"month":months[i+1],"pct":None})
            started=False;nav=1.
            if not allow_delayed:broken=True
            continue
        if broken:points.append({"month":months[i+1],"pct":None});continue
        if not started:
            points[i]["pct"]=0.
            # Adjacent non-null marks can still straddle a missing return.
            if i and not positive(factors[i-1]):points[i]["segment_start"]=True
        started=True;nav*=f;points.append({"month":months[i+1],"pct":pct(nav-1)})
    return points

def cdi_after_tax(factors, market):
    """Hypothetical redemption at each valuation date; tax only positive earnings."""
    dates=[]
    for row in market:
        value=row.get("execution_date") or row.get("valuation_date")
        if not value:return None
        dates.append(date.fromisoformat(str(value)[:10]))
    if len(dates)!=len(factors)+1 or any(b<=a for a,b in zip(dates,dates[1:])):
        return None
    nav=previous=1.
    net=[];days=(dates[-1]-dates[0]).days
    def rate(n):return .225 if n<=180 else .20 if n<=360 else .175 if n<=720 else .15
    for f,d in zip(factors,dates[1:]):
        if not positive(f):return None
        nav*=f
        redeem=nav-max(0.,nav-1)*rate((d-dates[0]).days)
        net.append(redeem/previous);previous=redeem
    return {"days":days,"rate_pct":pct(rate(days)),"factors":net}

def point_coverage(points,market,cdi,ibov):
    """Independent realized intervals and matching benchmarks; no combined return
    or combined tax horizon when a strategy has disconnected segments."""
    if len(points)!=len(market) or len(cdi)!=len(market)-1 or len(ibov)!=len(cdi):
        return None
    segments=[];a=None
    def add(a,b):
        if a is None or b<=a:return
        cash=cdi[a:b];index=ibov[a:b]
        ct=cdi_after_tax(cash,market[a:b+1])
        segments.append({"from":market[a]["month"],"to":market[b]["month"],"months":b-a,
            "return_pct":points[b]["pct"],"cdi_pct":pct(prod(cash)-1) if all(positive(x) for x in cash) else None,
            "cdi_after_tax_pct":pct(prod(ct["factors"])-1) if ct else None,
            "cdi_days":ct["days"] if ct else None,"cdi_ir_rate_pct":ct["rate_pct"] if ct else None,
            "ibov_pct":pct(prod(index)-1) if all(positive(x) for x in index) else None})
    for i,p in enumerate(points):
        if p["pct"] is None or p.get("segment_start"):
            add(a,i-1);a=None
        if p["pct"] is not None and a is None:a=i
    add(a,len(points)-1)
    if not segments:return None
    if len(segments)==1:return segments[0]
    return {"from":segments[0]["from"],"to":segments[-1]["to"],
        "months":sum(x["months"] for x in segments),"segments":segments,
        **dict.fromkeys(("return_pct","cdi_pct","cdi_after_tax_pct","cdi_days","cdi_ir_rate_pct","ibov_pct"))}

def evaluate(kind,rank_rows,market,months=12,spread_bps=10,stock_exemption=False,initial_brl=100000.,weighting="linear",sector_cap=0,sectors=None,rebalance_mode="monthly"):
    if weighting not in ("linear","equal") or type(sector_cap) is not int or not 0<=sector_cap<=10 or (sector_cap and kind!="stocks"):raise ValueError("invalid risk options")
    if rebalance_mode not in ("monthly","buy_and_hold") or (rebalance_mode!="monthly" and kind not in ("fiis","etfs")):raise ValueError("invalid rebalance mode")
    if not positive(initial_brl) or not isinstance(stock_exemption,bool):raise ValueError("invalid tax parameters")
    if kind not in MODELS or months not in (3,12,36,60) or spread_bps not in (5,10,15):raise ValueError("invalid parameters")
    hold=rebalance_mode=="buy_and_hold"
    market=list(market);rank_rows=list(rank_rows);dates=[r["month"] for r in market]
    if len(dates)<2 or any(month_index(b)-month_index(a)!=1 for a,b in zip(dates,dates[1:])):raise ValueError("incomplete calendar")
    available=len(dates)-1
    if months>available:return {"status":"INSUFFICIENT_DATA","available_months":available,"requested_months":months}
    cdi=[float(r["cdi_factor"]) if positive(r["cdi_factor"]) else None for r in market[1:]]
    ibov=[float(b["ibov"])/float(a["ibov"]) if positive(a["ibov"]) and positive(b["ibov"]) else None for a,b in zip(market,market[1:])]
    fee=FEE+spread_bps/10000
    start=available-months;bench=cdi[start:];ib=ibov[start:];window=dates[start:]
    ranks={m:{} for m in MODELS[kind]}
    for r in rank_rows:
        if r["model"] in ranks and r["eligible"]>=10:
            ranks[r["model"]][r["month"]]=risk_picks(r["picks"] or [],sectors,sector_cap)
    paths={(m,f,p):simulate(ranks[m],market,f,p,fee,weighting=weighting) for m in ranks if m!="estrategia_ia" for f,p in CONFIGS}
    rows=[]
    for model in ranks:
        matrix=[]
        for f,p in CONFIGS:
            net=simulate(ranks[model],market,f,p,fee,start,weighting=weighting)
            gross=simulate(ranks[model],market,f,p,0,start,weighting=weighting)
            mn=metrics(net["factors"],bench,ib,net["turn"])
            mg=metrics(gross["factors"],bench,ib,gross["turn"])
            matrix.append({"frequency":f,"policy":p,"net":mn,"gross":mg,"tax":tax_simulation(net,market,start,kind,fee,stock_exemption,initial_brl)})
        # Fixed default, do not rank by ex-post best configuration.
        net=simulate(ranks[model],market,1,"retain",fee,start,weighting=weighting,buy_and_hold=hold);gross=simulate(ranks[model],market,1,"retain",0,start,weighting=weighting,buy_and_hold=hold)
        full=simulate(ranks[model],market,1,"retain",fee,weighting=weighting,buy_and_hold=hold)
        score=metrics(net["factors"],bench,ib,net["turn"])
        entry=[]
        for i in range(available-2):
            r=simulate(ranks[model],market,1,"retain",fee,i,i+3,weighting=weighting,buy_and_hold=hold)
            m=metrics(r["factors"],cdi[i:i+3])
            entry.append({"entry":dates[i],"return_pct":m["return_pct"] if m else None,"beat_cdi":m["excess_cdi_pp"]>0 if m else None})
        rows.append({"model":"estrategia_ia_legado" if model=="estrategia_ia" else model,"rebalance_mode":rebalance_mode,"metrics":score,"gross":metrics(gross["factors"],bench,ib),
            "tax":tax_simulation(net,market,start,kind,fee,stock_exemption,initial_brl),"points":line(net["factors"],window,True),"gross_points":line(gross["factors"],window,True),"matrix":matrix,"rolling":rolling(full["factors"],cdi),"entry_sensitivity":entry,"complete_months":sum(positive(f) for f in net["factors"]),"regime":regime_summary(net["factors"],bench,ib)})
    ai=walk_forward(paths,market,cdi,fee,start,weighting=weighting,sectors=sectors,sector_cap=sector_cap,buy_and_hold=hold)
    # Gross version uses identical chosen net-trained targets, not re-selection on gross history.
    ai_gross=walk_forward(paths,market,cdi,0,start,weighting=weighting,sectors=sectors,sector_cap=sector_cap,buy_and_hold=hold)
    actual=[i for i,f in enumerate(ai["factors"]) if positive(f)]
    complete=metrics(ai["factors"],bench,ib,ai["turn"])
    partial=None
    if actual and actual==list(range(actual[0],actual[-1]+1)):
        a,b=actual[0],actual[-1]+1
        partial={"from":window[a],"to":window[b],"months":b-a,"metrics":metrics(ai["factors"][a:b],bench[a:b],ib[a:b],ai["turn"][a:b])}
    ai_full=walk_forward(paths,market,cdi,fee,0,weighting=weighting,sectors=sectors,sector_cap=sector_cap,buy_and_hold=hold)
    ai_matrix=[]
    for freq,policy in CONFIGS:
        n=walk_forward(paths,market,cdi,fee,start,freq,policy,weighting,sectors,sector_cap);g=walk_forward(paths,market,cdi,0,start,freq,policy,weighting,sectors,sector_cap)
        ai_matrix.append({"frequency":freq,"policy":policy,"net":metrics(n["factors"],bench,ib,n["turn"]),"gross":metrics(g["factors"],bench,ib,g["turn"]),"tax":tax_simulation(n,market,start,kind,fee,stock_exemption,initial_brl),"complete_months":sum(positive(x) for x in n["factors"])})
    rows.append({"model":"estrategia_ia","rebalance_mode":rebalance_mode,"metrics":complete,"gross":metrics(ai_gross["factors"],bench,ib,ai_gross["turn"]),"points":line(ai["factors"],window,True),
        "tax":tax_simulation(ai,market,start,kind,fee,stock_exemption,initial_brl),"gross_points":line(ai_gross["factors"],window,True),"partial":partial,"choices":ai["choices"],"matrix":ai_matrix,"rolling":rolling(ai_full["factors"],cdi),"entry_sensitivity":[],"complete_months":len(actual),"regime":regime_summary(ai["factors"],bench,ib)})
    for r in rows:
        if not r["metrics"]:
            original="estrategia_ia" if r["model"]=="estrategia_ia_legado" else r["model"]
            if r["model"]=="estrategia_ia":
                r["coverage_reason"]="A IA exige dois modelos-base distintos com seis meses de treinamento completo; cobertura fora da amostra insuficiente."
            elif not ranks.get(original):
                r["coverage_reason"]="Sem ranking histórico com dez ativos elegíveis; não calculado."
            else:
                r["coverage_reason"]="Faltam preços de ativos selecionados ou rankings em datas de rebalanceamento."
        good=[m for m in r["matrix"] if m["net"] and m["net"]["sharpe"] is not None]
        best=max(good,key=lambda m:m["net"]["sharpe"]) if good else None
        score=r["metrics"]
        r["critique"]=[
          r["regime"] if score else "Cobertura incompleta: retorno integral não calculado.",
          "Universo retrospectivo e metodologia de proventos não homologados; risco de sobreajuste permanece.",
          ("Maior Sharpe retrospectivo: "+str(best["frequency"])+" mês(es), "+best["policy"]+"; não é recomendação." if best else "Matriz sem resultado suficiente ou não aplicável à IA dinâmica.")]
    if kind=="stocks" and all(r.get("execution_date") and r.get("signal_date") for r in market):
        from modules.quant_dynamic_defensive import comparison
        candidates={}
        for r in rank_rows:
            if r["model"] in MODELS["stocks"] and r["model"]!="estrategia_ia" and r["eligible"]>=10:
                candidates.setdefault(r["month"],set()).update((r["picks"] or [])[:10])
        rows.append(comparison(market,cdi,ibov,start,candidates,sectors or {},fee,initial_brl,stock_exemption))
    cdi_tax=cdi_after_tax(bench,market[start:])
    for r in rows:
        factors=r["tax"].get("factors",[])
        r["tax_points"]=line(factors,window,True) if len(factors)==months else []
        r["tax_metrics"]=metrics(factors,cdi_tax["factors"],ib) if cdi_tax else None
        r["coverage"]={basis:point_coverage(r[key],market[start:],bench,ib)
            for basis,key in (("net","points"),("gross","gross_points"),("tax","tax_points"))}
    cdi_net={"days":cdi_tax["days"],"rate_pct":cdi_tax["rate_pct"],
        "points":line(cdi_tax["factors"],window),
        "metrics":metrics(cdi_tax["factors"],cdi_tax["factors"],ib)} if cdi_tax else None
    rows.sort(key=lambda r:(r["metrics"] is None,-(r["metrics"]["sharpe"] if r["metrics"] and r["metrics"]["sharpe"] is not None else -1e9),r["model"]))
    benchmarks=[{"model":"CDI","points":line(bench,window),"metrics":metrics(bench,bench,ib),"after_tax":cdi_net},{"model":"IBOV","points":line(ib,window),"metrics":metrics(ib,bench,ib)}]
    if kind=="fiis" and any(r.get("xfix11") is not None for r in market[start:]):
        xfix=[float(b.get("xfix11"))/float(a.get("xfix11")) if positive(a.get("xfix11")) and positive(b.get("xfix11")) else None for a,b in zip(market,market[1:])]
        xf=xfix[start:]
        benchmarks.append({"model":"XFIX11 (proxy IFIX)","ticker":"XFIX11","points":line(xf,window),"metrics":metrics(xf,bench,ib)})
    has_dist_tr=kind in ("fiis","etfs") and any(isinstance(r.get("distributions"),dict) for r in market[start:-1])
    total_return_audit=(f"ATENÇÃO — {'FIIs' if kind=='fiis' else 'ETFs'} usam adjusted_close para base/splits + proventos não ajustados (DIVIDENDS por ex_date) com guarda contra dupla contagem quando adj != close; não constitui certificação fiscal independente."
        if has_dist_tr else "ATENÇÃO — série ajustada do fornecedor não homologada.")
    limitations=["Resultados bruto, após custos e estimativa após IR sobre vendas realizadas. Capital inicial configurável; sem liquidação final. Preços ajustados são proxies, não custo fiscal certificado; proventos, IRRF e operações externas não são apurados.","Sharpe de excesso mensal sobre CDI (desvio padrão dos excessos); alpha de Jensen anualizado por regressão de excessos mensais; diferença acumulada também informada.","IA seleciona dois modelos distintos e frequência/troca por Sharpe dos seis meses anteriores; combina duas carteiras com pesos iguais e mantém os dez maiores pesos agregados, renormalizados. Aquecimento não entra no ranking integral.","Sem dados diários: volatilidade/drawdown mensais. CDI bruto ou líquido simulado no resgate a cada data efetiva; IBOV é índice sem tributação. IR das estratégias sobre vendas realizadas, sem liquidação final.","Rebalanceamento padrão mensal com retenção; peso igualitário restaura 10% por ativo no rebalanceamento, pagando custos sobre diferenças. Trava setorial usa classificação atual, não histórica, exclui setores desconhecidos e bloqueia carteiras sem dez elegíveis. Magic Formula e Greenblatt pertencem à mesma família na IA. A matriz não elege vencedor retrospectivo.","Cobertura parcial: cada lacuna encerra um segmento; o próximo rebalanceamento executável inicia novo capital a 0%, sem retorno ou imposto encadeado entre segmentos. As referências são calculadas separadamente em cada subjanela e não entram na classificação integral."]
    if hold:
        limitations.append("Modo Buy & Hold (ETFs): carteira montada uma única vez na primeira execução D+1 elegível, sem vendas de rebalanceamento nem custos/IR de 15% por giro mensal; proventos distribuídos reinvestidos somam ao custo fiscal (basis), com marcação a mercado no encerramento."
            if kind=="etfs" else
            "Modo Buy & Hold (FIIs): carteira montada uma única vez na primeira execução D+1 elegível, sem vendas de rebalanceamento nem custos/IR de 20% por giro mensal; rendimentos isentos reinvestidos somam ao custo fiscal (basis) e amortizações abatem o basis, com marcação a mercado no encerramento.")
    from modules.quant_provenance import comparison_provenance
    return {"status":"EXPLORATORY_ONLY","publication_allowed":False,"kind":kind,"rebalance_mode":rebalance_mode,"available_months":available,"months":months,
        "provenance":comparison_provenance(market,rank_rows,sectors),
        "window":window,"risk":{"weighting":weighting,"rebalance_mode":rebalance_mode,"sector_cap":sector_cap,"sector_basis":"CURRENT_STOCK_CLASSIFICATION_NOT_POINT_IN_TIME" if sector_cap else None},"rows":rows,"benchmarks":benchmarks,
        "fees":{"b3_per_side_pct":pct(FEE),"slippage_per_side_pct":spread_bps/100,"ir_status":"ESTIMATE_ADJUSTED_PRICE_PROXY","initial_brl":initial_brl,"stock_exemption":stock_exemption},
        "audit":{"lookahead":"ATENÇÃO — datas de entrega e defasagens aplicadas; revisões retrospectivas não reconciliadas.","survivorship":"ATENÇÃO — universo atual, deslistagens não reconciliadas.","execution":"ATENÇÃO — fechamento mensal proxy; D+1 não comprovado.","total_return":total_return_audit},
        "limitations":limitations}

# A D+1 signal cannot use the immediately preceding return ending after that signal.
# Six completed momentum/training returns therefore need seven earlier boundaries.
RANK_BATCH_MONTHS=3
def shift_month(day,offset):
    index=day.year*12+day.month-1+offset
    return date(index//12,index%12+1,1)

def stock_rank_batches(end,months,execution_mode):
    """One valuation anchor plus the requested returns and strictly prior warmup."""
    if months not in (3,12,36,60) or execution_mode not in ("proxy","d1") or end.day!=1:
        raise ValueError("invalid rank window")
    warmup=TRAIN+int(execution_mode=="d1")
    start=shift_month(end,-(months+1+warmup))
    cursor=start
    while cursor<end:
        stop=min(shift_month(cursor,RANK_BATCH_MONTHS),end)
        yield {"batch_start":cursor,"batch_end":stop}
        cursor=stop

def load_stock_ranks(conn,rank_sql,batches):
    from sqlalchemy import text
    statement=text(rank_sql)
    rows=[]
    for params in batches:
        rows.extend(conn.execute(statement,params).mappings().all())
    # Maintain the previous deterministic model/month ordering across batches.
    return sorted(rows,key=lambda r:(r["model"],r["month"]))

def load(engine,kind,months,spread_bps,execution_mode="proxy",stock_exemption=False,initial_brl=100000.,weighting="linear",sector_cap=0,rebalance_mode="monthly"):
    from sqlalchemy import text
    if kind not in MODELS or execution_mode not in ("proxy","d1"):raise ValueError("unknown kind or execution mode")
    if rebalance_mode not in ("monthly","buy_and_hold") or (rebalance_mode!="monthly" and kind not in ("fiis","etfs")):raise ValueError("invalid rebalance mode")
    from modules.quant_provenance import evidence_manifest
    with engine.begin() as c:
        c.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
        c.execute(text("SET LOCAL statement_timeout = '25s'"))
        c.execute(text("SET LOCAL jit = off"))
        c.execute(text("SET LOCAL enable_nestloop = off"))
        rank_sql=(ROOT/("quant_"+kind+"_ranks.sql")).read_text()
        sectors={}
        if sector_cap:
            if kind!="stocks":raise ValueError("sector cap is only available for stocks")
            rank_sql=rank_sql.replace(" FILTER(WHERE pos<=10)","")
        if sector_cap or (kind=="stocks" and execution_mode=="d1"):
            sectors=dict(c.execute(text("""SELECT ticker,min(lower(trim(setor))) FROM public.stocks
                WHERE market='BR' AND nullif(trim(setor),'') IS NOT NULL
                GROUP BY ticker HAVING count(DISTINCT lower(trim(setor)))=1""")).all())
            sectors={t:s for t,s in sectors.items() if s not in ("n/a","n/d","unknown","desconhecido","não informado","-","outros")}
        window_params={}
        if kind=="stocks":
            end=c.execute(text("SELECT date_trunc('month',now() AT TIME ZONE 'America/Sao_Paulo')::date")).scalar_one()
            batches=list(stock_rank_batches(end,months,execution_mode))
            window_params={"batch_start":batches[0]["batch_start"],"batch_end":end}
            ranks=load_stock_ranks(c,rank_sql,batches)
        else:
            ranks=c.execute(text(rank_sql)).mappings().all()
        tickers=sorted({t for r in ranks for t in risk_picks(r["picks"] or [],sectors,sector_cap)})
        if kind=="stocks" and execution_mode=="d1":
            tickers=sorted(set(tickers)|{"IVVB11"}|{t for r in ranks for t in (r["picks"] or [])[:10]})
        market_sql=(ROOT/"quant_market.sql").read_text().replace("SELECT c.month,c.ibov", "SELECT c.month,c.d AS valuation_date,c.ibov")
        if kind=="etfs":market_sql=market_sql.replace("interval '13 months'","interval '44 months'")
        if kind=="stocks":
            boundary="date_trunc('month',now() AT TIME ZONE 'America/Sao_Paulo')"
            market_sql=market_sql.replace(boundary+"-interval '13 months'","CAST(:batch_start AS date)").replace(boundary,"CAST(:batch_end AS date)")
        if execution_mode=="proxy":
            market=[dict(r) for r in c.execute(text(market_sql),{"tickers":tickers,**window_params}).mappings().all()]
            if kind=="fiis":
                from modules.quant_execution_evidence import attach_fii_proxy_evidence
                fii_tickers=sorted(set(tickers)|{"XFIX11"})
                mp_rows=dict(c.execute(text("""SELECT ticker,payload FROM scope3_market_internal.bolsai_pro_evidence
                    WHERE dataset='MONTHLY_PRICE' AND ticker=ANY(:tickers)"""),{"tickers":fii_tickers}).all())
                div_rows=dict(c.execute(text("""SELECT ticker,payload FROM scope3_market_internal.bolsai_pro_evidence
                    WHERE dataset='DIVIDENDS' AND ticker=ANY(:tickers)"""),{"tickers":tickers}).all())
                xfix_mp=mp_rows.pop("XFIX11",None)
                market=attach_fii_proxy_evidence(market,mp_rows,div_rows,xfix_mp)
            elif kind=="etfs" and tickers:
                from modules.quant_execution_evidence import attach_etf_proxy_evidence
                div_rows=dict(c.execute(text("""SELECT ticker,payload FROM scope3_market_internal.bolsai_pro_evidence
                    WHERE dataset='DIVIDENDS' AND ticker=ANY(:tickers)"""),{"tickers":tickers}).all())
                if div_rows:
                    mp_rows=dict(c.execute(text("""SELECT ticker,payload FROM scope3_market_internal.bolsai_pro_evidence
                        WHERE dataset='MONTHLY_PRICE' AND ticker=ANY(:tickers)"""),{"tickers":sorted(div_rows)}).all())
                    market=attach_etf_proxy_evidence(market,mp_rows,div_rows)
        else:
            from modules.quant_execution_evidence import build_market
            exec_tickers=sorted(set(tickers)|{"XFIX11"}) if kind=="fiis" else tickers
            evidence=dict(c.execute(text("""SELECT ticker,payload FROM scope3_market_internal.bolsai_pro_evidence
                WHERE dataset='EXECUTION_SESSIONS' AND (ticker='IBOV' OR ticker=ANY(:tickers))"""),{"tickers":exec_tickers}).all())
            benchmark=c.execute(text("""SELECT payload FROM scope3_market_internal.bolsai_pro_evidence
                WHERE dataset='MONTHLY_BENCHMARK' AND ticker='IBOV'""")).scalar()
            rank_months=sorted({r["month"] for r in ranks})
            signals=sorted(x["date"] for x in (benchmark or {}).get("monthly",[]) if rank_months and rank_months[0]<=x["date"][:7]<=rank_months[-1])
            if kind=="stocks":
                signals=sorted(x["date"] for x in (benchmark or {}).get("monthly",[])
                    if window_params["batch_start"].isoformat()<=x["date"]<window_params["batch_end"].isoformat())
            rates=dict(c.execute(text("""SELECT observation_date::text,value FROM scope3_market_internal.financial_reference_rates
                WHERE series='SGS12' AND unit='percent_daily'""")).all())
            ibov_cal=evidence.pop("IBOV",None)
            xfix_exec=evidence.pop("XFIX11",None) if kind=="fiis" and "XFIX11" not in tickers else evidence.get("XFIX11") if kind=="fiis" else None
            market=build_market(ibov_cal,evidence,signals,rates)
            if kind=="fiis":
                from modules.quant_execution_evidence import attach_fii_d1_evidence
                div_rows=dict(c.execute(text("""SELECT ticker,payload FROM scope3_market_internal.bolsai_pro_evidence
                    WHERE dataset='DIVIDENDS' AND ticker=ANY(:tickers)"""),{"tickers":tickers}).all())
                market=attach_fii_d1_evidence(market,ibov_cal,evidence,div_rows,xfix_exec)
            elif kind=="etfs" and tickers:
                from modules.quant_execution_evidence import attach_etf_d1_evidence
                div_rows=dict(c.execute(text("""SELECT ticker,payload FROM scope3_market_internal.bolsai_pro_evidence
                    WHERE dataset='DIVIDENDS' AND ticker=ANY(:tickers)"""),{"tickers":tickers}).all())
                market=attach_etf_d1_evidence(market,ibov_cal,evidence,div_rows)
        manifest=evidence_manifest(c)
    if execution_mode=="d1":
        if len(market)<2 or any(month_index(b["month"])-month_index(a["month"])!=1 for a,b in zip(market,market[1:])) or not signals or market[-1]["month"]!=signals[-1][:7]:
            return {"status":"INSUFFICIENT_DATA","available_months":0,"requested_months":months,"execution_mode":"d1","reason":"Calendário D+1 ainda incompleto."}
        result=evaluate(kind,ranks,market,months,spread_bps,stock_exemption,initial_brl,weighting,sector_cap,sectors,rebalance_mode=rebalance_mode)
        result["execution_mode"]="d1"
        if result["status"]=="EXPLORATORY_ONLY":
            result["provenance"]["upstream_manifest"]=manifest
            result["execution_dates"]=[{"month":r["month"],"signal_date":r["signal_date"],"execution_date":r["execution_date"],"covered_prices":len(r["prices"])} for r in market[-(months+1):]]
            result["audit"]["execution"]="ATENÇÃO — execução simulada no fechamento D+1 pela série diária do fornecedor, sem substituição de data; calendário B3 e preços ainda não certificados independentemente."
            result["limitations"].append("Datas do gráfico identificam o mês do sinal; retornos e benchmarks usam fechamentos D+1. Treino IA exclui o último intervalo que termina após o sinal; pesos candidatos são definidos pelos rankings anteriores ao fechamento D+1.")
        return result
    result=evaluate(kind,ranks,market,months,spread_bps,stock_exemption,initial_brl,weighting,sector_cap,sectors,rebalance_mode=rebalance_mode)
    if result["status"]=="EXPLORATORY_ONLY":result["provenance"]["upstream_manifest"]=manifest
    return result


