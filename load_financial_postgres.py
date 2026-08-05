#!/usr/bin/env python3
"""Load raw financial CSV into PostgreSQL and rebuild refined summary tables.

파이프라인: 원본 CSV → financial_statements_raw
          → company_financial_summary_yearly (기업·연도별 1건, 선택 규칙의 유일한 정의처)
          → company_financial_summary_latest (yearly에서 기업별 최신 연도 추출)

usage:
  python load_financial_postgres.py                # dry run (CSV 검증만)
  python load_financial_postgres.py --apply        # raw 적재 + yearly/latest 재생성
  python load_financial_postgres.py --rebuild-only --apply
                                                   # CSV 적재 없이 기존 raw에서 재생성만
"""

from __future__ import annotations

import argparse
import csv
import os
from pathlib import Path

import psycopg2
from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_EXPORT_DIR = PROJECT_ROOT / "data" / "exports" / "financial_info"
DEFAULT_RAW_CSV = DEFAULT_EXPORT_DIR / "금융위원회_기업_재무정보.csv"
SCHEMA_SQL = PROJECT_ROOT / "database" / "financial_tables.sql"

RAW_COLUMNS = (
    "statement_type", "bas_dt", "crno", "biz_year", "fncl_dcd", "fncl_dcd_nm",
    "acit_id", "acit_nm", "enp_sale_amt", "enp_bzop_pft", "icls_pal_clc_amt",
    "enp_crtm_npf", "enp_tast_amt", "enp_tdbt_amt", "enp_tcpt_amt",
    "enp_cptl_amt", "fncl_debt_rto", "thqr_acit_amt", "crtm_acit_amt",
    "lsqt_acit_amt", "pvtr_acit_amt", "bpvtr_acit_amt", "cur_cd",
)

SUMMARY_TABLES = (
    "public.company_financial_summary_yearly",
    "public.company_financial_summary_latest",
)


def _safe_numeric(column: str) -> str:
    """숫자 형태 문자열만 NUMERIC으로, 그 외(공백/NA 등)는 NULL."""
    return (
        f"CASE WHEN btrim({column}) ~ '^[+-]?[0-9]+(\\.[0-9]+)?$' "
        f"THEN btrim({column})::numeric END"
    )


