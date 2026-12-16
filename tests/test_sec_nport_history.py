import io
import unittest
import zipfile
from modules.sec_nport_history import parse

def archive(returns="1.2\t-2\t3", cls="C123", filing="2025-05-30"):
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w") as z:
        z.writestr("SUBMISSION.tsv","ACCESSION_NUMBER\tFILING_DATE\tREPORT_DATE\nA\t"+filing+"\t2025-03-31\n")
        z.writestr("FUND_REPORTED_INFO.tsv","ACCESSION_NUMBER\tSERIES_ID\nA\tS123\n")
        z.writestr("MONTHLY_TOTAL_RETURN.tsv","ACCESSION_NUMBER\tMONTHLY_TOTAL_RETURN_ID\tCLASS_ID\tMONTHLY_TOTAL_RETURN1\tMONTHLY_TOTAL_RETURN2\tMONTHLY_TOTAL_RETURN3\nA\t1\t"+cls+"\t"+returns+"\n")
    return buf.getvalue()

class NportTests(unittest.TestCase):
    def test_identity_and_returns(self):
        row,=parse(archive())
        self.assertEqual(row["series_id"],"S123")
        self.assertEqual(row["class_id"],"C123")
        self.assertEqual(row["returns_percent"],["1.2","-2","3"])
        self.assertFalse(row["publication_allowed"])
        self.assertEqual(len(row["source_digest"]),64)
    def test_null_class(self):
        row,=parse(archive(cls=""))
        self.assertIsNone(row["class_id"])
        self.assertEqual(row["return_id"],"1")
    def test_invalid_identity(self):
        diagnostics={}
        self.assertEqual(list(parse(archive(cls="SPY"),diagnostics)),[])
        self.assertEqual(diagnostics,{"invalid_class_returns":1})
    def test_future_report(self):
        with self.assertRaises(ValueError): list(parse(archive(filing="2025-01-01")))
    def test_invalid_return(self):
        with self.assertRaises(ValueError): list(parse(archive(returns="-101\t0\t0")))
    def test_missing_return(self):
        row,=parse(archive(returns="\t0\t0"))
        self.assertIsNone(row["returns_percent"][0])
