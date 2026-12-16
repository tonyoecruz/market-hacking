"""Offline historical ranking -> portfolio simulation orchestration.

Only use independently reviewed point-in-time research datasets. This module
does not authenticate vendor rights, fetch data, or publish performance.
No live tables, current prices, automatic filling or future values.
"""
from datetime import date
from modules.financial_reference_rates import compound_bcb
import re
import numpy as np
import pandas as pd
from routes.engines.strategy_backtest import Snapshot, simulate, compare, IncompleteHistory
from routes.engines.spreadsheet_engine import SPREADSHEET_PRESETS,apply_spreadsheet_mode
from routes.engines.teorico_engine import apply_teorico_mode
from routes.engines.fiis_engine import apply_fiis_strategy
from routes.engines.etfs_engine import apply_etfs_strategy

# Explicit prerequisites prevent legacy missing-field fallbacks.
STOCK_AI=("lpa","vpa","roic","ev_ebit","margem_liquida","cagr_lucros",
          "cagr_receitas","div_pat","liq_corrente","dy","setor")
THEORY={"graham":("pl","pvp","lpa","vpa"),"bazin":("dy","div_pat"),
 "greenblatt":("setor","roic","ev_ebit"),"dividendos":("dy","payout"),
 "valor":("ev_ebitda","pvp"),"crescimento":("pl","cagr_lucros"),
 "rentabilidade":("margem_liquida","div_liq_ebitda","roe","roic"),
 "gordon":("dy",),"small_caps":("valor_mercado","pl")}
FII={k:("pvp","dy") for k in ("renda_constante","desconto_patrimonial","bazin_fii","magic_fii","qualidade_premium","estrategia_ia")}
FII["renda_constante"]+=("vacancia",)
FII["qualidade_premium"]+=("vacancia","qtd_imoveis","segmento")
ETF={"boglehead":("taxa_admin","patrimonio_liquido"),
 "sharpe":("retorno_12m","volatilidade","risk_free_12m"),
 "momentum":("patrimonio_liquido","retorno_12m"),"renda_etf":("dy",),
 "estrategia_ia":("taxa_admin","patrimonio_liquido","retorno_12m","volatilidade",
                 "asset_class","metrics_verified","is_leveraged")}
BASE=("price","liquidezmediadiaria")
TEXT={"setor","segmento","asset_class"}
BOOL={"metrics_verified","is_leveraged"}

def registry(kind):
    if kind=="stocks":
        result={f"planilha:{k}":("planilha",k,tuple(c[0] for c in v["criteria"]))
                for k,v in SPREADSHEET_PRESETS.items()}
        result.update({f"teorico:{k}":("teorico",k,v) for k,v in THEORY.items()})
        result["estrategia_ia"]=("teorico","estrategia_ia",STOCK_AI)
        return result
    if kind=="fiis":return {k:("fiis",k,v) for k,v in FII.items()}
    if kind=="etfs":return {k:("etfs",k,v) for k,v in ETF.items()}
    raise ValueError("Unknown category")

def validate_frame(frame,cutoff,required,kind,market='BR'):
    columns=set(BASE+required+("asset_id","ticker","market","available_on","evidence_digest","data_verified"))
    if not columns.issubset(frame.columns):
        raise IncompleteHistory("Missing fields: "+", ".join(sorted(columns-set(frame.columns))))
    if market not in ("BR","US") or frame.empty or not frame.market.eq(market).all():
        raise IncompleteHistory("Historical market mismatch")
    if market=="US":
        if kind!="etfs":
            raise IncompleteHistory("US universe currently supports ETFs only")
        if "currency" not in frame or not frame.currency.eq("USD").all():
            raise IncompleteHistory("USD historical observations required")
    elif "currency" in frame and not frame.currency.eq("BRL").all():
        raise IncompleteHistory("BRL historical observations required")
    if frame.asset_id.isna().any() or frame.asset_id.duplicated().any() or frame.ticker.duplicated().any():
        raise IncompleteHistory("Ambiguous asset identity")
    if not all(isinstance(x,str) and 0<len(x)<=80 for x in frame.asset_id):
        raise IncompleteHistory("Invalid asset identity")
    if not frame.data_verified.map(lambda x:isinstance(x,(bool,np.bool_)) and bool(x)).all():
        raise IncompleteHistory("Unverified historical observations")
    if not all(type(x) is date and x<=cutoff for x in frame.available_on):
        raise IncompleteHistory("Future or unknown field availability")
    if not all(isinstance(x,str) and re.fullmatch("[0-9a-f]{64}",x) for x in frame.evidence_digest):
        raise IncompleteHistory("Missing historical evidence")
    d=frame.sort_values("asset_id",kind="mergesort").reset_index(drop=True).copy()
    for key in set(BASE+required):
        if key in TEXT:
            if not d[key].map(lambda x:isinstance(x,str) and bool(x.strip())).all():
                raise IncompleteHistory("Missing classification: "+key)
        elif key in BOOL:
            if not d[key].map(lambda x:isinstance(x,(bool,np.bool_))).all():
                raise IncompleteHistory("Invalid flag: "+key)
        else:
            v=pd.to_numeric(d[key],errors="coerce")
            if not np.isfinite(v).all():raise IncompleteHistory("Incomplete metric: "+key)
            d[key]=v
    if (d.price<=0).any() or (d.liquidezmediadiaria<0).any():
        raise IncompleteHistory("Invalid price or liquidity")
    if "dy" in required and not d.dy.between(0,.30).all():
        raise IncompleteHistory("Unreviewed dividend-yield outlier")
    if kind=="etfs":
        if "asset_class" not in d or d.asset_class.nunique()!=1:
            raise IncompleteHistory("ETF comparison must use one verified asset class")
    return d

