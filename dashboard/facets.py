"""public.company_facets 동기화.

대시보드가 70만 건을 한 번에 내려받지 않도록, 목록 필터·집계에 필요한 파생값을
미리 계산해 두는 테이블을 채운다. 지역/업종그룹 판정은 새로 만들지 않고
dashboard.build_dashboard_data의 함수를 그대로 재사용한다 (판정 규칙의 유일한 정의처).

  python dashboard_facets.py            # 변경분만 반영
  python dashboard_facets.py --full     # 전체 재계산
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from typing import Any

from psycopg2.extras import RealDictCursor, execute_values

from dashboard.build_dashboard_data import industry_group, normalize_space, split_address

# companies.ts의 subregionsByRegion과 같은 목록.
# 정적 빌드(브라우저)와 API 모드(여기)가 같은 시군구 판정을 하도록 맞춰 둔다.
SUBREGIONS_BY_REGION: dict[str, tuple[str, ...]] = {
    "서울특별시": (
        "강남구", "강동구", "강북구", "강서구", "관악구", "광진구", "구로구", "금천구", "노원구",
        "도봉구", "동대문구", "동작구", "마포구", "서대문구", "서초구", "성동구", "성북구",
        "송파구", "양천구", "영등포구", "용산구", "은평구", "종로구", "중구", "중랑구",
    ),
    "부산광역시": (
        "중구", "서구", "동구", "영도구", "부산진구", "동래구", "남구", "북구", "해운대구",
        "사하구", "금정구", "강서구", "연제구", "수영구", "사상구", "기장군",
    ),
    "대구광역시": ("중구", "동구", "서구", "남구", "북구", "수성구", "달서구", "달성군", "군위군"),
    "인천광역시": (
        "중구", "동구", "미추홀구", "연수구", "남동구", "부평구", "계양구", "서구", "강화군", "옹진군",
    ),
    "광주광역시": ("광산구", "남구", "동구", "북구", "서구"),
    "대전광역시": ("동구", "중구", "서구", "유성구", "대덕구"),
    "울산광역시": ("중구", "남구", "동구", "북구", "울주군"),
    "세종특별자치시": (
        "조치원읍", "연기면", "연동면", "부강면", "금남면", "장군면", "연서면", "전의면", "전동면",
        "소정면", "한솔동", "새롬동", "나성동", "다정동", "도담동", "어진동", "해밀동", "아름동",
        "종촌동", "고운동", "소담동", "반곡동", "보람동", "대평동",
    ),
    "경기도": (
        "수원시", "성남시", "고양시", "용인시", "부천시", "안산시", "안양시", "남양주시", "화성시",
        "평택시", "의정부시", "시흥시", "파주시", "김포시", "광명시", "광주시", "군포시", "이천시",
        "오산시", "하남시", "양주시", "구리시", "안성시", "포천시", "의왕시", "여주시", "동두천시",
        "과천시", "가평군", "양평군", "연천군",
    ),
    "강원특별자치도": (
        "춘천시", "원주시", "강릉시", "동해시", "태백시", "속초시", "삼척시", "홍천군", "횡성군",
        "영월군", "평창군", "정선군", "철원군", "화천군", "양구군", "인제군", "고성군", "양양군",
    ),
    "강원도": (
        "춘천시", "원주시", "강릉시", "동해시", "태백시", "속초시", "삼척시", "홍천군", "횡성군",
        "영월군", "평창군", "정선군", "철원군", "화천군", "양구군", "인제군", "고성군", "양양군",
    ),
    "충청북도": (
        "청주시", "충주시", "제천시", "보은군", "옥천군", "영동군", "증평군", "진천군", "괴산군",
        "음성군", "단양군",
    ),
    "충청남도": (
        "천안시", "공주시", "보령시", "아산시", "서산시", "논산시", "계룡시", "당진시", "금산군",
        "부여군", "서천군", "청양군", "홍성군", "예산군", "태안군",
    ),
    "전북특별자치도": (
        "전주시", "군산시", "익산시", "정읍시", "남원시", "김제시", "완주군", "진안군", "무주군",
        "장수군", "임실군", "순창군", "고창군", "부안군",
    ),
    "전라북도": (
        "전주시", "군산시", "익산시", "정읍시", "남원시", "김제시", "완주군", "진안군", "무주군",
        "장수군", "임실군", "순창군", "고창군", "부안군",
    ),
    "전남광주통합특별시": (),
    "전라남도": (
        "목포시", "여수시", "순천시", "나주시", "광양시", "담양군", "곡성군", "구례군", "고흥군",
        "보성군", "화순군", "장흥군", "강진군", "해남군", "영암군", "무안군", "함평군", "영광군",
        "장성군", "완도군", "진도군", "신안군",
    ),
    "경상북도": (
        "포항시", "경주시", "김천시", "안동시", "구미시", "영주시", "영천시", "상주시", "문경시",
        "경산시", "의성군", "청송군", "영양군", "영덕군", "청도군", "고령군", "성주군", "칠곡군",
        "예천군", "봉화군", "울진군", "울릉군",
    ),
    "경상남도": (
        "창원시", "진주시", "통영시", "사천시", "김해시", "밀양시", "거제시", "양산시", "의령군",
        "함안군", "창녕군", "고성군", "남해군", "하동군", "산청군", "함양군", "거창군", "합천군",
    ),
    "제주특별자치도": ("제주시", "서귀포시"),
    "제주도": ("제주시", "서귀포시"),
}

UNKNOWN = "미확인"
EMPLOYEE_COUNT_RE = re.compile(r"\d[\d,]*")
SPACE_RE = re.compile(r"\s+")

# companies.ts의 employeeBands와 같은 구간
EMPLOYEE_BANDS: tuple[tuple[str, int, float], ...] = (
    ("1-9", 1, 9),
    ("10-49", 10, 49),
    ("50-99", 50, 99),
    ("100-299", 100, 299),
    ("300+", 300, float("inf")),
)


def scale_group(value: Any) -> str:
    """companies.ts의 scaleGroup과 같은 판정."""
    text = normalize_space(value)
    if not text or text == "-" or text == UNKNOWN:
        return ""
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
    match = EMPLOYEE_COUNT_RE.search(normalize_space(value))
    if not match:
        return None
    try:
        return int(match.group(0).replace(",", ""))
    except ValueError:
        return None


def employee_band(count: int | None) -> str:
    if count is None:
        return "unknown"
    for key, low, high in EMPLOYEE_BANDS:
        if low <= count <= high:
            return key
    return "unknown"


def district_of(region: str, sigungu: str, address: str) -> str:
    """companies.ts의 districtValue와 같은 판정 —
    split_address가 준 시군구가 알려진 목록에 있으면 그대로, 아니면 주소 본문에서 찾는다."""
    known = SUBREGIONS_BY_REGION.get(region, ())
    raw = normalize_space(sigungu)
    if raw and raw in known:
        return raw
    text = SPACE_RE.sub(" ", normalize_space(address))
    if not text:
        return ""
    for subregion in known:
        if subregion in text:
            return subregion
    return ""


def facet_row(
    row: dict[str, Any],
    contact_types: set[str],
    has_financials: bool,
    sales: Any = None,
) -> tuple:
    address = normalize_space(row.get("company_address"))
    region, sigungu = split_address(address)
    region = region or UNKNOWN
    industry = normalize_space(row.get("industry"))
    overview = normalize_space(row.get("business_description"))
    company_name = normalize_space(row.get("company_name"))
    owner = normalize_space(row.get("owner"))
    crno = normalize_space(row.get("crno"))
    count = employee_count_of(row.get("employee_count"))
    return (
        crno,
        company_name,
        region,
        district_of(region, sigungu, address),
        industry_group(industry, overview),
        scale_group(row.get("company_type")),
        employee_band(count),
        count,
        (normalize_space(row.get("status")) or "unknown").lower(),
        bool(normalize_space(row.get("homepage"))),
        "phone_number" in contact_types,
        "fax_number" in contact_types,
        "email" in contact_types,
        "sns" in contact_types,
        has_financials,
        f"{company_name} {owner}".strip().lower(),
        re.sub(r"\D", "", crno),
        row.get("update_at"),
        sales,
    )


UPSERT_SQL = """
INSERT INTO public.company_facets (
    crno, sort_name, region, district, industry_group, scale_group,
    employee_band, employee_count, status,
    has_homepage, has_phone, has_fax, has_email, has_sns, has_financials,
    search_text, reg_digits, source_update_at, sales
) VALUES %s
ON CONFLICT (crno) DO UPDATE SET
    sort_name        = EXCLUDED.sort_name,
    region           = EXCLUDED.region,
    district         = EXCLUDED.district,
    industry_group   = EXCLUDED.industry_group,
    scale_group      = EXCLUDED.scale_group,
    employee_band    = EXCLUDED.employee_band,
    employee_count   = EXCLUDED.employee_count,
    status           = EXCLUDED.status,
    has_homepage     = EXCLUDED.has_homepage,
    has_phone        = EXCLUDED.has_phone,
    has_fax          = EXCLUDED.has_fax,
    has_email        = EXCLUDED.has_email,
    has_sns          = EXCLUDED.has_sns,
    has_financials   = EXCLUDED.has_financials,
    search_text      = EXCLUDED.search_text,
    reg_digits       = EXCLUDED.reg_digits,
    source_update_at = EXCLUDED.source_update_at,
    sales            = EXCLUDED.sales
