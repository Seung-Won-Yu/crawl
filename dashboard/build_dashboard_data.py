from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


DEFAULT_SOURCE = Path("../data/pipeline_runs/full_run_001/db_payload")
DEFAULT_OUTPUT = Path("data.js")
DEFAULT_MONGO_HOST = "192.168.0.215"
DEFAULT_MONGO_PORT = 27017
DEFAULT_MONGO_DB = "AX_CRAWL"
DEFAULT_MONGO_COLLECTION = "MERGED"
SPACE_RE = re.compile(r"\s+")
REGION_ALIASES = {
    "서울특별시": "서울특별시",
    "서울": "서울특별시",
    "부산광역시": "부산광역시",
    "부산": "부산광역시",
    "대구광역시": "대구광역시",
    "대구": "대구광역시",
    "인천광역시": "인천광역시",
    "인천": "인천광역시",
    "광주광역시": "광주광역시",
    "광주": "광주광역시",
    "대전광역시": "대전광역시",
    "대전": "대전광역시",
    "울산광역시": "울산광역시",
    "울산": "울산광역시",
    "세종특별자치시": "세종특별자치시",
    "세종": "세종특별자치시",
    "경기도": "경기도",
    "경기": "경기도",
    "강원특별자치도": "강원특별자치도",
    "강원도": "강원특별자치도",
    "강원": "강원특별자치도",
    "충청북도": "충청북도",
    "충북": "충청북도",
    "충청남도": "충청남도",
    "충남": "충청남도",
    "전북특별자치도": "전북특별자치도",
    "전라북도": "전북특별자치도",
    "전북": "전북특별자치도",
    "전남광주통합특별시": "전남광주통합특별시",
    "전라남도": "전라남도",
    "전남": "전라남도",
    "경상북도": "경상북도",
    "경북": "경상북도",
    "경상남도": "경상남도",
    "경남": "경상남도",
    "제주특별자치도": "제주특별자치도",
    "제주도": "제주특별자치도",
    "제주": "제주특별자치도",
}
REGION_ITEMS = sorted(REGION_ALIASES.items(), key=lambda item: len(item[0]), reverse=True)
SIGUNGU_RE = re.compile(r"([가-힣]+(?:시|군|구))")
INDUSTRY_GROUP_RULES = [
    ("농림어업", ("농업", "임업", "어업", "축산", "양식", "작물", "수산", "어로", "영농", "농산")),
    ("광업", ("광업", "채굴", "석재", "골재")),
    ("제조업", ("제조", "가공", "생산", "공장", "인쇄", "금형", "기계", "금속", "전자", "전기장비", "자동차", "선박", "식품", "음료", "섬유", "화학", "플라스틱", "콘크리트", "레미콘", "목재", "가구", "의복", "의료용 물질")),
    ("전기/가스/에너지", ("전기, 가스", "전기 가스", "전기업", "발전", "태양", "태양력", "태양광", "에너지", "증기", "공기 조절")),
    ("수도/환경/폐기물", ("수도", "하수", "폐기물", "환경", "재활용", "정화", "폐수", "수처리")),
    ("건설업", ("건설", "공사업", "공사", "토목", "건축", "조경", "전기공사", "통신공사", "설비", "배관", "난방", "창호", "도장", "철근", "콘크리트", "실내장식", "인테리어")),
    ("도소매/유통", ("도매", "소매", "유통", "무역", "상품", "판매", "전자상거래", "쇼핑몰", "중개", "대리점", "슈퍼마켓", "편의점", "소비자용품수리업")),
    ("운수/물류", ("운송", "물류", "화물", "택배", "여객", "창고", "보관", "항공", "해운", "운수")),
    ("숙박/음식점", ("숙박", "호텔", "여관", "음식", "음식점", "식당", "카페", "주점", "외식", "급식")),
    ("정보통신/소프트웨어", ("정보통신", "소프트웨어", "시스템", "컴퓨터", "프로그래밍", "데이터", "포털", "인터넷", "통신판매", "방송", "영상", "콘텐츠")),
    ("금융/보험", ("금융", "보험", "은행", "신용", "투자", "증권", "자산운용")),
    ("부동산", ("부동산", "임대", "개발 및 공급", "분양", "주거용 건물 개발", "비주거용 건물 개발")),
    ("전문/과학/기술", ("전문", "과학", "기술", "엔지니어링", "연구", "개발", "컨설팅", "디자인", "건축설계", "측량", "광고", "마케팅", "법무", "회계", "세무")),
    ("사업시설/지원", ("사업시설", "시설관리", "경비", "청소", "인력공급", "고용알선", "여행사", "지원 서비스", "사무지원", "콜센터")),
    ("공공/행정", ("공공", "행정", "국방", "사회보장", "지자체", "정부")),
    ("교육", ("교육", "학교", "학원", "훈련", "교습")),
    ("보건/사회복지", ("보건", "의료", "병원", "의원", "약국", "복지", "요양", "사회복지")),
    ("예술/스포츠/여가", ("예술", "스포츠", "여가", "오락", "공연", "전시", "박물관", "관광", "레저", "체육")),
    ("협회/수리/개인서비스", ("협회", "단체", "수리", "개인 서비스", "미용", "세탁", "장례", "종교")),
]


