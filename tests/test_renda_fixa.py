import asyncio
import importlib.util
import json
import sys
import types
import unittest
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from jinja2 import Environment, FileSystemLoader, select_autoescape

from modules import risk_checker
from modules.fixed_income import FixedIncomeManager
from routes.engines.rendafixa_engine import apply_rendafixa_strategy

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def _load_renda_fixa_router():
    """Load routes/renda_fixa.py with real FastAPI in CI or lightweight stubs locally."""
    injected = {}
    try:
        import fastapi  # noqa: F401
    except ModuleNotFoundError:
        fa = types.ModuleType("fastapi")

        class _Router:
            def __init__(self, *args, **kwargs):
                pass

            def get(self, *args, **kwargs):
                return lambda fn: fn

            def post(self, *args, **kwargs):
                return lambda fn: fn

        class _HTTPException(Exception):
            def __init__(self, status_code, detail=""):
                super().__init__(detail)
                self.status_code = status_code
                self.detail = detail

        fa.APIRouter = _Router
        fa.Request = object
        fa.Depends = lambda fn=None: None
        fa.HTTPException = _HTTPException

        fa_resp = types.ModuleType("fastapi.responses")
        fa_resp.HTMLResponse = object

        class _JSONResponse:
            def __init__(self, content, status_code=200, headers=None):
                self.status_code = status_code
                self.headers = headers or {}
                self.body = json.dumps(content).encode("utf-8")

        fa_resp.JSONResponse = _JSONResponse

        fa_tmpl = types.ModuleType("fastapi.templating")

        class _Jinja2Templates:
            def __init__(self, directory="templates"):
                self.env = Environment(
                    loader=FileSystemLoader(str(ROOT / directory)),
                    autoescape=select_autoescape(["html", "xml"]),
                )

            def TemplateResponse(self, *args, **kwargs):
                request = kwargs.get("request")
                name = kwargs.get("name") or (args[0] if args else "")
                context = dict(kwargs.get("context") or (args[1] if len(args) > 1 else {}))
                if request is not None:
                    context.setdefault("request", request)
                rendered = self.env.get_template(name).render(**context)
                return SimpleNamespace(status_code=kwargs.get("status_code", 200), body=rendered.encode("utf-8"))

        fa_tmpl.Jinja2Templates = _Jinja2Templates
        injected.update({
            "fastapi": fa,
            "fastapi.responses": fa_resp,
            "fastapi.templating": fa_tmpl,
        })

    auth_stub = types.ModuleType("routes.auth")
    auth_stub.get_optional_user = lambda: None

    with patch.dict(sys.modules, {**injected, "routes.auth": auth_stub}):
        spec = importlib.util.spec_from_file_location("renda_fixa_route_under_test", ROOT / "routes/renda_fixa.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        yield mod


class RendaFixaTests(unittest.TestCase):
    def setUp(self):
        self._bcb_patcher = patch.object(risk_checker, "_fetch_bcb_blacklist", return_value=set())
        self._bcb_patcher.start()

    def tearDown(self):
        self._bcb_patcher.stop()

    def test_all_four_strategies_return_domain_valid_ranked_data(self):
        catalog = FixedIncomeManager.get_top_opportunities()
        safe = risk_checker.filter_opportunities(catalog, show_high_risk=False)
        self.assertGreaterEqual(len(safe), 15)

        # 1. Reserva Emergência: post-fixed CDI/Selic, daily liquidity, FGC/Tesouro, no mark-to-market
        res_em, col_em, _ = apply_rendafixa_strategy(safe, "reserva_emergencia")
        self.assertGreaterEqual(len(res_em), 5)
        self.assertEqual(col_em["key"], "rate_val")
        rates_em = [r["rate_val"] for r in res_em]
        self.assertEqual(rates_em, sorted(rates_em, reverse=True))
        for item in res_em:
            liq = item["liquidity"].lower()
            self.assertNotIn("marcação", liq)
            self.assertTrue(any(k in liq for k in ("diária", "diaria", "d+0", "d+1")))
            self.assertNotIn("ipca", item["rate_type"].lower())
            self.assertNotIn("pré", item["rate_type"].lower())
            self.assertGreaterEqual(item["_days_to_maturity"], 180)

        # 2. Ganho Real: IPCA+ with > 3yr maturity, sorted by real spread descending
        res_gr, col_gr, _ = apply_rendafixa_strategy(safe, "ganho_real")
        self.assertGreaterEqual(len(res_gr), 4)
        self.assertEqual(col_gr["key"], "rate_val")
        rates_gr = [r["rate_val"] for r in res_gr]
        self.assertEqual(rates_gr, sorted(rates_gr, reverse=True))
        for item in res_gr:
            self.assertIn("ipca", item["rate_type"].lower())
            self.assertGreaterEqual(item["_days_to_maturity"], 1095)

        # 3. Trava de Preço: Pré-fixado 1–5 years, sorted by annual % descending
        res_tp, col_tp, _ = apply_rendafixa_strategy(safe, "trava_preco")
        self.assertGreaterEqual(len(res_tp), 4)
        self.assertEqual(col_tp["key"], "rate_val")
        rates_tp = [r["rate_val"] for r in res_tp]
        self.assertEqual(rates_tp, sorted(rates_tp, reverse=True))
        for item in res_tp:
            self.assertIn("pré", item["rate_type"].lower())
            self.assertGreaterEqual(item["_days_to_maturity"], 365)
            self.assertLessEqual(item["_days_to_maturity"], 1825)

        # 4. Duelo Tributário: CDI-indexed only (no incompatible IPCA+/Pré units), Gross-Up sorted
        res_dt, col_dt, _ = apply_rendafixa_strategy(safe, "duelo_tributario")
        self.assertGreaterEqual(len(res_dt), 8)
        self.assertEqual(col_dt["key"], "_taxa_bruta_equiv")
        equivs = [r["_taxa_bruta_equiv"] for r in res_dt]
        self.assertEqual(equivs, sorted(equivs, reverse=True))
        has_exempt = False
        has_taxed = False
        for item in res_dt:
            self.assertNotIn("ipca", item["rate_type"].lower())
            self.assertNotIn("pré", item["rate_type"].lower())
            if item["_is_exempt"]:
                has_exempt = True
                self.assertEqual(item["_aliquota_ir"], 0.0)
                self.assertGreater(item["_taxa_bruta_equiv"], item["rate_val"])
            else:
                has_taxed = True
                self.assertGreater(item["_aliquota_ir"], 0.0)
                self.assertEqual(item["_taxa_bruta_equiv"], item["rate_val"])
        self.assertTrue(has_exempt and has_taxed)

    def test_risk_filter_blocks_liquidated_always_and_toggles_high_risk(self):
        future_mat = (date.today() + timedelta(days=730)).isoformat()
        sample = [
            {"type": "CDB", "issuer": "Banco Master", "rate_type": "Pós-fixado", "rate_val": 140.0, "maturity": future_mat, "risk_score": 5},
            {"type": "CDB", "issuer": "Banco Arbi", "rate_type": "Pós-fixado", "rate_val": 113.0, "maturity": future_mat, "risk_score": 4},
            {"type": "CDB", "issuer": "Banco ABC", "rate_type": "Pós-fixado", "rate_val": 110.0, "maturity": future_mat, "risk_score": 2},
        ]
        default_filtered = risk_checker.filter_opportunities([dict(x) for x in sample], show_high_risk=False)
        self.assertEqual([x["issuer"] for x in default_filtered], ["Banco ABC"])

        high_risk_on = risk_checker.filter_opportunities([dict(x) for x in sample], show_high_risk=True)
        self.assertEqual([x["issuer"] for x in high_risk_on], ["Banco Arbi", "Banco ABC"])

    def test_bcb_unavailable_caches_negative_lookup_without_repeating_requests(self):
        self._bcb_patcher.stop()
        try:
            risk_checker._bcb_cache["data"] = None
            risk_checker._bcb_cache["timestamp"] = 0
            with patch.object(risk_checker.requests, "get", side_effect= RuntimeError("network down")) as mocked_get:
                catalog = FixedIncomeManager.get_top_opportunities()
                risk_checker.filter_opportunities(catalog, show_high_risk=False)
                self.assertEqual(mocked_get.call_count, 1)
        finally:
            self._bcb_patcher.start()

    def test_renda_fixa_page_and_api_endpoints_and_dom_contract(self):
        js_src = (ROOT / "static/js/calc_rendafixa.js").read_text(encoding="utf-8")
        for sid in ("reserva_emergencia", "ganho_real", "trava_preco", "duelo_tributario"):
            self.assertIn(f"id: '{sid}'", js_src)

        with _load_renda_fixa_router() as rf:
            try:
                from starlette.requests import Request as StarletteRequest
                req = StarletteRequest({
                    "type": "http",
                    "http_version": "1.1",
                    "method": "GET",
                    "scheme": "https",
                    "path": "/renda-fixa/",
                    "raw_path": b"/renda-fixa/",
                    "query_string": b"",
                    "headers": [],
                    "client": ("127.0.0.1", 12345),
                    "server": ("scope3.com.br", 443),
                })
            except ModuleNotFoundError:
                req = SimpleNamespace(url=SimpleNamespace(path="/renda-fixa/"))

            page_resp = asyncio.run(rf.renda_fixa_page(req, user={"id": 1, "username": "antonio"}))
            self.assertEqual(page_resp.status_code, 200)
            html = page_resp.body.decode("utf-8")
            # Regression check for the missing DOM node that previously threw TypeError in loadData()
            self.assertIn('id="risk-filtered-count"', html)
            self.assertIn('id="strategy-dropdown"', html)
            self.assertIn("selectStrategy(STRATEGIES[0].id)", html)

            for sid in ("reserva_emergencia", "ganho_real", "trava_preco", "duelo_tributario"):
                resp_safe = asyncio.run(rf.get_rendafixa_data_estrategia(strategy=sid, show_high_risk=False))
                self.assertEqual(resp_safe.status_code, 200)
                payload_safe = json.loads(resp_safe.body.decode("utf-8"))
                self.assertEqual(payload_safe["status"], "success")
                self.assertEqual(payload_safe["strategy"], sid)
                self.assertGreater(len(payload_safe["ranking"]), 0, f"Strategy {sid} returned 0 items")
                self.assertGreater(payload_safe["risk_filtered"], 0)

                resp_hr = asyncio.run(rf.get_rendafixa_data_estrategia(strategy=sid, show_high_risk=True))
                payload_hr = json.loads(resp_hr.body.decode("utf-8"))
                self.assertEqual(payload_hr["risk_filtered"], 0)
                self.assertGreaterEqual(len(payload_hr["ranking"]), len(payload_safe["ranking"]))

            class _FakeAnalyzeReq:
                async def json(self):
                    return {
                        "type": "Tesouro IPCA+",
                        "issuer": "Tesouro Nacional",
                        "rate_val": 6.8,
                        "rate_type": "IPCA+",
                        "maturity": "2034-12-23",
                        "liquidity": "D+1 (Marcação a Mercado)",
                        "safety_rating": "Tesouro Soberano",
                        "score": 160.0,
                    }

            analysis_payload = asyncio.run(rf.analyze_fixed_income(_FakeAnalyzeReq()))
            self.assertIn("IPCA + 6.8% a.a.", analysis_payload["analysis"])
            self.assertIn("Tesouro Nacional", analysis_payload["analysis"])


if __name__ == "__main__":
    unittest.main()
