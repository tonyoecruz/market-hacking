"""SEC EDGAR US fundamentals and fund identity. Private research only.

Companyfacts contains entity-wide US-GAAP facts, not verified security-level
valuations. No quote scraping, no paid source, no invented dividends.
"""
import hashlib
import json
import re
import time
from datetime import date,datetime,timezone,timedelta
from decimal import Decimal,InvalidOperation
from urllib.parse import urlparse
import requests

EXCHANGES={"NYSE","Nasdaq","NASDAQ","NYSE American"}
FORMS={"10-K","10-Q","10-K/A","10-Q/A"}
TAGS={
 "assets":("Assets",),
 "liabilities":("Liabilities",),
 "equity_parent":("StockholdersEquity",),
 "equity_total":("StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",),
 "cash":("CashAndCashEquivalentsAtCarryingValue",),
 "revenue":("RevenueFromContractWithCustomerExcludingAssessedTax","Revenues","SalesRevenueNet"),
 "operating_income":("OperatingIncomeLoss",),
 "net_income":("NetIncomeLoss",),
 "dividends_paid_company":("PaymentsOfDividendsCommonStock","PaymentsOfDividends"),
}
def iso(v): return date.fromisoformat(v)
def cik(v):
    if isinstance(v,bool) or not str(v).isdigit() or not 1<=int(v)<=9999999999:
        raise ValueError("invalid CIK")
    return str(v).zfill(10)
def number(v):
    if isinstance(v,bool): raise ValueError("invalid number")
    try: n=Decimal(str(v))
    except InvalidOperation: raise ValueError("invalid number") from None
    if not n.is_finite(): raise ValueError("invalid number")
    return n
def ticker(v):
    if not isinstance(v,str) or not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,14}",v): raise ValueError("invalid ticker")
    return v
def records(data,fields):
    cols=data["fields"]
    if len(cols)!=len(set(cols)) or not set(fields)<=set(cols): raise ValueError("unexpected SEC registry schema")
    for row in data["data"]:
        if len(row)!=len(cols): raise ValueError("invalid registry record")
        yield dict(zip(cols,row))
def company_registry(data):
    result={}
    for r in records(data,("cik","name","ticker","exchange")):
        if r["exchange"] not in EXCHANGES: continue
        k=ticker(r["ticker"]); row={"ticker":k,"cik":cik(r["cik"]),"name":r["name"],"exchange":r["exchange"],"classification":"LISTED_COMPANY_CANDIDATE"}
        if k in result and result[k]!=row: raise ValueError("ambiguous company ticker")
        result[k]=row
    return sorted(result.values(),key=lambda r:r["ticker"])
def fund_registry(data):
    result={}
    for r in records(data,("cik","seriesId","classId","symbol")):
        if not r["symbol"]: continue
        k=ticker(r["symbol"])
        if not re.fullmatch(r"S\d+",r["seriesId"]) or not re.fullmatch(r"C\d+",r["classId"]): raise ValueError("invalid SEC fund identifiers")
        row={"ticker":k,"cik":cik(r["cik"]),"series_id":r["seriesId"],"class_id":r["classId"],"classification":"REGISTERED_FUND_CANDIDATE"}
        if k in result and result[k]!=row: raise ValueError("ambiguous fund ticker")
        result[k]=row
    return sorted(result.values(),key=lambda r:r["ticker"])

def facts(data,tag,as_of):
    rows=data.get("facts",{}).get("us-gaap",{}).get(tag,{}).get("units",{}).get("USD",[])
    out=[]
    for r in rows:
        try:
            if r["form"] not in FORMS or iso(r["filed"])>as_of or iso(r["end"])>as_of: continue
            if not re.fullmatch(r"\d{10}-\d{2}-\d{6}",r["accn"]): continue
            if iso(r["filed"])<iso(r["end"]) or ("start" in r and iso(r["start"])>iso(r["end"])): continue
            out.append(dict(r,val=number(r["val"])))
        except (KeyError,ValueError,TypeError): continue
    return out

def choose(rows,start,end):
    matches=[r for r in rows if r.get("start")==start and r["end"]==end]
    if not matches: return None
    filed=max(r["filed"] for r in matches)
    latest=[r for r in matches if r["filed"]==filed]
    if len({r["val"] for r in latest})!=1: return None
    r=sorted(latest,key=lambda r:r["accn"])[-1]
    return {"value":str(r["val"]),"start":start,"end":end,"filed":r["filed"],"accession":r["accn"],"form":r["form"]}

def duration(r): return (iso(r["end"])-iso(r["start"])).days+1

def annual_period(rows,end):
    candidates={(r["start"],r["end"]) for r in rows if "start" in r and r["form"] in ("10-K","10-K/A") and r["end"]==end and 350<=duration(r)<=380}
    return next(iter(candidates)) if len(candidates)==1 else None

