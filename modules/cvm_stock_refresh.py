"""Automated CVM consolidated stock fundamentals, private validation only."""
import json
import logging
from collections import Counter
from datetime import date, datetime, timezone
from decimal import Decimal
from .cvm_extractor import get_source_url
from .cvm_fundamentals import load_financial_statements, build_company_fundamentals_from_documents
from .cvm_indicators import calculate_company_indicators

logger = logging.getLogger(__name__)

def _json_value(value):
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("nonfinite accounting value")
        return str(value)
    raise TypeError(type(value).__name__)

def merge_documents(target, incoming):
    for key, doc in incoming.items():
        old = target.get(key)
        if old is None or doc["version"] > old["version"]:
            target[key] = doc
        elif doc["version"] == old["version"] and doc != old:
            raise ValueError("conflicting same-version CVM document")

def build_snapshots(annual, quarterly, as_of):
    annual = {k:v for k,v in annual.items() if k[1] <= as_of}
    quarterly = {k:v for k,v in quarterly.items() if k[1] <= as_of}
    records = build_company_fundamentals_from_documents(annual, quarterly)
    rows = []
    for cnpj, record in sorted(records.items()):
        ref = date.fromisoformat(record["fundamentals_as_of"])
        source = record["fundamentals_source"]
        doc = (annual if source == "CVM_DFP" else quarterly)[(cnpj,ref)]
        base_ref = date(ref.year-1,12,31) if source == "CVM_ITR" else None
        base = annual.get((cnpj,base_ref)) if base_ref else None
        indicators = calculate_company_indicators(record)
        # Do not expose operating ratios as valid for financial-sector layouts.
        if record.get("accounting_layout") != "CURRENT_NONCURRENT":
            for field in ("liq_corrente","margem_bruta","margem_ebit","margem_liquida"):
                indicators[field] = None
        payload = {
            "fundamentals":record,
            "indicators":indicators,
            "provenance":{
                "primary_source":source,
                "primary_reference":ref.isoformat(),
                "primary_version":doc["version"],
                "annual_base_reference":base_ref.isoformat() if base_ref else None,
                "annual_base_version":base["version"] if base else None,
                "publication_date_verified":False,
                "primary_conflicting_accounts":len(doc.get("conflicts",[])),
                "annual_conflicting_accounts":len(base.get("conflicts",[])) if base else None,
                "currency_normalized":"BRL",
                "ratio_unit":"decimal",
                "methodology":"calendar-year consolidated statements; annual + current YTD - comparative YTD"
            },
            "publication_allowed":False
        }
        # String serialization preserves decimal precision and SQL nulls.
        payload = json.loads(json.dumps(payload,default=_json_value,allow_nan=False))
        rows.append({"cnpj":cnpj,"reference_date":ref.isoformat(),"source":source,
                     "document_version":doc["version"],"annual_base_version":base["version"] if base else 0,
                     "payload":payload,"publication_allowed":False})
    if not rows:
        raise ValueError("no company fundamentals")
    return rows

def collect(year, as_of=None):
    as_of = as_of or datetime.now(timezone.utc).date()
    if year != as_of.year:
        raise ValueError("collection year must match as_of")
    annual, quarterly = {}, {}
    # Previous ITR year remains available during the transition into a new year.
    sources = [("dfp",year-2),("dfp",year-1),("itr",year-1),("itr",year)]
    for source, archive_year in sources:
        docs = load_financial_statements(source,archive_year)
        if not docs:
            raise ValueError("empty CVM archive: %s/%s" % (source,archive_year))
        merge_documents(annual if source=="dfp" else quarterly, docs)
    rows = build_snapshots(annual,quarterly,as_of)
    records = [r["payload"]["fundamentals"] for r in rows]
    summary = {"records":len(rows),"latest_reference":max(r["reference_date"] for r in rows),
               "sources":[get_source_url(s,y) for s,y in sources],
               "balance_quality":dict(Counter(r["balance_status"] for r in records)),
               "income_quality":dict(Counter(r["net_income_status"] for r in records)),
               "accounting_layouts":dict(Counter(r["accounting_layout"] for r in records)),
               "coverage":{field:sum(r.get(field) is not None for r in records) for field in
                   ("total_assets","parent_equity","revenue_ttm","ebit_reported_ttm","parent_net_income_ttm")},
               "publication_allowed":False}
    return rows, summary

