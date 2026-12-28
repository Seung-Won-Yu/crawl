"""중지를 요청해도 멈추지 않는 작업. 강제 중지를 시험할 때 화면에서 켠 것처럼 실행한다.

python -m tests.support.stubborn_run --run-id … --run-root …
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

from common.run_state import Log, RunState, record_run

SLEEP = "import time; time.sleep(120)"
# 하위 프로그램을 하나 더 켜는 하위 프로그램
NESTED = f"import subprocess, sys; print(subprocess.Popen([sys.executable, '-c', '{SLEEP}']).pid, flush=True); {SLEEP}"


def start(code: str, **options: object) -> subprocess.Popen[str]:
    return subprocess.Popen([sys.executable, "-c", code], text=True, **options)  # type: ignore[call-overload]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--run-root", type=Path, required=True)
    args = parser.parse_args()
    # 작업을 시작하기 전에 켜서 부모 번호만 같다. 번호가 겹친 상관없는 프로그램을 대신한다
    outsider = start(SLEEP)

    def work(state: RunState, _log: Log) -> None:
        child = start(NESTED, stdout=subprocess.PIPE)
        assert child.stdout is not None
        inside = [child.pid, int(child.stdout.readline())]
        state.update(phase="working", inside=inside, outsider=outsider.pid)
        while True:
            try:
                time.sleep(0.2)
            except KeyboardInterrupt:
                state.update(phase="stopping")

    return record_run(args.run_root / args.run_id, {"kind": "crawl", "progress": None}, work)


if __name__ == "__main__":
    sys.exit(main())