def ttm(rows,end):
    # Annual filing: exact fiscal year. Otherwise annual + current YTD - prior YTD.
    # Use the same XBRL concept and fiscal-period starts; never add quarterly and YTD facts.
    annual=annual_period(rows,end)
    if annual:
        a=choose(rows,*annual)
        if a: return {"value":a["value"],"method":"ANNUAL","components":[a]}
    prior_ends=sorted({r["end"] for r in rows if r["end"]<end and "start" in r and r["form"] in ("10-K","10-K/A") and 350<=duration(r)<=380},reverse=True)
    if not prior_ends: return None
    base=annual_period(rows,prior_ends[0])
    if not base: return None
    current_start=(iso(base[1])+timedelta(days=1)).isoformat()
    current=choose(rows,current_start,end)
    base_fact=choose(rows,*base)
    if not current or not base_fact or not 60<=(iso(end)-iso(current_start)).days+1<=300: return None
    current_days=(iso(end)-iso(current_start)).days+1
    candidates={r["end"] for r in rows if r.get("start")==base[0] and r["end"]<base[1] and abs(duration(r)-current_days)<=7}
    if len(candidates)!=1: return None
    previous=choose(rows,base[0],next(iter(candidates)))
    if not previous: return None
    value=number(base_fact["value"])+number(current["value"])-number(previous["value"])
    return {"value":str(value),"method":"ANNUAL_PLUS_YTD_MINUS_PRIOR_YTD","components":[base_fact,current,previous]}

def fundamentals(data,as_of):
    identity=cik(data["cik"])
    assets=facts(data,"Assets",as_of)
    ends=sorted({r["end"] for r in assets if "start" not in r},reverse=True)
    if not ends: raise ValueError("no supported US-GAAP balance")
    end=ends[0]
    metrics={}
    for field,tags in TAGS.items():
        choices=[]
        for tag in tags:
            rows=facts(data,tag,as_of)
            value=choose(rows,None,end) if field in ("assets","liabilities","equity_parent","equity_total","cash") else ttm(rows,end)
            if value: choices.append(dict(value,tag=tag,unit="USD"))
        # Alternative taxonomy tags are not interchangeable if values conflict.
        metrics[field]=choices[0] if choices and len({number(x["value"]) for x in choices})==1 else None
    def v(k): return number(metrics[k]["value"]) if metrics[k] else None
    a,l,e=v("assets"),v("liabilities"),v("equity_total")
    # Parent-only equity is NOT a substitute for consolidated equity.
    residual=a-l-e if None not in (a,l,e) else None
    status="INCOMPLETE" if residual is None else "VALID" if abs(residual)<=max(Decimal(1000),abs(a)*Decimal(".00001")) else "REVIEW"
    rev,op,net=v("revenue"),v("operating_income"),v("net_income")
    return {"cik":identity,"entity_name":data.get("entityName"),"as_of":as_of.isoformat(),"reference_date":end,
            "metrics":metrics,"balance_status":status,"balance_residual":str(residual) if residual is not None else None,
            "operating_margin":str(op/rev) if status=="VALID" and rev is not None and rev>0 and op is not None else None,
            "net_margin":str(net/rev) if status=="VALID" and rev is not None and rev>0 and net is not None else None,
            "dividends_paid_company_not_per_share":True,"security_level_verified":False,"publication_allowed":False}

class SecClient:
    def __init__(self,contact):
        if not isinstance(contact,str) or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",contact): raise ValueError("SEC_CONTACT_EMAIL required")
        self.headers={"User-Agent":"SCOPE3 research "+contact,"Accept":"application/json"}
        self.last=0
    def get(self,url):
        u=urlparse(url)
        if u.scheme!="https" or u.netloc not in ("www.sec.gov","data.sec.gov"): raise ValueError("SEC only")
        time.sleep(max(0,.5-(time.monotonic()-self.last)))
        self.last=time.monotonic()
        with requests.get(url,headers=self.headers,timeout=(5,25),stream=True,allow_redirects=False) as r:
            r.raise_for_status()
            if r.status_code!=200: raise ValueError("unexpected SEC response")
            b=bytearray()
            for chunk in r.iter_content(65536):
                b.extend(chunk)
                if len(b)>16*1024*1024: raise ValueError("SEC response too large")
        return json.loads(b,parse_float=Decimal)
    def registries(self):
        return (company_registry(self.get("https://www.sec.gov/files/company_tickers_exchange.json")),
                fund_registry(self.get("https://www.sec.gov/files/company_tickers_mf.json")))
    def company(self,identity,as_of):
        identity=cik(identity)
        data=self.get("https://data.sec.gov/api/xbrl/companyfacts/CIK"+identity+".json")
        if cik(data["cik"])!=identity: raise ValueError("CIK mismatch")
        return fundamentals(data,as_of)

