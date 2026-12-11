from collections import Counter,defaultdict
from datetime import date,datetime,timezone
import json
from modules.cvm_income_recovery import period_candidate,shadow_ttm
from modules.cvm_indicators import calculate_company_indicators
from modules import cvm_fundamentals as f
from modules.cvm_stock_refresh import merge_documents
year=datetime.now(timezone.utc).year
sources=[("dfp",year-2),("dfp",year-1),("itr",year-1),("itr",year)]
annual,quarterly={},{}
for kind,y in sources:
    merge_documents(annual if kind=="dfp" else quarterly,f.load_financial_statements(kind,y))
docs=dict(quarterly);docs.update(annual)
records=f.build_company_fundamentals_from_documents(annual,quarterly)
target=defaultdict(dict); expected=Counter(); unavailable=Counter(); all_periods=defaultdict(list); recovered_periods={}
for cnpj,rec in records.items():
    if rec["net_income_status"]=="VALID":continue
    ref=date.fromisoformat(rec["fundamentals_as_of"]);d=docs[(cnpj,ref)]
    if d["source"]=="itr" and (ref.month,ref.day) in ((3,31),(6,30),(9,30)):
        ar=date(ref.year-1,12,31)
        periods=[(annual.get((cnpj,ar)),ar,date(ref.year-1,1,1),ar,"ULTIMO"),(d,ref,date(ref.year,1,1),ref,"ULTIMO"),(d,ref,date(ref.year-1,1,1),ref.replace(year=ref.year-1),"PENULTIMO")]
    elif d["source"]=="dfp" and (ref.month,ref.day)==(12,31):
        periods=[(d,ref,date(ref.year,1,1),ref,"ULTIMO")]
    else: periods=[];unavailable[cnpj]+=1
    for doc,dr,a,b,o in periods:
        p=f._income(doc,a,b,o)
        if doc is None:unavailable[cnpj]+=1;continue
        key=(cnpj,dr,doc["version"],a,b,o)
        all_periods[cnpj].append((key,p))
        if f._income_status(p)=="VALID":continue
        expected[cnpj]+=1
        target[(doc["source"],dr.year)][key]=p
counts=Counter(); found=Counter(); column_names=Counter()
for kind,y in sources:
    wanted=target.get((kind,y),{})
    if not wanted:continue
    raw=defaultdict(lambda:defaultdict(set))
    dra=defaultdict(set)
    with f.open_archive(kind,y) as z:
        for row in f.read_csv_rows(z,f._select_file(z,"_dmpl_con_")):
            k=(f.normalize_cnpj(row.get("CNPJ_CIA")),f.parse_reference_date(row.get("DT_REFER")),f.document_version(row.get("VERSAO")),f.parse_reference_date(row.get("DT_INI_EXERC")),f.parse_reference_date(row.get("DT_FIM_EXERC")),f.normalize_text(row.get("ORDEM_EXERC")))
            if k not in wanted:continue
            lab=f.normalize_text(row.get("DS_CONTA"))
            if lab not in {"LUCRO LIQUIDO DO PERIODO","LUCRO/PREJUIZO LIQUIDO DO PERIODO","LUCRO OU PREJUIZO LIQUIDO DO PERIODO","LUCRO OU PREJUIZO DO PERIODO","LUCRO/PREJUIZO DO PERIODO","LUCRO LIQUIDO DO EXERCICIO","LUCRO/PREJUIZO LIQUIDO DO EXERCICIO","LUCRO OU PREJUIZO LIQUIDO DO EXERCICIO"}:continue
            col=f.normalize_text(row.get("COLUNA_DF")); column_names[col]+=1
            # Only consolidated net-income movement; never use other comprehensive income.
            raw[k][(str(row.get("CD_CONTA","")).strip(),lab,col)].add(f.monetary_value(row))
        for row in f.read_csv_rows(z,f._select_file(z,"_dra_con_")):
            k=(f.normalize_cnpj(row.get("CNPJ_CIA")),f.parse_reference_date(row.get("DT_REFER")),f.document_version(row.get("VERSAO")),f.parse_reference_date(row.get("DT_INI_EXERC")),f.parse_reference_date(row.get("DT_FIM_EXERC")),f.normalize_text(row.get("ORDEM_EXERC")))
            if k not in wanted:continue
            lab=f.normalize_text(row.get("DS_CONTA"))
            if str(row.get("CD_CONTA","")).strip()=="4.01" and ("LUCRO" in lab or "PREJUIZO" in lab) and "ABRANGENTE" not in lab:dra[k].add(f.monetary_value(row))
    for k,p in wanted.items():
        byrow=defaultdict(dict)
        for (code,lab,col),values in raw[k].items():byrow[(code,lab)][col]=values
        candidate=period_candidate(k,p,byrow,dra[k])
        if candidate:
            recovered_periods[k]=candidate
            counts["CANDIDATE"]+=1;found[k[0]]+=1
        else:counts["REVIEW"]+=1
complete=0; coverage=Counter(); original_valid=0
for cnpj,record in records.items():
    if record["net_income_status"]=="VALID":
        original_valid+=1
        continue
    before=json.dumps(record,default=str,sort_keys=True)
    result=shadow_ttm(record,[(key,p,recovered_periods.get(key)) for key,p in all_periods[cnpj]]) if not unavailable[cnpj] else None
    assert json.dumps(record,default=str,sort_keys=True)==before
    if result:
        assert result["publication_allowed"] is False
        assert result["candidate_indicators"]["publication_allowed"] is False
        assert result["values"]["parent_net_income_ttm"]+result["values"]["noncontrolling_net_income_ttm"]==result["values"]["consolidated_net_income_ttm"]
        complete+=1
        for k,v in result["candidate_indicators"].items():
            if k in ("roe_closing_equity_proxy","roa_closing_assets_proxy","margem_liquida") and v is not None:coverage[k]+=1
print("RECOVERY_COUNTS",json.dumps({"universe":len(records),"original_valid":original_valid,"candidate_periods":len(recovered_periods),"companies_with_candidate":len(found),"complete_shadow_ttm":complete,"remaining_review":len(records)-original_valid-complete},sort_keys=True))
print("INDICATOR_PREVIEW",json.dumps(coverage,sort_keys=True))
assert complete>0
print("PASS shadow TTM, original records unchanged, no publication or DB writes")
