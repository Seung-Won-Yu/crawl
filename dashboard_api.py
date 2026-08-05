#!/usr/bin/env python3
"""Serve the Pyxis dashboard from PostgreSQL COMPANIES and CONTACTS."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

import psycopg2
import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg2.extras import RealDictCursor
from pydantic import BaseModel

from dashboard.build_dashboard_data import industry_group, normalize_space, split_address
from dashboard.facets import sync_facets


PROJECT_ROOT = Path(__file__).resolve().parent
# .env를 임포트 시점에 읽어 둔다 (DB 연결 전에도 설정 플래그가 반영되도록)
load_dotenv(PROJECT_ROOT / ".env")
DASHBOARD_DIST_DIR = PROJECT_ROOT / "dashboard_src" / "dist"
CACHE_SECONDS = int(os.getenv("DASHBOARD_CACHE_SECONDS", "30"))
HISTORY_CACHE_MAX = int(os.getenv("DASHBOARD_HISTORY_CACHE_MAX", "4096"))

app = FastAPI(title="Pyxis Company Dashboard API", version="1.0.0")
app.add_middleware(GZipMiddleware, minimum_size=1_000)
app.mount(
    "/assets",
    StaticFiles(directory=DASHBOARD_DIST_DIR / "assets", check_dir=False),
    name="assets",
)
# 히어로 배경 영상 — public/hero가 빌드 시 dist/hero로 복사된다.
# Range 요청을 지원해야 브라우저가 영상을 스트리밍할 수 있어 StaticFiles로 붙인다.
app.mount(
    "/hero",
    StaticFiles(directory=DASHBOARD_DIST_DIR / "hero", check_dir=False),
    name="hero",
)

_cache_lock = threading.Lock()
_cache_value: dict[str, Any] | None = None
_cache_expires_at = 0.0


def connect() -> psycopg2.extensions.connection:
    load_dotenv(PROJECT_ROOT / ".env")
    password = os.getenv("POSTGRES_PASSWORD")
    if not password:
        raise RuntimeError("POSTGRES_PASSWORD is missing from .env")
    connection = psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "127.0.0.1"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "ax_consult"),
        user=os.getenv("POSTGRES_USER", "db_crawler"),
        password=password,
        connect_timeout=10,
        sslmode=os.getenv("POSTGRES_SSLMODE", "disable"),
        application_name="ax_dashboard_api",
    )
    connection.set_session(readonly=True, autocommit=True)
    return connection


def iso_datetime(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    return normalize_space(value)


def connect_writable() -> psycopg2.extensions.connection:
    """company_facets 갱신용 — connect()는 읽기 전용이라 쓰기에 쓸 수 없다."""
    load_dotenv(PROJECT_ROOT / ".env")
    password = os.getenv("POSTGRES_PASSWORD")
    if not password:
        raise RuntimeError("POSTGRES_PASSWORD is missing from .env")
    return psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "127.0.0.1"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "ax_consult"),
        user=os.getenv("POSTGRES_USER", "db_crawler"),
        password=password,
        connect_timeout=10,
        sslmode=os.getenv("POSTGRES_SSLMODE", "disable"),
        application_name="ax_dashboard_facets",
    )


COMPANY_SELECT_SQL = """
                SELECT c.crno, c.owner, c.industry, c.company_address,
                       c.business_description, c.homepage, c.company_type,
                       c.employee_count, c.revenue, c.company_name, c.status, c.update_at,
                       f.bas_dt,
                       f.biz_year,
                       f.fncl_dcd,
                       f.fncl_dcd_nm,
                       f.enp_sale_amt::text AS financial_sales,
                       f.enp_bzop_pft::text AS operating_profit,
                       f.enp_crtm_npf::text AS net_income,
                       f.enp_tast_amt::text AS total_assets,
                       f.enp_tdbt_amt::text AS total_debt,
                       f.enp_tcpt_amt::text AS total_equity,
                       f.operating_profit_margin::text AS operating_profit_margin,
                       f.fncl_debt_rto::text AS debt_ratio,
                       p.enp_sale_amt::text AS prev_sales,
                       p.enp_bzop_pft::text AS prev_operating_profit
                FROM public.companies AS c
                LEFT JOIN public.company_financial_summary_latest AS f
                  ON f.crno = c.crno
                LEFT JOIN public.company_financial_summary_yearly AS p
                  ON p.crno = f.crno AND p.biz_year = f.biz_year - 1
