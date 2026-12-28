#!/usr/bin/env python3
"""DB의 기업 목록을 읽어 수집기를 실행한다. 대시보드의 '데이터 수집' 버튼도 이것을 띄운다.

  python run_pipeline_from_db.py --dry-run                    # 대상 수와 설정만 확인
  python run_pipeline_from_db.py --limit 5 --skip-existing    # 신규 기업 5개만
  python run_pipeline_from_db.py --skip-existing              # 신규 기업 전체 (중단 후 이어하기)
  python run_pipeline_from_db.py                              # 전체 재수집

진행 상태는 <실행 폴더>/state.json, 로그는 pipeline.log에 남는다.
단계(phase): starting → selecting → crawling (→ stopping) → done | failed | stopped
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from common.config import PROJECT_ROOT, RUN_ROOT, SettingError, connect, env
from common.files import replace_text
from common.redact import proxy_label, redact
from crawling import stopping
from crawling.progress import combine
from crawling.runner import EXIT_STOPPED, PROXY_ENV
from crawling.targets import Targets

HEARTBEAT_SECONDS = 3
STOP_WAIT_SECONDS = 60

# 레인 하나는 사람인에 접속하는 IP 하나다. .env의 CRAWL_PROXIES에 쉼표로 적는다.
# 비워 두거나 direct라고 쓰면 이 컴퓨터의 IP를 쓴다.
LANE_USER_AGENTS = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:132.0) Gecko/20100101 Firefox/132.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.6 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36 Edg/129.0.0.0",
)


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class RunState:
    """state.json. 이 프로세스만 쓰고 대시보드는 읽기만 한다.

    updated_at은 살아 있다는 신호이기도 하다. 수집 중에는 몇 초마다 갱신된다.
    """

    def __init__(self, run_dir: Path, args: argparse.Namespace) -> None:
        self.path = run_dir / "state.json"
        self.data: dict[str, Any] = {
            "run_id": args.run_id,
            "phase": "starting",
            "dry_run": args.dry_run,
            "limit": args.limit,
            "skip_existing": args.skip_existing,
            "pid": os.getpid(),
            "company_count": None,
            "progress": None,
            "error": None,
            "started_at": now(),
            "finished_at": None,
        }
        self.update()

    def update(self, **fields: Any) -> None:
        self.data.update(fields, updated_at=now())
        replace_text(self.path, json.dumps(self.data, ensure_ascii=False, indent=2))

    def finish(self, phase: str, error: str | None = None) -> None:
        self.update(phase=phase, error=error, finished_at=now())


def lane_proxies() -> list[str]:
    """레인마다 쓸 프록시 주소. 빈 문자열은 직접 연결."""
    entries = [item.strip() for item in env("CRAWL_PROXIES").split(",") if item.strip()]
    for number, entry in enumerate(entries, start=1):
        try:
            address = urlsplit(entry if "://" in entry else f"http://{entry}")
            valid = bool(address.hostname) and (address.port or 1) > 0
        except ValueError:
            valid = False
        if not valid:  # 비밀번호가 들어 있을 수 있어 값은 보여주지 않는다
            raise SettingError(
                f"CRAWL_PROXIES의 {number}번째 항목을 읽을 수 없습니다. "
                "direct 또는 http://아이디:비밀번호@주소:포트 형식으로 쓰세요 (비밀번호의 특수문자는 %40처럼)"
            )
    return ["" if entry.casefold() in {"direct", "local", "none"} else entry for entry in entries] or [""]


def lane_commands(args: argparse.Namespace, proxies: list[str], run_dir: Path) -> list[list[str]]:
    commands = []
    for index in range(len(proxies)):
        command = [
            sys.executable, "-m", "crawling.runner",
            "--shard-count", str(len(proxies)),
            "--shard-index", str(index),
            "--user-agent", LANE_USER_AGENTS[index % len(LANE_USER_AGENTS)],
            "--progress-file", str(run_dir / f"progress-{index}.json"),
            "--stop-file", str(run_dir / stopping.STOP_FILE),
        ]
        if args.limit is not None:
            # 레인마다 나눠 전체 합이 --limit이 되게 한다
            share = args.limit // len(proxies) + (index < args.limit % len(proxies))
            if not share:
                continue
            command += ["--limit", str(share)]
        if args.max_crno:
            command += ["--max-crno", args.max_crno]
        elif args.skip_existing:
            command.append("--skip-existing")
        commands.append(command)
    return commands


def run_lanes(
    commands: list[list[str]],
    proxies: list[str],
    stop_file: Path,
    log: Callable[[str], None],
    on_tick: Callable[..., None],
) -> None:
    """레인을 동시에 돌리고 출력을 [laneN]을 붙여 한 로그로 모은다. 실패한 레인이 있으면 예외."""
    processes: list[subprocess.Popen[str]] = []
    last_lines: dict[int, str] = {}

    def pump(index: int, process: subprocess.Popen[str]) -> None:
        assert process.stdout is not None
        for line in process.stdout:
            if text := line.rstrip():
                last_lines[index] = text
                log(f"[lane{index}] {text}")

    readers: list[threading.Thread] = []
    try:
        for index, command in enumerate(commands):
            process = subprocess.Popen(
                command,
                cwd=PROJECT_ROOT,
                env={**os.environ, PROXY_ENV: proxies[index], "PYTHONUTF8": "1"},
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            processes.append(process)
            readers.append(threading.Thread(target=pump, args=(index, process), daemon=True))
            readers[-1].start()
        while any(process.poll() is None for process in processes):
            on_tick()
            time.sleep(HEARTBEAT_SECONDS)
    except KeyboardInterrupt:
        on_tick(phase="stopping")
        raise
    finally:
        # 중지 요청이나 예외로 빠져나갈 때 레인이 끝난 기업을 저장할 시간을 준다
        if any(process.poll() is None for process in processes):
            stopping.request(stop_file)
        deadline = time.monotonic() + STOP_WAIT_SECONDS
        for index, process in enumerate(processes):
            try:
                process.wait(timeout=max(0.1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                process.kill()
                log(f"[lane{index}] {STOP_WAIT_SECONDS}초 안에 멈추지 않아 끊었습니다. 마지막 묶음은 저장되지 않았을 수 있습니다")
        for reader in readers:
            reader.join(timeout=5)
        on_tick()

    codes = {index: process.returncode for index, process in enumerate(processes)}
    if any(code == EXIT_STOPPED for code in codes.values()):
        raise KeyboardInterrupt
    failed = [f"lane{index}: {last_lines.get(index, f'종료 코드 {code}')}" for index, code in codes.items() if code]
    if failed:
        raise RuntimeError(" / ".join(failed))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--run-id", default=datetime.now().strftime("%Y%m%d_%H%M%S"))
    parser.add_argument("--run-root", type=Path, default=RUN_ROOT)
    parser.add_argument("--limit", type=int, help="처리할 기업 수 (기본 전체)")
    parser.add_argument("--skip-existing", action="store_true", help="이미 저장된 기업은 제외")
    parser.add_argument(
        "--max-crno", default="", help="이 법인등록번호 미만만 다시 수집 (--skip-existing 무시)"
    )
    parser.add_argument("--dry-run", action="store_true", help="대상 수와 설정만 확인")
    args = parser.parse_args()
    if args.limit is not None and args.limit <= 0:
        parser.error("--limit은 0보다 커야 합니다")
    return args


def run(args: argparse.Namespace, state: RunState, run_dir: Path, log: Callable[[str], None]) -> None:
    state.update(phase="selecting")
    targets = Targets(skip_existing=args.skip_existing and not args.max_crno, max_crno=args.max_crno)
    with closing(connect("crawler", application_name="pyxis_pipeline")) as connection:
        count = targets.count(connection)
    count = min(count, args.limit or count)
    state.update(company_count=count)
    log(f"수집 대상 {count:,}개 ({targets.source}, {'신규만' if targets.skip_existing else '전체'})")
    if not count:
        log("수집할 기업이 없습니다")
        return

    proxies = lane_proxies()
    commands = lane_commands(args, proxies, run_dir)
    for index, command in enumerate(commands):
        log(f"[lane{index}] {proxy_label(proxies[index])} | {' '.join(command[1:])}")
    if args.dry_run:
        log("확인만 하고 끝냅니다 (수집·저장 안 함)")
        return

    state.update(phase="crawling", lanes=len(commands))
    files = [run_dir / f"progress-{index}.json" for index in range(len(commands))]

    def on_tick(**fields: Any) -> None:
        state.update(progress=combine(files), **fields)

    run_lanes(commands, proxies, run_dir / stopping.STOP_FILE, log, on_tick)


def main() -> int:
    args = parse_args()
    run_dir = args.run_root / args.run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / stopping.STOP_FILE).unlink(missing_ok=True)
    stopping.listen(run_dir / stopping.STOP_FILE)
    with (run_dir / "pipeline.log").open("a", encoding="utf-8") as handle:

        def log(message: str) -> None:
            line = f"[{datetime.now():%H:%M:%S}] {redact(message)}"
            handle.write(line + "\n")
            handle.flush()
            if sys.stdout.isatty():  # 터미널에서 직접 실행했을 때. 대시보드는 출력을 이 파일로 받는다
                print(line, flush=True)

        state = RunState(run_dir, args)
        try:
            run(args, state, run_dir, log)
        except KeyboardInterrupt:
            log("중지됨")
            state.finish("stopped")
            return EXIT_STOPPED
        except Exception as exc:  # noqa: BLE001 — 실패 이유를 상태 파일에 남긴다
            message = redact(f"{type(exc).__name__}: {exc}")
            log(f"실패: {message}")
            state.finish("failed", message)
            return 1
        log("끝났습니다")
        state.finish("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
