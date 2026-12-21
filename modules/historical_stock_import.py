"""CVM historical company accounting, not per-share or market return data."""
import io,json,zipfile
from collections import defaultdict
from datetime import date
from decimal import Decimal
from scripts.audit_cvm_history_sources import BASE,SOURCES,download
from scripts.reconstruct_stock_history import filing_metadata,as_of_documents,available_records
from modules.cvm_fundamentals import load_financial_statements
from modules.historical_import import CUTOFFS,canonical,digest

DEFAULT_SOURCES = (("dfp",2024),("dfp",2025),("dfp",2026),("itr",2025),("itr",2026))

def load_documents(sources=DEFAULT_SOURCES):
    metas={"dfp":defaultdict(set),"itr":defaultdict(set)}
    docs={"dfp":{},"itr":{}}
    hashes={}
    for kind,year in sources:
        path,member=SOURCES[kind]
        raw=download(BASE+path.format(year=year))
        hashes[f"{kind}_{year}"]=digest(raw)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            metadata=filing_metadata(z,member.format(year=year))
            data=load_financial_statements(kind,year,all_versions=True,supplied_archive=z)
        if sources!=DEFAULT_SOURCES and not (set(metadata)&set(data)):
            raise ValueError("No exact receipt/version matches in selected CVM archive")
        del raw
        for k,v in metadata.items():metas[kind][k].update(v)
        for k,v in data.items():
            if k in docs[kind] and docs[kind][k]!=v:raise ValueError("Conflicting accounting bodies")
            docs[kind][k]=v
    return metas,docs,hashes

def accounting_rows(metas,docs,hashes,cutoffs=CUTOFFS):
    src=digest(canonical(hashes).encode())
    result=[]
    for cutoff in cutoffs:
        a,_=as_of_documents(metas["dfp"],docs["dfp"],cutoff)
        q,_=as_of_documents(metas["itr"],docs["itr"],cutoff)
        records,_=available_records(a,q)
        evidence=defaultdict(list)
        for kind,selected in (("dfp",a),("itr",q)):
            for (entity,ref),doc in selected.items():
                if doc.get("blocked"):continue
                key=(entity,ref,doc["version"])
                meta=metas[kind][key]
                if len(meta)!=1:raise ValueError("Ambiguous document")
                delivered,doc_id=next(iter(meta))
                if not ref<=delivered<=cutoff:raise ValueError("Invalid availability")
                evidence[entity].append({"source":kind,"reference":ref.isoformat(),
                    "version":doc["version"],"delivered":delivered.isoformat(),"document_id":doc_id})
        for entity,record in sorted(records.items()):
            ref=date.fromisoformat(record["fundamentals_as_of"])
            kind=record["fundamentals_source"].lower().removeprefix("cvm_")
            version=record["document_version"]
            ev=evidence[entity]
            main=[x for x in ev if x["source"]==kind and x["reference"]==ref.isoformat() and x["version"]==version]
            if len(main)!=1:raise ValueError("Missing exact principal document")
            # Conservative availability: latest receipt of all selected accounting documents
            # for this company, including annual/quarterly inputs. Never backdate a derived value.
            delivered=max(date.fromisoformat(x["delivered"]) for x in ev)
            payload=json.loads(json.dumps(record,default=str,allow_nan=False))
            payload.update({"documents":ev,"source_archive_digests":hashes,
              "accounting_status":"VALID" if record["balance_status"]=="VALID" and record["net_income_status"]=="VALID" else "REVIEW",
              "publication_allowed":False,"market_metrics_verified":False})
            result.append(dict(cutoff=cutoff.isoformat(),entity=entity,reference_date=ref.isoformat(),
                delivery_date=delivered.isoformat(),version=version,source_digest=src,payload=payload))
    return result,src

def make_stocks():
    rows,src=accounting_rows(*load_documents())
    if len(rows)<1000 or len({r["cutoff"] for r in rows})!=13:
        raise ValueError("Incomplete stock history")
    return rows,src
