"""Read-only V4 category research; no trading or model promotion."""
from datetime import date
from decimal import Decimal
from pathlib import Path

SQL_DIR=Path(__file__).resolve().parents[1]/"database/sql"
FILES={"fiis":"ai_v4_fii_income.sql","etfs":"ai_v4_global_etf.sql"}

def summarize(rows,key,expected_months):
    rows=list(rows)
    dates=[date.fromisoformat(r["return_month"]+"-01") for r in rows]
    complete=sum(r.get(key) is not None and r.get("cdi_factor") is not None for r in rows)
    if len(rows)!=expected_months or any((b.year-a.year)*12+b.month-a.month!=1 for a,b in zip(dates,dates[1:])) or complete!=expected_months:
        return {"return_pct":None,"complete_months":complete,"status":"INSUFFICIENT_DATA","promotion_allowed":False}
    balance=cash=peak=Decimal(1)
    drawdown=Decimal(0)
    wins=0
    monthly=[]
    pct=lambda x:round(float(x*100),4)
    for r in rows:
        f,b=Decimal(str(r[key])),Decimal(str(r["cdi_factor"]))
        if not f.is_finite() or not b.is_finite() or min(f,b)<=0:
            raise ValueError("Invalid return factor")
        balance*=f;cash*=b;peak=max(peak,balance)
        drawdown=min(drawdown,balance/peak-1);wins+=int(f>b)
        monthly.append({"month":r["return_month"],"return_pct":pct(balance-1),"cdi_pct":pct(cash-1)})
    return {"return_pct":pct(balance-1),"cdi_pct":pct(cash-1),"excess_pp":pct(balance-cash),"drawdown_pct":pct(drawdown),"winning_months":wins,"complete_months":expected_months,"monthly":monthly,"status":"RESEARCH_ONLY" if balance>cash else "BELOW_OR_EQUAL_CDI","promotion_allowed":False}

def evaluate(engine,kind):
    from sqlalchemy import text
    if kind not in FILES:
        raise ValueError("Unknown category")
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL statement_timeout = '25s'"))
        conn.execute(text("SET LOCAL jit = off"))
        conn.execute(text("SET LOCAL enable_nestloop = off"))
        rows=conn.execute(text((SQL_DIR/FILES[kind]).read_text(encoding="utf-8"))).mappings().all()
    rows=sorted(rows,key=lambda r:r["return_month"])
    if len(rows)!=36 or any(r["kind"]!=kind for r in rows):
        raise ValueError("Unexpected category or period")
    out=[]
    for key,label in (("relative_factor","Força relativa trimestral"),("defensive_factor","Filtro defensivo trimestral")):
        result=summarize(rows,key,36)
        result["label"]=label
        result["annual"]=[]
        for i in (0,12,24):
            a=rows[i:i+12]
            r=summarize(a,key,12)
            r.pop("monthly",None)
            r["period"]=a[0]["return_month"]+" a "+a[-1]["return_month"]
            result["annual"].append(r)
        out.append(result)
    return {"version":"V4-ETF-INTERNATIONAL" if kind=="etfs" else "V4-FII-INCOME-SENSITIVITY","period":"2023-12 a 2026-11","promotion_allowed":False,"evaluation":"RETROSPECTIVE_ALREADY_INSPECTED","variants":out}
