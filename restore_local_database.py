#!/usr/bin/env python3
"""Create the local ax_consult schema and optionally load crawler JSONL."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

import psycopg2
from dotenv import load_dotenv
from psycopg2 import sql

from payload import loader as load_postgres_payload


PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_RUN_DIR = PROJECT_ROOT / "data" / "pipeline_runs" / "saramin_only_full_002"
DEFAULT_SCHEMA = PROJECT_ROOT / "database" / "local_recovery_schema.sql"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, default=DEFAULT_RUN_DIR)
    parser.add_argument("--schema-file", type=Path, default=DEFAULT_SCHEMA)
    parser.add_argument("--database", default="ax_consult")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5432)
    parser.add_argument("--crawler-user", default="db_crawler")
    parser.add_argument("--uploader-user", default="db_uploader")
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--load-crawler-payload",
        action="store_true",
        help=(
            "Load companies/contacts only after the real preprocessed table has "
            "already been populated with every referenced crno."
        ),
    )
    return parser.parse_args()


def postgres_password() -> str:
    load_dotenv(PROJECT_ROOT / ".env")
    password = os.getenv("POSTGRES_PASSWORD")
    if not password:
        raise RuntimeError("POSTGRES_PASSWORD is missing from .env")
    return password


def connect(database: str, args: argparse.Namespace, user: str, password: str):
    return psycopg2.connect(
        host=args.host,
        port=args.port,
        dbname=database,
        user=user,
        password=password,
        connect_timeout=10,
        sslmode="disable",
        application_name="local_ax_consult_recovery",
    )


def ensure_database_and_roles(args: argparse.Namespace, password: str) -> None:
    connection = connect("postgres", args, "postgres", password)
    connection.autocommit = True
    try:
        with connection.cursor() as cursor:
            for role in (args.crawler_user, args.uploader_user):
                cursor.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,))
                role_sql = sql.Identifier(role)
                if cursor.fetchone():
                    cursor.execute(
                        sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD %s").format(role_sql),
                        (password,),
                    )
                else:
                    cursor.execute(
                        sql.SQL("CREATE ROLE {} WITH LOGIN PASSWORD %s").format(role_sql),
                        (password,),
                    )

            cursor.execute("SELECT 1 FROM pg_database WHERE datname = %s", (args.database,))
            if not cursor.fetchone():
                cursor.execute(
                    sql.SQL("CREATE DATABASE {} WITH ENCODING 'UTF8' TEMPLATE template0").format(
                        sql.Identifier(args.database)
                    )
                )
            for role in (args.crawler_user, args.uploader_user):
                cursor.execute(
                    sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                        sql.Identifier(args.database), sql.Identifier(role)
                    )
                )
    finally:
        connection.close()


def apply_schema(connection, schema_file: Path) -> None:
    schema_sql = schema_file.resolve().read_text(encoding="utf-8")
    with connection.cursor() as cursor:
        cursor.execute(schema_sql)
    connection.commit()


def grant_permissions(connection, args: argparse.Namespace) -> None:
    with connection.cursor() as cursor:
        for role in (args.crawler_user, args.uploader_user):
            cursor.execute(
                sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(role))
            )
        cursor.execute(
            sql.SQL("GRANT CREATE ON SCHEMA public TO {}").format(
                sql.Identifier(args.uploader_user)
            )
        )
        cursor.execute(
            sql.SQL("GRANT SELECT ON public.preprocessed TO {}").format(
                sql.Identifier(args.crawler_user)
            )
        )
        cursor.execute(
            sql.SQL("GRANT SELECT, INSERT, UPDATE ON public.companies TO {}").format(
                sql.Identifier(args.crawler_user)
            )
        )
        cursor.execute(
            sql.SQL("GRANT SELECT, INSERT, DELETE ON public.contacts TO {}").format(
                sql.Identifier(args.crawler_user)
            )
        )
        cursor.execute(
            sql.SQL("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}").format(
                sql.Identifier(args.crawler_user)
            )
        )
        cursor.execute(
            sql.SQL("GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO {}").format(
                sql.Identifier(args.uploader_user)
            )
        )
        cursor.execute(
            sql.SQL("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}").format(
                sql.Identifier(args.uploader_user)
            )
        )
    connection.commit()


def verify_counts(connection) -> dict[str, int]:
    tables = (
        "raws",
        "preprocessed",
        "profit_status",
        "company_status",
        "companies",
        "contacts",
    )
    counts: dict[str, int] = {}
    with connection.cursor() as cursor:
        for table in tables:
            cursor.execute(sql.SQL("SELECT count(*) FROM public.{}").format(sql.Identifier(table)))
            counts[table] = int(cursor.fetchone()[0])
        for child_table in ("companies", "contacts"):
            cursor.execute(
                sql.SQL(
                    "SELECT count(*) FROM public.{} child "
                    "LEFT JOIN public.preprocessed parent ON parent.crno = child.crno "
                    "WHERE parent.crno IS NULL"
                ).format(sql.Identifier(child_table))
            )
            counts[f"{child_table}_without_preprocessed"] = int(cursor.fetchone()[0])
    return counts


def main() -> int:
    args = parse_args()
    if args.batch_size <= 0:
        raise SystemExit("--batch-size must be greater than 0")

    password = postgres_password()
    payload_dir = args.run_dir.resolve() / "postgresql_payload"
    company_rows = load_postgres_payload.read_jsonl(payload_dir / "companies.jsonl")
    contact_rows = load_postgres_payload.read_jsonl(payload_dir / "contacts.jsonl")
    load_postgres_payload.validate_payloads(company_rows, contact_rows)

    print(
        f"validated crawler payload: companies={len(company_rows)} "
        f"contacts={len(contact_rows)}"
    )
    if not args.apply:
        print("dry-run complete; rerun with --apply to rebuild the local database")
        return 0

    ensure_database_and_roles(args, password)
    admin_connection = connect(args.database, args, "postgres", password)
    try:
        apply_schema(admin_connection, args.schema_file)
        grant_permissions(admin_connection, args)
    finally:
        admin_connection.close()

    if args.load_crawler_payload:
        crawler_connection = connect(args.database, args, args.crawler_user, password)
        try:
            load_postgres_payload.validate_schema(crawler_connection, "public")
            load_postgres_payload.validate_crno_references(
                crawler_connection, "public", company_rows
            )
            load_postgres_payload.load_rows(
                crawler_connection,
                "public",
                company_rows,
                contact_rows,
                args.batch_size,
            )
        finally:
            crawler_connection.close()

    verify_connection = connect(args.database, args, "postgres", password)
    try:
        counts = verify_counts(verify_connection)
    finally:
        verify_connection.close()
    print("verification:")
    for name, count in counts.items():
        print(f"  {name}={count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
