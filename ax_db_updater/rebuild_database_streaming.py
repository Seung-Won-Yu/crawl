#!/usr/bin/env python3
"""Safely rebuild public-data tables without loading the full dataset into memory."""

from __future__ import annotations

import argparse
import concurrent.futures
import math
import time
from datetime import date, datetime
from typing import Any, Iterable

import psycopg2
import requests
from psycopg2 import sql
from psycopg2.extras import execute_values

import raws_json_maker
from modules.company_updater import build_status_url, resolve_status_service_key
from modules.db_config import DB_CONFIG


RAW_COLUMNS = (
    "crno",
    "corpNm",
    "corpEnsnNm",
    "enpPbanCmpyNm",
    "enpRprFnm",
    "corpRegMrktDcd",
    "corpRegMrktDcdNm",
    "corpDcd",
    "corpDcdNm",
    "bzno",
    "enpOzpno",
    "enpBsadr",
    "enpDtadr",
    "enpHmpgUrl",
    "enpTlno",
    "enpFxno",
    "sicNm",
    "enpEstbDt",
    "enpStacMm",
    "enpXchgLstgDt",
    "enpXchgLstgAbolDt",
    "enpKosdaqLstgDt",
    "enpKosdaqLstgAbolDt",
    "enpKrxLstgDt",
    "enpKrxLstgAbolDt",
    "smenpYn",
    "enpMntrBnkNm",
    "enpEmpeCnt",
    "empeAvgCnwkTermCtt",
    "enpPn1AvgSlryAmt",
    "actnAudpnNm",
    "audtRptOpnnCtt",
    "enpMainBizNm",
    "fssCorpUnqNo",
    "fssCorpChgDtm",
    "fstOpegDt",
    "lastOpegDt",
)
RAW_DATE_COLUMNS = {"fstOpegDt", "lastOpegDt"}
STAGING_TABLE = "_raws_rebuild"
STAGING_META_TABLE = "_raws_rebuild_meta"
DEFAULT_RAW_WORKERS = 4
DEFAULT_STATUS_WORKERS = 5
DEFAULT_RAW_PAGE_SIZE = 1000
DEFAULT_STATUS_BATCH_SIZE = 100


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--stages",
        nargs="+",
        choices=("raw", "preprocess", "profit", "status", "refresh"),
        default=("raw", "preprocess", "profit", "status"),
    )
    parser.add_argument(
        "--refresh-days",
        type=int,
        default=30,
        help="refresh stage: re-check active/suspended statuses older than this many days.",
    )
    parser.add_argument("--raw-page-size", type=int, default=DEFAULT_RAW_PAGE_SIZE)
    parser.add_argument("--raw-workers", type=int, default=DEFAULT_RAW_WORKERS)
    parser.add_argument("--status-batch-size", type=int, default=DEFAULT_STATUS_BATCH_SIZE)
    parser.add_argument("--status-workers", type=int, default=DEFAULT_STATUS_WORKERS)
    parser.add_argument(
        "--max-raw-pages",
        type=int,
        default=None,
        help="Fetch at most this many new raw pages in this invocation; useful for smoke tests.",
    )
    parser.add_argument(
        "--max-status-batches",
        type=int,
        default=None,
        help="Process at most this many new NTS batches in this invocation.",
    )
    parser.add_argument(
        "--restart-raw",
        action="store_true",
        help="Discard an incomplete raw staging load and start from page 1.",
    )
    parser.add_argument(
        "--allow-reset-crawler-data",
        action="store_true",
        help="Allow preprocessing to clear companies/contacts when they contain rows.",
    )
    return parser.parse_args()


def connect():
    return psycopg2.connect(**DB_CONFIG)


def chunks(rows: list[Any], size: int) -> Iterable[list[Any]]:
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


def clean_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def clean_date(value: Any) -> date | None:
    text = clean_text(value)
    if not text:
        return None
    for fmt in ("%Y%m%d", "%Y-%m-%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def raw_values(item: dict[str, Any]) -> tuple[Any, ...]:
    values: list[Any] = []
    for column in RAW_COLUMNS:
        value = item.get(column)
        values.append(clean_date(value) if column in RAW_DATE_COLUMNS else clean_text(value))
    return tuple(values)


def staging_exists(cursor, table_name: str) -> bool:
    cursor.execute("SELECT to_regclass(%s)", (f"public.{table_name}",))
    return cursor.fetchone()[0] is not None


def reset_staging(connection) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("DROP TABLE IF EXISTS public.{} CASCADE").format(
                sql.Identifier(STAGING_META_TABLE)
            )
        )
        cursor.execute(
            sql.SQL("DROP TABLE IF EXISTS public.{} CASCADE").format(
                sql.Identifier(STAGING_TABLE)
            )
        )
    connection.commit()


def ensure_staging(connection) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL(
                "CREATE UNLOGGED TABLE IF NOT EXISTS public.{} "
                "(LIKE public.raws INCLUDING ALL)"
            ).format(sql.Identifier(STAGING_TABLE))
        )
        cursor.execute(
            sql.SQL(
                "CREATE UNLOGGED TABLE IF NOT EXISTS public.{} ("
                "page_no INTEGER PRIMARY KEY, "
                "row_count INTEGER NOT NULL, "
                "total_count INTEGER NOT NULL, "
                "page_size INTEGER NOT NULL, "
                "fetched_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP"
                ")"
            ).format(sql.Identifier(STAGING_META_TABLE))
        )
    connection.commit()


