"""HTML 페이지에서 연락처/위치/회사소개 후보를 뽑아 대표값을 선정하는 추출기.

crawler.py가 가져온 페이지(dict: url/category/html)들을 받아서
이메일/전화/위치/소개 정보를 스코어링 기반으로 추출한다.
"""
from __future__ import annotations

import hashlib
import html as html_lib
import json
import re
from dataclasses import dataclass
from typing import Any

from bs4 import BeautifulSoup, Comment, Tag

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+", re.IGNORECASE)
PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?82[-.\s]?)?\(?(?:0\d{1,2}|1(?:5|6|8|9)\d{2})\)?[-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)"
)
BUSINESS_NUMBER_CONTEXT_RE = re.compile(r"사업자\s*(등록)?\s*번호|법인\s*등록\s*번호|business\s*registration", re.IGNORECASE)
FAX_LABEL_RE = re.compile(r"fax|팩스", re.IGNORECASE)
TEL_LABEL_RE = re.compile(r"\btel\b|전화|연락처|phone", re.IGNORECASE)

NOISE_TAGS = {"script", "style", "noscript", "template"}

CONTACT_HINT_WORDS = [
    "contact", "footer", "tel", "phone", "email", "mail", "info", "office",
    "고객", "문의", "연락처", "전화", "이메일",
]
LOCATION_HINT_WORDS = [
    "address", "location", "addr", "map", "footer", "office", "factory",
    "오시는", "찾아오시는", "주소", "위치", "본사", "공장", "사업장",
]
INTRO_HINT_WORDS = [
    "about", "intro", "company", "overview", "greeting",
    "회사소개", "소개", "개요", "인사말", "비전", "연혁",
]
MENU_WORDS = ["홈", "회사소개", "개인정보", "사이트맵", "닫기", "이전", "다음", "검색", "로그인"]

# 도 단위 지역 6개(충북/충남/전북/전남/경북/경남)는 약칭이 정식 명칭의 부분 문자열이
# 아니다 (예: "전남"은 "전라남도" 안에 글자 그대로 안 들어있음 - "라"가 중간에 낌).
# 특별시/광역시(서울/부산/...)는 약칭이 정식 명칭의 접두어라 문제 없지만, 도는 정식
# 명칭도 같이 나열해야 실제 주소에 정식 명칭을 쓰는 회사(다수)를 놓치지 않는다.
KOREAN_REGION_RE = re.compile(
    r"(서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|"
    r"충북|충청북도|충남|충청남도|전북|전라북도|전남|전라남도|경북|경상북도|경남|경상남도|제주)"
    r".{0,15}?(시|군|구).{0,25}?(동|읍|면|로|길)"
)

ADDRESS_CANDIDATE_TAGS = ["address", "p", "li", "span", "div", "td", "dd"]
INTRO_CANDIDATE_TAGS = ["p", "div", "section", "li"]


@dataclass
class FieldCandidate:
    value: str
    score: int
    source_url: str
    source_tag: str


