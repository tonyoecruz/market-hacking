from collections import Counter,defaultdict
from datetime import datetime,timezone
import json
from modules.cvm_extractor import SOURCES,open_archive,read_csv_rows
from modules.cvm_fundamentals import normalize_cnpj,normalize_text,document_version,parse_reference_date,_select_file
from modules.cvm_corporate_actions import quantities,reconcile_scale,class_reconciliation,parse_fre_reference

year=datetime.now(timezone.utc).year
today=datetime.now(timezone.utc).date()
SOURCES.update(fre=("CIA_ABERTA/DOC/FRE/DADOS","fre_cia_aberta"),ipe=("CIA_ABERTA/DOC/IPE/DADOS","ipe_cia_aberta"))
raw=defaultdict(set); latest={}
for kind,y in (("dfp",year-2),("dfp",year-1),("itr",year-1),("itr",year)):
    with open_archive(kind,y) as z:
        for r in read_csv_rows(z,_select_file(z,"_composicao_capital_")):
            c=normalize_cnpj(r.get("CNPJ_CIA"));dt=parse_reference_date(r.get("DT_REFER"));v=document_version(r.get("VERSAO"))
            if not c or dt is None or dt>today or v is None:continue
            key=(c,dt,kind,v)
            a=quantities([r.get(x) for x in ("QT_ACAO_ORDIN_CAP_INTEGR","QT_ACAO_PREF_CAP_INTEGR","QT_ACAO_TOTAL_CAP_INTEGR")])
            raw[key].add(a)
            prev=latest.get((c,dt,kind))
            if prev is None or v>prev:latest[(c,dt,kind)]=v
fre=defaultdict(set); types=Counter(); classes=defaultdict(list); latest_fre={}; fre_dates=Counter(); fre_reject=Counter(); all_fre_issuers=set(); unparsed=Counter()
for fre_year in (year-1,year):
    with open_archive("fre",fre_year) as z:
        for r in read_csv_rows(z,_select_file(z,"_capital_social_"+str(fre_year))):
            c=normalize_cnpj(r.get("CNPJ_Companhia"));dt=parse_fre_reference(r.get("Data_Referencia"));v=document_version(r.get("Versao"))
            typ=normalize_text(r.get("Tipo_Capital"));types[typ]+=1
            if c:all_fre_issuers.add(c)
            if not c:fre_reject["INVALID_CNPJ"]+=1;continue
            if dt is None:fre_reject["INVALID_REFERENCE_DATE"]+=1;unparsed[str(r.get("Data_Referencia"))[:30]]+=1;continue
            fre_dates[dt.isoformat()]+=1
            if dt>today:fre_reject["FUTURE_REFERENCE_DATE"]+=1;continue
            if v is None:fre_reject["INVALID_VERSION"]+=1;continue
            k=(c,dt,v,str(r.get("ID_Documento")),str(r.get("ID_Capital_Social")))
            fre[k].add((typ,quantities([r.get(x) for x in ("Quantidade_Acoes_Ordinarias","Quantidade_Acoes_Preferenciais","Quantidade_Total_Acoes")])))
            latest_fre[(c,dt)]=max(v,latest_fre.get((c,dt),0))
        for r in read_csv_rows(z,_select_file(z,"_capital_social_classe_acao_")):
            c=normalize_cnpj(r.get("CNPJ_Companhia"));dt=parse_fre_reference(r.get("Data_Referencia"));v=document_version(r.get("Versao"))
            k=(c,dt,v,str(r.get("ID_Documento")),str(r.get("ID_Capital_Social")))
            classes[k].append((normalize_text(r.get("Tipo_Classe_Acao_Preferencial")),r.get("Quantidade_Acoes")))
# Reject unknown capital types; approval date is not automatically an accounting reference date.
paid={"INTEGRALIZADO","CAPITAL INTEGRALIZADO","CAPITAL SOCIAL INTEGRALIZADO"}
by_date=defaultdict(list)
for k,vals in fre.items():
    if k[2]!=latest_fre[(k[0],k[1])] or len(vals)!=1:continue
    typ,q=next(iter(vals))
    if typ in paid and q is not None:by_date[k[:2]].append((k,q))
stats=Counter(); company=defaultdict(set); class_stats=Counter()
for (c,dt,kind),v in latest.items():
    vals=raw[(c,dt,kind,v)]; candidates=by_date[(c,dt)]
    if len(vals)!=1 or len(candidates)!=1:
        stats["NO_UNIQUE_SAME_DATE_PAID_IN"]+=1;continue
    k,b=candidates[0];a=next(iter(vals))
    res=reconcile_scale(a,b,same_date=True,paid_in=True)
    tag=str(res["factor"]) if res["factor"] is not None else res["status"]
    stats[tag]+=1;company[tag].add(c)
    if b[1]>0:
        class_stats["RECONCILED" if class_reconciliation(b[1],classes[k]) else "REVIEW"]+=1
print("FRE_CAPITAL_TYPES",json.dumps(types,sort_keys=True))
print("FRE_DATE_REJECTIONS",json.dumps(fre_reject,sort_keys=True))
print("FRE_REFERENCE_DATES",json.dumps(dict(fre_dates.most_common(8)),sort_keys=True))
print("FRE_ALL_ISSUERS",len(all_fre_issuers))
print("FRE_UNPARSED_REFERENCE_SAMPLES",json.dumps(dict(unparsed.most_common(8))))
print("CAPITAL_MATCH",json.dumps(stats,sort_keys=True))
print("CAPITAL_COMPANIES",json.dumps({k:len(v) for k,v in company.items()},sort_keys=True))
print("CLASS_MATCH",json.dumps(class_stats,sort_keys=True))
print("CAPITAL_SCOPE",len(latest),"FRE_KEYS",len(fre))
# IPE metadata identifies documents to review, not verified corporate actions.
tokens=("DESDOBRAMENTO","GRUPAMENTO","BONIFICAC","RECOMPRA","AUMENTO DE CAPITAL","REDUCAO DE CAPITAL")
matches=Counter(); issuers=defaultdict(set); docs=0; ipe_fields=set()
for y in (year-1,year):
    with open_archive("ipe",y) as z:
        member=_select_file(z,"ipe_cia_aberta_"+str(y))
        for r in read_csv_rows(z,member):
            docs+=1
            ipe_fields.update(r)
            c=normalize_cnpj(r.get("CNPJ_Companhia") or r.get("CNPJ_CIA"))
            subject=normalize_text(" ".join(str(r.get(k) or "") for k in ("Assunto","Categoria","Tipo","Especie")))
            for token in tokens:
                if token in subject:
                    matches[token]+=1
                    if c:issuers[token].add(c)
print("IPE_DOCUMENTS",docs)
print("IPE_FIELDS",json.dumps(sorted(ipe_fields)))
print("IPE_TOPIC_MATCH",json.dumps(matches,sort_keys=True))
print("IPE_ISSUERS",json.dumps({k:len(v) for k,v in issuers.items()},sort_keys=True))
assert docs>0 and len(fre)>0 and len(raw)>0
print("PASS official source audit; no public values or inferred adjustment factors")
