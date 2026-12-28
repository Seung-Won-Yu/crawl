"""자료 준비 한 단계를 끝까지 실행한다. 대시보드 '연결 설정'의 실행 버튼이 이것을 띄운다.

  python -m dashboard.prepare database     # DB·계정·테이블 만들기 (있는 자료는 그대로 둔다)
  python -m dashboard.prepare companies    # 기업 목록과 영업 상태 받기
  python -m dashboard.prepare finance      # 재무를 받아 DB에 넣기

단계는 명령 몇 개로 이루어진다. 실패하거나 멈췄다가 다시 실행하면 끝난 명령은 건너뛴다(--skip).
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from common.config import PROJECT_ROOT, RUN_ROOT, database_label
from common.run_state import Log, RunFailed, RunState, record_run

HEARTBEAT_SECONDS = 2
STOP_WAIT_SECONDS = 10
REBUILD = "ax_db_updater/rebuild_database_streaming.py"


@dataclass(frozen=True)
class Step:
    label: str
    commands: tuple[tuple[str, tuple[str, ...]], ...]  # (화면에 보일 이름, 실행할 것)


STEPS = {
    "database": Step(
        "DB 준비",
        (
            ("DB·계정·테이블 만들기", ("restore_local_database.py", "--apply")),
            ("목록 필터 맞추기", ("-m", "dashboard.facets", "--full")),
        ),
    ),
    "companies": Step(
        "기업 목록 받기",
        (
            ("기업 목록 받기", (REBUILD, "--stages", "raw")),
            ("목록 정리", (REBUILD, "--stages", "preprocess", "profit")),
            ("영업 상태 확인", (REBUILD, "--stages", "status", "refresh")),
        ),
    ),
    "finance": Step(
        "재무 받기",
        (
            ("재무 받기", ("ax_db_updater/download_financial_info_csv.py",)),
            ("DB에 넣기", ("load_financial_postgres.py", "--apply")),
        ),
    ),
}

# 하위 명령이 내는 진행 줄: "진행: 기업 목록 받기 120/1,280쪽"
PROGRESS_RE = re.compile(r"진행: (?P<label>.+) (?P<done>[\d,]+)/(?P<total>[\d,]+)\D*")
# 파이썬 오류의 마지막 줄: "ax_db_updater.public_api.PublicApiError: 이유"
ERROR_RE = re.compile(r"(?:\w+\.)*[A-Z]+[a-z]\w*: (?P<reason>.+)")


def number(text: str) -> int:
    return int(text.replace(",", ""))


def failure_reason(lines: list[str], code: int) -> str:
    for line in reversed(lines):
        if match := ERROR_RE.fullmatch(line):
            return match["reason"]
    return lines[-1] if lines else f"종료 코드 {code}"


def run_command(arguments: list[str], state: RunState, log: Log) -> None:
    process = subprocess.Popen(
        [sys.executable, *arguments],
        cwd=PROJECT_ROOT,
        env={**os.environ, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    lines: list[str] = []
    progress: dict[str, dict | None] = {"progress": None}

    def pump() -> None:
        assert process.stdout is not None
        with process.stdout as output:
            for line in output:
                text = line.rstrip()
                if not text:
                    continue
                if match := PROGRESS_RE.fullmatch(text):
                    done, total = number(match["done"]), number(match["total"])
                    progress["progress"] = {"label": match["label"], "done": done, "total": total}
                lines.append(text)
                del lines[:-50]
                log(text)

    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    try:
        while True:
            state.update(**progress)
            try:
                process.wait(timeout=HEARTBEAT_SECONDS)
                break
            except subprocess.TimeoutExpired:
                pass
    except KeyboardInterrupt:
        state.update(phase="stopping")
        raise
    finally:
        # 하위 명령은 한 쪽·한 묶음마다 저장하므로 바로 끊어도 받은 만큼은 남는다
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=STOP_WAIT_SECONDS)
            except subprocess.TimeoutExpired:
                process.kill()
        reader.join(timeout=5)
    if process.returncode:
        raise RunFailed(failure_reason(lines, process.returncode))


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("step", choices=STEPS)
    parser.add_argument("--skip", type=int, default=0, help="이미 끝난 앞쪽 명령 수")
    parser.add_argument(
        "--reset-passwords", action="store_true", help="database: 이미 있는 계정의 비밀번호도 .env 값으로 바꾼다"
    )
    parser.add_argument("--run-id", default=datetime.now().strftime("%Y%m%d_%H%M%S"))
    parser.add_argument("--run-root", type=Path, default=RUN_ROOT)
    args = parser.parse_args()
    step = STEPS[args.step]

    def work(state: RunState, log: Log) -> None:
        for index, (label, arguments) in enumerate(step.commands):
            if index < args.skip:
                log(f"── {label}: 지난번에 끝나서 건너뜁니다")
                continue
            state.update(phase="working", part=label, completed=index, progress=None)
            log(f"── {label}")
            extra = ["--reset-passwords"] if args.reset_passwords and index == 0 else []
            run_command([*arguments, *extra], state, log)
        state.update(completed=len(step.commands), progress=None)

    fields = {
        "kind": "prepare",
        "step": args.step,
        "label": step.label,
        "part": step.commands[min(args.skip, len(step.commands) - 1)][0],
        "completed": args.skip,
        "commands": len(step.commands),
        "database": database_label(),  # 다른 DB로 바꾼 뒤에는 이어서 하지 않는다
        "progress": None,
    }
    return record_run(args.run_root / args.run_id, fields, work)


if __name__ == "__main__":
    sys.exit(main())
