"""SCOPE3 Estratégia IA v1: deterministic, auditable multi-factor research screen.

No LLM-generated financial inputs, no historical performance claim. All rankings
are preliminary until source dates, corporate actions and point-in-time tests
are validated. Percentile scores are relative to the eligible peer universe.
"""
import numpy as np
import pandas as pd

SCORE = {"key": "ai_score", "label": "Score IA (0–100)", "pct": False}
DISCLAIMER = ("Estratégia IA v1: triagem multifator experimental, não previsão de retorno. "
              "Modelo legado em revisão: meta CDI não demonstrada; candidatos V2 no comparativo histórico. Sem validação independente. "
              "Score relativo de 0 a 100, não probabilidade de lucro.")

def num(df, key):
    if key not in df:
        return pd.Series(np.nan, index=df.index, dtype=float)
    return pd.to_numeric(df[key], errors="coerce").replace([np.inf,-np.inf],np.nan)

def finite(df, key, lo=None, hi=None, strict=False):
    s=num(df,key)
    valid=s.notna()
    if lo is not None: valid &= (s>lo if strict else s>=lo)
    if hi is not None: valid &= s<=hi
    return s.where(valid)

def rank(s, lower=False):
    # Midrank percentile: a constant or singleton never receives 100.
    n=int(s.notna().sum())
    if n==0: return s
    return ((s.rank(method="average",ascending=not lower)-0.5)/n*100).clip(0,100)

def blend(parts):
    # Fixed weights, missing factor is not a positive signal. No redistribution.
    return sum(weight*series.fillna(0) for weight,series in parts)

def base(df, min_liq):
    if not {"ticker","market"}.issubset(df.columns):
        return df.iloc[:0].copy()
    out=df.copy()
    out=out[out["ticker"].astype(str).str.fullmatch(r"[A-Z0-9.\-]{1,20}",na=False)]
    out=out[out["market"].isin(["BR","US"])]
    out=out[~out.duplicated(["market","ticker"],keep=False)].copy()
    return out[(num(out,"price")>0)&(num(out,"liquidezmediadiaria")>=max(1,min_liq))].reset_index(drop=True)

def finalize(df, groups):
    # Equal factor definitions for all eligible rows; a penalty for a weak pillar.
    pillars=pd.DataFrame({name:series.fillna(0).clip(0,100) for name,weight,series in groups})
    for name,weight,series in groups:
        df["ai_"+name]=pillars[name].round(2)
    composite=sum(weight*pillars[name] for name,weight,_ in groups)
    df["ai_score"]=(0.90*composite+0.10*pillars.min(axis=1)).round(2)
    df["ai_model"]="SCOPE3-MF-v1"
    df["ai_status"]="PRELIMINAR"
    return df.sort_values(["ai_score","market","ticker"],ascending=[False,True,True],kind="mergesort")

def stocks(df,min_liq):
    notes=[DISCLAIMER,"Ações: valor 30%, qualidade 25%, crescimento 15%, solidez 20%, renda 10%; penalidade adicional de 10% pelo pilar mais fraco.",
           "Graham, Magic/Greenblatt, valor, crescimento, rentabilidade e dividendos combinados por fatores sem somar rankings duplicados.",
           "Payout e histórico de dividendos não homologados: componente renda limitado. Financeiras excluídas (EV/EBIT e dívida não comparáveis)."]
    d=base(df,min_liq)
    if d.empty: return d, notes+["Nenhuma ação com dados básicos válidos."]
    if (d.market=="US").any():
        notes.append("EUA: cobertura e unidades dos fundamentos ainda não homologadas; classificação IA indisponível nesta versão.")
    d=d[d.market=="BR"].copy()
    sector=d["setor"].fillna("").astype(str).str.lower() if "setor" in d else pd.Series("",index=d.index)
    d=d[sector.ne("") & ~sector.str.contains(r"banc|segur|financeir|previd|intermedia",regex=True)].copy()
    # Price and per-share fundamentals must be positive. Avoid negative multiples
    # and nonoperating businesses. Debt/growth can be negative and remain meaningful.
    for key in ("lpa","vpa","roic","ev_ebit","liq_corrente"):
        d=d[num(d,key)>0].copy()
    d=d[finite(d,"roic",0,3,True).notna() & finite(d,"div_pat",-10,10).notna() &
        finite(d,"cagr_lucros",-1,5).notna()].copy()
    if len(d)<5: return d.iloc[:0],notes+["Menos de cinco ações comparáveis com critérios essenciais válidos."]
    p=num(d,"price"); lpa=num(d,"lpa"); vpa=num(d,"vpa")
    # Recompute from the same stored price, never mix old price ratios.
    ey=lpa/p; by=vpa/p; ebit=1/num(d,"ev_ebit")
    value=blend([(0.4,rank(ey)),(0.3,rank(by)),(0.3,rank(ebit))])
    quality=blend([(0.75,rank(num(d,"roic"))),(0.25,rank(finite(d,"margem_liquida",-1,1)))])
    growth=blend([(0.8,rank(num(d,"cagr_lucros"))),(0.2,rank(finite(d,"cagr_receitas",-1,5)))])
    safety=blend([(0.65,rank(num(d,"div_pat"),lower=True)),(0.35,rank(num(d,"liq_corrente")))])
    dy=finite(d,"dy",0,0.30)
    # Yield above 10% does not mechanically outrank sustainable income.
    income=(dy/0.10).clip(0,1)*100*(1-((dy-0.10).clip(0,0.20)/0.20))
    income=income*0.65  # no validated payout / recurring dividend history
    d["ai_graham_value"]=np.sqrt(22.5*lpa*vpa)
    d["ai_graham_upside"]=(d["ai_graham_value"]/p-1)*100
    d["ai_pl"]=p/lpa; d["ai_pvp"]=p/vpa
    # Safety for JSON even with extreme finite source inputs.
    d=d.replace([np.inf,-np.inf],np.nan)
    groups=[("value",0.30,value),("quality",0.25,quality),("growth",0.15,growth),
            ("safety",0.20,safety),("income",0.10,income)]
    return finalize(d,groups),notes

