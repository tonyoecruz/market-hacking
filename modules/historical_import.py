"""Bounded one-shot private history import; only CVM and BCB public data.

Default off. A fixed batch ID is imported atomically, never overwrites another
batch, never changes published prices/rankings. No provider credentials.
"""
import hashlib,json,logging
from datetime import date,datetime
from decimal import Decimal,InvalidOperation
from pathlib import Path
import requests
from sqlalchemy import text
from routes.engines.historical_data import snapshot
from scripts.reconstruct_fii_history import parse_archive
from scripts.audit_cvm_history_sources import BASE,SOURCES,download

logger=logging.getLogger(__name__)
CUTOFFS=[date(2025+(11+i)//12,(11+i)%12+1,13) for i in range(13)]
FII_ID="cvm_fii_20251213_20261213_v1"
CDI_ID="bcb_cdi_20251213_20261213_v1"
STOCK_ID="cvm_stock_20251213_20261213_v1"
MAX_DB_BYTES=350_000_000
MAX_ROWS=25000
MAX_PAYLOAD=20_000_000
BCB="https://api.bcb.gov.br/dados/serie/bcdata.sgs.12/dados"

def digest(value):
    return hashlib.sha256(value).hexdigest()
def canonical(value):
    return json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False)
def make_fii():
    filings=[];digests=[]
    for year in (2025,2026):
        path,_=SOURCES["fii"]
        raw=download(BASE+path.format(year=year))
        digests.append(digest(raw))
        f,_=parse_archive(raw,year);filings.extend(f)
    result=[]
    for cutoff in CUTOFFS:
        for entity,f in sorted(snapshot(filings,cutoff).items()):
            payload=dict(f.fields)
            try:
                equity=Decimal(payload["Patrimonio_Liquido"])
                units=Decimal(payload["Cotas_Emitidas"])
                book=Decimal(payload["Valor_Patrimonial_Cotas"])
                calculated=equity/units if units>0 else None
                valid=(calculated is not None and calculated>0 and book>0 and
                       abs(calculated-book)<=max(Decimal(".01"),abs(calculated)*Decimal(".001")))
            except (KeyError,TypeError,InvalidOperation,ZeroDivisionError):
                valid=False
            payload["book_value_status"]="VALID" if valid else "REVIEW"
            payload["publication_allowed"]=False
            result.append(dict(cutoff=cutoff.isoformat(),entity=entity,reference_date=f.reference.isoformat(),
                delivery_date=f.delivered.isoformat(),version=f.version,source_digest=f.digest,payload=payload))
    if len(result)<1000 or len({r["cutoff"] for r in result})!=13:
        raise ValueError("Incomplete FII source coverage")
    return result,digest(canonical(digests).encode())

def parse_cdi(raw):
    data=json.loads(raw)
    if not isinstance(data,list):raise ValueError("Invalid BCB response")
    src=digest(raw);result=[];seen=set()
    for item in data:
        day=datetime.strptime(item["data"],"%d/%m/%Y").date()
        value=Decimal(item["valor"].replace(",","."))
        if not value.is_finite() or not Decimal("0")<=value<=Decimal("1") or not CUTOFFS[0]<day<=CUTOFFS[-1] or day in seen:
            raise ValueError("Invalid or duplicate daily CDI")
        seen.add(day)
        # Availability is not asserted intraday. This is realized benchmark data,
        # not an input feature for selection; delivery_date is observation date only.
        result.append(dict(cutoff=day.isoformat(),entity="CDI",reference_date=day.isoformat(),
            delivery_date=day.isoformat(),version=1,source_digest=src,
            payload={"rate_percent_per_day":str(value),"availability":"OBSERVATION_ONLY","publication_allowed":False}))
    if not 230<=len(result)<=270:raise ValueError("Incomplete annual CDI data")
    if (min(seen)-CUTOFFS[0]).days>7 or (CUTOFFS[-1]-max(seen)).days>7:raise ValueError("Incomplete CDI endpoints")
    ordered=sorted(seen)
    if any((b-a).days>7 for a,b in zip(ordered,ordered[1:])):raise ValueError("Unexpected CDI gap")
    return result,src

def make_cdi():
    with requests.get(BCB,params={"formato":"json","dataInicial":"14/12/2025","dataFinal":"13/12/2026"},
                      stream=True,allow_redirects=False,timeout=(10,30)) as r:
        r.raise_for_status()
        if r.status_code!=200:raise ValueError("Unexpected BCB status")
        raw=bytearray()
        for chunk in r.iter_content(65536):
            if len(raw)+len(chunk)>200000:raise ValueError("Oversize BCB response")
            raw.extend(chunk)
    return parse_cdi(bytes(raw))

def batch_exists(engine,batch_id):
    with engine.connect() as c:
        return c.execute(text("SELECT 1 FROM scope3_market_internal.history_research_batches WHERE batch_id=:id"),{"id":batch_id}).scalar() is not None

def persist(engine,batch_id,kind,source,rows,src,*,projected_growth_bytes=0,strict_replay=False,reject_overlapping_rankings=False):
    if not 0<len(rows)<=MAX_ROWS:raise ValueError("History row limit")
    if len({(r["cutoff"],r["entity"]) for r in rows})!=len(rows):raise ValueError("Duplicate history identity")
    if sum(len(canonical(rows[i:i+500]).encode()) for i in range(0,len(rows),500))>MAX_PAYLOAD:raise ValueError("History byte limit")
    with engine.begin() as c:
        c.execute(text("SET LOCAL lock_timeout='5s'"))
        c.execute(text("SET LOCAL statement_timeout='30s'"))
        if not c.execute(text("SELECT pg_try_advisory_xact_lock(731029469)")).scalar():
            return "BUSY"
        existing=c.execute(text("SELECT kind,source,source_digest,row_count FROM scope3_market_internal.history_research_batches WHERE batch_id=:id"),{"id":batch_id}).first()
        if existing:
            if strict_replay:
                actual=c.execute(text("SELECT count(*) FROM scope3_market_internal.history_research_rows WHERE batch_id=:id"),{"id":batch_id}).scalar()
                if tuple(existing)!=(kind,source,src,len(rows)) or actual!=len(rows):
                    raise ValueError("Existing batch differs; review without overwrite")
            return "EXISTS"
        if reject_overlapping_rankings:
            dates=sorted({r["payload"]["ranking_date"] for r in rows})
            overlap=c.execute(text("""SELECT EXISTS(
                SELECT 1 FROM scope3_market_internal.history_research_rows s
                JOIN scope3_market_internal.history_research_batches b USING(batch_id)
                WHERE b.kind='stocks' AND s.payload->>'ranking_date'=(s.cutoff+1)::text
                AND s.payload->>'ranking_date' IN (
                    SELECT jsonb_array_elements_text(CAST(:dates AS jsonb))))"""),
                {"dates":canonical(dates)}).scalar()
            if overlap:
                raise ValueError("Aligned ranking already exists; regenerate dry-run")
        limit=MAX_DB_BYTES-10_000_000 if strict_replay else MAX_DB_BYTES
        if projected_growth_bytes<0 or c.execute(text("SELECT pg_database_size(current_database())")).scalar()+projected_growth_bytes>limit:
            raise ValueError("Database storage guard")
        c.execute(text("""INSERT INTO scope3_market_internal.history_research_batches
            (batch_id,kind,source,source_digest,row_count) VALUES (:id,:kind,:source,:digest,:n)"""),
            {"id":batch_id,"kind":kind,"source":source,"digest":src,"n":len(rows)})
        stmt=text("""INSERT INTO scope3_market_internal.history_research_rows
            (batch_id,cutoff,entity,reference_date,delivery_date,version,source_digest,payload)
            SELECT :id,cutoff,entity,reference_date,delivery_date,version,source_digest,payload
            FROM jsonb_to_recordset(CAST(:rows AS jsonb)) AS x(
              cutoff date,entity text,reference_date date,delivery_date date,version int,source_digest text,payload jsonb)""")
        for start in range(0,len(rows),500):
            c.execute(stmt,{"id":batch_id,"rows":canonical(rows[start:start+500])})
        actual=c.execute(text("SELECT count(*) FROM scope3_market_internal.history_research_rows WHERE batch_id=:id"),{"id":batch_id}).scalar()
        if actual!=len(rows):raise ValueError("Incomplete persisted batch")
        if strict_replay and c.execute(text("SELECT pg_database_size(current_database())")).scalar()>limit:
            raise ValueError("Database storage guard after insert")
    return "SUCCESS"

def memory_headroom():
    """Fail closed for the heavier FII import if container capacity is unknown."""
    try:
        limit=Path("/sys/fs/cgroup/memory.max").read_text().strip()
        used=int(Path("/sys/fs/cgroup/memory.current").read_text())
        if limit!="max":return int(limit)-used
    except (OSError,ValueError):pass
    try:
        limit=int(Path("/sys/fs/cgroup/memory/memory.limit_in_bytes").read_text())
        used=int(Path("/sys/fs/cgroup/memory/memory.usage_in_bytes").read_text())
        if limit<10**12:return limit-used
    except (OSError,ValueError):pass
    return 0

def make_stock_history():
    from modules.historical_stock_import import make_stocks
    return make_stocks()

def run_enabled(engine,enabled=False,shutdown=None):
    if not enabled:return
    if engine.dialect.name!="postgresql":return
    for batch,kind,source,loader in ((CDI_ID,"cdi","BCB SGS 12, realized daily CDI",make_cdi),
         (FII_ID,"fiis","CVM FII INF_MENSAL 2025/2026 (ODbL), exact delivery/version",make_fii),
         (STOCK_ID,"stocks","CVM DFP/ITR 2024–2026 (ODbL), point-in-time company accounting",make_stock_history)):
        if shutdown is not None and shutdown.is_set():return
        try:
            if batch_exists(engine,batch):continue
            if kind=="fiis" and memory_headroom()<170_000_000:
                logger.warning("HISTORICAL IMPORT FII blocked by memory headroom")
                continue
            if kind=="stocks" and memory_headroom()<300_000_000:
                logger.warning("HISTORICAL IMPORT stocks blocked by memory headroom")
                continue
            rows,src=loader()
            if shutdown is not None and shutdown.is_set():return
            outcome=persist(engine,batch,kind,source,rows,src)
            logger.info("HISTORICAL IMPORT kind=%s outcome=%s rows=%s",kind,outcome,len(rows))
        except Exception as exc:
            logger.warning("HISTORICAL IMPORT kind=%s blocked=%s",kind,type(exc).__name__)

    if shutdown is not None and shutdown.is_set():return
    try:
        if memory_headroom()<150_000_000:
            logger.warning("HISTORICAL IMPORT FIIM blocked by memory headroom")
            return
        from modules.historical_etf_import import run_etf
        outcome,n,conflicts=run_etf(engine)
        logger.info("HISTORICAL IMPORT kind=etfs_retrospective outcome=%s rows=%s conflicts=%s",outcome,n,conflicts)
    except Exception as exc:
        logger.warning("HISTORICAL IMPORT kind=etfs_retrospective blocked=%s",type(exc).__name__)