def staging_state(connection) -> tuple[set[int], int | None, int | None, int, int]:
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL(
                "SELECT page_no, row_count, total_count, page_size "
                "FROM public.{} ORDER BY page_no"
            ).format(sql.Identifier(STAGING_META_TABLE))
        )
        metadata = cursor.fetchall()
        cursor.execute(
            sql.SQL("SELECT count(*) FROM public.{}").format(sql.Identifier(STAGING_TABLE))
        )
        staging_rows = int(cursor.fetchone()[0])

    pages = {int(row[0]) for row in metadata}
    recorded_rows = sum(int(row[1]) for row in metadata)
    total_counts = {int(row[2]) for row in metadata}
    page_sizes = {int(row[3]) for row in metadata}
    if len(total_counts) > 1 or len(page_sizes) > 1:
        raise RuntimeError("raw staging metadata is inconsistent; rerun with --restart-raw")
    if staging_rows != recorded_rows:
        raise RuntimeError(
            "raw staging row count does not match its checkpoint; rerun with --restart-raw"
        )
    return (
        pages,
        next(iter(total_counts), None),
        next(iter(page_sizes), None),
        staging_rows,
        recorded_rows,
    )


def fetch_raw_page(page_no: int, page_size: int, service_key: str) -> tuple[int, int, list[dict]]:
    payload = raws_json_maker.get_page(
        raws_json_maker.DEFAULT_URL,
        service_key,
        page=page_no,
        num_of_rows=page_size,
        max_retries=raws_json_maker.DEFAULT_MAX_RETRIES,
    )
    try:
        total_count = int(payload["response"]["body"]["totalCount"])
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError(f"page {page_no}: totalCount is missing") from exc
    return page_no, total_count, raws_json_maker.extract_items(payload)


