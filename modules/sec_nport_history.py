"""SEC N-PORT research ingestion; no production activation or ticker inference."""
import csv
import hashlib
import io
import re
import zipfile
import tempfile
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal, InvalidOperation
from urllib.request import Request, urlopen

MAX_ZIP = 768 * 1024 * 1024
MAX_MEMBER = 256 * 1024 * 1024
MAX_ROWS = 200000
BASE = "https://www.sec.gov/files/dera/data/form-n-port-data-sets/"

@contextmanager
def download(year, quarter, user_agent):
    if type(year) is not int or not 2019 <= year <= 2100 or quarter not in (1,2,3,4):
        raise ValueError("Invalid quarter")
    if not isinstance(user_agent,str) or "@" not in user_agent or "\n" in user_agent:
        raise ValueError("SEC requires identifiable contact")
    url = BASE + f"{year}q{quarter}_nport.zip"
    with tempfile.TemporaryFile() as out:
        size=0
        with urlopen(Request(url,headers={"User-Agent":user_agent}),timeout=60) as response:
            if response.geturl() != url:
                raise ValueError("Unexpected redirect")
            while True:
                chunk=response.read(1024*1024)
                if not chunk:
                    break
                size+=len(chunk)
                if size>MAX_ZIP:
                    raise ValueError("Archive exceeds limit")
                out.write(chunk)
        out.seek(0)
        yield out

def records(z, filename, required):
    matches=[i for i in z.infolist() if i.filename.lower()==filename.lower()]
    if len(matches)!=1 or matches[0].file_size>MAX_MEMBER:
        raise ValueError("Missing, duplicate or oversize TSV: "+filename)
    with z.open(matches[0]) as stream:
        reader=csv.DictReader(io.TextIOWrapper(stream,encoding="utf-8-sig"),delimiter="\t")
        if not set(required).issubset(reader.fieldnames or []):
            raise ValueError("Unexpected SEC schema: "+filename)
        for i,row in enumerate(reader):
            if i>=MAX_ROWS:
                raise ValueError("Row limit exceeded")
            if None in row:
                raise ValueError("Malformed TSV")
            yield row

def parse_date(value):
    for fmt in ("%Y-%m-%d","%d-%b-%Y"):
        try:
            return datetime.strptime(value,fmt).date()
        except ValueError:
            pass
    raise ValueError("Invalid SEC date")

def parse(raw, diagnostics=None):
    diagnostics = {} if diagnostics is None else diagnostics
    def reject(reason):
        diagnostics[reason] = diagnostics.get(reason, 0) + 1
    stream=io.BytesIO(raw) if isinstance(raw,bytes) else raw
    stream.seek(0)
    h=hashlib.sha256()
    size=0
    while True:
        chunk=stream.read(1024*1024)
        if not chunk:
            break
        size+=len(chunk)
        if size>MAX_ZIP:
            raise ValueError("Archive exceeds limit")
        h.update(chunk)
    digest=h.hexdigest()
    stream.seek(0)
    with zipfile.ZipFile(stream) as z:
        submissions={}
        for r in records(z,"SUBMISSION.tsv",("ACCESSION_NUMBER","FILING_DATE","REPORT_DATE")):
            key=r["ACCESSION_NUMBER"]
            if not key or key in submissions:
                raise ValueError("Ambiguous accession")
            filing,report=map(parse_date,(r["FILING_DATE"],r["REPORT_DATE"]))
            if filing<report:
                raise ValueError("Filing before report")
            submissions[key]=(filing,report)
        series={}
        conflicts=set()
        for r in records(z,"FUND_REPORTED_INFO.tsv",("ACCESSION_NUMBER","SERIES_ID")):
            key=r["ACCESSION_NUMBER"]
            sid=r["SERIES_ID"]
            if not re.fullmatch(r"S[0-9]+",sid or ""):
                conflicts.add(key)
                reject("invalid_series_rows")
                continue
            if key in series and series[key]!=sid:
                conflicts.add(key)
                reject("conflicting_series_rows")
            series[key]=sid
        fields=tuple(f"MONTHLY_TOTAL_RETURN{i}" for i in (1,2,3))
        seen=set()
        for r in records(z,"MONTHLY_TOTAL_RETURN.tsv",("ACCESSION_NUMBER","MONTHLY_TOTAL_RETURN_ID","CLASS_ID",*fields)):
            acc,cls=r["ACCESSION_NUMBER"],r["CLASS_ID"] or None
            return_id=r["MONTHLY_TOTAL_RETURN_ID"]
            if not return_id or not return_id.isdecimal():
                raise ValueError("Invalid return row identity")
            if acc in conflicts or acc not in submissions or acc not in series:
                reject("unresolved_series_returns")
                continue
            if cls is not None and not re.fullmatch(r"C[0-9]+",cls):
                reject("invalid_class_returns")
                continue
            key=(acc,return_id)
            if key in seen:
                raise ValueError("Duplicate return class")
            seen.add(key)
            values=[]
            for field in fields:
                try:
                    v=Decimal(r[field])
                except (InvalidOperation,TypeError):
                    if r[field] not in ("",None):
                        raise ValueError("Malformed reported return")
                    v=None
                if v is not None and (not v.is_finite() or v< -100):
                    raise ValueError("Invalid reported percent return")
                values.append(str(v) if v is not None else None)
            filing,report=submissions[acc]
            yield dict(accession=acc,series_id=series[acc],class_id=cls,return_id=return_id,
                       filing_date=filing.isoformat(),report_date=report.isoformat(),
                       returns_percent=values,source_digest=digest,
                       publication_allowed=False)
