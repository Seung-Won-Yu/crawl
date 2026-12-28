"""비즈노에서 사업자등록번호로 회사 정보를 읽는다."""

from __future__ import annotations

import html
import re
import urllib.parse
from typing import Any

from bs4 import BeautifulSoup
from bs4.element import Tag

from .http_gate import SourceClient
from .saramin import SourceInfo

BASE_URL = "https://bizno.net"

URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?[A-Za-z0-9가-힣.-]+\.[A-Za-z]{2,24}(?:/[^\s<>'\"]*)?", re.IGNORECASE
)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
EMPTY_VALUES = {"", "-", "--", "없음", "해당없음", "n/a", "null", "none"}
# 저장에 쓰는 항목 (공백을 뺀 이름)
USED_FIELDS = {
    "종업원수", "회사주소", "대표자명", "회사이메일", "홈페이지", "기업규모",
    "팩스번호", "전화번호", "종목", "업태", "주요제품", "매출액",
}
# 표의 summary 속성은 '항목 : 값'이 한 줄로 이어져 있다. 값이 어디서 끝나는지 알려면
# 쓰지 않는 항목의 이름도 알아야 한다. 긴 이름이 먼저 맞아야 한다.
SUMMARY_LABELS = sorted(
    (
        "회사명(영문)", "주요제품", "기업규모", "법인구분", "과세유형", "법인형태", "본사/지사",
        "홈페이지", "IR홈페이지", "회사이메일", "국세청산업분류", "업종분류", "업 태", "업태",
        "종 목", "업종", "통신판매업번호", "사업자 현재 상태(※국세청 홈택스 실시간 정보제공)",
        "사업자 현재 상태", "설립일(신고/인허가일)", "등록일", "대표자명", "전화번호", "팩스번호",
        "회사주소", "영문주소", "종업원수", "사업자등록번호", "법인등록번호", "우편번호",
        "관할세무서", "결산월",
    ),
    key=len,
    reverse=True,
)
SUMMARY_RE = re.compile(rf"({'|'.join(map(re.escape, SUMMARY_LABELS))})\s*:")


def _space(value: Any) -> str:
    return re.sub(r"\s+", " ", html.unescape(str(value or ""))).strip()


def _key(label: str) -> str:
    return re.sub(r"\s+", "", label)


def _homepage(value: str) -> str:
    """주소를 https://… 형태로 맞춘다. 주소가 아니면 빈 문자열."""
    match = URL_RE.search(value)
    if not match or value.lower() in EMPTY_VALUES:
        return ""
    url = match.group(0)
    parsed = urllib.parse.urlsplit(url if "://" in url else f"https://{url}")
    path = parsed.path.rstrip("/") or "/"
    return urllib.parse.urlunsplit(
        (parsed.scheme.lower(), parsed.netloc.lower(), path, parsed.query, "")
    )


def _email(value: str) -> str:
    match = EMAIL_RE.search(value)
    return match.group(0) if match else value


def _cell_value(key: str, cell: Tag) -> str:
    links = [_space(link["href"]) for link in cell.find_all("a", href=True)]
    for tag in cell.select("script,style,ins,iframe,noscript"):
        tag.decompose()
    text = _space(cell.get_text(" ", strip=True))
    if key == "홈페이지":
        web_links = [url for url in links if url and not url.lower().startswith(("mailto:", "tel:"))]
        return _homepage(web_links[0] if web_links else text)
    if key == "회사이메일":
        for url in links:
            if url.lower().startswith("mailto:"):
                return url.split(":", 1)[1].split("?", 1)[0]
        return _email(text)
    return text


def _summary_fields(summary: str) -> dict[str, str]:
    parts = SUMMARY_RE.split(_space(summary))
    return {_key(label): value.strip(" ,/") for label, value in zip(parts[1::2], parts[2::2])}


def parse_page(page: str) -> SourceInfo | None:
    """회사 정보 표가 없으면 None."""
    table = BeautifulSoup(page, "html.parser").select_one("table.table_guide01")
    if table is None:
        return None
    fields: dict[str, str] = {}
    for row in table.find_all("tr"):
        label, cell = row.find("th"), row.find("td")
        key = _key(_space(label.get_text(" ", strip=True))) if label else ""
        if cell and key in USED_FIELDS:
            fields[key] = _cell_value(key, cell)
    for key, value in _summary_fields(str(table.get("summary") or "")).items():
        if key in USED_FIELDS and not fields.get(key):
            fields[key] = _email(value) if key == "회사이메일" else value
    return SourceInfo(fields=fields, homepage=_homepage(fields.pop("홈페이지", "")))


def find_company(client: SourceClient, business_number: str) -> SourceInfo | None:
    digits = re.sub(r"\D", "", business_number)
    if len(digits) != 10:
        return None
    response = client.get(f"{BASE_URL}/article/{digits}")
    if not response.ok:
        return None
    info = parse_page(response.text)
    if info is None:
        client.raise_if_block_page(response)
        return SourceInfo(trouble="unreadable")
    return info