def insert_raw_page(
    connection,
    page_no: int,
    page_size: int,
    total_count: int,
    items: list[dict],
) -> None:
    columns = sql.SQL(", ").join(map(sql.Identifier, RAW_COLUMNS))
    query = sql.SQL("INSERT INTO public.{} ({}) VALUES %s").format(
        sql.Identifier(STAGING_TABLE), columns
    )
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                sql.SQL("SELECT 1 FROM public.{} WHERE page_no = %s").format(
                    sql.Identifier(STAGING_META_TABLE)
                ),
                (page_no,),
            )
            if cursor.fetchone():
                connection.rollback()
                return
            if items:
                execute_values(
                    cursor,
                    query.as_string(connection),
                    [raw_values(item) for item in items],
                    page_size=page_size,
                )
            cursor.execute(
                sql.SQL(
                    "INSERT INTO public.{} "
                    "(page_no, row_count, total_count, page_size) VALUES (%s, %s, %s, %s)"
                ).format(sql.Identifier(STAGING_META_TABLE)),
                (page_no, len(items), total_count, page_size),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def swap_staging_into_raws(connection, expected_rows: int) -> None:
    columns = sql.SQL(", ").join(map(sql.Identifier, RAW_COLUMNS))
    try:
        with connection.cursor() as cursor:
            cursor.execute("TRUNCATE TABLE public.raws")
            cursor.execute(
                sql.SQL(
                    "INSERT INTO public.raws ({}) SELECT {} FROM public.{} ORDER BY id"
                ).format(columns, columns, sql.Identifier(STAGING_TABLE))
            )
            if cursor.rowcount != expected_rows:
                raise RuntimeError(
                    f"raw swap row mismatch: inserted={cursor.rowcount}, expected={expected_rows}"
                )
            cursor.execute(
                sql.SQL("DROP TABLE public.{}").format(sql.Identifier(STAGING_META_TABLE))
            )
            cursor.execute(sql.SQL("DROP TABLE public.{}").format(sql.Identifier(STAGING_TABLE)))
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def rebuild_raws(args: argparse.Namespace) -> bool:
    service_key = raws_json_maker.resolve_service_key(None)
    connection = connect()
    try:
        if args.restart_raw:
            reset_staging(connection)
        ensure_staging(connection)
        pages, total_count, saved_page_size, _, _ = staging_state(connection)

        fetched_this_run = 0
        if not pages:
            page_no, total_count, items = fetch_raw_page(1, args.raw_page_size, service_key)
            insert_raw_page(connection, page_no, args.raw_page_size, total_count, items)
            pages.add(1)
            saved_page_size = args.raw_page_size
            fetched_this_run = 1
            print(f"raw page saved: 1 ({len(items):,} rows)")

        if saved_page_size != args.raw_page_size:
            raise RuntimeError(
                f"staging page size is {saved_page_size}; rerun with that value or --restart-raw"
            )
        assert total_count is not None
        total_pages = math.ceil(total_count / args.raw_page_size)
        missing_pages = [page for page in range(1, total_pages + 1) if page not in pages]
        if args.max_raw_pages is not None:
            remaining_limit = max(args.max_raw_pages - fetched_this_run, 0)
            missing_pages = missing_pages[:remaining_limit]

        print(
            f"raw rebuild: total={total_count:,}, pages={total_pages:,}, "
            f"already_done={len(pages):,}, fetching_now={len(missing_pages):,}"
        )
        if missing_pages:
            with concurrent.futures.ThreadPoolExecutor(max_workers=args.raw_workers) as executor:
                futures = {
                    executor.submit(fetch_raw_page, page, args.raw_page_size, service_key): page
                    for page in missing_pages
                }
                for completed, future in enumerate(
                    concurrent.futures.as_completed(futures), start=1
                ):
                    page_no, response_total, items = future.result()
                    if response_total != total_count:
                        raise RuntimeError(
                            f"page {page_no}: totalCount changed from {total_count} to {response_total}"
                        )
                    insert_raw_page(
                        connection, page_no, args.raw_page_size, total_count, items
                    )
                    if completed % 10 == 0 or completed == len(missing_pages):
                        print(
                            f"raw progress: {len(pages) + completed:,}/{total_pages:,} pages",
                            flush=True,
                        )

        pages, _, _, staging_rows, recorded_rows = staging_state(connection)
        complete = len(pages) == total_pages and staging_rows == total_count
        if not complete:
            print(
                f"raw staging incomplete: pages={len(pages):,}/{total_pages:,}, "
                f"rows={recorded_rows:,}/{total_count:,}; rerun to resume"
            )
            return False

        swap_staging_into_raws(connection, total_count)
        print(f"raws rebuild complete: {total_count:,} rows")
        return True
    finally:
        connection.close()


# ---------------------------------------------------------------------------
# preprocessed 재구축: raws의 같은 crno 그룹에서 "행 하나"를 통째로 고르는 대신
# 필드마다 최신 non-null 값을 골라(coalesce) 병합한다. 최신 행에 빠진 값을 과거
# 행에서 복구한다 (실측: 전화 3.9만, bzno 2.4만, sicNm 2.4만, 대표자 2.4만 등).
# bzno 2차 dedup은 행을 버리지 않고 bzno_shared 플래그만 남긴다 — 조직변경으로
# crno가 갈린 같은 사업자를 하류에서 판단할 수 있게 한다.
# 정규화 컬럼(*_norm) 규칙은 payload/contact_quality.py와 동일하게 유지한다.
# ---------------------------------------------------------------------------

_MERGE_ORDER = '"lastOpegDt" DESC NULLS LAST, "fstOpegDt" DESC NULLS LAST, id DESC'

_RE_D8 = r"^\d{4}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])$"
_RE_ISO_DATE = r"^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$"
_RE_MONTH = r"^\d{1,2}$"
_RE_INT = r"^\d+$"
_RE_DECIMAL = r"^-?\d+(\.\d+)?$"
_RE_TS14 = r"^\d{4}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])([01]\d|2[0-3])[0-5]\d[0-5]\d$"
_RE_TS_ISO = r"^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])[ T]([01]\d|2[0-3]):[0-5]\d:[0-5]\d$"
# 실데이터의 fssCorpChgDtm은 YYYY/MM/DD 단일 포맷(28.5만 건)이다 — 기존 CASE에는
# 이 포맷이 빠져 있어 컬럼 전체가 NULL로 떨어졌다.
_RE_DATE_SLASH = r"^\d{4}/(0[1-9]|1[0-2])/(0[1-9]|[12]\d|3[01])$"
_RE_DOMAINISH = r"([a-z0-9가-힣][a-z0-9가-힣\-]*\.)+[a-z]{2,}"

_TEXT_COLUMNS = (
    "corpNm", "corpEnsnNm", "enpPbanCmpyNm", "enpRprFnm", "corpRegMrktDcd",
    "corpRegMrktDcdNm", "corpDcd", "corpDcdNm", "enpOzpno", "enpBsadr",
    "enpDtadr", "enpHmpgUrl", "enpTlno", "enpFxno", "sicNm", "enpMntrBnkNm",
    "empeAvgCnwkTermCtt", "actnAudpnNm", "audtRptOpnnCtt", "enpMainBizNm",
    "fssCorpUnqNo",
)
_LISTING_DATE_COLUMNS = (
    "enpXchgLstgDt", "enpXchgLstgAbolDt", "enpKosdaqLstgDt",
    "enpKosdaqLstgAbolDt", "enpKrxLstgDt", "enpKrxLstgAbolDt",
)
# INSERT 순서 = merged CTE의 값 컬럼 순서 (crno 제외, 뒤에 verified_at/norm이 붙는다)
_VALUE_COLUMNS = (
    "corpNm", "corpEnsnNm", "enpPbanCmpyNm", "enpRprFnm", "corpRegMrktDcd",
    "corpRegMrktDcdNm", "corpDcd", "corpDcdNm", "bzno", "enpOzpno",
    "enpBsadr", "enpDtadr", "enpHmpgUrl", "enpTlno", "enpFxno", "sicNm",
    "enpEstbDt", "enpStacMm", "enpXchgLstgDt", "enpXchgLstgAbolDt",
    "enpKosdaqLstgDt", "enpKosdaqLstgAbolDt", "enpKrxLstgDt",
    "enpKrxLstgAbolDt", "smenpYn", "enpMntrBnkNm", "enpEmpeCnt",
    "empeAvgCnwkTermCtt", "enpPn1AvgSlryAmt", "actnAudpnNm",
    "audtRptOpnnCtt", "enpMainBizNm", "fssCorpUnqNo", "fssCorpChgDtm",
    "fstOpegDt", "lastOpegDt",
)


def _newest(column: str, alias: str | None = None) -> str:
    """그룹 내 최신(non-null) 값 하나를 고르는 집계 표현식."""
    alias = alias or column
    return (
        f'        (array_remove(array_agg("{column}" ORDER BY {_MERGE_ORDER}), '
        f'NULL))[1] AS "{alias}"'
    )


def _phone_norm(source: str) -> str:
    """숫자만 남긴 정규화 전화번호. 마스킹·가짜번호·길이 이상은 NULL."""
    return f"""(
        SELECT CASE
                 WHEN q.d = '' THEN NULL
                 WHEN length(q.d) < 8 OR length(q.d) > 12 THEN NULL
                 WHEN length(q.d) = 12 AND left(q.d, 3) NOT IN ('030', '050') THEN NULL
                 WHEN length(replace(right(q.d, 7), substr(right(q.d, 7), 1, 1), '')) = 0 THEN NULL
                 WHEN right(q.d, 8) IN ('12341234', '12345678') THEN NULL
                 ELSE q.d
               END
        FROM (
            SELECT CASE WHEN s.n <> s.raw AND left(s.n, 1) <> '0' THEN '0' || s.n ELSE s.n END AS d
            FROM (
                SELECT b.raw,
                       CASE WHEN b.raw LIKE '0082%' THEN substr(b.raw, 5)
                            WHEN b.raw LIKE '82%' AND length(b.raw) >= 10 THEN substr(b.raw, 3)
                            ELSE b.raw END AS n
                FROM (SELECT regexp_replace(COALESCE({source}, ''), '\\D', '', 'g') AS raw) AS b
            ) AS s
        ) AS q
    )"""


def _hmpg_norm(source: str) -> str:
    """홈페이지 쓰레기값('-', '없음', 'n/a', 'www.' 등)을 NULL로 걸러낸 정규형."""
    return f"""CASE
        WHEN {source} IS NULL THEN NULL
        WHEN {source} ~ '(없음|없슴|해당|no entry|미정|준비중)' THEN NULL
        WHEN lower(btrim({source})) IN ('-', '.', '..', 'n/a', 'na', '무', 'x', 'xx',
             'www', 'www.', 'http://', 'https://', 'http://www.', 'https://www.') THEN NULL
        WHEN btrim({source}) ~ '^[-._/ ]+$' THEN NULL
        WHEN btrim({source}) !~* '{_RE_DOMAINISH}' THEN NULL
        ELSE lower(regexp_replace(regexp_replace(btrim({source}), '\\s.*$', ''), '/+$', ''))
    END"""


_CORPNM_NORM = (
    "NULLIF(regexp_replace(regexp_replace(lower(translate(COALESCE(m.\"corpNm\", ''), "
    "'（）［］　', '()[] ')), "
    "'\\(주\\)|\\(유\\)|\\(합\\)|주식회사|유한책임회사|유한회사|합자회사|합명회사"
    "|농업회사법인|어업회사법인', '', 'g'), "
    "'[^0-9a-z가-힣]+', '', 'g'), '')"
)


def _build_preprocess_select() -> str:
    cleaned_text = ",\n".join(
        f'        NULLIF(btrim(r."{column}"), \'\') AS "{column}"'
        for column in _TEXT_COLUMNS
    )
    cleaned_listing = ",\n".join(
        f'        CASE WHEN btrim(r."{column}") ~ \'{_RE_D8}\' '
        f'THEN to_date(btrim(r."{column}"), \'YYYYMMDD\') END AS "{column}"'
        for column in _LISTING_DATE_COLUMNS
    )
    merged_columns = ",\n".join(
        [_newest("bzno_clean", "bzno")]
        + [_newest(column) for column in _TEXT_COLUMNS]
        + [_newest(column) for column in ("enpEstbDt", "enpStacMm")]
        + [_newest(column) for column in _LISTING_DATE_COLUMNS]
        + [
            _newest(column)
            for column in (
                "smenpYn", "enpEmpeCnt", "enpPn1AvgSlryAmt", "fssCorpChgDtm",
                "fstOpegDt", "lastOpegDt",
                # norm은 행별 계산값을 병합한다 → "최신 유효값" 의미론.
                # 최신 행이 가짜번호여도 과거 행의 유효 전화가 살아남는다.
                "enpTlno_norm", "enpFxno_norm", "enpHmpgUrl_norm",
            )
        ]
    )
    select_columns = ",\n".join(f'    m."{column}"' for column in _VALUE_COLUMNS)
    return f"""
WITH cleaned AS (
    SELECT
        r.id,
        r."fstOpegDt",
        r."lastOpegDt",
        NULLIF(regexp_replace(COALESCE(r."crno", ''), '\\D', '', 'g'), '') AS crno_clean,
        NULLIF(regexp_replace(COALESCE(r."bzno", ''), '\\D', '', 'g'), '') AS bzno_clean,
{cleaned_text},
        CASE
            WHEN btrim(r."enpEstbDt") ~ '{_RE_D8}'
            THEN to_date(btrim(r."enpEstbDt"), 'YYYYMMDD')
            WHEN btrim(r."enpEstbDt") ~ '{_RE_ISO_DATE}'
            THEN to_date(btrim(r."enpEstbDt"), 'YYYY-MM-DD')
        END AS "enpEstbDt",
        CASE WHEN btrim(r."enpStacMm") ~ '{_RE_MONTH}'
              AND btrim(r."enpStacMm")::integer BETWEEN 1 AND 12
             THEN btrim(r."enpStacMm")::integer::text END AS "enpStacMm",
{cleaned_listing},
        CASE WHEN btrim(r."smenpYn") IN ('Y', 'N') THEN btrim(r."smenpYn") END AS "smenpYn",
        CASE WHEN btrim(r."enpEmpeCnt") ~ '{_RE_INT}'
              AND btrim(r."enpEmpeCnt")::numeric <= 2147483647
             THEN btrim(r."enpEmpeCnt")::integer END AS "enpEmpeCnt",
        CASE WHEN replace(btrim(r."enpPn1AvgSlryAmt"), ',', '') ~ '{_RE_DECIMAL}'
             THEN replace(btrim(r."enpPn1AvgSlryAmt"), ',', '')::numeric(20, 2)
             END AS "enpPn1AvgSlryAmt",
        CASE
            WHEN btrim(r."fssCorpChgDtm") ~ '{_RE_TS14}'
            THEN to_timestamp(btrim(r."fssCorpChgDtm"), 'YYYYMMDDHH24MISS')::timestamp
            WHEN btrim(r."fssCorpChgDtm") ~ '{_RE_TS_ISO}'
            THEN replace(btrim(r."fssCorpChgDtm"), 'T', ' ')::timestamp
            WHEN btrim(r."fssCorpChgDtm") ~ '{_RE_DATE_SLASH}'
            THEN to_timestamp(btrim(r."fssCorpChgDtm"), 'YYYY/MM/DD')::timestamp
        END AS "fssCorpChgDtm",
        {_phone_norm('r."enpTlno"')} AS "enpTlno_norm",
        {_phone_norm('r."enpFxno"')} AS "enpFxno_norm",
        {_hmpg_norm('r."enpHmpgUrl"')} AS "enpHmpgUrl_norm"
    FROM public.raws r
), merged AS (
    SELECT
        crno_clean AS "crno",
{merged_columns}
    FROM cleaned
    WHERE crno_clean IS NOT NULL
      AND length(crno_clean) = 13
      AND crno_clean <> '0000000000000'
    GROUP BY crno_clean
)
SELECT
    m."crno",
{select_columns},
    CURRENT_DATE AS verified_at,
    (m."bzno" IS NOT NULL AND count(*) OVER (PARTITION BY m."bzno") > 1) AS bzno_shared,
    {_CORPNM_NORM} AS "corpNm_norm",
    m."enpTlno_norm",
    m."enpFxno_norm",
    m."enpHmpgUrl_norm"
FROM merged m
"""


PREPROCESS_SELECT = _build_preprocess_select()

PREPROCESS_INSERT_COLUMNS = (
    ("crno",)
    + _VALUE_COLUMNS
    + ("verified_at", "bzno_shared", "corpNm_norm", "enpTlno_norm",
       "enpFxno_norm", "enpHmpgUrl_norm")
)

PREPROCESS_SQL = (
    "INSERT INTO public.preprocessed (\n    "
    + ", ".join(f'"{column}"' for column in PREPROCESS_INSERT_COLUMNS)
    + "\n)"
    + PREPROCESS_SELECT
)

# 재구축 시 preprocessed에 없으면 추가하는 파생 컬럼 (스키마 파일과 동일하게 유지)
PREPROCESSED_EXTRA_COLUMNS = (
    ("bzno_shared", "BOOLEAN"),
    ("corpNm_norm", "TEXT"),
    ("enpTlno_norm", "VARCHAR(20)"),
    ("enpFxno_norm", "VARCHAR(20)"),
    ("enpHmpgUrl_norm", "TEXT"),
)


def ensure_preprocessed_extra_columns(cursor) -> None:
    # DDL은 테이블 소유주(postgres)만 가능하므로, 없을 때만 시도한다.
    # 컬럼이 이미 있으면(정상 상태) db_uploader 권한으로도 그냥 지나간다.
    cursor.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = 'preprocessed'"
    )
    existing = {row[0] for row in cursor.fetchall()}
    missing = [item for item in PREPROCESSED_EXTRA_COLUMNS if item[0] not in existing]
    for name, column_type in missing:
        cursor.execute(
            sql.SQL("ALTER TABLE public.preprocessed ADD COLUMN {} "
                    + column_type).format(sql.Identifier(name))
        )
    cursor.execute(
        "SELECT indexname FROM pg_indexes "
        "WHERE schemaname = 'public' AND tablename = 'preprocessed'"
    )
    indexes = {row[0] for row in cursor.fetchall()}
    if "preprocessed_bzno_idx" not in indexes:
        cursor.execute(
            'CREATE INDEX preprocessed_bzno_idx ON public.preprocessed ("bzno")'
        )
    if "preprocessed_corpnm_norm_idx" not in indexes:
        cursor.execute(
            'CREATE INDEX preprocessed_corpnm_norm_idx '
            'ON public.preprocessed ("corpNm_norm")'
        )


