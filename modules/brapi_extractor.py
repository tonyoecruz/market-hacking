
"""
SCOPE3 - BRAPI Data Extractor
Brazilian Financial Market Data Integration

Features:
- Brazilian stocks and units
- Real Estate Investment Funds (FIIs)
- Brazilian ETFs
- Bulk market screening
- Individual quote timestamps
- Input validation
- Secure API authentication
- Pagination
- Rate limit protection
- Data provenance
"""

import os
import re
import logging
import math

from datetime import datetime, timezone
from typing import Optional, Dict, Any

import requests
import pandas as pd


logger = logging.getLogger(__name__)

BRAPI_BASE_URL = "https://brapi.dev/api"

REQUEST_TIMEOUT = 30
PAGE_SIZE = 2000
MAX_PAGES = 10


class BrapiError(RuntimeError):
    """BRAPI integration error."""
    pass


class BrapiRateLimitError(BrapiError):
    """BRAPI request limit reached."""
    pass


# ============================================
# GENERAL UTILITIES
# ============================================

def _utc_now():

    return datetime.now(timezone.utc)


def _number(value):

    if value is None or isinstance(value, bool):
        return None

    try:

        number = float(value)

        if not math.isfinite(number):
            return None

        return number

    except (TypeError, ValueError):

        return None


def _positive_number(value):

    number = _number(value)

    if number is None or number <= 0:
        return None

    return number


def _parse_timestamp(value):

    if not value:
        return None

    try:

        result = pd.to_datetime(
            value,
            utc=True,
            errors="coerce"
        )

        if pd.isna(result):
            return None

        return result.to_pydatetime()

    except Exception:

        return None


def _normalize_ticker(ticker):

    if not isinstance(ticker, str):
        return None

    ticker = ticker.strip().upper()

    if not re.fullmatch(
        r"[A-Z0-9]{1,20}",
        ticker
    ):
        return None

    return ticker


# ============================================
# SECURE HTTP CLIENT
# ============================================

def _get_headers(authenticated=False):

    headers = {

        "Accept": "application/json",

        "User-Agent": "SCOPE3/2.0"

    }

    if authenticated:

        token = os.getenv(
            "BRAPI_TOKEN",
            ""
        ).strip()

        if not token:

            raise BrapiError(
                "BRAPI_TOKEN not configured"
            )

        headers["Authorization"] = (
            f"Bearer {token}"
        )

    return headers


def _request(
    endpoint,
    params=None,
    authenticated=False
):

    url = (
        f"{BRAPI_BASE_URL}/{endpoint.lstrip('/')}"
    )

    try:

        response = requests.get(

            url,

            params=params or {},

            headers=_get_headers(
                authenticated=authenticated
            ),

            timeout=REQUEST_TIMEOUT,

            allow_redirects=False

        )

    except requests.RequestException as exc:

        raise BrapiError(

            f"BRAPI connection failure: "
            f"{type(exc).__name__}"

        ) from None

    status = response.status_code

    if status == 429:

        raise BrapiRateLimitError(
            "BRAPI request limit reached"
        )

    if status in (401, 403):

        raise BrapiError(

            f"BRAPI access denied: HTTP {status}. "
            "Check API token and plan permissions."

        )

    if status != 200:

        raise BrapiError(
            f"BRAPI HTTP error: {status}"
        )

    try:

        data = response.json()

    except ValueError:

        raise BrapiError(
            "BRAPI returned invalid JSON"
        ) from None

    if not isinstance(data, dict):

        raise BrapiError(
            "BRAPI returned unexpected data format"
        )

    if data.get("error"):

        raise BrapiError(
            "BRAPI reported an API error"
        )

    return data


# ============================================
# BULK MARKET DATA
# ============================================

def _fetch_market_list(subtype):

    all_items = []
    seen_tickers = set()

    logger.info(

        "[BRAPI] Fetching subtype=%s",

        subtype

    )

    for page in range(
        1,
        MAX_PAGES + 1
    ):

        data = _request(

            "quote/list",

            params={

                "subType": subtype,

                "limit": PAGE_SIZE,

                "page": page,

                "sortBy": "volume",

                "sortOrder": "desc"

            },

            authenticated=False

        )

        items = data.get(
            "stocks"
        )

        if not isinstance(items, list):

            raise BrapiError(

                f"BRAPI {subtype}: "
                "invalid stocks list"

            )

        if not items:

            if page == 1:

                raise BrapiError(

                    f"BRAPI {subtype}: "
                    "no assets returned"

                )

            raise BrapiError(
                "BRAPI pagination returned an empty page"
            )

        new_items = 0

        for item in items:

            if not isinstance(item, dict):
                continue

            ticker = _normalize_ticker(
                item.get("stock")
            )

            if not ticker:
                continue

            returned_subtype = item.get(
                "subType"
            )

            if returned_subtype != subtype:
                continue

            if ticker in seen_tickers:
                continue

            seen_tickers.add(ticker)
            all_items.append(item)

            new_items += 1

        logger.info(

            "[BRAPI] subtype=%s page=%s "
            "received=%s new=%s total=%s",

            subtype,

            page,

            len(items),

            new_items,

            len(all_items)

        )

        if not data.get("hasNextPage"):

            break

        if new_items == 0:

            raise BrapiError(

                "BRAPI pagination stopped making progress"

            )

    else:

        raise BrapiError(
            "BRAPI maximum pagination limit reached"
        )

    if not all_items:

        raise BrapiError(

            f"BRAPI {subtype}: "
            "no valid assets returned"

        )

    return all_items


