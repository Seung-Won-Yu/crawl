#!/usr/bin/env python3
"""수집 결과(companies/contacts)를 PostgreSQL에 저장한다.

python -m payload.loader          # 사본 파일과 DB 스키마만 점검
python -m payload.loader --apply  # 사본 파일을 DB에 저장
"""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

import psycopg2
from psycopg2.extras import execute_values

from common.config import CRAWL_BACKUP_DIR, connect, database_name

from . import backup

COMPANY_COLUMNS = (
    "crno",
    "owner",
    "industry",
    "company_address",
    "business_description",
    "homepage",
    "company_type",
    "employee_count",
    "revenue",
    "company_name",
    "status",
    "update_at",
)
CONTACT_COLUMNS = ("crno", "contact_type", "contact_value")
STATUSES = {"success", "check", "failed"}
REQUIRED_PRIVILEGES = {
    "companies": ("SELECT", "INSERT", "UPDATE"),
    "contacts": ("SELECT", "INSERT", "DELETE"),
}
BATCH_SIZE = 500


def validate_payloads(companies: list[dict[str, Any]], contacts: list[dict[str, Any]]) -> None:
    crnos: set[str] = set()
    for row in companies:
        crno = str(row.get("crno") or "")
        if not re.fullmatch(r"\d{13}", crno):
            raise ValueError(f"법인등록번호가 올바르지 않음: {crno!r}")
        if crno in crnos:
            raise ValueError(f"같은 기업이 두 번 있음: {crno}")
        if str(row.get("status") or "").lower() not in STATUSES:
            raise ValueError(f"{crno}: 상태 값이 올바르지 않음 ({row.get('status')!r})")
        if not row.get("update_at"):
            raise ValueError(f"{crno}: 수집 시각이 없음")
        crnos.add(crno)

    seen: set[tuple[str, str, str]] = set()
    for row in contacts:
        key = tuple(str(row.get(name) or "").strip() for name in CONTACT_COLUMNS)
        if key[0] not in crnos:
            raise ValueError(f"기업 행이 없는 연락처: {key[0]!r}")
        if not all(key):
            raise ValueError(f"{key[0]}: 연락처 종류나 값이 비어 있음")
        if key in seen:
            raise ValueError(f"{key[0]}: 같은 연락처가 두 번 있음")
        seen.add(key)


def validate_schema(connection: Any) -> None:
    """저장을 시작하기 전에 테이블·열·권한을 확인한다."""
    expected = {"companies": COMPANY_COLUMNS, "contacts": CONTACT_COLUMNS}
    with connection.cursor() as cursor:
        for table, columns in expected.items():
            cursor.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = %s",
                (table,),
            )
            existing = {row[0] for row in cursor.fetchall()}
            if not existing:
                raise RuntimeError(
                    f"{table} 테이블이 없거나 볼 권한이 없습니다. "
                    "python restore_local_database.py --apply 로 먼저 만드세요."
                )
            if missing := sorted(set(columns) - existing):
                raise RuntimeError(f"{table}에 열이 없습니다: {', '.join(missing)}")
            for privilege in REQUIRED_PRIVILEGES[table]:
                cursor.execute(
                    "SELECT has_table_privilege(current_user, %s, %s)", (f"public.{table}", privilege)
                )
                if not cursor.fetchone()[0]:
                    raise PermissionError(f"{table}에 {privilege} 권한이 없습니다")


def unknown_crnos(connection: Any, companies: list[dict[str, Any]]) -> list[str]:
    """preprocessed에 없는 법인등록번호. 있으면 대시보드에 나타나지 않는 유령 행이 된다."""
    crnos = [str(row["crno"]) for row in companies]
    with connection.cursor() as cursor:
        cursor.execute("SELECT crno::text FROM public.preprocessed WHERE crno = ANY(%s)", (crnos,))
        return sorted(set(crnos) - {row[0] for row in cursor.fetchall()})


def successful_crnos(connection: Any, crnos: list[str]) -> set[str]:
    """이 가운데 이메일이나 SNS를 이미 확보해 둔 기업."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT crno::text FROM public.companies WHERE crno = ANY(%s) AND status = 'SUCCESS'",
            (crnos,),
        )
        return {row[0] for row in cursor.fetchall()}


def load_rows(
    connection: Any, companies: list[dict[str, Any]], contacts: list[dict[str, Any]]
) -> None:
    """기업 행을 덮어쓰고 그 기업의 연락처를 새것으로 바꾼다. 500개마다 확정한다."""
    contacts_by_crno: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in contacts:
        contacts_by_crno[row["crno"]].append(row)

    updates = ", ".join(f"{name} = EXCLUDED.{name}" for name in COMPANY_COLUMNS[1:])
    upsert = (
        f"INSERT INTO public.companies ({', '.join(COMPANY_COLUMNS)}) VALUES %s "
        f"ON CONFLICT (crno) DO UPDATE SET {updates}"
    )
    insert = f"INSERT INTO public.contacts ({', '.join(CONTACT_COLUMNS)}) VALUES %s"
    for start in range(0, len(companies), BATCH_SIZE):
        batch = companies[start : start + BATCH_SIZE]
        crnos = [row["crno"] for row in batch]
        company_values = [
            tuple(
                str(row["status"]).upper() if name == "status" else row.get(name)
                for name in COMPANY_COLUMNS
            )
            for row in batch
        ]
        contact_values = [
            tuple(row[name] for name in CONTACT_COLUMNS)
            for crno in crnos
            for row in contacts_by_crno[crno]
        ]
        with connection, connection.cursor() as cursor:
            execute_values(cursor, upsert, company_values, page_size=BATCH_SIZE)
            cursor.execute("DELETE FROM public.contacts WHERE crno = ANY(%s)", (crnos,))
            if contact_values:
                execute_values(cursor, insert, contact_values, page_size=BATCH_SIZE)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--payload-dir", type=Path, default=CRAWL_BACKUP_DIR)
    parser.add_argument("--apply", action="store_true", help="실제로 저장 (없으면 점검만)")
    args = parser.parse_args()

    companies, contacts = backup.read_all(args.payload_dir)
    validate_payloads(companies, contacts)
    connection = connect("crawler", application_name="pyxis_loader")
    try:
        validate_schema(connection)
        unknown = unknown_crnos(connection, companies)
        if unknown:
            raise SystemExit(
                f"preprocessed에 없는 법인등록번호 {len(unknown)}개: {', '.join(unknown[:10])}"
            )
        if args.apply:
            load_rows(connection, companies, contacts)
    except psycopg2.errors.InsufficientPrivilege as exc:
        raise SystemExit(f"DB 권한이 부족합니다: {exc}") from exc
    finally:
        connection.close()
    report = {
        "database": database_name(),
        "companies": len(companies),
        "contacts": len(contacts),
        "applied": args.apply,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
