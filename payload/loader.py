#!/usr/bin/env python3
"""Validate and load COMPANIES/CONTACTS JSONL payloads into PostgreSQL."""

from __future__ import annotations

import argparse
import json
import os
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

import psycopg2
from dotenv import load_dotenv
from psycopg2 import sql
from psycopg2.extras import execute_values


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RUN_DIR = PROJECT_ROOT / "data" / "pipeline_runs" / "saramin_only_full_002"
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
COMPANY_DB_COLUMNS = COMPANY_COLUMNS
CONTACT_COLUMNS = ("crno", "contact_type", "contact_value")
VALID_STATUSES = {"success", "check", "failed"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Load PostgreSQL-shaped crawler JSONL into COMPANIES and CONTACTS."
    )
    parser.add_argument("--run-dir", type=Path, default=DEFAULT_RUN_DIR)
    parser.add_argument("--schema", default=os.getenv("POSTGRES_SCHEMA", "public"))
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write rows. Without this flag only connectivity, schema, and payloads are checked.",
    )
    return parser.parse_args()


def connect() -> psycopg2.extensions.connection:
    load_dotenv(PROJECT_ROOT / ".env")
    password = os.getenv("POSTGRES_PASSWORD")
    if not password:
        raise RuntimeError("POSTGRES_PASSWORD is missing from .env")
    return psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "127.0.0.1"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "ax_consult"),
        user=os.getenv("POSTGRES_USER", "db_crawler"),
        password=password,
        connect_timeout=10,
        sslmode=os.getenv("POSTGRES_SSLMODE", "disable"),
        application_name="company_crawler_loader",
    )


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise FileNotFoundError(path)
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError(f"{path}:{line_number}: expected a JSON object")
            rows.append(value)
    return rows


def validate_payloads(
    company_rows: list[dict[str, Any]],
    contact_rows: list[dict[str, Any]],
) -> None:
    company_crnos: set[str] = set()
    for index, row in enumerate(company_rows, start=1):
        crno = str(row.get("crno") or "")
        if not re.fullmatch(r"\d{13}", crno):
            raise ValueError(f"companies row {index}: invalid crno {crno!r}")
        if crno in company_crnos:
            raise ValueError(f"companies row {index}: duplicate crno {crno}")
        status = str(row.get("status") or "").strip().lower()
        if status not in VALID_STATUSES:
            raise ValueError(f"companies row {index}: invalid status {status!r}")
        if not row.get("update_at"):
            raise ValueError(f"companies row {index}: update_at is required")
        company_crnos.add(crno)

    contact_keys: set[tuple[str, str, str]] = set()
    for index, row in enumerate(contact_rows, start=1):
        crno = str(row.get("crno") or "")
        contact_type = str(row.get("contact_type") or "").strip()
        contact_value = str(row.get("contact_value") or "").strip()
        if crno not in company_crnos:
            raise ValueError(f"contacts row {index}: unknown crno {crno!r}")
        if not contact_type or not contact_value:
            raise ValueError(f"contacts row {index}: empty contact type or value")
        key = (crno, contact_type, contact_value)
        if key in contact_keys:
            raise ValueError(f"contacts row {index}: duplicate contact {key!r}")
        contact_keys.add(key)


