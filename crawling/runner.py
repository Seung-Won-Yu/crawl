"""Run the bounded Saramin pipeline directly from PostgreSQL crawl targets.

실행: 프로젝트 루트에서 `python -m crawling.runner [옵션]`
(run_pipeline_from_db.py가 레인마다 이 모듈을 서브프로세스로 띄운다.)

No intermediate input CSV is created. Target companies are read from
public.crawl_targets (preprocessed 중 계속사업자·영리 기업만 통과하는 뷰;
database/crawl_targets.sql) in keyset-paginated groups, processed by bounded
workers, and written to the existing PostgreSQL-shaped payload directory.

폐업/휴업/NoBizNo까지 전부 돌려야 할 때만 --no-status-filter로
public.preprocessed 전체를 대상으로 한다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import defaultdict
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parent.parent
VENV_SITE_PACKAGES = PROJECT_ROOT / ".venv" / "Lib" / "site-packages"
if VENV_SITE_PACKAGES.exists():
    sys.path.append(str(VENV_SITE_PACKAGES))

import run_pipeline_from_db as pipeline_db
from payload import loader as postgres_loader
from payload import postgres_payload

from . import worker


DEFAULT_RUN_DIR = Path("data/pipeline_web_runs/manual/crawl")
DEFAULT_PAYLOAD_DIR = Path("data/pipeline_runs/saramin_only_full_002/postgresql_payload")

# 기본 소스는 계속사업자·영리 필터가 걸린 뷰다. 실측 기준 폐업/휴업/NoBizNo가
# 전체의 46%를 차지하고 그 구간의 수집 성공률은 0.02~3.4%에 불과했다.
DEFAULT_SOURCE = "public.crawl_targets"
UNFILTERED_SOURCE = "public.preprocessed"

BASE_WHERE = """
WHERE p.crno ~ '^[0-9]{{13}}$'
  AND p."corpNm" IS NOT NULL
  AND btrim(p."corpNm") <> ''
  AND p.crno > %s
  {skip_clause}
  {shard_clause}
  {max_crno_clause}
"""

SKIP_EXISTING = """
  AND NOT EXISTS (
      SELECT 1
      FROM public.companies AS c
      WHERE c.crno = p.crno
  )
"""

COUNT_SQL = """
SELECT count(*)
FROM (
    SELECT DISTINCT p.crno
    FROM {source} AS p
    WHERE p.crno ~ '^[0-9]{{13}}$'
      AND p."corpNm" IS NOT NULL
      AND btrim(p."corpNm") <> ''
      {skip_clause}
      {shard_clause}
      {max_crno_clause}
) AS targets
"""

# 여러 터미널(=여러 IP)이 겹치지 않게 대상을 나눈다.
# crno 끝 2자리를 shard_count로 나눈 나머지로 분배 — 실측 편차 0.06%로 균등하다.
SHARD_CLAUSE = "  AND mod(substr(p.crno, 12, 2)::int, %s) = %s"


def shard_clause(shard_count: int) -> str:
    return SHARD_CLAUSE if shard_count > 1 else ""


def shard_params(shard_count: int, shard_index: int) -> tuple:
    return (shard_count, shard_index) if shard_count > 1 else ()


# 이미 수집한 구간만 다시 돌릴 때 쓴다 (예: 특정 crno 미만을 재수집)
MAX_CRNO_CLAUSE = "  AND p.crno < %s"


def max_crno_clause(max_crno: str) -> str:
    return MAX_CRNO_CLAUSE if max_crno else ""


def max_crno_params(max_crno: str) -> tuple:
    return (max_crno,) if max_crno else ()


FETCH_SQL = """
SELECT DISTINCT ON (p.crno)
       p.crno,
       p."corpNm"                                         AS company_name,
       p."bzno"                                           AS business_number,
       btrim(concat_ws(' ', p."enpBsadr", p."enpDtadr")) AS address,
       p."enpHmpgUrl"                                     AS homepage,
       p."enpRprFnm"                                      AS owner,
       p."enpTlno"                                        AS phone,
       p."enpFxno"                                        AS fax,
       p."sicNm"                                          AS source_industry,
       p."enpMainBizNm"                                   AS source_business_overview,
       p."enpEmpeCnt"                                     AS source_employee_count,
       p."smenpYn"                                        AS source_small_company_yn
