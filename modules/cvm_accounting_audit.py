
"""
SCOPE3 - CVM Accounting Audit
Inspect original financial statement account mappings.
No database writes.
"""

import json
import logging

from datetime import datetime, timezone

from .cvm_extractor import (
    open_archive,
    read_csv_rows,
    parse_reference_date
)

from .cvm_fundamentals import (
    normalize_cnpj,
    document_version,
    monetary_value,
    normalize_text
)


SAMPLES = {
    "60872504000123": "ITAU",
    "60746948000112": "BRADESCO",
    "00000000000191": "BANCO DO BRASIL",
    "43776517000180": "SABESP",
    "07859971000130": "TAESA",
    "71673990000177": "NATURA",
    "33000167000101": "PETROBRAS"
}


def audit_dataset(source, year):

    documents = {}

    with open_archive(source, year) as archive:

        for statement in ("BPA", "BPP", "DRE"):

            marker = f"_{statement.lower()}_con_"

            members = [
                name for name in archive.namelist()
                if marker in name.lower()
                and name.lower().endswith(".csv")
            ]

            if len(members) != 1:
                raise RuntimeError(
                    f"Invalid structure: {source}/{statement}"
                )

            for row in read_csv_rows(archive, members[0]):

                cnpj = normalize_cnpj(
                    row.get("CNPJ_CIA")
                )

                if cnpj not in SAMPLES:
                    continue

                reference = parse_reference_date(
                    row.get("DT_REFER")
                )

                version = document_version(
                    row.get("VERSAO")
                )

                if reference is None or version is None:
                    continue

                key = (
                    cnpj,
                    statement,
                    reference,
                    version
                )

                records = documents.setdefault(key, [])

                code = str(
                    row.get("CD_CONTA") or ""
                ).strip()

                description = str(
                    row.get("DS_CONTA") or ""
                )

                label = normalize_text(description)

                if statement == "BPA":

                    selected = code == "1"

                elif statement == "BPP":

                    selected = (
                        code.count(".") <= 1
                        or "CONTROLADOR" in label
                    )

                else:

                    selected = (
                        code.count(".") <= 1
                        or "CONTROLADOR" in label
                        or code.startswith("3.11.")
                    )

                if not selected:
                    continue

                records.append({
                    "code": code,
                    "description": description,
                    "start": row.get("DT_INI_EXERC"),
                    "end": row.get("DT_FIM_EXERC"),
                    "order": row.get("ORDEM_EXERC"),
                    "currency": row.get("MOEDA"),
                    "scale": row.get("ESCALA_MOEDA"),
                    "raw_value": row.get("VL_CONTA"),
                    "value_brl": monetary_value(row)
                })

    latest = {}

    for cnpj, statement, reference, version in documents:

        key = (cnpj, statement)

        candidate = (reference, version)

        if key not in latest or candidate > latest[key]:
            latest[key] = candidate

    if not latest:
        raise RuntimeError("No audit documents found")

    for (cnpj, statement), (reference, version) in sorted(
        latest.items()
    ):

        rows = documents[
            (cnpj, statement, reference, version)
        ]

        print(
            "[CVM AUDIT DOCUMENT]",
            SAMPLES[cnpj],
            source,
            statement,
            reference,
            f"version={version}"
        )

        for row in rows:

            print(
                "[CVM AUDIT ACCOUNT]",
                json.dumps(
                    row,
                    default=str,
                    ensure_ascii=False
                )
            )

    print(
        "[CVM AUDIT COMPLETE]",
        source,
        year,
        f"documents={len(latest)}"
    )


def main():

    year = datetime.now(timezone.utc).year

    audit_dataset("dfp", year - 1)

    audit_dataset("itr", year)

    print("[CVM ACCOUNTING AUDIT] SUCCESS")


if __name__ == "__main__":

    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s:%(message)s"
    )

    main()
