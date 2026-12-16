import unittest
from modules.sec_class_snapshot import parse_snapshot
class SnapshotTests(unittest.TestCase):
    def test_official_headers(self):
        rows=list(parse_snapshot(b"Series ID,Class ID,Class Ticker\nS000000001,C000000002,TEST\n",2025))
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["ticker"],"TEST")
        self.assertEqual(rows[0]["observed_on"],"2025-06-02")
        self.assertFalse(rows[0]["etf_verified"])
    def test_conflict(self):
        self.assertEqual(list(parse_snapshot(b"Series ID,Class ID,Class Ticker\nS1,C2,AAA\nS1,C2,BBB\n",2024)),[])
    def test_missing_ticker(self):
        self.assertEqual(list(parse_snapshot(b"Series ID,Class ID,Class Ticker\nS1,C2,\n",2025)),[])
    def test_unreviewed_year(self):
        with self.assertRaises(ValueError):list(parse_snapshot(b"",2022))
