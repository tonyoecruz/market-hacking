import unittest
from datetime import date
from modules.cvm_fii_refresh import build_snapshots

AS_OF = date(2026, 12, 9)

def report(version=1, ref="2026-10-01", cnpj="12345678000199"):
    return {"CNPJ_Fundo_Classe":cnpj,"Data_Referencia":ref,"Versao":str(version),
            "Data_Entrega":"2026-11-15","Nome_Fundo_Classe":"Example FII",
            "Codigo_ISIN":"BRTESTCTF000","Segmento_Atuacao":"Logistica"}

def values(version=1, ref="2026-10-01", cnpj="12345678000199", vpa="10"):
    return {"CNPJ_Fundo_Classe":cnpj,"Data_Referencia":ref,"Versao":str(version),
            "Patrimonio_Liquido":"1000","Cotas_Emitidas":"100",
            "Valor_Patrimonial_Cotas":vpa,"Total_Numero_Cotistas":"25",
            "Percentual_Dividend_Yield_Mes":"0.008"}

class MonthlyFiiTests(unittest.TestCase):
    def test_latest_version_and_raw_yield(self):
        rows, counts = build_snapshots([report(),report(2)], [values(),values(2)], AS_OF)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["document_version"],2)
        self.assertEqual(rows[0]["book_value_status"],"VALID")
        self.assertEqual(rows[0]["raw_complement"]["Percentual_Dividend_Yield_Mes"],"0.008")
        self.assertFalse(rows[0]["publication_allowed"])
        self.assertEqual(counts["valid_book_value"],1)

    def test_missing_latest_never_falls_back(self):
        with self.assertRaises(ValueError):
            build_snapshots([report(),report(2)], [values()], AS_OF)

    def test_conflicting_latest_never_falls_back(self):
        with self.assertRaises(ValueError):
            build_snapshots([report(),report(2)], [values(),values(2),values(2,vpa="50")], AS_OF)

    def test_inconsistent_book_value_flagged(self):
        rows, counts = build_snapshots([report()], [values(vpa="20")], AS_OF)
        self.assertEqual(rows[0]["book_value_status"],"REVIEW")
        self.assertEqual(counts["book_value_review"],1)

    def test_future_delivery_rejected(self):
        g = report()
        g["Data_Entrega"]="2027-01-01"
        with self.assertRaises(ValueError):
            build_snapshots([g],[values()],AS_OF)

if __name__ == "__main__":
    unittest.main()
