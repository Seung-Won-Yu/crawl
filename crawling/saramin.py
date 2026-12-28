"""사람인 기업 검색 → 같은 회사 고르기 → 기업 정보 읽기."""

from __future__ import annotations

import re
import unicodedata
import urllib.parse
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Literal

from bs4 import BeautifulSoup
from bs4.element import Tag

from .http_gate import SourceClient

BASE_URL = "https://www.saramin.co.kr"
SEARCH_PATH = "/zf_user/search/company"

COMPANY_SUFFIX_RE = re.compile(
    r"주식회사|유한회사|농업회사법인|영농조합법인|어업회사법인|재단법인|사단법인|"
    r"\(주\)|（주）|\(유\)|（유）|㈜|\(재\)|（재）|\(사\)|（사）|"
    r"법인|회사|주\."
)
REGION_NAMES = {
    "서울시": "서울특별시",
    "부산시": "부산광역시",
    "대구시": "대구광역시",
    "인천시": "인천광역시",
    "광주시": "광주광역시",
    "대전시": "대전광역시",
    "울산시": "울산광역시",
    "세종시": "세종특별자치시",
    "경기": "경기도",
    "강원": "강원특별자치도",
    "충북": "충청북도",
    "충남": "충청남도",
    "전북": "전북특별자치도",
    "전남": "전라남도",
    "경북": "경상북도",
    "경남": "경상남도",
    "제주": "제주특별자치도",
}


@dataclass
class SourceInfo:
    """출처 한 곳에서 읽은 회사 정보. fields는 화면의 항목 이름 그대로다."""

    fields: dict[str, Any] = field(default_factory=dict)
    homepage: str = ""
    # 정상 응답인데 있어야 할 구역이 없었다. 차단 안내나 바뀐 화면일 수 있어 '정보 없음'으로 믿지 않는다.
    trouble: Literal["", "no_listing", "unreadable"] = ""


@dataclass
class Candidate:
    name: str
    detail_url: str
    fields: dict[str, str]

    @property
    def address(self) -> str:
        return self.fields.get("기업주소", "") or self.fields.get("주소", "")

    @property
    def representative(self) -> str:
        return self.fields.get("대표자명", "") or self.fields.get("대표자", "")