def normalize_space(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def normalize_phone(value: str) -> str:
    return re.sub(r"\s+", "", value.strip())


def phone_digits(value: str) -> str:
    return re.sub(r"\D+", "", value or "")


def tag_path(tag: Tag | None, max_levels: int = 4) -> str:
    if tag is None or not getattr(tag, "name", None):
        return ""
    parts: list[str] = []
    node: Tag | None = tag
    levels = 0
    while node is not None and getattr(node, "name", None) and levels < max_levels:
        piece = node.name
        node_id = node.get("id") if hasattr(node, "get") else None
        classes = node.get("class") if hasattr(node, "get") else None
        if node_id:
            piece += f"#{node_id}"
        if classes:
            piece += "." + ".".join(classes[:2])
        parts.append(piece)
        node = node.parent
        levels += 1
    return " > ".join(reversed(parts))


def hint_bonus(tag: Tag | None, hint_words: list[str], max_levels: int = 4) -> int:
    node = tag
    levels = 0
    while node is not None and getattr(node, "name", None) and levels < max_levels:
        classes = node.get("class", []) if hasattr(node, "get") else []
        node_id = node.get("id", "") if hasattr(node, "get") else ""
        haystack = f"{node.name} {' '.join(classes)} {node_id}".lower()
        if any(word.lower() in haystack for word in hint_words):
            return 10
        node = node.parent
        levels += 1
    return 0


def looks_like_address(text: str) -> bool:
    text = text.strip()
    if not (8 <= len(text) <= 200):
        return False
    return bool(KOREAN_REGION_RE.search(text) and re.search(r"\d", text))


def looks_like_menu_text(text: str) -> bool:
    hits = sum(1 for word in MENU_WORDS if word in text)
    return hits >= 3


def strip_noise(soup: BeautifulSoup) -> None:
    for tag in soup.find_all(list(NOISE_TAGS)):
        tag.decompose()


def extract_emails(soup: BeautifulSoup, page_url: str) -> list[FieldCandidate]:
    results: dict[str, FieldCandidate] = {}

    def consider(raw_value: str, score: int, tag: Tag | None) -> None:
        value = raw_value.strip().lower().strip(".,;:")
        if not value or not EMAIL_RE.fullmatch(value):
            return
        if value not in results or score > results[value].score:
            results[value] = FieldCandidate(value, score, page_url, tag_path(tag))

    # <a>뿐 아니라 이미지맵(<area href="mailto:...">)에도 이메일 링크가 흔하다.
    for a in soup.find_all(["a", "area"], href=True):
        href = a["href"].strip()
        if href.lower().startswith("mailto:"):
            consider(href[7:].split("?")[0], 95, a)

    for node in soup.find_all(string=EMAIL_RE):
        if isinstance(node, Comment):
            continue  # HTML 주석(비활성 코드)은 실제로 노출되는 정보가 아니므로 후보에서 제외
        parent = node.parent
        if parent is not None and parent.name in NOISE_TAGS:
            continue
        for match in EMAIL_RE.findall(str(node)):
            score = 70 + hint_bonus(parent, CONTACT_HINT_WORDS)
            consider(match, score, parent)

    return sorted(results.values(), key=lambda c: -c.score)


def nearest_phone_label(text: str, match_start: int, window: int = 15) -> str:
    """숫자 바로 앞 구간에서 TEL/FAX 라벨 중 어느 게 더 가까운지로 전화/팩스를 구분한다.

    같은 문단 안에 "TEL : 02-1234-5678 FAX : 02-1234-5679"처럼 같이 있는 경우가 흔해서,
    문단 전체에 "FAX"가 있는지가 아니라 이 숫자 바로 앞에 어느 라벨이 더 가까운지를 본다.
    """
    segment = text[max(0, match_start - window):match_start]
    fax_hit = None
    for m in FAX_LABEL_RE.finditer(segment):
        fax_hit = m.end()
    tel_hit = None
    for m in TEL_LABEL_RE.finditer(segment):
        tel_hit = m.end()
    if fax_hit is not None and (tel_hit is None or fax_hit > tel_hit):
        return "fax"
    return "phone"


def extract_phones(soup: BeautifulSoup, page_url: str) -> tuple[list[FieldCandidate], list[FieldCandidate]]:
    """(전화번호 후보, 팩스번호 후보) 튜플을 반환한다."""
    phone_results: dict[str, FieldCandidate] = {}
    fax_results: dict[str, FieldCandidate] = {}

    def consider(raw_value: str, score: int, tag: Tag | None, context_text: str, kind: str) -> None:
        if BUSINESS_NUMBER_CONTEXT_RE.search(context_text or ""):
            return
        value = normalize_phone(raw_value)
        if not value:
            return
        bucket = fax_results if kind == "fax" else phone_results
        if value not in bucket or score > bucket[value].score:
            bucket[value] = FieldCandidate(value, score, page_url, tag_path(tag))

    for a in soup.find_all(["a", "area"], href=True):
        href = a["href"].strip()
        if href.lower().startswith("tel:"):
            consider(href[4:], 95, a, "", "phone")

    for node in soup.find_all(string=PHONE_RE):
        if isinstance(node, Comment):
            continue  # HTML 주석(비활성 코드)은 실제로 노출되는 정보가 아니므로 후보에서 제외
        parent = node.parent
        if parent is not None and parent.name in NOISE_TAGS:
            continue
        text = str(node)
        # TEL/FAX 라벨이 이 텍스트 노드 안이 아니라 부모 안의 형제 노드(예: 옆의 <span>)에
        # 따로 있는 경우가 흔해서, 라벨 판별은 부모의 전체 텍스트(context) 기준으로 위치를 찾는다.
        context = parent.get_text(" ", strip=True) if parent is not None else text
        for match in PHONE_RE.finditer(text):
            raw_value = match.group(0)
            pos_in_context = context.find(raw_value)
            kind = nearest_phone_label(context, pos_in_context) if pos_in_context != -1 else "phone"
            score = 65 + hint_bonus(parent, CONTACT_HINT_WORDS)
            consider(raw_value, score, parent, context, kind)

    return (
        sorted(phone_results.values(), key=lambda c: -c.score),
        sorted(fax_results.values(), key=lambda c: -c.score),
    )


def extract_location(soup: BeautifulSoup, page_url: str) -> list[FieldCandidate]:
    results = []
    seen: set[str] = set()
    for tag in soup.find_all(ADDRESS_CANDIDATE_TAGS):
        if tag.name in NOISE_TAGS:
            continue
        if tag.find(ADDRESS_CANDIDATE_TAGS):
            continue  # 더 안쪽 태그가 있으면 그쪽에서 매칭되도록 부모는 건너뜀
        text = tag.get_text(" ", strip=True)
        if not looks_like_address(text):
            continue
        key = normalize_space(text)[:120]
        if key in seen:
            continue
        seen.add(key)
        score = 60 + hint_bonus(tag, LOCATION_HINT_WORDS)
        results.append(FieldCandidate(normalize_space(text)[:200], score, page_url, tag_path(tag)))
    return results


def extract_intro(soup: BeautifulSoup, page_url: str, page_category: str) -> list[FieldCandidate]:
    results = []

    meta_desc = soup.find("meta", attrs={"name": "description"})
    if meta_desc and meta_desc.get("content"):
        content = normalize_space(meta_desc["content"])
        if len(content) >= 20:
            results.append(FieldCandidate(content[:500], 90, page_url, "meta[name=description]"))

    og_desc = soup.find("meta", attrs={"property": "og:description"})
    if og_desc and og_desc.get("content"):
        content = normalize_space(og_desc["content"])
        if len(content) >= 20:
            results.append(FieldCandidate(content[:500], 85, page_url, "meta[property=og:description]"))

    # "nav"/"nav_top"은 키워드로는 못 잡았지만 메인 메뉴 구조로 넓게 잡아온 후보라
    # about 페이지일 가능성이 있어 같이 검사한다.
    if page_category in ("about", "nav", "nav_top"):
        for tag in soup.find_all(INTRO_CANDIDATE_TAGS):
            if tag.name in NOISE_TAGS or tag.find_parent(["nav", "header", "footer"]):
                continue
            if tag.find(INTRO_CANDIDATE_TAGS):
                continue  # 더 안쪽 블록이 있으면 그쪽에서 매칭
            text = tag.get_text(" ", strip=True)
            if not text:
                continue
            if looks_like_menu_text(text):
                continue
            score = 55 + hint_bonus(tag, INTRO_HINT_WORDS)
            results.append(FieldCandidate(text[:500], score, page_url, tag_path(tag)))

    return results


def empty_profile() -> dict:
    return {
        "contact": {
            "emails": [],
            "phones": [],
            "faxes": [],
            "representative_email": None,
            "representative_email_source_url": None,
            "representative_email_domain_matches_homepage": None,
            "representative_phone": None,
            "representative_phone_source_url": None,
        },
        "location": {"value": None, "source_url": None, "candidates": []},
        "intro": {"value": None, "source_url": None, "candidates": []},
    }


def email_domain_matches(email: str, company_domain: str) -> bool:
    """이메일 도메인이 회사 홈페이지 도메인과 같은 계열인지 확인 (계열사/제작업체 이메일 구분용)."""
    email_domain = email.rsplit("@", 1)[-1].lower()
    base_domain = company_domain.lower().removeprefix("www.")
    if not email_domain or not base_domain:
        return False
    return (
        email_domain == base_domain
        or email_domain.endswith("." + base_domain)
        or base_domain.endswith("." + email_domain)
    )


def _collect_candidates(pages: list[dict]) -> dict[str, list[FieldCandidate]]:
    """모든 페이지를 훑어서 필드별 후보를 널게 모은다 (최종 대표값 선택은 하지 않음).

    extract_profile()과 extract_candidates()가 이 수집 로직을 공유한다.
    """
    email_map: dict[str, FieldCandidate] = {}
    phone_map: dict[str, FieldCandidate] = {}
    fax_map: dict[str, FieldCandidate] = {}
    # location/intro도 값 기준으로 중복 제거한다. 안 그러면 "index.asp?subM=A"처럼
    # 실제로는 같은 페이지인데 쿼리스트링만 다른 URL들이 똑같은 meta description을
    # 중복 후보로 계속 쌓아서, MAX_CANDIDATES_FOR_AGENT 상한을 중복 값들이 차지해버리고
    # 정작 다른 페이지의 진짜 다른 후보가 밀려나는 문제가 생긴다.
    location_map: dict[str, FieldCandidate] = {}
    intro_map: dict[str, FieldCandidate] = {}

    for page in pages:
        soup = BeautifulSoup(page["html"], "lxml")
        strip_noise(soup)

        for candidate in extract_emails(soup, page["url"]):
            existing = email_map.get(candidate.value)
            if existing is None or candidate.score > existing.score:
                email_map[candidate.value] = candidate
        phone_candidates, fax_candidates = extract_phones(soup, page["url"])
        for candidate in phone_candidates:
            existing = phone_map.get(candidate.value)
            if existing is None or candidate.score > existing.score:
                phone_map[candidate.value] = candidate
        for candidate in fax_candidates:
            existing = fax_map.get(candidate.value)
            if existing is None or candidate.score > existing.score:
                fax_map[candidate.value] = candidate
        for candidate in extract_location(soup, page["url"]):
            existing = location_map.get(candidate.value)
            if existing is None or candidate.score > existing.score:
                location_map[candidate.value] = candidate
        for candidate in extract_intro(soup, page["url"], page.get("category", "")):
            existing = intro_map.get(candidate.value)
            if existing is None or candidate.score > existing.score:
                intro_map[candidate.value] = candidate

    return {
        "emails": sorted(email_map.values(), key=lambda c: -c.score),
        "phones": sorted(phone_map.values(), key=lambda c: -c.score),
        "faxes": sorted(fax_map.values(), key=lambda c: -c.score),
        "locations": sorted(location_map.values(), key=lambda c: -c.score),
        "intros": sorted(intro_map.values(), key=lambda c: -c.score),
    }


def extract_profile(pages: list[dict], company_domain: str = "") -> dict:
    """pages: [{"url": str, "category": str, "html": str}, ...]

    company_domain을 주면 대표 이메일의 도메인이 회사 홈페이지 도메인과 일치하는지도 같이 판단한다
    (계열사/홈페이지 제작업체 이메일이 섞여 들어오는 걸 구분하기 위함).

    여기서 고른 대표값은 점수 1위를 기계적으로 뽑는 임시/근사 판단이다. 크롤러가 크롤링
    도중 "이제 그만 찾아도 되나"를 싸게 체크하는 용도로만 쓰고(has_enough_candidates),
    최종 결과에 쓸 대표값은 extract_candidates() + agent.decide_profile()로 판단한다.
    """
    if not pages:
        return empty_profile()

    collected = _collect_candidates(pages)
    emails_sorted = collected["emails"]
    phones_sorted = collected["phones"]
    faxes_sorted = collected["faxes"]
    location_sorted = collected["locations"]
    intro_sorted = collected["intros"]

    representative_email = emails_sorted[0].value if emails_sorted else None

    return {
        "contact": {
            "emails": [c.value for c in emails_sorted],
            "phones": [c.value for c in phones_sorted],
            "faxes": [c.value for c in faxes_sorted],
            "representative_email": representative_email,
            "representative_email_source_url": emails_sorted[0].source_url if emails_sorted else None,
            "representative_email_domain_matches_homepage": (
                email_domain_matches(representative_email, company_domain)
                if representative_email and company_domain
                else None
            ),
            "representative_phone": phones_sorted[0].value if phones_sorted else None,
            "representative_phone_source_url": phones_sorted[0].source_url if phones_sorted else None,
        },
        "location": {
            "value": location_sorted[0].value if location_sorted else None,
            "source_url": location_sorted[0].source_url if location_sorted else None,
            "candidates": [c.value for c in location_sorted[:5]],
        },
        "intro": {
            "value": intro_sorted[0].value if intro_sorted else None,
            "source_url": intro_sorted[0].source_url if intro_sorted else None,
            "candidates": [c.value for c in intro_sorted[:3]],
        },
    }


# 필드당 에이전트에게 넘길 후보 최대 개수. 후보 원문이 아니라 값/점수/출처 정도만 담기지만,
# 그래도 상한을 둬서 아주 큰 사이트에서 후보가 수십 개씩 쌓이는 걸 막는다.
MAX_CANDIDATES_FOR_AGENT = 8


def extract_candidates(pages: list[dict], company_domain: str = "") -> dict:
    """에이전트(agent.decide_profile)에게 넘길, 대표값 선정 전의 "느슨한" 후보 목록.

    extract_profile()과 다르게 여기서는 대표값을 고르지 않는다. 필드별 상위 후보를
    점수/출처 태그와 함께 그대로 넘겨서, 그 중 뭐가 진짜인지는 agent.py가 판단하게 한다.
    """
    empty = {"emails": [], "phones": [], "faxes": [], "locations": [], "intros": [], "company_domain": company_domain}
    if not pages:
        return empty

    collected = _collect_candidates(pages)

    def serialize(items: list[FieldCandidate]) -> list[dict]:
        return [
            {"value": c.value, "score": c.score, "source_url": c.source_url, "source_tag": c.source_tag}
            for c in items[:MAX_CANDIDATES_FOR_AGENT]
        ]

    return {
        "emails": serialize(collected["emails"]),
        "phones": serialize(collected["phones"]),
        "faxes": serialize(collected["faxes"]),
        "locations": serialize(collected["locations"]),
        "intros": serialize(collected["intros"]),
        "company_domain": company_domain,
    }


# ---------------------------------------------------------------------------
# Stage 2 extraction
#
# Stage 2 intentionally preserves evidence. It groups repeated values, but it
# never drops where a value came from: source URLs and contexts are accumulated
# under occurrences.

STAGE2_EMAIL_RE = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.IGNORECASE)
STAGE2_PHONE_RE = re.compile(
    r"(?<!\d)(?:(?:(?:\+?82[-.\s]?\(?0?\d{1,3}\)?|\(?0\d{1,3}\)?)[-.\s]?\d{3,4}[-.\s]?\d{4})|1(?:5|6|8|9)\d{2}[-.\s]?\d{4})(?!\d)"
)
BUSINESS_NUMBER_RE = re.compile(r"(?<!\d)\d{3}[-\s]?\d{2}[-\s]?\d{5}(?!\d)")
CORPORATE_NUMBER_RE = re.compile(r"(?<!\d)\d{6}[-\s]?\d{7}(?!\d)")
DATE_LIKE_RE = re.compile(r"(?<!\d)(?:19|20)\d{2}[-./년\s]?\d{1,2}[-./월\s]?\d{1,2}일?(?!\d)")
COMMERCE_REPORT_RE = re.compile(r"제?\s*\d{4}\s*[-]?\s*[가-힣]{2,12}\s*[-]?\s*\d{3,6}\s*호?")
COMMERCE_REPORT_PARTIAL_RE = re.compile(
    r"^(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주)"
    r"[가-힣]{1,12}-\d{3,6}호?$"
)
ADDRESS_CONTEXT_EXCLUDE_RE = re.compile(
    r"통신판매|신고번호|사업자\s*등록|법인\s*등록|등록번호|허가번호|개인정보|관리책임자|"
    r"면허|고유번호|자본금|연혁|수상|인증|설립|등록|이전|일자리|검색|시도별|활동|행사|프로그램|"
    r"업무\s*협약|명품\s*강소기업|벤처기업|법인설립|copyright|all rights reserved",
    re.IGNORECASE,
)
FAX_CONTEXT_RE = re.compile(
    r"fax|팩스|facsimile|(?<![A-Za-z])F\.?(?=\s*[:：]?\s*\d)",
    re.IGNORECASE,
)
PHONE_CONTEXT_RE = re.compile(
    r"대표전화|대표번호|전화번호|전화|전\s*화|연락처|문의|tel|phone|customer|고객센터|"
    r"(?<![A-Za-z])T\.?(?=\s*[:：]?\s*\d)",
    re.IGNORECASE,
)
PUBLIC_PHONE_LABEL_RE = re.compile(
    r"(?:대표\s*(?:전화|번호)|본사\s*(?:전화|번호)|회사\s*(?:전화|번호)|고객센터)\s*[:：]?\s*$",
    re.IGNORECASE,
)
FAX_NEAR_LABEL_RE = re.compile(r"fax|팩스|facsimile|\bF\.?\b", re.IGNORECASE)
TEL_NEAR_LABEL_RE = re.compile(r"tel|phone|전화|\bT\.?\b", re.IGNORECASE)
NON_FAX_AFTER_LABEL_RE = re.compile(
    r"tel|phone|전화|대표전화|연락처|contact|ir\s*contact|금융정보|카드|공제|문의|고객센터|e-?mail|이메일|주소|"
    r"국내영업|해외영업|A/S\s*관리|"
    r"[가-힣A-Za-z0-9 ]{1,24}(?:팀|부서|부|과|실|본부|센터)",
    re.IGNORECASE,
)
MOBILE_CONTEXT_RE = re.compile(r"mobile|휴대폰|핸드폰|h\.?p", re.IGNORECASE)
LABEL_RE = re.compile(
    r"(대표전화|대표번호|대표|본사|공장|지점|지사|사업소|영업소|연구소|부설연구소|서울사무소|"
    r"광주지사|고객센터|A/S|AS|문의|영업문의|팩스|FAX|TEL|전화|메일|이메일|"
    r"[가-힣A-Za-z0-9()/&·.\- ]{1,24}(?:팀|본부|센터|사업소)|"
    r"E-mail|Email|주소|Address|Office|Factory)",
    re.IGNORECASE,
)
PLACEHOLDER_EMAIL_RE = re.compile(r"^(test|example|sample|admin)@|@example\.|@test\.", re.IGNORECASE)
PLACEHOLDER_PHONE_RE = re.compile(
    r"^(?:01012341234|021231234|0212341234|0212345678|0311231234|03112341234|0000000000|00000000000)$"
)
CONTACT_POINT_LABEL_RE = re.compile(
    r"^(?:본\s*사|본사|본사\s*및\s*공장|서울지사|광주지사|[가-힣A-Za-z ]{1,12}지사|"
    r"제\s*\d+\s*공장|\d+(?:st|nd|rd|th)\s*공장|[가-힣A-Za-z ]{1,12}공장|"
    r"공장|사무소|[가-힣A-Za-z ]{1,12}사무실|[가-힣A-Za-z ]{1,12}영업소|"
    r"[가-힣A-Za-z ]{1,12}사업부|[가-힣A-Za-z0-9()/&·.\- ]{1,24}사업소|"
    r"[가-힣A-Za-z0-9()/&·.\- ]{1,24}본부|[가-힣A-Za-z0-9()/&·.\- ]{1,24}팀|"
    r"[가-힣A-Za-z0-9()/&·.\- ]{1,24}센터|연구소|고객센터|A/S\s*센터)$",
    re.IGNORECASE,
)
CONTACT_POINT_SIGNAL_RE = re.compile(r"주소|address|tel|phone|전화|fax|팩스|email|e-mail|메일", re.IGNORECASE)
CONTACT_POINT_INLINE_LABEL_RE = re.compile(
    r"(?P<label>본\s*사|본사|본사\s*및\s*공장|서울지사|광주지사|[가-힣A-Za-z ]{1,12}지사|"
    r"제\s*\d+\s*공장|\d+(?:st|nd|rd|th)\s*공장|[가-힣A-Za-z ]{1,12}공장|"
    r"공장|사무소|[가-힣A-Za-z ]{1,12}사무실|[가-힣A-Za-z ]{1,12}영업소|"
    r"[가-힣A-Za-z ]{1,12}사업부|[가-힣A-Za-z0-9()/&·.\- ]{1,24}사업소|"
    r"[가-힣A-Za-z0-9()/&·.\- ]{1,24}본부|[가-힣A-Za-z0-9()/&·.\- ]{1,24}팀|"
    r"[가-힣A-Za-z0-9()/&·.\- ]{1,24}센터|연구소|고객센터|A/S\s*센터)\s*[:：]",
    re.IGNORECASE,
)
CONTACT_FIELD_LABELS = {"", "전화", "fax", "팩스", "tel", "문의", "대표전화", "대표번호", "email", "e-mail", "메일", "이메일"}

