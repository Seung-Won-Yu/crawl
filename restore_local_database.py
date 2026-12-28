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
from payload import backup, loader

SCHEMA_DIR = config.PROJECT_ROOT / "database"
# 앞의 파일이 만든 테이블을 뒤의 파일이 쓰므로 순서를 지킨다.
SCHEMA_FILES = (
    "local_recovery_schema.sql",
    "financial_tables.sql",
    "crawl_targets.sql",
    "company_facets.sql",
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--database", default=config.database_name())
    parser.add_argument("--apply", action="store_true", help="실제로 만든다 (없으면 계획만 출력)")
    parser.add_argument(
        "--reset-passwords",
        action="store_true",
        help="이미 있는 db_crawler/db_uploader 계정의 비밀번호를 .env 값으로 바꾼다.",
    )
    parser.add_argument(
        "--load-crawler-payload",
        action="store_true",
        help="수집 결과 사본도 DB에 넣는다. 원천 데이터(preprocessed)가 채워져 있어야 한다.",
    )
    parser.add_argument("--payload-dir", type=Path, default=config.CRAWL_BACKUP_DIR, help="수집 결과 사본 폴더")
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


# 수집·조회 계정에는 쓰는 만큼만 연다. 계정 이름은 .env에서 바꿀 수 있어 SQL 파일에 적지 않는다.
CRAWLER_GRANTS = (
    "SELECT ON public.preprocessed",
    "SELECT ON public.crawl_targets",
    "SELECT, INSERT, UPDATE, DELETE ON public.company_facets",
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
    company_rows: list[dict] = []
    contact_rows: list[dict] = []
    if args.load_crawler_payload:
        company_rows, contact_rows = backup.read_all(args.payload_dir)
        loader.validate_payloads(company_rows, contact_rows)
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
            loader.validate_schema(crawler_connection)
            unknown = loader.unknown_crnos(crawler_connection, company_rows)
            if unknown:
                raise SystemExit(
                    f"preprocessed에 없는 기업 {len(unknown)}개의 수집 결과는 저장할 수 없습니다. "
                    "ax_db_updater/rebuild_database_streaming.py로 원천 데이터를 먼저 채우세요. "
                    f"(예: {', '.join(unknown[:5])})"
                )
            loader.load_rows(crawler_connection, company_rows, contact_rows)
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
