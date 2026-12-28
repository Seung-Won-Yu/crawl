"""크롤링 엔진을 가짜 웹 위에서 돌려 저장될 행을 돌려주는 시험용 연결부."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from unittest import mock

from crawling import browser
from crawling.contacts import find_contacts
from crawling.http_gate import RequestGate, SourceClient, SourceUnavailable
from crawling.worker import Crawler

from payload.contact_quality import clean_contact_value

from .fake_web import FakeWeb
from .samples import Scenario


@contextmanager
def fake_crawler(pages: dict[str, Any]) -> Iterator[tuple[Crawler, FakeWeb]]:
    """등록한 화면만 있는 세상에서 도는 수집기. 실제 브라우저도 띄우지 않는다."""
    web = FakeWeb(pages)
    crawler = Crawler(
        saramin=SourceClient("사람인", RequestGate(0), timeout=5),
        bizno=SourceClient("비즈노", RequestGate(0), timeout=5),
    )
    try:
        with web.installed(), mock.patch.object(browser, "render", return_value=None):
            yield crawler, web
    finally:
        crawler.close()


def run_company(scenario: Scenario) -> dict[str, Any]:
    with fake_crawler(scenario.pages) as (crawler, _):
        try:
            result = crawler.process(scenario.row)
        except SourceUnavailable as exc:
            return {"outcome": "retry", "reason": str(exc)}
    company = dict(result.company)
    assert company.pop("update_at"), "수집 시각이 비어 있다"
    return {
        "outcome": "processed",
        "company": company,
        "contacts": [[row["contact_type"], row["contact_value"]] for row in result.contacts],
    }


def text_contacts(text: str) -> dict[str, list[str]]:
    """홈페이지 글 하나에서 뽑혀 저장되는 연락처."""
    found = find_contacts([text])
    kinds = {"phones": "phone_number", "faxes": "fax_number", "emails": "email"}
    return {
        name: list(filter(None, (clean_contact_value(kind, value) for value in getattr(found, name))))
        for name, kind in kinds.items()
    }
