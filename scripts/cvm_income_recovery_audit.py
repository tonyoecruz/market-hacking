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
target=defaultdict(dict); expected=Counter(); unavailable=Counter(); all_periods=defaultdict(list); recovered_periods={}; individual_income={}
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
    dra=defaultdict(set); individual=defaultdict(set)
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
        for row in f.read_csv_rows(z,f._select_file(z,"_dre_ind_")):
            k=(f.normalize_cnpj(row.get("CNPJ_CIA")),f.parse_reference_date(row.get("DT_REFER")),f.document_version(row.get("VERSAO")),f.parse_reference_date(row.get("DT_INI_EXERC")),f.parse_reference_date(row.get("DT_FIM_EXERC")),f.normalize_text(row.get("ORDEM_EXERC")))
            if k not in wanted:continue
            lab=f.normalize_text(row.get("DS_CONTA"))
            if str(row.get("CD_CONTA","")).strip()=="3.11" and ("LUCRO" in lab or "PREJUIZO" in lab) and "ABRANGENTE" not in lab:individual[k].add(f.monetary_value(row))
    for k,p in wanted.items():
        byrow=defaultdict(dict)
        for (code,lab,col),values in raw[k].items():byrow[(code,lab)][col]=values
        candidate=period_candidate(k,p,byrow,dra[k])
        if candidate:
            recovered_periods[k]=candidate
            vals=individual[k]; parent=candidate["parent_net_income"]
            individual_income[tuple(str(v) for v in k)]="CORROBORATES" if vals=={parent} else "MISSING_OR_AMBIGUOUS" if len(vals)!=1 or None in vals else "DIFFERENT_SCOPE_OR_VALUE"
            counts["CANDIDATE"]+=1;found[k[0]]+=1
        else:counts["REVIEW"]+=1
complete=0; coverage=Counter(); original_valid=0; review_groups=Counter(); label_groups=Counter(); original_attribution=Counter(); complete_ids=set(); ind_periods=Counter(); ind_companies=Counter(); review_matrix=Counter(); priority_filings=defaultdict(set)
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
        complete_ids.add(cnpj)
        flags=set(); ind_flags=set()
        for ev in result["period_trace"]:
            if ev["method"]=="ORIGINAL_DRE":continue
            label_groups[ev["dmpl_label"]]+=1
            tag_ind=individual_income.get(tuple(ev["key"]),"MISSING_OR_AMBIGUOUS")
            ind_periods[tag_ind]+=1;ind_flags.add(tag_ind)
            from decimal import Decimal
            orig=ev["dre_original_brl"]; p,m,t=map(Decimal,ev["dmpl_values_brl"])
            a=Decimal(orig["parent_net_income"]) if orig["parent_net_income"] is not None else None
            b=Decimal(orig["noncontrolling_net_income"]) if orig["noncontrolling_net_income"] is not None else None
            if a is None or b is None:tag="MISSING_ORIGINAL_ATTRIBUTION"
            elif a==b==0 and t!=0:tag="ZERO_ORIGINAL_ATTRIBUTION"
            elif a!=p or b!=m:tag="NONZERO_ORIGINAL_CONFLICT"
            else:tag="OTHER_REVIEW"
            original_attribution[tag]+=1; flags.add(tag)
        review_groups["+".join(sorted(flags))]+=1
        ind_companies["+".join(sorted(ind_flags))]+=1
        review_matrix[("+".join(sorted(flags)), "+".join(sorted(ind_flags)))]+=1
        if flags=={"ZERO_ORIGINAL_ATTRIBUTION"} and ind_flags=={"CORROBORATES"}:
            for ev in result["period_trace"]:
                k=ev["key"]; ref=date.fromisoformat(k[1]); kind=docs[(cnpj,ref)]["source"]
                priority_filings[(kind,ref.year)].add((cnpj,ref,int(k[2])))
        for k,v in result["candidate_indicators"].items():
            if k in ("roe_closing_equity_proxy","roa_closing_assets_proxy","margem_liquida") and v is not None:coverage[k]+=1
print("RECOVERY_COUNTS",json.dumps({"universe":len(records),"original_valid":original_valid,"candidate_periods":len(recovered_periods),"companies_with_candidate":len(found),"complete_shadow_ttm":complete,"remaining_review":len(records)-original_valid-complete},sort_keys=True))
print("INDICATOR_PREVIEW",json.dumps(coverage,sort_keys=True))
print("SEMANTIC_REVIEW_COMPANIES",json.dumps(review_groups,sort_keys=True))
print("ORIGINAL_ATTRIBUTION_PERIODS",json.dumps(original_attribution,sort_keys=True))
print("DMPL_RECOVERED_LABELS",json.dumps(label_groups,sort_keys=True))
print("INDIVIDUAL_DRE_PERIOD_EVIDENCE",json.dumps(ind_periods,sort_keys=True))
print("INDIVIDUAL_DRE_COMPANY_EVIDENCE",json.dumps(ind_companies,sort_keys=True))
print("RECOVERY_REVIEW_MATRIX",json.dumps({"|".join(k):v for k,v in review_matrix.items()},sort_keys=True))
assert sum(review_matrix.values())==complete
assert sum(review_groups.values())==complete
assert sum(ind_companies.values())==complete
assert complete>0
print("PASS shadow TTM, original records unchanged, no publication or DB writes")

# Review queue: official document index, never assume a newer version is equivalent.
from urllib.parse import urlsplit
filing_urls=defaultdict(set); index_diagnostics=Counter()
for (kind,y),keys in sorted(priority_filings.items()):
    with f.open_archive(kind,y) as z:
        member=f._select_file(z,kind+"_cia_aberta_"+str(y))
        for row in f.read_csv_rows(z,member):
            key=(f.normalize_cnpj(row.get("CNPJ_CIA")),f.parse_reference_date(row.get("DT_REFER")),f.document_version(row.get("VERSAO")))
            if key not in keys:continue
            link=str(row.get("LINK_DOC") or "").strip()
            u=urlsplit(link)
            index_diagnostics[(u.scheme or "EMPTY")+"|"+(u.hostname or "EMPTY")]+=1
            if u.scheme in ("https","http") and u.hostname in {"www.rad.cvm.gov.br","rad.cvm.gov.br","dados.cvm.gov.br","www.cvm.gov.br","www.cvm.gov.br","sistemas.cvm.gov.br"} and not u.username and not u.password:
                filing_urls[(kind,*key)].add(link)
summary=Counter(); issuer_status=defaultdict(list)
for (kind,y),keys in sorted(priority_filings.items()):
    for key in sorted(keys):
        links=filing_urls[(kind,*key)]
        status="EXACT_DOCUMENT_LOCATED" if len(links)==1 else "MISSING_OR_AMBIGUOUS"
        summary[status]+=1;issuer_status[key[0]].append(status)
        print("PRIORITY_REVIEW",json.dumps({"cnpj":key[0],"reference":str(key[1]),"version":key[2],"source":kind,"url":next(iter(links)) if len(links)==1 else None,"status":status,"publication_allowed":False}))
print("PRIORITY_LINK_SCHEMES",json.dumps(index_diagnostics,sort_keys=True))
print("PRIORITY_FILING_INDEX",json.dumps(summary,sort_keys=True))
print("PRIORITY_ISSUERS",len(issuer_status),"FULL_LINK_COVERAGE",sum(all(x=="EXACT_DOCUMENT_LOCATED" for x in s) for s in issuer_status.values()))
print("PASS review queue only; notes and accounting approval still required")
