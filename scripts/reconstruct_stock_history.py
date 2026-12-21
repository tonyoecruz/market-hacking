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
# Frozen month-end dates actually delivered by the IBOV benchmark used by
# quant_stocks_ranks.sql; read from Supabase on 2026-12-21 (not estimated).
# SQL requires delivery_date < ranking date, so allow receipts through the
# previous calendar day; the trading/execution dates remain engine-owned.
BENCHMARK_SOURCE_SHA256 = "1a0750b45f477c4d60e6f3380140f4a9009123322b810674682fc94abba62e7d"
RANKING_DATES = tuple(date.fromisoformat(d) for d in """
2023-04-28 2023-05-31 2023-06-30 2023-07-31 2023-08-31 2023-09-29
2023-10-31 2023-11-30 2023-12-28
2024-01-31 2024-02-29 2024-03-28 2024-04-30 2024-05-31 2024-06-28
2024-07-31 2024-08-30 2024-09-30 2024-10-31 2024-11-29 2024-12-30
2025-01-31 2025-02-28 2025-03-31 2025-04-30 2025-05-30 2025-06-30
2025-07-31 2025-08-29 2025-09-30 2025-10-31
""".split())

def quarter_cutoffs(quarter):
    from datetime import timedelta
    from re import fullmatch
    if not fullmatch(r"20(23|24|25)-Q[1-4]", quarter):
        raise ValueError("Invalid quarter")
    year, q = int(quarter[:4]), int(quarter[-1])
    dates = [d-timedelta(days=1) for d in RANKING_DATES
             if d.year == year and (d.month-1)//3+1 == q]
    if not dates:
        raise ValueError("Quarter outside backfill window")
    return dates

def quarter_sources(quarter):
    year = quarter_cutoffs(quarter)[0].year
    # Include the previous year's ITRs and two annual bases: a March/April
    # cutoff may still depend on last year's ITR and its preceding DFP.
    return (("dfp", year-2), ("dfp", year-1), ("dfp", year),
            ("itr", year-1), ("itr", year))

def prepare_quarter(quarter):
    from modules.historical_stock_import import load_documents, accounting_rows
    from modules.historical_import import canonical, digest
    cutoffs = quarter_cutoffs(quarter)
    metas, docs, hashes = load_documents(quarter_sources(quarter))
    rows, source_digest = accounting_rows(metas, docs, hashes, cutoffs=cutoffs)
    counts = Counter(row["cutoff"] for row in rows)
    if set(counts) != {d.isoformat() for d in cutoffs} or min(counts.values()) < 100:
        raise ValueError("Incomplete quarter coverage; no import")
    # The exact rendered rows, not only the ZIP hashes, bind approval.
    from datetime import timedelta
    for row in rows:
        row["payload"]["ranking_date"] = (date.fromisoformat(row["cutoff"])+timedelta(days=1)).isoformat()
        row["payload"]["benchmark_source_sha256"] = BENCHMARK_SOURCE_SHA256
    raw = canonical(rows).encode()
    row_digest = digest(raw)
    estimate = max(2200 * len(rows), 2 * len(raw))
    plan = {"quarter": quarter, "batch_id": "cvm_stock_backfill_" + quarter.lower() + "_v1",
            "cutoffs": dict(sorted(counts.items())), "rows": len(rows),
            "valid_accounting": sum(r["payload"]["accounting_status"] == "VALID" for r in rows),
            "source_archive_digests": hashes, "source_digest": source_digest,
            "benchmark_source_sha256": BENCHMARK_SOURCE_SHA256,
            "row_sha256": row_digest,
            "batch_digest": digest(canonical({"archives": source_digest, "rows": row_digest, "benchmark": BENCHMARK_SOURCE_SHA256}).encode()),
            "estimated_growth_bytes": estimate}
    return rows, plan

def apply_quarter(rows, plan, approved_digest):
    if approved_digest != plan["row_sha256"]:
        raise ValueError("Dry-run digest mismatch; regenerate and review the plan")
    import os
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url
    from modules.historical_import import persist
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
    try:
        # Reject a general-purpose admin connection even if its URL is valid.
        with engine.connect() as c:
            allowed = c.execute(text("""SELECT
                pg_has_role(current_user,'scope3_cvm_history_backfill','USAGE')
                AND NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication)
                AND NOT has_schema_privilege(current_user,'scope3_market_internal','CREATE')
                AND NOT has_table_privilege(current_user,'scope3_market_internal.history_research_rows','UPDATE,DELETE,TRUNCATE')
                AND NOT has_table_privilege(current_user,'scope3_market_internal.history_research_batches','UPDATE,DELETE,TRUNCATE')
                FROM pg_roles WHERE rolname=current_user""")).scalar()
            if not allowed:
                raise ValueError("Dedicated append-only role required")
        result = persist(engine, plan["batch_id"], "stocks",
            "CVM DFP/ITR official receipt/version/ID_DOC, historical quarterly backfill",
            rows, plan["batch_digest"], projected_growth_bytes=plan["estimated_growth_bytes"],
            strict_replay=True)
        if result not in ("SUCCESS", "EXISTS"):
            raise RuntimeError("Batch busy; retry the same quarter")
        return result
    finally:
        engine.dispose()

def _safe_db_error_tag(exc):
    orig = getattr(exc, "orig", None)
    code = getattr(orig, "pgcode", None)
    code_str = code if isinstance(code, str) and __import__("re").fullmatch(r"[0-9A-Z]{5}", code) else ""
    msg = str(orig if orig is not None else exc).lower()
    if any(k in msg for k in ("certificate", "ssl error", "ssl connection", "self-signed", "self signed", "unknown ca", "common name", "root cert", "tls")):
        tag = "ssl_tls_verify_failed"
    elif any(k in msg for k in ("password authentication failed", "authentication failed", "scram", "fe_sendauth")):
        tag = "auth_password_failed"
    elif "tenant or user not found" in msg:
        tag = "tenant_or_user_not_found"
    elif "role" in msg and "does not exist" in msg:
        tag = "role_not_found"
    elif "database" in msg and "does not exist" in msg:
        tag = "database_not_found"
    elif any(k in msg for k in ("too many connections", "max clients", "connection limit")):
        tag = "pool_exhausted"
    elif "timeout" in msg or "timed out" in msg:
        tag = "connection_timeout"
    elif "connection refused" in msg:
        tag = "connection_refused"
    elif any(k in msg for k in ("could not translate host name", "name or service not known")):
        tag = "dns_resolution_failed"
    elif "network is unreachable" in msg:
        tag = "network_unreachable"
    elif any(k in msg for k in ("server closed the connection", "connection closed", "ssl syscall error")):
        tag = "server_closed_connection"
    elif "permission denied" in msg:
        tag = "permission_denied"
    elif "no pg_hba.conf" in msg:
        tag = "pg_hba_rejected"
    else:
        tag = "other"
    return f"{tag} pgcode={code_str}" if code_str else tag

def backfill_cli(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description="One independent CVM historical quarter")
    parser.add_argument("--quarter", required=True)
    parser.add_argument("--mode", choices=("dry-run", "apply"), default="dry-run")
    parser.add_argument("--expected-digest", default="")
    args = parser.parse_args(argv)
    if args.mode == "apply" and not __import__("re").fullmatch(r"[0-9a-f]{64}", args.expected_digest):
        parser.error("apply requires the approved row_sha256 from dry-run")
    try:
        rows, plan = prepare_quarter(args.quarter)
        print("CVM_BACKFILL_PLAN", json.dumps(plan, sort_keys=True), flush=True)
        if args.mode == "dry-run":
            print("CVM_BACKFILL_DRY_RUN database_writes=0", flush=True)
        else:
            print("CVM_BACKFILL_RESULT", apply_quarter(rows, plan, args.expected_digest), flush=True)
    except Exception as exc:
        # DB driver exceptions may contain URLs or payloads: do not print them.
        print("CVM_BACKFILL_BLOCKED", type(exc).__name__, flush=True)
        if type(exc).__name__ == "OperationalError":
            print("CVM_BACKFILL_DIAG", _safe_db_error_tag(exc), flush=True)
        return 1
    return 0

if __name__=="__main__":
    import sys
    if len(sys.argv)==1:
        main()
    else:
        raise SystemExit(backfill_cli())
