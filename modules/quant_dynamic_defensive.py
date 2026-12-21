"""Frozen, experimental quarterly D+1 relative-strength strategy.

Rules v1 fixed before evaluation; no optimization on the inspected period.
Current sector classification and survivor/adjusted-price inputs remain uncertified.
No independent holdout is claimed for already inspected historical observations.
"""
from datetime import date
from math import prod
from types import MappingProxyType

MODEL="ia_dynamic_defensive"
PARAMETERS=MappingProxyType({
    "version":"DYNAMIC_DEFENSIVE_V1",
    "lookbacks":(3,6),
    "rebalance_signal_months":(3,6,9,12),
    "sector_cap":2,
    "min_covered":10,
    "min_coverage":.80,
    "offensive_count":10,
    "diversified_stock_weight":.05,
    "etf":"IVVB11",
    "etf_weight":.25,
    "minimum_relative_excess":0.,
    "cash":"CDI",
    "execution":"D+1",
})
CASH=PARAMETERS["cash"]
ETF=PARAMETERS["etf"]

def positive(x):
    try:
        from math import isfinite
        return isfinite(float(x)) and float(x)>0
    except (ValueError,TypeError):
        return False

def cdi_rate(days):
    return .225 if days<=180 else .20 if days<=360 else .175 if days<=720 else .15

def _day(row):
    return date.fromisoformat(str(row["execution_date"])[:10])

def _signal(t,market,cdi,end):
    """end is the last execution boundary already known at signal time."""
    out=[]
    for n in PARAMETERS["lookbacks"]:
        if end<n:return None
        marks=[row["prices"].get(t) for row in market[end-n:end+1]]
        rates=cdi[end-n:end]
        if not all(positive(x) for x in marks+rates):return None
        factor=float(marks[-1])/float(marks[0])
        out.append((factor-1,factor-prod(rates)))
    return out

def allocation(market,cdi,i,candidates,sectors):
    """Select only using data known before this month's D+1 execution."""
    if not market[i].get("signal_date") or not market[i].get("execution_date"):
        return None,"D1_REQUIRED"
    end=i-1
    if end<max(PARAMETERS["lookbacks"]):
        return None,"WARMUP"
    signal=str(market[i]["signal_date"])[:10]
    if not all(row.get("execution_date") and str(row["execution_date"])[:10]<=signal
               for row in market[end-6:end+1]):
        return None,"TRAINING_DATE_NOT_KNOWN"
    universe=sorted(set(candidates)-{ETF,CASH})
    if not universe:return None,"NO_SIGNAL_UNIVERSE"
    ranked=[];covered=0
    for t in universe:
        if not sectors.get(t):continue
        momentum=_signal(t,market,cdi,end)
        if momentum is None:continue
        covered+=1
        if all(ret>0 and relative>PARAMETERS["minimum_relative_excess"] for ret,relative in momentum):
            ranked.append((t,momentum[1][1],momentum[0][1]))
    if covered<PARAMETERS["min_covered"] or covered/len(universe)<PARAMETERS["min_coverage"]:
        return None,"INSUFFICIENT_SIGNAL_COVERAGE"
    picked=[];counts={}
    for t,_,_ in sorted(ranked,key=lambda x:(-x[1],-x[2],x[0])):
        sector=sectors[t]
        if counts.get(sector,0)>=PARAMETERS["sector_cap"]:continue
        counts[sector]=counts.get(sector,0)+1;picked.append(t)
        if len(picked)==PARAMETERS["offensive_count"]:break
    etf_signal=_signal(ETF,market,cdi,end)
    etf_ok=etf_signal is not None and all(r>0 and e>0 for r,e in etf_signal)
    if len(picked)==PARAMETERS["offensive_count"]:
        target={t:1/len(picked) for t in picked};regime="Ofensivo"
    elif picked:
        target={t:PARAMETERS["diversified_stock_weight"] for t in picked}
        if etf_ok:target[ETF]=PARAMETERS["etf_weight"]
        target[CASH]=1-sum(target.values());regime="Diversificado"
    else:
        target={CASH:1.};regime="Defensivo"
    return {"target":target,"regime":regime,"covered":covered,"universe":len(universe),
            "etf_signal":"FAVORABLE" if etf_ok else "UNAVAILABLE" if etf_signal is None else "NOT_FAVORABLE",
            "training_end":str(market[end]["execution_date"])[:10]},None

