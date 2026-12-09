
"""
SCOPE3 - CVM Fundamental Data Engine
Accounting normalization, TTM and quality validation.
No production database writes.
"""

import logging
import re
import json
import unicodedata

from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

from .cvm_extractor import (
    open_archive,
    read_csv_rows,
    parse_reference_date
)

logger = logging.getLogger(__name__)

ACCOUNT_CODES = {
    "BPA": {
        "1": "total_assets",
        "1.01": "current_assets",
        "1.01.01": "cash_and_equivalents"
    },
    "BPP": {
        "2.01": "current_liabilities",
        "2.02": "noncurrent_liabilities",
        "2.03": "total_equity",
        "2.03.01": "share_capital",
        "2.03.09": "noncontrolling_equity"
    },
    "DRE": {
        "3.01": "revenue",
        "3.03": "gross_profit",
        "3.05": "ebit_reported",
        "3.11": "consolidated_net_income",
        "3.11.01": "parent_net_income",
        "3.11.02": "noncontrolling_net_income"
    }
}


def normalize_text(value):
    value = str(value or "").strip().upper()

    return "".join(
        char for char in unicodedata.normalize("NFKD", value)
        if not unicodedata.combining(char)
    )


def normalize_cnpj(value):
    digits = re.sub(r"\D", "", str(value or ""))
    return digits if len(digits) == 14 else None


def decimal_value(value):
    if value is None:
        return None

    value = str(value).strip()

    if not value or ("," in value and "." in value):
        return None

    try:
        number = Decimal(value.replace(",", "."))
        return number if number.is_finite() else None
    except InvalidOperation:
        return None


def document_version(value):
    try:
        number = int(str(value).strip())
        return number if number >= 1 else None
    except (TypeError, ValueError):
        return None


def monetary_value(row):
    currency = normalize_text(row.get("MOEDA"))

    if currency not in ("REAL", "REAIS", "BRL", "R$"):
        return None

    factors = {
        "UNIDADE": Decimal("1"),
        "MIL": Decimal("1000"),
        "MILHAO": Decimal("1000000")
    }

    scale = factors.get(
        normalize_text(row.get("ESCALA_MOEDA"))
    )

    value = decimal_value(row.get("VL_CONTA"))

    if scale is None or value is None:
        return None

    return value * scale


# ============================================
# OFFICIAL FINANCIAL STATEMENTS
# ============================================

def load_financial_statements(source, year):
    documents = {}
    latest_versions = {}

    with open_archive(source, year) as archive:
        for statement, accounts in ACCOUNT_CODES.items():

            marker = f"_{statement.lower()}_con_"

            members = [
                name for name in archive.namelist()
                if marker in name.lower()
                and name.lower().endswith(".csv")
            ]

            if len(members) != 1:
                raise RuntimeError(
                    f"Unexpected CSV structure: "
                    f"{source}/{statement}/{year}"
                )

            for row in read_csv_rows(archive, members[0]):

                cnpj = normalize_cnpj(row.get("CNPJ_CIA"))
                reference = parse_reference_date(row.get("DT_REFER"))
                version = document_version(row.get("VERSAO"))

                if not cnpj or reference is None or version is None:
                    continue

                document_key = (cnpj, reference)

                latest_versions[document_key] = max(
                    version,
                    latest_versions.get(document_key, 0)
                )

                account = row.get("CD_CONTA")

                if account not in accounts:
                    continue

                period_end = parse_reference_date(
                    row.get("DT_FIM_EXERC")
                )

                period_start = parse_reference_date(
                    row.get("DT_INI_EXERC")
                )

                order = normalize_text(row.get("ORDEM_EXERC"))

                if period_end is None:
                    continue

                if order not in ("ULTIMO", "PENULTIMO"):
                    continue

                value = monetary_value(row)

                if value is None:
                    continue

                key = (cnpj, reference, version)

                document = documents.setdefault(
                    key,
                    {
                        "name": row.get("DENOM_CIA"),
                        "values": {},
                        "conflicts": set()
                    }
                )

                metric_key = (
                    statement,
                    accounts[account],
                    period_start,
                    period_end,
                    order
                )

                values = document["values"]

                if metric_key in values and values[metric_key] != value:
                    document["conflicts"].add(metric_key)
                else:
                    values[metric_key] = value

    result = {}

    for key, version in latest_versions.items():
        cnpj, reference = key

        document = documents.get(
            (cnpj, reference, version),
            {
                "name": None,
                "values": {},
                "conflicts": set()
            }
        )

        for conflict in document["conflicts"]:
            document["values"].pop(conflict, None)

        result[key] = {
            "source": source,
            "version": version,
            "name": document["name"],
            "values": document["values"]
        }

    logger.info(
        "[CVM FUNDAMENTALS] source=%s year=%s documents=%s",
        source, year, len(result)
    )

    return result


