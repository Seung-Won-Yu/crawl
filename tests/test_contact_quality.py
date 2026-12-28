"""연락처 검증 게이트 — 저장 전에 모든 연락처가 지나는 규칙."""
from __future__ import annotations

import unittest

from payload import contact_quality as quality

PHONES = {
    "02-0101-1234": "02-0101-1234",
    "02 010 1234": "02-010-1234",
    "0310123456": "031-012-3456",
    "010.0123.4567": "010-0123-4567",
    "82-2-0101-1234": "02-0101-1234",
    "82-02-0101-1234": "02-0101-1234",
    "+82 10 0123 4567": "010-0123-4567",
    "0082-31-012-3456": "031-012-3456",
    "0505-012-3456": "0505-012-3456",
    "0505-0123-4567": "0505-0123-4567",
    "030-3012-34567": "0303-0123-4567",
    "1500-0123": "1500-0123",
    # 거르는 값
    "02-0101-9*** (※폐업자는 ***로 표시됩니다)": None,
    "82-02-1111-1111": None,
    "000-0000-0000": None,
    "010-1234-1234": None,
    "02-1234-5678": None,
    "123-4567": None,
    "123456789012": None,
    "": None,
    None: None,
}
EMAILS = {
    "Info@Sample-Co.EXAMPLE": "Info@sample-co.example",
    "mailto:info@sample-co.example": "info@sample-co.example",
    "<info@sample-co.example>,": "info@sample-co.example",
    "logo@2x.png": None,
    "info@": None,
    "in fo@sample-co.example": None,
    "te**@sample-co.example": None,
    "test@sample-co.example": None,
    "user@example.com": None,
    "": None,
}


class ContactQualityTest(unittest.TestCase):
    def test_phone(self) -> None:
        for value, expected in PHONES.items():
            with self.subTest(value=value):
                self.assertEqual(expected, quality.clean_phone(value))

    def test_phone_is_stable_when_applied_twice(self) -> None:
        for expected in filter(None, PHONES.values()):
            with self.subTest(value=expected):
                self.assertEqual(expected, quality.clean_phone(expected))

    def test_email(self) -> None:
        for value, expected in EMAILS.items():
            with self.subTest(value=value):
                self.assertEqual(expected, quality.clean_email(value))

    def test_sns(self) -> None:
        self.assertEqual("https://blog.naver.com/a", quality.clean_sns(" https://blog.naver.com/a). "))
        self.assertIsNone(quality.clean_sns("blog.naver.com/a"))
        self.assertIsNone(quality.clean_sns("https://a.example/" + "x" * 500))

    def test_dispatch(self) -> None:
        self.assertEqual("02-0101-1234", quality.clean_contact_value("fax_number", "0201011234"))
        self.assertIsNone(quality.clean_contact_value("email", "x"))
        self.assertEqual("값", quality.clean_contact_value("other", " 값 "))


if __name__ == "__main__":
    unittest.main()