def simulate(market,cdi,start,candidates,sectors,fee,initial_brl,stock_exemption=False,tax=False):
    """Full quarterly redemption and reallocation, including the CDI proxy.

    Trading fees apply only to securities. Stock and ETF realized gains and loss
    ledgers are separate; CDI is taxed on positive earnings by exact lot age.
    CDI held at valuation is shown net of a hypothetical redemption provision
    in the tax view. No hypothetical final stock/ETF liquidation; no IOF
    (regular quarterly holdings exceed 30 days; earlier marks are indicative).
    """
    h={};basis={};cash_start=None;loss={"stocks":0.,"etf":0.}
    factors=[];turn=[];decisions=[];ledger=[];paid=0.;started=False
    last_nav=float(initial_brl)
    for i in range(start,len(market)-1):
        row=market[i];nxt=market[i+1];day=_day(row);next_day=_day(nxt)
        scheduled=int(row["month"][5:7]) in PARAMETERS["rebalance_signal_months"]
        if not started and not scheduled:
            factors.append(None);turn.append(None);continue
        tx=0.
        if scheduled:
            decision,reason=allocation(market,cdi,i,candidates.get(row["month"],()),sectors)
            if decision is None:
                decisions.append({"signal_date":row["signal_date"],"execution_date":row["execution_date"],"regime":"Bloqueado","reason":reason})
                h={};basis={};cash_start=None;loss={"stocks":0.,"etf":0.};last_nav=float(initial_brl);started=False
                factors.append(None);turn.append(None);continue
            target=decision["target"]
            # Verify prices only after the target is frozen. Never select replacements at D+1.
            if any(t!=CASH and not positive(row["prices"].get(t)) for t in set(target)|set(h)):
                decisions.append({"signal_date":row["signal_date"],"execution_date":row["execution_date"],"regime":"Bloqueado","reason":"MISSING_D1_PRICE"})
                h={};basis={};cash_start=None;loss={"stocks":0.,"etf":0.};last_nav=float(initial_brl);started=False
                factors.append(None);turn.append(None);continue
            total=sum(h.values()) if started else float(initial_brl)
            sale=sum(v for t,v in h.items() if t!=CASH)
            stock_sales=sum(v for t,v in h.items() if t not in (CASH,ETF))
            gains={"stocks":0.,"etf":0.};due={"stocks":0.,"etf":0.,"cdi":0.}
            if tax and started:
                for t,v in h.items():
                    if t==CASH:
                        due["cdi"]=max(0.,v-basis[t])*cdi_rate((day-cash_start).days)
                    else:gains["etf" if t==ETF else "stocks"]+=v*(1-fee)-basis[t]
                for k,g in gains.items():
                    if g<0:loss[k]-=g
                    elif not (k=="stocks" and stock_exemption and stock_sales<=20000.):
                        offset=min(loss[k],g);loss[k]-=offset;due[k]=(g-offset)*.15
            ir=sum(due.values());paid+=ir
            available=total-sale*fee-ir
            risk_weight=1-target.get(CASH,0.)
            if available<=0:
                h={};basis={};cash_start=None;loss={"stocks":0.,"etf":0.};last_nav=float(initial_brl);started=False;factors.append(None);turn.append(None);continue
            allocated=available/(1+fee*risk_weight)
            h={t:allocated*w for t,w in target.items() if w>0}
            basis={t:v*(1 if t==CASH else 1+fee) for t,v in h.items()}
            cash_start=day if CASH in h else None
            tx=(sale+allocated*risk_weight)/(2*total)
            started=True
            decisions.append({**decision,"signal_date":row["signal_date"],"execution_date":row["execution_date"]})
            ledger.append({"date":row["execution_date"],"stock_sales_brl":round(stock_sales,2),"ir_brl":round(ir,2),
                "stock_ir_brl":round(due["stocks"],2),"etf_ir_brl":round(due["etf"],2),"cdi_ir_brl":round(due["cdi"],2)})
        if not started:
            factors.append(None);turn.append(None);continue
        after={}
        for t,v in h.items():
            if t==CASH:
                f=cdi[i]
                if not positive(f):break
            else:
                a,b=row["prices"].get(t),nxt["prices"].get(t)
                if not positive(a) or not positive(b):break
                f=float(b)/float(a)
            after[t]=v*f
        if len(after)!=len(h):
            h={};basis={};cash_start=None;loss={"stocks":0.,"etf":0.};last_nav=float(initial_brl);started=False;factors.append(None);turn.append(None);continue
        h=after
        provision=max(0.,h[CASH]-basis[CASH])*cdi_rate((next_day-cash_start).days) if tax and CASH in h else 0.
        nav=sum(h.values())-provision
        if nav<=0:
            h={};basis={};cash_start=None;loss={"stocks":0.,"etf":0.};last_nav=float(initial_brl);started=False;factors.append(None);turn.append(None);continue
        factors.append(nav/last_nav);turn.append(tx);last_nav=nav
    return {"factors":factors,"turn":turn,"decisions":decisions,"ledger":ledger,"ir_brl":round(paid,2) if factors and all(positive(f) for f in factors) else None}

