#!/usr/bin/env python3
"""로컬 DB와 계정, 테이블을 만든다. 이미 있는 것은 그대로 두므로 다시 실행해도 된다.

  python restore_local_database.py            # 무엇을 할지만 보여준다
  python restore_local_database.py --apply    # DB·계정·테이블·뷰·권한 생성

접속 정보는 .env에서 읽는다 (common/config.py).
"""

from __future__ import annotations

import argparse
from pathlib import Path

from psycopg2 import sql

from common import config
from payload import loader as load_postgres_payload

DEFAULT_RUN_DIR = config.DATA_DIR / "pipeline_runs" / "saramin_only_full_002"
SCHEMA_DIR = config.PROJECT_ROOT / "database"
# 앞의 파일이 만든 테이블을 뒤의 파일이 쓰므로 순서를 지킨다.
SCHEMA_FILES = (
    "local_recovery_schema.sql",
    "financial_tables.sql",
    "crawl_targets.sql",
    "company_facets.sql",
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, default=DEFAULT_RUN_DIR)
    parser.add_argument("--database", default=config.database_name())
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--reset-passwords",
        action="store_true",
        help="이미 있는 db_crawler/db_uploader 계정의 비밀번호를 .env 값으로 바꾼다.",
    )
    parser.add_argument(
        "--load-crawler-payload",
        action="store_true",
        help=(
            "Load companies/contacts only after the real preprocessed table has "
            "already been populated with every referenced crno."
        ),
    )
    return parser.parse_args()


def connect(database: str, role: str = "admin"):
    return config.connect(role, application_name="local_ax_consult_recovery", database=database)


def ensure_database_and_roles(database: str, *, reset_passwords: bool) -> None:
    roles = [config.role_user("crawler"), config.role_user("uploader")]
    connection = connect("postgres")
    connection.autocommit = True
    try:
        with connection.cursor() as cursor:
            for role in ("crawler", "uploader"):
                name = config.role_user(role)
                cursor.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (name,))
                exists = cursor.fetchone() is not None
                if exists and not reset_passwords:
                    print(f"role exists, password unchanged: {name}")
                    continue
                statement = "ALTER ROLE {} WITH LOGIN PASSWORD %s" if exists else "CREATE ROLE {} WITH LOGIN PASSWORD %s"
                cursor.execute(
                    sql.SQL(statement).format(sql.Identifier(name)), (config.role_password(role),)
                )

            cursor.execute("SELECT 1 FROM pg_database WHERE datname = %s", (database,))
            if not cursor.fetchone():
                cursor.execute(
                    sql.SQL("CREATE DATABASE {} WITH ENCODING 'UTF8' TEMPLATE template0").format(
                        sql.Identifier(database)
                    )
                )
            for role in roles:
                cursor.execute(
                    sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                        sql.Identifier(database), sql.Identifier(role)
                    )
                )
    finally:
        connection.close()


def apply_schema(connection) -> None:
    with connection.cursor() as cursor:
        for name in SCHEMA_FILES:
            cursor.execute((SCHEMA_DIR / name).read_text(encoding="utf-8"))
            print(f"applied: database/{name}")
    connection.commit()


# db_crawler가 쓰는 만큼만 연다. company_facets와 crawl_targets의 권한은 각 SQL 파일에 있다.
CRAWLER_GRANTS = (
    "SELECT ON public.preprocessed",
    "SELECT, INSERT, UPDATE ON public.companies",
    "SELECT, INSERT, DELETE ON public.contacts",
    "SELECT ON public.financial_statements_raw",
    "SELECT ON public.company_financial_summary_yearly",
    "SELECT ON public.company_financial_summary_latest",
    "USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public",
)
UPLOADER_GRANTS = (
    "CREATE ON SCHEMA public",
    "ALL PRIVILEGES ON ALL TABLES IN SCHEMA public",
    "USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public",
)


def grant_permissions(connection) -> None:
    with connection.cursor() as cursor:
        for role, grants in (("crawler", CRAWLER_GRANTS), ("uploader", UPLOADER_GRANTS)):
            name = sql.Identifier(config.role_user(role))
            for grant in ("USAGE ON SCHEMA public", *grants):
                cursor.execute(sql.SQL("GRANT {} TO {}").format(sql.SQL(grant), name))
    connection.commit()


def verify_counts(connection) -> dict[str, int]:
    tables = (
        "raws",
        "preprocessed",
        "profit_status",
        "company_status",
        "companies",
        "contacts",
        "company_facets",
        "company_financial_summary_latest",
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

    company_rows: list[dict] = []
    contact_rows: list[dict] = []
    if args.load_crawler_payload:
        payload_dir = args.run_dir.resolve() / "postgresql_payload"
        company_rows = load_postgres_payload.read_jsonl(payload_dir / "companies.jsonl")
        contact_rows = load_postgres_payload.read_jsonl(payload_dir / "contacts.jsonl")
        load_postgres_payload.validate_payloads(company_rows, contact_rows)
        print(
            f"validated crawler payload: companies={len(company_rows)} "
            f"contacts={len(contact_rows)}"
        )

    if not args.apply:
        print(f"database={args.database}, schema files={', '.join(SCHEMA_FILES)}")
        print("dry-run complete; rerun with --apply to create the local database")
        return 0

    ensure_database_and_roles(args.database, reset_passwords=args.reset_passwords)
    admin_connection = connect(args.database)
    try:
        apply_schema(admin_connection)
        grant_permissions(admin_connection)
    finally:
        admin_connection.close()

    if args.load_crawler_payload:
        crawler_connection = connect(args.database, "crawler")
        try:
            load_postgres_payload.validate_schema(crawler_connection, "public")
            load_postgres_payload.validate_crno_references(
                crawler_connection, "public", company_rows
            )
            load_postgres_payload.load_rows(
                crawler_connection, "public", company_rows, contact_rows, args.batch_size
            )
        finally:
            crawler_connection.close()

    verify_connection = connect(args.database)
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
