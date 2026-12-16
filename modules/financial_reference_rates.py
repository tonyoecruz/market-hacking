"""Official daily reference series; preserve original units and source digest."""
import csv
import hashlib
import io
import json
from datetime import date, datetime
from decimal import Decimal
from urllib.parse import urlencode
from urllib.request import urlopen

UNITS = {"SGS11": "percent_daily", "SGS12": "percent_daily", "DGS3MO": "percent_annual", "SGS1178": "percent_annual", "SGS4389": "percent_annual"}
MAX_BYTES = 8 * 1024 * 1024

def parse(raw, series, start, end):
    if series not in UNITS or start > end:
        raise ValueError("Invalid series or interval")
    digest = hashlib.sha256(raw).hexdigest()
    if series.startswith("SGS"):
        records = [(datetime.strptime(r["data"], "%d/%m/%Y").date(), r["valor"]) for r in json.loads(raw)]
    else:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        if reader.fieldnames not in (["observation_date", series], ["DATE", series]):
            raise ValueError("Unexpected FRED schema")
        records = [(date.fromisoformat(r[reader.fieldnames[0]]), r[series]) for r in reader]
    seen = set()
    rows = []
    for day, value in records:
        if day in seen or not start <= day <= end:
            raise ValueError("Duplicate or out-of-window observation")
        seen.add(day)
        if value in ("", "."):
            continue
        rate = Decimal(value)
        if not rate.is_finite() or rate <= -100 or rate > 100:
            raise ValueError("Invalid rate")
        rows.append(dict(series=series, observation_date=day.isoformat(), value=str(rate), unit=UNITS[series], source_digest=digest))
    if not rows:
        raise ValueError("No usable observations")
    return sorted(rows, key=lambda r: r["observation_date"])

def collect(series, start, end):
    if series not in UNITS or start > end or (end-start).days > 3660:
        raise ValueError("Invalid request window")
    if series.startswith("SGS"):
        query = urlencode(dict(formato="json", dataInicial=start.strftime("%d/%m/%Y"), dataFinal=end.strftime("%d/%m/%Y")))
        url = "https://api.bcb.gov.br/dados/serie/bcdata.sgs." + series[3:] + "/dados?" + query
    else:
        url = "https://fred.stlouisfed.org/graph/fredgraph.csv?" + urlencode(dict(id=series, cosd=start.isoformat(), coed=end.isoformat()))
    with urlopen(url, timeout=60) as response:
        raw = response.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:
        raise ValueError("Response too large")
    return parse(raw, series, start, end)

def compound_bcb(rows):
    if not rows:
        raise ValueError("Empty reference interval")
    series = rows[0]["series"]
    days = [r["observation_date"] for r in rows]
    if len(set(days)) != len(days):
        raise ValueError("Duplicate observations")
    factor = Decimal(1)
    for row in rows:
        if series not in ("SGS11", "SGS12") or row["series"] != series or row["unit"] != "percent_daily":
            raise ValueError("Incompatible reference series")
        factor *= 1 + Decimal(row["value"])/100
    return factor - 1

def audit_annualized(daily, annual):
    """Compare BCB daily percent with official annualized base-252 percent.
    Annual values rounded to two decimals; allow 0.006 percentage point.
    """
    pairs={"SGS11":"SGS1178","SGS12":"SGS4389"}
    if not daily or not annual:
        raise ValueError("Empty cross-check")
    series=daily[0]["series"]
    if series not in pairs:
        raise ValueError("Invalid daily series")
    def index(rows, code):
        result={}
        for r in rows:
            day=r["observation_date"]
            if r["series"]!=code or r["unit"]!=UNITS[code] or day in result:
                raise ValueError("Invalid cross-check identity")
            result[day]=Decimal(r["value"])
        return result
    d=index(daily,series)
    a=index(annual,pairs[series])
    common=sorted(d.keys() & a.keys())
    if set(d)!=set(a):
        raise ValueError("Annualized calendar mismatch")
    errors=[abs(((1+d[k]/100)**252-1)*100-a[k]) for k in common]
    return dict(series=series,annual_series=pairs[series],count=len(common),
                mismatches=sum(e>Decimal("0.006") for e in errors),
                max_error_pp=str(max(errors)))