def fiis(df,min_liq):
    notes=[DISCLAIMER,"FIIs: valor 30%, renda 30%, liquidez 20%, qualidade/risco 20%; penalidade pelo pilar mais fraco.",
           "Renda Constante, Desconto Patrimonial, Bazin e Magic FII combinados; renda elevada e desconto excessivo não garantem qualidade.",
           "Vacância, concentração, inadimplência, alavancagem e recorrência dos proventos indisponíveis: pilar de risco sem pontuação, resultado apenas preliminar."]
    d=base(df,max(500000,min_liq))
    d=d[d.market=="BR"].copy() if "market" in d else d
    d=d[finite(d,"pvp",0.4,1.5).notna() & finite(d,"dy",0.01,0.20).notna()].copy()
    if len(d)<5: return d.iloc[:0],notes+["Menos de cinco FIIs com preço, DY, P/VP e liquidez válidos."]
    pvp=num(d,"pvp"); dy=num(d,"dy")
    # Discount preferred but very deep discounts penalized. DY capped and tapered.
    value=(100*(1-(pvp-0.85).abs()/0.65)).clip(0,100)
    income=(dy/0.10).clip(0,1)*100*(1-((dy-0.10).clip(0,0.10)/0.10)*0.75)
    liquidity=rank(num(d,"liquidezmediadiaria"))
    safety=pd.Series(0.0,index=d.index)
    d["ai_dy_pct"]=(dy*100).round(2)
    return finalize(d,[("value",0.30,value),("income",0.30,income),
                       ("liquidity",0.20,liquidity),("safety",0.20,safety)]),notes

def etfs(df,min_liq):
    notes=[DISCLAIMER,"ETFs: custos 25%, retorno ajustado ao risco 30%, retorno 20%, liquidez 15%, tamanho 10%.",
           "ETF não é uma ação: compare apenas fundos não alavancados da mesma classe e mercado. Não premiar DY elevado isoladamente.",
           "Taxa, patrimônio, retorno total 12m e volatilidade anualizada devem ter unidades e fonte homologadas; sem proxy de liquidez para Sharpe."]
    required=("taxa_admin","patrimonio_liquido","retorno_12m","volatilidade","asset_class","market",
              "metrics_verified","is_leveraged")
    if any(k not in df for k in required):
        return df.iloc[:0].copy(),notes+["Dados essenciais ainda não disponíveis no Supabase. Nenhum Top 10 fabricado."]
    d=base(df,min_liq)
    # Canonical numeric units: decimal ratios (0.01 = 1%); metrics_verified
    # is a future ingestion contract, never inferred from non-null values.
    d=d[d.metrics_verified.eq(True)&d.is_leveraged.eq(False)].copy()
    d=d[finite(d,"taxa_admin",0,0.10).notna()&
        finite(d,"patrimonio_liquido",50000000).notna()&
        finite(d,"retorno_12m",-1,5).notna()&
        finite(d,"volatilidade",0,3,True).notna()].copy()
    pieces=[]
    for _,g in d.groupby(["market","asset_class"],dropna=True):
        if len(g)<5: continue
        g=g.copy()
        # Return / volatility is NOT Sharpe: no risk-free rate supplied.
        risk_adjusted=num(g,"retorno_12m")/num(g,"volatilidade")
        groups=[("cost",0.25,rank(num(g,"taxa_admin"),True)),
                ("risk_return",0.30,rank(risk_adjusted)),
                ("momentum",0.20,rank(num(g,"retorno_12m"))),
                ("liquidity",0.15,rank(num(g,"liquidezmediadiaria"))),
                ("size",0.10,rank(num(g,"patrimonio_liquido")))]
        pieces.append(finalize(g,groups))
    if not pieces: return d.iloc[:0],notes+["Não há cinco ETFs comparáveis com métricas verificadas."]
    return pd.concat(pieces).sort_values(["ai_score","market","ticker"],ascending=[False,True,True]),notes

def apply_ai_strategy(df,kind,min_liq=500000):
    models={"stocks":stocks,"fiis":fiis,"etfs":etfs}
    if kind not in models: raise ValueError("Unknown asset class")
    ranked,notes=models[kind](df,min_liq)
    eligible=len(ranked)
    notes.append(f"{eligible} ativos elegíveis; exibindo até 10 em ordem decrescente do score.")
    return ranked.head(10),SCORE.copy(),notes,eligible
