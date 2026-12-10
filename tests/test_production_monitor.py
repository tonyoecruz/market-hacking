import unittest
from unittest.mock import MagicMock,Mock
from scripts.production_monitor import check,run
class MonitorTests(unittest.TestCase):
    def test_valid_and_invalid_body(self):
        opener=MagicMock()
        r=opener.open.return_value.__enter__.return_value
        r.status=200
        r.read.return_value=b'{"status":"ready"}'
        self.assertEqual(check("/ready","ready",opener),(True,"OK"))
        r.read.return_value=b'{"status":"healthy"}'
        self.assertEqual(check("/ready","ready",opener),(False,"UNEXPECTED_STATUS"))
        r.status=503
        self.assertEqual(check("/ready","ready",opener),(False,"HTTP_503"))
    def test_retry_and_failure(self):
        sleep=Mock()
        probe=Mock(side_effect=[(False,"UNAVAILABLE"),(True,"OK"),(True,"OK")])
        self.assertEqual(run(sleep=sleep,probe=probe),0)
        sleep.assert_called_once_with(15)
        probe=Mock(return_value=(False,"HTTP_503"))
        self.assertEqual(run(sleep=Mock(),probe=probe),1)
        self.assertEqual(probe.call_count,2)
    def test_liveness_only(self):
        probe=Mock(return_value=(True,"OK"))
        self.assertEqual(run(require_ready=False,probe=probe),0)
        probe.assert_called_once_with("/health","healthy")
if __name__=="__main__": unittest.main()
