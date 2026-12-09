"""COTAHIST ingestion from files supplied by an authorized data channel.
No public B3 website requests. Unadjusted spot quotes, private staging only.
"""
import hashlib
import io
import json
import re
import zipfile
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

MAX_BYTES = 32 * 1024 * 1024
MAX_UNPACKED = 128 * 1024 * 1024
MAX_SESSIONS = 31
SOURCE = "B3_COTAHIST_AUTHORIZED_FILE"

def day(raw):
    return datetime.strptime(raw, "%Y%m%d").date()

def integer(line, a, b):
    raw = line[a:b]
    if not raw.isascii() or not raw.isdigit():
        raise ValueError("invalid numeric field")
    return int(raw)

def money(line, a, b):
    return Decimal(integer(line,a,b)) / 100

def parse_quote(line):
    ref = day(line[2:10])
    ticker, isin = line[12:24].strip(), line[230:242].strip()
    if not re.fullmatch(r"[A-Z0-9]{4,12}",ticker) or not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]",isin):
        raise ValueError("invalid ticker/ISIN")
    currency=line[52:56].strip()
    if currency not in ("R$","BRL"):
        raise ValueError("unsupported quote currency")
    factor=integer(line,210,217)
    if factor not in (1,1000):
        raise ValueError("unsupported quote factor")
    o,h,l,a,c=[money(line,x,x+13) for x in (56,69,82,95,108)]
    if not (0 < l <= min(o,a,c) <= max(o,a,c) <= h):
        raise ValueError("invalid OHLC")
    trades=integer(line,147,152)
    qty=integer(line,152,170)
    volume=money(line,170,188)
    if min(trades,qty,volume) <= 0:
        raise ValueError("invalid traded volume")
    return {"trading_date":ref.isoformat(),"ticker":ticker,"isin":isin,
            "market_type":"010","bdi_code":line[10:12],
            "issuer_short_name":line[27:39].strip(),"instrument_spec":line[39:49].strip(),
            "currency":"BRL","quote_factor":factor,
            "open_price":str(o/factor),"high_price":str(h/factor),"low_price":str(l/factor),
            "average_price":str(a/factor),"close_price":str(c/factor),
            "trades":trades,"quantity_traded":qty,"financial_volume":str(volume),
            "distribution_number":integer(line,242,245)}

def parse_file(path, expected_sessions):
    """Expected sessions are supplied by the authorized channel, not inferred from weekdays."""
    expected=set(expected_sessions)
    if not expected or len(expected)>MAX_SESSIONS or any(not isinstance(d,date) for d in expected):
        raise ValueError("invalid expected session set")
    path=Path(path)
    if path.stat().st_size>MAX_BYTES:
        raise ValueError("input too large")
    data=path.read_bytes()
    if path.suffix.lower()==".zip":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            files=[i for i in z.infolist() if not i.is_dir()]
            if len(files)!=1 or not files[0].filename.lower().endswith(".txt") or files[0].file_size>MAX_UNPACKED:
                raise ValueError("unexpected ZIP contents")
            raw=z.read(files[0])
    elif path.suffix.lower()==".txt":
        raw=data
    else:
        raise ValueError("unsupported input")
    groups=defaultdict(dict)
    count=0
    header=None
    trailer=None
    for rawline in io.BytesIO(raw):
        line=rawline.rstrip(b"\r\n").decode("latin-1")
        count+=1
        if len(line)!=245 or trailer is not None:
            raise ValueError("invalid record length or trailer order")
        kind=line[:2]
        if count==1:
            if kind!="00" or not line[2:15].startswith("COTAHIST"):
                raise ValueError("missing COTAHIST header")
            header=line
            continue
        if kind=="99":
            trailer=line
            if line[2:31]!=header[2:31] or integer(line,31,42)!=count:
                raise ValueError("trailer mismatch")
            continue
        if kind!="01":
            raise ValueError("unknown record type")
        ref=day(line[2:10])
        if ref not in expected:
            raise ValueError("unexpected trading date")
        if line[24:27]!="010":
            continue
        row=parse_quote(line)
        key=(row["ticker"],row["isin"])
        if key in groups[ref]:
            raise ValueError("duplicate quote identity")
        groups[ref][key]=row
    if trailer is None or set(groups)!=expected:
        raise ValueError("missing trailer or expected session")
    # Canonical digest per session, independent of archive packaging.
    sessions=[]
    for ref, group in sorted(groups.items()):
        rows=[group[k] for k in sorted(group)]
        payload=json.dumps(rows,sort_keys=True,separators=(",",":"),ensure_ascii=True)
        sessions.append({"trading_date":ref.isoformat(),"rows":rows,
                         "row_count":len(rows),"session_sha256":hashlib.sha256(payload.encode()).hexdigest(),
                         "file_sha256":hashlib.sha256(data).hexdigest(),"source":SOURCE})
    return sessions

