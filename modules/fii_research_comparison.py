"""Exploratory FII comparison; deliberately separate from verified backtests."""
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from sqlalchemy import text

SQL=Path(__file__).resolve().parents[1]/"database/sql/fii_research_comparison.sql"
MODELS=("bazin_fii","desconto_patrimonial","magic_fii","estrategia_ia","renda_constante","qualidade_premium")
LIMITATIONS=[
    "Universo retrospectivo dos FIIs atualmente identificados e cobertos; viés de sobrevivência.",
    "Sinais usam fechamento e liquidez do mês anterior, documentos entregues antes da entrada e pagamentos passados não ajustados.",
    "Exigidos ao menos dez pagamentos históricos de rendimento; seleção pode excluir fundos legítimos.",
    "Série ajustada do fornecedor, metodologia de proventos não reconciliada; sem adição de dividendos, custos ou impostos.",
    "Execução teórica no fechamento de fim de mês; não constitui retorno total homologado.",
    "CDI calculado das observações disponíveis; calendário independente não reconciliado.",
    "Estratégia IA FII v1: pilar de risco recebe zero, como no motor original preliminar. Vacância de informes trimestrais CVM: valores brutos entre zero e um interpretados provisoriamente como frações, ponderados pela área. Quantidade de imóveis contados por nome/endereço; não homologada."
]

def positive(x):
    if x is None:return None
    v=Decimal(str(x))
    return v if v.is_finite() and v>0 else None

def pct(v):
    return round(float((v-1)*100),4) if v is not None else None

def summarize(rows, models=MODELS, limitations=LIMITATIONS):
    groups=defaultdict(list)
    for r in rows:
        if r["model"] in models:groups[r["model"]].append(r)
    results=[]
    blocked={}
    for name in models:
        data=sorted(groups[name],key=lambda r:r["month"])
        if len(data)!=13 or len({r["month"] for r in data})!=13 or any(r["ranking_months"]!=13 for r in data):
            blocked[name]="Faltam 13 seleções ou observações mensais."
            continue
        months=[int(r["month"][:4])*12+int(r["month"][5:7]) for r in data]
        if any(b-a!=1 for a,b in zip(months,months[1:])):
            blocked[name]="Meses não consecutivos."
            continue
        fixed=dynamic=cdi=Decimal(1)
        points=[]
        for i,r in enumerate(data):
            v=positive(r["fixed_nav"]) if r["fixed_n"]==10 else None
            fixed=v if fixed is not None else None
            if i:
                d=positive(r["dynamic_factor"]) if r["dynamic_n"]==10 else None
                b=positive(r["cdi_factor"]) if r["sessions"] else None
                dynamic=dynamic*d if dynamic is not None and d is not None else None
                cdi=cdi*b if cdi is not None and b is not None else None
            points.append({"month":r["month"],"fixed_pct":pct(fixed),"dynamic_pct":pct(dynamic),"cdi_pct":pct(cdi)})
        results.append({"model":name,"min_eligible":int(data[0]["min_eligible"]),
            "fixed_pct":pct(fixed),"dynamic_pct":pct(dynamic),"cdi_pct":pct(cdi),"monthly":points})
    return {"status":"EXPLORATORY_ONLY","publication_allowed":False,"results":results,
            "blocked":blocked,"limitations":limitations}

def load(engine):
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL statement_timeout = '25s'"))
        conn.execute(text("SET LOCAL jit = off"))
        conn.execute(text("SET LOCAL enable_nestloop = off"))
        rows=conn.execute(text(SQL.read_text(encoding="utf-8"))).mappings().all()
    result=summarize(rows)
    return result
