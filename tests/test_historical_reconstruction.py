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
class BackfillQuarterTests(unittest.TestCase):
    def test_all_quarters_exactly_once_and_annual_ttm_base(self):
        from scripts.reconstruct_stock_history import quarter_cutoffs, quarter_sources
        cutoffs=[]
        for year in (2023,2024,2025):
            for q in range(2 if year==2023 else 1,5):
                quarter=f"{year}-Q{q}"
                cutoffs.extend(quarter_cutoffs(quarter))
                self.assertIn(("dfp",year-2),quarter_sources(quarter))
                self.assertIn(("itr",year-1),quarter_sources(quarter))
        self.assertEqual(len(cutoffs),31)
        self.assertEqual(len(set(cutoffs)),31)
        self.assertEqual(cutoffs[0],date(2023,4,27))
        self.assertEqual(cutoffs[-1],date(2025,10,30))
        for invalid in ("2023-Q1","2026-Q1","2025-Q5","all"):
            with self.assertRaises(ValueError):quarter_cutoffs(invalid)

    def test_metadata_receipt_and_document_id_required(self):
        from scripts.reconstruct_stock_history import filing_metadata
        b=io.BytesIO()
        with zipfile.ZipFile(b,"w") as z:
            z.writestr("dfp.csv","CNPJ_CIA;DT_REFER;DT_RECEB;VERSAO;ID_DOC\n12345678000199;2022-12-31;2023-04-10;1;id1\n12345678000199;2022-12-31;2023-05-15;2;id2\n12345678000199;2022-12-31;2023-03-01;3;\n")
        with zipfile.ZipFile(b) as z:
            actual=filing_metadata(z,"dfp.csv")
        self.assertEqual(len(actual),2)
        self.assertEqual(set().union(*actual.values()),{(date(2023,4,10),"id1"),(date(2023,5,15),"id2")})

    def test_dry_run_never_persists(self):
        from unittest.mock import patch
        from scripts.reconstruct_stock_history import backfill_cli
        with patch("scripts.reconstruct_stock_history.prepare_quarter",return_value=([],{"row_sha256":"a"*64})), patch("scripts.reconstruct_stock_history.apply_quarter") as apply:
            self.assertEqual(backfill_cli(["--quarter","2023-Q2"]),0)
            apply.assert_not_called()

    def test_apply_requires_approved_exact_digest(self):
        from unittest.mock import patch
        from scripts.reconstruct_stock_history import apply_quarter,backfill_cli
        with patch("scripts.reconstruct_stock_history.prepare_quarter") as prepare:
            with self.assertRaises(SystemExit):
                backfill_cli(["--quarter","2023-Q2","--mode","apply"])
            prepare.assert_not_called()
        with self.assertRaisesRegex(ValueError,"Dry-run digest mismatch"):
            apply_quarter([],{"row_sha256":"a"*64},"b"*64)

if __name__=="__main__":unittest.main()