def run_model(d,mode,key):
    if mode=="planilha":
        ranked,notes,_,_=apply_spreadsheet_mode(d,key)
    elif mode=="teorico":
        ranked,_,notes=apply_teorico_mode(d,key)
    elif mode=="fiis":
        ranked,_,notes=apply_fiis_strategy(d,key)
    elif key=="sharpe":
        # Historical risk-free return supplied as of cutoff, not today's Selic.
        if d.risk_free_12m.nunique()!=1 or not d.risk_free_12m.between(0,1).all():
            raise IncompleteHistory("Inconsistent historical risk-free rate")
        if not d.volatilidade.between(0,3,inclusive="right").all():
            raise IncompleteHistory("Invalid volatility")
        if not d.retorno_12m.between(-1,5).all():
            raise IncompleteHistory("Invalid historical return")
        ranked=d.assign(_sharpe=(d.retorno_12m-d.risk_free_12m)/d.volatilidade).sort_values(
            ["_sharpe","asset_id"],ascending=[False,True],kind="mergesort")
        notes=["Historical Sharpe variant: verified trailing risk-free rate instead of fixed current Selic."]
    else:
        ranked,_,notes=apply_etfs_strategy(d,key)
    if len(ranked)<10 or "asset_id" not in ranked:
        raise IncompleteHistory("Fewer than ten eligible assets")
    ids=tuple(ranked.head(10).asset_id)
    if len(set(ids))!=10 or not set(ids).issubset(set(d.asset_id)):
        raise IncompleteHistory("Invalid ranked identities")
    return ids,notes

def reference_context(dates, rows, market, *, expected_sessions=None, series=None):
    """BR compounded cash benchmark or US prior-day annual yield evidence."""
    from decimal import Decimal
    if market not in ("BR","US") or len(dates)!=13 or any(a>=b for a,b in zip(dates,dates[1:])):
        raise IncompleteHistory("Invalid reference calendar")
    allowed=("SGS11","SGS12") if market=="BR" else ("DGS3MO",)
    selected=series or allowed[0]
    if selected not in allowed:
        raise IncompleteHistory("Reference market mismatch")
    indexed={}
    for row in rows:
        if row["series"]!=selected:
            continue
        day=date.fromisoformat(row["observation_date"])
        unit="percent_daily" if market=="BR" else "percent_annual"
        value=Decimal(str(row["value"]))
        if day in indexed or row["unit"]!=unit or not value.is_finite() or not -100<value<=100 or not re.fullmatch("[0-9a-f]{64}",row["source_digest"]):
            raise IncompleteHistory("Invalid or duplicate reference evidence")
        indexed[day]=row
    if market=="US":
        prior=[]
        for cutoff in dates:
            candidates=[d for d in indexed if d<cutoff and (cutoff-d).days<=7]
            if not candidates:
                raise IncompleteHistory("Missing recent DGS3MO observation")
            row=indexed[max(candidates)]
            prior.append({"cutoff":cutoff.isoformat(),"observation_date":row["observation_date"],
                          "annual_yield_percent":str(row["value"]),"source_digest":row["source_digest"]})
        return {"series":selected,"kind":"annual_yield_only","observations":prior}
    if expected_sessions is None:
        raise IncompleteHistory("Independent BCB business-day calendar required")
    sessions=list(expected_sessions)
    if any(type(d) is not date for d in sessions) or len(set(sessions))!=len(sessions):
        raise IncompleteHistory("Invalid reference sessions")
    expected={d for d in sessions if dates[0]<d<=dates[-1]}
    observed={d for d in indexed if dates[0]<d<=dates[-1]}
    if expected!=observed:
        raise IncompleteHistory("Incomplete or unexpected BCB daily observations")
    factors=[]
    for a,b in zip(dates,dates[1:]):
        days=sorted(d for d in expected if a<d<=b)
        if not days:
            raise IncompleteHistory("Empty monthly reference interval")
        factors.append(float(1+compound_bcb([indexed[d] for d in days])))
    return {"series":selected,"kind":"gross_compounded_cash","factors":factors,
            "source_digests":sorted({indexed[d]["source_digest"] for d in expected})}