def _space(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").replace("\xa0", " ")).strip()


def _text(tag: Tag | None) -> str:
    return _space(tag.get_text(" ", strip=True)) if tag is not None else ""


# ── 같은 회사인지 판단 ──

# 회사명이 절반 이상 겹치면 같은 이름으로 본다 ('한빛정밀' ↔ '한빛정밀공업')
NAME_THRESHOLD = 0.5
# 대표자가 서로 다르면 '(주)' 같은 표기를 뺀 이름이 똑같을 때만 같은 회사로 본다 (대표자가 바뀐 경우)
SAME_NAME = 1.0


def _name_key(value: str) -> str:
    return re.sub(r"[^0-9A-Za-z가-힣]+", "", COMPANY_SUFFIX_RE.sub("", _space(value).lower()))


def name_score(expected: str, actual: str) -> float:
    left, right = _name_key(expected), _name_key(actual)
    if not left or not right:
        return 0.0
    if left in right or right in left:
        return min(len(left), len(right)) / max(len(left), len(right))
    return SequenceMatcher(None, left, right).ratio()


def _representative_names(value: str) -> set[str]:
    named = re.sub(r"외\s*\d+\s*[명인]", " ", _space(value))  # '김가온 외 1명'의 '1명'은 이름이 아니다
    parts = re.split(r"[,/·ㆍ&]|및|외", named)
    return {re.sub(r"[^0-9A-Za-z가-힣]", "", part.lower()) for part in parts} - {""}


def same_representative(expected: str, actual: str) -> bool:
    return bool(_representative_names(expected) & _representative_names(actual))


def _address_key(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).strip().lower()
    text = re.sub(r"^(?:우편번호\s*)?\d{5}\s+", "", text)
    text = text.replace("대한민국", "").replace("지도보기", "")
    text = re.sub(r"\([^)]*\)|\[[^]]*\]", "", text)
    region, _, rest = text.partition(" ")
    if region in REGION_NAMES:
        text = f"{REGION_NAMES[region]} {rest}"
    return re.sub(r"[^0-9a-z가-힣]", "", text)


def address_similarity(expected: str, actual: str) -> float:
    left, right = _address_key(expected), _address_key(actual)
    return SequenceMatcher(None, left, right).ratio() if left and right else 0.0


def choose_candidate(
    candidates: list[Candidate],
    *,
    name: str,
    address: str,
    representative: str,
    address_threshold: float,
) -> Candidate | None:
    """회사명·대표자·주소 가운데 둘 이상이 맞는 후보만 고른다.

    대표자 이름 하나만 같은 다른 회사(동명이인)를 받아들이면 남의 연락처가 저장된다.
    대표자가 서로 다르면 이름이 비슷한 것으로는 부족하다. 같은 동네의 '한빛정밀'과
    '한빛산업'은 이름도 주소도 절반 넘게 겹친다.
    """

    def evidence(item: Candidate) -> tuple[int, float, float]:
        by_name = name_score(name, item.name)
        by_address = address_similarity(address, item.address)
        same_person = same_representative(representative, item.representative)
        different_person = not same_person and all(
            map(_representative_names, (representative, item.representative))
        )
        matches = (
            by_name >= (SAME_NAME if different_person else NAME_THRESHOLD),
            same_person,
            by_address >= address_threshold,
        )
        return sum(matches), by_name, by_address

    best = max(candidates, key=evidence, default=None)
    return best if best is not None and evidence(best)[0] >= 2 else None


# ── 화면 읽기 ──


def search_url(company_name: str) -> str:
    keyword = _space(COMPANY_SUFFIX_RE.sub(" ", _space(company_name))) or _space(company_name)
    query = urllib.parse.urlencode(
        {
            "search_area": "main",
            "search_done": "y",
            "search_optional_item": "n",
            "searchType": "search",
            "searchword": keyword,
        }
    )
    return f"{BASE_URL}{SEARCH_PATH}?{query}"


def parse_search(html: str, page_url: str) -> list[Candidate] | None:
    """검색 결과의 회사 목록. 기업정보 구역 자체가 없으면 None."""
    section = BeautifulSoup(html, "lxml").select_one("section.section_search#company_info")
    if section is None:
        return None
    listing = section.select_one('div#company_info_list[main-search="n"]') or section.select_one(
        "div#company_info_list"
    )
    candidates: list[Candidate] = []
    for item in listing.select("div.content div.item_corp") if listing else []:
        link = item.select_one("h2.corp_name a[href]")
        if link is None:
            continue
        pairs = [
            (_text(row.select_one("dt")), _text(row.select_one("dd")))
            for row in item.select("div.corp_info dl")
        ]
        candidates.append(
            Candidate(
                name=_space(link.get("title")) or _text(link),
                detail_url=urllib.parse.urljoin(page_url, str(link["href"])),
                fields={key: value for key, value in pairs if key and value},
            )
        )
    return candidates


SUMMARY_LABELS = {"기업형태", "사원수", "매출액", "평균연봉", "자본금", "설립일", "업종"}


def _summary_fields(summary: Tag | None) -> dict[str, str]:
    fields: dict[str, str] = {}
    for item in summary.select("li") if summary else []:
        key_tag = item.select_one(".tit, .title, .name, strong, dt")
        key = _text(key_tag)
        if not key:
            continue
        value_tag = item.select_one(".desc, .txt, .text, .value, p, dd")
        if value_tag is not None and value_tag is not key_tag:
            value = _text(value_tag)
        else:
            value = _space(_text(item).removeprefix(key))
        if value in SUMMARY_LABELS and key not in SUMMARY_LABELS:
            key, value = value, key  # 항목 이름과 값의 자리가 바뀐 화면이 있다
        if value:
            fields[key] = value
    return fields


def _links(container: Tag | None, page_url: str) -> list[str]:
    urls = [
        urllib.parse.urljoin(page_url, _space(link["href"]))
        for link in (container.select("a[href]") if container else [])
        if not _space(link["href"]).lower().startswith(("javascript:", "mailto:", "tel:", "#"))
    ]
    return [url for url in dict.fromkeys(urls) if url.lower().startswith(("http://", "https://"))]


def parse_detail(html: str, page_url: str) -> SourceInfo:
    info = SourceInfo()
    section = BeautifulSoup(html, "lxml").select_one("section.workplace_section")
    if section is None:
        info.trouble = "unreadable"
        return info
    content = section.select_one("div.section_content") or section
    info.fields.update(_summary_fields(content.select_one("ul.company_summary")))
    details = content.select_one("dl.company_details") or content
    for group in details.select("div.company_details_group"):
        title = _text(group.select_one("dt.tit") or group.select_one("dt"))
        description = group.select_one("dd.desc") or group.select_one("dd")
        text = _text(description)
        links = _links(description, page_url)
        key = re.sub(r"\s+", "", title).lower()
        if key == "홈페이지":
            info.homepage = links[0] if links else ""
            continue
        value: Any = links if "sns" in key else text
        if not title or not value:
            continue
        previous = info.fields.get(title)
        if previous is None:
            info.fields[title] = value
        elif previous != value:
            merged = [
                *(previous if isinstance(previous, list) else [previous]),
                *(value if isinstance(value, list) else [value]),
            ]
            info.fields[title] = list(dict.fromkeys(merged))
    return info


def find_company(
    client: SourceClient,
    *,
    name: str,
    address: str,
    representative: str,
    address_threshold: float,
) -> SourceInfo | None:
    """같은 회사로 볼 수 있는 검색 결과가 없으면 None."""
    if not representative.strip() and not address.strip():
        return None
    response = client.get(search_url(name))
    candidates = parse_search(response.text, response.url)
    if candidates is None:
        client.raise_if_block_page(response)
        return SourceInfo(trouble="no_listing")
    selected = choose_candidate(
        candidates,
        name=name,
        address=address,
        representative=representative,
        address_threshold=address_threshold,
    )
    if selected is None:
        return None
    response = client.get(selected.detail_url)
    if response.status_code >= 400:
        return SourceInfo(fields=dict(selected.fields), trouble="unreadable")
    info = parse_detail(response.text, response.url)
    if info.trouble:
        client.raise_if_block_page(response)
    info.fields = {**selected.fields, **info.fields}
    return info
