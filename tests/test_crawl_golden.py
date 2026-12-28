"""기업 1개 수집 결과를 처음부터 끝까지 고정한다 (사람인·비즈노·홈페이지 → 저장될 행)."""
from __future__ import annotations

import unittest

from tests.support import golden
from tests.support.crawl import run_company, text_contacts
from tests.support.samples import CONTACT_TEXTS, scenarios


class CrawlGoldenTest(unittest.TestCase):
    def test_company_rows(self) -> None:
        golden.check(self, "company_rows", {item.name: run_company(item) for item in scenarios()})

    def test_contact_texts(self) -> None:
        golden.check(
            self,
            "contact_texts",
            [{"text": text, **text_contacts(text)} for text in CONTACT_TEXTS],
        )


if __name__ == "__main__":
    unittest.main()