def persist_snapshots(engine, rows, summary):
    """Atomic, version-aware writes, with no public table access."""
    from sqlalchemy import text
    if engine.dialect.name != "postgresql" or not rows:
        raise ValueError("nonempty PostgreSQL snapshot required")
    if summary.get("records") != len(rows) or summary.get("publication_allowed") is not False:
        raise ValueError("invalid summary")
    if len({r["cnpj"] for r in rows}) != len(rows):
        raise ValueError("duplicate CNPJ")
    lookup = text("SELECT cnpj,reference_date,source,document_version,annual_base_version,payload FROM scope3_market_internal.cvm_stock_latest FOR UPDATE")
    upsert = text("""
        INSERT INTO scope3_market_internal.cvm_stock_latest AS old
            (cnpj,reference_date,source,document_version,annual_base_version,payload)
        VALUES (:cnpj,:ref,:source,:version,:base_version,CAST(:payload AS jsonb))
        ON CONFLICT (cnpj) DO UPDATE SET reference_date=EXCLUDED.reference_date,
            source=EXCLUDED.source,document_version=EXCLUDED.document_version,
            annual_base_version=EXCLUDED.annual_base_version,payload=EXCLUDED.payload,fetched_at=now()
        WHERE EXCLUDED.reference_date > old.reference_date
          OR (EXCLUDED.reference_date = old.reference_date AND EXCLUDED.source = old.source
              AND EXCLUDED.document_version >= old.document_version
              AND EXCLUDED.annual_base_version >= old.annual_base_version
              AND (EXCLUDED.document_version,EXCLUDED.annual_base_version) <>
                  (old.document_version,old.annual_base_version))
    """)
    pending = []
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(731029453)"))
        existing = {r["cnpj"]:r for r in conn.execute(lookup).mappings()}
        for row in rows:
            payload = row["payload"]
            if row.get("publication_allowed") is not False or payload.get("publication_allowed") is not False or payload["indicators"].get("publication_allowed") is not False:
                raise ValueError("publication must remain blocked")
            ref = date.fromisoformat(row["reference_date"])
            version, base_version = row["document_version"], row["annual_base_version"]
            prov = payload["provenance"]
            if (prov["primary_reference"],prov["primary_source"],prov["primary_version"],prov["annual_base_version"] or 0) != (row["reference_date"],row["source"],version,base_version):
                raise ValueError("provenance mismatch")
            old = existing.get(row["cnpj"])
            if old and old["reference_date"] > ref:
                continue
            if old and old["reference_date"] == ref:
                if old["source"] != row["source"]:
                    raise ValueError("same-date source change requires review")
                prev_version, prev_base = old["document_version"], old["annual_base_version"]
                if version < prev_version or base_version < prev_base:
                    continue
                if (version,base_version) == (prev_version,prev_base):
                    if old["payload"] != payload:
                        raise ValueError("same-version CVM payload changed")
                    continue
            pending.append({"cnpj":row["cnpj"],"ref":ref,"source":row["source"],"version":version,
                            "base_version":base_version,"payload":json.dumps(payload,ensure_ascii=False,allow_nan=False)})
        for start in range(0,len(pending),200):
            conn.execute(upsert,pending[start:start+200])
    return len(pending)

def refresh_if_due(db, enabled=False, now=None):
    """Called under the existing market-cycle lock. One attempt per UTC day,
    one successful collection per seven days. Failed runs may retry next day.
    """
    if not enabled:
        return "SKIPPED: CVM stock internal refresh disabled"
    if db.engine.dialect.name != "postgresql":
        raise ValueError("CVM stock refresh requires PostgreSQL")
    from sqlalchemy import text
    now = now or datetime.now(timezone.utc)
    day = now.date()
    success_key = "cvm_stock_internal_last_success_utc"
    attempt_key = "cvm_stock_internal_last_attempt_utc"
    last_success = db.get_setting(success_key)
    if last_success:
        elapsed = (day - date.fromisoformat(last_success)).days
        if elapsed < 0:
            raise ValueError("future CVM success reservation")
        if elapsed < 7:
            return "SKIPPED: CVM stock weekly refresh not due"
    last_attempt = db.get_setting(attempt_key)
    if last_attempt:
        elapsed = (day - date.fromisoformat(last_attempt)).days
        if elapsed < 0:
            raise ValueError("future CVM attempt reservation")
        if elapsed == 0:
            return "SKIPPED: CVM stock attempt already made today"
    with db.engine.connect() as conn:
        conn.execute(text("SELECT cnpj FROM scope3_market_internal.cvm_stock_latest LIMIT 0"))
    db.set_setting(attempt_key,day.isoformat(),"CVM stock internal last attempt (UTC)")
    rows,summary = collect(day.year,day)
    saved = persist_snapshots(db.engine,rows,summary)
    db.set_setting(success_key,day.isoformat(),"CVM stock internal last success (UTC)")
    logger.info("[CVM STOCK INTERNAL] collected=%s writes=%s balance_quality=%s income_quality=%s; public writes=0",
                len(rows),saved,summary["balance_quality"],summary["income_quality"])
    return f"SUCCESS ({len(rows)} collected; {saved} private writes)"

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _, summary = collect(datetime.now(timezone.utc).year)
    print("[CVM STOCK REFRESH]",json.dumps(summary,ensure_ascii=False))