"""


def load_dashboard_data() -> dict[str, Any]:
    connection = connect()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """
                SELECT c.crno, c.owner, c.industry, c.company_address,
                       c.business_description, c.homepage, c.company_type,
                       c.employee_count, c.revenue, c.company_name, c.status, c.update_at,
                       f.bas_dt,
                       f.biz_year,
                       f.fncl_dcd,
                       f.fncl_dcd_nm,
                       f.enp_sale_amt::text AS financial_sales,
                       f.enp_bzop_pft::text AS operating_profit,
                       f.enp_crtm_npf::text AS net_income,
                       f.enp_tast_amt::text AS total_assets,
                       f.enp_tdbt_amt::text AS total_debt,
                       f.enp_tcpt_amt::text AS total_equity,
                       f.operating_profit_margin::text AS operating_profit_margin,
                       f.fncl_debt_rto::text AS debt_ratio,
                       p.enp_sale_amt::text AS prev_sales,
                       p.enp_bzop_pft::text AS prev_operating_profit
                FROM public.companies AS c
                LEFT JOIN public.company_financial_summary_latest AS f
                  ON f.crno = c.crno
                LEFT JOIN public.company_financial_summary_yearly AS p
                  ON p.crno = f.crno AND p.biz_year = f.biz_year - 1
                ORDER BY c.company_name NULLS LAST, c.crno
                """
            )
            company_rows = [dict(row) for row in cursor.fetchall()]
            cursor.execute(
                """
                SELECT crno, contact_type, contact_value
                FROM public.contacts
                ORDER BY crno, contacts_id
                """
            )
            contact_rows = [dict(row) for row in cursor.fetchall()]
    finally:
        connection.close()

    companies, generated_at = build_companies(company_rows, contact_rows)
    return {
        "generated_at": generated_at,
        "source": (
            "postgresql:public.companies+public.contacts+"
            "public.company_financial_summary_latest"
        ),
        "companies": companies,
    }


def build_companies(
    company_rows: list[dict[str, Any]], contact_rows: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], str]:
    """DB 행 → 프런트가 쓰는 Company 형태. 전체/페이지 조회가 같은 변환을 쓰도록 분리."""
    contacts_by_crno: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in contact_rows:
        crno = normalize_space(row.get("crno"))
        contact_type = normalize_space(row.get("contact_type")).lower()
        contact_value = normalize_space(row.get("contact_value"))
        if crno and contact_type and contact_value:
            contacts_by_crno[crno].append(
                {"name": "", "role": "", "type": contact_type, "value": contact_value}
            )

    companies: list[dict[str, Any]] = []
    generated_at = ""
    for row in company_rows:
        crno = normalize_space(row.get("crno"))
        address = normalize_space(row.get("company_address"))
        industry = normalize_space(row.get("industry"))
        overview = normalize_space(row.get("business_description"))
        homepage = normalize_space(row.get("homepage"))
        owner = normalize_space(row.get("owner"))
        contacts = contacts_by_crno.get(crno, [])
        update_time = iso_datetime(row.get("update_at"))
        if update_time > generated_at:
            generated_at = update_time
        sido, sigungu = split_address(address)
        contact_types = {item["type"] for item in contacts}
        companies.append(
            {
                "id": crno,
                "status": normalize_space(row.get("status")).lower() or "unknown",
                "company_name": normalize_space(row.get("company_name")),
                "business_registration_number": crno,
                "owner": owner,
                "registered_address": address,
                "sido": sido,
                "sigungu": sigungu,
                "industry": industry,
                "industry_group": industry_group(industry, overview),
                "business_overview": overview,
                "homepage": homepage,
                "representative": {"name": owner, "role": "대표자"},
                "contacts": contacts,
                "scale": {
                    "revenue": normalize_space(row.get("revenue")),
                    "employee_count": normalize_space(row.get("employee_count")),
                    "company_type": normalize_space(row.get("company_type")),
                },
                "financials": (
                    {
                        "base_date": normalize_space(row.get("bas_dt")),
                        "business_year": row.get("biz_year"),
                        "statement_code": normalize_space(row.get("fncl_dcd")),
                        "statement_type": normalize_space(row.get("fncl_dcd_nm")),
                        "sales": normalize_space(row.get("financial_sales")),
                        "operating_profit": normalize_space(row.get("operating_profit")),
                        "net_income": normalize_space(row.get("net_income")),
                        "total_assets": normalize_space(row.get("total_assets")),
                        "total_debt": normalize_space(row.get("total_debt")),
                        "total_equity": normalize_space(row.get("total_equity")),
                        "operating_profit_margin": normalize_space(
                            row.get("operating_profit_margin")
                        ),
                        "debt_ratio": normalize_space(row.get("debt_ratio")),
                        "prev_sales": normalize_space(row.get("prev_sales")),
                        "prev_operating_profit": normalize_space(
                            row.get("prev_operating_profit")
                        ),
                    }
                    if row.get("bas_dt")
                    else None
                ),
                "url_map": [],
                "field_evidence": [],
                "source_summary": [],
                "update_time": update_time,
                "flags": {
                    "has_homepage": bool(homepage),
                    "has_phone": "phone_number" in contact_types,
                    "has_fax": "fax_number" in contact_types,
                    "has_email": "email" in contact_types,
                    "has_sns": "sns" in contact_types,
                },
            }
        )

    return companies, generated_at


def cached_dashboard_data() -> dict[str, Any]:
    global _cache_value, _cache_expires_at
    now = time.monotonic()
    with _cache_lock:
        if _cache_value is not None and now < _cache_expires_at:
            return _cache_value
        _cache_value = load_dashboard_data()
        _cache_expires_at = now + CACHE_SECONDS
        return _cache_value


def to_number(value: Any) -> float | None:
    text = normalize_space(value)
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


# 연도별 재무 이력 — 정제 테이블을 그대로 읽는다.
# (연도별 선택 규칙은 load_financial_postgres.py의 yearly 재생성 단계가 유일한 정의처)
FINANCIAL_HISTORY_SQL = """
SELECT biz_year, bas_dt, fncl_dcd, fncl_dcd_nm,
       enp_sale_amt::text          AS enp_sale_amt,
       enp_bzop_pft::text          AS enp_bzop_pft,
       enp_crtm_npf::text          AS enp_crtm_npf,
       enp_tast_amt::text          AS enp_tast_amt,
       enp_tdbt_amt::text          AS enp_tdbt_amt,
       enp_tcpt_amt::text          AS enp_tcpt_amt,
       operating_profit_margin::text AS operating_profit_margin,
       fncl_debt_rto::text         AS fncl_debt_rto
