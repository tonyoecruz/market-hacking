"""Read official CVM quarterly FII files, preserving versions and delivery dates.
No assumptions about vacancy units; raw area-weighted percentages are evidence.
"""
import csv
import hashlib
import io
import json
import re
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from zipfile import ZipFile
import requests

BASE="https://dados.cvm.gov.br/dados/fii/doc/INF_TRIMESTRAL/DADOS/"

def read_csv(z,name):
    raw=z.read(name)
    try: content=raw.decode("utf-8-sig")
    except UnicodeDecodeError: content=raw.decode("latin1")
    return list(csv.DictReader(io.StringIO(content),delimiter=";"))

def key(row):
    cnpj=re.sub(r"\D","",row.get("CNPJ_Fundo_Classe") or row.get("CNPJ_Fundo") or "")
    ref=date.fromisoformat(row["Data_Referencia"])
    ver=int(row["Versao"])
    if len(cnpj)!=14 or ver<1: raise ValueError("invalid document key")
    return cnpj,ref,ver

def decimal(raw):
    if raw is None or not raw.strip(): return None
    try:
        x=Decimal(raw.replace(",","."))
        return x if x.is_finite() else None
    except InvalidOperation:return None

def parse(raw,year):
    digest=hashlib.sha256(raw).hexdigest()
    with ZipFile(io.BytesIO(raw)) as z:
        def member(stem):
            names=[n for n in z.namelist() if n.rsplit("/",1)[-1]==f"inf_trimestral_fii_{stem}_{year}.csv"]
            if len(names)!=1: raise ValueError(f"missing {stem}")
            return names[0]
        general=read_csv(z,member("geral"))
        properties=read_csv(z,member("imovel"))
    metadata={}
    ambiguous=set()
    for r in general:
        try:
            k=key(r); delivery=date.fromisoformat(r["Data_Entrega"])
            isin=r.get("Codigo_ISIN","").strip().upper()
            if not re.fullmatch(r"[A-Z0-9]{12}",isin) or delivery<k[1]:continue
            val=(delivery,isin,r.get("Segmento_Atuacao",""))
            if k in ambiguous:continue
            if k in metadata and metadata[k]!=val:
                ambiguous.add(k);metadata.pop(k,None);continue
            metadata[k]=val
        except (KeyError,TypeError):continue
        except ValueError:continue
    groups=defaultdict(list)
    for r in properties:
        try: k=key(r)
        except (ValueError,KeyError,TypeError):continue
        if k in metadata: groups[k].append(r)
    out=[]
    for k,rows in groups.items():
        area=Decimal(0);weighted=Decimal(0);names=set();valid=True
        for r in rows:
            n=(r.get("Nome_Imovel","").strip().casefold(),r.get("Endereco","").strip().casefold())
            a=decimal(r.get("Area"));v=decimal(r.get("Percentual_Vacancia"))
            if not any(n) or n in names or a is None or a<=0 or v is None or not 0<=v<=100:
                valid=False;break
            names.add(n);area+=a;weighted+=a*v
        if not valid or area<=0:continue
        delivery,isin,segment=metadata[k]
        out.append({"cnpj":k[0],"reference_date":k[1].isoformat(),"version":k[2],
            "delivery_date":delivery.isoformat(),"isin":isin,"segment":segment,"property_count":len(names),
            "area":str(area),"weighted_vacancy_raw":str(weighted/area),
            "vacancy_unit":"UNVERIFIED","source_digest":digest,"source_url":BASE+f"inf_trimestral_fii_{year}.zip"})
    return sorted(out,key=lambda r:(r["cnpj"],r["reference_date"],r["version"]))

def main():
    all_rows=[]
    for year in (2024,2025,2026):
        r=requests.get(BASE+f"inf_trimestral_fii_{year}.zip",timeout=(10,60))
        r.raise_for_status()
        if len(r.content)>20*1024*1024:raise ValueError("unexpected file size")
        rows=parse(r.content,year)
        if not rows:raise ValueError(f"no rows for {year}")
        all_rows.extend(rows)
        print("CVM_PROPERTY_YEAR",year,len(rows))
    with open("cvm_fii_property_evidence.json","w",encoding="utf-8") as f:
        json.dump(all_rows,f,ensure_ascii=False,separators=(",",":"))
    print("CVM_PROPERTY_TOTAL",len(all_rows))
if __name__=="__main__":main()
