"""Bounded external production monitor. Never prints response body or secrets."""
import json
import time
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.error import HTTPError,URLError

BASE="https://scope3.com.br"
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

def check(path,expected,opener=None):
    if path not in ("/health","/ready"): raise ValueError("unknown probe")
    opener=opener or build_opener(NoRedirect())
    start=time.monotonic()
    try:
        with opener.open(Request(BASE+path,headers={"Accept":"application/json","User-Agent":"SCOPE3-health-monitor/1.0"}),timeout=8) as r:
            if r.status!=200: return False,"HTTP_"+str(r.status)
            body=r.read(4097)
            if len(body)>4096: return False,"OVERSIZE"
            data=json.loads(body)
            if not isinstance(data,dict) or data.get("status")!=expected: return False,"UNEXPECTED_STATUS"
        if time.monotonic()-start>10: return False,"SLOW"
        return True,"OK"
    except HTTPError as e: return False,"HTTP_"+str(e.code)
    except (URLError,TimeoutError,OSError,ValueError,TypeError): return False,"UNAVAILABLE"

def run(require_ready=True,sleep=time.sleep,probe=check):
    for path,expected in [("/health","healthy")]+([("/ready","ready")] if require_ready else []):
        ok,status=probe(path,expected)
        if not ok:
            sleep(15)
            ok,status=probe(path,expected)
        print(path,status)
        if not ok: return 1
    return 0

if __name__=="__main__":
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument("--liveness-only",action="store_true")
    a=p.parse_args()
    raise SystemExit(run(require_ready=not a.liveness_only))
