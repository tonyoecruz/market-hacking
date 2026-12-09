
"""
SCOPE3 - CVM Financial Indicators Engine

Accounting indicators, quality gates and diagnostics.
All calculations remain internal during validation.
No production database writes.
"""

import json
import logging

from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal

from .cvm_fundamentals import (
    build_company_fundamentals,
    build_ticker_candidates,
    build_fii_fundamentals
)


logger = logging.getLogger(__name__)


# ============================================
# SAFE FINANCIAL CALCULATIONS
# ============================================

def safe_ratio(numerator, denominator):

    if numerator is None or denominator is None:
        return None

    if not numerator.is_finite():
        return None

    if not denominator.is_finite():
        return None

    if denominator <= 0:
        return None

    return numerator / denominator


# ============================================
# ACCOUNTING QUALITY
# ============================================

def calculate_balance_residual(record):

    values = [
        record.get("total_assets"),
        record.get("current_liabilities"),
        record.get("noncurrent_liabilities"),
        record.get("total_equity")
    ]

    if any(value is None for value in values):
        return None

    assets, current, noncurrent, equity = values

    return assets - current - noncurrent - equity


def calculate_income_residual(record):

    values = [
        record.get("consolidated_net_income_ttm"),
        record.get("parent_net_income_ttm"),
        record.get("noncontrolling_net_income_ttm")
    ]

    if any(value is None for value in values):
        return None

    total, parent, minority = values

    return total - parent - minority


# ============================================
# COMPANY INDICATORS
# ============================================

def calculate_company_indicators(record):

    balance_valid = (
        record.get("balance_status") == "VALID"
    )

    income_valid = (
        record.get("net_income_status") == "VALID"
    )

    result = {

        "cnpj": record["cnpj"],

        "company": record.get("company"),

        "fundamentals_as_of": record.get(
            "fundamentals_as_of"
        ),

        "fundamentals_source": record.get(
            "fundamentals_source"
        ),

        "document_version": record.get(
            "document_version"
        ),

        "balance_status": record.get(
            "balance_status"
        ),

        "net_income_status": record.get(
            "net_income_status"
        ),

        "liq_corrente": None,

        "margem_bruta": None,

        "margem_ebit": None,

        "margem_liquida": None,

        "roe_closing_equity_proxy": None,

        "roa_closing_assets_proxy": None,

        "balance_residual": (
            calculate_balance_residual(record)
        ),

        "income_residual": (
            calculate_income_residual(record)
        ),

        "sector_validation_pending": True,

        "publication_allowed": False

    }

    # Balance sheet indicators

    if balance_valid:

        result["liq_corrente"] = safe_ratio(

            record.get("current_assets"),

            record.get("current_liabilities")

        )

    # Income statement indicators

    if balance_valid and income_valid:

        revenue = record.get("revenue_ttm")

        result["margem_bruta"] = safe_ratio(

            record.get("gross_profit_ttm"),

            revenue

        )

        result["margem_ebit"] = safe_ratio(

            record.get("ebit_reported_ttm"),

            revenue

        )

        result["margem_liquida"] = safe_ratio(

            record.get("consolidated_net_income_ttm"),

            revenue

        )

        # Diagnostic proxies only.
        # Not the definitive ROE or ROA.

        result["roe_closing_equity_proxy"] = safe_ratio(

            record.get("parent_net_income_ttm"),

            record.get("parent_equity")

        )

        result["roa_closing_assets_proxy"] = safe_ratio(

            record.get("consolidated_net_income_ttm"),

            record.get("total_assets")

        )

    return result


# ============================================
# TICKER CANDIDATE VALIDATION
# ============================================

def filter_ticker_candidates(candidates):

    accepted = {}
    rejected = {}

    for ticker, matches in candidates.items():

        if not any(
            char.isalpha()
            for char in ticker
        ):

            rejected[ticker] = "INVALID_SYMBOL"

            continue

        if len(matches) != 1:

            rejected[ticker] = "AMBIGUOUS_IDENTITY"

            continue

        accepted[ticker] = next(iter(matches))

    return accepted, rejected


# ============================================
# FII ACCOUNTING INDICATORS
# ============================================