ADDRESS_REGION_PATTERN = (
    r"서울특별시|부산광역시|대구광역시|인천광역시|광주광역시|대전광역시|울산광역시|"
    r"세종특별자치시|경기도|강원특별자치도|강원도|충청북도|충청남도|전라북도|"
    r"전북특별자치도|전라남도|경상북도|경상남도|제주특별자치도|"
    r"서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주"
)
ADDRESS_RE = re.compile(
    rf"(?:\[\s*\d{{5}}\s*\]\s*)?"
    rf"(?:{ADDRESS_REGION_PATTERN})\s*"
    rf"[가-힣A-Za-z0-9·.\- ]{{0,30}}?(?:시|군|구)\s*"
    rf"[가-힣A-Za-z0-9·.\- ]{{0,70}}?(?:로|길|동|읍|면|리)\s*"
    rf"\d{{1,5}}(?:-\d{{1,5}})?"
    rf"(?:\s*(?:번지|호|층|[가-힣A-Za-z0-9·().,\-/ ]{{0,50}}))?",
    re.IGNORECASE,
)
ADDRESS_LOOSE_RE = re.compile(
    rf"(?:\[\s*\d{{5}}\s*\]\s*)?"
    rf"(?:{ADDRESS_REGION_PATTERN})\s*"
    rf"[가-힣A-Za-z0-9·.\- ]{{0,35}}?(?:시|군|구)\s+"
    rf"[가-힣A-Za-z0-9·().,\-/ ]{{2,120}}?"
    rf"(?:\d{{1,5}}(?:-\d{{1,5}})?|번지|층|호|빌딩|타워|센터|공단|단지|공장|사무소)"
    rf"[가-힣A-Za-z0-9·().,\-/ ]{{0,40}}",
    re.IGNORECASE,
)

