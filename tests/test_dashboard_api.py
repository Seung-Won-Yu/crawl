"""대시보드 API: 조회 결과, 필터, DB가 꺼졌을 때, 수집 실행 권한."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock

from fastapi.testclient import TestClient

import dashboard_api
from dashboard import facets, queries
from dashboard.pipeline_control import PipelineControl, PipelineError
from tests.support import db, pg
from tests.support.processes import Watched, left_behind, wait_until_closed

COMPANIES = [
    # 번호, 회사명, 대표, 업종, 주소, 회사 형태, 직원 수, 상태, 수집일
    ("9999000000001", "한빛정밀", "김가온", "기계 제조업", "경기도 수원시 영통구 가상로 1", "중소기업", "31명", "SUCCESS", "2026-01-03"),
    ("9999000000002", "누리100%식품", "이다온", "도매업", "부산 강서구 없는로 2", "대기업", "1,200명", "CHECK", "2026-01-02"),
    ("9999000000003", "솔잎_소프트", "박누리", "소프트웨어 개발", "", None, None, "FAILED", "2026-01-01"),
]
CONTACTS = [
    ("9999000000001", "email", "info@hanbit.example"),
    ("9999000000001", "phone_number", "031-012-3456"),
    ("9999000000002", "phone_number", "051-012-3456"),
]
LOCAL = {"host": "127.0.0.1:8000"}


def client(peer: str = "127.0.0.1", **headers: str) -> TestClient:
    return TestClient(
        dashboard_api.app,
        client=(peer, 50000),
        headers={**LOCAL, **headers},
        raise_server_exceptions=False,
    )


class QueryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.enterClassContext(mock.patch.dict(os.environ, pg.environment()))
        db.reset()
        connection = db.connect_admin()
        with connection, connection.cursor() as cursor:
            for row in COMPANIES:
                cursor.execute('INSERT INTO preprocessed (crno, "corpNm") VALUES (%s, %s)', row[:2])
                cursor.execute(
                    "INSERT INTO companies (crno, company_name, owner, industry, company_address, "
                    "company_type, employee_count, status, update_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    row,
                )
            for contact in CONTACTS:
                cursor.execute(
                    "INSERT INTO contacts (crno, contact_type, contact_value) VALUES (%s, %s, %s)", contact
                )
            for year, sales in ((2023, 100), (2024, 150)):
                cursor.execute(
                    "INSERT INTO company_financial_summary_yearly (crno, biz_year, bas_dt, enp_sale_amt) "
                    "VALUES (%s, %s, %s, %s)",
                    (COMPANIES[0][0], year, f"{year}1231", sales),
                )
            cursor.execute(
                "INSERT INTO company_financial_summary_latest (crno, biz_year, bas_dt, enp_sale_amt) "
                "VALUES (%s, 2024, '20241231', 150)",
                (COMPANIES[0][0],),
            )
        connection.close()
        writer = facets.connect()
        cls.addClassCleanup(writer.close)
        cls.writer = writer
        facets.sync_facets(writer, log=lambda *_: None)

    def setUp(self) -> None:
        dashboard_api.stats_cache._value = None
        self.enterContext(mock.patch.object(dashboard_api.facets, "request"))

    def names(self, **params: Any) -> list[str]:
        response = client().get("/api/companies", params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return [row["company_name"] for row in response.json()["companies"]]

    def test_filters(self) -> None:
        self.assertEqual(self.names(region=["경기도", "부산광역시"]), ["누리100%식품", "한빛정밀"])
        self.assertEqual(self.names(district="강서구"), ["누리100%식품"])
        self.assertEqual(self.names(district="미확인"), ["솔잎_소프트"])
        self.assertEqual(self.names(scale=["중소기업", "미확인"]), ["솔잎_소프트", "한빛정밀"])
        self.assertEqual(self.names(employees="300+"), ["누리100%식품"])
        self.assertEqual(self.names(contact="has"), ["한빛정밀"])
        self.assertEqual(self.names(contact="none"), ["누리100%식품", "솔잎_소프트"])
        self.assertEqual(len(self.names(contact=["has", "none"])), 3)
        self.assertEqual(self.names(status="check", region="경기도"), [])

    def test_search(self) -> None:
        self.assertEqual(self.names(query="한빛"), ["한빛정밀"])
        self.assertEqual(self.names(query="이다온"), ["누리100%식품"])
        self.assertEqual(self.names(query="999900-0000003"), ["솔잎_소프트"])
        self.assertEqual(self.names(query="%"), ["누리100%식품"], "%는 글자 그대로 찾는다")
        self.assertEqual(self.names(query="_"), ["솔잎_소프트"], "_는 글자 그대로 찾는다")
        self.assertEqual(self.names(query="\\"), [])

    def test_sort_and_pages(self) -> None:
        self.assertEqual(self.names(sort="updated"), ["한빛정밀", "누리100%식품", "솔잎_소프트"])
        self.assertEqual(self.names(sort="sales")[0], "한빛정밀")
        self.assertEqual(self.names(sort="updated", page=2, page_size=2), ["솔잎_소프트"])
        self.assertEqual(client().get("/api/companies", params={"page": 0}).status_code, 422)

    def test_detail(self) -> None:
        company = client().get("/api/companies/9999000000001").json()
        self.assertEqual((company["sido"], company["district"]), ("경기도", "수원시"))
        self.assertEqual(company["scale"]["group"], "중소기업")
        self.assertEqual(company["scale"]["employee_band"], "10-49")
        self.assertEqual((company["financials"]["sales"], company["financials"]["prev_sales"]), ("150", "100"))
        self.assertTrue(company["flags"]["has_email"])
        self.assertEqual(client().get("/api/companies/none").status_code, 404)
        history = client().get("/api/companies/9999000000001/financial-history").json()["entries"]
        self.assertEqual([(item["year"], item["sales"]) for item in history], [(2023, 100), (2024, 150)])

    def test_stats(self) -> None:
        stats = client().get("/api/stats").json()
        self.assertEqual((stats["total"], stats["contactable"], stats["with_financials"]), (3, 2, 1))
        self.assertEqual(stats["flags"]["has_email_or_sns"], 1)
        self.assertEqual(stats["districts"]["부산광역시"], [{"key": "강서구", "count": 1}])
        self.assertEqual(stats["data_dates"]["financial"], "20241231")
        self.assertTrue(stats["data_dates"]["crawled"].startswith("2026-01-0"))

    def test_list_matches_filter_table(self) -> None:
        """목록 행에 표시하는 값과 필터가 쓰는 값이 같아야 한다."""
        connection = db.connect_admin()
        self.addCleanup(connection.close)
        stored = db.select(connection, "SELECT * FROM company_facets", key="crno")
        for company in queries.companies(connection, [row[0] for row in COMPANIES]):
            row = stored[company["id"]]
            self.assertEqual(company["sido"] or "미확인", row["region"])
            self.assertEqual(company["district"], row["district"])
            self.assertEqual(company["industry_group"], row["industry_group"])
            self.assertEqual(company["scale"]["group"], row["scale_group"])
            self.assertEqual(company["scale"]["employee_band"], row["employee_band"])

    def test_facets_follow_changes(self) -> None:
        admin = db.connect_admin()
        self.addCleanup(admin.close)

        def facet(crno: str) -> dict[str, Any]:
            with admin:
                return db.select(admin, "SELECT * FROM company_facets", key="crno").get(crno, {})

        def change(query: str) -> None:
            with admin, admin.cursor() as cursor:
                cursor.execute(query)

        change("INSERT INTO preprocessed (crno) VALUES ('9999000000009')")
        change("INSERT INTO companies (crno, company_name, status) VALUES ('9999000000009', '새기업', 'FAILED')")
        facets.sync_facets(self.writer, log=lambda *_: None)
        self.assertEqual(facet("9999000000009")["sort_name"], "새기업")

        change("INSERT INTO contacts (crno, contact_type, contact_value) VALUES ('9999000000009', 'fax_number', '02-0123-4567')")
        facets.refresh_columns(facets.REFRESH_CONTACTS_SQL)
        self.assertTrue(facet("9999000000009")["has_fax"])
        change("DELETE FROM contacts WHERE crno = '9999000000009'")
        facets.refresh_columns(facets.REFRESH_CONTACTS_SQL)
        self.assertFalse(facet("9999000000009")["has_fax"])

        change("INSERT INTO company_financial_summary_latest (crno, biz_year, bas_dt, enp_sale_amt) VALUES ('9999000000009', 2024, '20241231', 7)")
        facets.refresh_columns(facets.REFRESH_FINANCIALS_SQL)
        self.assertEqual((facet("9999000000009")["has_financials"], facet("9999000000009")["sales"]), (True, 7))
        change("DELETE FROM company_financial_summary_latest WHERE crno = '9999000000009'")
        facets.refresh_columns(facets.REFRESH_FINANCIALS_SQL)
        self.assertEqual((facet("9999000000009")["has_financials"], facet("9999000000009")["sales"]), (False, None))

        change("DELETE FROM companies WHERE crno = '9999000000009'")
        facets.sync_facets(self.writer, log=lambda *_: None)
        self.assertEqual(facet("9999000000009"), {})


class DatabaseDownTest(unittest.TestCase):
    def test_every_query_explains_itself(self) -> None:
        off = {"POSTGRES_HOST": "127.0.0.1", "POSTGRES_PORT": "1", "POSTGRES_PASSWORD": "x"}
        dashboard_api.stats_cache._value = None
        with mock.patch.dict(os.environ, off), mock.patch.object(dashboard_api.facets, "request"):
            for path in ("stats", "companies", "companies/1", "companies/1/financial-history", "health"):
                with self.subTest(path):
                    response = client().get(f"/api/{path}")
                    self.assertEqual(response.status_code, 503)
                    self.assertIn("DB에 연결할 수 없습니다", response.json()["detail"])


class BuiltPageTest(unittest.TestCase):
    """새로 빌드한 화면이 바로 보이도록, 브라우저가 무엇을 기억해도 되는지 알린다."""

    def test_only_hashed_files_are_kept(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            dist = Path(folder)
            (dist / "index.html").write_text("<html></html>", encoding="utf-8")
            (dist / "index-abc123.js").write_text("1", encoding="utf-8")
            built = dashboard_api.BuiltFiles(directory=dist)
            with mock.patch.object(dashboard_api, "DIST_DIR", dist):
                page = client().get("/")
            script = TestClient(built).get("/index-abc123.js")
            again = TestClient(built).get("/index-abc123.js", headers={"if-none-match": script.headers["etag"]})
        self.assertEqual((page.status_code, page.headers["cache-control"]), (200, "no-cache"))
        self.assertEqual((script.status_code, again.status_code), (200, 304))
        for response in (script, again):
            self.assertIn("immutable", response.headers["cache-control"])


class PipelineAccessTest(unittest.TestCase):
    def setUp(self) -> None:
        self.pipeline = self.enterContext(mock.patch.object(dashboard_api, "pipeline"))
        self.pipeline.start.return_value = "run"
        self.pipeline.stop.return_value = "run"
        self.pipeline.status.side_effect = lambda: {"running": False, "current": {"run_id": "run"}, "history": []}
        self.pipeline.log_tail.return_value = "로그"

    def test_this_computer_is_allowed(self) -> None:
        for headers in ({}, {"origin": "http://127.0.0.1:8000"}, {"host": "localhost:4173", "origin": "http://localhost:4173"}):
            self.assertEqual(client(**headers).post("/api/pipeline/run", json={}).status_code, 200, headers)
        status = client().get("/api/pipeline/status").json()
        self.assertEqual((status["can_control"], status["current"]["log_tail"]), (True, "로그"))
        self.pipeline.start.assert_called_with(limit=None, skip_existing=True, dry_run=False)

    def test_local_page_through_the_dev_server_is_allowed(self) -> None:
        for peer in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            headers = {"x-forwarded-for": peer, "x-forwarded-host": "localhost:5173", "x-forwarded-proto": "http"}
            self.assertEqual(client(**headers).post("/api/pipeline/stop").status_code, 200, peer)

    def test_others_are_refused(self) -> None:
        cases = {
            "다른 웹사이트": client(origin="https://evil.example"),
            "출처를 숨긴 페이지": client(origin="null"),
            "다른 주소로 접속": client(host="pyxis.example"),
            "사내망의 다른 컴퓨터": client("192.168.0.20", host="192.168.0.10:8000"),
            "터널": client(**{"x-forwarded-for": "203.0.113.5"}),
            "개발 서버를 거친 다른 컴퓨터": client(**{"x-forwarded-for": "::ffff:192.168.0.20"}),
            "여러 번 거친 다른 컴퓨터": client(**{"x-forwarded-for": "203.0.113.5, 127.0.0.1"}),
            "다른 주소로 연 개발 서버": client(**{"x-forwarded-for": "127.0.0.1", "x-forwarded-host": "pyxis.example"}),
            "원래 주소를 넘기지 않은 중계": client(**{"x-forwarded-proto": "https"}),
        }
        for name, outsider in cases.items():
            with self.subTest(name):
                self.assertEqual(outsider.post("/api/pipeline/run", json={}).status_code, 403)
                self.assertEqual(outsider.post("/api/pipeline/stop").status_code, 403)
                status = outsider.get("/api/pipeline/status").json()
                self.assertFalse(status["can_control"])
                self.assertNotIn("log_tail", status["current"])
        self.pipeline.start.assert_not_called()
        self.pipeline.stop.assert_not_called()

    def test_opt_in_for_remote(self) -> None:
        with mock.patch.dict(os.environ, DASHBOARD_ALLOW_REMOTE_PIPELINE="1"):
            self.assertEqual(client("192.168.0.20").post("/api/pipeline/run", json={}).status_code, 200)

    def test_bad_limit(self) -> None:
        self.assertEqual(client().post("/api/pipeline/run", json={"limit": 0}).status_code, 422)


class PipelineControlTest(unittest.TestCase):
    """실제 프로그램을 켜고 끈다.

    표본 기업에는 주소·대표자·사업자번호가 없어 찾아볼 것이 없으므로 외부 요청이 나가지
    않는다. 혹시 나가더라도 없는 프록시로 보내 막는다.
    """

    def setUp(self) -> None:
        self.enterContext(mock.patch.dict(os.environ, pg.environment()))
        db.reset()
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.control = PipelineControl(self.root)
        nowhere = "http://127.0.0.1:1"
        self.enterContext(
            mock.patch.dict(
                os.environ,
                CRAWL_BACKUP_DIR=str(self.root / "backup"),
                CRAWL_PROXIES=nowhere,
                HTTP_PROXY=nowhere,
                HTTPS_PROXY=nowhere,
            )
        )

    def insert_targets(self, count: int) -> None:
        connection = db.connect_admin()
        with connection, connection.cursor() as cursor:
            for index in range(count):
                crno = f"99990000{index:05d}"
                cursor.execute("INSERT INTO preprocessed (crno, \"corpNm\") VALUES (%s, '표본')", (crno,))
                cursor.execute("INSERT INTO company_status (crno, status) VALUES (%s, '계속사업자')", (crno,))
                cursor.execute("INSERT INTO profit_status (crno, is_for_profit) VALUES (%s, TRUE)", (crno,))
        connection.close()

    def saved(self) -> int:
        connection = db.connect_admin()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM companies")
                return cursor.fetchone()[0]
        finally:
            connection.close()

    def wait(self, phase: str, seconds: float = 20) -> dict[str, Any]:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            current = self.control.status()["current"]
            if current and current["phase"] == phase:
                if not current["running"]:
                    wait_until_closed(self.control)
                return current
            time.sleep(0.05)
        self.fail(f"{phase} 단계가 되지 않음: {current}\n{self.control.log_tail(current['run_id'])}")

    def test_dry_run_finishes(self) -> None:
        self.insert_targets(2)
        with mock.patch.dict(os.environ, CRAWL_PROXIES="http://user:hidden-word@proxy.example:1,direct"):
            run_id = self.control.start(limit=3, skip_existing=True, dry_run=True)
            current = self.wait("done")
        self.assertEqual((current["run_id"], current["running"]), (run_id, False))
        self.assertEqual((current["company_count"], self.saved()), (2, 0))
        log = (self.root / run_id / "pipeline.log").read_text(encoding="utf-8")
        self.assertIn("수집 대상", log)
        self.assertNotIn("hidden-word", log, "프록시 비밀번호가 로그에 남으면 안 된다")

    def test_full_run_in_two_lanes(self) -> None:
        self.insert_targets(7)
        with mock.patch.dict(os.environ, CRAWL_PROXIES="http://127.0.0.1:1,http://127.0.0.1:2"):
            self.control.start(limit=5, skip_existing=True, dry_run=False)
            with self.assertRaisesRegex(PipelineError, "연락처 수집이 돌고"):
                self.control.start(limit=5, skip_existing=True, dry_run=False)
            current = self.wait("done")
        progress = current["progress"]
        self.assertEqual((progress["total"], progress["done"], progress["saved"]), (5, 5, 5))
        self.assertEqual(progress["statuses"], {"failed": 5})
        self.assertEqual(self.saved(), 5)

    def test_stop_saves_finished_and_leaves_nothing_running(self) -> None:
        self.insert_targets(120)  # 50개를 저장하고 10초 쉬는 사이에 멈춘다
        self.control.start(limit=None, skip_existing=True, dry_run=False)
        deadline = time.monotonic() + 20
        while self.saved() < 50 and time.monotonic() < deadline:
            time.sleep(0.05)
        self.control.stop()
        current = self.wait("stopped", seconds=15)
        self.assertFalse(current["running"])
        self.assertEqual(self.saved(), 50)
        self.assertEqual(current["progress"]["saved"], 50)
        self.assertEqual(left_behind(current), [], "레인이 남아 있으면 안 된다")
        with self.assertRaisesRegex(PipelineError, "돌고 있는 작업이 없습니다"):
            self.control.stop()

    def bystander(self) -> subprocess.Popen[bytes]:
        """작업보다 먼저 켜져 있던 상관없는 프로그램."""
        process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], start_new_session=True)
        self.addCleanup(process.wait, 10)
        self.addCleanup(process.kill)
        return process

    def test_force_stop_ends_only_what_the_run_started(self) -> None:
        bystander = self.bystander()
        run_id = self.control._launch(lambda: ["-m", "tests.support.stubborn_run"])
        current = self.wait("working")
        started = Watched([current["pid"], *current["children"]])
        self.control.stop()
        self.wait("stopping")
        self.assertEqual(len(started.running(seconds=0)), 3, "한 번 눌러서는 멈추지 않는 작업이다")
        self.assertEqual(self.control.stop(), run_id)
        self.wait("stopped")
        self.assertEqual(started.running(), [], "작업이 켠 것은 모두 꺼져야 한다")
        self.assertIsNone(bystander.poll(), "먼저 켜져 있던 프로그램은 남아야 한다")

    @unittest.skipUnless(sys.platform == "win32", "Windows는 끝난 프로그램의 번호를 금방 다시 쓴다")
    def test_stop_spares_whoever_got_the_number(self) -> None:
        """수집 프로그램이 예고 없이 끝나고, 그 번호를 나중에 켜진 다른 프로그램이 물려받았다."""
        started = datetime.now() - timedelta(minutes=1)
        heir = self.bystander()
        folder = self.root / "20260101_000000"
        folder.mkdir()
        state = {
            "phase": "stopping",
            "pid": heir.pid,
            "started_at": started.isoformat(timespec="seconds"),
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        }
        (folder / "state.json").write_text(json.dumps(state), encoding="utf-8")
        with self.assertRaisesRegex(PipelineError, "돌고 있는 작업이 없습니다"):
            self.control.stop()
        self.assertEqual(self.control.status()["current"]["phase"], "failed")
        with self.assertRaises(subprocess.TimeoutExpired, msg="번호를 물려받은 프로그램은 남아야 한다"):
            heir.wait(1)

    def test_vanished_run_is_reported_as_failed(self) -> None:
        folder = self.root / "20260101_000000"
        folder.mkdir()
        (folder / "state.json").write_text('{"phase": "crawling", "pid": 999999, "started_at": "2026-01-01T00:00:00"}')
        status = self.control.status()
        self.assertEqual((status["running"], status["current"]["phase"]), (False, "failed"))
        self.assertIn("예고 없이", status["current"]["error"])

    def test_failure_reason_is_kept(self) -> None:
        with mock.patch.dict(os.environ, POSTGRES_PORT="1"):
            self.control.start(limit=1, skip_existing=True, dry_run=True)
            current = self.wait("failed")
        self.assertIn("OperationalError", current["error"])

    def test_old_logs_are_redacted(self) -> None:
        (self.root / "old").mkdir()
        (self.root / "old" / "pipeline.log").write_text("proxy=http://user:hidden-word@proxy.example:1\n")
        self.assertNotIn("hidden-word", self.control.log_tail("old"))


if __name__ == "__main__":
    unittest.main()
