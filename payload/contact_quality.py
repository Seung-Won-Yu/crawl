"""Shared contact value validation and normalization.

Every writer that produces CONTACTS rows goes through these functions so that
masked bizno values (``02-3771-9*** (※폐업자는 ***로 표시됩니다)``), fake numbers
(``82-02-1111-1111``), scraped asset names (``logo@2x.png``), and malformed
emails never reach ``public.contacts``.

SQL twin: the ``enpTlno_norm``/``enpFxno_norm``/``enpHmpgUrl_norm`` expressions in
``ax_db_updater/rebuild_database_streaming.py`` follow the same rules — keep the
two in sync when the rules change.
"""

from __future__ import annotations

import re
from typing import Any

_MASK_RE = re.compile(r"[*＊]")
_NOTICE_RE = re.compile(r"폐업|휴업|표시됩니다")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
_ASSET_EXT_RE = re.compile(r"\.(png|jpe?g|gif|webp|svg|ico|bmp|css|js)$", re.IGNORECASE)
_SNS_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)
_FAKE_TAILS_8 = {"12341234", "12345678"}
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


def clean_phone(value: Any) -> str | None:
    """Normalize a phone/fax value to dashed local format, or None if unusable."""
    text = str(value or "").strip()
    if not text or _MASK_RE.search(text) or _NOTICE_RE.search(text):
        return None
    number = digits(text)
    if number.startswith("0082"):
        number = number[4:]
        if not number.startswith("0"):
            number = "0" + number
    elif number.startswith("82") and len(number) >= 10:
        number = number[2:]
        if not number.startswith("0"):
            number = "0" + number
    if not 8 <= len(number) <= 12:
        return None
    # 12자리는 030X(안심팩스)/050X(안심번호) 대역만 유효하다
    if len(number) == 12 and not number.startswith(("030", "050")):
        return None
    # 999-9999 / 1111-1111 / 0000-0000 계열: 마지막 7자리가 한 숫자로만 반복
    if len(set(number[-7:])) == 1:
        return None
    if number[-8:] in _FAKE_TAILS_8:
        return None
    # 030X/050X 개인번호서비스: 4자리 식별번호 기준으로 묶는다
    if number.startswith(("030", "050")) and len(number) >= 11:
        if len(number) == 12:
            return f"{number[:4]}-{number[4:8]}-{number[8:]}"
        return f"{number[:4]}-{number[4:7]}-{number[7:]}"
    if number.startswith("02"):
        if len(number) == 9:
            return f"{number[:2]}-{number[2:5]}-{number[5:]}"
        if len(number) == 10:
            return f"{number[:2]}-{number[2:6]}-{number[6:]}"
    if len(number) == 11:
        return f"{number[:3]}-{number[3:7]}-{number[7:]}"
    if len(number) == 10:
        return f"{number[:3]}-{number[3:6]}-{number[6:]}"
    if len(number) == 9:
        return f"{number[:3]}-{number[3:5]}-{number[5:]}"
    if len(number) == 8:
        return f"{number[:4]}-{number[4:]}"
    return number


def clean_email(value: Any) -> str | None:
    """Validate an email; lowercases the domain part. None if unusable."""
    text = str(value or "").strip()
    if text.lower().startswith("mailto:"):
        text = text[7:]
    text = text.strip().strip("<>\"'").rstrip(".,;:)]}>")
    if not text or _MASK_RE.search(text) or len(text) > 254:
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
    """Dispatch by CONTACTS.contact_type. Returns cleaned value or None."""
    if contact_type in {"phone_number", "fax_number"}:
        return clean_phone(value)
    if contact_type == "email":
        return clean_email(value)
    if contact_type == "sns":
        return clean_sns(value)
    text = str(value or "").strip()
    return text or None