def table_columns(
    connection: psycopg2.extensions.connection,
    schema_name: str,
    table_name: str,
) -> dict[str, tuple[str, str | None, str]]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT column_name, data_type, column_default, is_identity
            FROM information_schema.columns
            WHERE table_schema = %s AND lower(table_name) = %s
            ORDER BY ordinal_position
            """,
            (schema_name, table_name.lower()),
        )
        return {
            name: (data_type, default, is_identity)
            for name, data_type, default, is_identity in cursor.fetchall()
        }


def validate_schema(
    connection: psycopg2.extensions.connection,
    schema_name: str,
) -> dict[str, Any]:
    companies = table_columns(connection, schema_name, "companies")
    contacts = table_columns(connection, schema_name, "contacts")
    if not companies:
        raise RuntimeError(f"table not found: {schema_name}.companies")
    if not contacts:
        raise RuntimeError(f"table not found: {schema_name}.contacts")

    missing_companies = sorted(set(COMPANY_DB_COLUMNS) - set(companies))
    missing_contacts = sorted(set(CONTACT_COLUMNS) - set(contacts))
    if missing_companies or missing_contacts:
        raise RuntimeError(
            f"schema mismatch: companies missing={missing_companies}, "
            f"contacts missing={missing_contacts}"
        )

    contact_id_candidates = [
        name for name in contacts if name in {"contact_id", "contacts_id"}
    ]
    if not contact_id_candidates:
        raise RuntimeError("CONTACTS must have contact_id or contacts_id")
    contact_id = contact_id_candidates[0]
    if not contacts[contact_id][1] and contacts[contact_id][2] != "YES":
        raise RuntimeError(f"{schema_name}.contacts.{contact_id} has no automatic default")

    privileges: dict[str, dict[str, bool]] = {}
    with connection.cursor() as cursor:
        for table_name in ("companies", "contacts"):
            qualified = f"{schema_name}.{table_name}"
            privileges[table_name] = {}
            for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                cursor.execute(
                    "SELECT has_table_privilege(current_user, %s, %s)",
                    (qualified, privilege),
                )
                privileges[table_name][privilege.lower()] = bool(cursor.fetchone()[0])

    required = {
        "companies": ("select", "insert", "update"),
        "contacts": ("select", "insert", "delete"),
    }
    missing_privileges = [
        f"{table}.{privilege}"
        for table, names in required.items()
        for privilege in names
        if not privileges[table][privilege]
    ]
    if missing_privileges:
        raise PermissionError(f"missing table privileges: {', '.join(missing_privileges)}")

    return {
        "schema": schema_name,
        "companies_columns": list(companies),
        "contacts_columns": list(contacts),
        "contact_id_column": contact_id,
        "privileges": privileges,
    }


def validate_crno_references(
    connection: psycopg2.extensions.connection,
    schema_name: str,
    company_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    crnos = [str(row["crno"]) for row in company_rows]
    query = sql.SQL(
        "SELECT crno::text FROM {} WHERE crno::text = ANY(%s)"
    ).format(sql.Identifier(schema_name, "preprocessed"))
    try:
        with connection.cursor() as cursor:
            cursor.execute(query, (crnos,))
            existing = {str(row[0]) for row in cursor.fetchall()}
    except psycopg2.errors.InsufficientPrivilege:
        connection.rollback()
        return {
            "checked": False,
            "reason": "db_crawler has no SELECT privilege on preprocessed",
        }
    missing = sorted(set(crnos) - existing)
    if missing:
        preview = ", ".join(missing[:10])
        raise ValueError(
            f"{len(missing)} crno values are missing from "
            f"{schema_name}.preprocessed: {preview}"
        )
    return {"checked": True, "missing_count": 0}


def company_values(row: dict[str, Any]) -> tuple[Any, ...]:
    values = []
    for name in COMPANY_COLUMNS:
        value = row.get(name)
        if name == "status" and value is not None:
            value = str(value).upper()
        values.append(value)
    return tuple(values)


def chunks(rows: list[dict[str, Any]], size: int) -> Iterable[list[dict[str, Any]]]:
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


def load_rows(
    connection: psycopg2.extensions.connection,
    schema_name: str,
    company_rows: list[dict[str, Any]],
    contact_rows: list[dict[str, Any]],
    batch_size: int,
) -> dict[str, int]:
    contacts_by_crno: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in contact_rows:
        contacts_by_crno[str(row["crno"])].append(row)

    companies_table = sql.Identifier(schema_name, "companies")
    contacts_table = sql.Identifier(schema_name, "contacts")
    update_columns = [name for name in COMPANY_DB_COLUMNS if name != "crno"]
    company_query = sql.SQL(
        "INSERT INTO {} ({}) VALUES %s "
        "ON CONFLICT ({}) DO UPDATE SET {}"
    ).format(
        companies_table,
        sql.SQL(", ").join(map(sql.Identifier, COMPANY_DB_COLUMNS)),
        sql.Identifier("crno"),
        sql.SQL(", ").join(
            sql.SQL("{} = EXCLUDED.{}").format(sql.Identifier(name), sql.Identifier(name))
            for name in update_columns
        ),
    )
    delete_query = sql.SQL("DELETE FROM {} WHERE crno = ANY(%s)").format(contacts_table)
    contact_query = sql.SQL("INSERT INTO {} ({}) VALUES %s").format(
        contacts_table,
        sql.SQL(", ").join(map(sql.Identifier, CONTACT_COLUMNS)),
    )

    loaded_companies = 0
    loaded_contacts = 0
    for batch in chunks(company_rows, batch_size):
        crnos = [str(row["crno"]) for row in batch]
        batch_contacts = [contact for crno in crnos for contact in contacts_by_crno.get(crno, [])]
        try:
            with connection.cursor() as cursor:
                execute_values(
                    cursor,
                    company_query.as_string(connection),
                    [company_values(row) for row in batch],
                    page_size=batch_size,
                )
                cursor.execute(delete_query, (crnos,))
                if batch_contacts:
                    execute_values(
                        cursor,
                        contact_query.as_string(connection),
                        [tuple(row.get(name) for name in CONTACT_COLUMNS) for row in batch_contacts],
                        page_size=batch_size,
                    )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        loaded_companies += len(batch)
        loaded_contacts += len(batch_contacts)
        print(
            f"loaded: companies={loaded_companies}/{len(company_rows)} "
            f"contacts={loaded_contacts}",
            flush=True,
        )
    return {"companies": loaded_companies, "contacts": loaded_contacts}


def main() -> int:
    args = parse_args()
    if args.batch_size <= 0:
        raise SystemExit("--batch-size must be greater than 0")

    payload_dir = args.run_dir.resolve() / "postgresql_payload"
    company_rows = read_jsonl(payload_dir / "companies.jsonl")
    contact_rows = read_jsonl(payload_dir / "contacts.jsonl")
    validate_payloads(company_rows, contact_rows)

    connection = connect()
    try:
        schema_report = validate_schema(connection, args.schema)
        crno_reference_report = validate_crno_references(
            connection, args.schema, company_rows
        )
        report: dict[str, Any] = {
            "database": connection.get_dsn_parameters().get("dbname"),
            "payload_companies": len(company_rows),
            "payload_contacts": len(contact_rows),
            **schema_report,
            "crno_reference_validation": crno_reference_report,
            "applied": False,
        }
        if args.apply:
            if not crno_reference_report.get("checked"):
                raise PermissionError(
                    "--apply requires SELECT privilege on preprocessed so every crno "
                    "can be validated before loading"
                )
            report["loaded"] = load_rows(
                connection,
                args.schema,
                company_rows,
                contact_rows,
                args.batch_size,
            )
            report["applied"] = True
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    finally:
        connection.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
