"""Retrospective CVM FIIM balances; not eligible historical investment inputs."""
import csv,io,zipfile
from collections import defaultdict
from datetime import date
from decimal import Decimal,InvalidOperation
from sqlalchemy import text
from scripts.audit_cvm_history_sources import BASE,download,MAX_MEMBER
from modules.historical_import import canonical,digest,MAX_DB_BYTES,MAX_PAYLOAD

BATCH="cvm_fiim_202512_202611_retrospective_v1"
MONTHS=["202512"]+[f"2026{m:02d}" for m in range(1,12)]
TYPES={"FIIM","CLASSES FIIM"}

def parse_month(raw,month):
    by_fund=defaultdict(dict); conflicts=set()
    src=digest(raw)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        name=f"balancete_fie_{month}.csv"
        if z.getinfo(name).file_size>MAX_MEMBER:raise ValueError("Oversize FIIM file")
        with z.open(name) as fh:
            reader=csv.DictReader(io.TextIOWrapper(fh,encoding="latin-1"),delimiter=";")
            required={"TP_FUNDO_CLASSE","CNPJ_FUNDO_CLASSE","DT_COMPTC","PLANO_CONTA_BALCTE","CD_CONTA_BALCTE","VL_SALDO_BALCTE"}
            if not required.issubset(reader.fieldnames or []):raise ValueError("Unknown FIIM schema")
            for r in reader:
                if r["TP_FUNDO_CLASSE"] not in TYPES:continue
                entity="".join(ch for ch in r["CNPJ_FUNDO_CLASSE"] if ch.isdigit())
                ref=date.fromisoformat(r["DT_COMPTC"][:10])
                if len(entity)!=14 or ref.strftime("%Y%m")!=month:raise ValueError("Invalid FIIM identity/date")
                k=(entity,ref)
                account=r["PLANO_CONTA_BALCTE"]+"|"+r["CD_CONTA_BALCTE"]
                try:value=Decimal(r["VL_SALDO_BALCTE"].replace(",","."))
                except InvalidOperation:conflicts.add(k);continue
                if not value.is_finite() or len(account)>100:conflicts.add(k);continue
                val=str(value.normalize())
                if account in by_fund[k] and by_fund[k][account]!=val:conflicts.add(k)
                by_fund[k][account]=val
    return [dict(entity=e,reference_date=r.isoformat(),source_digest=src,
        payload={"accounts":accounts,"classification":"FIIM","availability":"UNVERIFIED_RETROSPECTIVE",
                 "listing_verified":False,"publication_allowed":False})
        for (e,r),accounts in sorted(by_fund.items()) if (e,r) not in conflicts and accounts],len(conflicts)

def make_etf_observations():
    rows=[];conflicts=0
    for month in MONTHS:
        r,n=parse_month(download(BASE+f"FIE/DOC/BALANCETE/DADOS/balancete_fie_{month}.zip"),month)
        if not r:raise ValueError("Empty FIIM month")
        rows.extend(r);conflicts+=n
    if len(rows)>25000 or len({(r["entity"],r["reference_date"]) for r in rows})!=len(rows):
        raise ValueError("Invalid FIIM batch")
    return rows,conflicts

def persist_etf(engine,rows):
    if not rows or sum(len(canonical(rows[i:i+100]).encode()) for i in range(0,len(rows),100))>MAX_PAYLOAD:
        raise ValueError("Invalid ETF volume")
    with engine.begin() as c:
        c.execute(text("SET LOCAL lock_timeout='5s'"))
        c.execute(text("SET LOCAL statement_timeout='30s'"))
        if not c.execute(text("SELECT pg_try_advisory_xact_lock(731029469)")).scalar():return "BUSY"
        if c.execute(text("SELECT 1 FROM scope3_market_internal.history_etf_observations WHERE batch_id=:id LIMIT 1"),{"id":BATCH}).scalar():return "EXISTS"
        if c.execute(text("SELECT pg_database_size(current_database())")).scalar()>MAX_DB_BYTES:
            raise ValueError("Database storage guard")
        stmt=text("""INSERT INTO scope3_market_internal.history_etf_observations
            (batch_id,entity,reference_date,source_digest,payload)
            SELECT :id,entity,reference_date,source_digest,payload FROM jsonb_to_recordset(CAST(:rows AS jsonb))
            AS x(entity text,reference_date date,source_digest text,payload jsonb)""")
        for i in range(0,len(rows),100):c.execute(stmt,{"id":BATCH,"rows":canonical(rows[i:i+100])})
        n=c.execute(text("SELECT count(*) FROM scope3_market_internal.history_etf_observations WHERE batch_id=:id"),{"id":BATCH}).scalar()
        if n!=len(rows):raise ValueError("Incomplete FIIM batch")
    return "SUCCESS"

def run_etf(engine):
    with engine.connect() as c:
        if c.execute(text("SELECT 1 FROM scope3_market_internal.history_etf_observations WHERE batch_id=:id LIMIT 1"),{"id":BATCH}).scalar():return "EXISTS",0,0
    rows,conflicts=make_etf_observations()
    return persist_etf(engine,rows),len(rows),conflicts
