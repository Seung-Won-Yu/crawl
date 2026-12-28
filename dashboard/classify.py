"""기업 정보에서 필터용 값(지역·시군구·업종군·규모·직원수 구간)을 판정한다.

목록 필터(company_facets)와 화면에 내려보내는 값이 모두 이 파일을 쓴다.
지역 이름표는 common/regions.json 하나이고 프런트엔드도 같은 파일을 읽는다.
규칙을 바꾸면 `python -m dashboard.facets --full`로 저장된 값을 다시 계산해야 한다.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

UNKNOWN = "미확인"

_REGIONS = json.loads(
    (Path(__file__).resolve().parent.parent / "common" / "regions.json").read_text(encoding="utf-8")
)
SUBREGIONS_BY_REGION: dict[str, list[str]] = _REGIONS["subregions"]
_REGION_ALIASES = sorted(_REGIONS["aliases"].items(), key=lambda item: len(item[0]), reverse=True)

_SPACE_RE = re.compile(r"\s+")
_SIGUNGU_RE = re.compile(r"([가-힣]+?(?:시|군|구))")
_NUMBER_RE = re.compile(r"\d[\d,]*")


def normalize_space(value: Any) -> str:
    return _SPACE_RE.sub(" ", str(value or "").replace("\xa0", " ")).strip()


# ── 지역 ──


def split_address(address: Any) -> tuple[str, str]:
    """주소를 (시도, 시군구)로 나눈다. 시도를 모르면 ("미확인", ""), 주소가 없으면 ("", "")."""
    text = normalize_space(address)
    if not text:
        return "", ""
    compact = re.sub(r"[\s,()]+", "", text)
    for alias, region in _REGION_ALIASES:
        if text.startswith(alias):
            rest = text[len(alias) :].strip(" ,()")
        elif compact.startswith(alias):
            rest = compact[len(alias) :]
        else:
            continue
        return region, _subregion(region, rest) or _first_sigungu(rest)
    return UNKNOWN, ""


def _first_sigungu(rest: str) -> str:
    match = _SIGUNGU_RE.match(rest)
    return match.group(1) if match else ""


def _subregion(region: str, text: str) -> str:
    """알려진 시군구 가운데 가장 앞에 나오는 이름. 같은 자리면 긴 이름을 고른다.

    '강서구명지동'에서 '서구'가, '남동구'에서 '동구'가 잡히지 않게 하기 위해서다.
    """
    found = [
        (text.index(name), -len(name), name)
        for name in SUBREGIONS_BY_REGION.get(region, ())
        if name in text
    ]
    return min(found)[2] if found else ""


def district_of(address: Any) -> str:
    """필터에 쓰는 시군구. 목록에 없는 이름이면 빈 문자열."""
    region, sigungu = split_address(address)
    return sigungu if sigungu in SUBREGIONS_BY_REGION.get(region, ()) else ""


# ── 업종 ──

_INDUSTRY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "농림어업": ("농업", "임업", "어업", "축산", "양식", "작물", "수산", "어로", "영농", "농산"),
    "광업": ("광업", "채굴", "석재", "골재"),
    "제조업": (
        "제조", "가공", "생산", "공장", "인쇄", "금형", "기계", "금속", "전자", "전기장비", "자동차",
        "선박", "식품", "음료", "섬유", "화학", "플라스틱", "콘크리트", "레미콘", "목재", "가구",
        "의복", "의료용 물질",
    ),
    "전기/가스/에너지": (
        "전기, 가스", "전기 가스", "전기업", "발전", "태양", "태양력", "태양광", "에너지", "증기",
        "공기 조절",
    ),
    "수도/환경/폐기물": ("수도", "하수", "폐기물", "환경", "재활용", "정화", "폐수", "수처리"),
    "건설업": (
        "건설", "공사업", "공사", "토목", "건축", "조경", "전기공사", "통신공사", "설비", "배관",
        "난방", "창호", "도장", "철근", "실내장식", "인테리어",
    ),
    "도소매/유통": (
        "도매", "소매", "유통", "무역", "상품", "판매", "통신판매", "전자상거래", "쇼핑몰", "중개",
        "대리점", "슈퍼마켓", "편의점",
    ),
    "운수/물류": (
        "운송", "물류", "화물", "택배", "여객", "창고", "보관", "항공", "해운", "운수",
    ),
    "숙박/음식점": (
        "숙박", "호텔", "여관", "음식", "음식점", "식당", "카페", "주점", "외식", "급식",
    ),
    "정보통신/소프트웨어": (
        "정보통신", "소프트웨어", "소프트웨어 개발", "소프트웨어 개발 및 공급", "시스템", "컴퓨터",
        "프로그래밍", "데이터", "포털", "인터넷", "온라인 정보 제공", "방송", "영상", "콘텐츠",
    ),
    "금융/보험": ("금융", "보험", "은행", "신용", "투자", "증권", "자산운용"),
    "부동산": (
        "부동산", "부동산 중개", "임대", "부동산 개발", "개발 및 공급", "분양", "주거용 건물 개발",
        "비주거용 건물 개발",
    ),
    "전문/과학/기술": (
        "전문", "과학", "기술", "엔지니어링", "연구", "연구개발", "개발", "컨설팅", "디자인",
        "건축설계", "설계", "측량", "광고", "마케팅", "법무", "회계", "세무",
    ),
    "사업시설/지원": (
        "사업시설", "시설관리", "경비", "청소", "인력공급", "고용알선", "여행사", "지원 서비스",
        "사무지원", "콜센터",
    ),
    "공공/행정": ("공공", "행정", "국방", "사회보장", "지자체", "정부"),
    "교육": ("교육", "학교", "학원", "훈련", "교습"),
    "보건/사회복지": ("보건", "의료", "병원", "의원", "약국", "복지", "요양", "사회복지"),
    "예술/스포츠/여가": (
        "예술", "스포츠", "여가", "오락", "공연", "전시", "박물관", "관광", "레저", "체육",
    ),
    "협회/수리/개인서비스": (
        "협회", "단체", "수리", "개인 서비스", "미용", "세탁", "장례", "종교",
    ),
}
_KEYWORD_GROUPS = [
    (keyword, group) for group, keywords in _INDUSTRY_KEYWORDS.items() for keyword in keywords
]
_PHRASE_SPLIT_RE = re.compile(r"[,/·|;>\n]+")


def _group_of_phrase(phrase: str) -> str:
    """가장 뒤에 나오는 낱말로 정한다. 업종명은 '무엇을 / 어떻게 하는 업'의 순서라서
    '기계장비 도매업'은 도매업이고 '건축설계 서비스업'은 설계업이다. 같은 자리면 긴 낱말."""
    best = (-1, 0, "")
    for keyword, group in _KEYWORD_GROUPS:
        index = phrase.rfind(keyword)
        if index >= 0 and (index + len(keyword), len(keyword)) > best[:2]:
            best = (index + len(keyword), len(keyword), group)
    return best[2]


def industry_group(industry: Any, business_overview: Any = "") -> str:
    """업종명으로 정하고, 업종명으로 알 수 없을 때만 사업내용의 앞쪽 항목부터 본다."""
    name = normalize_space(industry).lower()
    overview = normalize_space(business_overview).lower()
    if not name and not overview:
        return UNKNOWN
    group = _group_of_phrase(name)
    if group:
        return group
    for phrase in _PHRASE_SPLIT_RE.split(overview):
        group = _group_of_phrase(phrase)
        if group:
            return group
    return "기타"


# ── 규모 ──

# (키, 최소, 최대) — 화면의 employeeBands와 같은 키
EMPLOYEE_BANDS: tuple[tuple[str, int, float], ...] = (
    ("1-9", 1, 9),
    ("10-49", 10, 49),
    ("50-99", 50, 99),
    ("100-299", 100, 299),
    ("300+", 300, float("inf")),
)


def scale_group(value: Any) -> str:
    text = normalize_space(value)
    if "스타트업" in text:
        return "스타트업"
    if "대기업" in text:
        return "대기업"
    if "중견" in text:
        return "중견기업"
    if "중소" in text or "소기업" in text or "중기업" in text:
        return "중소기업"
    return ""


def employee_count_of(value: Any) -> int | None:
    """'22,404 명' 같은 원문에서 숫자만 뽑는다."""
    match = _NUMBER_RE.search(normalize_space(value))
    return int(match.group(0).replace(",", "")) if match else None


def employee_band(count: int | None) -> str:
    if count is not None:
        for key, low, high in EMPLOYEE_BANDS:
            if low <= count <= high:
                return key
    return "unknown"
