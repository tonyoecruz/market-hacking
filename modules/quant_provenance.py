"""Fingerprint actual comparison inputs and upstream evidence without mutating history."""
from datetime import datetime, timezone
from hashlib import sha256
import json

DATASETS=("MONTHLY_PRICE","MONTHLY_BENCHMARK","DIVIDENDS","HISTORICAL_FUNDAMENTALS",
          "GROWTH_HISTORY","MONTHLY_DRAWDOWN","EXECUTION_SESSIONS")

def digest(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,
                             default=str,allow_nan=False).encode("utf-8")).hexdigest()

def evidence_manifest(conn):
    from sqlalchemy import text
    # Caller opens a read-only repeatable-read transaction before rank/price queries.
    rows=conn.execute(text("""SELECT dataset,ticker,fetched_at,source_digest
        FROM scope3_market_internal.bolsai_pro_evidence
        WHERE dataset=ANY(:datasets) ORDER BY dataset,ticker"""),
        {"datasets":list(DATASETS)}).mappings().all()
    grouped={}
    for row in rows:
        grouped.setdefault(row["dataset"],[]).append({
            "ticker":row["ticker"],"fetched_at":str(row["fetched_at"]),
            "source_digest":str(row["source_digest"])})
    return {k:{"rows":len(v),"last_fetched_at":max(r["fetched_at"] for r in v),
               "manifest_sha256":digest(v),
               "source_digest_sha256":digest([{"ticker":r["ticker"],"source_digest":r["source_digest"]} for r in v])}
            for k,v in sorted(grouped.items())}

def comparison_provenance(market,rank_rows,sectors):
    """Hash exact evaluated inputs, including warmup; independent of fetch timestamp."""
    marks=[dict(r) for r in market]
    ranks=sorted((dict(r) for r in rank_rows),key=lambda r:(r["model"],r["month"]))
    dates=[str(r.get("execution_date") or r.get("valuation_date") or r["month"]) for r in marks]
    tickers=sorted({t for row in marks for t in row["prices"]})
    per_asset={t:digest([[d,row["prices"].get(t)] for d,row in zip(dates,marks)]) for t in tickers}
    return {"captured_at":datetime.now(timezone.utc).isoformat(),
            "basis":"EXACT_EVALUATED_INPUTS_SHA256",
            "first_valuation":dates[0],"last_valuation":dates[-1],
            "market_sha256":digest(marks),"rank_sha256":digest(ranks),
            "sector_sha256":digest(sectors or {}),
            "input_sha256":digest({"market":marks,"ranks":ranks,"sectors":sectors or {}}),
            "price_series_sha256":per_asset,
            "cdi_series_sha256":digest([[d,row.get("cdi_factor")] for d,row in zip(dates,marks)]),
            "ibov_series_sha256":digest([[d,row.get("ibov")] for d,row in zip(dates,marks)]),
            "immutable_input_archive":False}