def comparison(market,cdi,ibov,start,candidates,sectors,fee,initial_brl,stock_exemption):
    from modules.quant_comparison import metrics,line,regime_summary,cdi_after_tax
    window=[r["month"] for r in market[start:]]
    bench=cdi[start:];ib=ibov[start:]
    gross=simulate(market,cdi,start,candidates,sectors,0.,initial_brl)
    net=simulate(market,cdi,start,candidates,sectors,fee,initial_brl)
    taxed=simulate(market,cdi,start,candidates,sectors,fee,initial_brl,stock_exemption,True)
    gf,nf,tf=gross["factors"],net["factors"],taxed["factors"]
    gm,nm=metrics(gf,bench,ib,gross["turn"]),metrics(nf,bench,ib,net["turn"])
    complete=[i for i,f in enumerate(nf) if positive(f)]
    partial=None
    if complete and complete==list(range(complete[0],complete[-1]+1)):
        a,b=complete[0],complete[-1]+1
        partial={"from":window[a],"to":window[b],"months":b-a,
            "metrics":metrics(nf[a:b],bench[a:b],ib[a:b],net["turn"][a:b]),
            "gross_metrics":metrics(gf[a:b],bench[a:b],ib[a:b]),
            "tax_metrics":None}
        ct=cdi_after_tax(bench[a:b],market[start+a:start+b+1])
        if ct:partial["tax_metrics"]=metrics(tf[a:b],ct["factors"],ib[a:b])
    tax_return=100*(prod(tf)-1) if tf and all(positive(x) for x in tf) else None
    return {"model":MODEL,"metrics":nm,"gross":gm,
        "tax":{"status":"ESTIMATE_ADJUSTED_PRICE_PROXY" if tax_return is not None else "INSUFFICIENT_DATA",
               "return_pct":tax_return,"factors":tf,"ir_brl":taxed["ir_brl"],"ledger":taxed["ledger"]},
        "points":line(nf,window,True),"gross_points":line(gf,window,True),
        "matrix":[],"rolling":{},"entry_sensitivity":[],"complete_months":len(complete),
        "partial":partial,"regime":regime_summary(nf,bench,ib),"defensive_decisions":net["decisions"],
        "frozen_parameters":dict(PARAMETERS),"validation":"WALK_FORWARD_RULES_FROZEN_RETROSPECTIVE_NOT_INDEPENDENT",
        "coverage_reason":None if nm else "Aquecimento ou cobertura D+1 insuficiente para a janela integral; sem preenchimento por CDI.",
        "critique":["Parâmetros v1 congelados: trimestre civil, força relativa 3/6 meses, no máximo dois ativos por setor.",
                    "Universo de candidatos: união dos Top 10 dos rankings do mês do sinal; classificação setorial atual, não histórica.",
                    "Ofensivo: dez ações a 10%; diversificado: 5% por ação elegível e até 25% IVVB11 se também superar CDI; saldo em CDI. Defensivo: 100% CDI.",
                    "Custos por ponta nas ações/ETF; zeragem trimestral, IR realizado por categoria e CDI com prazo exato. CDI líquido inclui provisão de resgate; sem liquidação final de ações/ETF.",
                    "Walk-forward temporal em dados retrospectivos já examinados; não é amostra independente nem validação prospectiva."]}

