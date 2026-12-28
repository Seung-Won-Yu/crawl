#!/usr/bin/env python3
"""Download all FSC corporate financial records into one UTF-8 CSV file."""

from __future__ import annotations

import argparse
import csv
import math
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ax_db_updater import public_api
from common import config

DEFAULT_PAGE_SIZE = 5000
DEFAULT_WORKERS = 4

OPERATIONS = {
    "getSummFinaStat_V2": "summary",
    "getBs_V2": "balance_sheet",
    "getIncoStat_V2": "income_statement",
}

CSV_COLUMNS = (
    "statement_type",
    "basDt",
    "crno",
    "bizYear",
    "fnclDcd",
    "fnclDcdNm",
    "acitId",
    "acitNm",
    "enpSaleAmt",
    "enpBzopPft",
    "iclsPalClcAmt",
    "enpCrtmNpf",
    "enpTastAmt",
    "enpTdbtAmt",
    "enpTcptAmt",
    "enpCptlAmt",
    "fnclDebtRto",
    "thqrAcitAmt",
    "crtmAcitAmt",
    "lsqtAcitAmt",
    "pvtrAcitAmt",
    "bpvtrAcitAmt",
    "curCd",
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=(
            config.DATA_DIR
            / "exports"
            / "financial_info"
            / "금융위원회_기업_재무정보.csv"
        ),
    )
    parser.add_argument("--page-size", type=int, default=DEFAULT_PAGE_SIZE)
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    return parser.parse_args()


def csv_row(statement_type: str, item: dict[str, Any]) -> dict[str, Any]:
    row = {column: item.get(column, "") for column in CSV_COLUMNS}
    row["statement_type"] = statement_type
    return row


def download_operation(
    writer: csv.DictWriter,
    operation: str,
    statement_type: str,
    page_size: int,
    workers: int,
    key: str,
) -> int:
    url = f"{public_api.FINANCE_BASE_URL}/{operation}"

    def fetch(page: int):
        return public_api.fetch_page(url, key, page, page_size)

    _, total_count, first_rows = fetch(1)
    total_pages = math.ceil(total_count / page_size)
    writer.writerows(csv_row(statement_type, item) for item in first_rows)
    written = len(first_rows)
    print(f"{statement_type}: total={total_count:,}, pages={total_pages:,}", flush=True)

    results = public_api.run_bounded(fetch, range(2, total_pages + 1), workers)
    for completed, (page, response_total, rows) in enumerate(results, start=2):
        if response_total != total_count:
            raise RuntimeError(
                f"{operation} {page}페이지: 받는 도중 전체 건수가 {total_count:,}에서 "
                f"{response_total:,}(으)로 바뀌었습니다. 다시 실행하세요."
            )
        writer.writerows(csv_row(statement_type, item) for item in rows)
        written += len(rows)
        if completed % 20 == 0 or completed == total_pages:
            print(
                f"{statement_type}: pages={completed:,}/{total_pages:,}, "
                f"saved={written:,}/{total_count:,}",
                flush=True,
            )

    if written != total_count:
        raise RuntimeError(
            f"{operation}: saved row mismatch, expected={total_count}, actual={written}"
        )
    return written


def main() -> int:
    args = parse_args()
    if args.page_size <= 0 or args.page_size > 9999:
        raise SystemExit("--page-size must be between 1 and 9999")
    if args.workers <= 0:
        raise SystemExit("--workers must be greater than 0")

    key = config.service_key()
    output_path = args.output.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = output_path.with_suffix(output_path.suffix + ".part")
    counts: dict[str, int] = {}

    try:
        with part_path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
            writer.writeheader()
            for operation, statement_type in OPERATIONS.items():
                counts[statement_type] = download_operation(
                    writer,
                    operation,
                    statement_type,
                    args.page_size,
                    args.workers,
                    key,
                )
        part_path.replace(output_path)
    except Exception:
        print(f"incomplete output kept at: {part_path}")
        raise

    print(f"saved={output_path}")
    print(f"rows={sum(counts.values()):,}")
    for name, count in counts.items():
        print(f"{name}={count:,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