def run_comparison(kind,dates,frames,monthly_factors,benchmark_factors,*,version,
                   evidence_digest,benchmark_id,cost_bps=0,strategies=None,market='BR',
                   benchmark_currency=None,risk_free_currency=None,reference_rows=None,
                   reference_series=None,reference_sessions=None,sec_annual_rows=None):
    """Compare only completed strategies; list blocked models and reasons.
    All frame metadata are upstream assertions and require independent review.
    No production publication. ETF Sharpe is explicitly a historical variant.
    """
    if not isinstance(version,str) or not re.fullmatch("[0-9a-f]{40}",version):
        raise IncompleteHistory("Exact strategy code commit required")
    if not isinstance(evidence_digest,str) or not re.fullmatch("[0-9a-f]{64}",evidence_digest):
        raise IncompleteHistory("Reviewed dataset digest required")
    if not isinstance(benchmark_id,str) or not benchmark_id.strip():
        raise IncompleteHistory("Verified benchmark identity required")
    if len(dates)!=13 or set(frames)!=set(dates):
        raise IncompleteHistory("Thirteen complete point-in-time frames required")
    if market not in ("BR","US") or (market=="US" and kind!="etfs"):
        raise IncompleteHistory("Unsupported historical universe")
    currency="USD" if market=="US" else "BRL"
    if market=="US" and (benchmark_currency!=currency or risk_free_currency!=currency):
        raise IncompleteHistory("US benchmark and risk-free currency must be USD")
    if any(v is not None and v!=currency for v in (benchmark_currency,risk_free_currency)):
        raise IncompleteHistory("Historical reference currency mismatch")
    references=None
    if reference_rows is not None:
        references=reference_context(dates,reference_rows,market,expected_sessions=reference_sessions,series=reference_series)
        if references["kind"]=="gross_compounded_cash":
            if benchmark_factors is not None:
                raise IncompleteHistory("Do not mix supplied and derived benchmarks")
            if benchmark_id!=references["series"]:
                raise IncompleteHistory("Benchmark identity does not match BCB series")
            benchmark_factors=references["factors"]
        elif benchmark_factors is None:
            raise IncompleteHistory("DGS3MO is not a realized return benchmark")
    sec_summary=None
    if sec_annual_rows is not None:
        if market!='US' or kind!='etfs':
            raise IncompleteHistory('SEC annual evidence is limited to US ETF research')
        from modules.sec_trailing_return_adapter import attach_sec_evidence
        rows=list(sec_annual_rows)
        try:
            frames={cutoff:attach_sec_evidence(frames[cutoff],rows,cutoff) for cutoff in dates}
        except (ValueError,KeyError,TypeError) as exc:
            raise IncompleteHistory('Invalid SEC annual evidence: '+str(exc)) from exc
        sec_summary={cutoff.isoformat():sum(e is not None for e in frames[cutoff].sec_fund_reported_evidence)
                     for cutoff in dates}
    spec=registry(kind)
    chosen=list(spec) if strategies is None else list(strategies)
    if not chosen or len(set(chosen))!=len(chosen) or not set(chosen).issubset(spec):
        raise ValueError("Unknown or duplicate strategy")
    initial={};dynamic={};blocked={};notes={}
    for name in chosen:
        mode,key,required=spec[name]
        try:
            snapshots={}
            for cutoff in dates:
                d=validate_frame(frames[cutoff],cutoff,required,kind,market)
                ids,n=run_model(d,mode,key)
                snapshots[cutoff]=Snapshot(cutoff,max(d.available_on),ids,version,evidence_digest)
                notes[name]=n
            a=simulate(dates,snapshots,monthly_factors,benchmark_factors,version,cost_bps=cost_bps)
            b=simulate(dates,snapshots,monthly_factors,benchmark_factors,version,rebalance=True,cost_bps=cost_bps)
            initial[name]=a;dynamic[name]=b
        except IncompleteHistory as exc:
            blocked[name]=str(exc)
    ranking=[{"strategy":k,**v} for k,v in compare(initial)] if initial else []
    return {"status":"RESEARCH_ONLY","publication_allowed":False,"kind":kind,
            "market":market,"currency":currency,"benchmark_id":benchmark_id,"evidence_digest":evidence_digest,
            "complete":not blocked and len(initial)==len(chosen),"ranking":ranking,
            "dynamic":dynamic,"blocked":blocked,"notes":notes,"financial_references":references,"sec_fund_reported_coverage":sec_summary}