def table_count(cursor, table_name: str) -> int:
    cursor.execute(
        sql.SQL("SELECT count(*) FROM public.{}").format(sql.Identifier(table_name))
    )
    return int(cursor.fetchone()[0])


QUALITY_REPORT_QUERIES = (
    (
        "raw rows with unusable crno (dropped)",
        r"""SELECT count(*) FROM public.raws
            WHERE NULLIF(regexp_replace(COALESCE("crno", ''), '\D', '', 'g'), '') IS NULL
               OR length(regexp_replace(COALESCE("crno", ''), '\D', '', 'g')) <> 13
               OR regexp_replace(COALESCE("crno", ''), '\D', '', 'g') = '0000000000000'""",
    ),
    (
        "raw enpEstbDt values left unparsed",
        f"""SELECT count(*) FROM public.raws
            WHERE NULLIF(btrim("enpEstbDt"), '') IS NOT NULL
              AND btrim("enpEstbDt") !~ '{_RE_D8}'
              AND btrim("enpEstbDt") !~ '{_RE_ISO_DATE}'""",
    ),
    (
        "raw fssCorpChgDtm values left unparsed",
        f"""SELECT count(*) FROM public.raws
            WHERE NULLIF(btrim("fssCorpChgDtm"), '') IS NOT NULL
              AND btrim("fssCorpChgDtm") !~ '{_RE_TS14}'
              AND btrim("fssCorpChgDtm") !~ '{_RE_TS_ISO}'
              AND btrim("fssCorpChgDtm") !~ '{_RE_DATE_SLASH}'""",
    ),
    (
        "preprocessed enpTlno present but norm rejected",
        'SELECT count(*) FROM public.preprocessed '
        'WHERE "enpTlno" IS NOT NULL AND "enpTlno_norm" IS NULL',
    ),
    (
        "preprocessed enpHmpgUrl present but norm rejected",
        'SELECT count(*) FROM public.preprocessed '
        'WHERE "enpHmpgUrl" IS NOT NULL AND "enpHmpgUrl_norm" IS NULL',
    ),
    (
        "preprocessed rows sharing one bzno (조직변경 의심)",
        'SELECT count(*) FROM public.preprocessed WHERE bzno_shared',
    ),
)


