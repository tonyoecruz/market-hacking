"""CVM IPE evidence inventory (ODbL); never infer amounts or ex-dates from titles."""
import csv, hashlib, io, re, unicodedata, zipfile
from datetime import date
from urllib.request import urlopen

BASE="https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/IPE/DADOS/"
REQUIRED={"CNPJ_Companhia","Data_Entrega","Categoria","Tipo","Especie","Assunto","Protocolo_Entrega","Versao","Link_Download"}
MAX=32*1024*1024
KEYWORDS=re.compile(r"dividend|juros sobre capital|provento|desdobramento|grupamento|bonific|restituicao de capital|reducao de capital|amortiz|incorporacao|cisao|resgate de acoes")

def normalize(value):
    return "".join(c for c in unicodedata.normalize("NFKD",value.lower()) if not unicodedata.combining(c))

def download(year):
    if year not in (2025,2026):
        raise ValueError("Unreviewed IPE year")
    url=BASE+f"ipe_cia_aberta_{year}.zip"
    with urlopen(url,timeout=60) as resp:
        if resp.geturl()!=url:
            raise ValueError("Unexpected redirect")
        raw=resp.read(MAX+1)
    if len(raw)>MAX:
        raise ValueError("IPE archive exceeds limit")
    return raw

def parse(raw, year, diagnostics=None):
    diagnostics={} if diagnostics is None else diagnostics
    digest=hashlib.sha256(raw).hexdigest()
    seen=set()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        members=[x for x in z.infolist() if x.filename.lower().endswith(".csv")]
        if len(members)!=1 or members[0].file_size>128*1024*1024:
            raise ValueError("Unexpected IPE archive")
        text=z.read(members[0])
        try: text=text.decode("utf-8-sig")
        except UnicodeDecodeError: text=text.decode("latin1")
        reader=csv.DictReader(io.StringIO(text),delimiter=";")
        if not REQUIRED.issubset(reader.fieldnames or []):
            raise ValueError("Unexpected IPE columns")
        for r in reader:
            if None in r or any(r.get(k) is None for k in REQUIRED):
                diagnostics["malformed"]=diagnostics.get("malformed",0)+1
                continue
            if not KEYWORDS.search(normalize(" ".join(r[k] for k in ("Categoria","Tipo","Especie","Assunto")))):
                continue
            cnpj=re.sub(r"\D","",r["CNPJ_Companhia"])
            try: delivered=date.fromisoformat(r["Data_Entrega"][:10])
            except ValueError:
                diagnostics["invalid_date"]=diagnostics.get("invalid_date",0)+1
                continue
            protocol,version=r["Protocolo_Entrega"].strip(),r["Versao"].strip()
            link=r["Link_Download"].strip()
            if len(cnpj)!=14 or not protocol or not version or delivered.year!=year or not link.startswith(("https://","http://")):
                diagnostics["invalid_identity"]=diagnostics.get("invalid_identity",0)+1
                continue
            key=(protocol,version)
            if key in seen:
                diagnostics["duplicate"]=diagnostics.get("duplicate",0)+1
                continue
            seen.add(key)
            yield dict(cnpj=cnpj,delivery_date=delivered.isoformat(),protocol=protocol,version=version,
                       category=r["Categoria"],subject=r["Assunto"],document_url=link,source_digest=digest,
                       event_verified=False)
