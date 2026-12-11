import os
import tempfile
import unittest
import zipfile
from datetime import date,timedelta
from decimal import Decimal
from pathlib import Path
from sqlalchemy import create_engine,text
from modules.b3_market_data import parse_file,persist_sessions,register_window

def dates21():
    start=date(2026,11,3)
    return [start+timedelta(days=i) for i in range(32) if (start+timedelta(days=i)).weekday()<5][:21]

def detail(d,ticker="TEST3",isin="BRTESTACNOR1",factor=1,volume=10000000,market="010"):
    line=list(" "*245)
    def put(a,b,v):
        v=str(v)
        assert len(v)<=b-a
        line[a:b]=v.ljust(b-a)
    def num(a,b,v):
        put(a,b,str(v).zfill(b-a))
    put(0,2,"01");put(2,10,d.strftime("%Y%m%d"));put(10,12,"02")
    put(12,24,ticker);put(24,27,market);put(27,39,"TEST")
    put(39,49,"ON");put(52,56,"R$")
    for a,v in zip((56,69,82,95,108),(1000,1200,900,1050,1100)):
        num(a,a+13,v*factor)
    num(147,152,100);num(152,170,1000);num(170,188,volume)
    num(210,217,factor);put(230,242,isin);num(242,245,1)
    return "".join(line)

def archive(rows):
    header="00"+"COTAHIST.2026"+"BOVESPA "+"20261209"
    return ("\r\n".join([header.ljust(245),*rows,("99"+header[2:]+str(len(rows)+2).zfill(11)).ljust(245)])+"\r\n").encode("latin-1")

class ParserTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/"quotes.zip"
        self.d=date(2026,12,8)
    def load(self,rows,days=None):
        with zipfile.ZipFile(self.path,"w") as z:
            z.writestr("COTAHIST.TXT",archive(rows))
        return parse_file(self.path,days or [self.d])
    def test_factor_and_volume(self):
        s=self.load([detail(self.d,factor=1000)])[0]
        self.assertEqual(Decimal(s["rows"][0]["close_price"]),Decimal(11))
        self.assertEqual(Decimal(s["rows"][0]["financial_volume"]),Decimal(100000))
    def test_spot_market_only(self):
        s=self.load([detail(self.d),detail(self.d,market="020")])
        self.assertEqual(s[0]["row_count"],1)
    def test_duplicates_rejected(self):
        with self.assertRaises(ValueError): self.load([detail(self.d)]*2)
    def test_missing_session_rejected(self):
        with self.assertRaises(ValueError): self.load([detail(self.d)],[self.d,self.d-timedelta(days=1)])
    def test_corrupt_trailer_rejected(self):
        p=Path(self.temp.name)/"bad.txt"
        p.write_bytes(archive([detail(self.d)]).split(b"99COTAHIST")[0])
        with self.assertRaises(ValueError): parse_file(p,[self.d])
    def test_invalid_ohlc_rejected(self):
        r=detail(self.d)
        with self.assertRaises(ValueError): self.load([r[:82]+"0000000009999"+r[95:]])
    def test_unexpected_date_rejected(self):
        with self.assertRaises(ValueError): self.load([detail(self.d-timedelta(days=1))])
    def test_canonical_digest_zip_txt(self):
        rows=[detail(self.d)]
        s=self.load(rows)[0]
        p=Path(self.temp.name)/"same.txt";p.write_bytes(archive(rows))
        t=parse_file(p,[self.d])[0]
        self.assertEqual(s["session_sha256"],t["session_sha256"])
        self.assertNotEqual(s["file_sha256"],t["file_sha256"])