def report_preprocess_quality(connection) -> None:
    """전처리에서 무엇이 얼마나 버려졌는지 남긴다 — 조용한 NULL 손실 방지용."""
    with connection.cursor() as cursor:
        for label, query in QUALITY_REPORT_QUERIES:
            cursor.execute(query)
            print(f"  quality: {label}: {int(cursor.fetchone()[0]):,}")


def rebuild_preprocessed(args: argparse.Namespace) -> int:
    connection = connect()
    try:
        with connection.cursor() as cursor:
            raw_count = table_count(cursor, "raws")
            if raw_count == 0:
                raise RuntimeError("raws is empty; complete the raw stage first")
            company_count = table_count(cursor, "companies")
            contact_count = table_count(cursor, "contacts")
            if (company_count or contact_count) and not args.allow_reset_crawler_data:
                raise RuntimeError(
                    "companies/contacts contain data; rerun with --allow-reset-crawler-data "
                    "only after confirming that crawler data may be cleared"
                )
            ensure_preprocessed_extra_columns(cursor)
            # 기존 국세청 상태를 (crno, bzno)로 보관했다가 재구축 후 복원한다.
            # 폐업 확정분 63만 건을 재구축 때마다 다시 조회하지 않기 위함이다.
            if table_count(cursor, "company_status"):
                cursor.execute("DROP TABLE IF EXISTS public._company_status_prev")
                cursor.execute(
                    "CREATE TABLE public._company_status_prev AS "
                    "SELECT s.crno, s.status, s.checked_at, p.bzno "
                    "FROM public.company_status s "
                    "JOIN public.preprocessed p ON p.crno = s.crno"
                )
            cursor.execute(
                "TRUNCATE TABLE public.contacts, public.companies, public.company_status, "
                "public.profit_status, public.preprocessed"
            )
            cursor.execute(PREPROCESS_SQL)
            inserted = cursor.rowcount
            restored = 0
            if staging_exists(cursor, "_company_status_prev"):
                # crno와 bzno가 모두 그대로인 기업만 이월 — bzno가 바뀐(복구된)
                # 기업은 status 스테이지에서 새로 조회된다.
                cursor.execute(
                    "INSERT INTO public.company_status (crno, status, checked_at) "
                    "SELECT v.crno, v.status, v.checked_at "
                    "FROM public._company_status_prev v "
                    "JOIN public.preprocessed p ON p.crno = v.crno "
                    "AND COALESCE(p.bzno, '') = COALESCE(v.bzno, '')"
                )
                restored = cursor.rowcount
                cursor.execute("DROP TABLE public._company_status_prev")
        connection.commit()
        print(
            f"preprocessed rebuild complete: {inserted:,} rows from {raw_count:,} raw rows "
            f"(company_status carried over: {restored:,})"
        )
        report_preprocess_quality(connection)
        return inserted
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


