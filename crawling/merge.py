"""출처별로 읽은 정보를 저장할 행(companies 1개, contacts 여러 개)으로 합친다.

- 회사 정보: 사람인 → 비즈노 → 금융위 원천값(preprocessed) 순으로 빈칸을 채운다.
- 연락처: 종류마다 홈페이지 → 사람인 → 비즈노 중 쓸 수 있는 값이 있는 첫 출처를 쓰고,
  원천 전화·팩스를 더한다.
- 상태: success(저장할 이메일이나 SNS가 있음) / check(홈페이지만 있음) / failed(둘 다 없음)
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from payload import contact_quality

from .contacts import find_contacts
from .homepage import HomepageResult, normalize_homepage
from .saramin import SourceInfo

KST = timezone(timedelta(hours=9))

# 저장할 열 → 출처 화면의 항목 이름 (앞에 적은 이름부터 찾는다)
COMPANY_LABELS: dict[str, dict[str, tuple[str, ...]]] = {
    "owner": {"saramin": ("대표자명", "대표자"), "bizno": ("대표자명",)},
    "industry": {"saramin": ("업종",), "bizno": ("종목", "업태")},
    "company_address": {"saramin": ("기업주소", "주소"), "bizno": ("회사주소",)},
    "business_description": {"saramin": ("사업내용",), "bizno": ("주요제품",)},
    "company_type": {"saramin": ("기업형태",), "bizno": ("기업규모",)},
    "employee_count": {"saramin": ("사원수",), "bizno": ("종업원수",)},
    "revenue": {"saramin": ("매출액",), "bizno": ("매출액",)},
}
CONTACT_LABELS: dict[str, tuple[str, ...]] = {
    "phone_number": ("전화번호", "연락처"),
    "fax_number": ("팩스번호", "팩스", "FAX"),
    "email": ("이메일", "회사이메일", "E-mail"),
    "sns": ("SNS", "소셜", "소셜링크"),
}
NO_VALUE = {"-", "--", "―", "n/a", "없음", "해당없음", "null", "none"}


@dataclass
class Sources:
    """기업 하나에 대해 모은 것 전부. 없는 출처는 빈 값이다."""

    saramin: SourceInfo = field(default_factory=SourceInfo)
    bizno: SourceInfo = field(default_factory=SourceInfo)
    homepage: HomepageResult = field(default_factory=HomepageResult)


def _space(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").replace("\xa0", " ")).strip()


def _values(fields: Mapping[str, Any], labels: tuple[str, ...]) -> list[str]:
    """항목 이름의 띄어쓰기·기호·대소문자 차이를 무시하고 값을 찾는다."""

    def key(label: str) -> str:
        return re.sub(r"[\s:：_/\\\-()]+", "", label.lower())

    by_key = {key(label): value for label, value in fields.items()}
    for label in labels:
        value = by_key.get(key(label))
        items = value if isinstance(value, list) else [value]
        texts = [text for item in items for text in _space(item).split(" / ")]
        texts = [text for text in texts if text and text.lower() not in NO_VALUE]
        if texts:
            return list(dict.fromkeys(texts))
    return []


def _company_value(column: str, sources: Sources) -> str | None:
    for name, labels in COMPANY_LABELS.get(column, {}).items():
        value = " / ".join(_values(getattr(sources, name).fields, labels))
        if column == "company_address":
            # 비즈노는 폐업자의 주소 일부를 *로 가리고 안내문을 붙인다
            value = re.sub(r"\s*[（(]?\s*폐업자는[^)）]*[)）]?\s*$", "", value)
            value = "" if "*" in value else value
        if value:
            return value
    return None


def _raw_employee_count(value: Any) -> str | None:
    match = re.search(r"\d[\d,]*", str(value or ""))
    count = int(match.group(0).replace(",", "")) if match else 0
    return f"{count}명" if count > 0 else None


def build_contact_rows(row: Mapping[str, Any], sources: Sources) -> list[dict[str, str]]:
    found = find_contacts(sources.homepage.texts)
    from_homepage = {
        "phone_number": found.phones,
        "fax_number": found.faxes,
        "email": found.emails,
        "sns": sources.homepage.sns,
    }
    raw = {"phone_number": row["phone_number"], "fax_number": row["fax_number"]}

    def usable(contact_type: str, values: list[Any]) -> list[str]:
        cleaned = (contact_quality.clean_contact_value(contact_type, value) for value in values)
        return [value for value in cleaned if value]

    contacts: dict[tuple[str, str], str] = {}
    for contact_type, labels in CONTACT_LABELS.items():
        values = (
            usable(contact_type, from_homepage[contact_type])
            or usable(contact_type, _values(sources.saramin.fields, labels))
            or usable(contact_type, _values(sources.bizno.fields, labels))
        ) + usable(contact_type, [raw.get(contact_type)])
        for value in values:
            contacts.setdefault((contact_type, value.casefold()), value)
    return [
        {"crno": row["crno"], "contact_type": contact_type, "contact_value": value}
        for (contact_type, _), value in contacts.items()
    ]


def build_company_row(
    row: Mapping[str, Any], sources: Sources, contacts: list[dict[str, str]]
) -> dict[str, Any]:
    raw = {
        "owner": row["representative"],
        "industry": row["source_industry"],
        "company_address": row["registered_address"],
        "business_description": row["source_business_overview"],
        "homepage": normalize_homepage(row["homepage"]),
        "company_type": "중소기업" if row["source_small_company_yn"].upper() == "Y" else None,
        "employee_count": _raw_employee_count(row["source_employee_count"]),
        "revenue": None,
    }
    company: dict[str, Any] = {"crno": row["crno"]}
    company |= {column: _company_value(column, sources) or raw[column] or None for column in raw}
    company["homepage"] = sources.homepage.homepage or company["homepage"]
    company["company_name"] = row["company_name"]
    if any(item["contact_type"] in ("email", "sns") for item in contacts):
        company["status"] = "success"
    else:
        company["status"] = "check" if company["homepage"] else "failed"
    company["update_at"] = datetime.now(KST).isoformat(timespec="seconds")
    return company
