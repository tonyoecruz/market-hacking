"""Inspect official ETF fund accounting and filing metadata schemas, no writes."""
import csv,io,zipfile,json
from scripts.audit_cvm_history_sources import download,BASE,MAX_MEMBER
from collections import Counter
def main():
    raw=download(BASE+"FIE/DOC/BALANCETE/DADOS/balancete_fie_202512.zip")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for n in z.namelist():
            if not n.lower().endswith(".csv") or z.getinfo(n).file_size>MAX_MEMBER:continue
            with z.open(n) as fh:
                reader=csv.DictReader(io.TextIOWrapper(fh,encoding="latin-1"),delimiter=";")
                cols=reader.fieldnames or []
                counts=Counter()
                type_col=next((k for k in cols if k.lower() in ("tp_fundo","tipo_fundo","tp_fundo_classe","tipo_fundo_classe")),None)
                for r in reader:
                    counts[r.get(type_col,"UNKNOWN")]+=1
                print("ETF_SOURCE",json.dumps({"member":n,"columns":cols,"types":dict(counts)}),flush=True)
    raw=download(BASE+"FI/DOC/ENTREGA/DADOS/fi_entrega_documento_202512.zip")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for n in z.namelist():
            if not n.lower().endswith(".csv"):continue
            with z.open(n) as fh:
                reader=csv.reader(io.TextIOWrapper(fh,encoding="latin-1"),delimiter=";")
                print("ETF_DELIVERY_SCHEMA",json.dumps({"member":n,"columns":next(reader),"uncompressed_bytes":z.getinfo(n).file_size}),flush=True)
if __name__=="__main__":main()
