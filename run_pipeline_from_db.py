#!/usr/bin/env python3
"""DB 기업 목록 -> 병렬 사람인 파이프라인 -> PostgreSQL 적재 체인 실행기.

대시보드의 "데이터 수집" 버튼(dashboard_api.py)이 이 스크립트를 분리 프로세스로
실행한다. 진행 상태는 <run-dir>/state.json에, 전체 로그는 <run-dir>/pipeline.log에
기록되며 대시보드 status API가 이 두 파일을 읽는다.

단계:
  selecting  public.crawl_targets(계속사업자·영리 필터 뷰)에서 수집 대상을 직접 조회
  crawling   run_saramin_parallel_from_db.py
             (50개 그룹마다 companies/contacts에 직접 적재)
  done | failed | stopped

usage:
  python run_pipeline_from_db.py --dry-run                    # 연결 검증만 (크롤링/적재 안 함)
  python run_pipeline_from_db.py --limit 5 --skip-existing    # 미수집 기업 5개만
  python run_pipeline_from_db.py --skip-existing              # 미수집 기업 전체
  python run_pipeline_from_db.py                              # preprocessed 전체 재수집
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

import psycopg2
from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_RUN_ROOT = PROJECT_ROOT / "data" / "pipeline_web_runs"
CANONICAL_PAYLOAD_DIR = (
    PROJECT_ROOT / "data" / "pipeline_runs" / "saramin_only_full_002" / "postgresql_payload"
)
# run_saramin_parallel_from_db.py의 기본 소스(crawl_targets 뷰)와 같은 대상을 센다.
TARGET_SOURCE = "public.crawl_targets"
TARGET_COUNT_SQL = """
SELECT count(*)
FROM (
    SELECT DISTINCT p.crno
    FROM {source} AS p
    WHERE p.crno ~ '^[0-9]{{13}}$'
      AND p."corpNm" IS NOT NULL
      AND btrim(p."corpNm") <> ''
      {skip_clause}
      {max_crno_clause}
) AS targets
"""

# 이미 companies에 적재된 기업은 건너뛴다 → 버튼을 누를 때마다 신규분만 진행
SKIP_EXISTING_CLAUSE = (
    "AND NOT EXISTS (SELECT 1 FROM public.companies AS c WHERE c.crno = p.crno)"
)


def connect() -> psycopg2.extensions.connection:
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
        application_name="pipeline_web_runner",
    )


class RunState:
    """state.json 단일 작성자. 대시보드 status API는 읽기만 한다."""

    def __init__(
        self,
        run_dir: Path,
        run_id: str,
        *,
        dry_run: bool,
        limit: int | None,
        skip_existing: bool,
    ):
        self.path = run_dir / "state.json"
        self.data: dict = {
            "run_id": run_id,
            "phase": "starting",
            "dry_run": dry_run,
            "limit": limit,
            "skip_existing": skip_existing,
            "pid": os.getpid(),
            "company_count": None,
            "error": None,
            "started_at": datetime.now().isoformat(timespec="seconds"),
            "updated_at": None,
            "finished_at": None,
        }
        self.save()

    def update(self, **fields) -> None:
        self.data.update(fields)
        self.data["updated_at"] = datetime.now().isoformat(timespec="seconds")
        self.save()

    def save(self) -> None:
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        temporary.replace(self.path)


def count_companies(limit: int | None, skip_existing: bool, max_crno: str = "") -> int:
    query = TARGET_COUNT_SQL.format(
        source=TARGET_SOURCE,
        skip_clause=SKIP_EXISTING_CLAUSE if skip_existing else "",
        max_crno_clause="AND p.crno < %s" if max_crno else "",
    )
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(query, (max_crno,) if max_crno else ())
            count = int(cursor.fetchone()[0])
    finally:
        connection.close()
    return min(count, limit) if limit is not None else count


# ── 크롤링 레인 ──────────────────────────────────────────────────────────
# 레인 하나 = 출구 IP 하나. 노트북 IP(direct)도 하나의 레인으로 쓴다.
# .env의 CRAWL_PROXIES에 쉼표로 나열한다. 예:
#   CRAWL_PROXIES=direct,http://user:pass@proxy.example.com:8080
# 값이 없으면 기존처럼 노트북 IP 한 레인으로만 돈다.
LANE_USER_AGENTS = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:132.0) Gecko/20100101 Firefox/132.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.6 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36 Edg/129.0.0.0",
)


def mask_proxy(value: str) -> str:
    """로그에 비밀번호가 남지 않도록 자격증명을 가린다."""
    if not value:
        return "direct"
    tail = value.rsplit("@", 1)[-1]
    return tail or "proxy"


def crawl_lanes() -> list[dict[str, str]]:
    load_dotenv(PROJECT_ROOT / ".env")
    raw = (os.getenv("CRAWL_PROXIES") or "").strip()
    entries = [item.strip() for item in raw.split(",")] if raw else [""]
    entries = [item for item in entries if item != ""] or [""]
    lanes: list[dict[str, str]] = []
    for index, entry in enumerate(entries):
        proxy = "" if entry.casefold() in {"direct", "local", "none"} else entry
        lanes.append({"proxy": proxy, "user_agent": LANE_USER_AGENTS[index % len(LANE_USER_AGENTS)]})
    return lanes


def run_lanes(commands: list[list[str]], log, log_handle) -> None:
    """레인들을 동시에 띄우고, 각 레인의 출력을 [lane N] 접두어로 합쳐 기록한다."""
    processes: list[subprocess.Popen] = []
    readers: list[threading.Thread] = []

    def pump(index: int, process: subprocess.Popen) -> None:
        assert process.stdout is not None
        for line in process.stdout:
            text = line.rstrip()
            if text:
                log(f"[lane{index}] {text}")

    try:
        for index, command in enumerate(commands):
            log(f"[lane{index}] start: " + " ".join(mask_proxy(p) if p.startswith("http") and "@" in p else p for p in command))
            log_handle.flush()
            process = subprocess.Popen(
                command,
                cwd=PROJECT_ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
            processes.append(process)
            thread = threading.Thread(target=pump, args=(index, process), daemon=True)
            thread.start()
            readers.append(thread)

        failures: list[str] = []
        for index, process in enumerate(processes):
            code = process.wait()
            readers[index].join(timeout=30)
            log(f"[lane{index}] exited with code {code}")
            if code != 0:
                failures.append(f"lane{index}={code}")
        if failures:
            raise RuntimeError("crawl lane failed: " + ", ".join(failures))
    finally:
        # 부모가 죽거나 예외로 빠져나갈 때 남은 레인을 정리한다
        for process in processes:
            if process.poll() is None:
                process.terminate()


def run_step(name: str, command: list[str], log, log_handle) -> None:
    log(f"[{name}] {' '.join(command)}")
    log_handle.flush()
    result = subprocess.run(
        command, cwd=PROJECT_ROOT, stdout=log_handle, stderr=subprocess.STDOUT
    )
    if result.returncode != 0:
        raise RuntimeError(f"{name} exited with code {result.returncode}")
    log(f"[{name}] completed")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", default=datetime.now().strftime("%Y%m%d_%H%M%S"))
    parser.add_argument("--run-root", type=Path, default=DEFAULT_RUN_ROOT)
    parser.add_argument("--limit", type=int, default=None, help="처리할 기업 수 제한 (기본 전체)")
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="이미 public.companies에 있는 crno는 제외하고 신규 기업만 수집",
    )
    parser.add_argument(
        "--max-crno",
        default="",
        help="이 crno 미만만 수집 — 이미 끝난 구간 재수집용 (skip-existing 무시)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="DB 대상 조회와 명령 구성까지만 검증하고 크롤링/적재는 실행하지 않음",
    )
    args = parser.parse_args()

    run_dir = args.run_root / args.run_id
    crawl_dir = run_dir / "crawl"
    run_dir.mkdir(parents=True, exist_ok=True)
    log_path = run_dir / "pipeline.log"

    with log_path.open("a", encoding="utf-8") as log_handle:
        def log(message: str) -> None:
            line = f"[{datetime.now().strftime('%H:%M:%S')}] {message}"
            log_handle.write(line + "\n")
            log_handle.flush()

        state = RunState(
            run_dir,
            args.run_id,
            dry_run=args.dry_run,
            limit=args.limit,
            skip_existing=args.skip_existing,
        )
        log(
            f"run {args.run_id} started (dry_run={args.dry_run}, limit={args.limit}, "
            f"skip_existing={args.skip_existing})"
        )

        try:
            state.update(phase="selecting")
            count = count_companies(args.limit, args.skip_existing, args.max_crno)
            state.update(company_count=count)
            scope = (
                f"재수집(crno < {args.max_crno})" if args.max_crno
                else ("신규분만" if args.skip_existing else "전체")
            )
            log(f"selected {count:,} companies directly from {TARGET_SOURCE} ({scope})")
            if count == 0:
                if args.skip_existing:
                    # 신규분이 없는 것은 정상 종료 (모두 수집 완료 상태)
                    log("신규 수집 대상이 없습니다 — 모든 기업이 이미 적재되어 있습니다")
                    state.update(
                        phase="done",
                        finished_at=datetime.now().isoformat(timespec="seconds"),
                    )
                    return 0
                raise RuntimeError("no companies exported from DB")

            lanes = crawl_lanes()
            commands: list[list[str]] = []
            for index, lane in enumerate(lanes):
                command = [
                    sys.executable, "-m", "crawling.runner",
                    "--run-dir", str(crawl_dir / f"lane{index}"),
                    "--payload-dir", str(CANONICAL_PAYLOAD_DIR),
                    "--workers", "6",
                    "--request-interval", "1.0",
                    "--request-jitter", "0.2",
                    "--resolve-bizno",
                    # 비즈노는 간격 없이 동시 처리 (사람인만 1초 간격 유지)
                    "--bizno-request-interval", "0",
                    "--group-size", "50",
                    "--group-pause", "10",
                    # 홈페이지 응답 대기 상한 (후보 URL 전체 합산 기준)
                    "--homepage-timeout", "10",
                    "--blocked-cooldown", "300",
                    "--no-stage-files",
                    "--resume-existing",
                    "--shard-count", str(len(lanes)),
                    "--shard-index", str(index),
                    "--user-agent", lane["user_agent"],
                ]
                if lane["proxy"]:
                    command += ["--proxy", lane["proxy"]]
                if args.limit is not None:
                    # 레인마다 나눠 담아 전체 합이 --limit이 되게 한다
                    share = args.limit // len(lanes) + (1 if index < args.limit % len(lanes) else 0)
                    if share <= 0:
                        continue
                    command += ["--limit", str(share)]
                if args.max_crno:
                    command += ["--max-crno", args.max_crno]
                elif args.skip_existing:
                    command.append("--skip-existing")
                commands.append(command)

            log(f"lanes={len(commands)} " + " | ".join(
                f"lane{i}={'proxy ' + mask_proxy(l['proxy']) if l['proxy'] else 'direct(local IP)'}"
                for i, l in enumerate(lanes[:len(commands)])
            ))
            if args.dry_run:
                for i, command in enumerate(commands):
                    log(f"[dry-run] lane{i} command: " + " ".join(command))
                log("[dry-run] skipping crawl/direct DB load - DB query and wiring verified")
                state.update(
                    phase="done",
                    finished_at=datetime.now().isoformat(timespec="seconds"),
                )
                return 0

            state.update(phase="crawling", lanes=len(commands))
            run_lanes(commands, log, log_handle)

            state.update(
                phase="done",
                finished_at=datetime.now().isoformat(timespec="seconds"),
            )
            log("pipeline finished - data was committed per group; dashboard refreshes within 30s")
            return 0
        except Exception as exc:  # noqa: BLE001 — 상태 파일에 실패 사유를 남긴다
            state.update(
                phase="failed",
                error=f"{type(exc).__name__}: {exc}",
                finished_at=datetime.now().isoformat(timespec="seconds"),
            )
            log(f"FAILED: {type(exc).__name__}: {exc}")
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
