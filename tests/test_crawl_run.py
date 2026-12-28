"""수집기 한 레인을 시험용 DB와 가짜 웹 위에서 처음부터 끝까지 돌린다."""
from __future__ import annotations

import io
import json
import os
import signal
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

import requests

from common import files
from crawling import homepage, progress, runner
from payload import backup
from tests.support import db, pg
from tests.support.crawl import fake_crawler
from tests.support.fake_web import FakeWeb, Page
from tests.support.samples import Scenario, scenarios

UNREADABLE = "가람상사"  # 표본 가운데 예상과 다른 화면을 받는 기업
PREPROCESSED_COLUMNS = {
    "crno": "crno",
    "corpNm": "company_name",
    "bzno": "business_registration_number",
    "enpBsadr": "registered_address",
    "enpHmpgUrl": "homepage",
    "enpRprFnm": "representative",
    "enpTlno": "phone_number",
    "enpFxno": "fax_number",
    "sicNm": "source_industry",
    "enpMainBizNm": "source_business_overview",
    "enpEmpeCnt": "source_employee_count",
    "smenpYn": "source_small_company_yn",
}


def insert_companies(connection: Any, items: list[Scenario]) -> None:
    names = ", ".join(f'"{name}"' for name in PREPROCESSED_COLUMNS)
    holders = ", ".join(["%s"] * len(PREPROCESSED_COLUMNS))
    with connection, connection.cursor() as cursor:
        for item in items:
            values = [item.row[key] or None for key in PREPROCESSED_COLUMNS.values()]
            cursor.execute(f"INSERT INTO preprocessed ({names}) VALUES ({holders})", values)


def unreadable_finishes(position: int) -> Any:
    """기업이 끝나는 순서를 고정한다. 동시에 처리하므로 실제로는 매번 다르다.

    예상과 다른 화면을 받은 기업(UNREADABLE)은 뒤에 끝난 기업이 제대로 읽혀야 저장된다.
    """

    def ordered(futures: dict[Any, dict[str, str]]) -> Any:
        odd = [future for future, row in futures.items() if row["company_name"] == UNREADABLE]
        rest = [future for future in futures if future not in odd]
        return iter(rest[:position] + odd + rest[position:])

    return mock.patch.object(runner, "in_finished_order", ordered)