def persist_registry(engine,companies,funds,now):
    from sqlalchemy import text
    if not companies or not funds: raise ValueError("empty registry")
    with engine.begin() as c:
        c.execute(text("SELECT pg_advisory_xact_lock(731029458)"))
        stmt=text("""INSERT INTO scope3_market_internal.us_sec_identity AS old
            (registry,ticker,cik,payload,last_seen_at) VALUES(:registry,:ticker,:cik,CAST(:payload AS jsonb),:n)
            ON CONFLICT(registry,ticker) DO UPDATE SET cik=EXCLUDED.cik,payload=EXCLUDED.payload,
            last_seen_at=EXCLUDED.last_seen_at,
            last_attempt_at=CASE WHEN old.cik=EXCLUDED.cik AND old.payload=EXCLUDED.payload THEN old.last_attempt_at END,
            last_success_at=CASE WHEN old.cik=EXCLUDED.cik AND old.payload=EXCLUDED.payload THEN old.last_success_at END
            WHERE old.last_seen_at<=EXCLUDED.last_seen_at""")
        for kind,rows in (("COMPANY",companies),("FUND",funds)):
            for start in range(0,len(rows),500):
                c.execute(stmt,[{"registry":kind,"ticker":r["ticker"],"cik":r["cik"],"payload":json.dumps(r),"n":now} for r in rows[start:start+500]])

def persist_fundamentals(engine,record,now):
    from sqlalchemy import text
    if record.get("publication_allowed") is not False or record.get("security_level_verified") is not False:
        raise ValueError("private company-level data only")
    ref,knowledge=iso(record["reference_date"]),iso(record["as_of"])
    if not ref<=knowledge<=now.date(): raise ValueError("invalid dates")
    with engine.begin() as c:
        c.execute(text("SELECT pg_advisory_xact_lock(731029458)"))
        count=c.execute(text("""INSERT INTO scope3_market_internal.us_sec_fundamentals AS old
            (cik,reference_date,knowledge_date,payload) VALUES(:cik,:ref,:knowledge,CAST(:payload AS jsonb))
            ON CONFLICT(cik) DO UPDATE SET reference_date=EXCLUDED.reference_date,
              knowledge_date=EXCLUDED.knowledge_date,payload=EXCLUDED.payload
            WHERE EXCLUDED.reference_date>=old.reference_date AND EXCLUDED.knowledge_date>=old.knowledge_date
              AND (EXCLUDED.reference_date>old.reference_date OR EXCLUDED.knowledge_date>old.knowledge_date)
            """),{"cik":cik(record["cik"]),"ref":ref,"knowledge":knowledge,"payload":json.dumps(record)}).rowcount
        c.execute(text("""UPDATE scope3_market_internal.us_sec_identity SET last_success_at=:n
             WHERE registry='COMPANY' AND cik=:cik"""),{"n":now,"cik":record["cik"]})
    return count

def refresh_if_due(db,enabled=False,contact=None,now=None):
    """Bounded opt-in cycle under the existing distributed scheduler lock.
    Weekly identity refresh; up to 3 issuer calls per eligible hourly cycle.
    """
    if not enabled: return "SKIPPED: SEC refresh disabled"
    if db.engine.dialect.name!="postgresql": raise ValueError("PostgreSQL required")
    from sqlalchemy import text
    now=now or datetime.now(timezone.utc)
    client=SecClient(contact)
    key="sec_us_last_registry_success"
    previous=db.get_setting(key)
    if previous and datetime.fromisoformat(previous)>now: raise ValueError("future registry timestamp")
    attempt="sec_us_last_cycle_attempt"
    last=db.get_setting(attempt)
    if last and now-datetime.fromisoformat(last)<timedelta(hours=1): return "SKIPPED: SEC cycle not due"
    with db.engine.connect() as c:
        c.execute(text("SELECT ticker FROM scope3_market_internal.us_sec_identity LIMIT 0"))
    db.set_setting(attempt,now.isoformat(),"SEC hourly reservation UTC")
    if not previous or now-datetime.fromisoformat(previous)>=timedelta(days=7):
        companies,funds=client.registries()
        persist_registry(db.engine,companies,funds,now)
        db.set_setting(key,now.isoformat(),"SEC registry success UTC")
    with db.engine.begin() as c:
        selected=c.execute(text("""SELECT cik FROM scope3_market_internal.us_sec_identity
            WHERE registry='COMPANY' AND last_seen_at>=:fresh
            AND (last_attempt_at IS NULL OR last_attempt_at<=:retry)
            AND (last_success_at IS NULL OR last_success_at<=:due)
            GROUP BY cik ORDER BY min(last_attempt_at) NULLS FIRST,cik LIMIT 3"""),
            {"fresh":now-timedelta(days=8),"retry":now-timedelta(days=1),"due":now-timedelta(days=7)}).scalars().all()
    saved=0
    for identity in selected:
        with db.engine.begin() as c:
            c.execute(text("UPDATE scope3_market_internal.us_sec_identity SET last_attempt_at=:n WHERE registry='COMPANY' AND cik=:id"),{"n":now,"id":identity})
        try:
            result=client.company(identity,now.date())
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code==404: continue
            raise
        except ValueError:
            continue
        saved+=persist_fundamentals(db.engine,result,now)
    return f"SUCCESS ({len(selected)} candidates; {saved} private writes)"
