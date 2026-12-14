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
if __name__=="__main__":main()