STAGE2_BLOCK_TAGS = [
    "address", "footer", "tr", "li", "p", "dd", "td", "div", "section", "article", "main",
]
STAGE2_TEXT_REMOVE_TAGS = {"script", "style", "noscript", "template", "svg"}
ADDRESS_LABEL_HINT_RE = re.compile(r"주소|주\s*소|소재지|사업장|본사|공장|address|location|office|factory", re.IGNORECASE)
ADDRESS_SHAPE_HINT_RE = re.compile(r"(?:로|길|읍|면|동|리)\s*\d|번지|층|호|빌딩|타워|센터|공단|단지|공장|사무소")
ADDRESS_TRAFFIC_NOISE_RE = re.compile(r"도착|출발|승차장소|하차장소|정류장|셔틀|버스|운천역|상무역|만호초교")
PRIVACY_CONTACT_CONTEXT_RE = re.compile(
    r"개인정보|privacy|e-?privacy|minor|prosecutor|police|cyber|spo\.go\.kr|ctrc\.go\.kr|1336\.or\.kr",
    re.IGNORECASE,
)


def text_hash(value: str) -> str:
    return hashlib.sha1(normalize_space(value).encode("utf-8", errors="ignore")).hexdigest()[:16]


def stage2_soup(html: str) -> BeautifulSoup:
    soup = BeautifulSoup(html or "", "lxml")
    for comment in soup.find_all(string=lambda node: isinstance(node, Comment)):
        comment.extract()
    for tag in soup.find_all(list(STAGE2_TEXT_REMOVE_TAGS)):
        tag.decompose()
    return soup


def stage2_text(tag: Tag | BeautifulSoup) -> str:
    return normalize_space(tag.get_text(" ", strip=True))


def stage2_title(soup: BeautifulSoup) -> str:
    return normalize_space(soup.title.get_text(" ", strip=True)) if soup.title else ""


def stage2_meta_descriptions(soup: BeautifulSoup) -> list[str]:
    values: list[str] = []
    for attrs in ({"name": "description"}, {"property": "og:description"}):
        tag = soup.find("meta", attrs=attrs)
        if tag and tag.get("content"):
            content = normalize_space(tag["content"])
            if content and content not in values:
                values.append(content)
    return values


def detect_section(tag: Tag | None) -> str:
    node = tag
    while node is not None and getattr(node, "name", None):
        name = (node.name or "").lower()
        role = (node.get("role") or "").lower() if hasattr(node, "get") else ""
        classes = " ".join(node.get("class", []) if hasattr(node, "get") else []).lower()
        node_id = (node.get("id") or "").lower() if hasattr(node, "get") else ""
        haystack = f"{name} {role} {classes} {node_id}"
        if name == "footer" or role == "contentinfo" or "footer" in haystack or "foot" in haystack:
            return "footer"
        if name == "header" or role == "banner":
            return "header"
        if name == "nav" or role == "navigation" or "gnb" in haystack or "lnb" in haystack:
            return "nav"
        if name == "main" or role == "main" or "content" in haystack:
            return "main"
        if name == "tr":
            return "table_row"
        if name == "li":
            return "list_item"
        node = node.parent
    return "body"


def nearby_heading(tag: Tag | None) -> str:
    if tag is None:
        return ""
    for node in [tag, *list(tag.parents)[:4]]:
        if not isinstance(node, Tag):
            continue
        for prev in node.find_all_previous(["h1", "h2", "h3", "h4", "dt", "strong", "b"], limit=3):
            text = stage2_text(prev)
            if 1 <= len(text) <= 40:
                return text
    return ""


def infer_label(context: str, value_start: int = -1, heading: str = "") -> str:
    search_area = context if value_start < 0 else context[max(0, value_start - 80):value_start]
    labels = [m.group(0) for m in LABEL_RE.finditer(search_area)]
    if labels:
        return labels[-1]
    if heading:
        return heading[:80]
    return ""


def infer_phone_kind(context: str, value_start: int, label: str = "") -> str:
    segment = context[max(0, value_start - 80):value_start]
    fax_hit = None
    for match in FAX_NEAR_LABEL_RE.finditer(segment):
        fax_hit = match.end()
    tel_hit = None
    for match in TEL_NEAR_LABEL_RE.finditer(segment):
        tel_hit = match.end()
    if fax_hit is not None and (tel_hit is None or fax_hit > tel_hit):
        after_fax_label = segment[fax_hit:]
        if not NON_FAX_AFTER_LABEL_RE.search(after_fax_label):
            return "fax"
    short_segment = context[max(0, value_start - 15):value_start]
    short_fax_hit = None
    for match in FAX_NEAR_LABEL_RE.finditer(short_segment):
        short_fax_hit = match.end()
    short_tel_hit = None
    for match in TEL_NEAR_LABEL_RE.finditer(short_segment):
        short_tel_hit = match.end()
    if short_fax_hit is not None and (short_tel_hit is None or short_fax_hit > short_tel_hit):
        return "fax"
    return "phone"


