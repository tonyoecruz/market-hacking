"""Read-only point-in-time CVM stock accounting coverage audit.
Exact filing version/receipt date, including the annual TTM base. No trading
universe, share-count or market-price validation is implied by these results.
"""
import csv,io,zipfile,json
from collections import defaultdict,Counter
from datetime import date
from scripts.audit_cvm_history_sources import BASE,SOURCES,download,MAX_MEMBER
from modules.cvm_fundamentals import load_financial_statements,build_company_fundamentals_from_documents,normalize_cnpj

def filing_metadata(archive,member):
    info=archive.getinfo(member)
    if info.file_size>MAX_MEMBER:raise ValueError("Oversize metadata")
    meta=defaultdict(set)
    with archive.open(info) as fh:
        for row in csv.DictReader(io.TextIOWrapper(fh,encoding="latin-1"),delimiter=";"):
            try:
                entity=normalize_cnpj(row["CNPJ_CIA"])
                ref=date.fromisoformat(row["DT_REFER"][:10])
                delivered=date.fromisoformat(row["DT_RECEB"][:10])
                version=int(row["VERSAO"])
                if not entity or version<1 or delivered<ref or not row["ID_DOC"]:continue
            except (ValueError,KeyError,TypeError):continue
            meta[(entity,ref,version)].add((delivered,row["ID_DOC"]))
    return meta

def as_of_documents(metadata,documents,cutoff):
    latest={}
    for (entity,ref,version),deliveries in metadata.items():
        # If any record of a version could have been known, it supersedes older
        # versions. Ambiguous or missing exact accounting body does not fall back.
        eligible=[d for d,ident in deliveries if d<=cutoff and ref<=d]
        if not eligible:continue
        k=(entity,ref)
        latest[k]=max(latest.get(k,0),version)
    selected={}
    missing=0
    for (entity,ref),version in latest.items():
        k=(entity,ref,version)
        evidence=metadata[k]
        doc=documents.get(k)
        if len(evidence)!=1 or doc is None or not doc.get("rows"):
            # Tombstone retains the known reference; downstream calculations
            # must not silently use the previous filing instead.
            selected[(entity,ref)]={"name":None,"source":None,"version":version,"rows":{},"conflicts":set(),"blocked":True}
            missing+=1
        else:selected[(entity,ref)]=doc
    return selected,missing

def available_records(annual,quarterly):
    # Do not silently use an earlier filing where latest document is missing.
    latest={}
    for (entity,ref),doc in list(quarterly.items())+list(annual.items()):
        if entity not in latest or ref>=latest[entity][0]:latest[entity]=(ref,doc)
    blocked={entity for entity,(_,doc) in latest.items() if doc.get("blocked")}
    clean_a={k:v for k,v in annual.items() if k[0] not in blocked and not v.get("blocked")}
    clean_q={k:v for k,v in quarterly.items() if k[0] not in blocked and not v.get("blocked")}
    return build_company_fundamentals_from_documents(clean_a,clean_q),len(blocked)

