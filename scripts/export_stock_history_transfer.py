"""Export only open CVM-derived research rows, no production secrets or writes.
Transfer in bounded JSON lines with batch and cutoff counts. Source ODbL:
https://dados.cvm.gov.br/dataset/cia_aberta-doc-dfp
https://dados.cvm.gov.br/dataset/cia_aberta-doc-itr
"""
from modules.historical_stock_import import make_stocks
from modules.historical_import import canonical,digest
from collections import Counter
import json
rows,src=make_stocks()
# Preserve complete accounting records, including diagnostics, and exact evidence.
print("STOCK_TRANSFER_MANIFEST",canonical({"count":len(rows),"source_digest":src,
      "cutoffs":dict(Counter(r["cutoff"] for r in rows)),
      "valid":sum(r["payload"]["accounting_status"]=="VALID" for r in rows)}),flush=True)
# Small log lines. No production data, only publicly licensed CVM accounting.
for i in range(0,len(rows),10):
    chunk=rows[i:i+10]
    print("STOCK_TRANSFER_CHUNK",canonical({"offset":i,"rows":chunk}),flush=True)
print("STOCK_TRANSFER_END",len(rows),flush=True)
