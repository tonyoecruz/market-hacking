import io
import unittest
import zipfile
from modules.sec_ncen_history import parse

def fixture(flag):
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w") as z:
        z.writestr("SUBMISSION.tsv","ACCESSION_NUMBER\tSUBMISSION_TYPE\tFILING_DATE\tREPORT_ENDING_PERIOD\nA\tN-CEN\t2025-12-01\t2025-09-30\n")
        z.writestr("FUND_REPORTED_INFO.tsv","ACCESSION_NUMBER\tSERIES_ID\tIS_ETF\nA\tS0001\t"+flag+"\n")
    return out.getvalue()

class Ncen(unittest.TestCase):
    def test_flags(self):
        for flag,expected in (("Y",True),("N",False),("",None)):
            self.assertIs(list(parse(fixture(flag)))[0]["is_etf"],expected)
    def test_invalid(self):
        with self.assertRaises(ValueError):
            list(parse(fixture("X")))
