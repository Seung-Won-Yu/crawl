"""대시보드가 읽는 기업 목록·집계·상세 조회.

목록의 필터·정렬·쪽 나누기는 company_facets에서 끝내고, 그 쪽에 보일 기업만 원본
테이블에서 읽는다. 70만 건을 한 번에 내려주면 응답이 수백 MB가 되기 때문이다.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from psycopg2.extras import RealDictCursor

from .classify import (
    UNKNOWN,
    district_of,
    employee_band,
    employee_count_of,
    industry_group,
    normalize_space,
    scale_group,
    split_address,
)

# 빈 문자열로 저장된 값은 화면에서 '미확인'으로 묶는다
DISTRICT = f"COALESCE(NULLIF(f.district, ''), '{UNKNOWN}')"
SCALE = f"COALESCE(NULLIF(f.scale_group, ''), '{UNKNOWN}')"

SORT_ORDERS = {
    "name": "f.sort_name, f.crno",
    "region": "f.region, f.sort_name, f.crno",
    "updated": "f.source_update_at DESC NULLS LAST, f.sort_name, f.crno",
    "sales": "f.sales DESC NULLS LAST, f.sort_name, f.crno",
}

COMPANIES_SQL = """
SELECT c.crno, c.owner, c.industry, c.company_address, c.business_description, c.homepage,
       c.company_type, c.employee_count, c.revenue, c.company_name, c.status, c.update_at,
       f.bas_dt, f.biz_year, f.fncl_dcd, f.fncl_dcd_nm,
       f.enp_sale_amt::text AS sales, f.enp_bzop_pft::text AS operating_profit,
       f.enp_crtm_npf::text AS net_income, f.enp_tast_amt::text AS total_assets,
       f.enp_tdbt_amt::text AS total_debt, f.enp_tcpt_amt::text AS total_equity,
       f.operating_profit_margin::text AS operating_profit_margin,
       f.fncl_debt_rto::text AS debt_ratio,
       p.enp_sale_amt::text AS prev_sales, p.enp_bzop_pft::text AS prev_operating_profit
FROM public.companies AS c
LEFT JOIN public.company_financial_summary_latest AS f ON f.crno = c.crno
LEFT JOIN public.company_financial_summary_yearly AS p
  ON p.crno = f.crno AND p.biz_year = f.biz_year - 1
WHERE c.crno = ANY(%s)
"""
FINANCIAL_AMOUNTS = (
    "sales", "operating_profit", "net_income", "total_assets", "total_debt", "total_equity",
    "operating_profit_margin", "debt_ratio", "prev_sales", "prev_operating_profit",
)

# 연도별 선택 규칙은 load_financial_postgres.py에만 있다. 여기서는 정리된 표를 그대로 읽는다.
FINANCIAL_HISTORY_SQL = """
SELECT biz_year AS year, bas_dt AS base_date, fncl_dcd AS statement_code,
       fncl_dcd_nm AS statement_type,
       enp_sale_amt::float8 AS sales, enp_bzop_pft::float8 AS operating_profit,
       enp_crtm_npf::float8 AS net_income, enp_tast_amt::float8 AS total_assets,
       enp_tdbt_amt::float8 AS total_debt, enp_tcpt_amt::float8 AS total_equity,
       operating_profit_margin::float8 AS operating_profit_margin,
       fncl_debt_rto::float8 AS debt_ratio
