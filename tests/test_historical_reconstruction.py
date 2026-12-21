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
    def test_dynamic_dates_and_exact_cutoff(self):
        from datetime import datetime,timezone
        from scripts.reconstruct_stock_history import closed_months,resolve_calendar,period_sources,requested_periods
        today=date(2031,4,3)
        self.assertEqual(closed_months("2031-Q1",today),[date(2031,1,1),date(2031,2,1),date(2031,3,1)])
        self.assertEqual(closed_months("2031-03",today),[date(2031,3,1)])
        self.assertEqual(requested_periods("2030-11","2031-03",today),["2030-11","2030-12","2031-01","2031-02","2031-03"])
        self.assertIn(("dfp",2029),period_sources(2031))
        evidence=[dict(ranking_date=date(2031,3,31),source_digest="a"*64,fetched_at=datetime(2031,4,2,tzinfo=timezone.utc))]
        self.assertEqual(resolve_calendar("2031-03",evidence,today),{date(2031,3,30):"a"*64})
        for invalid in ("2031-Q2","2031-04","2025-Q5","all"):
            with self.assertRaises(ValueError):closed_months(invalid,today)
        for wrong in ([],evidence*2,[{**evidence[0],"fetched_at":datetime(2031,3,30,tzinfo=timezone.utc)}]):
            with self.assertRaises(ValueError):resolve_calendar("2031-03",wrong,today)

    def test_quarter_recovery_and_idempotence(self):
        from scripts.reconstruct_stock_history import choose_cutoffs
        oct,nov,dec=date(2025,10,30),date(2025,11,27),date(2025,12,29)
        dates={oct:"a"*64,nov:"a"*64,dec:"a"*64}
        old=[dict(batch_id="cvm_stock_backfill_2025-q4_v1",cutoff=oct)]
        batch,missing=choose_cutoffs("2025-Q4",dates,old)
        self.assertEqual(set(missing),{nov,dec})
        self.assertTrue(batch.endswith("_v2"))
        own=old+[dict(batch_id=batch,cutoff=d) for d in (nov,dec)]
        self.assertEqual(choose_cutoffs("2025-Q4",dates,own),(batch,missing))
        self.assertEqual(choose_cutoffs("2025-11",{nov:"a"*64},own)[1],{})

    def test_snapshot_selection_precedes_valid_filter(self):
        from pathlib import Path
        import sqlite3
        for file in ("quant_stocks_ranks.sql","ai_v3_hybrid.sql","stock_research_comparison.sql"):
            sql=(Path("database/sql")/file).read_text()
            prefix="st_" if file=="ai_v3_hybrid.sql" else ""
            snapshots=sql.split(prefix+"stock_snapshot_dates AS MATERIALIZED (",1)[1].split("), "+prefix+"official_reports",1)[0]
            self.assertIn("cutoff<m.d",snapshots)
            self.assertIn("cutoff>=date_trunc('month',m.d)::date",snapshots)
            self.assertIn("ORDER BY cutoff DESC,aligned DESC,batch_id",snapshots)
            self.assertNotIn("accounting_status",snapshots)
            current=sql.split(prefix+"official_reports AS MATERIALIZED (",1)[1].split("), "+prefix+"historical_snapshots",1)[0]
            self.assertIn("s.batch_id=sd.batch_id AND s.cutoff=sd.cutoff",current)
            self.assertIn("s.payload->>'accounting_status' = 'VALID'",current)
            self.assertIn("JOIN "+prefix+"official_reports latest ON latest.d=c.d AND latest.entity=c.cnpj",sql)
        # Simulate one month: aligned REVIEW wins selection over legacy VALID;
        # filtering afterwards must not resurrect the day-13 row.
        db=sqlite3.connect(":memory:")
        db.execute("CREATE TABLE snapshots(batch_id,cutoff,aligned,accounting_status)")
        db.executemany("INSERT INTO snapshots VALUES (?,?,?,?)",[
            ("legacy","2026-11-13",0,"VALID"),("aligned","2026-11-29",1,"REVIEW"),
            ("future","2026-11-30",1,"VALID"),("older","2026-10-30",1,"VALID")])
        query="""SELECT * FROM (SELECT * FROM snapshots WHERE cutoff<'2026-11-30' AND cutoff>='2026-11-01'
                 ORDER BY cutoff DESC,aligned DESC,batch_id LIMIT 1) WHERE accounting_status='VALID'"""
        self.assertEqual(db.execute(query).fetchall(),[])
        db.execute("DELETE FROM snapshots WHERE batch_id='aligned'")
        self.assertEqual(db.execute(query).fetchone()[0],"legacy")
        db.close()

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
        with patch("scripts.reconstruct_stock_history.read_calendar",return_value=([],[],100)), patch("scripts.reconstruct_stock_history.prepare_period",return_value=([{}],{"row_sha256":"a"*64,"estimated_growth_bytes":100,"batch_id":"test"})), patch("scripts.reconstruct_stock_history.apply_quarter") as apply:
            self.assertEqual(backfill_cli(["--quarter","2023-Q2"]),0)
            apply.assert_not_called()

    def test_apply_requires_approved_exact_digest(self):
        from unittest.mock import patch
        from scripts.reconstruct_stock_history import apply_quarter,backfill_cli
        with patch("scripts.reconstruct_stock_history.prepare_period") as prepare:
            with self.assertRaises(SystemExit):
                backfill_cli(["--quarter","2023-Q2","--mode","apply"])
            prepare.assert_not_called()
        with self.assertRaisesRegex(ValueError,"Dry-run digest mismatch"):
            apply_quarter([],{"row_sha256":"a"*64},"b"*64)

if __name__=="__main__":unittest.main()
