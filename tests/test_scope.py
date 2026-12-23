import asyncio
import importlib.util
import json
import sys
import types
import unittest
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd
from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def _load_scope_module():
    """Load routes/scope.py with real FastAPI in CI or lightweight stubs if absent locally."""
    injected = {}
    try:
        import fastapi  # noqa: F401
    except ModuleNotFoundError:
        fa = types.ModuleType("fastapi")

        class _Router:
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
    auth_stub.get_current_user_from_cookie = lambda: None

    db_stub = types.ModuleType("database.db_manager")
    fake_db = MagicMock()
    db_stub.DatabaseManager = lambda: fake_db

    queries_stub = types.ModuleType("database.queries")
    queries_stub.WalletQueries = MagicMock()
    queries_stub.AssetQueries = MagicMock()

    with patch.dict(sys.modules, {**injected, "routes.auth": auth_stub, "database.db_manager": db_stub, "database.queries": queries_stub}):
        spec = importlib.util.spec_from_file_location("scope_route_under_test", ROOT / "routes/scope.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        yield mod, fake_db, queries_stub.WalletQueries, queries_stub.AssetQueries


class ScopeTests(unittest.TestCase):
    def test_scope_page_renders_with_datetime_wallets_without_500(self):
        queries_src = (ROOT / "database/queries.py").read_text(encoding="utf-8")
        self.assertIn("SELECT id,name,created_at::text AS created_at FROM public.wallets", queries_src)

        sidebar_src = (ROOT / "templates/components/sidebar.html").read_text(encoding="utf-8")
        self.assertIn('href="/scope/"', sidebar_src)

        with _load_scope_module() as (scope, _, wallet_queries, _):
            wallet_queries.get_wallets.return_value = [
                {"id": 1, "name": "Principal", "created_at": datetime(2026, 12, 23, 10, 30, 0)},
                {"id": 2, "name": "Scope — Habito Diario", "created_at": datetime(2026, 12, 23, 11, 0, 0)},
            ]
            try:
                from starlette.requests import Request as StarletteRequest
                req = StarletteRequest({
                    "type": "http",
                    "http_version": "1.1",
                    "method": "GET",
                    "scheme": "https",
                    "path": "/scope/",
                    "raw_path": b"/scope/",
                    "query_string": b"",
                    "headers": [],
                    "client": ("127.0.0.1", 12345),
                    "server": ("scope3.com.br", 443),
                })
            except ModuleNotFoundError:
                req = SimpleNamespace(url=SimpleNamespace(path="/scope/"))
            user = {"id": 42, "username": "antonio", "plan_name": "Pro"}
            resp = asyncio.run(scope.scope_page(req, user=user))
            self.assertEqual(resp.status_code, 200)
            html = resp.body.decode("utf-8")
            self.assertIn("Scope — Hábito Diário", html)
            self.assertIn('"name": "Principal"', html)
            self.assertIn('href="/scope/"', html)

    def test_scope_dy_decimal_normalization_and_outlier_rejection(self):
        with _load_scope_module() as (scope, _, _, _):
            stocks_df = pd.DataFrame([
                {
                    "ticker": "BBAS3",
                    "empresa": "Banco do Brasil",
                    "setor": "Bancos",
                    "price": 28.0,
                    "dy": 0.10,  # 10% stored as canonical decimal ratio
                    "pl": 5.0,
                    "pvp": 0.85,
                    "roic": 0.18,
                    "ev_ebit": 6.0,
                    "liquidezmediadiaria": 300_000_000.0,
                    "liq_corrente": 1.8,
                    "div_liq_ebitda": 1.0,
                    "roe": 0.20,
                    "margem_liquida": 0.15,
                    "lpa": 5.6,
                    "vpa": 33.0,
                },
                {
                    "ticker": "BADS3",
                    "empresa": "Outlier Corp",
                    "setor": "Outros",
                    "price": 15.0,
                    "dy": 1.20,  # 120% corrupt outlier -> must become 120.0% and be rejected (> 30%)
                    "pl": 6.0,
                    "pvp": 0.9,
                    "roic": 0.15,
                    "ev_ebit": 5.0,
                    "liquidezmediadiaria": 500_000.0,
                },
            ])
            scored_s = scope._filter_and_score_stocks(stocks_df, budget=50.0)
            self.assertEqual(scored_s["ticker"].tolist(), ["BBAS3"])
            row_s = scored_s.iloc[0].to_dict()
            self.assertAlmostEqual(row_s["dy"], 10.0, places=5)
            self.assertAlmostEqual(row_s["_income"], 1.0, places=5)
            just = scope._build_justification(row_s, budget=50.0)
            self.assertTrue(any("10.0% a.a." in r for r in just["reasons"]))
            self.assertAlmostEqual(just["proj_monthly_per_share"], round(0.10 * 28.0 / 12, 4), places=5)

            fiis_df = pd.DataFrame([
                {"ticker": "MXRF11", "empresa": "Maxi Renda", "segmento": "Papel", "price": 10.0, "dy": 0.11, "pvp": 0.98, "liquidezmediadiaria": 10_000_000.0},
                {"ticker": "BADF11", "empresa": "Corrupt FII", "segmento": "Outros", "price": 10.0, "dy": 1.20, "pvp": 0.95, "liquidezmediadiaria": 1_000_000.0},
            ])
            scored_f = scope._filter_and_score_fiis(fiis_df, budget=50.0)
            self.assertEqual(scored_f["ticker"].tolist(), ["MXRF11"])
            self.assertAlmostEqual(float(scored_f.iloc[0]["dy"]), 11.0, places=5)

    def test_scope_recommend_single_and_mix_preserve_null_strings(self):
        with _load_scope_module() as (scope, fake_db, _, _):
            fake_db.get_stocks.return_value = [
                {
                    "ticker": "CMIG4",
                    "empresa": None,
                    "setor": None,
                    "price": 11.5,
                    "dy": 0.095,
                    "pl": 6.5,
                    "pvp": 1.1,
                    "roic": 0.16,
                    "ev_ebit": 5.5,
                    "liquidezmediadiaria": 80_000_000.0,
                    "liq_corrente": 1.6,
                    "div_liq_ebitda": 1.1,
                    "roe": 0.19,
                    "margem_liquida": 0.14,
                    "lpa": 1.8,
                    "vpa": 10.5,
                }
            ]
            fake_db.get_fiis.return_value = [
                {
                    "ticker": "HGLG11",
                    "empresa": None,
                    "segmento": "Logística",
                    "price": 155.0,
                    "dy": 0.088,
                    "pvp": 0.96,
                    "liquidezmediadiaria": 12_000_000.0,
                }
            ]

            for mode in ("unico", "mix"):
                resp = asyncio.run(scope.recommend(budget=200.0, yolo=False, mode=mode, user=None))
                payload = json.loads(resp.body.decode("utf-8"))
                self.assertEqual(payload["status"], "success")
                self.assertEqual(len(payload["results"]), 2)
                for item in payload["results"]:
                    self.assertNotEqual(item["empresa"], 0)
                    self.assertNotEqual(item["empresa"], "0")
                    self.assertGreater(item["dy"], 8.0)
                if mode == "mix":
                    self.assertTrue(len(payload["portfolio"]) >= 1)
                    for p in payload["portfolio"]:
                        self.assertNotEqual(p["setor"], "0")

    def test_scope_add_to_wallet_coerces_id_forwards_date_and_checks_ownership(self):
        with _load_scope_module() as (scope, _, wallet_queries, asset_queries):
            user = {"id": 9, "username": "tony"}

            class _Req:
                def __init__(self, payload):
                    self._payload = payload

                async def json(self):
                    return self._payload

            # 1. Unauthenticated -> 401
            unauth = asyncio.run(scope.add_to_wallet(_Req({}), user=None))
            self.assertEqual(unauth.status_code, 401)

            # 2. Existing wallet with string wallet_id + explicit purchase date
            wallet_queries.get_wallets.return_value = [{"id": 12, "name": "Principal", "created_at": "2026-12-23"}]
            asset_queries.add_to_wallet.return_value = (True, "BBAS3 adicionado à carteira")
            resp = asyncio.run(
                scope.add_to_wallet(
                    _Req({"ticker": "bbas3", "quantity": "3", "price": "27.50", "wallet_id": "12", "date": "2026-12-22"}),
                    user=user,
                )
            )
            self.assertEqual(resp.status_code, 200)
            data = json.loads(resp.body.decode("utf-8"))
            self.assertEqual(data["status"], "success")
            self.assertEqual(data["wallet_id"], 12)
            self.assertEqual(data["wallet_name"], "Principal")
            asset_queries.add_to_wallet.assert_called_with(
                user_id=9,
                ticker="BBAS3",
                quantity=3.0,
                price=27.5,
                wallet_id=12,
                purchase_date="2026-12-22",
            )

            # 3. Unknown wallet_id -> 404 without calling AssetQueries.add_to_wallet
            asset_queries.add_to_wallet.reset_mock()
            not_found = asyncio.run(
                scope.add_to_wallet(
                    _Req({"ticker": "BBAS3", "quantity": 1, "price": 27.5, "wallet_id": "999"}),
                    user=user,
                )
            )
            self.assertEqual(not_found.status_code, 404)
            asset_queries.add_to_wallet.assert_not_called()

            # 4. New wallet creation returns integer wallet_id and wallet_name
            wallet_queries.create_wallet.return_value = (True, "Carteira criada")
            wallet_queries.get_wallets.return_value = [
                {"id": 12, "name": "Principal"},
                {"id": 19, "name": "Scope — Habito Diario"},
            ]
            asset_queries.add_to_wallet.return_value = (True, "MXRF11 adicionado à carteira")
            created = asyncio.run(
                scope.add_to_wallet(
                    _Req({"ticker": "MXRF11", "quantity": 5, "price": 10.1, "wallet_id": None, "wallet_name": "Scope — Habito Diario", "date": "2026-12-20"}),
                    user=user,
                )
            )
            self.assertEqual(created.status_code, 200)
            cdata = json.loads(created.body.decode("utf-8"))
            self.assertEqual((cdata["wallet_id"], cdata["wallet_name"]), (19, "Scope — Habito Diario"))

    def test_scope_debug_requires_owner_and_redacts_internal_errors(self):
        with _load_scope_module() as (scope, fake_db, _, _):
            with patch("modules.bolsai_daily.owner", return_value=False):
                with self.assertRaises(Exception) as ctx:
                    asyncio.run(scope.debug_data(user={"id": 2}))
                self.assertEqual(getattr(ctx.exception, "status_code", None), 403)

            secret_msg = "postgresql://admin:SUPER_SECRET_PASS@db.internal/prod"
            fake_db.get_stocks.side_effect = RuntimeError(secret_msg)
            with patch("modules.bolsai_daily.owner", return_value=True):
                with self.assertLogs(scope.logger.name, level="ERROR") as logs:
                    resp = asyncio.run(scope.debug_data(user={"id": 1}))
                self.assertEqual(resp.status_code, 503)
                body_str = resp.body.decode("utf-8")
                self.assertNotIn("SUPER_SECRET_PASS", body_str)
                self.assertNotIn("SUPER_SECRET_PASS", " ".join(logs.output))


if __name__ == "__main__":
    unittest.main()
