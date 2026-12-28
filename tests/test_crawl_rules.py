"""같은 회사 판단, 출처 선택, 주소 정리, 요청 간격 규칙."""
from __future__ import annotations

import threading
import time
import unittest
from typing import Any

from crawling import merge, saramin
from crawling.homepage import HomepageResult, normalize_homepage
from crawling.http_gate import RequestGate, SourceUnavailable
from crawling.saramin import Candidate, SourceInfo, choose_candidate

ADDRESS = "경기도 수원시 영통구 가상로 11"


def candidate(name: str, address: str = "", representative: str = "") -> Candidate:
    return Candidate(name, f"https://source.example/{name}", {"기업주소": address, "대표자명": representative})


def choose(*candidates: Candidate) -> str | None:
    chosen = choose_candidate(
        list(candidates), name="한빛정밀", address=ADDRESS, representative="김가온", address_threshold=0.55
    )
    return chosen.name if chosen else None


class SameCompanyTest(unittest.TestCase):
    def test_two_of_three_must_match(self) -> None:
        self.assertEqual(choose(candidate("(주)한빛정밀", representative="김가온")), "(주)한빛정밀")
        self.assertEqual(choose(candidate("한빛정밀", address=ADDRESS)), "한빛정밀")
        self.assertEqual(choose(candidate("새이름", address=ADDRESS, representative="김가온")), "새이름")

    def test_one_match_is_not_enough(self) -> None:
        self.assertIsNone(choose(candidate("미리내전자", "강원 춘천시 없는로 7", "김가온")), "동명이인")
        self.assertIsNone(choose(candidate("한빛정밀", "부산 사상구 없는로 1", "박누리")), "이름만 같음")
        self.assertIsNone(choose(candidate("미리내전자", ADDRESS, "박누리")), "같은 건물")
        self.assertIsNone(choose())

    def test_different_representative_needs_the_same_name(self) -> None:
        for name in ("한빛산업", "한빛정밀공업", "한빛정"):
            self.assertIsNone(choose(candidate(name, ADDRESS, "박누리")), name)
            self.assertEqual(choose(candidate(name, ADDRESS, "")), name, "대표자를 모르면 이름과 주소로")
        self.assertEqual(choose(candidate("(주)한빛정밀", ADDRESS, "박누리")), "(주)한빛정밀", "대표자가 바뀐 회사")

    def test_headcount_is_not_a_name(self) -> None:
        def same(left: str, right: str) -> bool:
            return saramin.same_representative(left, right)

        self.assertFalse(same("김가온 외 1명", "박누리 외 1명"))
        self.assertTrue(same("김가온 외 1명", "김가온, 박누리"))

    def test_best_candidate_wins(self) -> None:
        weaker = candidate("한빛정밀산업", address=ADDRESS)
        stronger = candidate("한빛정밀", ADDRESS, "김가온")
        self.assertEqual(choose(weaker, stronger), "한빛정밀")


def row(**values: str) -> dict[str, str]:
    names = (
        "crno company_name business_registration_number registered_address homepage representative "
        "phone_number fax_number source_industry source_business_overview source_employee_count "
        "source_small_company_yn"
    )
    return {**dict.fromkeys(names.split(), ""), "crno": "9999000000001", "company_name": "표본", **values}


def merged(sources: merge.Sources, **values: str) -> tuple[str, list[tuple[str, str]]]:
    contacts = merge.build_contact_rows(row(**values), sources)
    company = merge.build_company_row(row(**values), sources, contacts)
    return company["status"], [(item["contact_type"], item["contact_value"]) for item in contacts]


class MergeTest(unittest.TestCase):
    def test_unusable_value_falls_through_to_next_source(self) -> None:
        sources = merge.Sources(
            saramin=SourceInfo(fields={"전화번호": "000-0000-0000", "이메일": "logo@2x.png"}),
            bizno=SourceInfo(fields={"전화번호": "02-0123-4567", "이메일": "info@hanbit.example"}),
        )
        status, contacts = merged(sources)
        self.assertEqual(contacts, [("phone_number", "02-0123-4567"), ("email", "info@hanbit.example")])
        self.assertEqual(status, "success")

    def test_image_name_is_not_an_email(self) -> None:
        page = HomepageResult(homepage="https://hanbit.example/", texts=["logo@2x.png 한빛"])
        self.assertEqual(merged(merge.Sources(homepage=page)), ("check", []))

    def test_raw_numbers_are_added(self) -> None:
        sources = merge.Sources(saramin=SourceInfo(fields={"전화번호": "02-0123-4567"}))
        status, contacts = merged(sources, phone_number="0310123456")
        self.assertEqual(contacts, [("phone_number", "02-0123-4567"), ("phone_number", "031-012-3456")])
        self.assertEqual(status, "failed")


class HomepageAddressTest(unittest.TestCase):
    def test_usable(self) -> None:
        for raw, expected in {
            "hanbit.example": "https://hanbit.example",
            "http://www.www.hanbit.example/": "http://www.hanbit.example/",
            "www,hanbit.example": "https://www.hanbit.example",
        }.items():
            self.assertEqual(normalize_homepage(raw), expected)

    def test_not_a_public_website(self) -> None:
        for raw in ("", "없음", "준비중", "localhost", "ftp://hanbit.example", "127.0.0.1:8000",
                    "http://192.168.0.1/", "http://169.254.169.254/latest", "010.1234.5678"):
            self.assertEqual(normalize_homepage(raw), "", raw)


class RequestGateTest(unittest.TestCase):
    def test_interval_is_shared_by_threads(self) -> None:
        gate = RequestGate(0.03)
        times: list[float] = []

        def work() -> None:
            gate.acquire()
            times.append(time.monotonic())

        threads = [threading.Thread(target=work) for _ in range(5)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        times.sort()
        self.assertGreaterEqual(times[-1] - times[0], 0.03 * 4 * 0.95)

    def test_stop_wakes_waiting_threads(self) -> None:
        gate = RequestGate(0)
        gate.cool_down(60)
        errors: list[Any] = []

        def work() -> None:
            try:
                gate.acquire()
            except SourceUnavailable as exc:
                errors.append(exc)

        thread = threading.Thread(target=work)
        thread.start()
        gate.stop()
        thread.join(timeout=2)
        self.assertEqual(len(errors), 1)


if __name__ == "__main__":
    unittest.main()
