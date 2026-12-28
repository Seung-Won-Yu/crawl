"""시험용 DB에 스키마를 만들고 조회하는 도우미. tests.support.pg가 띄운 클러스터에만 붙는다."""
from __future__ import annotations

import io
from contextlib import redirect_stdout
from typing import Any
from unittest import mock

import psycopg2
from psycopg2.extras import RealDictCursor

from common import config

from . import pg

DATABASE = "pyxis_test"


def _connect(database: str, user: str):
    return psycopg2.connect(
        host="127.0.0.1", port=pg.start(), dbname=database, user=user, password=pg.PASSWORD
    )


def connect_admin():
    return _connect(DATABASE, "postgres")


def reset() -> None:
    """시험용 DB를 지우고 restore_local_database.py로 새로 만든다 (pg.environment() 안에서만)."""
    connection = _connect("postgres", "postgres")
    connection.autocommit = True
    with connection.cursor() as cursor:
        cursor.execute(f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)")
    connection.close()

    import restore_local_database

    if config.database_name() != DATABASE or config.env("POSTGRES_PORT") != str(pg.start()):
        raise RuntimeError("시험용 DB 환경이 아닙니다")
    with mock.patch("sys.argv", ["restore", "--apply"]), redirect_stdout(io.StringIO()):
        restore_local_database.main()


def select(connection, query: str, *, key: str) -> dict[str, dict[str, Any]]:
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(query)
        return {row[key]: dict(row) for row in cursor.fetchall()}
