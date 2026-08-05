import argparse
import concurrent.futures
import os
import time
from pathlib import Path

import pandas as pd
import psycopg2
import requests
from psycopg2.extras import execute_values
from modules.db_config import DB_CONFIG
from modules.raw_table_ops import fetch_db_raw_snapshot


MODULE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = MODULE_DIR.parent
TMP_DIR = PROJECT_DIR / "_pipeline_tmp"

# ============================================
# 1. DB / API settings
# ============================================
DEFAULT_INPUT_JSON = "company_origin_0720_cln.json"
DEFAULT_OUTPUT_JSON = "company_origin_0720_status.json"
DEFAULT_STATUS_CACHE_JSON = str(TMP_DIR / "company_status_api_cache.json")
DEFAULT_SOURCE_TABLE = "preprocessed"
DEFAULT_BATCH_SIZE = 100
DEFAULT_MAX_WORKERS = 5


def _read_env_file(env_path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not env_path.exists():
        return values

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def resolve_status_service_key(cli_service_key: str | None) -> str:
    if cli_service_key and cli_service_key.strip():
        return cli_service_key.strip()

    module_path = Path(__file__).resolve()
    candidate_paths = [
        module_path.parents[1] / ".env",  # project/.env
        module_path.parents[2] / ".env",  # workspace root .env
    ]

    env_values: dict[str, str] = {}
    for path in candidate_paths:
        env_values.update(_read_env_file(path))

    service_key = os.environ.get("API_SERVICE_KEY") or env_values.get("API_SERVICE_KEY")
    if not service_key:
        raise RuntimeError(
            "API_SERVICE_KEY가 설정되지 않았습니다. 프로젝트 폴더의 .env에 키를 추가하세요."
        )
    return service_key


def load_input_frame(input_json: str | None, source_table: str | None) -> pd.DataFrame:
    if input_json:
        print(f"Loading input data from JSON: {input_json}")
        df = pd.read_json(input_json, orient="records", dtype=str)
        print(f"Input rows: {len(df):,}")
        return df

    if source_table:
        print(f"Loading input data from DB table: {source_table}")
        df = fetch_db_raw_snapshot(source_table)
        df = df.astype(object).where(pd.notnull(df), None)
        print(f"Input rows: {len(df):,}")
        return df

    raise ValueError("input_json 또는 source_table 중 하나는 반드시 지정해야 합니다.")


def build_status_url(service_key: str) -> str:
    return (
        "https://api.odcloud.kr/api/nts-businessman/v1/status"
        f"?serviceKey={service_key}"
    )


def check_business_status(url: str, bzno_list: list[str], max_retries: int = 3):
    payload = {"b_no": bzno_list}

    for attempt in range(max_retries):
        try:
            response = requests.post(
                url,
                json=payload,
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
                timeout=30,
            )
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as exc:
            if attempt < max_retries - 1:
                wait_time = 2 ** attempt
                print(
                    f"API request failed ({attempt + 1}/{max_retries}), retry in {wait_time}s: {exc}"
                )
                time.sleep(wait_time)
            else:
                print(
                    f"API request failed after {max_retries} retries "
                    f"(first item: {bzno_list[0] if bzno_list else 'N/A'})"
                )
                return None


def fetch_batch(url: str, bzno_batch: list[str]):
    stt_dict = {}

    result = check_business_status(url, bzno_batch, max_retries=3)
    if result is None:
        return stt_dict

    try:
        for company in result.get("data", []):
            bzno = company.get("b_no")
            stt_dict[bzno] = company.get("b_stt", "Unknown")
    except Exception as exc:
        print(f"API payload parse failed: {exc}")

    return stt_dict


def ensure_company_status(df: pd.DataFrame, service_key: str, batch_size: int, max_workers: int) -> pd.DataFrame:
    work_df = df.copy()

    # If upstream already provides status, reuse it.
    if "bzno_stt" in work_df.columns:
        work_df["bzno_stt"] = work_df["bzno_stt"].astype(str).str.strip()
        work_df.loc[work_df["bzno_stt"].isin(["", "nan", "None", "none"]), "bzno_stt"] = "Unknown"
        return work_df

    if "bzno" not in work_df.columns:
        work_df["bzno_stt"] = "Unknown"
        return work_df

    url = build_status_url(service_key)

    work_df["_bzno_query"] = work_df["bzno"].fillna("").astype(str).str.replace("-", "", regex=False).str.strip()

    mask_has_bzno = work_df["_bzno_query"] != ""
    df_to_query = work_df[mask_has_bzno].copy()
    df_skipped = work_df[~mask_has_bzno].copy()

    if len(df_to_query) == 0:
        work_df["bzno_stt"] = "NoBizNo"
        return work_df.drop(columns=["_bzno_query"])

    bzno_all = df_to_query["_bzno_query"].tolist()
    batches = [bzno_all[i:i + batch_size] for i in range(0, len(bzno_all), batch_size)]

    final_stt_dict = {}

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_batch = {executor.submit(fetch_batch, url, batch): batch for batch in batches}

        done = 0
        total = len(batches)
        for future in concurrent.futures.as_completed(future_to_batch):
            final_stt_dict.update(future.result())
            done += 1
            print(f"\rstatus batch done: {done}/{total}", end="", flush=True)

    if batches:
        print()

    df_to_query["bzno_stt"] = df_to_query["_bzno_query"].map(final_stt_dict).fillna("Unknown")
    df_skipped["bzno_stt"] = "NoBizNo"

    merged = pd.concat([df_to_query, df_skipped], ignore_index=True)
    merged = merged.drop(columns=["_bzno_query"])
    return merged


def build_company_status_df(df_status: pd.DataFrame) -> pd.DataFrame:
    if "crno" not in df_status.columns:
        raise ValueError("Input JSON must include 'crno'.")

    if "bzno_stt" not in df_status.columns:
        df_status = df_status.copy()
        df_status["bzno_stt"] = "Unknown"

    clean_df = df_status[["crno", "bzno_stt"]].copy()
    clean_df["crno"] = clean_df["crno"].astype(str).str.strip()
    clean_df["status"] = clean_df["bzno_stt"].astype(str).str.strip()

    clean_df = clean_df[
        clean_df["crno"].notna()
        & (clean_df["crno"] != "")
        & (clean_df["crno"] != "0000000000000")
    ].copy()

    clean_df.loc[clean_df["status"].isin(["", "nan", "None", "none"]), "status"] = "Unknown"

    clean_df["checked_at"] = pd.Timestamp.today().normalize().date()
    clean_df = clean_df[["crno", "status", "checked_at"]]

    clean_df = clean_df.drop_duplicates(subset=["crno"], keep="last").copy()
    clean_df = clean_df.astype(object).where(pd.notnull(clean_df), None)
    return clean_df


def upsert_company_status(clean_df: pd.DataFrame) -> bool:
    if len(clean_df) == 0:
        print("No rows to upload.")
        return True

    insert_query = """
    INSERT INTO company_status (
        "crno", status, checked_at
    ) VALUES %s
    ON CONFLICT ("crno") DO UPDATE SET
        status = EXCLUDED.status,
        checked_at = EXCLUDED.checked_at;
    """

    data_tuples = [tuple(row) for row in clean_df.to_numpy()]

    conn = psycopg2.connect(**DB_CONFIG)
    cur = conn.cursor()

    try:
        execute_values(cur, insert_query, data_tuples, page_size=1000)
        conn.commit()
        print(f"company_status update complete: {len(clean_df):,} rows")
        return True
    except KeyboardInterrupt:
        conn.rollback()
        print("Operation canceled by user.")
        return False
    except Exception as exc:
        conn.rollback()
        print(f"DB write failed (rollback): {exc}")
        return False
    finally:
        cur.close()
        conn.close()


def run_pipeline(
    input_json: str | None = None,
    status_output_json: str | None = None,
    status_cache_json: str | None = DEFAULT_STATUS_CACHE_JSON,
    source_table: str | None = None,
    service_key: str | None = None,
    batch_size: int = DEFAULT_BATCH_SIZE,
    max_workers: int = DEFAULT_MAX_WORKERS,
) -> None:
    resolved_service_key = resolve_status_service_key(service_key)
    df = load_input_frame(input_json=input_json, source_table=source_table)

    cache_path = Path(status_cache_json) if status_cache_json else None
    if cache_path and cache_path.exists():
        print(f"Loading cached API result: {cache_path}")
        df_status = pd.read_json(cache_path, orient="records", dtype=str)
    else:
        df_status = ensure_company_status(
            df,
            service_key=resolved_service_key,
            batch_size=batch_size,
            max_workers=max_workers,
        )
        if cache_path:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            df_status.to_json(cache_path, orient="records", force_ascii=False, indent=4)
            print(f"Saved API result cache: {cache_path}")

    if status_output_json:
        df_status.to_json(status_output_json, orient="records", force_ascii=False, indent=4)
        print(f"Status-enriched file saved: {status_output_json}")

    clean_df = build_company_status_df(df_status)
    print(f"Rows for company_status: {len(clean_df):,}")

    upload_ok = upsert_company_status(clean_df)
    if upload_ok and cache_path and cache_path.exists():
        cache_path.unlink()
        print(f"Removed API result cache after successful upload: {cache_path}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build/refresh company_status using company_biz_validator-style status fetch logic."
    )
    parser.add_argument("--input-json", default=DEFAULT_INPUT_JSON, help="Input JSON path")
    parser.add_argument(
        "--use-db-source",
        action="store_true",
        help="JSON 대신 DB raw 테이블에서 입력을 읽습니다.",
    )
    parser.add_argument(
        "--source-table",
        default=DEFAULT_SOURCE_TABLE,
        help="DB 입력 소스 테이블명 (--use-db-source 사용 시 적용)",
    )
    parser.add_argument(
        "--status-cache-json",
        default=DEFAULT_STATUS_CACHE_JSON,
        help="API 결과 임시 캐시 JSON 경로 (빈 문자열이면 캐시 비활성화)",
    )
    parser.add_argument("--status-output-json", default=DEFAULT_OUTPUT_JSON, help="Optional enriched JSON path")
    parser.add_argument("--service-key", default="", help="NTS API service key (미입력 시 API_SERVICE_KEY 사용)")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE, help="API request batch size")
    parser.add_argument("--max-workers", type=int, default=DEFAULT_MAX_WORKERS, help="Parallel workers")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_path = args.status_output_json.strip() if args.status_output_json else ""
    cache_path = args.status_cache_json.strip() if args.status_cache_json else ""
    input_json = None if args.use_db_source else args.input_json
    source_table = args.source_table if args.use_db_source else None
    run_pipeline(
        input_json=input_json,
        status_output_json=(output_path or None),
        status_cache_json=(cache_path or None),
        source_table=source_table,
        service_key=args.service_key,
        batch_size=args.batch_size,
        max_workers=args.max_workers,
    )


if __name__ == "__main__":
    main()
