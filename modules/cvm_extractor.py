
"""
SCOPE3 - CVM Data Extractor
Official Brazilian financial statements
and real estate fund reports.
"""

import csv
import io
import logging
import tempfile
import zipfile

from contextlib import contextmanager
from datetime import datetime, timezone, date
from pathlib import PurePosixPath

import requests


logger = logging.getLogger(__name__)

CVM_BASE_URL = "https://dados.cvm.gov.br/dados"

MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024

SOURCES = {

    "itr": (
        "CIA_ABERTA/DOC/ITR/DADOS",
        "itr_cia_aberta"
    ),

    "dfp": (
        "CIA_ABERTA/DOC/DFP/DADOS",
        "dfp_cia_aberta"
    ),

    "fca": (
        "CIA_ABERTA/DOC/FCA/DADOS",
        "fca_cia_aberta"
    ),

    "fii": (
        "FII/DOC/INF_MENSAL/DADOS",
        "inf_mensal_fii"
    )

}


class CVMError(RuntimeError):
    """Official CVM integration failure."""
    pass


# ============================================
# OFFICIAL DATA SOURCES
# ============================================

def get_source_url(source, year):

    if source not in SOURCES:
        raise CVMError("Invalid CVM source")

    current_year = datetime.now(
        timezone.utc
    ).year

    if not isinstance(year, int):
        raise CVMError("Invalid year")

    if year < 2016 or year > current_year:
        raise CVMError("Unsupported year")

    directory, filename = SOURCES[source]

    return (
        f"{CVM_BASE_URL}/{directory}/"
        f"{filename}_{year}.zip"
    )


# ============================================
# CONTROLLED ZIP DOWNLOAD
# ============================================

@contextmanager
def open_archive(source, year):

    url = get_source_url(source, year)

    logger.info(
        "[CVM] Downloading %s year=%s",
        source,
        year
    )

    with tempfile.TemporaryFile() as file:

        downloaded = 0

        try:

            with requests.get(

                url,

                headers={
                    "User-Agent": "SCOPE3/2.0",
                    "Accept": "application/zip"
                },

                stream=True,

                timeout=(15, 60)

            ) as response:

                response.raise_for_status()

                for chunk in response.iter_content(
                    chunk_size=1024 * 1024
                ):

                    if not chunk:
                        continue

                    downloaded += len(chunk)

                    if downloaded > MAX_DOWNLOAD_BYTES:

                        raise CVMError(
                            "CVM download size exceeded"
                        )

                    file.write(chunk)

        except requests.RequestException as exc:

            raise CVMError(
                f"CVM download failed: {type(exc).__name__}"
            ) from None

        file.seek(0)

        if not zipfile.is_zipfile(file):

            raise CVMError(
                "CVM response is not a valid ZIP archive"
            )

        file.seek(0)

        logger.info(
            "[CVM] Download complete: %.2f MB",
            downloaded / (1024 * 1024)
        )

        with zipfile.ZipFile(file) as archive:

            yield archive


# ============================================
# CSV STREAMING
# ============================================

def read_csv_rows(archive, member):

    if member not in archive.namelist():

        raise CVMError(
            "CSV member not found"
        )

    if not member.lower().endswith(".csv"):

        raise CVMError(
            "Invalid CSV member"
        )

    with archive.open(member) as raw:

        with io.TextIOWrapper(

            raw,

            encoding="latin-1",

            newline=""

        ) as decoded:

            reader = csv.DictReader(
                decoded,
                delimiter=";"
            )

            for row in reader:

                yield row


# ============================================
# REFERENCE DATE VALIDATION
# ============================================

def parse_reference_date(value):

    if not value:
        return None

    value = str(value).strip()

    try:

        parsed = date.fromisoformat(
            value[:10]
        )

        if parsed > datetime.now(
            timezone.utc
        ).date():

            return None

        return parsed

    except ValueError:

        return None