# 비영리 판정 패턴 — modules/propit_updater.py와 동일하게 유지한다.
# strong: 회사형태와 무관하게 비영리 확정 (약어 (사)/(재)/(의)/(학) 포함).
# guarded: 공사/공단/연구원류 — 회사형태 표기가 있으면 영리로 남긴다.
NONPROFIT_DCD_VALUES = (
    "지역주택조합", "조합", "사단법인", "비영리사단법인", "비영리재단법인",
    "의료법인", "기타(법인,단체)", "기타",
)
NONPROFIT_SIC_PATTERN = r"(협회|단체|종교|조합|노동|정치|비영리|국제기구|외국기관)"
COMPANY_FORM_PATTERN = (
    r"(주식회사|유한책임회사|유한회사|합자회사|합명회사"
    r"|\(주\)|\(유\)|\(합\)|농업회사법인|어업회사법인)"
)
NONPROFIT_NAME_STRONG_PATTERN = (
    r"(^\s*\((사|재|의|학|복)\)|사단법인|재단법인|학교법인|의료법인|사회복지법인"
    r"|협동조합|노동조합|새마을금고|입주자대표회의|근로복지기금|향우회$|종친회$|동창회$"
    r"|교회$|성당$|사찰$|장학회$|장학재단|복지재단|후원회$"
    r"|초등학교$|중학교$|고등학교$|대학교$|어린이집$|유치원$)"
)
# '공사$'는 넣지 않는다 — 公社(공기업)보다 工事(전기/소방/설비공사 영리업체)가
# 훨씬 많아 오분류가 커진다 (실측 예: 거산소방공사, 삼광기술공사).
NONPROFIT_NAME_GUARDED_PATTERN = (
    r"(공단$|진흥원$|연구원$|위원회$|협의회$|연합회$|총회$|번영회$|봉사회$)"
)

# crno 5~6번째 자리 = 등기 법인종류 코드. 이름 정규식보다 강한 1차 판정자다.
# 실측 검증(2026-08): 21 사단법인, 22 재단법인, 31 학교법인/산학협력단,
# 33 의료법인, 36/40/41 각종 협동조합, 44 금고/관리단/기금, 51 조합,
# 11~15 상법상 회사, 81~86 외국회사 영업소.
NONPROFIT_CRNO_CODES = ("21", "22", "31", "33")
COOP_CRNO_CODES = ("36", "40", "41", "44", "51")
COMPANY_CRNO_CODES = ("11", "12", "13", "14", "15", "81", "82", "84", "86")
# 조합 코드 대역에 섞여 등기된 영리 주체 (영농조합법인, 특수은행 등)는 제외
COOP_EXEMPT_PATTERN = r"(영농조합|농업회사법인|어업회사법인|은행)"

_DCD_SQL = "(" + ", ".join(f"'{value}'" for value in NONPROFIT_DCD_VALUES) + ")"


def _code_list(codes: tuple[str, ...]) -> str:
    return "(" + ", ".join(f"'{code}'" for code in codes) + ")"