def main():
    metas={"dfp":defaultdict(set),"itr":defaultdict(set)}
    docs={"dfp":{},"itr":{}}
    for kind,year in (("dfp",2024),("dfp",2025),("dfp",2026),("itr",2025),("itr",2026)):
        path,member=SOURCES[kind]
        with zipfile.ZipFile(io.BytesIO(download(BASE+path.format(year=year)))) as z:
            metadata=filing_metadata(z,member.format(year=year))
            data=load_financial_statements(kind,year,all_versions=True,supplied_archive=z)
        for k,v in metadata.items():metas[kind][k].update(v)
        for k,v in data.items():
            if k in docs[kind] and docs[kind][k]!=v:raise ValueError("Conflicting accounting body across archives")
            docs[kind][k]=v
        print("STOCK_HISTORY_JOIN",kind,year,json.dumps({"metadata_keys":len(metadata),"accounting_versions":len(data),"exact_matches":len(set(metadata)&set(data))}),flush=True)
    cutoffs=[date(2025+(11+i)//12,(11+i)%12+1,13) for i in range(13)]
    for cutoff in cutoffs:
        a,am=as_of_documents(metas["dfp"],docs["dfp"],cutoff)
        q,qm=as_of_documents(metas["itr"],docs["itr"],cutoff)
        records,blocked=available_records(a,q)
        r={"cutoff":cutoff.isoformat(),"companies":len(records),"missing_version_bodies":am+qm,"blocked_latest":blocked,
           "balance_valid":sum(v["balance_status"]=="VALID" for v in records.values()),
           "net_income_valid":sum(v["net_income_status"]=="VALID" for v in records.values()),
           "valid_parent_profit_and_equity":sum(v["net_income_status"]=="VALID" and v["balance_status"]=="VALID" and v.get("parent_equity") is not None and v.get("parent_net_income_ttm") is not None for v in records.values())}
        print("STOCK_HISTORY_SNAPSHOT",json.dumps(r),flush=True)
# Backfill is explicitly opt-in. The original no-argument audit remains read-only.
# New aligned snapshots are append-only. Historic v1 batches remain unchanged.
# A month closes in Sao Paulo; the IBOV evidence must have been fetched after it.
class CalendarCoverageError(ValueError):
    pass

class AccountingCoverageError(ValueError):
    pass

class OverlappingRankingError(ValueError):
    pass

def closed_months(period, today=None):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from re import fullmatch
    today = today or datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    if not fullmatch(r"[0-9]{4}-(?:Q[1-4]|0[1-9]|1[0-2])", period):
        raise CalendarCoverageError("Expected YYYY-MM or YYYY-Qn")
    year = int(period[:4])
    if year < 2003:
        raise CalendarCoverageError("DFP/ITR archive coverage not supported")
    first = (int(period[-1])-1)*3+1 if "-Q" in period else int(period[-2:])
    months = [date(year,m,1) for m in range(first,first+(3 if "-Q" in period else 1))]
    if months[-1] >= today.replace(day=1):
        raise CalendarCoverageError("Period is not closed")
    return months

def last_closed_month(today=None):
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    today = today or datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    return (today.replace(day=1)-timedelta(days=1)).strftime("%Y-%m")

def next_month(month):
    return date(month.year+(month.month==12),month.month%12+1,1)

def requested_periods(period, through_month=None, today=None):
    if not through_month:
        closed_months(period,today)
        return [period]
    start = closed_months(period,today)
    end = closed_months(through_month,today)
    if len(start)!=1 or len(end)!=1 or start[0]>end[0]:
        raise CalendarCoverageError("Dry-run range requires ordered closed months")
    months=[]
    m=start[0]
    while m<=end[0]:
        months.append(m.strftime("%Y-%m"))
        m=next_month(m)
        if len(months)>24:
            raise CalendarCoverageError("Dry-run range limited to 24 months per run")
    return months

def resolve_calendar(period, evidence, today=None):
    from datetime import timedelta
    from re import fullmatch
    from zoneinfo import ZoneInfo
    months=closed_months(period,today)
    resolved={}
    for month in months:
        end=next_month(month)
        items=[r for r in evidence if month<=r["ranking_date"]<end]
        if len(items)!=1:
            raise CalendarCoverageError("Missing or duplicate IBOV monthly date")
        r=items[0]
        rank=r["ranking_date"]
        fetched=r["fetched_at"]
        if (rank.weekday()>4 or (end-rank).days>7 or
            fetched is None or fetched.astimezone(ZoneInfo("America/Sao_Paulo")).date()<end or
            not fullmatch(r"[0-9a-f]{64}",r["source_digest"] or "")):
            raise CalendarCoverageError("Incomplete or invalid IBOV monthly evidence")
        resolved[rank-timedelta(days=1)]=r["source_digest"]
    return resolved

def period_sources(year):
    # Two annual bases and prior/current ITRs; current-year DFP covers
    # issuers with non-calendar fiscal years. Missing official archives fail closed.
    return (("dfp",year-2),("dfp",year-1),("dfp",year),("itr",year-1),("itr",year))

def verified_engine():
    import os
    from sqlalchemy import create_engine
    from sqlalchemy.engine import make_url
    value = os.environ.get("CVM_HISTORY_BACKFILL_DATABASE_URL")
    if not value:
        raise ValueError("Dedicated backfill database credential is missing")
    url = make_url(value)
    if (url.drivername not in ("postgresql", "postgresql+psycopg2") or
        url.query.get("sslmode") != "verify-full" or
        set(url.query) != {"sslmode", "sslrootcert"} or
        not os.path.isfile(url.query.get("sslrootcert", ""))):
        raise ValueError("Verified TLS PostgreSQL connection required")
    engine = create_engine(url, hide_parameters=True, pool_pre_ping=True,
                           connect_args={"connect_timeout": 10})
    return engine

def assert_restricted_role(c):
    from sqlalchemy import text
    allowed = c.execute(text("""SELECT
        pg_has_role(current_user,'scope3_cvm_history_backfill','USAGE')
        AND NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication)
        AND NOT has_schema_privilege(current_user,'scope3_market_internal','CREATE')
        AND NOT has_table_privilege(current_user,'scope3_market_internal.history_research_rows','UPDATE,DELETE,TRUNCATE')
        AND NOT has_table_privilege(current_user,'scope3_market_internal.history_research_batches','UPDATE,DELETE,TRUNCATE')
        FROM pg_roles WHERE rolname=current_user""")).scalar()
    if not allowed:
        raise ValueError("Dedicated append-only role required")
    

def read_calendar():
    from sqlalchemy import text
    engine=verified_engine()
    try:
        with engine.begin() as c:
            c.execute(text("SET TRANSACTION READ ONLY"))
            c.execute(text("SET LOCAL statement_timeout='25s'"))
            assert_restricted_role(c)
            evidence=c.execute(text("SELECT ranking_date,source_digest,fetched_at FROM scope3_market_internal.cvm_history_benchmark_calendar")).mappings().all()
            existing=c.execute(text("""SELECT DISTINCT s.batch_id,s.cutoff
                FROM scope3_market_internal.history_research_rows s
                JOIN scope3_market_internal.history_research_batches b USING(batch_id)
                WHERE b.kind='stocks' AND s.payload->>'ranking_date'=(s.cutoff+1)::text""")).mappings().all()
            size=c.execute(text("SELECT pg_database_size(current_database())")).scalar()
        return evidence,existing,size
    finally:
        engine.dispose()

def choose_cutoffs(period, calendar, existing):
    batch_id="cvm_stock_backfill_"+period.lower()+"_v2"
    own={r["cutoff"] for r in existing if r["batch_id"]==batch_id}
    others={r["cutoff"] for r in existing if r["batch_id"]!=batch_id}
    if own:
        if not own.issubset(calendar) or own & others:
            raise OverlappingRankingError("Existing aligned batch conflicts; review without overwrite")
        return batch_id,{d:calendar[d] for d in sorted(own)}
    # Quarterly recovery fills only missing aligned months, never duplicates a
    # historic quarterly snapshot or treats a legacy day-13 cutoff as month-end.
    return batch_id,{d:h for d,h in calendar.items() if d not in others}

def prepare_period(period, evidence, existing, cache=None):
    from datetime import timedelta
    from modules.historical_stock_import import load_documents,accounting_rows
    from modules.historical_import import canonical,digest
    batch_id,calendar=choose_cutoffs(period,resolve_calendar(period,evidence),existing)
    if not calendar:
        return [],{"period":period,"status":"ALREADY_COVERED","batch_id":batch_id}
    sources=period_sources(next(iter(calendar)).year)
    if cache is None:
        cache={}
    if sources not in cache:
        cache.clear()
        cache[sources]=load_documents(sources)
    metas,docs,hashes=cache[sources]
    rows,source_digest=accounting_rows(metas,docs,hashes,cutoffs=sorted(calendar))
    counts=Counter(row["cutoff"] for row in rows)
    valid=Counter(row["cutoff"] for row in rows if row["payload"]["accounting_status"]=="VALID")
    if (set(counts)!={d.isoformat() for d in calendar} or min(counts.values())<100
        or min(valid[d] for d in counts)<100):
        raise AccountingCoverageError("Incomplete official accounting coverage")
    for row in rows:
        cutoff=date.fromisoformat(row["cutoff"])
        if not date.fromisoformat(row["delivery_date"])<=cutoff:
            raise AccountingCoverageError("Future accounting receipt")
        row["payload"]["ranking_date"]=(cutoff+timedelta(days=1)).isoformat()
        row["payload"]["benchmark_source_sha256"]=calendar[cutoff]
    raw=canonical(rows).encode()
    row_digest=digest(raw)
    estimate=max(2200*len(rows),2*len(raw))
    benchmark_hashes=sorted(set(calendar.values()))
    plan={"period":period,"quarter":period,"batch_id":batch_id,"cutoffs":dict(sorted(counts.items())),
          "rows":len(rows),"valid_accounting":sum(valid.values()),"review":len(rows)-sum(valid.values()),
          "source_archive_digests":hashes,"source_digest":source_digest,
          "benchmark_source_sha256":benchmark_hashes[0] if len(benchmark_hashes)==1 else benchmark_hashes,
          "row_sha256":row_digest,
          "batch_digest":digest(canonical({"archives":source_digest,"rows":row_digest,"benchmark":benchmark_hashes}).encode()),
          "estimated_growth_bytes":estimate,
          "months":[{"ranking_date":(d+timedelta(days=1)).isoformat(),"cutoff":d.isoformat(),
                     "rows":counts[d.isoformat()],"valid":valid[d.isoformat()],
                     "review":counts[d.isoformat()]-valid[d.isoformat()]} for d in sorted(calendar)]}
    return rows,plan

def apply_quarter(rows, plan, approved_digest):
    if approved_digest != plan["row_sha256"]:
        raise ValueError("Dry-run digest mismatch; regenerate and review the plan")
    from modules.historical_import import persist
    engine=verified_engine()
    try:
        with engine.connect() as c:
            assert_restricted_role(c)
        result=persist(engine,plan["batch_id"],"stocks",
            "CVM DFP/ITR official receipt/version/ID_DOC, aligned historical backfill",
            rows,plan["batch_digest"],projected_growth_bytes=plan["estimated_growth_bytes"],
            strict_replay=True,reject_overlapping_rankings=True)
        if result not in ("SUCCESS","EXISTS"):
            raise RuntimeError("Batch busy; retry the same period")
        return result
    finally:
        engine.dispose()

def report(line):
    import os
    print(line,flush=True)
    summary=os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary,"a",encoding="utf-8") as f:
            f.write("\n```text\n"+line+"\n```\n")

def backfill_cli(argv=None):
    import argparse
    import re
    from modules.historical_import import MAX_DB_BYTES
    parser=argparse.ArgumentParser(description="Closed CVM month or quarter")
    parser.add_argument("--quarter","--period",dest="period",default="")
    parser.add_argument("--through-month",default="")
    parser.add_argument("--mode",choices=("dry-run","apply"),default="dry-run")
    parser.add_argument("--expected-digest",default="")
    args=parser.parse_args(argv)
    if args.mode=="apply" and (args.through_month or not args.period or
        not re.fullmatch(r"[0-9a-f]{64}",args.expected_digest)):
        parser.error("apply requires one explicit period and approved row_sha256 from dry-run")
    try:
        periods=requested_periods(args.period or last_closed_month(),args.through_month)
        evidence,existing,size=read_calendar()
        cache={}
        projected=size
        for period in periods:
            rows,plan=prepare_period(period,evidence,existing,cache)
            if not rows:
                if args.mode=="apply":
                    raise OverlappingRankingError("Already covered by another batch")
                report("CVM_BACKFILL_ALREADY_COVERED "+json.dumps(plan,sort_keys=True))
                continue
            growth=plan["estimated_growth_bytes"]
            already=any(r["batch_id"]==plan["batch_id"] for r in existing)
            projected+=0 if already else growth
            if projected>MAX_DB_BYTES-10_000_000:
                raise ValueError("Database storage guard")
            report("CVM_BACKFILL_PLAN "+json.dumps(plan,sort_keys=True))
            if args.mode=="apply":
                report("CVM_BACKFILL_RESULT "+apply_quarter(rows,plan,args.expected_digest))
        if args.mode=="dry-run":
            report("CVM_BACKFILL_DRY_RUN database_writes=0")
    except Exception as exc:
        # Public logs: never emit DB driver exceptions, credentials or payloads.
        report("CVM_BACKFILL_BLOCKED "+type(exc).__name__)
        return 1
    return 0

if __name__=="__main__":
    import sys
    if len(sys.argv)==1:
        main()
    else:
        raise SystemExit(backfill_cli())
