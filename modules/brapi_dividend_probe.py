"""Read-only public BRAPI demo capability check; no token, no persistence.

The API may report scheduled dates or backfilled monthly dates, and rate
may have an adjusted basis. Never feed these samples into verified DY.
"""
import json
from datetime import datetime,timedelta,timezone
from collections import Counter
import requests

def inspect():
    today=datetime.now(timezone.utc).date()
    reports=[]
    for kind,symbol in (("stocks","PETR4"),("fii","MXRF11")):
        result={"kind":kind,"symbol":symbol,"publication_allowed":False}
        try:
            with requests.get("https://brapi.dev/api/v2/"+kind+"/dividends",
                              params={"symbols":symbol,"startDate":str(today-timedelta(days=366)),
                                      "endDate":str(today)},timeout=(10,25),stream=True) as response:
                result["http_status"]=response.status_code
                response.raise_for_status()
                content=bytearray()
                for chunk in response.iter_content(65536):
                    content.extend(chunk)
                    if len(content)>2*1024*1024: raise ValueError("response too large")
            payload=json.loads(content)
            if kind=="stocks":
                groups=payload["results"]
                events=[e for g in groups if g.get("symbol")==symbol for e in g["data"]["cashDividends"]]
            else:
                events=[e for e in payload["dividends"] if e.get("symbol")==symbol]
            result.update({"events":len(events),"labels":dict(Counter(str(e.get("label")) for e in events)),
                           "with_payment_date":sum(bool(e.get("paymentDate")) for e in events),
                           "with_isin":sum(bool(e.get("isinCode")) for e in events),
                           "with_raw_rate":sum(e.get("rawRate") is not None for e in events),
                           "marked_monthly_backfill":sum("backfill" in str(e.get("remarks","")).lower() for e in events),
                           "status":"SAMPLE_ONLY"})
        except (requests.RequestException,ValueError,KeyError,TypeError) as exc:
            result.update({"status":"UNAVAILABLE","error_type":type(exc).__name__})
        reports.append(result)
    return reports

if __name__=="__main__":
    print("[BRAPI DIVIDEND DEMO]",json.dumps(inspect(),ensure_ascii=False))
