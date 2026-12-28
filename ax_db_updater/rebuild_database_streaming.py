#!/usr/bin/env python3
"""공공데이터로 raws → preprocessed → profit_status → company_status를 다시 만든다.

전체 자료를 메모리에 올리지 않고 페이지·묶음 단위로 저장하므로, 중간에 끊겨도 같은 명령을
다시 실행하면 남은 부분부터 이어진다. 전처리와 영리 판정 SQL은 preprocess_sql.py에 있다.
"""

from __future__ import annotations

import argparse
import math
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Iterable

from psycopg2 import sql
from psycopg2.extras import execute_values

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ax_db_updater import preprocess_sql, public_api
from common import config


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
    parser.add_argument("--status-batch-size", type=int, default=public_api.STATUS_BATCH_LIMIT)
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
    return config.connect("uploader", application_name="public_data_rebuild")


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
    key = config.service_key()

    def fetch(page: int):
        return public_api.fetch_page(public_api.COMPANY_URL, key, page, args.raw_page_size)

    connection = connect()
    try:
        if args.restart_raw:
            reset_staging(connection)
        ensure_staging(connection)
        pages, total_count, saved_page_size, _, _ = staging_state(connection)

        fetched_this_run = 0
        if not pages:
            _, total_count, items = fetch(1)
            insert_raw_page(connection, 1, args.raw_page_size, total_count, items)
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
            missing_pages = missing_pages[: max(args.max_raw_pages - fetched_this_run, 0)]

        print(
            f"raw rebuild: total={total_count:,}, pages={total_pages:,}, "
            f"already_done={len(pages):,}, fetching_now={len(missing_pages):,}"
        )
        results = public_api.run_bounded(fetch, missing_pages, args.raw_workers)
        for completed, (page, response_total, items) in enumerate(results, start=1):
            if response_total != total_count:
                raise RuntimeError(
                    f"page {page}: 받는 도중 전체 건수가 {total_count:,}에서 {response_total:,}(으)로 "
                    "바뀌었습니다. --restart-raw로 처음부터 다시 받으세요."
                )
            insert_raw_page(connection, page, args.raw_page_size, total_count, items)
            if completed % 10 == 0 or completed == len(missing_pages):
                print(f"raw progress: {len(pages) + completed:,}/{total_pages:,} pages", flush=True)

        pages, _, _, staging_rows, recorded_rows = staging_state(connection)
        if len(pages) != total_pages or staging_rows != total_count:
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


def ensure_preprocessed_extra_columns(cursor) -> None:
    # DDL은 테이블 소유주(postgres)만 가능하므로, 없을 때만 시도한다.
    # 컬럼이 이미 있으면(정상 상태) db_uploader 권한으로도 그냥 지나간다.
    cursor.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = 'preprocessed'"
    )
    existing = {row[0] for row in cursor.fetchall()}
    missing = [item for item in preprocess_sql.PREPROCESSED_EXTRA_COLUMNS if item[0] not in existing]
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


def report_preprocess_quality(connection) -> None:
    """전처리에서 무엇이 얼마나 버려졌는지 남긴다 — 조용한 NULL 손실 방지용."""
    with connection.cursor() as cursor:
        for label, query in preprocess_sql.QUALITY_REPORT_QUERIES:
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
            cursor.execute(preprocess_sql.PREPROCESS_SQL)
            inserted = cursor.rowcount
            restored = 0
            cursor.execute("SELECT to_regclass('public._company_status_prev')")
            if cursor.fetchone()[0] is not None:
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


def rebuild_profit_status() -> int:
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(preprocess_sql.PROFIT_SQL)
            inserted = cursor.rowcount
        connection.commit()
        print(f"profit_status rebuild complete: {inserted:,} rows")
        return inserted
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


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
            r"""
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
            r"""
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


def update_statuses(
    connection,
    args: argparse.Namespace,
    *,
    label: str,
    next_rows: Callable[[int], list[tuple[str, str]]],
    total: int,
) -> None:
    """next_rows가 비거나 --max-status-batches에 닿을 때까지 국세청 상태를 받아 저장한다."""
    key = config.service_key()
    limit = args.max_status_batches
    batches_done = rows_done = 0
    while limit is None or batches_done < limit:
        batch_count = args.status_workers * 4
        if limit is not None:
            batch_count = min(batch_count, limit - batches_done)
        pending = next_rows(batch_count * args.status_batch_size)
        if not pending:
            break
        results = public_api.run_bounded(
            lambda batch: public_api.fetch_business_status(batch, key),
            chunks(pending, args.status_batch_size),
            args.status_workers,
        )
        for rows in results:
            insert_status_rows(connection, rows)
            batches_done += 1
            rows_done += len(rows)
            if batches_done % 20 == 0:
                print(f"{label} progress: batches={batches_done:,}, rows={rows_done:,}/{total:,}", flush=True)
    print(f"{label} saved this run: batches={batches_done:,}, rows={rows_done:,}")


def rebuild_company_status(args: argparse.Namespace) -> bool:
    connection = connect()
    try:
        seeded = seed_missing_bzno_status(connection)
        total = count_pending_status(connection)
        print(f"company_status: no_bzno_seeded={seeded:,}, pending_api_rows={total:,}")
        update_statuses(
            connection,
            args,
            label="company_status",
            next_rows=lambda limit: pending_status_rows(connection, limit),
            total=total,
        )
        remaining = count_pending_status(connection)
        print(f"company_status remaining={remaining:,}")
        return remaining == 0
    finally:
        connection.close()


def refresh_company_status(args: argparse.Namespace) -> bool:
    """전체 재구축 없이, 오래된 계속사업자/휴업자 상태만 재확인한다."""
    connection = connect()
    try:
        total = count_pending_refresh(connection, args.refresh_days)
        print(
            f"status refresh: eligible={total:,} "
            f"(older than {args.refresh_days} days, statuses={REFRESH_ELIGIBLE_STATUSES})"
        )
        update_statuses(
            connection,
            args,
            label="status refresh",
            next_rows=lambda limit: pending_refresh_rows(connection, args.refresh_days, limit),
            total=total,
        )
        remaining = count_pending_refresh(connection, args.refresh_days)
        print(f"status refresh remaining={remaining:,}")
        return remaining == 0
    finally:
        connection.close()


def validate_args(args: argparse.Namespace) -> None:
    for name in ("raw_page_size", "raw_workers", "status_batch_size", "status_workers"):
        if getattr(args, name) <= 0:
            raise SystemExit(f"--{name.replace('_', '-')} must be greater than 0")
    if args.status_batch_size > public_api.STATUS_BATCH_LIMIT:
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
