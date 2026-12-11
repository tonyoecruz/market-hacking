"""Read-only sampling, no publication, no persistent downloads."""
from collections import Counter,defaultdict
from datetime import datetime,timezone
from hashlib import sha256
from urllib.parse import urlsplit
from io import BytesIO
import json,re
import requests
from pypdf import PdfReader
from modules.cvm_extractor import SOURCES,open_archive,read_csv_rows
from modules.cvm_fundamentals import normalize_text,_select_file,normalize_cnpj
from modules.cvm_corporate_actions import parse_fre_reference

SOURCES["ipe"]=("CIA_ABERTA/DOC/IPE/DADOS","ipe_cia_aberta")
today=datetime.now(timezone.utc).date()
topics={"SPLIT":"DESDOBRAMENTO","REVERSE_SPLIT":"GRUPAMENTO","BONUS":"BONIFICAC"}
eligible=defaultdict(list); counts=Counter()
for year in (today.year-1,today.year):
    with open_archive("ipe",year) as z:
        for r in read_csv_rows(z,_select_file(z,"ipe_cia_aberta_"+str(year))):
            subject=normalize_text(r.get("Assunto"))
            delivery=parse_fre_reference(r.get("Data_Entrega"))
            if not delivery or delivery>today:continue
            for kind,token in topics.items():
                if token in subject:
                    counts[kind]+=1
                    eligible[kind].append((delivery,str(r.get("Protocolo_Entrega")),r))
print("IPE_ELIGIBLE",json.dumps(counts,sort_keys=True))
results=Counter()
for kind,token in topics.items():
    used=set(); selected=0
    for delivery,protocol,r in sorted(eligible[kind],key=lambda x:(x[0],x[1]),reverse=True):
        cnpj=normalize_cnpj(r.get("CNPJ_Companhia"))
        if not cnpj or cnpj in used or not protocol:continue
        used.add(cnpj);selected+=1
        url=str(r.get("Link_Download") or "")
        u=urlsplit(url)
        status="URL_REJECTED"; digest=None; pages=0; signals=[]; page_evidence=[]
        try:
            if u.scheme!="https" or u.hostname not in {"www.rad.cvm.gov.br","rad.cvm.gov.br","dados.cvm.gov.br","www.cvm.gov.br"} or u.username or u.password or u.port not in (None,443):
                raise ValueError("URL_REJECTED")
            with requests.get(url,stream=True,allow_redirects=False,timeout=(8,20),headers={"User-Agent":"SCOPE3-CVM-Evidence/1.0"}) as response:
                if response.status_code!=200:raise ValueError("HTTP_"+str(response.status_code))
                data=bytearray()
                for chunk in response.iter_content(65536):
                    data.extend(chunk)
                    if len(data)>8*1024*1024:raise ValueError("SIZE_LIMIT")
            if not data.startswith(b"%PDF-"):raise ValueError("NOT_PDF")
            digest=sha256(data).hexdigest()
            pdf=PdfReader(BytesIO(data),strict=True)
            if pdf.is_encrypted:raise ValueError("ENCRYPTED")
            pages=len(pdf.pages)
            if pages>30:raise ValueError("PAGE_LIMIT")
            page_text=[normalize_text(p.extract_text() or "") for p in pdf.pages]
            body=" ".join(page_text)
            for i,content in enumerate(page_text,1):
                if token not in content:continue
                ratio_hint=bool(re.search(r"\b\d+[,.]?\d*\s*(?:ACOES?\s+)?(?:PARA|POR|:)\s*\d+[,.]?\d*",content))
                date_hint=bool(re.search(r"\b\d{1,2}/\d{1,2}/\d{4}\b|\b\d{1,2} DE [A-Z]+ DE \d{4}\b",content))
                page_evidence.append({"page":i,"ratio_hint":ratio_hint,"date_hint":date_hint,"approval_hint":"APROVAD" in content,"proposal_hint":"PROPOSTA" in content,"cancellation_hint":"CANCELAD" in content})
            if not body:raise ValueError("TEXT_UNAVAILABLE")
            signals=[k for k in (token,"APROVAD","PROPOSTA","DATA DE","CANCELAD","RATIFIC","ACAO","ACOES") if k in body]
            status="TOPIC_IN_PDF" if token in body else "TOPIC_NOT_CONFIRMED"
        except ValueError as e:
            status=str(e) if str(e) in {"URL_REJECTED","SIZE_LIMIT","NOT_PDF","ENCRYPTED","PAGE_LIMIT","TEXT_UNAVAILABLE"} or str(e).startswith("HTTP_") else "PARSE_REVIEW"
        except Exception:
            status="FETCH_OR_PARSE_REVIEW"
        results[kind+"|"+status]+=1
        print("IPE_EVIDENCE",json.dumps({"kind":kind,"cnpj":cnpj,"protocol":protocol,"delivery":str(delivery),"version":r.get("Versao"),"url":url if u.hostname in {"www.rad.cvm.gov.br","rad.cvm.gov.br","dados.cvm.gov.br","www.cvm.gov.br"} else None,"status":status,"sha256":digest,"pages":pages,"signals":signals,"page_evidence":page_evidence,"publication_allowed":False},ensure_ascii=True))
        if selected>=4:break
print("IPE_PDF_RESULTS",json.dumps(results,sort_keys=True))
assert sum(results.values())>0
print("PASS bounded document probe; no event or adjustment approved")
