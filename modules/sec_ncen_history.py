"""SEC N-CEN classification evidence; blank IS_ETF is unknown, not false."""
import hashlib
import io
import re
import zipfile
from urllib.request import Request, urlopen
from modules.sec_nport_history import records, parse_date

BASE = "https://www.sec.gov/files/dera/data/form-n-cen-data-sets/"
LIMIT = 64*1024*1024

def download(year, quarter, agent):
    if not 2018 <= year <= 2100 or quarter not in (1,2,3,4) or "@" not in agent or "\n" in agent or "\r" in agent:
        raise ValueError("Invalid SEC request")
    url=BASE+f"{year}q{quarter}_ncen.zip"
    with urlopen(Request(url,headers={"User-Agent":agent}),timeout=60) as response:
        raw=response.read(LIMIT+1)
    if len(raw)>LIMIT:
        raise ValueError("Archive too large")
    return raw

def parse(raw):
    digest=hashlib.sha256(raw).hexdigest()
    submissions={}
    seen=set()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for r in records(z,"SUBMISSION.tsv",("ACCESSION_NUMBER","SUBMISSION_TYPE","FILING_DATE","REPORT_ENDING_PERIOD")):
            if r["SUBMISSION_TYPE"] not in ("N-CEN","N-CEN/A"):
                continue
            acc=r["ACCESSION_NUMBER"]
            if acc in submissions:
                raise ValueError("Duplicate accession")
            filing,report=map(parse_date,(r["FILING_DATE"],r["REPORT_ENDING_PERIOD"]))
            if filing<report:
                raise ValueError("Invalid filing interval")
            submissions[acc]=(filing,report)
        for r in records(z,"FUND_REPORTED_INFO.tsv",("ACCESSION_NUMBER","SERIES_ID","IS_ETF")):
            acc,sid,flag=(r[k].strip() for k in ("ACCESSION_NUMBER","SERIES_ID","IS_ETF"))
            if not re.fullmatch(r"S[0-9]+",sid) or acc not in submissions:
                continue
            if flag not in ("Y","N",""):
                raise ValueError("Unexpected IS_ETF")
            key=(acc,sid)
            if key in seen:
                raise ValueError("Duplicate fund identity")
            seen.add(key)
            filing,report=submissions[acc]
            yield dict(accession=acc,series_id=sid,is_etf={"Y":True,"N":False,"":None}[flag],filing_date=filing.isoformat(),report_date=report.isoformat(),source_digest=digest)
