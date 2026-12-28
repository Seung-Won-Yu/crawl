"""원천(raws) → 전처리 → 영리 판정 → 수집 대상 뷰를 시험용 DB에서 실제 SQL로 확인한다."""
from __future__ import annotations

import os
import unittest
from unittest import mock

import psycopg2

from payload import contact_quality
from tests.support import pg
from tests.test_contact_quality import PHONES


def raw_row(crno: str, **values: str | None) -> dict[str, str | None]:
    return {"crno": crno, "corpNm": "표본회사", **values}


class PreprocessSqlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        env = pg.environment()
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        cls.addClassCleanup(patcher.stop)
        from tests.support import db

        cls.db = db
        db.reset()
        cls.connection = db.connect_admin()
        cls.addClassCleanup(cls.connection.close)

    def rebuild(self, rows: list[dict[str, str | None]]) -> dict[str, dict]:
        from ax_db_updater import preprocess_sql
        with self.connection.cursor() as cursor:
            cursor.execute("TRUNCATE raws, contacts, companies, company_status, profit_status, preprocessed")
            for row in rows:
                columns = ", ".join(f'"{name}"' for name in row)
                marks = ", ".join(["%s"] * len(row))
                cursor.execute(f"INSERT INTO raws ({columns}) VALUES ({marks})", list(row.values()))
            cursor.execute(preprocess_sql.NEW_LIST_SQL)
            cursor.execute(preprocess_sql.UPSERT_LIST_SQL)
            cursor.execute(preprocess_sql.PROFIT_SQL)
        self.connection.commit()
        return self.db.select(self.connection, "SELECT * FROM preprocessed", key="crno")

    def test_newest_non_null_value_wins_per_field(self) -> None:
        crno = "9999110000001"
        rows = self.rebuild(
            [
                raw_row(crno, corpNm="옛이름", enpTlno="02-0101-1234", bzno="000-00-00001", lastOpegDt="2024-01-01"),
                raw_row(crno, corpNm="(주) 새 이름", enpTlno="", enpHmpgUrl="WWW.Sample.example/", lastOpegDt="2025-01-01"),
            ]
        )
        self.assertEqual({crno}, set(rows))
        row = rows[crno]
        self.assertEqual("(주) 새 이름", row["corpNm"])
        self.assertEqual("새이름", row["corpNm_norm"])
        self.assertEqual("02-0101-1234", row["enpTlno"])
        self.assertEqual("0201011234", row["enpTlno_norm"])
        self.assertEqual("0000000001", row["bzno"])
        self.assertEqual("www.sample.example", row["enpHmpgUrl_norm"])
        self.assertFalse(row["bzno_shared"])

    def test_unusable_crno_is_dropped(self) -> None:
        rows = self.rebuild(
            [raw_row("999911-0000002"), raw_row("123"), raw_row("0000000000000"), raw_row("")]
        )
        self.assertEqual({"9999110000002"}, set(rows))

    def test_field_formats(self) -> None:
        rows = self.rebuild(
            [
                raw_row("9999110000003", enpEstbDt="20010203", enpStacMm="12", enpEmpeCnt="17", fssCorpChgDtm="2020/01/02"),
                raw_row("9999110000004", enpEstbDt="2001-02-03", enpStacMm="13", enpEmpeCnt="열명", smenpYn="?"),
            ]
        )
        first, second = rows["9999110000003"], rows["9999110000004"]
        self.assertEqual("2001-02-03", str(first["enpEstbDt"]))
        self.assertEqual(("12", 17), (first["enpStacMm"], first["enpEmpeCnt"]))
        self.assertEqual("2020-01-02 00:00:00", str(first["fssCorpChgDtm"]))
        self.assertEqual("2001-02-03", str(second["enpEstbDt"]))
        self.assertEqual((None, None, None), (second["enpStacMm"], second["enpEmpeCnt"], second["smenpYn"]))

    def test_homepage_garbage_becomes_null(self) -> None:
        values = ["없음", "-", "http://", "n/a", "준비중", "http://a.example/path ", "가나다"]
        rows = self.rebuild(
            [raw_row(f"99991100001{index:02d}", enpHmpgUrl=value) for index, value in enumerate(values)]
        )
        actual = [rows[f"99991100001{index:02d}"]["enpHmpgUrl_norm"] for index in range(len(values))]
        self.assertEqual([None, None, None, None, None, "http://a.example/path", None], actual)

    def test_phone_rule_matches_python_twin(self) -> None:
        """SQL 정규화와 contact_quality.clean_phone이 같은 판정을 내리는지 한 표로 묶는다."""
        values = [value for value in PHONES if value]
        rows = self.rebuild(
            [raw_row(f"99991100002{index:02d}", enpTlno=value) for index, value in enumerate(values)]
        )
        for index, value in enumerate(values):
            with self.subTest(value=value):
                expected = contact_quality.clean_phone(value)
                self.assertEqual(
                    contact_quality.digits(expected) or None,
                    rows[f"99991100002{index:02d}"]["enpTlno_norm"],
                )

    def test_profit_rule(self) -> None:
        cases = {
            "9999110000300": ("가온정밀", None, True),
            "9999210000301": ("가온문화원", None, False),
            "9999360000302": ("가온협동조합", None, False),
            "9999360000303": ("가온영농조합법인", None, True),
            "9999440000304": ("(주)가온", None, True),
            "9999110000305": ("농업회사법인(주)가온", "기타", True),
            "9999990000306": ("재단법인 가온", None, False),
            "9999990000307": ("가온진흥원", None, False),
            "9999990000308": ("가온전기공사", None, True),
        }
        self.rebuild([raw_row(crno, corpNm=name, corpDcdNm=dcd) for crno, (name, dcd, _) in cases.items()])
        actual = self.db.select(self.connection, "SELECT crno, is_for_profit FROM profit_status", key="crno")
        for crno, (name, _, expected) in cases.items():
            with self.subTest(name=name):
                self.assertEqual(expected, actual[crno]["is_for_profit"])

    def test_crawl_targets_view(self) -> None:
        self.rebuild(
            [
                raw_row("9999110000400", bzno="0000000400"),
                raw_row("9999110000401", bzno="0000000401"),
                raw_row("9999210000402", bzno="0000000402"),
                # 같은 사업자번호를 쓰는 두 법인 → 최신 개업일 쪽 하나만
                raw_row("9999110000403", bzno="0000000403", lastOpegDt="2020-01-01"),
                raw_row("9999110000404", bzno="0000000403", lastOpegDt="2024-01-01"),
            ]
        )
        statuses = {
            "9999110000400": "계속사업자",
            "9999110000401": "폐업자",
            "9999210000402": "계속사업자",
            "9999110000403": "계속사업자",
            "9999110000404": "계속사업자",
        }
        with self.connection.cursor() as cursor:
            for crno, status in statuses.items():
                cursor.execute("INSERT INTO company_status VALUES (%s, %s, CURRENT_DATE)", (crno, status))
        self.connection.commit()
        targets = self.db.select(self.connection, "SELECT crno FROM crawl_targets", key="crno")
        self.assertEqual({"9999110000400", "9999110000404"}, set(targets))


if __name__ == "__main__":
    unittest.main()