def normalize_stage2_phone(value: str) -> str:
    raw = re.sub(r"[^\d+]", "", value)
    international_82_rest = ""
    if raw.startswith("+82"):
        rest = raw[3:]
        international_82_rest = rest
        if len(rest) == 8 and rest.startswith(("15", "16", "18", "19")):
            raw = rest
        else:
            raw = rest if rest.startswith("0") else "0" + rest
    elif raw.startswith("+"):
        return ""
    elif raw.startswith("82") and len(raw) >= 10:
        rest = raw[2:]
        raw = rest if rest.startswith("0") else "0" + rest
    if PLACEHOLDER_PHONE_RE.fullmatch(raw):
        return ""
    if raw.startswith("0") and not re.match(r"^(?:02|0[3-6][1-5]|070|080|0303|050\d?|01[016789])", raw):
        if international_82_rest and len(international_82_rest) >= 10:
            return international_82_rest
        return ""
    if len(raw) >= 8 and set(raw[-7:]) == {"0"}:
        return ""
    return raw


def format_stage2_phone(normalized: str) -> str:
    if len(normalized) == 8 and normalized.startswith(("15", "16", "18")):
        return f"{normalized[:4]}-{normalized[4:]}"
    if normalized.startswith(("0502", "0505")) and len(normalized) == 11:
        return f"{normalized[:4]}-{normalized[4:-4]}-{normalized[-4:]}"
    if normalized.startswith("02") and len(normalized) in (9, 10):
        return f"{normalized[:2]}-{normalized[2:-4]}-{normalized[-4:]}"
    if len(normalized) in (10, 11):
        return f"{normalized[:3]}-{normalized[3:-4]}-{normalized[-4:]}"
    return normalized


