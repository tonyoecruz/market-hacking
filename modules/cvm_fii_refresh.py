"""Official CVM monthly FII collector. Internal snapshots only."""
import json
import logging
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

from modules.cvm_extractor import open_archive, read_csv_rows, get_source_url

logger = logging.getLogger(__name__)

def number(value):
    try:
        n = Decimal(str(value).strip().replace(",", "."))
        return n if n.is_finite() else None
    except (InvalidOperation, ValueError):
        return None

def key(row, as_of):
    raw = str(row.get("CNPJ_Fundo_Classe") or "")
    cnpj = re.sub(r"[^0-9]", "", raw)
    ref = date.fromisoformat(str(row["Data_Referencia"]).strip())
    version = int(row["Versao"])
    if len(cnpj) != 14 or ref > as_of or version < 1:
        raise ValueError("invalid report identity")
    return cnpj, ref, version

def index_rows(rows, fields, as_of):
    result, conflicts = {}, set()
    for row in rows:
        if not set(fields).issubset(row):
            raise ValueError("CVM schema missing required columns")
        k = key(row, as_of)
        data = {field: row[field] for field in fields}
        if k in result and result[k] != data:
            conflicts.add(k)
        result[k] = data
    for k in conflicts:
        result.pop(k, None)
    return result, conflicts

GENERAL = ("CNPJ_Fundo_Classe","Data_Referencia","Versao","Data_Entrega",
           "Nome_Fundo_Classe","Codigo_ISIN","Segmento_Atuacao")
COMPLEMENT = ("CNPJ_Fundo_Classe","Data_Referencia","Versao","Patrimonio_Liquido",
              "Cotas_Emitidas","Valor_Patrimonial_Cotas","Total_Numero_Cotistas",
              "Percentual_Dividend_Yield_Mes")

def build_snapshots(general_rows, complement_rows, as_of):
    general, gc = index_rows(general_rows, GENERAL, as_of)
    complement, cc = index_rows(complement_rows, COMPLEMENT, as_of)
    latest = {}
    # Choose latest reported identity, including conflicts or missing complements.
    # Never silently fall back to an older revision.
    for k in set(general) | gc:
        if k[0] not in latest or k[1:] > latest[k[0]][1:]:
            latest[k[0]] = k
    snapshots = []
    counts = {"conflicting_latest":0,"missing_complement":0,"unverified_delivery":0,
              "valid_book_value":0,"book_value_review":0}
    for k in sorted(latest.values()):
        if k in gc or k in cc:
            counts["conflicting_latest"] += 1
            continue
        g, c = general[k], complement.get(k)
        if c is None:
            counts["missing_complement"] += 1
            continue
        try:
            delivered = date.fromisoformat(str(g["Data_Entrega"]).strip()[:10])
            if delivered > as_of or delivered < k[1]:
                raise ValueError("invalid delivery")
        except (ValueError, TypeError):
            counts["unverified_delivery"] += 1
            continue
        equity = number(c["Patrimonio_Liquido"])
        units = number(c["Cotas_Emitidas"])
        reported = number(c["Valor_Patrimonial_Cotas"])
        calculated = equity / units if equity is not None and units is not None and units > 0 else None
        valid = (calculated is not None and calculated > 0 and reported is not None
                 and reported > 0 and abs(calculated-reported) <= max(Decimal(".01"), abs(calculated)*Decimal(".001")))
        counts["valid_book_value" if valid else "book_value_review"] += 1
        snapshots.append({"cnpj":k[0],"reference_date":k[1].isoformat(),"document_version":k[2],
                          "delivery_date":delivered.isoformat(),"isin":g["Codigo_ISIN"],
                          "fund_name":g["Nome_Fundo_Classe"],"segment":g["Segmento_Atuacao"],
                          "raw_general":g,"raw_complement":c,
                          "book_value_calculated":str(calculated) if calculated is not None else None,
                          "book_value_status":"VALID" if valid else "REVIEW",
                          "publication_allowed":False})
    if not snapshots:
        raise ValueError("CVM FII collector returned no matched reports")
    return snapshots, counts