PROFIT_SQL = f"""
TRUNCATE TABLE public.profit_status;
INSERT INTO public.profit_status (crno, is_for_profit, verified_at)
SELECT
    crno,
    CASE
        -- 등기상 비영리 법인: 이름과 무관하게 확정
        WHEN substr(crno, 5, 2) IN {_code_list(NONPROFIT_CRNO_CODES)} THEN FALSE
        -- 조합/금고 코드 대역: 회사형태·영농법인·은행 표기가 없으면 비영리
        WHEN substr(crno, 5, 2) IN {_code_list(COOP_CRNO_CODES)}
             AND COALESCE("corpNm", '') !~ '{COMPANY_FORM_PATTERN}'
             AND COALESCE("corpNm", '') !~ '{COOP_EXEMPT_PATTERN}'
             THEN FALSE
        -- 등기상 회사(주식/유한/합자/합명/외국): 이름 규칙 오폭을 구제
        -- (예: 농업회사법인(주)가 corpDcdNm='기타'로 제외되던 2,184건)
        WHEN substr(crno, 5, 2) IN {_code_list(COMPANY_CRNO_CODES)} THEN TRUE
        -- 코드가 불명확한 나머지는 기존 이름/업종/구분 규칙으로 판정
        ELSE NOT (
            COALESCE("corpDcdNm", '') IN {_DCD_SQL}
            OR COALESCE("sicNm", '') ~ '{NONPROFIT_SIC_PATTERN}'
            OR COALESCE("corpNm", '') ~ '{NONPROFIT_NAME_STRONG_PATTERN}'
            OR (
                COALESCE("corpNm", '') ~ '{NONPROFIT_NAME_GUARDED_PATTERN}'
                AND COALESCE("corpNm", '') !~ '{COMPANY_FORM_PATTERN}'
            )
            OR (
                COALESCE("corpNm", '') LIKE '%조합%'
                AND COALESCE("corpNm", '') !~ '{COMPANY_FORM_PATTERN}'
            )
        )
    END AS is_for_profit,
    CURRENT_DATE
FROM public.preprocessed
ON CONFLICT (crno) DO UPDATE SET
    is_for_profit = EXCLUDED.is_for_profit,
    verified_at = EXCLUDED.verified_at;
"""


def rebuild_profit_status() -> int:
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(PROFIT_SQL)
            inserted = cursor.rowcount
        connection.commit()
        print(f"profit_status rebuild complete: {inserted:,} rows")
        return inserted
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def request_status_batch(
    url: str,
    rows: list[tuple[str, str]],
    max_retries: int = 3,
) -> list[tuple[str, str, date]]:
    numbers = [bzno for _, bzno in rows]
    for attempt in range(max_retries):
        try:
            response = requests.post(
                url,
                json={"b_no": numbers},
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                timeout=30,
            )
            response.raise_for_status()
            data = response.json().get("data", [])
            statuses = {
                clean_text(item.get("b_no")): clean_text(item.get("b_stt")) or "Unknown"
                for item in data
                if clean_text(item.get("b_no"))
            }
            today = date.today()
            return [(crno, statuses.get(bzno, "Unknown"), today) for crno, bzno in rows]
        except (requests.RequestException, ValueError) as exc:
            if attempt >= max_retries - 1:
                raise RuntimeError(
                    f"NTS batch failed after {max_retries} attempts: {numbers[0]}..."
                ) from exc
            time.sleep(2**attempt)
    raise AssertionError("unreachable")


def insert_status_rows(connection, rows: list[tuple[str, str, date]]) -> None:
    if not rows:
        return
    query = """
        INSERT INTO public.company_status (crno, status, checked_at) VALUES %s
        ON CONFLICT (crno) DO UPDATE SET
            status = EXCLUDED.status,
            checked_at = EXCLUDED.checked_at
    """
    with connection.cursor() as cursor:
        execute_values(cursor, query, rows, page_size=1000)
    connection.commit()


def seed_missing_bzno_status(connection) -> int:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO public.company_status (crno, status, checked_at)
            SELECT p.crno, 'NoBizNo', CURRENT_DATE
            FROM public.preprocessed p
            WHERE NULLIF(regexp_replace(COALESCE(p.bzno, ''), '\D', '', 'g'), '') IS NULL
            ON CONFLICT (crno) DO UPDATE SET
                status = EXCLUDED.status,
                checked_at = EXCLUDED.checked_at
            """
        )
        inserted = cursor.rowcount
    connection.commit()
    return inserted


def pending_status_rows(connection, limit: int) -> list[tuple[str, str]]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT p.crno,
                   regexp_replace(p.bzno, '\D', '', 'g') AS bzno
            FROM public.preprocessed p
            LEFT JOIN public.company_status s ON s.crno = p.crno
            WHERE s.crno IS NULL
              AND NULLIF(regexp_replace(COALESCE(p.bzno, ''), '\D', '', 'g'), '') IS NOT NULL
            ORDER BY p.crno
            LIMIT %s
            """,
            (limit,),
        )
        return [(str(crno), str(bzno)) for crno, bzno in cursor.fetchall()]