def get_balance_value(document, statement, metric, reference):
    return document["values"].get(
        (statement, metric, None, reference, "ULTIMO")
    )


def get_income_value(
    document, metric, start, end, order="ULTIMO"
):
    if document is None:
        return None

    return document["values"].get(
        ("DRE", metric, start, end, order)
    )


# ============================================
# TRAILING TWELVE MONTHS
# ============================================

def calculate_ttm(metric, reference, quarterly, annual):

    if (reference.month, reference.day) not in (
        (3, 31), (6, 30), (9, 30)
    ):
        return None

    year = reference.year

    annual_value = get_income_value(
        annual, metric,
        date(year - 1, 1, 1),
        date(year - 1, 12, 31)
    )

    current_ytd = get_income_value(
        quarterly, metric,
        date(year, 1, 1),
        reference
    )

    previous_ytd = get_income_value(
        quarterly, metric,
        date(year - 1, 1, 1),
        reference.replace(year=year - 1),
        "PENULTIMO"
    )

    if any(
        value is None
        for value in (
            annual_value, current_ytd, previous_ytd
        )
    ):
        return None

    return annual_value + current_ytd - previous_ytd


# ============================================
# ACCOUNTING QUALITY ENGINE
# ============================================

def calculate_parent_equity(total_equity, noncontrolling_equity):

    if total_equity is None or noncontrolling_equity is None:
        return None

    return total_equity - noncontrolling_equity


def validate_balance(record):

    fields = (
        "total_assets",
        "current_liabilities",
        "noncurrent_liabilities",
        "total_equity"
    )

    values = [record.get(field) for field in fields]

    if any(value is None for value in values):
        return "INCOMPLETE"

    assets, current, noncurrent, equity = values

    difference = abs(
        assets - current - noncurrent - equity
    )

    # Engineering tolerance for rounding.
    tolerance = max(
        Decimal("2000"),
        abs(assets) * Decimal("0.00001")
    )

    if difference > tolerance:
        return "INCONSISTENT"

    return "VALID"


def validate_net_income(record):

    total = record.get("consolidated_net_income_ttm")
    parent = record.get("parent_net_income_ttm")
    minority = record.get("noncontrolling_net_income_ttm")

    if any(value is None for value in (total, parent, minority)):
        return "INCOMPLETE"

    difference = abs(total - parent - minority)

    tolerance = max(
        Decimal("6000"),
        abs(total) * Decimal("0.00001")
    )

    return "VALID" if difference <= tolerance else "INCONSISTENT"


# ============================================
# COMPANY FUNDAMENTALS
# ============================================

def build_company_fundamentals(year):

    annual = load_financial_statements("dfp", year - 1)
    quarterly = load_financial_statements("itr", year)

    all_documents = dict(annual)
    all_documents.update(quarterly)

    latest = {}

    for cnpj, reference in all_documents:
        if cnpj not in latest or reference > latest[cnpj]:
            latest[cnpj] = reference

    records = {}

    for cnpj, reference in latest.items():

        document = all_documents[(cnpj, reference)]

        previous_annual = annual.get(
            (cnpj, date(reference.year - 1, 12, 31))
        )

        record = {
            "cnpj": cnpj,
            "company": document["name"],
            "fundamentals_as_of": reference.isoformat(),
            "fundamentals_source": "CVM_" + document["source"].upper(),
            "document_version": document["version"]
        }

        for statement in ("BPA", "BPP"):
            for metric in ACCOUNT_CODES[statement].values():

                record[metric] = get_balance_value(
                    document, statement, metric, reference
                )

        record["parent_equity"] = calculate_parent_equity(
            record.get("total_equity"),
            record.get("noncontrolling_equity")
        )

        for metric in ACCOUNT_CODES["DRE"].values():

            if document["source"] == "itr":

                value = calculate_ttm(
                    metric, reference, document, previous_annual
                )

            elif (reference.month, reference.day) == (12, 31):

                value = get_income_value(
                    document,
                    metric,
                    date(reference.year, 1, 1),
                    reference
                )

            else:
                value = None

            record[metric + "_ttm"] = value

        record["balance_status"] = validate_balance(record)

        record["net_income_status"] = validate_net_income(record)

        records[cnpj] = record

    return records


