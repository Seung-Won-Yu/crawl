"""직접 실행하는 명령 두 가지를 끝까지 돌린다: 재무 받기 → 적재, 연락처 정리."""
from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

import cleanup_contacts
import load_financial_postgres
from ax_db_updater import download_financial_info_csv, public_api
from common import config
from dashboard import facets
from tests.support import db, pg

CRNO, OTHER = "9999000000001", "9999000000002"


def statement(year: int, code: str, sales: str, *, base: str | None = None, crno: str = CRNO) -> dict[str, Any]:
    return {"crno": crno, "bizYear": str(year), "basDt": base or f"{year}1231", "fnclDcd": code,
            "fnclDcdNm": code, "enpSaleAmt": sales, "enpBzopPft": "10", "enpTastAmt": "NA"}


STATEMENTS = [
    statement(2023, "120", "900"), statement(2023, "110", "1000"),  # 같은 해면 연결(110)이 먼저
    statement(2024, "120", "1200", base="20240630"), statement(2024, "120", "1500"),  # 같은 종류면 최근 기준일
    statement(2024, "120", "없음", crno=OTHER),
]


def run(module: Any, *args: str) -> str:
    output = io.StringIO()
    with mock.patch.object(sys, "argv", [module.__name__, *args]), redirect_stdout(output):
        if code := module.main():
            raise AssertionError(f"{module.__name__} 종료 코드 {code}: {output.getvalue()}")
    return output.getvalue()


class Maintenance(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(mock.patch.dict(os.environ, {**pg.environment(), "API_SERVICE_KEY": "sample-key"}))
        db.reset()
        connection = self.enterContext(closing(db.connect_admin()))
        connection.autocommit = True
        self.cursor = connection.cursor()
        for crno in (CRNO, OTHER):
            self.cursor.execute('INSERT INTO preprocessed (crno, "corpNm") VALUES (%s, %s)', (crno, "표본"))
            self.cursor.execute(
                "INSERT INTO companies (crno, company_name, status) VALUES (%s, '표본', 'SUCCESS')", (crno,)
            )

    def rows(self, query: str) -> list[tuple[Any, ...]]:
        self.cursor.execute(query)
        return self.cursor.fetchall()

    def sync_facets(self) -> None:
        with closing(facets.connect()) as connection:
            facets.sync_facets(connection, log=lambda *_: None)

    def test_financials_from_api_to_screen(self) -> None:
        def fetch_page(url: str, key: str, page: int, size: int) -> tuple[int, int, list[dict[str, Any]]]:
            items = STATEMENTS if url.endswith("getSummFinaStat_V2") else []
            return page, len(items), items[(page - 1) * size : page * size]

        self.sync_facets()
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "financial.csv")
            with mock.patch.object(public_api, "fetch_page", fetch_page):
                run(download_financial_info_csv, "--output", path, "--page-size", "2", "--workers", "2")
            run(load_financial_postgres, "--raw-csv", path)
            self.assertEqual([(0,)], self.rows("SELECT count(*) FROM financial_statements_raw"))
            run(load_financial_postgres, "--raw-csv", path, "--apply")
            run(load_financial_postgres, "--raw-csv", path, "--apply")  # 다시 넣어도 늘지 않는다

        self.assertEqual([(5,)], self.rows("SELECT count(*) FROM financial_statements_raw"))
        yearly = self.rows(
            "SELECT biz_year, fncl_dcd, enp_sale_amt::int, enp_tast_amt FROM company_financial_summary_yearly "
            f"WHERE crno = '{CRNO}' ORDER BY biz_year"
        )
        self.assertEqual([(2023, "110", 1000, None), (2024, "120", 1500, None)], yearly)
        self.assertEqual(
            [(CRNO, True, 1500), (OTHER, True, None)],
            self.rows("SELECT crno, has_financials, sales::int FROM company_facets ORDER BY crno"),
        )

    def test_renamed_accounts_get_the_same_permissions(self) -> None:
        with mock.patch.dict(os.environ, POSTGRES_USER="reader_renamed", DB_USER="writer_renamed"):
            db.reset()
            with closing(config.connect("crawler", application_name="test")) as connection, connection.cursor() as cursor:
                cursor.execute("SELECT current_user, (SELECT count(*) FROM crawl_targets)")
                self.assertEqual(cursor.fetchone(), ("reader_renamed", 0))
                cursor.execute("DELETE FROM company_facets")
            with closing(config.connect("uploader", application_name="test")) as connection, connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM crawl_targets")

    def test_contact_cleanup(self) -> None:
        before = [
            (CRNO, "phone_number", "02-123-4567"), (CRNO, "phone_number", "82-2-123-4567"),
            (CRNO, "email", "logo@2x.png"), (OTHER, "phone_number", "82-31-123-4567"), (OTHER, "email", "a@b.example"),
        ]
        for row in before:
            self.cursor.execute(
                "INSERT INTO contacts (crno, contact_type, contact_value) VALUES (%s, %s, %s)", row
            )
        self.sync_facets()
        query = "SELECT crno, contact_type, contact_value FROM contacts ORDER BY contacts_id"
        run(cleanup_contacts)
        self.assertEqual(before, self.rows(query))
        run(cleanup_contacts, "--apply", "--normalize")
        self.assertEqual(
            [before[0], (OTHER, "phone_number", "031-123-4567"), before[4]], self.rows(query)
        )
        self.assertEqual(
            [(CRNO, False), (OTHER, True)], self.rows("SELECT crno, has_email FROM company_facets ORDER BY crno")
        )


if __name__ == "__main__":
    unittest.main()
