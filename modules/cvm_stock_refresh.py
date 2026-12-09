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

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _, summary = collect(datetime.now(timezone.utc).year)
    print("[CVM STOCK REFRESH]",json.dumps(summary,ensure_ascii=False))
