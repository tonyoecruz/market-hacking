"""Repeat the frozen V2 SQL on prior annual windows; never promote research."""
from pathlib import Path
from sqlalchemy import text
from modules.ai_v2_research import summarize

SQL=Path(__file__).resolve().parents[1]/"database/sql/ai_v2_research.sql"
WINDOWS=(
    ("2023-11-01","2024-10-01","2023-12 a 2024-11"),
    ("2024-11-01","2025-10-01","2024-12 a 2025-11"),
    ("2025-11-01","2026-10-01","2025-12 a 2026-11"),
)
def query_for(start,end):
    if (start,end) not in {(a,b) for a,b,_ in WINDOWS}:
        raise ValueError("Only frozen annual windows allowed")
    q=SQL.read_text(encoding="utf-8")
    old="date '2025-11-01' AND date '2026-10-01'"
    calendar="date '2025-01-01'"
    if q.count(old)!=1 or q.count(calendar)!=1:
        raise ValueError("Frozen SQL boundaries changed")
    return q.replace(calendar,"date '2023-01-01'").replace(old,f"date '{start}' AND date '{end}'")

def evaluate(engine):
    out={}
    for start,end,period in WINDOWS:
        with engine.begin() as c:
            c.execute(text("SET LOCAL statement_timeout = '25s'"))
            c.execute(text("SET LOCAL jit = off"))
            c.execute(text("SET LOCAL enable_nestloop = off"))
            rows=c.execute(text(query_for(start,end))).mappings().all()
        result=summarize(rows)
        for item in result.values():
            item["period"]=period
            item["evaluation"]="NONOVERLAPPING_RETROSPECTIVE"
            item["promotion_allowed"]=False
        out[period]=result
    return out
