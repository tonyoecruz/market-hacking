"""
Dashboard Routes - Portfolio Management & Analytics
"""
from fastapi import APIRouter, Request, Form, HTTPException, Depends
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from typing import Optional
from datetime import datetime, timedelta
from collections import defaultdict
import logging

from database.queries import WalletQueries, AssetQueries
from database.db_manager import SessionLocal, engine
from sqlalchemy import text
from database.orm_models import StockDB, ETFDB, FIIDB
from routes.auth import get_current_user_from_cookie

logger = logging.getLogger(__name__)

router = APIRouter()
templates = Jinja2Templates(directory="templates")


@router.get("/", response_class=HTMLResponse)
async def dashboard_page(
    request: Request,
    user: dict = Depends(get_current_user_from_cookie)
):
    """
    Render dashboard page with user's portfolio
    """
    # Get user's portfolio
    portfolio = AssetQueries.get_portfolio(user["id"])
    
    return templates.TemplateResponse(
        "pages/dashboard.html",
        {
            "request": request,
            "user": user,
            "portfolio": portfolio
        }
    )


@router.get("/api/analytics")
async def get_analytics(
    wallet_ids: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    user: dict = Depends(get_current_user_from_cookie)
):
    """
    Comprehensive analytics endpoint for user dashboard.
    Cross-references Supabase portfolio with SQLAlchemy market data.
    """
    user_id = user["id"]

    # 1. Fetch wallets and portfolio from Supabase
    wallets = WalletQueries.get_wallets(user_id)
    portfolio = AssetQueries.get_portfolio(user_id)

    # 2. Filter by wallet_ids if provided
    selected_ids=[]
    if wallet_ids:
        try:
            selected_ids = [int(wid) for wid in wallet_ids.split(",") if wid.strip()]
            if selected_ids:
                portfolio = [a for a in portfolio if a.get("wallet_id") in selected_ids]
        except ValueError:
            pass

    # Date filters belong to historical performance, not the current holdings.

    # 4. Cross-reference with market data (batch queries)
    tickers = list(set(a["ticker"] for a in portfolio if a.get("ticker")))

    stock_map = {}
    etf_map = {}
    fii_map = {}

    if tickers:
        db = SessionLocal()
        try:
            for s in db.query(StockDB).filter(StockDB.ticker.in_(tickers)).all():
                stock_map[s.ticker] = s.to_dict()
            for e in db.query(ETFDB).filter(ETFDB.ticker.in_(tickers)).all():
                etf_map[e.ticker] = e.to_dict()
            for f in db.query(FIIDB).filter(FIIDB.ticker.in_(tickers)).all():
                fii_map[f.ticker] = f.to_dict()
        except Exception as e:
            logger.warning(f"[ANALYTICS] Market data query failed: {e}")
        finally:
            db.close()

    quotes = {}
    if tickers:
        with engine.connect() as conn:
            for q in conn.execute(text('''SELECT ticker,asset_type,trade_date,close FROM scope3_market_internal.bolsai_quote_cache WHERE ticker = ANY(:tickers)'''), {'tickers':tickers}).mappings():
                quotes.setdefault(q['ticker'],[]).append(dict(q))

    # 5. Build enriched asset list
    wallet_name_map = {w["id"]: w["name"] for w in wallets}
    assets_detail = []
    total_invested = 0.0
    total_current = 0.0
    total_dividends = 0.0
    missing_count = 0
    wallet_missing = defaultdict(int)
    class_missing = defaultdict(int)
    dividend_unknown = 0

    # Accumulators for grouping
    class_invested = defaultdict(float)
    class_current = defaultdict(float)
    wallet_invested = defaultdict(float)
    wallet_current = defaultdict(float)
    monthly_data = defaultdict(lambda: {"invested": 0.0, "current": 0.0})

    for asset in portfolio:
        ticker = asset.get("ticker", "")
        qty = float(asset.get("quantity", 0))
        avg_price = float(asset.get("avg_price", 0))
        invested = qty * avg_price
        wid = asset.get("wallet_id")
        wname = wallet_name_map.get(wid, "Sem Carteira")

        # Use only a dated quote for the unambiguous Brazilian instrument.
        candidates = quotes.get(ticker, [])
        q = candidates[0] if len(candidates)==1 else None
        classe = {"fiis":"FII","etfs":"ETF","stocks":"Acao"}.get(q["asset_type"]) if q else (
            "FII" if ticker in fii_map else "ETF" if ticker in etf_map else "Acao" if ticker in stock_map else "Não classificado")
        current_price = float(q["close"]) if q else None
        current_value = qty * current_price if current_price is not None else None
        gain_pct = (current_value / invested - 1)*100 if current_value is not None and invested>0 else None
        dy = None
        # Only use fundamentals sourced by Bolsai and only with the matching price.
        metrics = {"FII":fii_map,"Acao":stock_map,"ETF":etf_map}.get(classe,{}).get(ticker,{})
        if q and metrics.get("market")=="BR" and metrics.get("fundamentals_source")=="BOLSAI_CURRENT" and metrics.get("price")==current_price:
            y=metrics.get("dy")
            if isinstance(y,(int,float)) and 0<=y<=.30:
                dy=y
        est_dividends = current_value * dy if current_value is not None and dy is not None else None

        total_invested += invested
        class_invested[classe] += invested
        wallet_invested[wname] += invested
        if current_value is None:
            missing_count+=1
            wallet_missing[wname]+=1
            class_missing[classe]+=1
        else:
            total_current += current_value
            class_current[classe] += current_value
            wallet_current[wname] += current_value
        if est_dividends is None:
            dividend_unknown+=1
        else:
            total_dividends+=est_dividends

        assets_detail.append({
            "ticker": ticker,
            "classe": classe,
            "wallet_name": wname,
            "wallet_id": wid,
            "quantity": qty,
            "avg_price": round(avg_price, 2),
            "current_price": round(current_price, 2) if current_price is not None else None,
            "price_as_of": str(q["trade_date"]) if q else None,
            "invested": round(invested, 2),
            "current_value": round(current_value, 2) if current_value is not None else None,
            "gain_pct": round(gain_pct, 2) if gain_pct is not None else None,
            "dy": round(dy*100, 2) if dy is not None else None,
            "est_dividends": round(est_dividends, 2) if est_dividends is not None else None,
        })

    # Sort assets by current_value descending
    assets_detail.sort(key=lambda x: x["current_value"] or -1, reverse=True)

    # 7. Build comparativo carteiras
    wallet_names = [w["name"] for w in wallets if not selected_ids or w["id"] in selected_ids]
    comp_investido = [round(wallet_invested[w], 2) for w in wallet_names]
    comp_atual = [None if wallet_missing[w] else round(wallet_current[w], 2) for w in wallet_names]
    comp_rent = [
        None if wallet_missing[w] else round(((wallet_current[w] - wallet_invested[w]) / wallet_invested[w] * 100) if wallet_invested[w] > 0 else 0, 2)
        for w in wallet_names
    ]

    # 8. Build distribuicao por classe
    class_order = ["Acao", "FII", "ETF"]
    dist_labels = []
    dist_valores = []
    dist_pct = []
    for c in class_order:
        val = class_current.get(c, 0)
        if val > 0 and not missing_count:
            dist_labels.append({"Acao": "Acoes", "FII": "FIIs", "ETF": "ETFs"}.get(c, c))
            dist_valores.append(round(val, 2))
            dist_pct.append(round(val / total_current * 100, 2) if total_current > 0 else 0)

    # 9. Build performance por classe
    perf_labels = []
    perf_investido = []
    perf_atual = []
    perf_rent = []
    for c in class_order:
        inv = class_invested.get(c, 0)
        cur = class_current.get(c, 0)
        if inv > 0 or cur > 0:
            perf_labels.append({"Acao": "Acoes", "FII": "FIIs", "ETF": "ETFs"}.get(c, c))
            perf_investido.append(round(inv, 2))
            perf_atual.append(None if class_missing[c] else round(cur, 2))
            perf_rent.append(None if class_missing[c] else round(((cur - inv) / inv * 100) if inv > 0 else 0, 2))

    # 10. KPIs
    rentabilidade = round(((total_current - total_invested) / total_invested * 100) if total_invested > 0 else 0, 2)

    return {
        "kpis": {
            "patrimonio_total": None if missing_count else round(total_current, 2),
            "cotacoes_pendentes": missing_count,
            "valor_parcial": round(total_current,2),
            "total_investido": round(total_invested, 2),
            "rentabilidade_pct": None if missing_count else rentabilidade,
            "dividendos_estimados": None if dividend_unknown else round(total_dividends, 2),
            "num_ativos": len(assets_detail),
        },
        "wallets": [{"id": w["id"], "name": w["name"]} for w in wallets],
        "evolucao_patrimonial": {"labels": [], "aporte_acumulado": [], "valor_atual_acumulado": []},
        "comparativo_carteiras": {
            "labels": wallet_names,
            "investido": comp_investido,
            "valor_atual": comp_atual,
            "rentabilidade_pct": comp_rent,
        },
        "distribuicao_classe": {
            "labels": dist_labels,
            "valores": dist_valores,
            "percentuais": dist_pct,
        },
        "performance_classe": {
            "labels": perf_labels,
            "investido": perf_investido,
            "valor_atual": perf_atual,
            "rentabilidade_pct": perf_rent,
        },
        "assets_detail": assets_detail,
    }


