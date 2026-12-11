import unittest
from datetime import date
from decimal import Decimal as D
from modules.cvm_stock_refresh import build_snapshots, merge_documents
from modules.cvm_fundamentals import monetary_value

CNPJ = "12345678000199"
REF = date(2026,9,30)
BASE = date(2025,12,31)
AS_OF = date(2026,12,9)

def doc(source, reference, version=1, bank=False):
    rows = {}
    def put(st, code, label, value, start=None, end=reference, order="ULTIMO"):
        rows[(st,code,start,end,order)] = (label,D(str(value)))
    put("BPA","1","ATIVO TOTAL",1000000)
    if bank:
        put("BPP","2.01","PASSIVOS FINANCEIROS",600000)
        put("BPP","2.02","PATRIMONIO LIQUIDO CONSOLIDADO",400000)
        put("BPP","2.02.09","PARTICIPACAO DOS NAO CONTROLADORES",20000)
    else:
        put("BPA","1.01","ATIVO CIRCULANTE",400000)
        put("BPP","2.01","PASSIVO CIRCULANTE",200000)
        put("BPP","2.02","PASSIVO NAO CIRCULANTE",400000)
        put("BPP","2.03","PATRIMONIO LIQUIDO CONSOLIDADO",400000)
        put("BPP","2.03.09","PARTICIPACAO DOS NAO CONTROLADORES",20000)
    def income(start,end,order,revenue,profit,ebit):
        put("DRE","3.01","RECEITA DE VENDA DE BENS E/OU SERVICOS",revenue,start,end,order)
        put("DRE","3.05","RESULTADO ANTES DO RESULTADO FINANCEIRO E DOS TRIBUTOS",ebit,start,end,order)
        put("DRE","3.11","LUCRO/PREJUIZO CONSOLIDADO DO PERIODO",profit+10000,start,end,order)
        put("DRE","3.11.01","ATRIBUIDO A SOCIOS DA EMPRESA CONTROLADORA",profit,start,end,order)
        put("DRE","3.11.02","ATRIBUIDO A SOCIOS NAO CONTROLADORES",10000,start,end,order)
    if source == "dfp":
        income(date(reference.year,1,1),reference,"ULTIMO",800000,100000,150000)
    else:
        income(date(reference.year,1,1),reference,"ULTIMO",700000,90000,120000)
        income(date(reference.year-1,1,1),reference.replace(year=reference.year-1),"PENULTIMO",600000,70000,100000)
    return {"name":"Example company","rows":rows,"conflicts":set(),"source":source,"version":version}

