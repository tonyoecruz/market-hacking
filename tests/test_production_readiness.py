import os
import unittest
from unittest.mock import patch,MagicMock
from modules.production_controls import StartupState,collectors_enabled,legacy_allowed

class ControlTests(unittest.TestCase):
    def test_default_off(self):
        with patch.dict(os.environ,{},clear=True):
            self.assertFalse(collectors_enabled())
            self.assertFalse(legacy_allowed("fiis"))
    def test_kill_switch_overrides(self):
        with patch.dict(os.environ,{"SCOPE3_COLLECTORS_ENABLED":"true","AUTO_UPDATE_ENABLED":"false","SCOPE3_LEGACY_COLLECTORS":"fiis"},clear=True):
            self.assertFalse(collectors_enabled())
            self.assertFalse(legacy_allowed("fiis"))
    def test_explicit_legacy(self):
        with patch.dict(os.environ,{"SCOPE3_COLLECTORS_ENABLED":"true","SCOPE3_LEGACY_COLLECTORS":"fiis"},clear=True):
            self.assertTrue(collectors_enabled())
            self.assertTrue(legacy_allowed("fiis"))
            self.assertFalse(legacy_allowed("stocks_br"))
        with patch.dict(os.environ,{"SCOPE3_COLLECTORS_ENABLED":"true","SCOPE3_LEGACY_COLLECTORS":"fiis,unknown"},clear=True):
            self.assertFalse(legacy_allowed("fiis"))
    def test_readiness_state(self):
        s=StartupState()
        self.assertFalse(s.ready())
        s.set_ready(True)
        self.assertTrue(s.ready())
        s.set_ready(False)
        self.assertFalse(s.ready())

class AppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from main import app
        from fastapi.testclient import TestClient
        cls.client=TestClient(app,base_url="https://scope3.com.br")
    def test_readiness_and_liveness(self):
        from main import startup_state
        try:
            startup_state.set_ready(False)
            self.assertEqual(self.client.get("/health").status_code,200)
            self.assertEqual(self.client.get("/ready").status_code,503)
            startup_state.set_ready(True)
            self.assertEqual(self.client.get("/ready").status_code,200)
        finally: startup_state.set_ready(False)
    def test_public_scan_retired(self):
        with patch("scheduler.data_updater.update_fiis") as updater:
            self.assertEqual(self.client.post("/fiis/api/scan").status_code,410)
            updater.assert_not_called()
    def test_disabled_cycle_no_db(self):
        from scheduler import data_updater as u
        with patch.dict(os.environ,{"SCOPE3_COLLECTORS_ENABLED":"false"}),patch.object(u,"_cycle_lock") as lock:
            self.assertIn("SKIPPED",u.update_all_data()["status"])
            lock.assert_not_called()
        with patch.dict(os.environ,{"SCOPE3_COLLECTORS_ENABLED":"false"}),patch.object(u.data_utils,"get_data_fiis") as fetch:
            with self.assertRaises(u.DataUpdateError): u.update_fiis()
            fetch.assert_not_called()
    def test_db_init_failure_not_ready(self):
        import main
        with patch.object(main,"init_database",side_effect=RuntimeError("fixture")),patch.object(main,"start_scheduler") as scheduler:
            main.run_background_startup()
            self.assertFalse(main.startup_state.ready())
            scheduler.assert_not_called()
if __name__=="__main__": unittest.main()