FROM {source} AS p
{where_clause}
ORDER BY p.crno
LIMIT %s
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "PostgreSQL preprocessed -> parallel Saramin crawl -> "
            "PostgreSQL-shaped COMPANIES/CONTACTS payloads."
        )
    )
    parser.add_argument("--run-dir", default=str(DEFAULT_RUN_DIR))
    parser.add_argument("--payload-dir", default=str(DEFAULT_PAYLOAD_DIR))
    parser.add_argument("--schema", default=os.getenv("POSTGRES_SCHEMA", "public"))
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--skip-existing", action="store_true")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--request-interval", type=float, default=1.0)
    parser.add_argument("--request-jitter", type=float, default=0.0)
    parser.add_argument(
        "--resolve-bizno",
        action=argparse.BooleanOptionalAction,
        default=True,
    )
    parser.add_argument("--bizno-request-interval", type=float, default=1.0)
    parser.add_argument("--group-size", type=int, default=50)
    parser.add_argument("--group-pause", type=float, default=10.0)
    parser.add_argument("--timeout", type=int, default=15)
    parser.add_argument("--homepage-timeout", type=float, default=30.0)
    parser.add_argument("--address-match-threshold", type=float, default=0.55)
    parser.add_argument("--blocked-cooldown", type=float, default=300.0)
    parser.add_argument("--resume-existing", action="store_true")
    parser.add_argument("--save-pages", action="store_true")
    parser.add_argument("--no-stage1-text", action="store_true")
    parser.add_argument(
        "--proxy",
        default="",
        help="사람인 요청에 사용할 프록시 (예: http://user:pass@host:port)",
    )
    parser.add_argument(
        "--user-agent",
        default="",
        help="사람인 요청 User-Agent 재지정 (IP마다 다르게)",
    )
    parser.add_argument(
        "--shard-count",
        type=int,
        default=1,
        help="전체를 몇 조각으로 나눌지 (터미널/IP 개수)",
    )
    parser.add_argument(
        "--shard-index",
        type=int,
        default=0,
        help="이 프로세스가 담당할 조각 번호 (0부터 shard-count-1)",
    )
    parser.add_argument(
        "--max-crno",
        default="",
        help="이 crno 미만만 수집 (이미 끝난 구간을 다시 돌릴 때)",
    )
    parser.add_argument(
        "--no-stage-files",
        action="store_true",
        help="stage1/stage2 중간 JSON을 만들지 않고 메모리로 처리 (대량 실행용)",
    )
    parser.add_argument(
        "--no-status-filter",
        action="store_true",
        help="crawl_targets 뷰(계속사업자·영리) 대신 preprocessed 전체를 대상으로 한다",
    )
    parser.add_argument("--stop-on-error", action="store_true")
    return parser


def validate_args(args: argparse.Namespace) -> None:
    if args.limit is not None and args.limit <= 0:
        raise SystemExit("--limit must be greater than 0")
    if args.workers <= 0:
        raise SystemExit("--workers must be greater than 0")
    if args.request_interval < 0 or args.request_jitter < 0:
        raise SystemExit("request interval and jitter must be 0 or greater")
    if args.bizno_request_interval < 0:
        raise SystemExit("--bizno-request-interval must be 0 or greater")
    if args.group_size <= 0 or args.group_pause < 0:
        raise SystemExit("group size must be positive and group pause must be non-negative")
    if args.timeout <= 0 or args.homepage_timeout <= 0:
        raise SystemExit("timeouts must be greater than 0")
    if not 0.0 <= args.address_match_threshold <= 1.0:
        raise SystemExit("--address-match-threshold must be between 0 and 1")
    if args.shard_count < 1:
        raise SystemExit("--shard-count must be 1 or greater")
    if not 0 <= args.shard_index < args.shard_count:
        raise SystemExit("--shard-index must be between 0 and shard-count-1")

    # process_company reuses the CSV runner's argument shape.
    args.offset = 0
    args.source = UNFILTERED_SOURCE if args.no_status_filter else DEFAULT_SOURCE
    args.input = f"postgresql://{args.source}"
    args.company = ""
    args.no_payload_files = True


