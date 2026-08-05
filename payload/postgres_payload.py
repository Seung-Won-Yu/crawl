#!/usr/bin/env python3
"""Convert a completed Saramin-only run into PostgreSQL table-shaped JSONL files."""

from __future__ import annotations

import argparse
import csv
import json
import re
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from . import contact_quality


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT = PROJECT_ROOT / "data" / "input" / "company_ext1_work.csv"
DEFAULT_RUN_DIR = PROJECT_ROOT / "data" / "pipeline_runs" / "saramin_only_full_002"
VALID_STATUSES = {"success", "check", "failed"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Convert db_payload JSON files to COMPANIES and CONTACTS JSONL rows."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--run-dir", type=Path, default=DEFAULT_RUN_DIR)
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Defaults to <run-dir>/postgresql_payload.",
    )
    return parser.parse_args()


def digits(value: Any) -> str:
    return re.sub(r"\D", "", str(value or ""))


def nullable_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def postgres_timestamp(value: Any) -> str | None:
    text = nullable_text(value)
    if not text:
        return None
    for fmt in ("%Y.%m.%d.%H.%M.%S", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            parsed = datetime.strptime(text, fmt)
            if parsed.tzinfo is None:
                return parsed.isoformat() + "+09:00"
            return parsed.isoformat()
        except ValueError:
            continue
    return text


def load_csv_index(path: Path) -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for position, row in enumerate(csv.DictReader(handle)):
            business_number = digits(row.get("사업자번호"))
            crno = digits(row.get("법인등록번호"))
            if not business_number:
                raise ValueError(f"CSV row {position + 2}: missing 사업자번호")
            if business_number in index:
                raise ValueError(f"CSV row {position + 2}: duplicate 사업자번호 {business_number}")
            if not re.fullmatch(r"\d{13}", crno):
                raise ValueError(f"CSV row {position + 2}: invalid 법인등록번호 {crno!r}")
            index[business_number] = {
                "crno": crno,
                "company_name": nullable_text(row.get("회사명")),
                "csv_phone": nullable_text(row.get("연락처")),
                "csv_fax": nullable_text(row.get("팩스번호")),
                "position": position,
            }
    return index


def load_company_payload(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    companies = payload.get("COMPANY") or []
    if len(companies) != 1 or not isinstance(companies[0], dict):
        raise ValueError(f"{path}: COMPANY must contain exactly one object")
    return companies[0]


def first_object(value: Any) -> dict[str, Any]:
    if isinstance(value, list) and value and isinstance(value[0], dict):
        return value[0]
    return {}


def build_company_row(company: dict[str, Any], csv_row: dict[str, Any]) -> dict[str, Any]:
    scale = first_object(company.get("SCALE"))
    meta = company.get("meta") if isinstance(company.get("meta"), dict) else {}
    status = nullable_text(company.get("status"))
    if status not in VALID_STATUSES:
        raise ValueError(f"invalid status {status!r}")
    return {
        "crno": csv_row["crno"],
        "owner": nullable_text(company.get("owner")),
        "industry": nullable_text(company.get("industry")),
        "company_address": nullable_text(company.get("registered_address")),
        "business_description": nullable_text(company.get("business_overview")),
        "homepage": nullable_text(company.get("homepage")),
        "company_type": nullable_text(scale.get("company_type")),
        "employee_count": nullable_text(scale.get("employee_count")),
        "revenue": nullable_text(scale.get("revenue")),
        "company_name": csv_row["company_name"],
        "status": status,
        "update_at": postgres_timestamp(meta.get("update_time")),
    }


def normalize_csv_phone(value: Any) -> str | None:
    # 검증/정규화 규칙은 contact_quality로 일원화한다 (마스킹·가짜번호·국가번호 처리 포함).
    return contact_quality.clean_phone(value)


def contact_dedupe_value(contact_type: str, contact_value: str) -> str:
    if contact_type in {"phone_number", "fax_number"}:
        normalized = normalize_csv_phone(contact_value)
        return digits(normalized or contact_value)
    return contact_value.strip().casefold()


def build_contact_rows(
    company: dict[str, Any],
    crno: str,
    csv_row: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    peoples = company.get("PEOPLES") if isinstance(company.get("PEOPLES"), list) else []
    for person in peoples:
        if not isinstance(person, dict):
            continue
        contacts = person.get("contacts") if isinstance(person.get("contacts"), list) else []
        for contact in contacts:
            if not isinstance(contact, dict):
                continue
            contact_type = nullable_text(contact.get("c_type"))
            contact_value = nullable_text(contact.get("c_value"))
            if not contact_type or not contact_value:
                continue
            # 마스킹(폐업자 ***), 가짜번호, 이미지 파일명 이메일 등은 여기서 걸러
            # 어떤 실행 경로로도 contacts에 들어가지 않게 한다.
            contact_value = contact_quality.clean_contact_value(contact_type, contact_value)
            if not contact_value:
                continue
            key = (crno, contact_type, contact_dedupe_value(contact_type, contact_value))
            if key in seen:
                continue
            seen.add(key)
            rows.append(
                {
                    "crno": crno,
                    "contact_type": contact_type,
                    "contact_value": contact_value,
                }
            )
    if csv_row:
        for contact_type, field_name in (
            ("phone_number", "csv_phone"),
            ("fax_number", "csv_fax"),
        ):
            contact_value = normalize_csv_phone(csv_row.get(field_name))
            if not contact_value:
                continue
            key = (crno, contact_type, contact_dedupe_value(contact_type, contact_value))
            if key in seen:
                continue
            seen.add(key)
            rows.append(
                {
                    "crno": crno,
                    "contact_type": contact_type,
                    "contact_value": contact_value,
                }
            )
    return rows


def write_jsonl_atomic(path: Path, rows: list[dict[str, Any]]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    temporary.replace(path)


def write_json_atomic(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    for attempt in range(5):
        try:
            temporary.replace(path)
            break
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.2 * (attempt + 1))


def write_postgres_row_files(
    output_dir: Path,
    company_row: dict[str, Any],
    contact_rows: list[dict[str, str]],
) -> tuple[Path, Path]:
    crno = str(company_row.get("crno") or "")
    if not re.fullmatch(r"\d{13}", crno):
        raise ValueError(f"invalid crno {crno!r}")
    company_path = output_dir / "companies" / f"{crno}.json"
    contacts_path = output_dir / "contacts" / f"{crno}.json"
    write_json_atomic(contacts_path, contact_rows)
    write_json_atomic(company_path, company_row)
    return company_path, contacts_path


def consolidate_postgres_row_files(
    output_dir: Path,
    *,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    company_paths = sorted((output_dir / "companies").glob("*.json"))
    contact_paths = sorted((output_dir / "contacts").glob("*.json"))
    company_rows: list[dict[str, Any]] = []
    contact_rows: list[dict[str, str]] = []
    crnos: set[str] = set()
    contact_keys: set[tuple[str, str, str]] = set()

    for path in company_paths:
        row = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(row, dict):
            raise ValueError(f"{path}: company row must be an object")
        crno = str(row.get("crno") or "")
        if not re.fullmatch(r"\d{13}", crno) or path.stem != crno:
            raise ValueError(f"{path}: invalid or mismatched crno {crno!r}")
        if crno in crnos:
            raise ValueError(f"{path}: duplicate crno {crno}")
        crnos.add(crno)
        company_rows.append(row)

    contact_path_by_crno = {path.stem: path for path in contact_paths}
    missing_contact_files = sorted(crnos - set(contact_path_by_crno))
    if missing_contact_files:
        preview = ", ".join(missing_contact_files[:5])
        raise ValueError(f"missing CONTACTS row files for crno: {preview}")

    for path in contact_paths:
        crno = path.stem
        if crno not in crnos:
            continue
        rows = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(rows, list):
            raise ValueError(f"{path}: contact rows must be an array")
        for row in rows:
            if not isinstance(row, dict) or str(row.get("crno") or "") != crno:
                raise ValueError(f"{path}: invalid CONTACTS row")
            contact_type = nullable_text(row.get("contact_type"))
            contact_value = nullable_text(row.get("contact_value"))
            if not contact_type or not contact_value:
                continue
            key = (crno, contact_type, contact_value)
            if key in contact_keys:
                continue
            contact_keys.add(key)
            contact_rows.append(
                {
                    "crno": crno,
                    "contact_type": contact_type,
                    "contact_value": contact_value,
                }
            )

    status_counts = Counter(row.get("status") for row in company_rows)
    contact_type_counts = Counter(row["contact_type"] for row in contact_rows)
    null_counts = Counter(
        key
        for row in company_rows
        for key, value in row.items()
        if value is None
    )
    write_jsonl_atomic(output_dir / "companies.jsonl", company_rows)
    write_jsonl_atomic(output_dir / "contacts.jsonl", contact_rows)
    report = {
        **(metadata or {}),
        "companies_file": str((output_dir / "companies.jsonl").resolve()),
        "contacts_file": str((output_dir / "contacts.jsonl").resolve()),
        "companies_count": len(company_rows),
        "contacts_count": len(contact_rows),
        "unique_crno_count": len(crnos),
        "status_counts": {
            str(key): value for key, value in sorted(status_counts.items(), key=lambda item: str(item[0]))
        },
        "contact_type_counts": dict(sorted(contact_type_counts.items())),
        "null_counts": dict(sorted(null_counts.items())),
        "unmapped_count": 0,
        "duplicate_crno_count": 0,
        "duplicate_contact_count": 0,
    }
    write_json_atomic(output_dir / "conversion_report.json", report)
    return report


def convert(input_path: Path, run_dir: Path, output_dir: Path) -> dict[str, Any]:
    csv_index = load_csv_index(input_path)
    db_payload_dir = run_dir / "db_payload"
    payload_paths = sorted(db_payload_dir.glob("*.json"), key=lambda path: path.name)
    if not payload_paths:
        raise FileNotFoundError(f"No db_payload JSON files found: {db_payload_dir}")

    converted: list[tuple[int, dict[str, Any], list[dict[str, str]]]] = []
    used_crnos: set[str] = set()
    for path in payload_paths:
        company = load_company_payload(path)
        business_number = digits(company.get("business_registration_number"))
        csv_row = csv_index.get(business_number)
        if csv_row is None:
            raise ValueError(f"{path}: 사업자번호 {business_number!r} not found in input CSV")
        crno = csv_row["crno"]
        if crno in used_crnos:
            raise ValueError(f"{path}: duplicate crno {crno}")
        used_crnos.add(crno)

        company_row = build_company_row(company, csv_row)
        contact_rows = build_contact_rows(company, crno, csv_row)
        converted.append((csv_row["position"], company_row, contact_rows))

    converted.sort(key=lambda item: item[0])
    output_dir.mkdir(parents=True, exist_ok=True)
    for _, company_row, contact_rows in converted:
        write_postgres_row_files(output_dir, company_row, contact_rows)

    return consolidate_postgres_row_files(
        output_dir,
        metadata={
        "input_csv": str(input_path.resolve()),
        "source_run_dir": str(run_dir.resolve()),
        },
    )


def main() -> int:
    args = parse_args()
    input_path = args.input.resolve()
    run_dir = args.run_dir.resolve()
    output_dir = (args.output_dir or (run_dir / "postgresql_payload")).resolve()
    report = convert(input_path, run_dir, output_dir)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
