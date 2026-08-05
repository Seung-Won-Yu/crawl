from __future__ import annotations

import pandas as pd
import psycopg2
from psycopg2.extras import execute_values

from modules.db_config import DB_CONFIG


def quote_ident(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def get_table_columns(cur, table_name: str) -> list[str]:
    cur.execute(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = current_schema()
          AND table_name = %s
        ORDER BY ordinal_position
        """,
        (table_name,),
    )
    return [row[0] for row in cur.fetchall()]


def fetch_db_raw_snapshot(table_name: str) -> pd.DataFrame:
    conn = psycopg2.connect(**DB_CONFIG)
    try:
        query = f"SELECT * FROM {quote_ident(table_name)}"
        return pd.read_sql_query(query, conn)
    finally:
        conn.close()


def has_any_raw_rows(table_name: str) -> bool:
    conn = psycopg2.connect(**DB_CONFIG)
    cur = conn.cursor()
    try:
        query = f"SELECT EXISTS (SELECT 1 FROM {quote_ident(table_name)} LIMIT 1)"
        cur.execute(query)
        return bool(cur.fetchone()[0])
    finally:
        cur.close()
        conn.close()


def replace_db_raw_table(table_name: str, new_raw_df: pd.DataFrame) -> None:
    conn = psycopg2.connect(**DB_CONFIG)
    cur = conn.cursor()

    try:
        db_cols = get_table_columns(cur, table_name)
        if not db_cols:
            raise RuntimeError(f"{table_name} 테이블 컬럼 정보를 찾지 못했습니다.")

        insert_cols = [col for col in new_raw_df.columns if col in db_cols]
        if not insert_cols:
            raise RuntimeError("신규 raw에서 DB 적재 가능한 컬럼을 찾지 못했습니다.")

        upload_df = new_raw_df[insert_cols].copy()
        upload_df = upload_df.astype(object).where(pd.notnull(upload_df), None)

        cur.execute(f"DELETE FROM {quote_ident(table_name)}")

        db_columns = ", ".join(quote_ident(col) for col in insert_cols)
        insert_query = f"""
        INSERT INTO {quote_ident(table_name)} (
            {db_columns}
        ) VALUES %s
        """

        data_tuples = [tuple(row) for row in upload_df.to_numpy()]
        if data_tuples:
            execute_values(cur, insert_query, data_tuples, page_size=1000)

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


def replace_db_raws_table(table_name: str, new_raw_df: pd.DataFrame) -> None:
    conn = psycopg2.connect(**DB_CONFIG)
    cur = conn.cursor()

    try:
        db_cols = get_table_columns(cur, table_name)
        if not db_cols:
            raise RuntimeError(f"{table_name} 테이블 컬럼 정보를 찾지 못했습니다.")

        upload_df = new_raw_df.copy()

        # raws 정책: verified_at은 사용하지 않고, id는 DB에서 자동 생성되도록 제외
        drop_cols = [col for col in ["verified_at", "id"] if col in upload_df.columns]
        if drop_cols:
            upload_df = upload_df.drop(columns=drop_cols)

        # raws 정책: fstOpegDt/lastOpegDt만 날짜, 나머지는 text로 정규화
        date_cols = [col for col in ["fstOpegDt", "lastOpegDt"] if col in upload_df.columns]
        for col in date_cols:
            upload_df[col] = pd.to_datetime(upload_df[col], errors="coerce", format="mixed").dt.date

        non_date_cols = [col for col in upload_df.columns if col not in date_cols]
        for col in non_date_cols:
            upload_df[col] = upload_df[col].map(
                lambda value: value.strip() if isinstance(value, str) else (str(value) if value is not None else None)
            )

        upload_df = upload_df.astype(object).where(pd.notnull(upload_df), None)

        insert_cols = [col for col in upload_df.columns if col in db_cols and col != "id"]
        if not insert_cols:
            raise RuntimeError("raws 테이블 적재 가능한 컬럼을 찾지 못했습니다.")

        upload_df = upload_df[insert_cols].copy()

        cur.execute(f"DELETE FROM {quote_ident(table_name)}")

        db_columns = ", ".join(quote_ident(col) for col in insert_cols)
        insert_query = f"""
        INSERT INTO {quote_ident(table_name)} (
            {db_columns}
        ) VALUES %s
        """

        data_tuples = [tuple(row) for row in upload_df.to_numpy()]
        if data_tuples:
            execute_values(cur, insert_query, data_tuples, page_size=1000)

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()