def target_count(
    *,
    skip_existing: bool,
    limit: int | None,
    shard_count: int = 1,
    shard_index: int = 0,
    max_crno: str = "",
    source: str = DEFAULT_SOURCE,
) -> int:
    query = COUNT_SQL.format(
        source=source,
        skip_clause=SKIP_EXISTING if skip_existing else "",
        shard_clause=shard_clause(shard_count),
        max_crno_clause=max_crno_clause(max_crno),
    )
    connection = pipeline_db.connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                query,
                shard_params(shard_count, shard_index) + max_crno_params(max_crno),
            )
            count = int(cursor.fetchone()[0])
    finally:
        connection.close()
    return min(count, limit) if limit is not None else count


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def fetch_group(
    *,
    after_crno: str,
    size: int,
    skip_existing: bool,
    shard_count: int = 1,
    shard_index: int = 0,
    max_crno: str = "",
    source: str = DEFAULT_SOURCE,
) -> list[dict[str, str]]:
    where_clause = BASE_WHERE.format(
        skip_clause=SKIP_EXISTING if skip_existing else "",
        shard_clause=shard_clause(shard_count),
        max_crno_clause=max_crno_clause(max_crno),
    )
    query = FETCH_SQL.format(source=source, where_clause=where_clause)
    connection = pipeline_db.connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                query,
                (
                    after_crno,
                    *shard_params(shard_count, shard_index),
                    *max_crno_params(max_crno),
                    size,
                ),
            )
            records = cursor.fetchall()
    finally:
        connection.close()

    return [
        {
            "crno": _text(crno),
            "company_name": _text(company_name),
            "business_registration_number": _text(business_number),
            "registered_address": _text(address),
            "homepage": _text(homepage),
            "representative": _text(owner),
            "phone_number": _text(phone),
            "fax_number": _text(fax),
            "source_industry": _text(source_industry),
            "source_business_overview": _text(source_business_overview),
            "source_employee_count": _text(source_employee_count),
            "source_small_company_yn": _text(source_small_company_yn),
        }
        for (
            crno,
            company_name,
            business_number,
            address,
            homepage,
            owner,
            phone,
            fax,
            source_industry,
            source_business_overview,
            source_employee_count,
            source_small_company_yn,
        ) in records
    ]


def append_jsonl_rows(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            "".join(
                json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
                for row in rows
            )
        )
        handle.flush()


