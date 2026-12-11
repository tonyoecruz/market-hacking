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
stats=Counter(); company=defaultdict(set); class_stats=Counter(); matched={}; eps_stats=Counter(); eps_companies=defaultdict(set)
for (c,dt,kind),v in latest.items():
    vals=raw[(c,dt,kind,v)]; candidates=by_date[(c,dt)]
    if len(vals)!=1 or len(candidates)!=1:
        stats["NO_UNIQUE_SAME_DATE_PAID_IN"]+=1;continue
    k,b=candidates[0];a=next(iter(vals))
    res=reconcile_scale(a,b,same_date=True,paid_in=True)
    tag=str(res["factor"]) if res["factor"] is not None else res["status"]
    stats[tag]+=1;company[tag].add(c)
    if res["factor"] is not None:
        matched[(c,dt,kind,v)]=(a,res["factor"],k,b)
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

from modules.cvm_eps_evidence import reconcile_reported_eps,finite
from modules.cvm_fundamentals import monetary_value,load_financial_statements,_income,_income_status
from datetime import date
# Only annual same-date single-species positions; no closing-share claim for EPS.
# EPS from CVM DRE accounts 3.99.01.*; per-share amounts are not monetary totals.
for y in (year-2,year-1):
    docs=load_financial_statements("dfp",y)
    wanted={key:val for key,val in matched.items() if key[2]=="dfp" and key[1].year==y and (key[1].month,key[1].day)==(12,31)}
    eps=defaultdict(set); treasury=defaultdict(set)
    with open_archive("dfp",y) as z:
        for row in read_csv_rows(z,_select_file(z,"_dre_con_")):
            c=normalize_cnpj(row.get("CNPJ_CIA"));dt=parse_reference_date(row.get("DT_REFER"));v=document_version(row.get("VERSAO"));key=(c,dt,"dfp",v)
            if key not in wanted:continue
            if parse_reference_date(row.get("DT_INI_EXERC"))!=date(y,1,1) or parse_reference_date(row.get("DT_FIM_EXERC"))!=dt or normalize_text(row.get("ORDEM_EXERC"))!="ULTIMO":continue
            label=normalize_text(row.get("DS_CONTA"));code=str(row.get("CD_CONTA") or "").strip()
            if code.startswith("3.99.01.") and label in ("ON","PN","ACAO ORDINARIA","ACAO PREFERENCIAL","ACOES ORDINARIAS","ACOES PREFERENCIAIS"):
                species="ON" if "ORDINARIA" in label or label=="ON" else "PN"
                if normalize_text(row.get("MOEDA")) in ("REAL","REAIS","BRL","R$"):
                    eps[(key,species)].add(finite(row.get("VL_CONTA")))
        for row in read_csv_rows(z,_select_file(z,"_composicao_capital_")):
            key=(normalize_cnpj(row.get("CNPJ_CIA")),parse_reference_date(row.get("DT_REFER")),"dfp",document_version(row.get("VERSAO")))
            if key in wanted:
                treasury[key].add(tuple(finite(row.get(k)) for k in ("QT_ACAO_ORDIN_TESOURO","QT_ACAO_PREF_TESOURO","QT_ACAO_TOTAL_TESOURO")))
    for key,(raw,factor,frekey,freval) in wanted.items():
        c,dt,kind,v=key
        doc=docs.get((c,dt))
        tag="REVIEW"
        if raw[0]>0 and raw[1]>0:tag="MULTI_SPECIES_REVIEW"
        elif not doc or doc["version"]!=v:tag="FILING_VERSION_REVIEW"
        else:
            p=_income(doc,date(y,1,1),dt,"ULTIMO")
            vals=eps[(key,"ON" if raw[0]>0 else "PN")]
            ts=treasury[key]
            if _income_status(p)!="VALID":tag="INCOME_REVIEW"
            elif len(vals)!=1 or None in vals:tag="REPORTED_EPS_UNAVAILABLE"
            elif len(ts)!=1:tag="TREASURY_REVIEW"
            else:
                t=next(iter(ts))
                if None in t or min(t)<0 or t[0]+t[1]!=t[2] or t[0]>raw[0] or t[1]>raw[1]:tag="TREASURY_REVIEW"
                else:
                    result=reconcile_reported_eps(p["parent_net_income"],next(iter(vals)),raw[2]-t[2],single_class=True,matched_period=True,scale_candidate=factor)
                    tag=result["status"]
        eps_stats[tag]+=1;eps_companies[tag].add(c)
print("EPS_ANNUAL_SCOPE",sum(eps_stats.values()))
print("EPS_RESULTS",json.dumps(eps_stats,sort_keys=True))
print("EPS_COMPANIES",json.dumps({k:len(v) for k,v in eps_companies.items()},sort_keys=True))
print("PASS EPS diagnostic only; no weighted-average share or publication approval")