@router.get("/api/portfolio")
async def get_portfolio_api(
    user: dict = Depends(get_current_user_from_cookie)
):
    """
    API endpoint to get user's portfolio as JSON
    """
    portfolio = AssetQueries.get_portfolio(user["id"])
    
    # Calculate totals
    total_invested = sum(
        float(asset["quantity"]) * float(asset["avg_price"])
        for asset in portfolio
    )
    
    return {
        "portfolio": portfolio,
        "total_invested": total_invested,
        "asset_count": len(portfolio)
    }


@router.get("/api/wallets")
async def get_wallets_api(
    user: dict = Depends(get_current_user_from_cookie)
):
    """Get user's wallets list"""
    wallets = WalletQueries.get_wallets(user["id"])
    return {"wallets": wallets}


@router.post("/api/wallet/create")
async def create_wallet_api(
    request: Request,
    user: dict = Depends(get_current_user_from_cookie)
):
    """Create a new wallet via JSON"""
    body = await request.json()
    name = body.get("name", "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Nome da carteira é obrigatório")

    success, message = WalletQueries.create_wallet(user["id"], name)
    if not success:
        raise HTTPException(status_code=400, detail=message)

    # Return the new wallet's ID
    wallets = WalletQueries.get_wallets(user["id"])
    new_wallet = next((w for w in wallets if w.get("name") == name), None)
    wallet_id = new_wallet["id"] if new_wallet else None

    return {"success": True, "message": message, "wallet_id": wallet_id}


