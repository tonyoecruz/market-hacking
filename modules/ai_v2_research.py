"""Frozen V2 challengers. Never promote using an already-inspected interval."""
from decimal import Decimal
from collections import defaultdict

def summarize(rows):
    out={}
    for kind in ("stocks","fiis","etfs"):
        data=sorted((r for r in rows if r["kind"]==kind),key=lambda r:r["return_month"])
        dates=[int(r["return_month"][:4])*12+int(r["return_month"][5:7]) for r in data]
        complete=len(data)==12 and len(set(dates))==12 and all(b-a==1 for a,b in zip(dates,dates[1:]))
        variants=[]
        for field,label in (("policy_factor","Força relativa + CDI"),("breadth_factor","Força relativa + filtro de mercado")):
            if not complete or any(r[field] is None or r["cdi_factor"] is None for r in data):
                variants.append({"label":label,"status":"INSUFFICIENT_DATA","return_pct":None,"cdi_pct":None})
                continue
            balance=cash=peak=Decimal(1);drawdown=Decimal(0);wins=0;points=[]
            for r in data:
                f=Decimal(str(r[field]));b=Decimal(str(r["cdi_factor"]))
                if not f.is_finite() or not b.is_finite() or min(f,b)<=0:
                    raise ValueError("Invalid factor")
                balance*=f;cash*=b;peak=max(peak,balance)
                drawdown=min(drawdown,balance/peak-1);wins+=int(f>b)
                points.append({"month":r["return_month"],"return_pct":round(float((balance-1)*100),4),"cdi_pct":round(float((cash-1)*100),4)})
            variants.append({"label":label,"status":"RESEARCH_ONLY" if balance>cash else "BELOW_OR_EQUAL_CDI",
                "return_pct":round(float((balance-1)*100),4),"cdi_pct":round(float((cash-1)*100),4),
                "excess_pp":round(float((balance-cash)*100),4),"drawdown_pct":round(float(drawdown*100),4),"winning_months":wins,"monthly":points})
        out[kind]={"version":"SCOPE3-MF-v2-candidates","promotion_allowed":False,"evaluation":"RETROSPECTIVE_ALREADY_INSPECTED",
            "period":"2025-12 a 2026-11","minimum_covered":min((int(r["covered"]) for r in data),default=0),
            "variants":variants,
            "limitations":["Amostra já inspecionada; nenhum teste independente ou promessa de retorno.","Série ajustada do fornecedor ainda não homologada; proventos podem estar ausentes, especialmente em FIIs.","CDI bruto é proxy de reserva, não produto investível sem custos ou tributos. Custos de negociação estimados em 0,20% sobre exposição a risco por mês.","Filtros fixos: retorno de seis meses acima do CDI, retorno de três meses positivo, volatilidade e liquidez; variante defensiva exige metade do universo aprovado.","ETFs restritos ao universo BR de ações domésticas; cobertura mínima de dez ativos por mês."]}
    return out