"""

SOURCE_SQL = """
SELECT c.crno, c.company_name, c.owner, c.company_address, c.industry,
       c.business_description, c.homepage, c.company_type, c.employee_count,
       c.status, c.update_at
FROM public.companies AS c
{where}
ORDER BY c.crno
LIMIT %s
"""

# 변경분 판정은 시각 워터마크가 아니라 facets와의 대조로 한다.
#
# update_at은 행을 만들 때 찍히지만 그 행이 다른 트랜잭션에 보이는 건 커밋 시점이다.
# 크롤러는 50개 그룹 단위로 커밋하므로 update_at=14:39:20인 행이 14:39:50에야
# 보이는 일이 흔하다. "max(source_update_at) 이후"로 훑으면 그 사이 워터마크가
# 앞서가 버려 늦게 보인 행은 영영 조회 범위 밖으로 밀려난다(실측 406건 누락).
#
# 아래 조건은 "facets에 없거나, 있어도 원본과 시각이 다른 행"을 그대로 집어내므로
# 어떤 이유로 빠졌든 다음 동기화에서 반드시 회수된다(self-healing).
STALE_WHERE = """
LEFT JOIN public.company_facets AS sf ON sf.crno = c.crno
WHERE sf.crno IS NULL OR sf.source_update_at IS DISTINCT FROM c.update_at
"""

# 전체 재계산은 판정 로직이 바뀌었을 때 쓰므로 조건 없이 전부 훑는다.
# OFFSET은 동시 삽입이 있으면 행을 건너뛰므로 crno 커서(keyset)로 넘긴다.
FULL_WHERE = "WHERE c.crno > %s"


def sync_facets(connection, *, full: bool = False, batch_size: int = 5000, log=print) -> int:
    """companies에서 변경분(또는 전체)을 읽어 company_facets를 갱신한다. 반영 건수를 돌려준다."""
    processed = 0
    started = time.monotonic()
    after_crno = ""
    # 쓰기가 조용히 실패하면 같은 행이 계속 돌아오므로 상한을 둔다.
    max_rounds = 10_000

    for _ in range(max_rounds):
        if full:
            where, params = FULL_WHERE, (after_crno,)
        else:
            where, params = STALE_WHERE, ()
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(SOURCE_SQL.format(where=where), (*params, batch_size))
            rows = [dict(row) for row in cursor.fetchall()]
        if not rows:
            break

        crnos = [normalize_space(row.get("crno")) for row in rows]
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT crno, lower(contact_type) AS contact_type FROM public.contacts WHERE crno = ANY(%s)",
                (crnos,),
            )
            contacts: dict[str, set[str]] = {}
            for crno, contact_type in cursor.fetchall():
                contacts.setdefault(crno, set()).add(contact_type)
            cursor.execute(
                """SELECT crno, max(enp_sale_amt) AS sales
                   FROM public.company_financial_summary_latest
                   WHERE crno = ANY(%s) GROUP BY crno""",
                (crnos,),
            )
            financials = {row[0]: row[1] for row in cursor.fetchall()}

        values = []
        for row in rows:
            crno = normalize_space(row.get("crno"))
            values.append(
                facet_row(
                    row,
                    contacts.get(crno, set()),
                    crno in financials,
                    financials.get(crno),
                )
            )
        with connection.cursor() as cursor:
            execute_values(cursor, UPSERT_SQL, values, page_size=1000)
        connection.commit()

        processed += len(rows)
        after_crno = normalize_space(rows[-1].get("crno"))
        log(f"  facets {processed:,}건 반영 ({time.monotonic() - started:.1f}초)")
        if len(rows) < batch_size:
            break

    if full:
        with connection.cursor() as cursor:
            cursor.execute(
                """DELETE FROM public.company_facets AS f
                   WHERE NOT EXISTS (SELECT 1 FROM public.companies AS c WHERE c.crno = f.crno)"""
            )
            removed = cursor.rowcount
        connection.commit()
        if removed:
            log(f"  companies에서 사라진 {removed:,}건 정리")

    return processed


def main() -> int:
    parser = argparse.ArgumentParser(description="company_facets 동기화")
    parser.add_argument("--full", action="store_true", help="변경분이 아니라 전체를 재계산")
    parser.add_argument("--batch-size", type=int, default=5000)
    args = parser.parse_args()

    import run_pipeline_from_db as pipeline_db

    connection = pipeline_db.connect()
    try:
        started = time.monotonic()
        count = sync_facets(connection, full=args.full, batch_size=args.batch_size)
        print(f"완료: {count:,}건 / {time.monotonic() - started:.1f}초")
    finally:
        connection.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