@router.post("/api/wallet/add")
async def add_to_wallet(
    ticker: str = Form(...),
    quantity: float = Form(...),
    price: float = Form(...),
    wallet_id: Optional[int] = Form(default=None),
    user: dict = Depends(get_current_user_from_cookie)
):
    """
    Add asset to wallet
    """
    success, message = AssetQueries.add_to_wallet(
        user_id=user["id"],
        ticker=ticker.upper().strip(),
        quantity=quantity,
        price=price,
        wallet_id=wallet_id
    )

    if not success:
        raise HTTPException(status_code=400, detail=message)

    return {"success": True, "message": message}


@router.post("/api/wallet/add-json")
async def add_to_wallet_json(
    request: Request,
    user: dict = Depends(get_current_user_from_cookie)
):
    """Add asset to wallet via JSON (used from analysis modals)"""
    body = await request.json()
    ticker = body.get("ticker", "").upper().strip()
    quantity = float(body.get("quantity", 1))
    price = float(body.get("price", 0))
    wallet_id = int(body["wallet_id"]) if body.get("wallet_id") else None
    purchase_date = body.get("date", "")

    if not ticker or price <= 0:
        raise HTTPException(status_code=400, detail="Ticker e preço são obrigatórios")

    success, message = AssetQueries.add_to_wallet(
        user_id=user["id"],
        ticker=ticker,
        quantity=quantity,
        price=price,
        wallet_id=wallet_id,
        purchase_date=purchase_date
    )

    if not success:
        raise HTTPException(status_code=400, detail=message)

    return {"success": True, "message": message}


@router.put("/api/wallet/edit")
async def edit_wallet_asset(
    ticker: str = Form(...),
    quantity: float = Form(...),
    price: float = Form(...),
    wallet_id: Optional[int] = Form(default=None),
    user: dict = Depends(get_current_user_from_cookie)
):
    """
    Edit asset in wallet
    """
    success, message = AssetQueries.update_asset(
        user_id=user["id"],
        ticker=ticker.upper().strip(),
        quantity=quantity,
        price=price,
        wallet_id=wallet_id
    )
    
    if not success:
        raise HTTPException(status_code=400, detail=message)
    
    return {"success": True, "message": message}


@router.delete("/api/wallet/{wallet_id}")
async def delete_wallet_api(
    wallet_id: int,
    user: dict = Depends(get_current_user_from_cookie)
):
    """Delete a wallet and all its assets"""
    success, message = WalletQueries.delete_wallet(user["id"], wallet_id)
    if not success:
        raise HTTPException(status_code=400, detail=message)
    return {"success": True, "message": message}


@router.delete("/api/wallet/remove/{ticker}")
async def remove_from_wallet(
    ticker: str,
    wallet_id: Optional[int] = None,
    user: dict = Depends(get_current_user_from_cookie)
):
    """
    Remove asset from wallet
    """
    success, message = AssetQueries.remove_asset(
        user_id=user["id"],
        ticker=ticker.upper().strip(),
        wallet_id=wallet_id
    )
    
    if not success:
        raise HTTPException(status_code=400, detail=message)
    
    return {"success": True, "message": message}

@router.get("/api/performance")
def wallet_performance(wallet_ids: Optional[str]=None,user:dict=Depends(get_current_user_from_cookie)):
    from database.db_manager import engine
    from modules.wallet_performance import load
    try:
        ids={int(x) for x in wallet_ids.split(",")} if wallet_ids else None
        return load(engine,user["id"],ids)
    except ValueError:
        raise HTTPException(400,"Filtro inválido") from None
    except Exception:
        logger.exception("Portfolio performance unavailable")
        raise HTTPException(503,"Histórico indisponível") from None