# 기업·연도별 정제 — 선택 규칙은 이 문장이 유일한 정의처다.
# (latest 테이블과 dashboard_api의 연도별 API는 이 결과를 그대로 읽기만 한다)
REBUILD_YEARLY_SQL = f"""
TRUNCATE TABLE public.company_financial_summary_yearly;
INSERT INTO public.company_financial_summary_yearly (
    crno, biz_year, bas_dt, fncl_dcd, fncl_dcd_nm,
    enp_sale_amt, enp_bzop_pft, enp_crtm_npf,
    enp_tast_amt, enp_tdbt_amt, enp_tcpt_amt,
    operating_profit_margin, fncl_debt_rto
)
SELECT crno, biz_year, bas_dt, fncl_dcd, fncl_dcd_nm,
       enp_sale_amt, enp_bzop_pft, enp_crtm_npf,
       enp_tast_amt, enp_tdbt_amt, enp_tcpt_amt,
       CASE WHEN enp_sale_amt IS NOT NULL AND enp_sale_amt <> 0
                 AND enp_bzop_pft IS NOT NULL
            THEN enp_bzop_pft / enp_sale_amt * 100 END AS operating_profit_margin,
       fncl_debt_rto
FROM (
    SELECT DISTINCT ON (t.crno, t.biz_year)
           t.crno, t.biz_year, t.bas_dt, t.fncl_dcd, t.fncl_dcd_nm,
           t.enp_sale_amt, t.enp_bzop_pft, t.enp_crtm_npf,
           t.enp_tast_amt, t.enp_tdbt_amt, t.enp_tcpt_amt, t.fncl_debt_rto
    FROM (
        SELECT id,
               btrim(crno)                    AS crno,
               btrim(biz_year)::integer       AS biz_year,
               NULLIF(btrim(bas_dt), '')      AS bas_dt,
               NULLIF(btrim(fncl_dcd), '')    AS fncl_dcd,
               NULLIF(btrim(fncl_dcd_nm), '') AS fncl_dcd_nm,
               {_safe_numeric('enp_sale_amt')} AS enp_sale_amt,
               {_safe_numeric('enp_bzop_pft')} AS enp_bzop_pft,
               {_safe_numeric('enp_crtm_npf')} AS enp_crtm_npf,
               {_safe_numeric('enp_tast_amt')} AS enp_tast_amt,
               {_safe_numeric('enp_tdbt_amt')} AS enp_tdbt_amt,
               {_safe_numeric('enp_tcpt_amt')} AS enp_tcpt_amt,
               {_safe_numeric('fncl_debt_rto')} AS fncl_debt_rto
        FROM public.financial_statements_raw
        WHERE statement_type = 'summary'
          AND crno IS NOT NULL AND btrim(crno) <> ''
          AND biz_year ~ '^[0-9]{{4}}$'
    ) t
    ORDER BY t.crno, t.biz_year,
             CASE t.fncl_dcd WHEN '110' THEN 0 WHEN '120' THEN 1 WHEN '999' THEN 2 ELSE 3 END,
             t.bas_dt DESC NULLS LAST,
             t.id DESC
) picked
WHERE picked.enp_sale_amt IS NOT NULL
   OR picked.enp_bzop_pft IS NOT NULL
   OR picked.enp_crtm_npf IS NOT NULL
   OR picked.enp_tast_amt IS NOT NULL;
"""