class RunTest(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(mock.patch.dict(os.environ, pg.environment()))
        db.reset()
        self.connection = db.connect_admin()
        self.addCleanup(self.connection.close)
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.items = [item for item in scenarios() if not item.name.startswith("saramin_")]
        insert_companies(self.connection, self.items)

    def crawl(self, *options: str, pages: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        """(종료 코드, 진행 상황)."""
        progress_file = self.folder / "progress.json"
        argv = [
            "runner", "--no-status-filter", "--group-pause", "0", "--group-size", "5",
            "--payload-dir", str(self.folder / "backup"), "--progress-file", str(progress_file), *options,
        ]
        if pages is None:
            pages = {url: page for item in self.items for url, page in item.pages.items()}
        with fake_crawler(pages) as (crawler, _), mock.patch("sys.argv", argv):
            with mock.patch.object(runner, "make_crawler", return_value=crawler):
                with redirect_stdout(io.StringIO()):
                    code = runner.run(runner.parse_args())
        return code, json.loads(progress_file.read_text(encoding="utf-8"))

    def rows(self, query: str) -> list[tuple[Any, ...]]:
        with self.connection, self.connection.cursor() as cursor:
            cursor.execute(query)
            return cursor.fetchall()

    def test_saves_every_company_and_resumes(self) -> None:
        code, state = self.crawl("--limit", "7")
        self.assertEqual((code, state["total"], state["saved"]), (0, 7, 7))
        self.assertEqual(self.rows("SELECT count(*) FROM companies"), [(7,)])

        code, state = self.crawl("--skip-existing")
        self.assertEqual((code, state["total"]), (0, len(self.items) - 7))
        self.assertEqual(self.rows("SELECT count(*) FROM companies"), [(len(self.items),)])
        self.assertEqual(
            self.rows("SELECT contact_value FROM contacts WHERE crno='9999000000001' AND contact_type='email'"),
            [("sales@hanbit-precision.example",)],
        )
        self.assertTrue(state["reasons"], "연락처를 얻지 못한 이유가 남아야 한다")

    def test_shards_do_not_overlap(self) -> None:
        totals = []
        for index in range(3):
            _, state = self.crawl("--shard-count", "3", "--shard-index", str(index))
            totals.append(state["saved"])
        self.assertEqual(sum(totals), len(self.items))
        self.assertEqual(self.rows("SELECT count(*) FROM companies"), [(len(self.items),)])

    def test_backup_restores_same_rows(self) -> None:
        self.crawl()
        before = self.rows("SELECT * FROM companies ORDER BY crno")
        contacts = "SELECT crno, contact_type, contact_value FROM contacts ORDER BY 1, 2, 3"
        contacts_before = self.rows(contacts)
        companies, contact_rows = backup.read_all(self.folder / "backup")
        self.rows("DELETE FROM contacts RETURNING 1")
        self.rows("DELETE FROM companies RETURNING 1")
        with runner.open_db() as connection:
            runner.loader.load_rows(connection, companies, contact_rows)
        self.assertEqual(self.rows("SELECT * FROM companies ORDER BY crno"), before)
        self.assertEqual(self.rows(contacts), contacts_before)

    def test_backup_merges_old_and_new_files(self) -> None:
        folder = self.folder / "mixed"
        (folder / "companies").mkdir(parents=True)
        (folder / "contacts").mkdir()
        old = [{"crno": "1", "status": "old"}, {"crno": "2", "status": "old"}]
        (folder / "companies.jsonl").write_text("\n".join(map(json.dumps, old)))
        (folder / "contacts.jsonl").write_text("\n".join(json.dumps({"crno": row["crno"], "from": "old"}) for row in old))
        backup.write_company(folder, {"crno": "2", "status": "new"}, [{"crno": "2", "from": "new"}])
        companies, contacts = backup.read_all(folder)
        self.assertEqual([(row["crno"], row["status"]) for row in companies], [("1", "old"), ("2", "new")])
        self.assertEqual([(row["crno"], row["from"]) for row in contacts], [("1", "old"), ("2", "new")])

    def test_one_broken_company_does_not_stop_the_run(self) -> None:
        real = runner.Crawler.process

        def process(crawler: Any, row: dict[str, str]) -> Any:
            if row["crno"].endswith("3"):
                raise ValueError("표본 오류")
            return real(crawler, row)

        with mock.patch.object(runner.Crawler, "process", process):
            code, state = self.crawl()
        self.assertEqual(code, 0)
        self.assertEqual(state["saved"] + state["error"], len(self.items))
        self.assertGreater(state["error"], 0)
        self.assertIn("처리 중 오류 (ValueError)", state["reasons"])

    def test_unreadable_source_is_not_saved_as_empty(self) -> None:
        self.crawl()
        before = self.rows("SELECT * FROM companies ORDER BY crno")
        contacts = self.rows("SELECT crno, contact_type, contact_value FROM contacts ORDER BY 1, 2, 3")

        blocked = {
            url: Page(status=403, body="") if "saramin" in url else page
            for item in self.items for url, page in item.pages.items()
        }
        code, state = self.crawl(pages=blocked)
        self.assertEqual(code, 1, "계속 거절당하면 수집을 멈춘다")
        self.assertEqual((state["done"], state["retry"], state["saved"]), (10, 10, 0))
        self.assertEqual(state["reasons"], {"사람인에서 요청을 거절함 (HTTP 403)": 10})
        self.assertEqual(self.rows("SELECT * FROM companies ORDER BY crno"), before)
        self.assertEqual(
            self.rows("SELECT crno, contact_type, contact_value FROM contacts ORDER BY 1, 2, 3"), contacts
        )

    def with_bizno(self, body: str) -> dict[str, Any]:
        return {
            url: Page(body) if "bizno.net" in url else page
            for item in self.items for url, page in item.pages.items()
        }

    def test_block_notice_with_normal_status_is_not_saved(self) -> None:
        code, state = self.crawl(pages=self.with_bizno("<p>비정상적인 접근이 감지되어 잠시 후 다시 이용해 주세요</p>"))
        self.assertEqual(code, 1)
        self.assertEqual(state["retry"], 10)
        self.assertTrue(all("비즈노" in reason for reason in state["reasons"]), state["reasons"])

    def test_unfamiliar_page_is_saved_only_when_others_work(self) -> None:
        first = next(url for url in self.items[0].pages if "bizno.net" in url)
        pages = {url: page for item in self.items for url, page in item.pages.items()} | {first: Page("<p>안내</p>")}
        code, state = self.crawl(pages=pages)
        self.assertEqual((code, state["saved"]), (0, len(self.items)), "한 곳만 이상하면 저장한다")

        before = self.rows("SELECT * FROM companies WHERE status = 'SUCCESS' ORDER BY crno")
        everywhere = {url: Page("<p>안내</p>") if "saramin" in url or "bizno" in url else page for url, page in pages.items()}
        self.rows("DELETE FROM contacts WHERE crno IN (SELECT crno FROM companies WHERE status <> 'SUCCESS') RETURNING 1")
        self.rows("DELETE FROM companies WHERE status <> 'SUCCESS' RETURNING 1")
        # 묶음(5개)을 넘겨 이어져도 앞 묶음의 의심스러운 결과까지 저장하지 않는다
        with mock.patch.object(runner, "MAX_UNREADABLE_IN_A_ROW", 7):
            code, state = self.crawl(pages=everywhere)
        self.assertEqual(code, 1)
        self.assertEqual(self.rows("SELECT * FROM companies ORDER BY crno"), before)

    def test_homepage_outage_keeps_earlier_contacts(self) -> None:
        self.crawl()
        success = "SELECT crno FROM companies WHERE status = 'SUCCESS' ORDER BY 1"
        before = self.rows(success)
        self.assertTrue(before)
        sources_only = {
            url: page
            for item in self.items for url, page in item.pages.items()
            if "saramin.co.kr" in url or "bizno.net" in url
        }
        code, _ = self.crawl(pages=sources_only)
        self.assertEqual(code, 0)
        self.assertEqual(self.rows(success), before)

    def stop_after_three(self, unreadable_at: int) -> tuple[int, int]:
        """3개가 끝났을 때 멈춘다. (종료 코드, 저장한 기업 수)."""
        real = progress.Progress.record

        def record(self_: progress.Progress, *args: str) -> None:
            real(self_, *args)
            if self_.done == 3:
                raise KeyboardInterrupt

        with mock.patch.object(progress.Progress, "record", record), unreadable_finishes(unreadable_at):
            code, state = self.crawl()
        return code, state["saved"]

    def test_stop_keeps_finished_companies(self) -> None:
        self.assertEqual(self.stop_after_three(unreadable_at=1), (runner.EXIT_STOPPED, 3))
        self.assertEqual(self.rows("SELECT count(*) FROM companies"), [(3,)])

    def test_stop_leaves_unreadable_company_for_next_time(self) -> None:
        self.assertEqual(self.stop_after_three(unreadable_at=2), (runner.EXIT_STOPPED, 2))
        [crno] = [item.row["crno"] for item in self.items if item.row["company_name"] == UNREADABLE]
        saved = [row[0] for row in self.rows("SELECT crno FROM companies")]
        self.assertEqual(len(saved), 2)
        self.assertNotIn(crno, saved)

    def test_stop_while_saving_waits_for_the_save(self) -> None:
        real = backup.write_company

        def stop_during_first(*args: Any) -> None:
            if not list(self.folder.glob("backup/**/*.json")):
                signal.raise_signal(signal.SIGINT)
                time.sleep(0.01)  # 신호를 받을 틈
            real(*args)

        with mock.patch.object(backup, "write_company", stop_during_first), unreadable_finishes(0):
            code, state = self.crawl("--group-size", "4", "--group-pause", "0")
        self.assertEqual((code, state["saved"]), (130, 4))
        self.assertEqual(self.rows("SELECT count(*) FROM companies"), [(4,)])
        self.assertEqual(len(backup.read_all(self.folder / "backup")[0]), 4)


class HomepageLimitTest(unittest.TestCase):
    def test_endless_homepage_is_given_up(self) -> None:
        release = threading.Event()
        self.addCleanup(release.set)
        with (
            mock.patch.object(homepage, "GIVE_UP_SECONDS", 0.05),
            mock.patch.object(homepage, "_collect", lambda *_: release.wait(10)),
        ):
            result = homepage.collect("https://drip.example/", timeout=1)
        self.assertEqual((result.unreachable, result.problem), (True, "홈페이지 응답이 끝나지 않음"))

    def test_huge_file_is_cut(self) -> None:
        web = FakeWeb({"https://big.example/": Page(b"x" * 300_000)})
        with web.installed(), mock.patch.object(homepage, "MAX_PAGE_BYTES", 100_000):
            response = homepage._get(requests.Session(), "https://big.example/")
        assert response is not None
        self.assertLess(len(response.text), 200_000)


class ReplaceFileTest(unittest.TestCase):
    """Windows에서 다른 프로그램이 파일을 열어 둔 상황."""

    def replace(self, failures: int) -> tuple[bool, str]:
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "state.json"
        path.write_text("이전", encoding="utf-8")
        real, left = Path.replace, [failures]

        def busy(source: Path, target: Path) -> Path:
            left[0] -= 1
            if left[0] >= 0:
                raise PermissionError("다른 프로세스가 사용 중")
            return real(source, target)

        with mock.patch.object(Path, "replace", busy), mock.patch.object(files, "RETRY_SECONDS", 0):
            return files.replace_text(path, "새 내용"), path.read_text(encoding="utf-8")

    def test_retries_then_skips(self) -> None:
        self.assertEqual(self.replace(3), (True, "새 내용"))
        self.assertEqual(self.replace(1000), (False, "이전"), "못 써도 예외 없이 넘어간다")


class ProgressTest(unittest.TestCase):
    def test_lanes_are_added_up(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            files = [Path(directory) / f"{index}.json" for index in range(3)]
            self.assertIsNone(progress.combine(files))
            for path, status in zip(files, ("success", "failed")):
                item = progress.Progress(path, total=10, saved=1)
                item.record("표본", status, "" if status == "success" else "이유")
                item.write()
            combined = progress.combine(files)
        assert combined is not None
        self.assertEqual((combined["total"], combined["done"], combined["saved"]), (20, 2, 2))
        self.assertEqual(combined["statuses"], {"success": 1, "failed": 1})
        self.assertEqual(combined["reasons"], {"이유": 1})


if __name__ == "__main__":
    unittest.main()