# ============================================
# TICKER IDENTIFICATION
# ============================================

def build_ticker_candidates(year):

    latest = {}
    candidates = defaultdict(set)

    with open_archive("fca", year) as archive:

        members = [
            name for name in archive.namelist()
            if "valor_mobiliario" in name.lower()
            and name.lower().endswith(".csv")
        ]

        if len(members) != 1:
            raise RuntimeError("Unexpected FCA file structure")

        member = members[0]

        for row in read_csv_rows(archive, member):

            cnpj = normalize_cnpj(row.get("CNPJ_Companhia"))
            reference = parse_reference_date(
                row.get("Data_Referencia")
            )
            version = document_version(row.get("Versao"))

            if not cnpj or reference is None or version is None:
                continue

            key = (reference, version)

            if cnpj not in latest or key > latest[cnpj]:
                latest[cnpj] = key

        for row in read_csv_rows(archive, member):

            cnpj = normalize_cnpj(row.get("CNPJ_Companhia"))
            reference = parse_reference_date(
                row.get("Data_Referencia")
            )
            version = document_version(row.get("Versao"))

            if not cnpj or reference is None or version is None:
                continue

            if latest.get(cnpj) != (reference, version):
                continue

            ticker = str(
                row.get("Codigo_Negociacao") or ""
            ).strip().upper()

            if not re.fullmatch(r"[A-Z0-9]{4,20}", ticker):
                continue

            candidates[ticker].add(cnpj)

    return candidates


# ============================================
# FII FUNDAMENTALS
# ============================================

def build_fii_fundamentals(year):

    records = {}
    latest = {}
    conflicts = set()

    with open_archive("fii", year) as archive:

        members = [
            name for name in archive.namelist()
            if "_complemento_" in name.lower()
            and name.lower().endswith(".csv")
        ]

        if len(members) != 1:
            raise RuntimeError("Unexpected FII file structure")

        for row in read_csv_rows(archive, members[0]):

            cnpj = normalize_cnpj(row.get("CNPJ_Fundo_Classe"))

            reference = parse_reference_date(
                row.get("Data_Referencia")
            )

            version = document_version(row.get("Versao"))

            if not cnpj or reference is None or version is None:
                continue

            key = (reference, version)

            if cnpj in latest and key < latest[cnpj]:
                continue

            record = {
                "cnpj": cnpj,
                "fundamentals_source": "CVM_FII",
                "fundamentals_as_of": reference.isoformat(),
                "document_version": version,
                "net_equity": decimal_value(
                    row.get("Patrimonio_Liquido")
                ),
                "units_issued": decimal_value(
                    row.get("Cotas_Emitidas")
                ),
                "book_value_per_unit": decimal_value(
                    row.get("Valor_Patrimonial_Cotas")
                ),
                "investors": decimal_value(
                    row.get("Total_Numero_Cotistas")
                ),
                "monthly_dy_raw": decimal_value(
                    row.get("Percentual_Dividend_Yield_Mes")
                )
            }

            if latest.get(cnpj) == key:

                if records[cnpj] != record:
                    conflicts.add(cnpj)

            else:
                conflicts.discard(cnpj)

            latest[cnpj] = key
            records[cnpj] = record

    for cnpj in conflicts:
        records.pop(cnpj, None)

    return records


# ============================================
# ACCOUNTING UNIT TESTS
# ============================================

