"""Official SEC annual identity snapshots; no inferred ETF classification."""
import csv,hashlib,io,re
from datetime import date
from urllib.request import Request,urlopen

BASE="https://www.sec.gov/files/investment/data/other/investment-company-series-class-information/"
RELEASES={2023:date(2023,6,8),2024:date(2024,6,5),2025:date(2025,6,2),2026:date(2026,6,1)}
MAX_BYTES=32*1024*1024

def download(year,agent):
    if year not in RELEASES or "@" not in agent or "\n" in agent or "\r" in agent:
        raise ValueError("Unreviewed source or missing contact")
    urls={2023:BASE+"investment_company_series_class_2023.csv",2024:BASE.replace("series-class-information","series-and-class-information")+"investment-company-series-class-2024.csv",2025:BASE+"investment-company-series-class-2025.csv",2026:BASE+"investment-company-series-class-2026.csv"}
    url=urls[year]
    with urlopen(Request(url,headers={"User-Agent":agent}),timeout=60) as response:
        if response.geturl()!=url: raise ValueError("Unexpected redirect")
        raw=response.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES: raise ValueError("Snapshot too large")
    return raw

def parse_snapshot(raw,year):
    if year not in RELEASES: raise ValueError("Unreviewed release date")
    digest=hashlib.sha256(raw).hexdigest()
    try: decoded=raw.decode("utf-8-sig")
    except UnicodeDecodeError: decoded=raw.decode("cp1252")
    reader=csv.DictReader(io.StringIO(decoded))
    def norm(s): return re.sub(r"[^a-z0-9]","",s.lower())
    headers={norm(k):k for k in reader.fieldnames or []}
    def col(*names):
        for n in names:
            if n in headers:return headers[n]
        raise ValueError("Missing official column "+str(names))
    s=col("seriesid");c=col("classid","classcontractid");t=col("classticker","classtickersymbol","classcontracttickersymbol","tickersymbol")
    found={}
    conflicts=set()
    for r in reader:
        sid,cid,ticker=(r[k].strip() for k in (s,c,t))
        if not re.fullmatch(r"S[0-9]+",sid) or not re.fullmatch(r"C[0-9]+",cid) or not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,14}",ticker):continue
        key=(sid,cid)
        if key in found and found[key]!=ticker:conflicts.add(key)
        found[key]=ticker
    for (sid,cid),ticker in sorted(found.items()):
        if (sid,cid) in conflicts:continue
        yield dict(series_id=sid,class_id=cid,ticker=ticker,observed_on=RELEASES[year].isoformat(),source_digest=digest,etf_verified=False)