FROM public.company_financial_summary_yearly
WHERE crno = %s
ORDER BY biz_year
"""


@dataclass
class CompanyFilter:
    """같은 항목 안의 값들은 OR, 항목끼리는 AND. 빈 항목은 제한하지 않는다."""

    query: str = ""
    region: list[str] = field(default_factory=list)
    district: list[str] = field(default_factory=list)
    industry: list[str] = field(default_factory=list)
    scale: list[str] = field(default_factory=list)
    status: list[str] = field(default_factory=list)
    contact: list[str] = field(default_factory=list)  # has / none (이메일이나 SNS 보유 여부)
    employees: list[str] = field(default_factory=list)

    def where(self) -> tuple[str, list[Any]]:
        clauses: list[str] = []
        values: list[Any] = []
        for expression, selected in (
            ("f.region", self.region),
            (DISTRICT, self.district),
            ("f.industry_group", self.industry),
            (SCALE, self.scale),
            ("f.status", self.status),
            ("f.employee_band", self.employees),
        ):
            if selected:
                clauses.append(f"{expression} = ANY(%s)")
                values.append(selected)

        if self.contact:
            clauses.append("(f.has_email OR f.has_sns) = ANY(%s)")
            values.append([choice == "has" for choice in self.contact if choice in ("has", "none")])

        if text := normalize_space(self.query).lower():
            # %와 _도 글자 그대로 찾는다
            pattern = re.sub(r"([\\%_])", r"\\\1", text)
            options = ["f.search_text LIKE %s"]
            values.append(f"%{pattern}%")
            digits = re.sub(r"\D", "", text)
            if len(digits) >= 4:
                options.append("f.reg_digits LIKE %s")
                values.append(f"%{digits}%")
            clauses.append(f"({' OR '.join(options)})")
        return ("WHERE " + " AND ".join(clauses) if clauses else ""), values


def _iso(value: Any) -> str:
    return value.isoformat() if isinstance(value, datetime) else normalize_space(value)


def _company(row: dict[str, Any], contacts: list[dict[str, str]]) -> dict[str, Any]:
    """DB 행 → 화면이 쓰는 형태."""
    text = {name: normalize_space(value) for name, value in row.items() if name != "update_at"}
    address, industry, overview = (
        text["company_address"], text["industry"], text["business_description"]
    )
    kinds = {item["type"] for item in contacts}
    financials = None
    if text["bas_dt"]:
        financials = {
            "base_date": text["bas_dt"],
            "business_year": row["biz_year"],
            "statement_code": text["fncl_dcd"],
            "statement_type": text["fncl_dcd_nm"],
            **{name: text[name] for name in FINANCIAL_AMOUNTS},
        }
    return {
        "id": text["crno"],
        "status": text["status"].lower() or "unknown",
        "company_name": text["company_name"],
        "owner": text["owner"],
        "registered_address": address,
        "sido": split_address(address)[0],
        "district": district_of(address),
        "industry": industry,
        "industry_group": industry_group(industry, overview),
        "business_overview": overview,
        "homepage": text["homepage"],
        "contacts": contacts,
        "scale": {
            "revenue": text["revenue"],
            "employee_count": text["employee_count"],
            "employee_band": employee_band(employee_count_of(text["employee_count"])),
            "company_type": text["company_type"],
            "group": scale_group(text["company_type"]),
        },
        "financials": financials,
        "update_time": _iso(row["update_at"]),
        "flags": {
            "has_homepage": bool(text["homepage"]),
            "has_phone": "phone_number" in kinds,
            "has_fax": "fax_number" in kinds,
            "has_email": "email" in kinds,
            "has_sns": "sns" in kinds,
        },
    }


def companies(connection: Any, crnos: list[str]) -> list[dict[str, Any]]:
    """crnos 순서대로 기업 정보를 돌려준다. 없는 기업은 빠진다."""
    if not crnos:
        return []
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(COMPANIES_SQL, (crnos,))
        rows = {row["crno"]: dict(row) for row in cursor.fetchall()}
        cursor.execute(
            "SELECT crno, contact_type, contact_value FROM public.contacts "
            "WHERE crno = ANY(%s) ORDER BY crno, contacts_id",
            (crnos,),
        )
        contacts: dict[str, list[dict[str, str]]] = defaultdict(list)
        for item in cursor.fetchall():
            kind = normalize_space(item["contact_type"]).lower()
            value = normalize_space(item["contact_value"])
            if kind and value:
                contacts[item["crno"]].append({"type": kind, "value": value})
    return [_company(rows[crno], contacts[crno]) for crno in crnos if crno in rows]


def company_page(
    connection: Any, wanted: CompanyFilter, *, sort: str, page: int, page_size: int
) -> dict[str, Any]:
    where, values = wanted.where()
    order_by = SORT_ORDERS.get(sort, SORT_ORDERS["name"])
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT count(*) FROM public.company_facets AS f {where}", values)
        total = cursor.fetchone()[0]
        cursor.execute(
            f"SELECT f.crno FROM public.company_facets AS f {where} "
            f"ORDER BY {order_by} LIMIT %s OFFSET %s",
            [*values, page_size, (page - 1) * page_size],
        )
        crnos = [row[0] for row in cursor.fetchall()]
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "companies": companies(connection, crnos),
    }


def every_company(connection: Any, *, batch_size: int = 1000) -> Iterator[dict[str, Any]]:
    """이름순 전체. 정적 화면용 파일을 만들 때만 쓴다."""
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT f.crno FROM public.company_facets AS f ORDER BY {SORT_ORDERS['name']}"
        )
        crnos = [row[0] for row in cursor.fetchall()]
    for start in range(0, len(crnos), batch_size):
        yield from companies(connection, crnos[start : start + batch_size])


def financial_history(connection: Any, crno: str) -> list[dict[str, Any]]:
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(FINANCIAL_HISTORY_SQL, (crno,))
        return [
            {**row, **{name: row[name] or "" for name in ("base_date", "statement_code", "statement_type")}}
            for row in cursor.fetchall()
        ]


def stats(connection: Any) -> dict[str, Any]:
    """대시보드 첫 화면의 집계 전부."""
    counts = {
        "total": "TRUE",
        "has_homepage": "has_homepage",
        "has_phone": "has_phone",
        "has_fax": "has_fax",
        "has_email": "has_email",
        "has_sns": "has_sns",
        "has_email_or_sns": "has_email OR has_sns",
        # 홈 화면의 '연락 가능 기업'은 전화까지 센다
        "contactable": "has_phone OR has_email OR has_sns",
        "with_financials": "has_financials",
        "check_count": "status = 'check'",
    }

    with connection.cursor() as cursor:

        def count_by(expression: str) -> list[dict[str, Any]]:
            cursor.execute(
                f"SELECT {expression}, count(*) FROM public.company_facets AS f "
                "GROUP BY 1 ORDER BY 2 DESC, 1"
            )
            return [{"key": key, "count": count} for key, count in cursor.fetchall()]

        def count_in_region(expression: str) -> dict[str, list[dict[str, Any]]]:
            cursor.execute(
                f"SELECT f.region, {expression}, count(*) FROM public.company_facets AS f "
                "GROUP BY 1, 2 ORDER BY 1, 3 DESC, 2"
            )
            groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for region, key, count in cursor.fetchall():
                groups[region].append({"key": key, "count": count})
            return groups

        columns = ", ".join(f"count(*) FILTER (WHERE {condition})" for condition in counts.values())
        cursor.execute(f"SELECT max(source_update_at), {columns} FROM public.company_facets")
        crawled_at, *numbers = cursor.fetchone()
        totals = dict(zip(counts, numbers, strict=True))
        cursor.execute(
            "SELECT (SELECT max(verified_at)::text FROM public.preprocessed), "
            "(SELECT max(bas_dt) FROM public.company_financial_summary_latest)"
        )
        registry_date, financial_date = cursor.fetchone()
        return {
            "generated_at": _iso(crawled_at),
            # 자료마다 기준 시점이 다르다: 수집 시각 / 기업 목록 정리일 / 가장 최근 재무 기준일
            "data_dates": {
                "crawled": _iso(crawled_at),
                "registry": registry_date or "",
                "financial": financial_date or "",
            },
            "total": totals["total"],
            "region": count_by("f.region"),
            "industry": count_by("f.industry_group"),
            "scale": count_by(SCALE),
            "status": count_by("f.status"),
            "employees": count_by("f.employee_band"),
            "districts": count_in_region(DISTRICT),
            "region_industry": count_in_region("f.industry_group"),
            "flags": {name: count for name, count in totals.items() if name.startswith("has_")},
            "contactable": totals["contactable"],
            "with_financials": totals["with_financials"],
            "check_count": totals["check_count"],
        }
