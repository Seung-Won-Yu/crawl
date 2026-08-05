from __future__ import annotations

import argparse
import json
import math
import os
import time
from datetime import datetime
from pathlib import Path

import requests

# ==========================================
# 실행 방법
# ==========================================
# 1) 기본 실행 (.env 또는 시스템 환경변수 API_SERVICE_KEY 사용)
#    python ax_DB_uploader/raws_json_maker.py
#
# 2) 서비스키 직접 전달
#    python ax_DB_uploader/raws_json_maker.py --service-key YOUR_KEY
#
# 3) 출력 파일 지정
#    python ax_DB_uploader/raws_json_maker.py --output-json company_origin_0723.json
#
# 4) 진행상황 출력 간격/페이지 크기 조정
#    python ax_DB_uploader/raws_json_maker.py --progress-every 50 --num-of-rows 1000
# ==========================================

# 2026-08 기준 이 엔드포인트는 http 요청에 read timeout으로 응답하지 않는다 — https 필수.
DEFAULT_URL = "https://apis.data.go.kr/1160100/service/GetCorpBasicInfoService_V2/getCorpOutline_V2"
DEFAULT_NUM_ROWS = 1000
DEFAULT_MAX_RETRIES = 5
DEFAULT_PROGRESS_EVERY = 100
BASE_DIR = Path(__file__).resolve().parent
TMP_DIR = BASE_DIR / "_pipeline_tmp"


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


def resolve_service_key(cli_service_key: str | None) -> str:
    if cli_service_key and cli_service_key.strip():
        return cli_service_key.strip()

    env_values: dict[str, str] = {}
    for path in [BASE_DIR / ".env", BASE_DIR.parent / ".env"]:
        env_values.update(_read_env_file(path))

    service_key = os.environ.get("API_SERVICE_KEY") or env_values.get("API_SERVICE_KEY")
    if not service_key:
        raise RuntimeError(
            "금융위원회 API 키가 없습니다. --service-key를 전달하거나 "
            "API_SERVICE_KEY를 설정하세요."
        )
    return service_key


def get_page(url: str, service_key: str, page: int, num_of_rows: int, max_retries: int) -> dict:
    params = {
        "serviceKey": service_key,
        "pageNo": page,
        "numOfRows": num_of_rows,
        "resultType": "json",
    }

    for attempt in range(max_retries):
        try:
            response = requests.get(url, params=params, timeout=60)
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as exc:
            if attempt < max_retries - 1:
                wait_time = 2 ** attempt
                print(f"{page}페이지 실패 (시도 {attempt + 1}/{max_retries}): {exc}")
                time.sleep(wait_time)
            else:
                raise RuntimeError(f"{page}페이지 요청 실패: {exc}") from exc


def extract_items(payload: dict) -> list[dict]:
    try:
        items = payload["response"]["body"]["items"]["item"]
    except KeyError:
        return []

    if isinstance(items, list):
        return items
    if isinstance(items, dict):
        return [items]
    return []


def fetch_all_companies(
    url: str,
    service_key: str,
    num_of_rows: int,
    max_retries: int,
    progress_every: int,
) -> list[dict]:
    first_page = get_page(url, service_key, page=1, num_of_rows=num_of_rows, max_retries=max_retries)

    try:
        total_count = int(first_page["response"]["body"]["totalCount"])
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError("API 응답에서 totalCount를 읽지 못했습니다.") from exc

    if total_count == 0:
        print("검색 결과가 없습니다.")
        return []

    total_pages = math.ceil(total_count / num_of_rows)
    print(f"총 {total_count:,}건")
    print(f"총 {total_pages:,}페이지 조회 시작...")

    def show_progress(page_no: int) -> None:
        print(
            f"\r{page_no}/{total_pages} 페이지 수집 중... (현재 누적: {len(companies):,}개)",
            end="",
            flush=True,
        )

    companies: list[dict] = []

    first_items = extract_items(first_page)
    companies.extend(first_items)
    if progress_every > 0 and (1 % progress_every == 0 or 1 == total_pages):
        show_progress(1)

    for page in range(2, total_pages + 1):
        payload = get_page(url, service_key, page=page, num_of_rows=num_of_rows, max_retries=max_retries)
        companies.extend(extract_items(payload))

        if progress_every > 0 and (page % progress_every == 0 or page == total_pages):
            show_progress(page)

    if progress_every > 0:
        print()

    print(f"\n데이터 수집 완료! 총 수집된 기업 수: {len(companies):,}")
    return companies


def generate_raws_json(
    output_json: str,
    service_key: str | None = None,
    url: str = DEFAULT_URL,
    num_of_rows: int = DEFAULT_NUM_ROWS,
    max_retries: int = DEFAULT_MAX_RETRIES,
    progress_every: int = DEFAULT_PROGRESS_EVERY,
) -> Path:
    resolved_service_key = resolve_service_key(service_key)

    companies = fetch_all_companies(
        url=url,
        service_key=resolved_service_key,
        num_of_rows=num_of_rows,
        max_retries=max_retries,
        progress_every=progress_every,
    )

    output_path = Path(output_json)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as file:
        json.dump(companies, file, ensure_ascii=False, indent=4)

    print(f"JSON 저장 완료: {output_path}")
    return output_path


def parse_args() -> argparse.Namespace:
    today = datetime.now().strftime("%m%d")
    parser = argparse.ArgumentParser(
        description="raws 적재용 기업 원천 JSON 생성 스크립트"
    )
    parser.add_argument(
        "--service-key",
        default="",
        help="공공데이터 API 서비스키 (미입력 시 API_SERVICE_KEY 사용)",
    )
    parser.add_argument("--url", default=DEFAULT_URL, help="기업 기본정보 API URL")
    parser.add_argument("--num-of-rows", type=int, default=DEFAULT_NUM_ROWS, help="페이지당 조회 건수")
    parser.add_argument("--max-retries", type=int, default=DEFAULT_MAX_RETRIES, help="페이지 요청 재시도 횟수")
    parser.add_argument(
        "--progress-every",
        type=int,
        default=DEFAULT_PROGRESS_EVERY,
        help="진행상황 출력 간격(페이지 단위). 0 이하이면 출력 안 함",
    )
    parser.add_argument(
        "--output-json",
        default=str(TMP_DIR / f"company_raws_{today}.json"),
        help="생성할 raws 입력 JSON 파일 경로",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    generate_raws_json(
        output_json=args.output_json,
        service_key=args.service_key,
        url=args.url,
        num_of_rows=args.num_of_rows,
        max_retries=args.max_retries,
        progress_every=args.progress_every,
    )


if __name__ == "__main__":
    main()
