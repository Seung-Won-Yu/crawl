"""public.company_facets 동기화.

대시보드가 70만 건을 한 번에 내려받지 않도록, 목록 필터·집계에 필요한 파생값을
미리 계산해 두는 테이블을 채운다. 판정 규칙은 dashboard/classify.py에 있다.

  python -m dashboard.facets            # 변경분만 반영
  python -m dashboard.facets --full     # 전체 재계산 (판정 규칙이 바뀌었을 때)
"""

from __future__ import annotations

import argparse
import re
import time
from typing import Any

from psycopg2.extras import RealDictCursor, execute_values

from common import config
from dashboard.classify import (
    UNKNOWN,
    district_of,
    employee_band,
    employee_count_of,
    industry_group,
    normalize_space,
    scale_group,
    split_address,
)


def facet_row(
    row: dict[str, Any],
    contact_types: set[str],
    has_financials: bool,
    sales: Any = None,
) -> tuple:
    address = normalize_space(row.get("company_address"))
    region = split_address(address)[0] or UNKNOWN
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
        district_of(address),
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


# companies.update_at이 그대로인 채 재무나 연락처만 바뀌면 위의 대조로는 알 수 없다.
# 그 두 가지를 바꾸는 작업(load_financial_postgres.py, cleanup_contacts.py)이 끝에 부른다.

REFRESH_FINANCIALS_SQL = """
UPDATE public.company_facets AS f
SET has_financials = (s.crno IS NOT NULL), sales = s.enp_sale_amt
FROM public.company_facets AS t
LEFT JOIN public.company_financial_summary_latest AS s ON s.crno = t.crno
WHERE t.crno = f.crno
  AND (f.has_financials IS DISTINCT FROM (s.crno IS NOT NULL)
       OR f.sales IS DISTINCT FROM s.enp_sale_amt)
"""

REFRESH_CONTACTS_SQL = """
UPDATE public.company_facets AS f
SET has_phone = c.phone, has_fax = c.fax, has_email = c.email, has_sns = c.sns
FROM (
    SELECT t.crno,
           COALESCE(bool_or(lower(k.contact_type) = 'phone_number'), FALSE) AS phone,
           COALESCE(bool_or(lower(k.contact_type) = 'fax_number'), FALSE) AS fax,
           COALESCE(bool_or(lower(k.contact_type) = 'email'), FALSE) AS email,
           COALESCE(bool_or(lower(k.contact_type) = 'sns'), FALSE) AS sns
    FROM public.company_facets AS t
    LEFT JOIN public.contacts AS k ON k.crno = t.crno
    GROUP BY t.crno
) AS c
WHERE c.crno = f.crno
  AND (f.has_phone, f.has_fax, f.has_email, f.has_sns)
      IS DISTINCT FROM (c.phone, c.fax, c.email, c.sns)
"""


def refresh_columns(query: str) -> int:
    """재무 또는 연락처에서 온 열만 다시 맞춘다. 테이블이 아직 없으면 건너뛴다."""
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT to_regclass('public.company_facets')")
            if cursor.fetchone()[0] is None:
                return 0
            cursor.execute(query)
            changed = cursor.rowcount
        connection.commit()
        return changed
    finally:
        connection.close()


def connect():
    return config.connect("crawler", application_name="ax_dashboard_facets")


def main() -> int:
    parser = argparse.ArgumentParser(description="company_facets 동기화")
    parser.add_argument("--full", action="store_true", help="변경분이 아니라 전체를 재계산")
    parser.add_argument("--batch-size", type=int, default=5000)
    args = parser.parse_args()

    connection = connect()
    try:
        started = time.monotonic()
        count = sync_facets(connection, full=args.full, batch_size=args.batch_size)
        print(f"완료: {count:,}건 / {time.monotonic() - started:.1f}초")
    finally:
        connection.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
