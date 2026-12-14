import unittest
import io,zipfile
from datetime import date
from scripts.reconstruct_fii_history import parse_archive,audit
from scripts.reconstruct_stock_history import as_of_documents,available_records

class ReconstructionTests(unittest.TestCase):
    def test_exact_fii_version_and_future(self):
        b=io.BytesIO()
        with zipfile.ZipFile(b,"w") as z:
            z.writestr("inf_mensal_fii_geral_2025.csv","CNPJ_Fundo_Classe;Data_Referencia;Versao;Data_Entrega;Codigo_ISIN;Segmento_Atuacao\n12345678000199;2025-10-31;1;2025-11-10;BRTESTCTF001;Papel\n12345678000199;2025-10-31;2;2026-01-03;BRTESTCTF001;Papel\n")
            z.writestr("inf_mensal_fii_complemento_2025.csv","CNPJ_Fundo_Classe;Data_Referencia;Versao;Patrimonio_Liquido;Valor_Patrimonial_Cotas;Cotas_Emitidas\n12345678000199;2025-10-31;1;1000;10;100\n")
        f,stats=parse_archive(b.getvalue(),2025)
        self.assertEqual(stats["exact_join"],1)
        self.assertEqual(stats["missing_or_conflicting_complement"],1)
        a=audit(f,[date(2025,12,13),date(2026,1,13)])
        self.assertEqual([r["positive_nav_quota_units"] for r in a],[1,0])
    def test_stock_exact_revision_and_missing_body(self):
        r=date(2025,9,30);a=date(2025,11,10);b=date(2026,1,1)
        m={("A",r,1):{(a,"doc1")},("A",r,2):{(b,"doc2")}}
        docs={("A",r,1):{"rows":{"synthetic":1},"version":1}}
        x,n=as_of_documents(m,docs,date(2025,12,13))
        self.assertEqual(n,0);self.assertEqual(x[("A",r)]["version"],1)
        x,n=as_of_documents(m,docs,date(2026,1,13))
        self.assertEqual(n,1);self.assertTrue(x[("A",r)]["blocked"])
        records,blocked=available_records({},x)
        self.assertEqual(records,{});self.assertEqual(blocked,1)
if __name__=="__main__":unittest.main()