def normalize_stage2_address(value: str) -> str:
    value = re.sub(r"^\[\s*\d{5}\s*\]\s*", "", value)
    value = re.split(
        r"\s*(?=대표전화|대표번호|대표\s*[:：]?|전화|연락처|팩스|FAX|TEL|Phone|"
        r"T\.?\s*[:：]?\s*\d|F\.?\s*[:：]?\s*\d|Email|E-mail|메일|사업자|통신판매|개인정보|"
        r"홈페이지|사업분야|회원로그인|회원가입|로그인|회사소개|회사개요|branch_|area_code|http|www\.|Facebook|Instagram|NAVER|blog|Copyright|카카오|인스타그램|페이스북|블로그)",
        value,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    value = re.split(
        r"\s+(?=(?:회사명|대표이사|대표전화|광주지사|서울지사|스페인\s*본사|일본\s*본사|"
        r"제\s*\d+\s*공장|\d+(?:st|nd|rd|th)\s*공장)\s*(?:[:|│]|$))",
        value,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    value = re.split(r"\s*\(?우(?:편번호)?\s*[:：]?\s*\d{0,5}\)?", value, maxsplit=1)[0]
    value = re.sub(r"\s+", " ", value)
    value = re.sub(r"\s+area$", "", value, flags=re.IGNORECASE)
    value = value.strip(" ,.;")
    return value


def address_key(value: str) -> str:
    return re.sub(r"[\s,\[\]().-]+", "", normalize_stage2_address(value)).lower()


def is_bad_phone_context(raw_value: str, context: str) -> bool:
    compact = re.sub(r"\s+", "", context)
    raw_compact = re.sub(r"\s+", "", raw_value)
    if BUSINESS_NUMBER_RE.search(raw_compact):
        return True
    if CORPORATE_NUMBER_RE.search(raw_compact) or DATE_LIKE_RE.fullmatch(raw_value.strip()):
        return True
    normalized = normalize_stage2_phone(raw_value)
    if len(normalized) == 8 and normalized.startswith(("15", "16", "18", "19")) and not PHONE_CONTEXT_RE.search(context):
        return True
    value_index = context.find(raw_value)
    label_prefix = context[max(0, value_index - 40) : value_index] if value_index >= 0 else ""
    has_public_phone_label = bool(PUBLIC_PHONE_LABEL_RE.search(label_prefix))
    if PRIVACY_CONTACT_CONTEXT_RE.search(context) and not has_public_phone_label:
        return True
    has_contact_number_context = bool(
        PHONE_CONTEXT_RE.search(context) or FAX_CONTEXT_RE.search(context)
    )
    return bool(ADDRESS_CONTEXT_EXCLUDE_RE.search(context) and not has_contact_number_context)


def is_bad_email_context(value: str, context: str) -> bool:
    return bool(PLACEHOLDER_EMAIL_RE.search(value))


def is_bad_address_context(value: str, context: str) -> bool:
    compact_value = re.sub(r"\s+", "", value)
    has_address_label = bool(ADDRESS_LABEL_HINT_RE.search(context))
    if ADDRESS_TRAFFIC_NOISE_RE.search(value) and not has_address_label:
        return True
    if (
        COMMERCE_REPORT_RE.search(value)
        or COMMERCE_REPORT_PARTIAL_RE.search(compact_value)
        or ADDRESS_CONTEXT_EXCLUDE_RE.search(value)
    ):
        return True
    if (COMMERCE_REPORT_RE.search(context) or ADDRESS_CONTEXT_EXCLUDE_RE.search(context)) and not has_address_label:
        return True
    if not has_address_label and not ADDRESS_SHAPE_HINT_RE.search(value):
        return True
    return False


def value_occurrence(
    source_url: str,
    section: str,
    context: str,
    label: str = "",
    source_tag: str = "",
    html_saved_path: str = "",
    value_start: int = -1,
    value_end: int = -1,
) -> dict[str, Any]:
    context = normalize_space(context)
    if value_start >= 0 and len(context) > 500:
        start = max(0, value_start - 220)
        end = min(len(context), max(value_end, value_start) + 280)
        if end - start < 500:
            start = max(0, min(start, end - 500))
            end = min(len(context), start + 500)
        context = context[start:end]
    return {
        "source_url": source_url,
        "section": section,
        "label": label,
        "context": context[:500],
        "source_tag": source_tag,
        "html_saved_path": html_saved_path,
    }


def add_grouped_value(bucket: dict[str, dict[str, Any]], key: str, value: str, occurrence: dict[str, Any], **extra: Any) -> None:
    if not key:
        return
    if key not in bucket:
        bucket[key] = {
            "value": value,
            "normalized": key,
            "occurrences": [],
            **extra,
        }
    item = bucket[key]
    for name, val in extra.items():
        item.setdefault(name, val)
    occurrence_key = (
        occurrence.get("source_url"),
        occurrence.get("section"),
        occurrence.get("label"),
        occurrence.get("context"),
    )
    if all(
        (
            existing.get("source_url"),
            existing.get("section"),
            existing.get("label"),
            existing.get("context"),
        ) != occurrence_key
        for existing in item["occurrences"]
    ):
        item["occurrences"].append(occurrence)


def add_values_from_context(
    context: str,
    url: str,
    section: str,
    label_hint: str,
    source_tag: str,
    html_saved_path: str,
    emails: dict[str, dict[str, Any]],
    phones: dict[str, dict[str, Any]],
    faxes: dict[str, dict[str, Any]],
    addresses: dict[str, dict[str, Any]],
) -> None:
    context = normalize_space(context)
    if not context:
        return

    for match in STAGE2_EMAIL_RE.finditer(context):
        value = match.group(0).lower().strip(".,;:")
        local_context = context[max(0, match.start() - 80):match.end() + 80]
        if is_bad_email_context(value, local_context):
            continue
        add_grouped_value(
            emails,
            value,
            value,
            value_occurrence(
                url,
                section,
                context,
                infer_label(context, match.start(), label_hint),
                source_tag,
                html_saved_path,
                match.start(),
                match.end(),
            ),
            is_placeholder=bool(PLACEHOLDER_EMAIL_RE.search(value)),
        )

    for match in STAGE2_PHONE_RE.finditer(context):
        raw = match.group(0)
        local_context = context[max(0, match.start() - 80):match.end() + 80]
        if is_bad_phone_context(raw, local_context):
            continue
        key = normalize_stage2_phone(raw)
        if not key:
            continue
        label = infer_label(context, match.start(), label_hint)
        kind = infer_phone_kind(context, match.start(), label)
        target = faxes if kind == "fax" else phones
        add_grouped_value(
            target,
            key,
            format_stage2_phone(key),
            value_occurrence(url, section, context, label, source_tag, html_saved_path, match.start(), match.end()),
            kind=kind,
            is_mobile=key.startswith("010"),
        )

    for address_re in (ADDRESS_RE, ADDRESS_LOOSE_RE):
        for match in address_re.finditer(context):
            value = normalize_stage2_address(match.group(0))
            local_context = context[max(0, match.start() - 80):match.end() + 80]
            if is_bad_address_context(value, local_context):
                continue
            key = address_key(value)
            add_grouped_value(
                addresses,
                key,
                value,
                value_occurrence(
                    url,
                    section,
                    context,
                    infer_label(context, match.start(), label_hint),
                    source_tag,
                    html_saved_path,
                    match.start(),
                    match.end(),
                ),
            )


JSON_CONTACT_KEY_RE = re.compile(r"(tel|phone|fax|addr|address|email|mail|branch|office|factory|지점|주소|전화|팩스|메일)", re.IGNORECASE)


def structured_text_contexts(raw_text: str) -> list[tuple[str, str]]:
    """Return contact-like text contexts from JSON/text payloads and rich HTML attributes."""
    contexts: list[tuple[str, str]] = []
    raw_text = re.sub(r"<!--.*?-->", " ", raw_text or "", flags=re.DOTALL)
    stripped = raw_text.strip()

    def walk(value: Any, key: str = "") -> None:
        if isinstance(value, dict):
            pieces: list[str] = []
            for item_key, item_value in value.items():
                if isinstance(item_value, (str, int, float)):
                    pieces.append(f"{item_key} {item_value}")
            text = normalize_space(" ".join(pieces))
            if text and JSON_CONTACT_KEY_RE.search(text):
                contexts.append(("json_record", text))
            for item_key, item_value in value.items():
                walk(item_value, str(item_key))
        elif isinstance(value, list):
            for item in value:
                walk(item, key)
        elif isinstance(value, str) and JSON_CONTACT_KEY_RE.search(key):
            contexts.append(("json_value", f"{key} {value}"))

    if stripped.startswith(("{", "[")):
        try:
            walk(json.loads(stripped))
        except json.JSONDecodeError:
            pass

    for match in re.finditer(
        r"(?:data-content|data-original-title|title|aria-label|alt)\s*=\s*(['\"])(?P<value>.*?)(?<!\\)\1",
        raw_text,
        flags=re.IGNORECASE | re.DOTALL,
    ):
        value = normalize_space(BeautifulSoup(html_lib.unescape(match.group("value")), "lxml").get_text(" ", strip=True))
        if value and (STAGE2_EMAIL_RE.search(value) or STAGE2_PHONE_RE.search(value) or ADDRESS_LABEL_HINT_RE.search(value)):
            contexts.append(("html_attribute", value))

    seen: set[tuple[str, str]] = set()
    unique: list[tuple[str, str]] = []
    for section, text in contexts:
        key = (section, text[:1000])
        if key in seen:
            continue
        seen.add(key)
        unique.append((section, text))
    return unique


def iter_stage2_blocks(soup: BeautifulSoup) -> list[Tag]:
    blocks: list[Tag] = []
    for tag in soup.find_all(STAGE2_BLOCK_TAGS):
        if tag.name in STAGE2_TEXT_REMOVE_TAGS:
            continue
        text = stage2_text(tag)
        if not text or len(text) < 3:
            continue
        if tag.name in ("div", "section", "article", "main"):
            nested_blocks = [
                child for child in tag.find_all(STAGE2_BLOCK_TAGS)
                if child is not tag and len(stage2_text(child)) >= 3
            ]
            if nested_blocks:
                continue
        if len(text) > 2500 and tag.name not in ("footer", "main", "section", "article"):
            continue
        blocks.append(tag)
    return blocks


def stage2_context_for_block(tag: Tag) -> str:
    text = stage2_text(tag)
    parent = tag.parent if isinstance(tag.parent, Tag) else None
    if parent is not None:
        parent_text = stage2_text(parent)
        if (
            len(parent_text) <= 350
            and text in parent_text
            and STAGE2_PHONE_RE.search(parent_text)
            and (PHONE_CONTEXT_RE.search(parent_text) or FAX_CONTEXT_RE.search(parent_text))
        ):
            return parent_text
    return text


FOOTER_DECORATION_RE = re.compile(
    r"카카오|인스타그램|페이스북|블로그|하단로고|상단로고|"
    r"kakao|instagram|facebook|youtube|blog|footer\s*logo|top",
    re.IGNORECASE,
)
FOOTER_SIGNAL_RE = re.compile(
    r"주소|대표|전화|팩스|메일|이메일|사업자|상호|개인정보|copyright|all rights|"
    r"address|tel|phone|fax|email",
    re.IGNORECASE,
)


def footer_dedupe_key(text: str) -> str:
    key = FOOTER_DECORATION_RE.sub(" ", text or "")
    key = normalize_space(key).lower()
    return re.sub(r"[\s|·•,.;:()\[\]{}<>/\-_=+~]+", "", key)


def collect_stage2_footers(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    for page in pages:
        soup = stage2_soup(page.get("html", ""))
        footer_tags = []
        for tag in soup.find_all(lambda node: isinstance(node, Tag) and detect_section(node) == "footer"):
            if any(isinstance(parent, Tag) and detect_section(parent) == "footer" for parent in tag.parents):
                continue
            footer_tags.append(tag)
        for footer in footer_tags:
            text = stage2_text(footer)
            if len(text) < 10:
                continue
            if not FOOTER_SIGNAL_RE.search(text):
                continue
            key = text_hash(footer_dedupe_key(text))
            grouped.setdefault(key, {"footer_id": f"footer_{len(grouped) + 1:03d}", "text": text, "source_urls": []})
            if len(text) < len(grouped[key]["text"]):
                grouped[key]["text"] = text
            if page.get("url") not in grouped[key]["source_urls"]:
                grouped[key]["source_urls"].append(page.get("url"))
    return list(grouped.values())


def extract_stage2_values_from_page(page: dict[str, Any]) -> dict[str, dict[str, dict[str, Any]]]:
    soup = stage2_soup(page.get("html", ""))
    url = page.get("url", "")
    html_saved_path = page.get("html_saved_path", "")
    emails: dict[str, dict[str, Any]] = {}
    phones: dict[str, dict[str, Any]] = {}
    faxes: dict[str, dict[str, Any]] = {}
    addresses: dict[str, dict[str, Any]] = {}

    for a in soup.find_all(["a", "area"], href=True):
        href = (a.get("href") or "").strip()
        context = stage2_text(a.parent if isinstance(a.parent, Tag) else a)
        section = detect_section(a)
        heading = nearby_heading(a)
        if href.lower().startswith("mailto:"):
            raw = href[7:].split("?", 1)[0].strip().lower()
            if STAGE2_EMAIL_RE.fullmatch(raw):
                add_grouped_value(
                    emails,
                    raw,
                    raw,
                    value_occurrence(url, section, context, infer_label(context, heading=heading), tag_path(a), html_saved_path),
                    is_placeholder=bool(PLACEHOLDER_EMAIL_RE.search(raw)),
                )
        if href.lower().startswith("tel:"):
            raw = href[4:].strip()
            key = normalize_stage2_phone(raw)
            if key:
                label = infer_label(context, heading=heading)
                kind = infer_phone_kind(context, max(0, context.find(a.get_text(" ", strip=True))), label)
                target = faxes if kind == "fax" else phones
                add_grouped_value(
                    target,
                    key,
                    format_stage2_phone(key),
                    value_occurrence(url, section, context, label, tag_path(a), html_saved_path),
                    kind=kind,
                    is_mobile=key.startswith("010"),
                )

    for block in iter_stage2_blocks(soup):
        context = stage2_context_for_block(block)
        section = detect_section(block)
        heading = nearby_heading(block)
        add_values_from_context(
            context,
            url,
            section,
            heading,
            tag_path(block),
            html_saved_path,
            emails,
            phones,
            faxes,
            addresses,
        )

    for section, context in structured_text_contexts(page.get("html", "")):
        add_values_from_context(
            context,
            url,
            section,
            "",
            section,
            html_saved_path,
            emails,
            phones,
            faxes,
            addresses,
        )

    return {"emails": emails, "phones": phones, "faxes": faxes, "addresses": addresses}


def merge_stage2_grouped(target: dict[str, dict[str, Any]], source: dict[str, dict[str, Any]]) -> None:
    for key, item in source.items():
        if key not in target:
            target[key] = item
            continue
        for occurrence in item.get("occurrences", []):
            add_grouped_value(
                target,
                key,
                target[key].get("value") or item.get("value") or key,
                occurrence,
                **{k: v for k, v in item.items() if k not in {"value", "normalized", "occurrences"}},
            )


def stage2_page_record(page: dict[str, Any]) -> dict[str, Any]:
    soup = stage2_soup(page.get("html", ""))
    text_full = stage2_text(soup)
    return {
        "url": page.get("url"),
        "fetch_url": page.get("fetch_url", page.get("url")),
        "final_url": page.get("final_url", page.get("url")),
        "original_urls": page.get("original_urls", []),
        "stage1_categories": page.get("stage1_categories", []),
        "source_candidates": page.get("source_candidates", []),
        "status": page.get("status", "fetched"),
        "reason": page.get("reason", ""),
        "title": stage2_title(soup),
        "meta_descriptions": stage2_meta_descriptions(soup),
        "text_hash": text_hash(text_full),
        "text_full": text_full,
        "html_saved_path": page.get("html_saved_path", ""),
        "duplicate_of": "",
    }


def mark_duplicate_pages(page_records: list[dict[str, Any]]) -> None:
    seen: dict[str, str] = {}
    for page in page_records:
        key = page.get("text_hash") or ""
        if not key:
            continue
        if key in seen:
            page["duplicate_of"] = seen[key]
        else:
            seen[key] = page.get("url") or ""


def stage2_llm_page_record(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "source_url": record.get("url", ""),
        "final_url": record.get("final_url", ""),
        "categories": record.get("stage1_categories", []),
        "status": record.get("status", ""),
        "reason": record.get("reason", ""),
        "title": record.get("title", ""),
        "meta_descriptions": record.get("meta_descriptions", []),
        "text": record.get("text_full", ""),
        "text_hash": record.get("text_hash", ""),
        "duplicate_of": record.get("duplicate_of", ""),
        "html_saved_path": record.get("html_saved_path", ""),
    }


def stage2_llm_footer_record(footer: dict[str, Any]) -> dict[str, Any]:
    return {
        "text": footer.get("text", ""),
        "source_urls": footer.get("source_urls", []),
    }


def stage2_context_key(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip().lower()


def stage2_llm_value_record(item: dict[str, Any], max_evidence: int = 12) -> dict[str, Any]:
    occurrences = item.get("occurrences") or []
    source_urls = list(dict.fromkeys(occ.get("source_url", "") for occ in occurrences if occ.get("source_url")))

    evidence: list[dict[str, Any]] = []
    seen_contexts: set[tuple[str, str, str]] = set()
    for occ in occurrences:
        key = (
            occ.get("section", ""),
            stage2_context_key(occ.get("label", "")),
            stage2_context_key(occ.get("context", "")),
        )
        if key in seen_contexts:
            continue
        seen_contexts.add(key)
        evidence.append(
            {
                "source_url": occ.get("source_url", ""),
                "section": occ.get("section", ""),
                "label": occ.get("label", ""),
                "context": occ.get("context", ""),
                "html_saved_path": occ.get("html_saved_path", ""),
            }
        )
        if len(evidence) >= max_evidence:
            break

    record = {
        "value": item.get("value", ""),
        "normalized": item.get("normalized", ""),
        "source_urls": source_urls,
        "evidence": evidence,
    }
    for key in ("kind", "is_mobile", "is_placeholder"):
        if key in item:
            record[key] = item[key]
    return record


def is_contact_point_label(text: str) -> bool:
    return bool(CONTACT_POINT_LABEL_RE.fullmatch(normalize_space(text or "")))


def contact_values_from_text(text: str) -> dict[str, list[str]]:
    emails: list[str] = []
    phones: list[str] = []
    faxes: list[str] = []
    addresses: list[str] = []

    for match in STAGE2_EMAIL_RE.finditer(text):
        value = match.group(0).lower().strip(".,;:")
        if value not in emails:
            emails.append(value)

    for match in STAGE2_PHONE_RE.finditer(text):
        raw = match.group(0)
        local_context = text[max(0, match.start() - 80):match.end() + 80]
        if is_bad_phone_context(raw, local_context):
            continue
        key = normalize_stage2_phone(raw)
        if not key:
            continue
        value = format_stage2_phone(key)
        label = infer_label(text, match.start())
        target = faxes if infer_phone_kind(text, match.start(), label) == "fax" else phones
        if value not in target:
            target.append(value)

    for address_re in (ADDRESS_RE, ADDRESS_LOOSE_RE):
        for match in address_re.finditer(text):
            value = normalize_stage2_address(match.group(0))
            local_context = text[max(0, match.start() - 80):match.end() + 80]
            if is_bad_address_context(value, local_context):
                continue
            if value and value not in addresses:
                addresses.append(value)

    return {"emails": emails, "phones": phones, "faxes": faxes, "addresses": addresses}


def contact_point_record(
    source_url: str,
    label: str,
    context: str,
    section: str,
    html_saved_path: str,
    source_tag: str = "",
) -> dict[str, Any] | None:
    context = normalize_space(context)
    values = contact_values_from_text(context)
    has_value = any(values[key] for key in ("emails", "phones", "faxes", "addresses"))
    if not has_value:
        return None
    if not label:
        label = infer_label(context)
    label = normalize_space(label)
    label_key = label.lower()
    contact_number_count = len(values["phones"]) + len(values["faxes"])
    if label_key in CONTACT_FIELD_LABELS:
        if values["addresses"] and contact_number_count:
            label = "대표 연락처"
        else:
            return None
    if len(values["addresses"]) >= 2 and contact_number_count >= 2:
        return None
    display_context = context
    if len(display_context) > 800:
        focus = ""
        for kind in ("emails", "phones", "faxes", "addresses"):
            if values[kind]:
                focus = values[kind][0]
                break
        focus_index = display_context.find(focus) if focus else -1
        if focus_index < 0 and focus:
            focus_digits = phone_digits(focus)
            if focus_digits:
                digits_seen = 0
                for idx, ch in enumerate(display_context):
                    if ch.isdigit():
                        digits_seen += 1
                        if phone_digits(display_context[idx:idx + len(focus) + 6]).startswith(focus_digits[:4]):
                            focus_index = idx
                            break
        if focus_index >= 0:
            start = max(0, focus_index - 320)
            end = min(len(display_context), focus_index + 480)
            display_context = display_context[start:end]
        else:
            display_context = display_context[:800]
    return {
        "source_url": source_url,
        "label": label,
        "phones": values["phones"],
        "faxes": values["faxes"],
        "emails": values["emails"],
        "addresses": values["addresses"],
        "section": section,
        "context": display_context[:800],
        "source_tag": source_tag,
        "html_saved_path": html_saved_path,
    }


def contact_point_label_from_structured_text(text: str) -> str:
    for pattern in (
        r"(?:branch_name|office_name|factory_name|name|지점명|사업장명)\s+([가-힣A-Za-z0-9().\-\s]{1,30})",
        r"(?:본사|공장|지점|지사|영업소|사무소)\s*[:：]\s*([가-힣A-Za-z0-9().\-\s]{1,30})",
    ):
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            label = normalize_space(match.group(1))
            label = re.split(
                r"\s+(?:branch(?:_|$)|branch_tel|branch_fax|branch_addr|tel|fax|phone|addr|address|전화|팩스|주소)\b",
                label,
                maxsplit=1,
                flags=re.IGNORECASE,
            )[0]
            if label:
                return label[:80]
    return ""


def dedupe_contact_points(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    deduped: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, str, str]] = set()
    for record in records:
        key = (
            stage2_context_key(record.get("label", "")),
            "|".join(record.get("phones") or []),
            "|".join(record.get("faxes") or []),
            "|".join(record.get("addresses") or []),
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(record)
    return deduped


def split_inline_contact_segments(line: str) -> list[tuple[str, str]]:
    matches = list(CONTACT_POINT_INLINE_LABEL_RE.finditer(line))
    if len(matches) < 2:
        return []
    segments: list[tuple[str, str]] = []
    for index, match in enumerate(matches):
        start = match.start()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(line)
        label = normalize_space(match.group("label"))
        segment = normalize_space(line[start:end])
        if segment:
            segments.append((label, segment))
    return segments


def is_contact_pair_label(line: str) -> bool:
    text = normalize_space(line)
    if not text or len(text) > 50:
        return False
    if text.lower() in {"home", "close", "top"}:
        return False
    if text in {"회사소개", "사업분야", "홍보센터", "지속가능경영", "개인정보처리방침", "사이트맵"}:
        return False
    values = contact_values_from_text(text)
    if values["phones"] or values["faxes"] or values["emails"] or values["addresses"]:
        return False
    return bool(
        re.search(
            r"(?:팀|본부|센터|연구소|사업소|지사|지점|공장|사무소|영업소|사업부|\(CSO\)|관리자)$",
            text,
            flags=re.IGNORECASE,
        )
    )


def is_contact_value_line(line: str) -> bool:
    text = normalize_space(line)
    if not text or len(text) > 80:
        return False
    values = contact_values_from_text(text)
    return bool(values["phones"] or values["faxes"] or values["emails"])


def extract_contact_points_from_page(page: dict[str, Any]) -> list[dict[str, Any]]:
    soup = stage2_soup(page.get("html", ""))
    url = page.get("url", "")
    html_saved_path = page.get("html_saved_path", "")
    records: list[dict[str, Any]] = []

    raw_lines = soup.get_text("\n", strip=True).splitlines()
    lines: list[str] = []
    for raw_line in raw_lines:
        for part in re.split(r"\s*[│|]\s*", raw_line):
            text = normalize_space(part)
            if text:
                lines.append(text)

    current_label = ""
    current_lines: list[str] = []

    def flush_current() -> None:
        nonlocal current_label, current_lines
        if current_lines:
            record = contact_point_record(
                url,
                current_label,
                " ".join(current_lines),
                "contact_point",
                html_saved_path,
            )
            if record is not None:
                records.append(record)
        current_label = ""
        current_lines = []

    index = 0
    while index < len(lines):
        line = lines[index]
        next_line = lines[index + 1] if index + 1 < len(lines) else ""
        if is_contact_pair_label(line) and is_contact_value_line(next_line):
            flush_current()
            record = contact_point_record(
                url,
                line,
                f"{line} {next_line}",
                "contact_point",
                html_saved_path,
            )
            if record is not None:
                records.append(record)
            index += 2
            continue

        segments = split_inline_contact_segments(line)
        if segments:
            flush_current()
            for label, segment in segments:
                record = contact_point_record(
                    url,
                    label,
                    segment,
                    "contact_point",
                    html_saved_path,
                )
                if record is not None:
                    records.append(record)
            index += 1
            continue
        inline_label = re.match(
            r"^(?P<label>본\s*사|본사|서울지사|광주지사|[가-힣A-Za-z0-9 ]{1,12}지사|"
            r"제\s*\d+\s*공장|\d+(?:st|nd|rd|th)\s*공장|[가-힣A-Za-z ]{1,12}공장|"
            r"공장|사무소|[가-힣A-Za-z ]{1,12}사무실|[가-힣A-Za-z ]{1,12}영업소|"
            r"[가-힣A-Za-z ]{1,12}사업부|[가-힣A-Za-z0-9()/&·.\- ]{1,24}사업소|"
            r"[가-힣A-Za-z0-9()/&·.\- ]{1,24}본부|[가-힣A-Za-z0-9()/&·.\- ]{1,24}팀|"
            r"[가-힣A-Za-z0-9()/&·.\- ]{1,24}센터|연구소|고객센터|A/S\s*센터)\s*[:：]\s*(?P<rest>.*)$",
            line,
            flags=re.IGNORECASE,
        )
        if inline_label:
            flush_current()
            current_label = normalize_space(inline_label.group("label"))
            rest = normalize_space(inline_label.group("rest"))
            current_lines = [line] if rest else [current_label]
            if rest:
                flush_current()
            index += 1
            continue
        if is_contact_point_label(line):
            flush_current()
            current_label = line
            current_lines = [line]
            index += 1
            continue
        if current_label and len(current_lines) < 30:
            current_lines.append(line)
        index += 1

    flush_current()

    for section, context in structured_text_contexts(page.get("html", "")):
        record = contact_point_record(
            url,
            contact_point_label_from_structured_text(context),
            context,
            section,
            html_saved_path,
            section,
        )
        if record is not None:
            records.append(record)

    for block in iter_stage2_blocks(soup):
        text = stage2_text(block)
        if len(text) > 1200 or not CONTACT_POINT_SIGNAL_RE.search(text):
            continue
        values = contact_values_from_text(text)
        if not (values["phones"] or values["faxes"] or values["emails"]):
            continue
        if not values["addresses"] and not is_contact_point_label(nearby_heading(block)):
            continue
        record = contact_point_record(
            url,
            infer_label(text, heading=nearby_heading(block)),
            text,
            detect_section(block),
            html_saved_path,
            tag_path(block),
        )
        if record is not None:
            records.append(record)

    return dedupe_contact_points(records)


def extract_stage2_profile(
    pages: list[dict[str, Any]],
    company_name: str = "",
    homepage: str = "",
) -> dict[str, Any]:
    page_records = [stage2_page_record(page) for page in pages]
    mark_duplicate_pages(page_records)

    emails: dict[str, dict[str, Any]] = {}
    phones: dict[str, dict[str, Any]] = {}
    faxes: dict[str, dict[str, Any]] = {}
    addresses: dict[str, dict[str, Any]] = {}
    contact_points: list[dict[str, Any]] = []

    for page in pages:
        values = extract_stage2_values_from_page(page)
        merge_stage2_grouped(emails, values["emails"])
        merge_stage2_grouped(phones, values["phones"])
        merge_stage2_grouped(faxes, values["faxes"])
        merge_stage2_grouped(addresses, values["addresses"])
        contact_points.extend(extract_contact_points_from_page(page))

    for fax_key in list(faxes):
        phones.pop(fax_key, None)

    footers = collect_stage2_footers(pages)
    contact_candidates = {
        "emails": [stage2_llm_value_record(item) for item in emails.values()],
        "phones": [stage2_llm_value_record(item) for item in phones.values()],
        "faxes": [stage2_llm_value_record(item) for item in faxes.values()],
    }
    location_candidates = [stage2_llm_value_record(item) for item in addresses.values()]

    return {
        "company_name": company_name,
        "homepage": homepage,
        "candidate_pages": [stage2_llm_page_record(record) for record in page_records],
        "footer_texts": [stage2_llm_footer_record(footer) for footer in footers],
        "contact_candidates": contact_candidates,
        "contact_point_candidates": dedupe_contact_points(contact_points),
        "location_candidates": location_candidates,
    }