def test_accounting_rules():

    assert calculate_parent_equity(
        Decimal("1000"), Decimal("100")
    ) == Decimal("900")

    assert calculate_parent_equity(
        Decimal("1000"), None
    ) is None

    assert calculate_parent_equity(
        Decimal("1000"), Decimal("0")
    ) == Decimal("1000")

    example = {
        "total_assets": Decimal("1000000"),
        "current_liabilities": Decimal("200000"),
        "noncurrent_liabilities": Decimal("300000"),
        "total_equity": Decimal("500000")
    }

    assert validate_balance(example) == "VALID"

    example["total_equity"] = Decimal("400000")

    assert validate_balance(example) == "INCONSISTENT"

    example["total_equity"] = None

    assert validate_balance(example) == "INCOMPLETE"

    assert ACCOUNT_CODES["BPP"]["2.03.01"] == "share_capital"

    assert ACCOUNT_CODES["BPP"]["2.03.09"] == "noncontrolling_equity"

    print("[CVM ACCOUNTING TESTS] SUCCESS")


# ============================================
# INTEGRATION TEST
# ============================================

def test_fundamentals():

    test_accounting_rules()

    year = datetime.now(timezone.utc).year

    companies = build_company_fundamentals(year)
    tickers = build_ticker_candidates(year)
    fiis = build_fii_fundamentals(year)

    if not companies or not tickers or not fiis:
        raise RuntimeError("Empty fundamentals dataset")

    company_coverage = {
        metric: sum(
            record.get(metric) is not None
            for record in companies.values()
        )
        for metric in (
            "total_assets",
            "share_capital",
            "total_equity",
            "noncontrolling_equity",
            "parent_equity",
            "revenue_ttm",
            "ebit_reported_ttm",
            "parent_net_income_ttm"
        )
    }

    balance_quality = {
        status: sum(
            record["balance_status"] == status
            for record in companies.values()
        )
        for status in ("VALID", "INCOMPLETE", "INCONSISTENT")
    }

    net_income_quality = {
        status: sum(
            record["net_income_status"] == status
            for record in companies.values()
        )
        for status in ("VALID", "INCOMPLETE", "INCONSISTENT")
    }

    ambiguous = sorted(
        ticker
        for ticker, matches in tickers.items()
        if len(matches) != 1
    )

    fii_coverage = sum(
        record["book_value_per_unit"] is not None
        and record["book_value_per_unit"] > 0
        for record in fiis.values()
    )

    result = {
        "companies": len(companies),
        "ticker_candidates": len(tickers),
        "ambiguous_tickers": len(ambiguous),
        "ambiguous_ticker_symbols": ambiguous,
        "company_coverage": company_coverage,
        "balance_quality": balance_quality,
        "net_income_quality": net_income_quality,
        "fiis": len(fiis),
        "fiis_with_positive_book_value": fii_coverage,
        "database_writes": 0
    }

    print(
        "[CVM FUNDAMENTALS SUMMARY]",
        json.dumps(result, indent=2)
    )

    for ticker in ("PETR4", "VALE3", "WEGE3"):

        matches = tickers.get(ticker, set())

        if len(matches) != 1:
            raise RuntimeError(
                f"Pilot identity unresolved: {ticker}"
            )

        cnpj = next(iter(matches))
        record = companies.get(cnpj)

        if record is None:
            raise RuntimeError(
                f"Pilot fundamentals unavailable: {ticker}"
            )

        print(
            "[CVM SAMPLE]",
            ticker,
            json.dumps(
                record,
                default=str,
                ensure_ascii=False
            )
        )

        if record["parent_equity"] is None:
            raise RuntimeError(
                f"Pilot parent equity unavailable: {ticker}"
            )

        if record["balance_status"] != "VALID":
            raise RuntimeError(
                f"Pilot balance validation failed: {ticker}"
            )

    if (
        company_coverage["parent_equity"] == 0
        or company_coverage["parent_net_income_ttm"] == 0
        or balance_quality["VALID"] == 0
        or fii_coverage == 0
    ):
        raise RuntimeError("Required accounting metrics not found")


if __name__ == "__main__":

    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s:%(message)s"
    )

    test_fundamentals()
