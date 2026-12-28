"""시험용 DB에 스키마를 만들고 조회하는 도우미. tests.support.pg가 띄운 클러스터에만 붙는다."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path
from typing import Any

import psycopg2
from psycopg2.extras import RealDictCursor

from . import pg

ROOT = Path(__file__).resolve().parents[2]
DATABASE = "pyxis_test"


def _connect(database: str, user: str):
    return psycopg2.connect(
        host="127.0.0.1", port=pg.start(), dbname=database, user=user, password=pg.PASSWORD
    )


def connect_admin():
    return _connect(DATABASE, "postgres")


def reset() -> None:
    """시험용 DB를 새로 만들고 저장소의 스키마를 적용한다."""
    connection = _connect("postgres", "postgres")
    connection.autocommit = True
    with connection.cursor() as cursor:
        cursor.execute(f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)")
        cursor.execute(f"CREATE DATABASE {DATABASE}")
        for role in ("db_crawler", "db_uploader"):
            cursor.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,))
            if cursor.fetchone() is None:
                cursor.execute(f"CREATE ROLE {role} LOGIN PASSWORD %s", (pg.PASSWORD,))
    connection.close()

    connection = connect_admin()
    with connection.cursor() as cursor:
        for name in ("local_recovery_schema.sql", "financial_tables.sql", "crawl_targets.sql"):
            cursor.execute((ROOT / "database" / name).read_text(encoding="utf-8"))
    connection.commit()
    connection.close()


def rebuild_module():
    path = str(ROOT / "ax_db_updater")
    if path not in sys.path:
        sys.path.insert(0, path)
    return importlib.import_module("rebuild_database_streaming")


def select(connection, query: str, *, key: str) -> dict[str, dict[str, Any]]:
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(query)
        return {row[key]: dict(row) for row in cursor.fetchall()}