# latest = yearly에서 기업별 최신 연도 1건 (선택 규칙 재정의 금지 — 단순 max year)
REBUILD_LATEST_SQL = """
TRUNCATE TABLE public.company_financial_summary_latest;
INSERT INTO public.company_financial_summary_latest (
    crno, bas_dt, biz_year, fncl_dcd, fncl_dcd_nm,
    enp_sale_amt, enp_bzop_pft, enp_crtm_npf,
    enp_tast_amt, enp_tdbt_amt, enp_tcpt_amt,
    operating_profit_margin, fncl_debt_rto
)
SELECT DISTINCT ON (crno)
       crno, bas_dt, biz_year, fncl_dcd, fncl_dcd_nm,
       enp_sale_amt, enp_bzop_pft, enp_crtm_npf,
       enp_tast_amt, enp_tdbt_amt, enp_tcpt_amt,
       operating_profit_margin, fncl_debt_rto
FROM public.company_financial_summary_yearly
ORDER BY crno, biz_year DESC;
"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-csv", type=Path, default=DEFAULT_RAW_CSV)
    parser.add_argument("--apply", action="store_true", help="Write to the database.")
    parser.add_argument(
        "--rebuild-only",
        action="store_true",
        help="Skip CSV load; rebuild yearly/latest from existing raw table.",
    )
    return parser.parse_args()


def connect(*, admin: bool = False):
    load_dotenv(PROJECT_ROOT / ".env")
    password = os.getenv("POSTGRES_PASSWORD")
    if not password:
        raise RuntimeError("POSTGRES_PASSWORD is missing from .env")
    return psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "127.0.0.1"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "ax_consult"),
        user=(
            os.getenv("POSTGRES_ADMIN_USER", "postgres")
            if admin
            else os.getenv("POSTGRES_USER", "db_crawler")
        ),
        password=password,
        connect_timeout=10,
        sslmode=os.getenv("POSTGRES_SSLMODE", "disable"),
        application_name="financial_csv_loader",
    )


def csv_count(path: Path) -> int:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return sum(1 for _ in handle) - 1


def validate_header(path: Path, expected: tuple[str, ...], source_names: tuple[str, ...]) -> None:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        actual = tuple(next(csv.reader(handle)))
    if actual != source_names:
        raise ValueError(f"unexpected CSV header: {path}\nactual={actual}\nexpected={source_names}")
    if len(expected) != len(source_names):
        raise ValueError("database/source column count mismatch")


def copy_csv(cursor, table: str, columns: tuple[str, ...], path: Path) -> None:
    quoted_columns = ", ".join(columns)
    command = (
        f"COPY public.{table} ({quoted_columns}) "
        "FROM STDIN WITH (FORMAT CSV, HEADER TRUE, ENCODING 'UTF8')"
    )
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        cursor.copy_expert(command, handle)


def rebuild_summary_tables(cursor) -> tuple[int, int]:
    """raw → yearly → latest 재생성. 반환: (yearly_rows, latest_rows)."""
    print("rebuilding company_financial_summary_yearly...")
    cursor.execute(REBUILD_YEARLY_SQL)
    print("rebuilding company_financial_summary_latest...")
    cursor.execute(REBUILD_LATEST_SQL)
    for table in SUMMARY_TABLES:
        cursor.execute(f"ANALYZE {table}")
    cursor.execute("SELECT count(*) FROM public.company_financial_summary_yearly")
    yearly_rows = cursor.fetchone()[0]
    cursor.execute("SELECT count(*) FROM public.company_financial_summary_latest")
    latest_rows = cursor.fetchone()[0]
    return yearly_rows, latest_rows


def main() -> int:
    args = parse_args()

    raw_csv_rows = 0
    if not args.rebuild_only:
        for path in (args.raw_csv, SCHEMA_SQL):
            if not path.is_file():
                raise FileNotFoundError(path)
        raw_source_columns = (
            "statement_type", "basDt", "crno", "bizYear", "fnclDcd", "fnclDcdNm",
            "acitId", "acitNm", "enpSaleAmt", "enpBzopPft", "iclsPalClcAmt",
            "enpCrtmNpf", "enpTastAmt", "enpTdbtAmt", "enpTcptAmt", "enpCptlAmt",
            "fnclDebtRto", "thqrAcitAmt", "crtmAcitAmt", "lsqtAcitAmt", "pvtrAcitAmt",
            "bpvtrAcitAmt", "curCd",
        )
        validate_header(args.raw_csv, RAW_COLUMNS, raw_source_columns)
        raw_csv_rows = csv_count(args.raw_csv)
        print(f"validated: raw_csv={raw_csv_rows:,}")

    if not args.apply:
        print("dry run complete; add --apply to write to the database")
        return 0

    with connect(admin=True) as connection:
        with connection.cursor() as cursor:
            cursor.execute(SCHEMA_SQL.read_text(encoding="utf-8"))
            cursor.execute(
                "GRANT SELECT ON public.financial_statements_raw, "
                "public.company_financial_summary_yearly, "
                "public.company_financial_summary_latest TO db_crawler"
            )
            if not args.rebuild_only:
                cursor.execute(
                    "TRUNCATE TABLE public.financial_statements_raw RESTART IDENTITY"
                )
                print("loading financial_statements_raw...")
                copy_csv(cursor, "financial_statements_raw", RAW_COLUMNS, args.raw_csv)
                cursor.execute("ANALYZE public.financial_statements_raw")
                cursor.execute("SELECT count(*) FROM public.financial_statements_raw")
                raw_db_rows = cursor.fetchone()[0]
                if raw_db_rows != raw_csv_rows:
                    raise RuntimeError(
                        f"row count mismatch: raw={raw_db_rows}/{raw_csv_rows}"
                    )
                print(f"loaded: financial_statements_raw={raw_db_rows:,}")
            yearly_rows, latest_rows = rebuild_summary_tables(cursor)

    print(f"rebuilt: company_financial_summary_yearly={yearly_rows:,}")
    print(f"rebuilt: company_financial_summary_latest={latest_rows:,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