def calculate_fii_indicators(record):

    reported_book_value = record.get(
        "book_value_per_unit"
    )

    calculated_book_value = safe_ratio(

        record.get("net_equity"),

        record.get("units_issued")

    )

    status = "INCOMPLETE"
    difference = None

    if (
        reported_book_value is not None
        and calculated_book_value is not None
    ):

        difference = abs(

            reported_book_value
            - calculated_book_value

        )

        tolerance = max(

            Decimal("0.02"),

            abs(calculated_book_value)
            * Decimal("0.001")

        )

        if (
            reported_book_value > 0
            and calculated_book_value > 0
            and difference <= tolerance
        ):

            status = "VALID"

        else:

            status = "INCONSISTENT"

    return {

        "cnpj": record["cnpj"],

        "fundamentals_as_of": record.get(
            "fundamentals_as_of"
        ),

        "fundamentals_source": record.get(
            "fundamentals_source"
        ),

        "document_version": record.get(
            "document_version"
        ),

        "reported_book_value": reported_book_value,

        "calculated_book_value": calculated_book_value,

        "book_value_difference": difference,

        "book_value_status": status,

        "monthly_dy_raw": record.get(
            "monthly_dy_raw"
        ),

        "publication_allowed": False

    }


# ============================================
# DIAGNOSTIC REPORT
# ============================================

def report_inconsistencies(companies):

    for metric, status_field, residual_function in (

        (
            "BALANCE",
            "balance_status",
            calculate_balance_residual
        ),

        (
            "NET_INCOME_TTM",
            "net_income_status",
            calculate_income_residual
        )

    ):

        issues = []

        for record in companies.values():

            if record.get(status_field) != "INCONSISTENT":
                continue

            residual = residual_function(record)

            if residual is not None:

                issues.append({

                    "cnpj": record["cnpj"],

                    "company": record.get("company"),

                    "reference": record.get(
                        "fundamentals_as_of"
                    ),

                    "version": record.get(
                        "document_version"
                    ),

                    "residual_brl": residual

                })

        issues.sort(

            key=lambda item: abs(
                item["residual_brl"]
            ),

            reverse=True

        )

        print(

            f"[CVM DIAGNOSTICS] {metric} "
            f"count={len(issues)}"

        )

        # Largest accounting differences

        for item in issues[:15]:

            print(

                "[CVM ACCOUNTING DIFFERENCE]",

                metric,

                json.dumps(
                    item,
                    default=str,
                    ensure_ascii=False
                )

            )


# ============================================
# UNIT TESTS
# ============================================

def test_indicators():

    assert safe_ratio(
        Decimal("20"),
        Decimal("100")
    ) == Decimal("0.2")

    assert safe_ratio(
        Decimal("-20"),
        Decimal("100")
    ) == Decimal("-0.2")

    assert safe_ratio(
        Decimal("20"),
        Decimal("0")
    ) is None

    assert safe_ratio(
        Decimal("20"),
        Decimal("-100")
    ) is None

    assert safe_ratio(
        None,
        Decimal("100")
    ) is None

    sample = {

        "cnpj": "00000000000000",

        "balance_status": "VALID",

        "net_income_status": "VALID",

        "total_assets": Decimal("1000"),

        "current_assets": Decimal("400"),

        "current_liabilities": Decimal("200"),

        "noncurrent_liabilities": Decimal("300"),

        "total_equity": Decimal("500"),

        "parent_equity": Decimal("450"),

        "revenue_ttm": Decimal("1000"),

        "gross_profit_ttm": Decimal("400"),

        "ebit_reported_ttm": Decimal("200"),

        "consolidated_net_income_ttm": Decimal("100"),

        "parent_net_income_ttm": Decimal("90"),

        "noncontrolling_net_income_ttm": Decimal("10")

    }

    result = calculate_company_indicators(sample)

    assert result["liq_corrente"] == Decimal("2")

    assert result["margem_bruta"] == Decimal("0.4")

    assert result["margem_ebit"] == Decimal("0.2")

    assert result["margem_liquida"] == Decimal("0.1")

    assert result["balance_residual"] == 0

    assert result["income_residual"] == 0

    assert result["publication_allowed"] is False

    sample["net_income_status"] = "INCONSISTENT"

    rejected = calculate_company_indicators(sample)

    assert rejected["margem_liquida"] is None

    assert rejected["roe_closing_equity_proxy"] is None

    assert rejected["liq_corrente"] == Decimal("2")

    sample["balance_status"] = "INCONSISTENT"

    rejected = calculate_company_indicators(sample)

    assert rejected["liq_corrente"] is None

    fii = calculate_fii_indicators({

        "cnpj": "00000000000000",

        "net_equity": Decimal("1000000"),

        "units_issued": Decimal("10000"),

        "book_value_per_unit": Decimal("100")

    })

    assert fii["book_value_status"] == "VALID"

    accepted, rejected = filter_ticker_candidates({

        "PETR4": {"33000167000101"},

        "0000": {"1", "2"},

        "TEST3": {"1", "2"}

    })

    assert "PETR4" in accepted

    assert rejected["0000"] == "INVALID_SYMBOL"

    assert rejected["TEST3"] == "AMBIGUOUS_IDENTITY"

    print("[CVM INDICATORS UNIT TESTS] SUCCESS")