# ============================================
# FILE INSPECTION
# ============================================

def inspect_csv(archive, member):

    columns = []
    records = 0
    latest_reference = None

    reference_fields = {

        "DT_REFER",

        "DT_FIM_EXERC",

        "DATA_REFERENCIA",

        "DT_REFERENCIA"

    }

    for row in read_csv_rows(
        archive,
        member
    ):

        if not columns:

            columns = list(row.keys())

        records += 1

        for key, value in row.items():

            if not key:
                continue

            if key.strip().upper() not in reference_fields:
                continue

            parsed = parse_reference_date(
                value
            )

            if parsed is None:
                continue

            if (
                latest_reference is None
                or parsed > latest_reference
            ):

                latest_reference = parsed

    result = {

        "file": PurePosixPath(member).name,

        "records": records,

        "columns": columns,

        "latest_reference": (
            latest_reference.isoformat()
            if latest_reference
            else None
        )

    }

    logger.info(

        "[CVM] file=%s records=%s latest_reference=%s",

        result["file"],

        result["records"],

        result["latest_reference"]

    )

    logger.info(

        "[CVM] columns=%s",

        ", ".join(
            str(column)
            for column in columns
        )

    )

    return result


# ============================================
# DATASET VALIDATION
# ============================================

def inspect_dataset(source, year):

    result = {

        "source": source,

        "year": year,

        "files": [],

        "records": 0

    }

    with open_archive(
        source,
        year
    ) as archive:

        members = [

            member

            for member in archive.namelist()

            if member.lower().endswith(".csv")

        ]

        if not members:

            raise CVMError(
                "No CSV files found in archive"
            )

        logger.info(

            "[CVM] %s contains %s CSV files",

            source,

            len(members)

        )

        for member in members:

            name = PurePosixPath(
                member
            ).name.lower()

            # Prioritize consolidated statements.
            if source in ("itr", "dfp"):

                selected = any(

                    marker in name

                    for marker in (

                        "_dre_con_",

                        "_bpa_con_",

                        "_bpp_con_",

                        "_composicao_capital_"

                    )

                )

                if not selected:
                    continue

            elif source == "fca":

                if "valor_mobiliario" not in name:
                    continue

            info = inspect_csv(

                archive,

                member

            )

            result["files"].append(
                info
            )

            result["records"] += info[
                "records"
            ]

    if not result["files"]:

        raise CVMError(
            "Expected financial CSV files not found"
        )

    if result["records"] <= 0:

        raise CVMError(
            "No financial records returned"
        )

    result["status"] = "SUCCESS"

    logger.info(

        "[CVM] source=%s year=%s "
        "files=%s records=%s status=SUCCESS",

        source,

        year,

        len(result["files"]),

        result["records"]

    )

    return result


# ============================================
# INTEGRATION TEST
# ============================================

def test_cvm():

    year = datetime.now(
        timezone.utc
    ).year

    datasets = [

        ("fca", year),

        ("itr", year),

        ("dfp", year - 1),

        ("fii", year)

    ]

    results = {}

    for source, reference_year in datasets:

        try:

            data = inspect_dataset(

                source,

                reference_year

            )

            results[source] = {

                "status": "SUCCESS",

                "year": reference_year,

                "files": len(
                    data["files"]
                ),

                "records": data["records"]

            }

        except Exception as exc:

            results[source] = {

                "status": "ERROR",

                "year": reference_year,

                "message": str(exc)

            }

            logger.error(

                "[CVM] %s failed: %s",

                source,

                str(exc)

            )

    return results


if __name__ == "__main__":

    logging.basicConfig(

        level=logging.INFO,

        format="%(levelname)s:%(message)s"

    )

    results = test_cvm()

    print("\n[CVM TEST RESULTS]")

    for source, result in results.items():

        print(source, result)

    if any(

        result["status"] != "SUCCESS"

        for result in results.values()

    ):

        raise SystemExit(1)
