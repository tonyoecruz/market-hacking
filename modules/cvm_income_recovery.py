"""Shadow-only CVM income recovery. Never mutate the original accounting record."""
from decimal import Decimal
from datetime import date
from hashlib import sha256
import json
from . import cvm_fundamentals as f

COLUMNS=("PATRIMONIO LIQUIDO","PARTICIPACAO DOS NAO CONTROLADORES","PATRIMONIO LIQUIDO CONSOLIDADO")
LABELS=frozenset({"LUCRO LIQUIDO DO PERIODO","LUCRO/PREJUIZO LIQUIDO DO PERIODO","LUCRO OU PREJUIZO LIQUIDO DO PERIODO","LUCRO OU PREJUIZO DO PERIODO","LUCRO/PREJUIZO DO PERIODO","LUCRO LIQUIDO DO EXERCICIO","LUCRO/PREJUIZO LIQUIDO DO EXERCICIO","LUCRO OU PREJUIZO LIQUIDO DO EXERCICIO"})

def period_candidate(key, original, dmpl_rows, dra_values):
    """Key = cnpj, reference date, version, period start, end, order.
    dmpl_rows maps (account, normalized label) to column -> set of BRL Decimal.
    Exactly one complete matching row; no inference from comprehensive income.
    """
    total=original.get("consolidated_net_income")
    if f._income_status(original)=="VALID" or total is None or dra_values!={total}:return None
    candidates=[]
    for (code,label),cols in dmpl_rows.items():
        if label not in LABELS or not code:continue
        groups=[cols.get(k) for k in COLUMNS]
        if any(g is None or len(g)!=1 or None in g for g in groups):continue
        a,b,t=(next(iter(g)) for g in groups)
        if not all(isinstance(x,Decimal) and x.is_finite() for x in (a,b,t)):continue
        if a+b==t==total and not (t!=0 and a==b==0):
            candidates.append((code,label,a,b,t))
    if len(candidates)!=1:return None
    code,label,a,b,t=candidates[0]
    evidence={"key":[str(v) for v in key],"dmpl_account":code,"dmpl_label":label,"dmpl_columns":list(COLUMNS),"dmpl_values_brl":[str(a),str(b),str(t)],"dre_original_brl":{k:str(original[k]) if original.get(k) is not None else None for k in f.INCOME_PARTS},"dra_account":"4.01","dra_total_brl":str(total),"method":"DRE_DRA_DMPL_EXACT_V1","publication_allowed":False}
    evidence["evidence_sha256"]=sha256(json.dumps(evidence,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return {"consolidated_net_income":t,"parent_net_income":a,"noncontrolling_net_income":b,"evidence":evidence}

def shadow_ttm(record, periods):
    """periods: ordered (key, original period, candidate or None).
    Original records remain untouched. Calendar year or exact annual+YTD-comparative.
    """
    ref=date.fromisoformat(record["fundamentals_as_of"])
    if record.get("net_income_status")=="VALID":return None
    cnpj=record["cnpj"]
    if (ref.month,ref.day)==(12,31):
        expected=[(ref,date(ref.year,1,1),ref,"ULTIMO")]
        signs=[1]
    elif (ref.month,ref.day) in ((3,31),(6,30),(9,30)):
        ar=date(ref.year-1,12,31)
        expected=[(ar,date(ref.year-1,1,1),ar,"ULTIMO"),(ref,date(ref.year,1,1),ref,"ULTIMO"),(ref,date(ref.year-1,1,1),ref.replace(year=ref.year-1),"PENULTIMO")]
        signs=[1,1,-1]
    else:return None
    if len(periods)!=len(expected):return None
    parts=[];trace=[]; recovered=0
    for (key,original,candidate),exp in zip(periods,expected):
        if key[0]!=cnpj or (key[1],key[3],key[4],key[5])!=exp or not isinstance(key[2],int) or key[2]<1:return None
        if key[1]==ref and key[2]!=record.get("document_version"):return None
        if f._income_status(original)=="VALID":
            selected=original
            trace.append({"key":[str(v) for v in key],"method":"ORIGINAL_DRE","values_brl":{k:str(original[k]) for k in f.INCOME_PARTS}})
        elif candidate is not None:
            ev=candidate["evidence"]
            base={k:v for k,v in ev.items() if k!="evidence_sha256"}
            if ev["key"]!=[str(v) for v in key] or ev["evidence_sha256"]!=sha256(json.dumps(base,sort_keys=True,separators=(",",":")).encode()).hexdigest():return None
            if [str(candidate[k]) for k in ("parent_net_income","noncontrolling_net_income","consolidated_net_income")]!=ev["dmpl_values_brl"]:return None
            if ev["dre_original_brl"]!={k:str(original[k]) if original.get(k) is not None else None for k in f.INCOME_PARTS}:return None
            if candidate["consolidated_net_income"]!=original.get("consolidated_net_income"):return None
            selected=candidate;trace.append(ev);recovered+=1
        else:return None
        if f._income_status(selected)!="VALID":return None
        parts.append(selected)
    if not recovered:return None
    values={k+"_ttm":sum((sign*p[k] for sign,p in zip(signs,parts)),Decimal(0)) for k in f.INCOME_PARTS}
    if f._income_status(values,"_ttm")!="VALID" or values["consolidated_net_income_ttm"]!=record.get("consolidated_net_income_ttm"):return None
    if values["parent_net_income_ttm"]+values["noncontrolling_net_income_ttm"]!=values["consolidated_net_income_ttm"]:return None
    from .cvm_indicators import calculate_company_indicators
    preview=dict(record,**values);preview["net_income_status"]="VALID"
    indicators=calculate_company_indicators(preview)
    return {"cnpj":cnpj,"reference_date":ref.isoformat(),"status":"RECOVERY_REVIEW","publication_allowed":False,"values":values,"period_trace":trace,"candidate_indicators":indicators,"unverified":["accounting_semantics","share_scale","corporate_actions","public_release"]}
