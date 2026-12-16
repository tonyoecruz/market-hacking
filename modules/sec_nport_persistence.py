"""Private SEC research persistence. Explicit invocation only, no startup hook."""
import json
from sqlalchemy import text
from modules.sec_nport_history import parse

MAX_DB_BYTES = 350 * 1024 * 1024
BATCH = 250
SQL = text("""
INSERT INTO scope3_market_internal.sec_nport_history
(accession,return_id,series_id,class_id,filing_date,report_date,returns_percent,source_digest)
SELECT accession,return_id,series_id,class_id,filing_date,report_date,returns_percent,source_digest
FROM jsonb_to_recordset(CAST(:rows AS jsonb))
AS r(accession text,return_id text,series_id text,class_id text,filing_date date,report_date date,
returns_percent jsonb,source_digest text)
ON CONFLICT (accession,return_id) DO NOTHING
""")
VERIFY = text("""
SELECT count(*) FROM jsonb_to_recordset(CAST(:rows AS jsonb))
AS r(accession text,return_id text,series_id text,class_id text,filing_date date,report_date date,
returns_percent jsonb,source_digest text)
JOIN scope3_market_internal.sec_nport_history h USING (accession,return_id)
WHERE h.class_id IS NOT DISTINCT FROM r.class_id AND h.series_id=r.series_id AND h.filing_date=r.filing_date
AND h.report_date=r.report_date AND h.returns_percent=r.returns_percent
AND NOT h.publication_allowed
""")

def persist(engine, raw):
    with engine.begin() as c:
        c.execute(text("SET LOCAL lock_timeout='5s'"))
        c.execute(text("SET LOCAL statement_timeout='30s'"))
        if not c.execute(text("SELECT pg_try_advisory_xact_lock(731029470)")).scalar():
            raise RuntimeError("SEC import busy")
        count=0
        def flush(rows):
            if c.execute(text("SELECT pg_database_size(current_database())")).scalar()>MAX_DB_BYTES:
                raise ValueError("Database budget exceeded")
            payload={"rows":json.dumps(rows,allow_nan=False)}
            c.execute(SQL,payload)
            if c.execute(VERIFY,payload).scalar()!=len(rows):
                raise ValueError("Conflicting SEC observation")
        rows=[]
        for row in parse(raw):
            rows.append(row)
            count+=1
            if len(rows)==BATCH:
                flush(rows)
                rows=[]
        if rows:
            flush(rows)
        if not count:
            raise ValueError("Empty SEC archive")
        return count
