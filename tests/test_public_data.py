"""공공 API 수집 → 원천 저장 → 상태 저장. 실제 API 대신 지어낸 응답을 돌려준다."""
from __future__ import annotations

import io
import os
import unittest
from contextlib import redirect_stdout
from unittest import mock

import requests

from ax_db_updater import public_api, rebuild_database_streaming as rebuild
from tests.support import db, pg

KEY = "sample-service-key"


def response(payload: object, status: int = 200) -> requests.Response:
    result = requests.Response()
    result.status_code = status
    result.url = f"https://apis.example/x?serviceKey={KEY}&pageNo=1"
    result._content = b"" if payload is None else __import__("json").dumps(payload).encode()
    return result


def page_payload(items: object, total: int, code: str = "00") -> dict:
    return {
        "response": {
            "header": {"resultCode": code, "resultMsg": "msg"},
            "body": {"totalCount": total, "items": items},
        }
    }


class FetchPageTest(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.object(public_api.time, "sleep")
        patcher.start()
        self.addCleanup(patcher.stop)

    def fetch(self, *responses: object, page: int = 1, size: int = 2):
        with mock.patch.object(public_api.requests, "get", side_effect=list(responses)) as get:
            with redirect_stdout(io.StringIO()) as output:
                try:
                    return public_api.fetch_page("https://apis.example/x", KEY, page, size, max_retries=len(responses))
                finally:
                    self.calls = get.call_count
                    self.output = output.getvalue()

    def test_shapes(self) -> None:
        self.assertEqual((1, 0, []), self.fetch(response(page_payload("", 0))))
        self.assertEqual((1, 1, [{"crno": "1"}]), self.fetch(response(page_payload({"item": {"crno": "1"}}, 1))))

    def test_empty_page_is_retried_not_accepted(self) -> None:
        good = page_payload({"item": [{"crno": "1"}, {"crno": "2"}]}, 5)
        self.assertEqual(2, len(self.fetch(response(page_payload("", 5)), response(good))[2]))
        self.assertEqual(2, self.calls)

    def test_failure_message_hides_service_key(self) -> None:
        with self.assertRaises(public_api.PublicApiError) as caught:
            self.fetch(response(None, 500), response(None, 500))
        self.assertNotIn(KEY, str(caught.exception) + self.output)
        self.assertIsNone(caught.exception.__cause__)

    def test_error_code_is_a_failure(self) -> None:
        with self.assertRaisesRegex(public_api.PublicApiError, "22"):
            self.fetch(response(page_payload("", 0, code="22")))


class FetchStatusTest(unittest.TestCase):
    def test_response_without_data_is_not_saved_as_unknown(self) -> None:
        with mock.patch.object(public_api.requests, "post", return_value=response({"code": -4})):
            with self.assertRaises(public_api.PublicApiError):
                public_api.fetch_business_status([("c1", "0000000001")], KEY, max_retries=1)

    def test_unregistered_number_is_unknown(self) -> None:
        data = [{"b_no": "0000000001", "b_stt": "계속사업자"}, {"b_no": "0000000002", "b_stt": ""}]
        with mock.patch.object(public_api.requests, "post", return_value=response({"data": data})):
            rows = public_api.fetch_business_status([("c1", "0000000001"), ("c2", "0000000002")], KEY)
        self.assertEqual([("c1", "계속사업자"), ("c2", "Unknown")], [row[:2] for row in rows])


class RunBoundedTest(unittest.TestCase):
    def test_failure_stops_new_work_but_keeps_finished_results(self) -> None:
        started: list[int] = []

        def work(number: int) -> int:
            started.append(number)
            if number == 1:
                raise ValueError("실패")
            return number

        received = []
        with self.assertRaisesRegex(ValueError, "실패"):
            for number in public_api.run_bounded(work, range(1000), workers=2):
                received.append(number)
        self.assertEqual(sorted(set(started) - {1}), sorted(received))
        self.assertLess(len(started), 20)


class RebuildTest(unittest.TestCase):
    """raw → preprocess → profit → status를 명령줄 그대로 실행한다."""

    COMPANIES = [
        {"crno": "9999110000001", "corpNm": "가온정밀", "bzno": "0000000001", "lastOpegDt": "20240101"},
        {"crno": "9999110000002", "corpNm": "나래전자", "bzno": "0000000002"},
        {"crno": "9999210000003", "corpNm": "다솜문화원", "bzno": ""},
    ]

    @classmethod
    def setUpClass(cls) -> None:
        patcher = mock.patch.dict(os.environ, {**pg.environment(), "API_SERVICE_KEY": KEY})
        patcher.start()
        cls.addClassCleanup(patcher.stop)
        db.reset()
        cls.connection = db.connect_admin()
        cls.connection.autocommit = True
        cls.addClassCleanup(cls.connection.close)

    def run_main(self, *arguments: str, fail_page: int | None = None) -> int:
        def get(url: str, params: dict, timeout: int) -> requests.Response:
            start = (params["pageNo"] - 1) * params["numOfRows"]
            if params["pageNo"] == fail_page:
                return response(None, 500)
            items = self.COMPANIES[start : start + params["numOfRows"]]
            return response(page_payload({"item": items}, len(self.COMPANIES)))

        def post(url: str, params: dict, json: dict, **_: object) -> requests.Response:
            return response({"data": [{"b_no": number, "b_stt": "계속사업자"} for number in json["b_no"]]})

        with (
            mock.patch.object(public_api.requests, "get", get),
            mock.patch.object(public_api.requests, "post", post),
            mock.patch.object(public_api.time, "sleep"),
            mock.patch("sys.argv", ["rebuild", "--raw-page-size", "1", "--raw-workers", "1", *arguments]),
            redirect_stdout(io.StringIO()),
        ):
            return rebuild.main()

    def test_interrupted_run_resumes_and_finishes(self) -> None:
        with self.assertRaises(public_api.PublicApiError):
            self.run_main(fail_page=3)
        self.assertEqual({}, db.select(self.connection, "SELECT * FROM raws", key="crno"))
        self.assertEqual(0, self.run_main())
        self.assertEqual(3, len(db.select(self.connection, "SELECT * FROM raws", key="crno")))
        statuses = db.select(self.connection, "SELECT * FROM company_status", key="crno")
        self.assertEqual(
            ["계속사업자", "계속사업자", "NoBizNo"], [statuses[row["crno"]]["status"] for row in self.COMPANIES]
        )
        targets = db.select(self.connection, "SELECT crno FROM crawl_targets", key="crno")
        self.assertEqual({"9999110000001", "9999110000002"}, set(targets))

    def test_new_list_keeps_collected_contacts(self) -> None:
        self.assertEqual(0, self.run_main("--restart-raw"))
        with self.connection.cursor() as cursor:
            for crno in ("9999110000001", "9999110000002"):
                cursor.execute("INSERT INTO companies (crno, company_name) VALUES (%s, '표본')", (crno,))
                cursor.execute("INSERT INTO contacts (crno, contact_type, contact_value) VALUES (%s, 'email', 'a@b.example')", (crno,))
            cursor.execute("UPDATE company_status SET status = '폐업자', checked_at = '2020-01-01' WHERE crno = '9999110000001'")
        changed = [
            {**self.COMPANIES[0], "corpNm": "가온정밀(새이름)"},  # 이름만 바뀜 → 상태는 그대로
            {"crno": "9999110000004", "corpNm": "라온기계", "bzno": "0000000004"},  # 새 기업
            # 0002(연락처 있음)와 0003(없음)은 새 목록에 없다
        ]
        with mock.patch.object(self, "COMPANIES", changed):
            self.assertEqual(0, self.run_main("--restart-raw"))
        listed = db.select(self.connection, "SELECT * FROM preprocessed", key="crno")
        self.assertEqual({"9999110000001", "9999110000002", "9999110000004"}, set(listed))
        self.assertEqual("가온정밀(새이름)", listed["9999110000001"]["corpNm"])
        self.assertEqual(2, len(db.select(self.connection, "SELECT * FROM contacts", key="crno")))
        statuses = db.select(self.connection, "SELECT * FROM company_status", key="crno")
        self.assertEqual(("폐업자", "2020-01-01"), (statuses["9999110000001"]["status"], str(statuses["9999110000001"]["checked_at"])))

        with mock.patch.object(self, "COMPANIES", [{**changed[0], "bzno": "0000000009"}, changed[1]]):
            self.assertEqual(0, self.run_main("--restart-raw"))
        statuses = db.select(self.connection, "SELECT * FROM company_status", key="crno")
        self.assertEqual("계속사업자", statuses["9999110000001"]["status"], "사업자번호가 바뀌면 다시 확인한다")

    def test_old_partial_download_starts_over(self) -> None:
        with self.assertRaises(public_api.PublicApiError):
            self.run_main("--restart-raw", fail_page=3)
        grown = [*self.COMPANIES, {"crno": "9999110000005", "corpNm": "마루상사", "bzno": "0000000005"}]
        with mock.patch.object(self, "COMPANIES", grown):  # 며칠 뒤 이어받으니 전체 건수가 늘었다
            self.assertEqual(0, self.run_main())
        self.assertEqual(4, len(db.select(self.connection, "SELECT * FROM raws", key="crno")))


if __name__ == "__main__":
    unittest.main()
