"""Reconstruct FII historical snapshots from exact CVM versioned reports.

CVM values are preserved in their source units. Do not interpret reported
monthly yields as exchange-traded total-return factors. Output aggregate audit
only; no public investment rankings and no production writes.
"""
import csv
import hashlib
import io
import json
import zipfile
from collections import defaultdict
from datetime import date
from decimal import Decimal,InvalidOperation
from routes.engines.historical_data import Filing,snapshot
from scripts.audit_cvm_history_sources import BASE,SOURCES,download,MAX_MEMBER

FIELDS=("Patrimonio_Liquido","Valor_Patrimonial_Cotas","Cotas_Emitidas",
        "Percentual_Dividend_Yield_Mes","Percentual_Amortizacao_Cotas_Mes",
        "Percentual_Rentabilidade_Efetiva_Mes","Percentual_Rentabilidade_Patrimonial_Mes")
def key(row):
    entity="".join(x for x in row["CNPJ_Fundo_Classe"] if x.isdigit())
    if len(entity)!=14: raise ValueError("Invalid identifier")
    return entity,date.fromisoformat(row["Data_Referencia"][:10]),int(row["Versao"])
def rows(z,name):
    info=z.getinfo(name)
    if info.file_size>MAX_MEMBER: raise ValueError("Oversize member")
    with z.open(info) as fh:
        yield from csv.DictReader(io.TextIOWrapper(fh,encoding="latin-1"),delimiter=";")
def decimal_source(s):
    if s is None or not s.strip(): return None
    try:
        d=Decimal(s.strip().replace(",","."))
        return str(d) if d.is_finite() else None
    except InvalidOperation:return None
def parse_archive(raw,year):
    digest=hashlib.sha256(raw).hexdigest()
    filings=[]; stats=defaultdict(int)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        complementary=defaultdict(set)
        for row in rows(z,f"inf_mensal_fii_complemento_{year}.csv"):
            try: k=key(row)
            except (ValueError,KeyError):stats["invalid_key"]+=1;continue
            values=tuple((field,decimal_source(row.get(field))) for field in FIELDS)
            complementary[k].add(values)
        for row in rows(z,f"inf_mensal_fii_geral_{year}.csv"):
            stats["general"]+=1
            try:
                entity,ref,version=key(row)
                delivered=date.fromisoformat(row["Data_Entrega"][:10])
                if delivered<ref or version<1:raise ValueError("Invalid timing")
            except (ValueError,KeyError):stats["invalid_metadata"]+=1;continue
            matches=complementary.get((entity,ref,version),set())
            if len(matches)!=1:
                stats["missing_or_conflicting_complement"]+=1
                # Preserve latest known filing even if its metrics are absent;
                # do not silently fall back to an older version with data.
                fields=()
            else:fields=next(iter(matches));stats["exact_join"]+=1
            fields=tuple(fields)+(("ISIN",row.get("Codigo_ISIN","").strip()),("segment",row.get("Segmento_Atuacao","").strip()))
            filings.append(Filing(entity,ref,delivered,version,digest,fields))
    return filings,dict(stats)

def audit(filings,cutoffs):
    results=[]
    for d in cutoffs:
        selected=snapshot(filings,d)
        complete=valid_isin=0
        for f in selected.values():
            v=dict(f.fields)
            if len(v.get("ISIN",""))==12:valid_isin+=1
            try:
                if Decimal(v["Patrimonio_Liquido"])>0 and Decimal(v["Valor_Patrimonial_Cotas"])>0 and Decimal(v["Cotas_Emitidas"])>0:complete+=1
            except (KeyError,TypeError,InvalidOperation):pass
        results.append({"cutoff":d.isoformat(),"entities":len(selected),"positive_nav_quota_units":complete,"isin_format_present":valid_isin})
    return results
def main():
    filings=[]
    for year in (2025,2026):
        path,_=SOURCES["fii"]
        raw=download(BASE+path.format(year=year))
        f,stats=parse_archive(raw,year)
        filings.extend(f)
        print("FII_HISTORY_JOIN",year,json.dumps(stats),flush=True)
    dates=[date(2025+(11+i)//12,(11+i)%12+1,13) for i in range(13)]
    for result in audit(filings,dates):print("FII_HISTORY_SNAPSHOT",json.dumps(result),flush=True)
if __name__=="__main__":main()