def _market_dataframe(subtype):

    fetched_at = _utc_now()

    items = _fetch_market_list(
        subtype
    )

    records = []

    for item in items:

        ticker = _normalize_ticker(
            item.get("stock")
        )

        price = _positive_number(
            item.get("close")
        )

        if not ticker or price is None:
            continue

        volume = _number(
            item.get("volume")
        )

        if volume is not None and volume < 0:

            volume = None

        market_cap = _positive_number(
            item.get("market_cap")
        )

        record = {

            "ticker": ticker,

            "market": "BR",

            "price": price,

            "volume": volume,

            "valor_mercado": market_cap,

            "setor": item.get("sector"),

            "asset_subtype": subtype,

            "price_source": "BRAPI_LIST",

            "price_fetched_at": fetched_at,

            # Bulk endpoint does not provide
            # individual quote timestamps.
            "price_as_of": None,

            "price_timestamp_verified": False

        }

        records.append(record)

    if not records:

        raise BrapiError(

            f"BRAPI {subtype}: "
            "no valid prices returned"

        )

    df = pd.DataFrame(records)

    df = df.drop_duplicates(

        subset=["ticker"],

        keep="last"

    )

    logger.info(

        "[BRAPI] %s: %s valid assets",

        subtype,

        len(df)

    )

    return df


# ============================================
# BRAZILIAN STOCKS AND UNITS
# ============================================

def get_br_stocks_brapi():

    stocks = _market_dataframe(
        "stock"
    )

    units = _market_dataframe(
        "unit"
    )

    df = pd.concat(

        [stocks, units],

        ignore_index=True

    )

    df = df.drop_duplicates(
        subset=["ticker"]
    )

    df["IsETF"] = False
    df["Region"] = "BR"

    logger.info(

        "[BRAPI] Total BR stocks and units: %s",

        len(df)

    )

    return df


# ============================================
# BRAZILIAN REAL ESTATE FUNDS
# ============================================

def get_br_fiis_brapi():

    df = _market_dataframe(
        "fii"
    )

    df["Region"] = "BR"

    logger.info(

        "[BRAPI] Total FIIs: %s",

        len(df)

    )

    return df


# ============================================
# BRAZILIAN ETFs
# ============================================

def get_br_etfs_brapi():

    df = _market_dataframe(
        "etf"
    )

    df["IsETF"] = True
    df["Region"] = "BR"

    logger.info(

        "[BRAPI] Total BR ETFs: %s",

        len(df)

    )

    return df


# ============================================
# INDIVIDUAL QUOTE
# ============================================

def get_quote_brapi(
    ticker: str
) -> Dict[str, Any]:

    ticker = _normalize_ticker(ticker)

    if not ticker:

        raise BrapiError(
            "Invalid ticker"
        )

    data = _request(

        f"quote/{ticker}",

        authenticated=True

    )

    results = data.get(
        "results",
        []
    )

    if not isinstance(results, list):

        raise BrapiError(
            "Invalid quote response"
        )

    item = next(

        (

            row for row in results

            if isinstance(row, dict)

            and _normalize_ticker(
                row.get("symbol")
            ) == ticker

        ),

        None

    )

    if item is None:

        raise BrapiError(

            f"BRAPI: quote not found for {ticker}"

        )

    price = _positive_number(

        item.get("regularMarketPrice")

    )

    if price is None:

        raise BrapiError(

            f"BRAPI: invalid price for {ticker}"

        )

    fetched_at = _utc_now()

    price_as_of = _parse_timestamp(

        item.get("regularMarketTime")

    )

    if (
        price_as_of is not None
        and price_as_of > fetched_at
    ):

        raise BrapiError(

            f"BRAPI: invalid future timestamp for {ticker}"

        )

    high52 = _positive_number(

        item.get("fiftyTwoWeekHigh")

    )

    queda_maximo = None

    if high52 is not None:

        queda_maximo = round(

            (1 - price / high52) * 100,

            2

        )

    return {

        "ticker": ticker,

        "market": "BR",

        "empresa": item.get("longName"),

        "price": price,

        "currency": item.get("currency"),

        "volume": _number(
            item.get("regularMarketVolume")
        ),

        "valor_mercado": _number(
            item.get("marketCap")
        ),

        "pl": _number(
            item.get("priceEarnings")
        ),

        "lpa": _number(
            item.get("earningsPerShare")
        ),

        "high_52_weeks": high52,

        "queda_maximo": queda_maximo,

        "price_source": "BRAPI_QUOTE",

        "price_as_of": price_as_of,

        "price_fetched_at": fetched_at,

        "price_timestamp_verified": (
            price_as_of is not None
        )

    }


# ============================================
# INTEGRATION TEST
# ============================================

def test_brapi():

    result = {}

    collectors = {

        "stocks_br": get_br_stocks_brapi,

        "fiis_br": get_br_fiis_brapi,

        "etfs_br": get_br_etfs_brapi

    }

    for name, collector in collectors.items():

        try:

            df = collector()

            result[name] = {

                "status": "SUCCESS",

                "records": len(df),

                "sample": df["ticker"]
                .head(5)
                .tolist()

            }

        except Exception as exc:

            result[name] = {

                "status": "ERROR",

                "message": str(exc)

            }

    try:

        quote = get_quote_brapi("PETR4")

        result["quote_test"] = {

            "status": "SUCCESS",

            "ticker": quote["ticker"],

            "price": quote["price"],

            "price_as_of": quote["price_as_of"],

            "timestamp_verified": (
                quote["price_timestamp_verified"]
            )

        }

    except Exception as exc:

        result["quote_test"] = {

            "status": "ERROR",

            "message": str(exc)

        }

    return result


if __name__ == "__main__":

    logging.basicConfig(
        level=logging.INFO
    )

    print(test_brapi())