FROM public.company_financial_summary_yearly
WHERE crno = %s
ORDER BY biz_year
"""

_history_lock = threading.Lock()
_history_cache: "dict[str, tuple[float, list[dict[str, Any]]]]" = {}
HISTORY_CACHE_TTL = float(os.getenv("DASHBOARD_HISTORY_CACHE_TTL", "300"))


def load_financial_history(crno: str) -> list[dict[str, Any]]:
    connection = connect()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(FINANCIAL_HISTORY_SQL, (crno,))
            rows = [dict(row) for row in cursor.fetchall()]
    finally:
        connection.close()

    return [
        {
            "year": row["biz_year"],
            "base_date": normalize_space(row.get("bas_dt")),
            "statement_code": normalize_space(row.get("fncl_dcd")),
            "statement_type": normalize_space(row.get("fncl_dcd_nm")),
            "sales": to_number(row.get("enp_sale_amt")),
            "operating_profit": to_number(row.get("enp_bzop_pft")),
            "net_income": to_number(row.get("enp_crtm_npf")),
            "total_assets": to_number(row.get("enp_tast_amt")),
            "total_debt": to_number(row.get("enp_tdbt_amt")),
            "total_equity": to_number(row.get("enp_tcpt_amt")),
            "operating_profit_margin": to_number(row.get("operating_profit_margin")),
            "debt_ratio": to_number(row.get("fncl_debt_rto")),
        }
        for row in rows
    ]


def cached_financial_history(crno: str) -> list[dict[str, Any]]:
    now = time.monotonic()
    with _history_lock:
        hit = _history_cache.get(crno)
        if hit is not None and now < hit[0]:
            return hit[1]
    entries = load_financial_history(crno)
    with _history_lock:
        if len(_history_cache) >= HISTORY_CACHE_MAX:
            _history_cache.clear()
        _history_cache[crno] = (now + HISTORY_CACHE_TTL, entries)
    return entries


# 전체를 한 번에 내려주던 예전 경로. 화면은 더 이상 쓰지 않고(집계는 /api/stats,
# 목록은 /api/companies), 정적 빌드는 export_dashboard_static.py가 함수를 직접 호출한다.
# 기업 수가 늘면 응답이 수백 MB가 되므로 그 전에 막는다.
FULL_DUMP_MAX_ROWS = int(os.getenv("DASHBOARD_FULL_DUMP_MAX_ROWS", "50000"))


@app.get("/api/dashboard-data")
def dashboard_data() -> JSONResponse:
    try:
        connection = connect()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM public.companies")
                total = cursor.fetchone()[0]
        finally:
            connection.close()
        if total > FULL_DUMP_MAX_ROWS:
            raise HTTPException(
                status_code=413,
                detail=(
                    f"companies={total} exceeds {FULL_DUMP_MAX_ROWS}. "
                    "Use /api/stats and /api/companies instead."
                ),
            )
        return JSONResponse(cached_dashboard_data())
    except (psycopg2.Error, RuntimeError) as exc:
        raise HTTPException(status_code=503, detail="Database is unavailable") from exc


# ── 목록/집계 (company_facets 기반) ──
#
# 전체를 한 번에 내려주면 70만 건에서 응답이 수백 MB가 된다. 필터·정렬·페이지네이션을
# facets 테이블에서 끝내고, 그 페이지에 해당하는 행만 companies와 조인한다.

UNKNOWN_LABEL = "미확인"
FACET_SYNC_SECONDS = float(os.getenv("DASHBOARD_FACET_SYNC_SECONDS", "30"))
MAX_PAGE_SIZE = 200

_facet_lock = threading.Lock()
_facet_synced_at = 0.0
_stats_lock = threading.Lock()
_stats_value: dict[str, Any] | None = None
_stats_expires_at = 0.0

# 필터 값이 '미확인'으로 접히는 컬럼은 빈 문자열을 같은 라벨로 바꿔서 비교한다.
DISTRICT_EXPR = f"COALESCE(NULLIF(f.district, ''), '{UNKNOWN_LABEL}')"
SCALE_EXPR = f"COALESCE(NULLIF(f.scale_group, ''), '{UNKNOWN_LABEL}')"


def _run_facet_sync() -> None:
    try:
        connection = connect_writable()
        try:
            sync_facets(connection, log=lambda *_: None)
        finally:
            connection.close()
    except (psycopg2.Error, RuntimeError) as exc:
        # 동기화가 실패해도 조회 자체는 이전 facets로 계속 되게 둔다.
        # 판정이 "facets와 원본의 대조"라서 다음 회차에 밀린 분까지 함께 회수된다.
        print(f"[facets] sync failed: {exc}", file=sys.stderr)


def ensure_facets_fresh() -> None:
    """companies에 새로 적재된 분을 facets에 반영한다. 수집 중에도 목록이 따라오도록.

    조회 요청을 붙잡지 않도록 백그라운드 스레드에서 돌린다. 70만 건 규모에서
    대조 스캔이 1초 가까이 걸리는데, 그걸 30초마다 한 명이 뒤집어쓰면 안 된다.
    """
    global _facet_synced_at
    now = time.monotonic()
    with _facet_lock:
        if now < _facet_synced_at + FACET_SYNC_SECONDS:
            return
        _facet_synced_at = now
    threading.Thread(target=_run_facet_sync, name="facet-sync", daemon=True).start()


def facet_filters(
    query: str,
    region: list[str],
    district: list[str],
    industry: list[str],
    scale: list[str],
    status: list[str],
    contact: list[str],
    employees: list[str],
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    values: list[Any] = []

    def add_any(expression: str, selected: list[str]) -> None:
        if selected:
            clauses.append(f"{expression} = ANY(%s)")
            values.append(list(selected))

    add_any("f.region", region)
    add_any(DISTRICT_EXPR, district)
    add_any("f.industry_group", industry)
    add_any(SCALE_EXPR, scale)
    add_any("f.status", status)
    add_any("f.employee_band", employees)

    if contact:
        # 프런트의 contact 필터는 이메일 또는 SNS 보유 여부다.
        options = []
        if "has" in contact:
            options.append("(f.has_email OR f.has_sns)")
        if "none" in contact:
            options.append("NOT (f.has_email OR f.has_sns)")
        if options:
            clauses.append("(" + " OR ".join(options) + ")")

    text = normalize_space(query).lower()
    if text:
        options = ["f.search_text LIKE %s"]
        values.append(f"%{text}%")
        digits = re.sub(r"\D", "", text)
        if len(digits) >= 4:
            options.append("f.reg_digits LIKE %s")
            values.append(f"%{digits}%")
        clauses.append("(" + " OR ".join(options) + ")")

    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, values


def fetch_companies_by_crno(connection, crnos: list[str]) -> list[dict[str, Any]]:
    """정렬 순서를 유지한 채 해당 crno들의 전체 정보를 가져온다."""
    if not crnos:
        return []
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(COMPANY_SELECT_SQL + " WHERE c.crno = ANY(%s)", (crnos,))
        company_rows = [dict(row) for row in cursor.fetchall()]
        cursor.execute(
            """
            SELECT crno, contact_type, contact_value
            FROM public.contacts
            WHERE crno = ANY(%s)
            ORDER BY crno, contacts_id
            """,
            (crnos,),
        )
        contact_rows = [dict(row) for row in cursor.fetchall()]

    companies, _ = build_companies(company_rows, contact_rows)
    order = {crno: index for index, crno in enumerate(crnos)}
    companies.sort(key=lambda row: order.get(row.get("id", ""), len(order)))
    return companies


# 목록 정렬 — 값은 CompanyList의 sort 셀렉트와 같다.
SORT_ORDERS = {
    "name": "f.sort_name, f.crno",
    "region": "f.region, f.sort_name, f.crno",
    "updated": "f.source_update_at DESC NULLS LAST, f.sort_name, f.crno",
    "sales": "f.sales DESC NULLS LAST, f.sort_name, f.crno",
}


def load_company_page(
    where: str, values: list[Any], page: int, page_size: int, sort: str = "name"
) -> dict[str, Any]:
    ensure_facets_fresh()
    order_by = SORT_ORDERS.get(sort, SORT_ORDERS["name"])
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(f"SELECT count(*) FROM public.company_facets AS f {where}", values)
            total = cursor.fetchone()[0]
            cursor.execute(
                f"""SELECT f.crno FROM public.company_facets AS f {where}
                    ORDER BY {order_by}
                    LIMIT %s OFFSET %s""",
                [*values, page_size, (page - 1) * page_size],
            )
            crnos = [row[0] for row in cursor.fetchall()]
        companies = fetch_companies_by_crno(connection, crnos)
    finally:
        connection.close()

    return {"total": total, "page": page, "page_size": page_size, "companies": companies}


AGG_COLUMNS = {
    "region": "f.region",
    "industry": "f.industry_group",
    "scale": SCALE_EXPR,
    "status": "f.status",
    "employees": "f.employee_band",
}


def load_stats() -> dict[str, Any]:
    ensure_facets_fresh()
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*), max(source_update_at) FROM public.company_facets")
            total, generated_at = cursor.fetchone()

            aggregates: dict[str, list[dict[str, Any]]] = {}
            for name, expression in AGG_COLUMNS.items():
                cursor.execute(
                    f"""SELECT {expression} AS key, count(*) AS count
                        FROM public.company_facets AS f
                        GROUP BY 1 ORDER BY count DESC, 1"""
                )
                aggregates[name] = [{"key": key, "count": count} for key, count in cursor.fetchall()]

            cursor.execute(
                f"""SELECT f.region, {DISTRICT_EXPR} AS district, count(*)
                    FROM public.company_facets AS f
                    GROUP BY 1, 2 ORDER BY 1, 3 DESC, 2"""
            )
            districts: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for region, district, count in cursor.fetchall():
                districts[region].append({"key": district, "count": count})

            # 지도 호버 카드용 — 지역별 업종 분포 (districts와 같은 구조)
            cursor.execute(
                """SELECT f.region, f.industry_group, count(*)
                    FROM public.company_facets AS f
                    GROUP BY 1, 2 ORDER BY 1, 3 DESC, 2"""
            )
            region_industry: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for region, industry, count in cursor.fetchall():
                region_industry[region].append({"key": industry, "count": count})

            cursor.execute(
                """SELECT
                       count(*) FILTER (WHERE has_homepage),
                       count(*) FILTER (WHERE has_phone),
                       count(*) FILTER (WHERE has_fax),
                       count(*) FILTER (WHERE has_email),
                       count(*) FILTER (WHERE has_sns),
                       count(*) FILTER (WHERE has_email OR has_sns),
                       count(*) FILTER (WHERE has_phone OR has_email OR has_sns),
                       count(*) FILTER (WHERE has_financials),
                       count(*) FILTER (WHERE status = 'check')
                   FROM public.company_facets"""
            )
            (
                homepage, phone, fax, email, sns, email_or_sns, contactable, financials,
                check_count,
            ) = cursor.fetchone()
    finally:
        connection.close()

    return {
        "generated_at": iso_datetime(generated_at),
        "total": total,
        "region": aggregates["region"],
        "industry": aggregates["industry"],
        "scale": aggregates["scale"],
        "status": aggregates["status"],
        "employees": aggregates["employees"],
        "districts": districts,
        "region_industry": region_industry,
        "flags": {
            "has_homepage": homepage,
            "has_phone": phone,
            "has_fax": fax,
            "has_email": email,
            "has_sns": sns,
            "has_email_or_sns": email_or_sns,
        },
        # 홈 화면의 '연락 가능 기업' — 전화까지 포함한다 (has_email_or_sns와 기준이 다름)
        "contactable": contactable,
        "with_financials": financials,
        "check_count": check_count,
    }


def cached_stats() -> dict[str, Any]:
    global _stats_value, _stats_expires_at
    now = time.monotonic()
    with _stats_lock:
        if _stats_value is not None and now < _stats_expires_at:
            return _stats_value
        _stats_value = load_stats()
        _stats_expires_at = now + CACHE_SECONDS
        return _stats_value


@app.get("/api/stats")
def stats() -> JSONResponse:
    try:
        return JSONResponse(cached_stats())
    except (psycopg2.Error, RuntimeError) as exc:
        raise HTTPException(status_code=503, detail="Database is unavailable") from exc


@app.get("/api/companies")
def companies_page(
    query: str = Query(default=""),
    region: list[str] = Query(default=[]),
    district: list[str] = Query(default=[]),
    industry: list[str] = Query(default=[]),
    scale: list[str] = Query(default=[]),
    status: list[str] = Query(default=[]),
    contact: list[str] = Query(default=[]),
    employees: list[str] = Query(default=[]),
    sort: str = Query(default="name"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=MAX_PAGE_SIZE),
) -> JSONResponse:
    where, values = facet_filters(
        query, region, district, industry, scale, status, contact, employees
    )
    try:
        return JSONResponse(load_company_page(where, values, page, page_size, sort))
    except (psycopg2.Error, RuntimeError) as exc:
        raise HTTPException(status_code=503, detail="Database is unavailable") from exc


@app.get("/api/companies/{crno}")
def company_detail(crno: str) -> JSONResponse:
    cleaned = normalize_space(crno)
    if not cleaned:
        raise HTTPException(status_code=400, detail="crno is required")
    connection = connect()
    try:
        companies = fetch_companies_by_crno(connection, [cleaned])
    except (psycopg2.Error, RuntimeError) as exc:
        raise HTTPException(status_code=503, detail="Database is unavailable") from exc
    finally:
        connection.close()
    if not companies:
        raise HTTPException(status_code=404, detail="company not found")
    return JSONResponse(companies[0])


# ── 데이터 수집 파이프라인 실행/상태 (run_pipeline_from_db.py 연동) ──

PIPELINE_RUN_ROOT = PROJECT_ROOT / "data" / "pipeline_web_runs"
PIPELINE_CURRENT = PIPELINE_RUN_ROOT / "current.json"
PIPELINE_TERMINAL_PHASES = {"done", "failed", "stopped"}
_pipeline_lock = threading.Lock()


# 터널(ngrok/cloudflared 등)로 공유했을 때 외부에서 크롤링을 실행하거나 중지하지
# 못하게 막는다. 프록시가 붙이는 헤더 유무로 판별하며, 로컬 브라우저 요청에는
# 이 헤더가 없다. 의도적으로 외부 실행을 허용하려면
# DASHBOARD_ALLOW_REMOTE_PIPELINE=1 로 실행한다.
PROXY_HEADERS = (
    "x-forwarded-for",
    "x-forwarded-host",
    "x-forwarded-proto",
    "ngrok-trace-id",
    "cf-ray",
    "cf-connecting-ip",
)


def ensure_local_request(request: Request) -> None:
    if os.getenv("DASHBOARD_ALLOW_REMOTE_PIPELINE") == "1":
        return
    if any(header in request.headers for header in PROXY_HEADERS):
        raise HTTPException(
            status_code=403,
            detail=(
                "파이프라인 실행/중지는 로컬 접속에서만 가능합니다. "
                "외부 공유 링크에서는 차단됩니다."
            ),
        )


class PipelineRunRequest(BaseModel):
    limit: int | None = None
    dry_run: bool = False
    # 기본값 True — 이미 companies에 있는 기업을 다시 크롤링해 덮어쓰지 않도록
    skip_existing: bool = True


def _pid_alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            return exit_code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _run_state(run_id: str) -> dict[str, Any] | None:
    return _read_json(PIPELINE_RUN_ROOT / run_id / "state.json")


def _log_tail(run_id: str, max_bytes: int = 6000) -> str:
    path = PIPELINE_RUN_ROOT / run_id / "pipeline.log"
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - max_bytes))
            chunk = handle.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    return chunk if len(chunk) < max_bytes else chunk[chunk.find("\n") + 1 :]


def _current_run_status() -> dict[str, Any] | None:
    current = _read_json(PIPELINE_CURRENT)
    if not current or not current.get("run_id"):
        return None
    run_id = str(current["run_id"])
    state = _run_state(run_id) or {"run_id": run_id, "phase": "starting"}
    pid = state.get("pid") or current.get("pid")
    alive = _pid_alive(pid)
    phase = state.get("phase", "starting")
    if phase not in PIPELINE_TERMINAL_PHASES and not alive:
        # 실행 프로세스가 상태 갱신 없이 사라진 경우
        phase = "failed"
        state = {**state, "phase": phase, "error": state.get("error") or "process exited unexpectedly"}
    running = phase not in PIPELINE_TERMINAL_PHASES
    return {**state, "phase": phase, "running": running, "pid_alive": alive}


@app.post("/api/pipeline/run")
def pipeline_run(request: PipelineRunRequest, http_request: Request) -> JSONResponse:
    ensure_local_request(http_request)
    with _pipeline_lock:
        current = _current_run_status()
        if current and current["running"]:
            raise HTTPException(
                status_code=409,
                detail=f"pipeline already running (run_id={current.get('run_id')})",
            )
        run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        command = [
            sys.executable,
            str(PROJECT_ROOT / "run_pipeline_from_db.py"),
            "--run-id",
            run_id,
        ]
        if request.limit is not None:
            if request.limit <= 0:
                raise HTTPException(status_code=400, detail="limit must be positive")
            command += ["--limit", str(request.limit)]
        if request.skip_existing:
            command.append("--skip-existing")
        if request.dry_run:
            command.append("--dry-run")

        PIPELINE_RUN_ROOT.mkdir(parents=True, exist_ok=True)
        creationflags = 0
        kwargs: dict[str, Any] = {}
        if sys.platform == "win32":
            creationflags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True
        process = subprocess.Popen(
            command,
            cwd=PROJECT_ROOT,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
            **kwargs,
        )
        PIPELINE_CURRENT.write_text(
            json.dumps(
                {
                    "run_id": run_id,
                    "pid": process.pid,
                    "started_at": datetime.now().isoformat(timespec="seconds"),
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    return JSONResponse({"run_id": run_id, "pid": process.pid})


@app.get("/api/pipeline/status")
def pipeline_status() -> JSONResponse:
    current = _current_run_status()
    if current:
        current["log_tail"] = _log_tail(str(current.get("run_id", "")))

    history: list[dict[str, Any]] = []
    if PIPELINE_RUN_ROOT.is_dir():
        for run_dir in PIPELINE_RUN_ROOT.iterdir():
            if not run_dir.is_dir():
                continue
            state = _read_json(run_dir / "state.json")
            if state:
                # 강제 종료된 실행은 state.json이 갱신되지 않아 phase가 남아 있다.
                # PID가 죽었으면 이력에서도 진행 중으로 보이지 않게 보정한다.
                if (
                    state.get("phase") not in PIPELINE_TERMINAL_PHASES
                    and not _pid_alive(state.get("pid"))
                ):
                    state = {**state, "phase": "failed", "stale": True}
                history.append(state)
    history.sort(key=lambda item: str(item.get("started_at", "")), reverse=True)

    return JSONResponse(
        {
            "running": bool(current and current["running"]),
            "current": current,
            "history": history[:10],
        }
    )


@app.post("/api/pipeline/stop")
def pipeline_stop(http_request: Request) -> JSONResponse:
    ensure_local_request(http_request)
    with _pipeline_lock:
        current = _current_run_status()
        if not current or not current["running"]:
            raise HTTPException(status_code=409, detail="no running pipeline")
        pid = current.get("pid")
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                check=False,
            )
        else:
            subprocess.run(["kill", "-9", str(pid)], capture_output=True, check=False)
        run_id = str(current.get("run_id"))
        state = _run_state(run_id) or {"run_id": run_id}
        state.update(
            phase="stopped",
            finished_at=datetime.now().isoformat(timespec="seconds"),
        )
        state_path = PIPELINE_RUN_ROOT / run_id / "state.json"
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(
            json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return JSONResponse({"stopped": run_id})


@app.get("/api/companies/{crno}/financial-history")
def financial_history(crno: str) -> JSONResponse:
    cleaned = normalize_space(crno)
    if not cleaned:
        raise HTTPException(status_code=400, detail="crno is required")
    try:
        entries = cached_financial_history(cleaned)
    except (psycopg2.Error, RuntimeError) as exc:
        raise HTTPException(status_code=503, detail="Database is unavailable") from exc
    return JSONResponse({"crno": cleaned, "entries": entries})


@app.get("/api/health")
def health() -> dict[str, Any]:
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT (SELECT count(*) FROM public.companies), "
                "(SELECT count(*) FROM public.contacts)"
            )
            companies, contacts = cursor.fetchone()
    finally:
        connection.close()
    return {"status": "ok", "companies": companies, "contacts": contacts}


@app.get("/", include_in_schema=False)
def dashboard() -> FileResponse:
    index_path = DASHBOARD_DIST_DIR / "index.html"
    if not index_path.is_file():
        raise HTTPException(status_code=404, detail="Dashboard build not found")
    return FileResponse(index_path)


@app.get("/favicon.svg", include_in_schema=False)
def favicon() -> FileResponse:
    return FileResponse(PROJECT_ROOT / "dashboard_src" / "public" / "favicon.svg")


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