class ManifestTests(unittest.TestCase):
    def test_disabled_no_database_access(self):
        from unittest.mock import MagicMock
        from modules.b3_market_data import refresh_if_configured
        db=MagicMock()
        self.assertTrue(refresh_if_configured(db,False).startswith("SKIPPED"))
        self.assertEqual(db.mock_calls,[])
    def test_manifest_integrity_and_future(self):
        import hashlib,json
        from unittest.mock import patch
        from modules.b3_market_data import import_manifest,SOURCE
        d=date(2026,12,8)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p=root/"history.txt";p.write_bytes(archive([detail(d)]))
            m=root/"manifest.json"
            manifest={"source":SOURCE,"files":[{"filename":p.name,"sha256":hashlib.sha256(p.read_bytes()).hexdigest(),"sessions":[d.isoformat()]}]}
            m.write_text(json.dumps(manifest))
            with patch("modules.b3_market_data.persist_sessions",return_value=1) as save:
                result=import_manifest(None,m,date(2026,12,9))
                self.assertEqual(result["quotes_written"],1)
                with self.assertRaises(ValueError): import_manifest(None,m,d)
                manifest["files"][0]["sha256"]="0"*64
                m.write_text(json.dumps(manifest))
                with self.assertRaises(ValueError): import_manifest(None,m,date(2026,12,9))
                self.assertEqual(save.call_count,1)

class PersistenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine=create_engine(os.environ["SCOPE3_TEST_POSTGRES_URL"])
        if cls.engine.url.host not in ("localhost","127.0.0.1") or cls.engine.url.database!="scope3_test":
            raise RuntimeError("disposable database only")
        with cls.engine.begin() as c:
            c.execute(text("CREATE SCHEMA IF NOT EXISTS scope3_market_internal"))
            for role in ("anon","authenticated","service_role"):
                c.execute(text("DO $$ BEGIN CREATE ROLE "+role+"; EXCEPTION WHEN duplicate_object THEN NULL; END $$"))
            c.execute(text(Path("database/sql/b3_market_data.sql").read_text()))
    @classmethod
    def tearDownClass(cls): cls.engine.dispose()
    def test_full_history_liquidity_security_and_idempotency(self):
        ds=dates21()
        rows=[detail(d,volume=(i+1)*10000) for i,d in enumerate(ds)]
        rows += [detail(d,"SHORT4","BRSHORTACPR1") for i,d in enumerate(ds) if i!=5]
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"history.txt";p.write_bytes(archive(rows))
            sessions=parse_file(p,ds)
            self.assertEqual(persist_sessions(self.engine,sessions),41)
            self.assertEqual(persist_sessions(self.engine,sessions),0)
            register_window(self.engine,ds)
            register_window(self.engine,ds)
            p.write_bytes(archive([detail(ds[0],volume=999999)]))
            with self.assertRaises(ValueError): persist_sessions(self.engine,parse_file(p,[ds[0]]))
        with self.engine.connect() as c:
            got=c.execute(text("SELECT ticker,observed_sessions,average_daily_volume_brl,liquidity_status,publication_allowed FROM scope3_market_internal.b3_liquidity_21 ORDER BY ticker")).all()
            self.assertEqual(tuple(got[0]),("SHORT4",20,None,"INSUFFICIENT_HISTORY",False))
            self.assertEqual(tuple(got[1]),("TEST3",21,Decimal(1100),"COMPLETE",False))
            self.assertEqual(c.execute(text("SELECT count(*) FROM scope3_market_internal.b3_latest_prices")).scalar(),2)
            for role in ("anon","authenticated","service_role"):
                for table in ("b3_history_sessions","b3_history_quotes","b3_liquidity_windows","b3_liquidity_21","b3_latest_prices"):
                    self.assertFalse(c.execute(text("SELECT has_table_privilege(:r,:t,'SELECT')"),{"r":role,"t":"scope3_market_internal."+table}).scalar())
            self.assertEqual(c.execute(text("SELECT count(*) FROM pg_class WHERE relnamespace='scope3_market_internal'::regnamespace AND relname IN ('b3_history_sessions','b3_history_quotes','b3_liquidity_windows') AND relrowsecurity")).scalar(),3)
        with self.assertRaises(ValueError): register_window(self.engine,ds[:-1])

if __name__=="__main__": unittest.main()