class StockRefreshTests(unittest.TestCase):
    def test_ttm_and_provenance(self):
        rows = build_snapshots({(CNPJ,BASE):doc("dfp",BASE,2)}, {(CNPJ,REF):doc("itr",REF,3)}, AS_OF)
        row = rows[0]
        f = row["payload"]["fundamentals"]
        self.assertEqual(f["parent_net_income_ttm"],"120000")
        self.assertEqual(f["revenue_ttm"],"900000")
        self.assertEqual(f["ebit_reported_ttm"],"170000")
        self.assertEqual(f["balance_status"],"VALID")
        self.assertEqual(f["net_income_status"],"VALID")
        self.assertEqual(row["annual_base_version"],2)
        self.assertEqual(row["document_version"],3)
        self.assertFalse(row["publication_allowed"])
        self.assertEqual(row["payload"]["indicators"]["liq_corrente"],"2")

    def test_missing_annual_no_ttm(self):
        row = build_snapshots({}, {(CNPJ,REF):doc("itr",REF)}, AS_OF)[0]
        self.assertIsNone(row["payload"]["fundamentals"]["parent_net_income_ttm"])
        self.assertEqual(row["annual_base_version"],0)

    def test_prior_year_annual_used_when_latest(self):
        row = build_snapshots({(CNPJ,BASE):doc("dfp",BASE)}, {}, AS_OF)[0]
        self.assertEqual(row["source"],"CVM_DFP")
        self.assertEqual(row["payload"]["fundamentals"]["parent_net_income_ttm"],"100000")

    def test_bank_operating_ratios_withheld(self):
        row = build_snapshots({(CNPJ,BASE):doc("dfp",BASE,bank=True)}, {(CNPJ,REF):doc("itr",REF,bank=True)}, AS_OF)[0]
        self.assertEqual(row["payload"]["fundamentals"]["accounting_layout"],"FINANCIAL")
        self.assertIsNone(row["payload"]["indicators"]["margem_ebit"])
        self.assertIsNone(row["payload"]["indicators"]["liq_corrente"])

    def test_future_excluded_and_latest_revision(self):
        target = {(CNPJ,REF):doc("itr",REF)}
        merge_documents(target,{(CNPJ,REF):doc("itr",REF,2)})
        merge_documents(target,{(CNPJ,REF):doc("itr",REF)})
        self.assertEqual(target[(CNPJ,REF)]["version"],2)
        future = date(2027,3,31)
        target[(CNPJ,future)] = doc("itr",future)
        row = build_snapshots({},target,AS_OF)[0]
        self.assertEqual(row["reference_date"],REF.isoformat())

    def test_conflicting_same_revision(self):
        target = {(CNPJ,REF):doc("itr",REF)}
        changed = dict(doc("itr",REF),name="conflict")
        with self.assertRaises(ValueError):
            merge_documents(target,{(CNPJ,REF):changed})

    def test_monetary_scales(self):
        self.assertEqual(monetary_value({"MOEDA":"REAL","ESCALA_MOEDA":"MIL","VL_CONTA":"1.25"}),D("1250"))
        self.assertIsNone(monetary_value({"MOEDA":"USD","ESCALA_MOEDA":"MIL","VL_CONTA":"1"}))
        self.assertIsNone(monetary_value({"MOEDA":"REAL","ESCALA_MOEDA":"UNKNOWN","VL_CONTA":"1"}))

class StockSchedulerTests(unittest.TestCase):
    def fake_db(self):
        from unittest.mock import MagicMock
        db = MagicMock()
        db.engine.dialect.name = "postgresql"
        settings = {}
        db.get_setting.side_effect = settings.get
        db.set_setting.side_effect = lambda k,v,*args: settings.__setitem__(k,v)
        return db,settings

    def test_disabled_no_database_access(self):
        from modules.cvm_stock_refresh import refresh_if_due
        db,_ = self.fake_db()
        self.assertTrue(refresh_if_due(db,False).startswith("SKIPPED"))
        db.get_setting.assert_not_called()

    def test_weekly_success_and_daily_retry(self):
        from unittest.mock import patch
        from datetime import datetime, timezone
        from modules.cvm_stock_refresh import refresh_if_due
        db,settings=self.fake_db()
        now=datetime(2026,12,9,tzinfo=timezone.utc)
        tomorrow=datetime(2026,12,10,tzinfo=timezone.utc)
        with patch("modules.cvm_stock_refresh.collect",side_effect=RuntimeError("offline")) as fetch:
            with self.assertRaises(RuntimeError):
                refresh_if_due(db,True,now)
            self.assertTrue(refresh_if_due(db,True,now).startswith("SKIPPED"))
            self.assertEqual(fetch.call_count,1)
            self.assertNotIn("cvm_stock_internal_last_success_utc",settings)
        with patch("modules.cvm_stock_refresh.collect",return_value=([{}],{"balance_quality":{},"income_quality":{}})) as fetch, patch("modules.cvm_stock_refresh.persist_snapshots",return_value=1):
            self.assertTrue(refresh_if_due(db,True,tomorrow).startswith("SUCCESS"))
            self.assertEqual(settings["cvm_stock_internal_last_success_utc"],"2026-12-10")
            self.assertTrue(refresh_if_due(db,True,datetime(2026,12,16,tzinfo=timezone.utc)).startswith("SKIPPED"))
            self.assertTrue(refresh_if_due(db,True,datetime(2026,12,17,tzinfo=timezone.utc)).startswith("SUCCESS"))
            self.assertEqual(fetch.call_count,2)

if __name__ == "__main__":
    unittest.main()