def collect(year, as_of=None):
    as_of = as_of or datetime.now(timezone.utc).date()
    with open_archive("fii", year) as archive:
        def member(suffix):
            matches = [n for n in archive.namelist() if n.lower().endswith(suffix)]
            if len(matches) != 1:
                raise ValueError("unexpected FII archive layout")
            return matches[0]
        g = member(f"_geral_{year}.csv")
        c = member(f"_complemento_{year}.csv")
        rows, counts = build_snapshots(read_csv_rows(archive,g), read_csv_rows(archive,c), as_of)
    return rows, {"source":get_source_url("fii",year),"year":year,"records":len(rows),
                  "latest_reference":max(r["reference_date"] for r in rows),**counts,
                  "publication_allowed":False}

def persist_snapshots(engine, rows, summary):
    """Atomic private upsert. Same revision conflicts fail closed."""
    from sqlalchemy import text
    if engine.dialect.name != "postgresql" or not rows:
        raise ValueError("PostgreSQL and nonempty validated snapshot required")
    if summary["records"] != len(rows) or summary["publication_allowed"] is not False:
        raise ValueError("invalid collection summary")
    if len({r["cnpj"] for r in rows}) != len(rows):
        raise ValueError("duplicate snapshot identity")
    source_url = get_source_url("fii", summary["year"])
    if summary["source"] != source_url:
        raise ValueError("unexpected source")
    existing_sql = text("""
        SELECT cnpj, reference_date, document_version, payload
        FROM scope3_market_internal.cvm_fii_latest
        FOR UPDATE
    """)
    insert_sql = text("""
        INSERT INTO scope3_market_internal.cvm_fii_latest AS old
        (cnpj, reference_date, document_version, delivery_date, source_url, payload, book_value_status)
        VALUES (:cnpj,:ref,:version,:delivery,:source,CAST(:payload AS jsonb),:status)
        ON CONFLICT (cnpj) DO UPDATE SET
            reference_date=EXCLUDED.reference_date, document_version=EXCLUDED.document_version,
            delivery_date=EXCLUDED.delivery_date, fetched_at=now(), source_url=EXCLUDED.source_url,
            payload=EXCLUDED.payload, book_value_status=EXCLUDED.book_value_status
        WHERE (EXCLUDED.reference_date,EXCLUDED.document_version) >
              (old.reference_date,old.document_version)
    """)
    count = 0
    with engine.begin() as conn:
        # Serialize writers including records that do not exist yet.
        conn.execute(text("SELECT pg_advisory_xact_lock(731029452)"))
        existing_by_cnpj = {r["cnpj"]:r for r in conn.execute(existing_sql).mappings()}
        pending = []
        for row in rows:
            if row.get("publication_allowed") is not False:
                raise ValueError("publication must remain blocked")
            ref = date.fromisoformat(row["reference_date"])
            version = row["document_version"]
            existing = existing_by_cnpj.get(row["cnpj"])
            if existing and (existing["reference_date"],existing["document_version"]) == (ref,version):
                if existing["payload"] != row:
                    raise ValueError("changed payload for same CVM revision")
                continue
            if existing and (existing["reference_date"],existing["document_version"]) > (ref,version):
                continue
            pending.append({"cnpj":row["cnpj"],"ref":ref,"version":version,
                       "delivery":date.fromisoformat(row["delivery_date"]),"source":source_url,
                       "payload":json.dumps(row, ensure_ascii=False),"status":row["book_value_status"]})
        # Batch bounded to avoid one network round trip per fund.
        for start in range(0, len(pending), 200):
            batch = pending[start:start+200]
            conn.execute(insert_sql, batch)
            count += len(batch)
    return count

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _, summary = collect(datetime.now(timezone.utc).year)
    print(json.dumps(summary, ensure_ascii=False))