# ============================================
# INTEGRATION TEST
# ============================================

def test_integration():

    test_indicators()

    year = datetime.now(timezone.utc).year

    companies = build_company_fundamentals(year)

    fiis = build_fii_fundamentals(year)

    candidates = build_ticker_candidates(year)

    tickers, rejected = filter_ticker_candidates(
        candidates
    )

    if not companies or not fiis or not tickers:

        raise RuntimeError(
            "Empty financial dataset"
        )

    company_indicators = {

        cnpj: calculate_company_indicators(record)

        for cnpj, record in companies.items()

    }

    fii_indicators = {

        cnpj: calculate_fii_indicators(record)

        for cnpj, record in fiis.items()

    }

    metrics = (

        "liq_corrente",

        "margem_bruta",

        "margem_ebit",

        "margem_liquida",

        "roe_closing_equity_proxy",

        "roa_closing_assets_proxy"

    )

    coverage = {

        metric: sum(

            record.get(metric) is not None

            for record in company_indicators.values()

        )

        for metric in metrics

    }

    fii_quality = Counter(

        record["book_value_status"]

        for record in fii_indicators.values()

    )

    matched_tickers = sum(

        cnpj in company_indicators

        for cnpj in tickers.values()

    )

    summary = {

        "companies": len(companies),

        "companies_with_valid_balance_and_income": sum(

            record.get("balance_status") == "VALID"

            and record.get("net_income_status") == "VALID"

            for record in companies.values()

        ),

        "indicator_coverage": coverage,

        "ticker_candidates": len(tickers),

        "matched_ticker_candidates": matched_tickers,

        "rejected_tickers": rejected,

        "fiis": len(fiis),

        "fii_book_value_quality": dict(fii_quality),

        "database_writes": 0,

        "publication_enabled": False

    }

    print(

        "[CVM INDICATORS SUMMARY]",

        json.dumps(
            summary,
            indent=2,
            ensure_ascii=False
        )

    )

    for ticker in ("PETR4", "VALE3", "WEGE3"):

        cnpj = tickers.get(ticker)

        record = company_indicators.get(cnpj)

        if record is None:

            raise RuntimeError(
                f"Missing pilot company: {ticker}"
            )

        if (

            record["balance_status"] != "VALID"

            or record["net_income_status"] != "VALID"

        ):

            raise RuntimeError(
                f"Invalid pilot company: {ticker}"
            )

        print(

            "[CVM INDICATOR SAMPLE]",

            ticker,

            json.dumps(
                record,
                default=str,
                ensure_ascii=False
            )

        )

    report_inconsistencies(companies)

    if (
        coverage["margem_liquida"] == 0
        or fii_quality["VALID"] == 0
    ):

        raise RuntimeError(
            "No valid financial indicators"
        )

    print("[CVM INDICATORS INTEGRATION] SUCCESS")


if __name__ == "__main__":

    logging.basicConfig(

        level=logging.INFO,

        format="%(levelname)s:%(message)s"

    )

    test_integration()