def normalize_space(value: Any) -> str:
    return SPACE_RE.sub(" ", str(value or "").replace("\xa0", " ")).strip()


def first_company(payload: dict[str, Any]) -> dict[str, Any]:
    companies = payload.get("COMPANY")
    if isinstance(companies, list) and companies:
        company = companies[0]
        if isinstance(company, dict):
            return company
    return {}


def first_scale(company: dict[str, Any]) -> dict[str, Any]:
    scales = company.get("SCALE")
    if isinstance(scales, list) and scales and isinstance(scales[0], dict):
        return scales[0]
    return {}


def first_people(company: dict[str, Any]) -> dict[str, Any]:
    peoples = company.get("PEOPLES")
    if isinstance(peoples, list) and peoples and isinstance(peoples[0], dict):
        return peoples[0]
    return {}


def contact_rows(company: dict[str, Any]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for person in company.get("PEOPLES") or []:
        if not isinstance(person, dict):
            continue
        name = normalize_space(person.get("name"))
        role = normalize_space(person.get("role"))
        for contact in person.get("contacts") or []:
            if not isinstance(contact, dict):
                continue
            c_type = normalize_space(contact.get("c_type"))
            c_value = normalize_space(contact.get("c_value"))
            if c_type and c_value:
                rows.append(
                    {
                        "name": name,
                        "role": role,
                        "type": c_type,
                        "value": c_value,
                    }
                )
    return rows


def url_map_rows(company: dict[str, Any]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for item in company.get("url_map") or []:
        if not isinstance(item, dict):
            continue
        u_type = normalize_space(item.get("u_type"))
        u_value = normalize_space(item.get("u_value"))
        if u_type and u_value:
            rows.append({"type": u_type, "value": u_value})
    return rows


def evidence_rows(company: dict[str, Any]) -> list[dict[str, str]]:
    meta = company.get("meta") if isinstance(company.get("meta"), dict) else {}
    rows: list[dict[str, str]] = []
    for item in meta.get("field_evidence") or []:
        if not isinstance(item, dict):
            continue
        e_type = normalize_space(item.get("e_type"))
        source = normalize_space(item.get("source"))
        source_url = normalize_space(item.get("source_url"))
        if e_type and (source or source_url):
            rows.append({"field": e_type, "source": source, "source_url": source_url})
    return rows


def split_address(address: str) -> tuple[str, str]:
    address = normalize_space(address)
    if not address:
        return "", ""
    compact_address = re.sub(r"[\s,()]+", "", address)
    for alias, canonical in REGION_ITEMS:
        if address.startswith(alias) or compact_address.startswith(alias):
            remainder = address[len(alias):].strip()
            if not remainder and compact_address.startswith(alias):
                remainder = compact_address[len(alias):]
            tokens = remainder.split()
            sigungu = tokens[0] if tokens else ""
            if not sigungu:
                match = SIGUNGU_RE.search(remainder)
                sigungu = match.group(1) if match else ""
            return canonical, sigungu
    return "미확인", ""


def source_summary(evidence: list[dict[str, str]]) -> list[str]:
    sources = []
    for row in evidence:
        source = row.get("source", "")
        if source and source not in sources:
            sources.append(source)
    return sources


def industry_group(industry: str, business_overview: str = "") -> str:
    text = f"{normalize_space(industry)} {normalize_space(business_overview)}".lower()
    if not text.strip():
        return "미확인"
    for group, keywords in INDUSTRY_GROUP_RULES:
        if any(keyword.lower() in text for keyword in keywords):
            return group
    return "기타"


def flatten_company_data(company: dict[str, Any], row_id: str, file_name: str = "") -> dict[str, Any] | None:
    if not company:
        return None

    scale = first_scale(company)
    people = first_people(company)
    contacts = contact_rows(company)
    urls = url_map_rows(company)
    evidence = evidence_rows(company)
    address = normalize_space(company.get("registered_address"))
    sido, sigungu = split_address(address)
    industry = normalize_space(company.get("industry"))
    business_overview = normalize_space(company.get("business_overview"))
    grouped_industry = industry_group(industry, business_overview)
    homepage = normalize_space(company.get("homepage"))
    update_time = normalize_space((company.get("meta") or {}).get("update_time") if isinstance(company.get("meta"), dict) else "")
    url_values = [row["value"] for row in urls if row.get("value")]
    contact_values = [row["value"] for row in contacts]
    search_text = " ".join(
        value
        for value in [
            normalize_space(company.get("company_name")),
            normalize_space(company.get("business_registration_number")),
            normalize_space(company.get("owner")),
            address,
            industry,
            grouped_industry,
            business_overview,
            normalize_space(scale.get("company_type")),
            normalize_space(scale.get("employee_count")),
            normalize_space(scale.get("revenue")),
            homepage,
            " ".join(contact_values),
        ]
        if value
    ).lower()

    return {
        "id": row_id,
        "file": file_name,
        "status": normalize_space(company.get("status")) or "unknown",
        "company_name": normalize_space(company.get("company_name")),
        "business_registration_number": normalize_space(company.get("business_registration_number")),
        "owner": normalize_space(company.get("owner")),
        "registered_address": address,
        "sido": sido,
        "sigungu": sigungu,
        "industry": industry,
        "industry_group": grouped_industry,
        "business_overview": business_overview,
        "homepage": homepage,
        "representative": {
            "name": normalize_space(people.get("name")),
            "role": normalize_space(people.get("role")),
        },
        "contacts": contacts,
        "scale": {
            "revenue": normalize_space(scale.get("revenue")),
            "employee_count": normalize_space(scale.get("employee_count")),
            "company_type": normalize_space(scale.get("company_type")),
        },
        "url_map": urls,
        "field_evidence": evidence,
        "source_summary": source_summary(evidence),
        "update_time": update_time,
        "flags": {
            "has_homepage": bool(homepage),
            "has_phone": any(row["type"] == "phone_number" for row in contacts),
            "has_fax": any(row["type"] == "fax_number" for row in contacts),
            "has_email": any(row["type"] == "email" for row in contacts),
            "has_sns": any(row["type"] == "sns" for row in contacts),
            "has_url_map": bool(url_values),
        },
        "_search": search_text,
    }


def flatten_company(path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return flatten_company_data(first_company(payload), path.stem, path.name)


def mongo_row_id(company: dict[str, Any]) -> str:
    raw_id = company.get("_id")
    if raw_id:
        return str(raw_id)
    business_number = normalize_space(company.get("business_registration_number"))
    if business_number:
        return business_number
    return normalize_space(company.get("company_name")) or "unknown"


def build_summary(companies: list[dict[str, Any]]) -> dict[str, Any]:
    status_counts = Counter(row["status"] for row in companies)
    region_counts = Counter(row["sido"] or "미확인" for row in companies)
    company_type_counts = Counter(row["scale"]["company_type"] or "미확인" for row in companies)
    industry_counts = Counter(row["industry_group"] or "미확인" for row in companies)
    source_counts = Counter(source for row in companies for source in row["source_summary"] or ["미확인"])

    return {
        "total": len(companies),
        "status_counts": dict(status_counts),
        "region_counts": dict(region_counts.most_common()),
        "company_type_counts": dict(company_type_counts.most_common()),
        "industry_counts": dict(industry_counts.most_common(50)),
        "source_counts": dict(source_counts.most_common()),
        "homepage_count": sum(1 for row in companies if row["flags"]["has_homepage"]),
        "phone_count": sum(1 for row in companies if row["flags"]["has_phone"]),
        "email_count": sum(1 for row in companies if row["flags"]["has_email"]),
        "sns_count": sum(1 for row in companies if row["flags"]["has_sns"]),
    }


def build_dataset(source_dir: Path) -> dict[str, Any]:
    files = sorted(path for path in source_dir.glob("*.json") if not path.name.startswith("_"))
    companies: list[dict[str, Any]] = []
    skipped = 0
    for path in files:
        row = flatten_company(path)
        if row:
            companies.append(row)
        else:
            skipped += 1

    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source_dir": str(source_dir),
        "total_files": len(files),
        "skipped_files": skipped,
        "companies": companies,
        "summary": build_summary(companies),
    }


def build_mongo_dataset(host: str, port: int, db: str, collection: str, batch_size: int) -> dict[str, Any]:
    from mongo_wire import find_all

    docs = find_all(host, port, db, collection, batch_size=batch_size)
    companies: list[dict[str, Any]] = []
    skipped = 0
    for doc in docs:
        row = flatten_company_data(doc, mongo_row_id(doc))
        if row:
            companies.append(row)
        else:
            skipped += 1

    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source_dir": f"mongodb://{host}:{port}/{db}.{collection}",
        "total_files": len(docs),
        "skipped_files": skipped,
        "companies": companies,
        "summary": build_summary(companies),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build static dashboard data from JSON files or MongoDB.")
    parser.add_argument("--source", default=str(DEFAULT_SOURCE))
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--mongo-host", default=DEFAULT_MONGO_HOST)
    parser.add_argument("--mongo-port", type=int, default=DEFAULT_MONGO_PORT)
    parser.add_argument("--mongo-db", default=DEFAULT_MONGO_DB)
    parser.add_argument("--mongo-collection", default=DEFAULT_MONGO_COLLECTION)
    parser.add_argument("--mongo-batch-size", type=int, default=1000)
    args = parser.parse_args()

    output_path = Path(args.output)
    if args.source.lower() == "mongo":
        dataset = build_mongo_dataset(
            args.mongo_host,
            args.mongo_port,
            args.mongo_db,
            args.mongo_collection,
            args.mongo_batch_size,
        )
    else:
        source_dir = Path(args.source)
        if not source_dir.exists():
            raise SystemExit(f"source folder not found: {source_dir}")
        dataset = build_dataset(source_dir)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        "window.COMPANY_DASHBOARD_DATA = "
        + json.dumps(dataset, ensure_ascii=False, separators=(",", ":"))
        + ";\n",
        encoding="utf-8",
    )
    print(f"companies: {dataset['summary']['total']}")
    print(f"skipped: {dataset['skipped_files']}")
    print(f"output: {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