def count_pending_status(connection) -> int:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT count(*)
            FROM public.preprocessed p
            LEFT JOIN public.company_status s ON s.crno = p.crno
            WHERE s.crno IS NULL
            """
        )
        return int(cursor.fetchone()[0])


def rebuild_company_status(args: argparse.Namespace) -> bool:
    key = resolve_status_service_key(None)
    url = build_status_url(key)
    connection = connect()
    try:
        seeded = seed_missing_bzno_status(connection)
        initial_pending = count_pending_status(connection)
        print(
            f"company_status: no_bzno_seeded={seeded:,}, pending_api_rows={initial_pending:,}"
        )
        processed_batches = 0
        processed_rows = 0
        wave_size = args.status_batch_size * args.status_workers * 4

        while True:
            if (
                args.max_status_batches is not None
                and processed_batches >= args.max_status_batches
            ):
                break
            remaining_batches = None
            if args.max_status_batches is not None:
                remaining_batches = args.max_status_batches - processed_batches
            fetch_limit = wave_size
            if remaining_batches is not None:
                fetch_limit = min(fetch_limit, remaining_batches * args.status_batch_size)
            pending = pending_status_rows(connection, fetch_limit)
            if not pending:
                break
            batches = list(chunks(pending, args.status_batch_size))

            with concurrent.futures.ThreadPoolExecutor(
                max_workers=args.status_workers
            ) as executor:
                futures = [executor.submit(request_status_batch, url, batch) for batch in batches]
                failure: Exception | None = None
                for future in concurrent.futures.as_completed(futures):
                    try:
                        result_rows = future.result()
                        insert_status_rows(connection, result_rows)
                        processed_rows += len(result_rows)
                        processed_batches += 1
                        if processed_batches % 20 == 0:
                            print(
                                f"company_status progress: batches={processed_batches:,}, "
                                f"rows={processed_rows:,}/{initial_pending:,}",
                                flush=True,
                            )
                    except Exception as exc:
                        failure = exc
                if failure is not None:
                    raise failure

        remaining = count_pending_status(connection)
        print(
            f"company_status saved this run: batches={processed_batches:,}, "
            f"rows={processed_rows:,}, remaining={remaining:,}"
        )
        return remaining == 0
    finally:
        connection.close()


# 폐업자는 되돌아오지 않으므로 재확인 대상에서 제외한다.
REFRESH_ELIGIBLE_STATUSES = ("계속사업자", "휴업자", "Unknown")


def pending_refresh_rows(connection, days: int, limit: int) -> list[tuple[str, str]]:
    with connection.cursor() as cursor:
        cursor.execute(
            r"""
            SELECT p.crno,
                   regexp_replace(p.bzno, '\D', '', 'g') AS bzno
            FROM public.preprocessed p
            JOIN public.company_status s ON s.crno = p.crno
            WHERE s.status = ANY(%s)
              AND s.checked_at < CURRENT_DATE - %s
              AND NULLIF(regexp_replace(COALESCE(p.bzno, ''), '\D', '', 'g'), '') IS NOT NULL
            ORDER BY s.checked_at, p.crno
            LIMIT %s
            """,
            (list(REFRESH_ELIGIBLE_STATUSES), days, limit),
        )
        return [(str(crno), str(bzno)) for crno, bzno in cursor.fetchall()]


def count_pending_refresh(connection, days: int) -> int:
    with connection.cursor() as cursor:
        cursor.execute(
            r"""
            SELECT count(*)
            FROM public.preprocessed p
            JOIN public.company_status s ON s.crno = p.crno
            WHERE s.status = ANY(%s)
              AND s.checked_at < CURRENT_DATE - %s
              AND NULLIF(regexp_replace(COALESCE(p.bzno, ''), '\D', '', 'g'), '') IS NOT NULL
            """,
            (list(REFRESH_ELIGIBLE_STATUSES), days),
        )
        return int(cursor.fetchone()[0])


def refresh_company_status(args: argparse.Namespace) -> bool:
    """전체 재구축 없이, 오래된 계속사업자/휴업자 상태만 재확인한다."""
    key = resolve_status_service_key(None)
    url = build_status_url(key)
    connection = connect()
    try:
        initial_pending = count_pending_refresh(connection, args.refresh_days)
        print(
            f"status refresh: eligible={initial_pending:,} "
            f"(older than {args.refresh_days} days, statuses={REFRESH_ELIGIBLE_STATUSES})"
        )
        processed_batches = 0
        processed_rows = 0
        wave_size = args.status_batch_size * args.status_workers * 4

        while True:
            if (
                args.max_status_batches is not None
                and processed_batches >= args.max_status_batches
            ):
                break
            fetch_limit = wave_size
            if args.max_status_batches is not None:
                fetch_limit = min(
                    fetch_limit,
                    (args.max_status_batches - processed_batches) * args.status_batch_size,
                )
            pending = pending_refresh_rows(connection, args.refresh_days, fetch_limit)
            if not pending:
                break
            batches = list(chunks(pending, args.status_batch_size))

            with concurrent.futures.ThreadPoolExecutor(
                max_workers=args.status_workers
            ) as executor:
                futures = [executor.submit(request_status_batch, url, batch) for batch in batches]
                failure: Exception | None = None
                for future in concurrent.futures.as_completed(futures):
                    try:
                        result_rows = future.result()
                        insert_status_rows(connection, result_rows)
                        processed_rows += len(result_rows)
                        processed_batches += 1
                        if processed_batches % 20 == 0:
                            print(
                                f"status refresh progress: batches={processed_batches:,}, "
                                f"rows={processed_rows:,}/{initial_pending:,}",
                                flush=True,
                            )
                    except Exception as exc:
                        failure = exc
                if failure is not None:
                    raise failure

        remaining = count_pending_refresh(connection, args.refresh_days)
        print(
            f"status refresh saved this run: batches={processed_batches:,}, "
            f"rows={processed_rows:,}, remaining={remaining:,}"
        )
        return remaining == 0
    finally:
        connection.close()


def validate_args(args: argparse.Namespace) -> None:
    for name in ("raw_page_size", "raw_workers", "status_batch_size", "status_workers"):
        if getattr(args, name) <= 0:
            raise SystemExit(f"--{name.replace('_', '-')} must be greater than 0")
    if args.status_batch_size > 100:
        raise SystemExit("--status-batch-size cannot exceed the NTS API limit of 100")
    for name in ("max_raw_pages", "max_status_batches"):
        value = getattr(args, name)
        if value is not None and value <= 0:
            raise SystemExit(f"--{name.replace('_', '-')} must be greater than 0")
    if args.refresh_days <= 0:
        raise SystemExit("--refresh-days must be greater than 0")


def print_counts() -> None:
    connection = connect()
    try:
        with connection.cursor() as cursor:
            values = []
            for table in ("raws", "preprocessed", "profit_status", "company_status"):
                values.append(f"{table}={table_count(cursor, table):,}")
        print("final counts: " + ", ".join(values))
    finally:
        connection.close()


def main() -> int:
    args = parse_args()
    validate_args(args)
    stages = set(args.stages)

    if "raw" in stages and not rebuild_raws(args):
        return 2
    if "preprocess" in stages:
        rebuild_preprocessed(args)
    if "profit" in stages:
        rebuild_profit_status()
    if "status" in stages and not rebuild_company_status(args):
        print("company_status is incomplete; rerun the status stage to resume")
        print_counts()
        return 2
    if "refresh" in stages and not refresh_company_status(args):
        print("status refresh is incomplete; rerun the refresh stage to resume")
        print_counts()
        return 2

    print_counts()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
