"""홈페이지에서 얻은 평문에서 전화·팩스·이메일을 뽑는다.

두 번 훑는다.
1. 글 전체를 한 덩어리로 보고 번호마다 앞뒤 80자로 종류와 채택 여부를 정한다.
2. 줄과 '|' 단위로 나눠 '서울지사: ...'처럼 묶인 연락처를 다시 읽는다. 전체로 볼 때
   옆의 다른 문구(개인정보 안내 등) 때문에 빠진 번호를 여기서 되살린다.

여기서 나온 값은 후보다. 저장 여부는 payload/contact_quality.py가 최종 판정한다.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

CONTEXT_CHARS = 80


@dataclass
class ContactValues:
    phones: list[str] = field(default_factory=list)
    faxes: list[str] = field(default_factory=list)
    emails: list[str] = field(default_factory=list)

    def merge(self, other: ContactValues) -> None:
        for name in ("phones", "faxes", "emails"):
            values = getattr(self, name)
            values.extend(value for value in getattr(other, name) if value not in values)


def normalize_space(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def _context(text: str, match: re.Match[str]) -> str:
    return text[max(0, match.start() - CONTEXT_CHARS) : match.end() + CONTEXT_CHARS]


# ── 이메일 ──

EMAIL_RE = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.IGNORECASE)
PLACEHOLDER_EMAIL_RE = re.compile(
    r"^(test|example|sample|admin)@|@example\.|@test\.", re.IGNORECASE
)


def _emails(text: str) -> list[str]:
    return [match.group(0).lower().strip(".,;:") for match in EMAIL_RE.finditer(text)]


# ── 전화·팩스 ──

PHONE_RE = re.compile(
    r"(?<!\d)(?:(?:(?:\+?82[-.\s]?\(?0?\d{1,3}\)?|\(?0\d{1,3}\)?)[-.\s]?\d{3,4}[-.\s]?\d{4})"
    r"|1(?:5|6|8|9)\d{2}[-.\s]?\d{4})(?!\d)"
)
# 0으로 시작하는 사업자번호는 없으므로 '0310123456' 같은 붙여 쓴 전화번호는 여기 걸리지 않는다.
BUSINESS_NUMBER_RE = re.compile(r"(?<!\d)[1-9]\d{2}[-\s]?\d{2}[-\s]?\d{5}(?!\d)")
CORPORATE_NUMBER_RE = re.compile(r"(?<!\d)\d{6}[-\s]?\d{7}(?!\d)")
DATE_LIKE_RE = re.compile(
    r"(?<!\d)(?:19|20)\d{2}[-./년\s]?\d{1,2}[-./월\s]?\d{1,2}일?(?!\d)"
)
PLACEHOLDER_PHONE_RE = re.compile(
    r"^(?:01012341234|021231234|0212341234|0212345678|0311231234|03112341234|0000000000|00000000000)$"
)
AREA_CODE_RE = re.compile(r"^(?:02|0[3-6][1-5]|070|080|0303|050\d?|01[016789])")
REPRESENTATIVE_PREFIXES = ("15", "16", "18", "19")

PHONE_CONTEXT_RE = re.compile(
    r"대표전화|대표번호|전화번호|전화|전\s*화|연락처|문의|tel|phone|customer|고객센터|"
    r"(?<![A-Za-z])T\.?(?=\s*[:：]?\s*\d)",
    re.IGNORECASE,
)
FAX_CONTEXT_RE = re.compile(
    r"fax|팩스|facsimile|(?<![A-Za-z])F\.?(?=\s*[:：]?\s*\d)", re.IGNORECASE
)
PUBLIC_PHONE_LABEL_RE = re.compile(
    r"(?:대표\s*(?:전화|번호)|본사\s*(?:전화|번호)|회사\s*(?:전화|번호)|고객센터)\s*[:：]?\s*$",
    re.IGNORECASE,
)
# 개인정보 보호책임자나 신고 기관의 번호는 회사 대표 연락처가 아니다.
PRIVACY_CONTEXT_RE = re.compile(
    r"개인정보|privacy|e-?privacy|minor|prosecutor|police|cyber|spo\.go\.kr|ctrc\.go\.kr|1336\.or\.kr",
    re.IGNORECASE,
)
NON_CONTACT_CONTEXT_RE = re.compile(
    r"통신판매|신고번호|사업자\s*등록|법인\s*등록|등록번호|허가번호|개인정보|관리책임자|"
    r"면허|고유번호|자본금|연혁|수상|인증|설립|등록|이전|일자리|검색|시도별|활동|행사|프로그램|"
    r"업무\s*협약|명품\s*강소기업|벤처기업|법인설립|copyright|all rights reserved",
    re.IGNORECASE,
)
FAX_LABEL_RE = re.compile(r"fax|팩스|facsimile|\bF\.?\b", re.IGNORECASE)
TEL_LABEL_RE = re.compile(r"tel|phone|전화|대표번호|\bT\.?\b", re.IGNORECASE)
# '팩스' 뒤에 이 말이 나오면 그다음 번호는 팩스가 아니다.
NEW_ITEM_AFTER_FAX_RE = re.compile(
    r"tel|phone|전화|대표전화|대표번호|연락처|contact|ir\s*contact|금융정보|카드|공제|문의|고객센터|"
    r"e-?mail|이메일|주소|국내영업|해외영업|A/S\s*관리|"
    r"[가-힣A-Za-z0-9 ]{1,24}(?:팀|부서|부|과|실|본부|센터)",
    re.IGNORECASE,
)


def normalize_phone(value: str) -> str:
    """숫자만 남긴 국내 번호. 국내 번호 모양이 아니면 빈 문자열."""
    raw = re.sub(r"[^\d+]", "", value)
    international = ""
    if raw.startswith("+82"):
        international = raw[3:]
        if len(international) == 8 and international.startswith(REPRESENTATIVE_PREFIXES):
            raw = international
        else:
            raw = international if international.startswith("0") else "0" + international
    elif raw.startswith("+"):
        return ""
    elif raw.startswith("82") and len(raw) >= 10:
        raw = raw[2:] if raw[2:].startswith("0") else "0" + raw[2:]
    if PLACEHOLDER_PHONE_RE.fullmatch(raw):
        return ""
    if raw.startswith("0") and not AREA_CODE_RE.match(raw):
        return international if len(international) >= 10 else ""
    if len(raw) >= 8 and set(raw[-7:]) == {"0"}:
        return ""
    return raw


def _is_other_number(raw: str, context: str) -> bool:
    """전화번호 모양이지만 사업자번호·날짜·신고번호이거나 회사 연락처가 아닌 경우."""
    compact = re.sub(r"\s+", "", raw)
    if BUSINESS_NUMBER_RE.search(compact) or CORPORATE_NUMBER_RE.search(compact):
        return True
    if DATE_LIKE_RE.fullmatch(raw.strip()):
        return True
    number = normalize_phone(raw)
    has_phone_word = bool(PHONE_CONTEXT_RE.search(context))
    if len(number) == 8 and number.startswith(REPRESENTATIVE_PREFIXES) and not has_phone_word:
        return True
    index = context.find(raw)
    before = context[max(0, index - 40) : index] if index >= 0 else ""
    if PRIVACY_CONTEXT_RE.search(context) and not PUBLIC_PHONE_LABEL_RE.search(before):
        return True
    return bool(
        NON_CONTACT_CONTEXT_RE.search(context)
        and not has_phone_word
        and not FAX_CONTEXT_RE.search(context)
    )


def _last_end(pattern: re.Pattern[str], text: str) -> int:
    return max((match.end() for match in pattern.finditer(text)), default=-1)


def _is_fax(text: str, start: int) -> bool:
    """번호 바로 앞에 나온 이름표가 팩스인지."""
    before = text[max(0, start - CONTEXT_CHARS) : start]
    fax_end = _last_end(FAX_LABEL_RE, before)
    if fax_end > _last_end(TEL_LABEL_RE, before) and not NEW_ITEM_AFTER_FAX_RE.search(
        before[fax_end:]
    ):
        return True
    nearest = text[max(0, start - 15) : start]
    return _last_end(FAX_LABEL_RE, nearest) > _last_end(TEL_LABEL_RE, nearest)


def _phones_and_faxes(text: str) -> tuple[list[str], list[str]]:
    phones: list[str] = []
    faxes: list[str] = []
    for match in PHONE_RE.finditer(text):
        if _is_other_number(match.group(0), _context(text, match)):
            continue
        number = normalize_phone(match.group(0))
        target = faxes if _is_fax(text, match.start()) else phones
        if number and number not in target:
            target.append(number)
    return phones, faxes


# ── 주소 ── 저장하지는 않고, 묶음이 연락처 묶음인지 판단할 때만 쓴다.

_REGION = (
    r"서울특별시|부산광역시|대구광역시|인천광역시|광주광역시|대전광역시|울산광역시|"
    r"세종특별자치시|경기도|강원특별자치도|강원도|충청북도|충청남도|전라북도|"
    r"전북특별자치도|전라남도|경상북도|경상남도|제주특별자치도|"
    r"서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주"
)
ADDRESS_RES = (
    re.compile(
        rf"(?:\[\s*\d{{5}}\s*\]\s*)?(?:{_REGION})\s*"
        rf"[가-힣A-Za-z0-9·.\- ]{{0,30}}?(?:시|군|구)\s*"
        rf"[가-힣A-Za-z0-9·.\- ]{{0,70}}?(?:로|길|동|읍|면|리)\s*"
        rf"\d{{1,5}}(?:-\d{{1,5}})?"
        rf"(?:\s*(?:번지|호|층|[가-힣A-Za-z0-9·().,\-/ ]{{0,50}}))?",
        re.IGNORECASE,
    ),
    re.compile(
        rf"(?:\[\s*\d{{5}}\s*\]\s*)?(?:{_REGION})\s*"
        rf"[가-힣A-Za-z0-9·.\- ]{{0,35}}?(?:시|군|구)\s+"
        rf"[가-힣A-Za-z0-9·().,\-/ ]{{2,120}}?"
        rf"(?:\d{{1,5}}(?:-\d{{1,5}})?|번지|층|호|빌딩|타워|센터|공단|단지|공장|사무소)"
        rf"[가-힣A-Za-z0-9·().,\-/ ]{{0,40}}",
        re.IGNORECASE,
    ),
)
ADDRESS_LABEL_RE = re.compile(
    r"주소|주\s*소|소재지|사업장|본사|공장|address|location|office|factory", re.IGNORECASE
)
ADDRESS_SHAPE_RE = re.compile(
    r"(?:로|길|읍|면|동|리)\s*\d|번지|층|호|빌딩|타워|센터|공단|단지|공장|사무소"
)
TRAFFIC_GUIDE_RE = re.compile(r"도착|출발|승차장소|하차장소|정류장|셔틀|버스|운천역|상무역|만호초교")
COMMERCE_REPORT_RE = re.compile(r"제?\s*\d{4}\s*[-]?\s*[가-힣]{2,12}\s*[-]?\s*\d{3,6}\s*호?")
COMMERCE_REPORT_PARTIAL_RE = re.compile(
    r"^(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주)"
    r"[가-힣]{1,12}-\d{3,6}호?$"
)
ADDRESS_END_RES = (
    re.compile(
        r"\s*(?=대표전화|대표번호|대표\s*[:：]?|전화|연락처|팩스|FAX|TEL|Phone|"
        r"T\.?\s*[:：]?\s*\d|F\.?\s*[:：]?\s*\d|Email|E-mail|메일|사업자|통신판매|개인정보|"
        r"홈페이지|사업분야|회원로그인|회원가입|로그인|회사소개|회사개요|branch_|area_code|http|www\.|"
        r"Facebook|Instagram|NAVER|blog|Copyright|카카오|인스타그램|페이스북|블로그)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\s+(?=(?:회사명|대표이사|대표전화|광주지사|서울지사|스페인\s*본사|일본\s*본사|"
        r"제\s*\d+\s*공장|\d+(?:st|nd|rd|th)\s*공장)\s*(?:[:|│]|$))",
        re.IGNORECASE,
    ),
    re.compile(r"\s*\(?우(?:편번호)?\s*[:：]?\s*\d{0,5}\)?"),
)


def _clean_address(value: str) -> str:
    value = re.sub(r"^\[\s*\d{5}\s*\]\s*", "", value)
    for pattern in ADDRESS_END_RES:
        value = pattern.split(value, maxsplit=1)[0]
    value = re.sub(r"\s+area$", "", normalize_space(value), flags=re.IGNORECASE)
    return value.strip(" ,.;")


def _is_not_address(value: str, context: str) -> bool:
    has_label = bool(ADDRESS_LABEL_RE.search(context))
    if (
        COMMERCE_REPORT_RE.search(value)
        or COMMERCE_REPORT_PARTIAL_RE.search(re.sub(r"\s+", "", value))
        or NON_CONTACT_CONTEXT_RE.search(value)
    ):
        return True
    return not has_label and bool(
        TRAFFIC_GUIDE_RE.search(value)
        or COMMERCE_REPORT_RE.search(context)
        or NON_CONTACT_CONTEXT_RE.search(context)
        or not ADDRESS_SHAPE_RE.search(value)
    )


def _addresses(text: str) -> list[str]:
    found: list[str] = []
    for pattern in ADDRESS_RES:
        for match in pattern.finditer(text):
            value = _clean_address(match.group(0))
            if value and value not in found and not _is_not_address(value, _context(text, match)):
                found.append(value)
    return found


# ── 지점·부서별 묶음 ──

_PLACE = (
    r"본\s*사|본사|본사\s*및\s*공장|서울지사|광주지사|[가-힣A-Za-z ]{1,12}지사|"
    r"제\s*\d+\s*공장|\d+(?:st|nd|rd|th)\s*공장|[가-힣A-Za-z ]{1,12}공장|"
    r"공장|사무소|[가-힣A-Za-z ]{1,12}사무실|[가-힣A-Za-z ]{1,12}영업소|"
    r"[가-힣A-Za-z ]{1,12}사업부|[가-힣A-Za-z0-9()/&·.\- ]{1,24}사업소|"
    r"[가-힣A-Za-z0-9()/&·.\- ]{1,24}본부|[가-힣A-Za-z0-9()/&·.\- ]{1,24}팀|"
    r"[가-힣A-Za-z0-9()/&·.\- ]{1,24}센터|연구소|고객센터|A/S\s*센터"
)
PLACE_LINE_RE = re.compile(rf"^(?:{_PLACE})$", re.IGNORECASE)
PLACE_ITEM_RE = re.compile(rf"(?P<label>{_PLACE})\s*[:：]", re.IGNORECASE)
PLACE_NAME_END_RE = re.compile(
    r"(?:팀|본부|센터|연구소|사업소|지사|지점|공장|사무소|영업소|사업부|\(CSO\)|관리자)$", re.IGNORECASE
)
PLACE_START_RE = re.compile(
    rf"^(?P<label>{_PLACE}|[가-힣A-Za-z0-9 ]{{1,12}}지사)\s*[:：]\s*(?P<rest>.*)$", re.IGNORECASE
)
LABEL_RE = re.compile(
    r"(대표전화|대표번호|대표|본사|공장|지점|지사|사업소|영업소|연구소|부설연구소|서울사무소|"
    r"광주지사|고객센터|A/S|AS|문의|영업문의|팩스|FAX|TEL|전화|메일|이메일|"
    r"[가-힣A-Za-z0-9()/&·.\- ]{1,24}(?:팀|본부|센터|사업소)|"
    r"E-mail|Email|주소|Address|Office|Factory)",
    re.IGNORECASE,
)
# 지점·부서 이름이 아니라 항목 이름인 것
FIELD_LABELS = {
    "", "전화", "fax", "팩스", "tel", "문의", "대표전화", "대표번호", "email", "e-mail", "메일", "이메일",
}
CONTACT_WORD_RE = re.compile(
    r"주소|address|tel|phone|전화|fax|팩스|email|e-mail|메일", re.IGNORECASE
)
MAX_LINES_PER_PLACE = 30


def _place_contacts(label: str, text: str) -> ContactValues | None:
    """지점 하나의 글에서 연락처를 읽는다. 지점의 연락처로 볼 수 없으면 None."""
    text = normalize_space(text)
    phones, faxes = _phones_and_faxes(text)
    addresses = _addresses(text)
    numbers = len(phones) + len(faxes)
    if not label:
        label = (LABEL_RE.findall(text) or [""])[-1]
    if normalize_space(label).lower() in FIELD_LABELS and not (addresses and numbers):
        return None
    if len(addresses) >= 2 and numbers >= 2:
        return None  # 여러 지점이 섞여 어느 번호가 어디 것인지 알 수 없다
    return ContactValues(phones, faxes, _emails(text))


def _is_name_line(line: str) -> bool:
    """번호 없이 '영업팀'처럼 부서·지점 이름만 적힌 줄."""
    return len(line) <= 50 and bool(PLACE_NAME_END_RE.search(line)) and not (
        _has_contact(line) or _addresses(line)
    )


def _has_contact(line: str) -> bool:
    phones, faxes = _phones_and_faxes(line)
    return bool(phones or faxes or EMAIL_RE.search(line))


def _place_groups(lines: list[str]) -> Iterable[tuple[str, str]]:
    """줄 목록을 (지점 이름, 그 지점의 글)로 묶는다."""
    label = ""
    group: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        following = lines[index + 1] if index + 1 < len(lines) else ""
        index += 1
        is_pair = len(following) <= 80 and _is_name_line(line) and _has_contact(following)
        items = [] if is_pair else list(PLACE_ITEM_RE.finditer(line))
        start = PLACE_START_RE.match(line)
        is_place = bool(PLACE_LINE_RE.fullmatch(line))
        if not (is_pair or len(items) >= 2 or start or is_place):
            if label and len(group) < MAX_LINES_PER_PLACE:
                group.append(line)
            continue

        if group:
            yield label, " ".join(group)
        label, group = "", []
        if is_pair:
            yield line, f"{line} {following}"
            index += 1
        elif len(items) >= 2:
            ends = [item.start() for item in items[1:]] + [len(line)]
            for item, end in zip(items, ends):
                yield normalize_space(item["label"]), line[item.start() : end]
        elif start and start["rest"].strip():
            yield normalize_space(start["label"]), line
        else:
            label = normalize_space(start["label"]) if start else line
            group = [label]
    if group:
        yield label, " ".join(group)


# ── 진입점 ──


def find_contacts(sections: Iterable[str]) -> ContactValues:
    """글 조각들에서 연락처 후보를 찾는다. 앞에 나온 값이 앞에 온다."""
    texts = [section.strip() for section in sections if section.strip()]
    pieces = [normalize_space(text) for text in texts]
    blocks = [piece for piece in pieces if len(piece) >= 3]

    # 글이 짧고 연락처 이름표가 있으면 조각을 이어서 본다. 이름표와 번호가 다른 조각에
    # 나뉘어 있는 경우가 많다.
    whole = " ".join(pieces)
    joined = (
        blocks
        and len(whole) <= 350
        and PHONE_RE.search(whole)
        and (PHONE_CONTEXT_RE.search(whole) or FAX_CONTEXT_RE.search(whole))
    )
    result = ContactValues()
    for context in [whole] if joined else blocks:
        phones, faxes = _phones_and_faxes(context)
        emails = [value for value in _emails(context) if not PLACEHOLDER_EMAIL_RE.search(value)]
        result.merge(ContactValues(phones, faxes, emails))
    result.phones = [number for number in result.phones if number not in result.faxes]

    lines = [
        normalize_space(part)
        for text in texts
        for line in text.splitlines()
        for part in re.split(r"[│|]", line)
    ]
    groups = list(_place_groups([line for line in lines if line]))
    groups += [
        ("", block)
        for block in blocks
        if len(block) <= 1200 and CONTACT_WORD_RE.search(block) and _addresses(block)
    ]
    for label, text in groups:
        values = _place_contacts(label, text)
        if values is not None:
            result.merge(values)
    return result
