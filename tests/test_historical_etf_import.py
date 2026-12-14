import unittest,io,zipfile,os
from pathlib import Path
from sqlalchemy import create_engine,text
from modules.historical_etf_import import parse_month,persist_etf,BATCH

def fixture(conflict=False):
    b=io.BytesIO()
    with zipfile.ZipFile(b,"w") as z:
        csv="TP_FUNDO_CLASSE;CNPJ_FUNDO_CLASSE;DT_COMPTC;PLANO_CONTA_BALCTE;CD_CONTA_BALCTE;VL_SALDO_BALCTE\nCLASSES FIIM;12345678000199;2025-12-31;A;100;123.45\nCLASSE FIF/FAPI;12345678000198;2025-12-31;A;100;50\n"
        if conflict:csv+="CLASSES FIIM;12345678000199;2025-12-31;A;100;1\n"
        z.writestr("balancete_fie_202512.csv",csv)
    return b.getvalue()

class ETFHistoryTests(unittest.TestCase):
    def test_preserve_source_and_no_fake_delivery(self):
        rows,n=parse_month(fixture(),"202512")
        self.assertEqual((len(rows),n),(1,0))
        self.assertEqual(rows[0]["payload"]["accounts"]["A|100"],"123.45")
        self.assertNotIn("delivery_date",rows[0])
        self.assertFalse(rows[0]["payload"]["publication_allowed"])
        self.assertEqual(parse_month(fixture(True),"202512"),([],1))
    @unittest.skipUnless(os.getenv("SCOPE3_TEST_POSTGRES_URL"),"disposable postgres required")
    def test_persistence(self):
        engine=create_engine(os.environ["SCOPE3_TEST_POSTGRES_URL"])
        with engine.begin() as c:
            c.execute(text(Path("database/sql/history_etf_observations_candidate.sql").read_text()))
        rows,_=parse_month(fixture(),"202512")
        self.assertEqual(persist_etf(engine,rows),"SUCCESS")
        self.assertEqual(persist_etf(engine,rows),"EXISTS")
        with engine.connect() as c:
            self.assertEqual(c.execute(text("SELECT count(*) FROM scope3_market_internal.history_etf_observations")).scalar(),1)
            for role in ("anon","authenticated","service_role"):
                self.assertFalse(c.execute(text("SELECT has_table_privilege(:r,'scope3_market_internal.history_etf_observations','SELECT,INSERT,UPDATE,DELETE')"),{"r":role}).scalar())
            self.assertTrue(c.execute(text("SELECT relrowsecurity FROM pg_class WHERE oid='scope3_market_internal.history_etf_observations'::regclass")).scalar())
        engine.dispose()
if __name__=="__main__":unittest.main()