def persist_sessions(engine,sessions):
    from sqlalchemy import text
    if engine.dialect.name!="postgresql" or not sessions:
        raise ValueError("PostgreSQL and nonempty sessions required")
    if len({s["trading_date"] for s in sessions})!=len(sessions):
        raise ValueError("duplicate session")
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(731029454)"))
        written=0
        for s in sessions:
            rows=s["rows"]
            payload=json.dumps(rows,sort_keys=True,separators=(",",":"),ensure_ascii=True)
            if (s["source"]!=SOURCE or not rows or len(rows)!=s["row_count"] or
                hashlib.sha256(payload.encode()).hexdigest()!=s["session_sha256"] or
                any(r["trading_date"]!=s["trading_date"] for r in rows)):
                raise ValueError("session integrity mismatch")
            old=conn.execute(text("SELECT session_sha256,row_count FROM scope3_market_internal.b3_history_sessions WHERE trading_date=:d"),{"d":s["trading_date"]}).first()
            if old:
                if tuple(old)!=(s["session_sha256"],s["row_count"]):
                    raise ValueError("changed historical session requires review")
                continue
            conn.execute(text("""INSERT INTO scope3_market_internal.b3_history_sessions
               (trading_date,row_count,session_sha256,file_sha256,source)
               VALUES (:trading_date,:row_count,:session_sha256,:file_sha256,:source)"""),s)
            stmt=text("""INSERT INTO scope3_market_internal.b3_history_quotes
                (trading_date,ticker,isin,open_price,high_price,low_price,average_price,close_price,
                 trades,quantity_traded,financial_volume,quote_factor,distribution_number,bdi_code,
                 issuer_short_name,instrument_spec)
                VALUES (:trading_date,:ticker,:isin,:open_price,:high_price,:low_price,:average_price,:close_price,
                 :trades,:quantity_traded,:financial_volume,:quote_factor,:distribution_number,:bdi_code,
                 :issuer_short_name,:instrument_spec)""")
            for start in range(0,len(rows),500):
                conn.execute(stmt,rows[start:start+500])
            written+=len(rows)
    return written

def register_window(engine, sessions):
    """Register an explicitly confirmed 21-session calendar window after all files arrive."""
    from sqlalchemy import text
    dates=sorted(set(sessions))
    if len(dates)!=21 or len(sessions)!=21 or (dates[-1]-dates[0]).days>45:
        raise ValueError("need 21 distinct confirmed exchange sessions")
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(731029454)"))
        found=conn.execute(text("SELECT trading_date FROM scope3_market_internal.b3_history_sessions WHERE trading_date=ANY(:dates)"),{"dates":dates}).scalars().all()
        if set(found)!=set(dates):
            raise ValueError("window contains unavailable session")
        existing=conn.execute(text("SELECT session_dates FROM scope3_market_internal.b3_liquidity_windows WHERE as_of=:d"),{"d":dates[-1]}).scalar()
        if existing is not None and existing!=dates:
            raise ValueError("calendar revision requires review")
        conn.execute(text("INSERT INTO scope3_market_internal.b3_liquidity_windows(as_of,session_dates) VALUES (:d,:dates) ON CONFLICT DO NOTHING"),{"d":dates[-1],"dates":dates})

def import_manifest(engine, manifest_path, as_of=None):
    """Consume a trusted local delivery manifest; does not fetch the public website."""
    from zoneinfo import ZoneInfo
    manifest_path=Path(manifest_path).resolve()
    if manifest_path.stat().st_size>65536:
        raise ValueError("manifest too large")
    manifest=json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("source")!=SOURCE:
        raise ValueError("authorized source required")
    today=as_of or datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    files=manifest["files"]
    if not isinstance(files,list) or not 1<=len(files)<=31:
        raise ValueError("invalid manifest files")
    sessions=[]
    for entry in files:
        name=entry["filename"]
        if not isinstance(name,str) or Path(name).name!=name:
            raise ValueError("invalid filename")
        path=(manifest_path.parent/name).resolve()
        if path.parent!=manifest_path.parent or path.stat().st_size>MAX_BYTES:
            raise ValueError("invalid delivery path or size")
        dates=[date.fromisoformat(d) for d in entry["sessions"]]
        if len(dates)!=len(set(dates)) or any(d>=today for d in dates):
            raise ValueError("only completed prior-day sessions accepted")
        parsed=parse_file(path,dates)
        if any(s["file_sha256"]!=entry["sha256"] for s in parsed):
            raise ValueError("file checksum mismatch")
        sessions.extend(parsed)
        if len(sessions)>MAX_SESSIONS:
            raise ValueError("batch exceeds session limit")
    if len({s["trading_date"] for s in sessions})!=len(sessions):
        raise ValueError("overlapping manifest sessions")
    window=manifest.get("liquidity_window")
    if window is not None:
        dates=[date.fromisoformat(d) for d in window]
        if len(dates)!=21 or len(set(dates))!=21 or any(d>=today for d in dates):
            raise ValueError("invalid confirmed liquidity calendar")
    written=persist_sessions(engine,sessions)
    if window is not None:
        register_window(engine,dates)
    return {"sessions":len(sessions),"quotes_written":written,
            "latest_reference":max(s["trading_date"] for s in sessions),
            "window_registered":window is not None,"publication_allowed":False}

def refresh_if_configured(db, enabled=False, manifest_path=None):
    if not enabled:
        return "SKIPPED: B3 authorized file intake disabled"
    if not manifest_path:
        raise ValueError("authorized delivery manifest not configured")
    result=import_manifest(db.engine,manifest_path)
    return "SUCCESS: "+json.dumps(result,sort_keys=True)
