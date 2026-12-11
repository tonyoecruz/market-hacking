"""CVM monthly reported yield history: NOT payment-event or DY TTM data."""
import json
from collections import Counter
from datetime import date,datetime,timezone
from .cvm_extractor import open_archive,read_csv_rows,get_source_url
from .cvm_fii_refresh import GENERAL,COMPLEMENT,index_rows,number

def collect(year,as_of=None):
    as_of=as_of or datetime.now(timezone.utc).date()
    with open_archive("fii",year) as archive:
        def member(suffix):
            matches=[n for n in archive.namelist() if n.lower().endswith(suffix)]
            if len(matches)!=1: raise ValueError("unexpected CVM layout")
            return matches[0]
        general,gc=index_rows(read_csv_rows(archive,member(f"_geral_{year}.csv")),GENERAL,as_of)
        complement,cc=index_rows(read_csv_rows(archive,member(f"_complemento_{year}.csv")),COMPLEMENT,as_of)
    latest={}
    for k in set(general)|gc|set(complement)|cc:
        identity=k[:2]
        if identity not in latest or k[2]>latest[identity][2]: latest[identity]=k
    rows=[]
    counts=Counter()
    for k in sorted(latest.values()):
        if k in gc or k in cc or k not in general or k not in complement:
            counts["conflict_or_missing"]+=1
            continue
        g,c=general[k],complement[k]
        try:
            delivery=date.fromisoformat(str(g["Data_Entrega"]).strip()[:10])
            if not k[1]<=delivery<=as_of: raise ValueError("invalid delivery")
        except (ValueError,TypeError):
            counts["unverified_delivery"]+=1
            continue
        n=number(c["Percentual_Dividend_Yield_Mes"])
        if n is not None and n<0: n=None
        counts["available" if n is not None else "missing"]+=1
        rows.append({"cnpj":k[0],"reference_date":k[1].isoformat(),"document_version":k[2],
                     "delivery_date":delivery.isoformat(),"source_url":get_source_url("fii",year),
                     "reported_monthly_yield_raw":str(n) if n is not None else None,
                     "payload":{"general":g,"complement":c,"unit_status":"RAW_AS_REPORTED",
                                "not_payment_history":True,"publication_allowed":False}})
    if not rows: raise ValueError("no monthly history")
    return rows,{"year":year,"records":len(rows),"funds":len({r["cnpj"] for r in rows}),
                 "latest_reference":max(r["reference_date"] for r in rows),**counts,
                 "publication_allowed":False}

def persist(engine,rows):
    from sqlalchemy import text
    if not rows or engine.dialect.name!="postgresql": raise ValueError("invalid monthly history")
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(731029456)"))
        old={(r["cnpj"],r["reference_date"].isoformat(),r["document_version"]):r["payload"]
             for r in conn.execute(text("SELECT cnpj,reference_date,document_version,payload FROM scope3_market_internal.cvm_fii_monthly_yield_history")).mappings()}
        pending=[]
        for r in rows:
            key=(r["cnpj"],r["reference_date"],r["document_version"])
            if r["payload"].get("publication_allowed") is not False or r["payload"].get("not_payment_history") is not True:
                raise ValueError("invalid monthly history flags")
            if key in old:
                if old[key]!=r["payload"]: raise ValueError("same revision changed")
                continue
            old[key]=r["payload"]
            pending.append(dict(r,payload=json.dumps(r["payload"],sort_keys=True,ensure_ascii=False)))
        stmt=text("""INSERT INTO scope3_market_internal.cvm_fii_monthly_yield_history
          (cnpj,reference_date,document_version,delivery_date,source_url,payload,reported_monthly_yield_raw)
          VALUES (:cnpj,:reference_date,:document_version,:delivery_date,:source_url,CAST(:payload AS jsonb),:reported_monthly_yield_raw)""")
        for start in range(0,len(pending),500): conn.execute(stmt,pending[start:start+500])
        return len(pending)

def refresh_if_due(db,enabled=False,now=None):
    if not enabled: return "SKIPPED: CVM monthly yield history disabled"
    now=now or datetime.now(timezone.utc)
    today=now.date()
    key="cvm_monthly_yield_last_success_utc"
    attempt="cvm_monthly_yield_last_attempt_utc"
    previous=db.get_setting(key)
    if previous and (today-date.fromisoformat(previous)).days<7: return "SKIPPED: weekly history not due"
    if db.get_setting(attempt)==today.isoformat(): return "SKIPPED: already attempted today"
    db.set_setting(attempt,today.isoformat(),"CVM monthly yield attempt UTC")
    total=0
    for year in (today.year-1,today.year):
        rows,_=collect(year,today)
        total+=persist(db.engine,rows)
    db.set_setting(key,today.isoformat(),"CVM monthly yield success UTC")
    return f"SUCCESS ({total} private monthly rows written; not payment history)"
