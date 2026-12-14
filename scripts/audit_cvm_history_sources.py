"""CVM source inventory: bounded HTTPS archives, aggregate metadata only.

Archives are open-data sources, not price histories. Do not treat a reference
date, current ZIP timestamp or fetched_at as historical delivery date.
"""
import csv
import hashlib
import io
import json
import sys
import zipfile
from collections import Counter
from datetime import date
import requests

BASE="https://dados.cvm.gov.br/dados/"
MAX_DOWNLOAD=80*1024*1024
MAX_MEMBER=40*1024*1024
SOURCES={
 "fii":("FII/DOC/INF_MENSAL/DADOS/inf_mensal_fii_{year}.zip","inf_mensal_fii_geral_{year}.csv"),
 "itr":("CIA_ABERTA/DOC/ITR/DADOS/itr_cia_aberta_{year}.zip","itr_cia_aberta_{year}.csv"),
 "dfp":("CIA_ABERTA/DOC/DFP/DADOS/dfp_cia_aberta_{year}.zip","dfp_cia_aberta_{year}.csv"),
}
def download(url):
    if not url.startswith(BASE): raise ValueError("Unexpected host")
    with requests.get(url,stream=True,timeout=(15,60),allow_redirects=False) as r:
        if r.status_code!=200: raise RuntimeError("CVM HTTP "+str(r.status_code))
        buf=io.BytesIO()
        for chunk in r.iter_content(256*1024):
            if buf.tell()+len(chunk)>MAX_DOWNLOAD: raise ValueError("Archive too large")
            buf.write(chunk)
        return buf.getvalue()

def summarize(raw,member):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names=z.namelist()
        matches=[n for n in names if n.lower().split("/")[-1]==member.lower()]
        if len(matches)!=1:
            return {"status":"SCHEMA_REVIEW","members":[n.split("/")[-1] for n in names[:35]],"sha256":hashlib.sha256(raw).hexdigest()}
        info=z.getinfo(matches[0])
        if info.file_size>MAX_MEMBER: raise ValueError("Metadata member too large")
        with z.open(info) as fh:
            reader=csv.DictReader(io.TextIOWrapper(fh,encoding="latin-1"),delimiter=";")
            cols=reader.fieldnames or []
            delivery=next((k for k in ("DT_RECEB","Data_Entrega","Data_Recebimento","Data_Entrega_Documento") if k in cols),None)
            reference=next((k for k in ("DT_REFER","Data_Referencia","Data_Competencia","Data_Referencia_Informe") if k in cols),None)
            entity=next((k for k in ("CNPJ_CIA","CNPJ_Fundo_Classe","CNPJ_Fundo","CNPJ_FUNDO") if k in cols),None)
            ver=next((k for k in ("VERSAO","Versao") if k in cols),None)
            months=Counter();entities=set();n=valid=0
            for row in reader:
                n+=1
                if entity and row.get(entity): entities.add(row[entity])
                if not all((delivery,reference,entity,ver)):continue
                try:
                    a=date.fromisoformat(row[reference][:10]);b=date.fromisoformat(row[delivery][:10]);v=int(row[ver])
                    if a<=b and v>=1 and row[entity]:
                        valid+=1;months[str(b)[:7]]+=1
                except (ValueError,TypeError):continue
            related={}
            for name in names:
                if name.split("/")[-1].startswith(("inf_mensal_fii_ativo_passivo_","inf_mensal_fii_complemento_")):
                    with z.open(name) as fh2:
                        related[name.split("/")[-1]]=next(csv.reader(io.TextIOWrapper(fh2,encoding="latin-1"),delimiter=";"))
            return {"related_headers":related,"status":"DELIVERY_METADATA_PRESENT" if valid else "DELIVERY_NOT_VERIFIED","rows":n,"entities":len(entities),
                    "valid_delivery_metadata":valid,"delivery_months":dict(sorted(months.items())),
                    "columns":cols,"sha256":hashlib.sha256(raw).hexdigest()}

def main():
    years=[2025,2026]
    for kind in ("fii","itr","dfp"):
        path,member=SOURCES[kind]
        for year in years:
            try:
                r=summarize(download(BASE+path.format(year=year)),member.format(year=year))
                print("CVM_HISTORY",kind,year,json.dumps(r,ensure_ascii=True),flush=True)
            except Exception as exc:
                print("CVM_HISTORY",kind,year,json.dumps({"status":"BLOCKED","reason":type(exc).__name__}),flush=True)
if __name__=="__main__":main()
