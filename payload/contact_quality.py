"""연락처 검증과 정규화 — contacts에 쓰는 모든 경로가 지나는 문.

가려진 비즈노 값(``02-0101-9*** (※폐업자는 ***로 표시됩니다)``), 예시 번호
(``82-02-1111-1111``), 이미지 파일명(``logo@2x.png``), 형식이 깨진 이메일이
``public.contacts``에 들어가지 않게 한다.

전화번호 규칙의 상수(가림 표시, 예시 번호, 자릿수)는 전처리 SQL
(``ax_db_updater/preprocess_sql.py``)이 그대로 가져다 쓴다. 두 쪽의 판정이 같은지는
``tests/test_preprocess_sql.py``가 같은 표로 확인한다.
"""

from __future__ import annotations

import re
from typing import Any

# 아래 네 상수는 PostgreSQL 정규식으로도 쓰인다. 두 엔진이 모두 아는 문법만 쓴다.
MASKED_PATTERN = "[*＊]|폐업|휴업|표시됩니다"
FAKE_PHONE_TAILS = ("12341234", "12345678")
REPRESENTATIVE_NUMBER_PATTERN = "^1[5-9][0-9]{6}$"
# 8자리        : 대표번호(15xx-xxxx)나 지역번호를 뺀 번호 — 0으로 시작하면 잘린 번호다
# 02 + 7~8자리 : 서울
# 030X/050X    : 식별번호 4자리 + 7~8자리
# 0XX + 7~8자리: 그 밖의 지역·휴대·인터넷전화
VALID_PHONE_PATTERN = (
    "^([1-9][0-9]{7}|02[0-9]{7,8}|0[35]0[0-9]{8,9}|0(?![35]0)[13-9][0-9]{8,9})$"
)

_MASKED_RE = re.compile(MASKED_PATTERN)
_VALID_PHONE_RE = re.compile(VALID_PHONE_PATTERN)
_REPRESENTATIVE_NUMBER_RE = re.compile(REPRESENTATIVE_NUMBER_PATTERN)
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
_ASSET_EXT_RE = re.compile(r"\.(png|jpe?g|gif|webp|svg|ico|bmp|css|js)$", re.IGNORECASE)
_SNS_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)
_PLACEHOLDER_DOMAINS = {
    "example.com",
    "test.com",
    "domain.com",
    "email.com",
    "yourdomain.com",
    "company.com",
}
_PLACEHOLDER_LOCALS = {"test", "example", "sample"}


def digits(value: Any) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _local_number(number: str) -> str:
    """국가번호(82, 0082)를 떼고 국내 형식으로 바꾼다."""
    if number.startswith("0082"):
        rest = number[4:]
    elif number.startswith("82") and len(number) >= 10:
        rest = number[2:]
    else:
        return number
    if rest.startswith("0") or _REPRESENTATIVE_NUMBER_RE.match(rest):
        return rest
    return "0" + rest


def clean_phone(value: Any) -> str | None:
    """전화·팩스 번호를 '-'로 끊은 국내 형식으로 바꾼다. 쓸 수 없으면 None."""
    text = str(value or "").strip()
    if not text or _MASKED_RE.search(text):
        return None
    number = _local_number(digits(text))
    if not _VALID_PHONE_RE.match(number):
        return None
    # 999-9999 / 0000-0000 계열: 마지막 7자리가 한 숫자로만 반복
    if len(set(number[-7:])) == 1 or number[-8:] in FAKE_PHONE_TAILS:
        return None
    if len(number) == 8:
        return f"{number[:4]}-{number[4:]}"
    prefix = 2 if number.startswith("02") else 4 if number.startswith(("030", "050")) else 3
    return f"{number[:prefix]}-{number[prefix:-4]}-{number[-4:]}"


def clean_email(value: Any) -> str | None:
    """이메일을 검증하고 도메인을 소문자로 바꾼다. 쓸 수 없으면 None."""
    text = str(value or "").strip()
    if text.lower().startswith("mailto:"):
        text = text[7:]
    text = text.strip().strip("<>\"'").rstrip(".,;:)]}>")
    if not text or _MASKED_RE.search(text) or len(text) > 254:
        return None
    if not _EMAIL_RE.match(text):
        return None
    local, _, domain = text.rpartition("@")
    domain = domain.lower()
    if _ASSET_EXT_RE.search(domain):
        return None
    if domain in _PLACEHOLDER_DOMAINS or local.lower() in _PLACEHOLDER_LOCALS:
        return None
    return f"{local}@{domain}"


def clean_sns(value: Any) -> str | None:
    text = str(value or "").strip().rstrip(".,;)")
    if not text or len(text) > 500:
        return None
    if not _SNS_RE.match(text):
        return None
    return text


def clean_contact_value(contact_type: str, value: Any) -> str | None:
    """contact_type에 맞는 규칙으로 정리한다. 쓸 수 없는 값이면 None."""
    if contact_type in {"phone_number", "fax_number"}:
        return clean_phone(value)
    if contact_type == "email":
        return clean_email(value)
    if contact_type == "sns":
        return clean_sns(value)
    text = str(value or "").strip()
    return text or None
