#!/usr/bin/env python3
"""Download all FSC corporate financial records into one UTF-8 CSV file."""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import json
import math
import os
import time
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parent.parent
BASE_URL = "https://apis.data.go.kr/1160100/service/GetFinaStatInfoService_V2"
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
            PROJECT_ROOT
            / "data"
            / "exports"
            / "financial_info"
            / "금융위원회_기업_재무정보.csv"
        ),
    )
    parser.add_argument("--page-size", type=int, default=DEFAULT_PAGE_SIZE)
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    return parser.parse_args()


def service_key() -> str:
    load_dotenv(PROJECT_ROOT / ".env")
    value = os.getenv("API_SERVICE_KEY", "").strip()
    if not value:
        raise RuntimeError("API_SERVICE_KEY is missing from .env")
    return value


def normalize_items(value: Any) -> list[dict[str, Any]]:
    if not value:
        return []
    if isinstance(value, dict) and "item" in value:
        value = value["item"]
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    return []


def fetch_page(
    operation: str,
    page_no: int,
    page_size: int,
    key: str,
    max_retries: int = 5,
) -> tuple[int, int, list[dict[str, Any]]]:
    url = f"{BASE_URL}/{operation}"
    params = {
        "serviceKey": key,
        "pageNo": page_no,
        "numOfRows": page_size,
        "resultType": "json",
    }
    for attempt in range(1, max_retries + 1):
        try:
            response = requests.get(url, params=params, timeout=60)
            response.raise_for_status()
            payload = response.json().get("response", {})
            header = payload.get("header", {})
            if str(header.get("resultCode")) != "00":
                raise RuntimeError(
                    f"{operation} page {page_no}: "
                    f"{header.get('resultCode')} {header.get('resultMsg')}"
                )
            body = payload.get("body", {})
            total_count = int(body.get("totalCount") or 0)
            return page_no, total_count, normalize_items(body.get("items"))
        except (requests.RequestException, ValueError, TypeError, json.JSONDecodeError) as exc:
            if attempt == max_retries:
                raise RuntimeError(
                    f"{operation} page {page_no} failed after {max_retries} attempts"
                ) from exc
            time.sleep(min(2 ** (attempt - 1), 8))
    raise AssertionError("unreachable")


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
    _, total_count, first_rows = fetch_page(operation, 1, page_size, key)
    total_pages = math.ceil(total_count / page_size)
    for item in first_rows:
        writer.writerow(csv_row(statement_type, item))
    written = len(first_rows)
    print(
        f"{statement_type}: total={total_count:,}, pages={total_pages:,}, "
        f"saved={written:,}",
        flush=True,
    )

    page_numbers = list(range(2, total_pages + 1))
    wave_size = workers * 3
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        for start in range(0, len(page_numbers), wave_size):
            wave = page_numbers[start : start + wave_size]
            futures = [
                executor.submit(fetch_page, operation, page, page_size, key)
                for page in wave
            ]
            for future in concurrent.futures.as_completed(futures):
                _, response_total, rows = future.result()
                if response_total != total_count:
                    raise RuntimeError(
                        f"{operation}: totalCount changed from {total_count} to {response_total}"
                    )
                for item in rows:
                    writer.writerow(csv_row(statement_type, item))
                written += len(rows)
            completed_pages = min(start + len(wave) + 1, total_pages)
            wave_number = start // wave_size + 1
            if wave_number % 2 == 0 or completed_pages == total_pages:
                print(
                    f"{statement_type}: pages={completed_pages:,}/{total_pages:,}, "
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

    key = service_key()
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