def existing_report_metadata(payload_dir: Path) -> dict[str, Any]:
    report_path = payload_dir / "conversion_report.json"
    try:
        value = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def main() -> int:
    args = build_parser().parse_args()
    validate_args(args)
    worker.validate_runtime()

    run_dir = Path(args.run_dir)
    payload_dir = Path(args.payload_dir)
    directories = [payload_dir / "companies", payload_dir / "contacts"]
    if not args.no_stage_files:
        directories += [run_dir / "stage1", run_dir / "stage2"]
    else:
        run_dir.mkdir(parents=True, exist_ok=True)
    for directory in directories:
        directory.mkdir(parents=True, exist_ok=True)

    validation_connection = postgres_loader.connect()
    try:
        postgres_loader.validate_schema(validation_connection, args.schema)
    finally:
        validation_connection.close()

    # 사람인 요청 User-Agent 재지정 — 요청별 headers가 세션 헤더를 덮으므로
    # 모듈 전역 REQUEST_HEADERS를 시작 시점에 바꿔야 4개 호출 지점에 모두 반영된다.
    if args.user_agent.strip():
        worker.saramin_resolver.REQUEST_HEADERS["User-Agent"] = args.user_agent.strip()

    total = target_count(
        skip_existing=args.skip_existing,
        limit=args.limit,
        shard_count=args.shard_count,
        shard_index=args.shard_index,
        max_crno=args.max_crno,
        source=args.source,
    )
    gate = worker.GlobalRequestGate(
        args.request_interval,
        args.request_jitter,
        args.blocked_cooldown,
    )
    # 비즈노는 간격을 두지 않고 워커들이 동시에 요청한다(간격 0 → 지터도 0).
    # 게이트 객체 자체는 남겨 두어 차단 응답을 받으면 쿨다운은 걸리게 한다.
    bizno_gate = worker.GlobalRequestGate(
        args.bizno_request_interval,
        args.request_jitter if args.bizno_request_interval > 0 else 0.0,
        args.blocked_cooldown,
    )
    resources = worker.WorkerResources(
        gate,
        bizno_gate,
        source_workers=args.workers * 2,
        proxy=args.proxy,
    )
    summaries: list[dict[str, Any]] = []
    processed = 0
    skipped = 0
    failed = 0
    loaded_companies = 0
    loaded_contacts = 0
    interrupted = False
    after_crno = ""
    position = 0
    group_number = 0

    print(
        f"start: source={args.source} targets={total} workers={args.workers} "
        f"request_interval={args.request_interval:g}s "
        f"resolve_bizno={args.resolve_bizno} "
        f"bizno_request_interval={args.bizno_request_interval:g}s "
        f"group_size={args.group_size} group_pause={args.group_pause:g}s "
        f"skip_existing={args.skip_existing} run_dir={run_dir}",
        flush=True,
    )

    executor = ThreadPoolExecutor(max_workers=args.workers, thread_name_prefix="saramin")
    try:
        while position < total:
            remaining = total - position
            group = fetch_group(
                after_crno=after_crno,
                size=min(args.group_size, remaining),
                skip_existing=args.skip_existing,
                shard_count=args.shard_count,
                shard_index=args.shard_index,
                source=args.source,
            )
            if not group:
                break
            after_crno = group[-1]["crno"]
            group_number += 1
            print(
                f"\n=== group {group_number}: {len(group)} companies ===",
                flush=True,
            )

            futures: list[Future[dict[str, Any]]] = []
            for row in group:
                position += 1
                futures.append(
                    executor.submit(
                        worker.process_company,
                        row,
                        position=position,
                        total=total,
                        args=args,
                        resources=resources,
                        run_dir=run_dir,
                    )
                )

            group_failed = False
            group_companies: list[dict[str, Any]] = []
            group_contacts: list[dict[str, Any]] = []
            for future in as_completed(futures):
                result = future.result()
                item_position = result["position"]
                company_name = result["company_name"]
                if result["outcome"] == "processed":
                    processed += 1
                    summaries.append(result["summary"])
                    group_companies.append(result["company_row"])
                    group_contacts.extend(result["contact_rows"])
                    print(
                        f"[{item_position}/{total}] done: {company_name} "
                        f"({result['elapsed']}s, status={result['status']})",
                        flush=True,
                    )
                elif result["outcome"] == "skipped":
                    skipped += 1
                    print(
                        f"[{item_position}/{total}] skip existing output: {company_name}",
                        flush=True,
                    )
                else:
                    failed += 1
                    group_failed = True
                    print(
                        f"[{item_position}/{total}] error: {company_name}: {result['error']}",
                        flush=True,
                    )

            if args.stop_on_error and group_failed:
                raise RuntimeError("group failed while --stop-on-error is enabled")

            if group_companies:
                postgres_loader.validate_payloads(group_companies, group_contacts)

                contacts_by_crno: dict[str, list[dict[str, Any]]] = defaultdict(list)
                for contact in group_contacts:
                    contacts_by_crno[str(contact["crno"])].append(contact)
                for company in group_companies:
                    crno = str(company["crno"])
                    postgres_payload.write_postgres_row_files(
                        payload_dir,
                        company,
                        contacts_by_crno.get(crno, []),
                    )

                load_connection = postgres_loader.connect()
                try:
                    loaded = postgres_loader.load_rows(
                        load_connection,
                        args.schema,
                        group_companies,
                        group_contacts,
                        batch_size=len(group_companies),
                    )
                finally:
                    load_connection.close()
                loaded_companies += loaded["companies"]
                loaded_contacts += loaded["contacts"]
                if args.skip_existing:
                    append_jsonl_rows(payload_dir / "companies.jsonl", group_companies)
                    append_jsonl_rows(payload_dir / "contacts.jsonl", group_contacts)
                print(
                    f"db committed: group={group_number} "
                    f"companies={loaded['companies']} contacts={loaded['contacts']}",
                    flush=True,
                )

            if position < total and args.group_pause > 0:
                print(
                    f"pause: group {group_number} completed; sleeping {args.group_pause:g}s",
                    flush=True,
                )
                time.sleep(args.group_pause)
    except KeyboardInterrupt:
        interrupted = True
        print("interrupted: waiting for active workers", flush=True)
    finally:
        executor.shutdown(wait=True, cancel_futures=True)
        resources.close()

    report_metadata = existing_report_metadata(payload_dir)
    payload_report = postgres_payload.consolidate_postgres_row_files(
        payload_dir,
        metadata={
            **report_metadata,
            "input_source": f"postgresql://{args.source}",
            "source_run_dir": str(run_dir.resolve()),
            "payload_updated_by": "crawling.runner",
            "workers": args.workers,
            "request_interval_seconds": args.request_interval,
            "group_size": args.group_size,
            "group_pause_seconds": args.group_pause,
        },
    )
    worker.append_summary(run_dir / "_summary.csv", summaries)
    print(
        "done: "
        f"processed={processed} skipped={skipped} failed={failed} "
        f"db_companies={loaded_companies} "
        f"db_contacts={loaded_contacts} "
        f"payload_companies={payload_report['companies_count']} "
        f"payload_contacts={payload_report['contacts_count']} "
        f"run_dir={run_dir}",
        flush=True,
    )
    if interrupted:
        return 130
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
