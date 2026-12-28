"""화면에서 켜고 끄는 긴 작업의 공통 틀. 상태는 state.json, 로그는 pipeline.log에 남긴다.

단계(phase): starting → (작업마다 다름) (→ stopping) → done | failed | stopped
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from common import stopping
from common.config import SettingError
from common.files import replace_text
from common.redact import redact

EXIT_STOPPED = 130

Log = Callable[[str], None]


class RunFailed(RuntimeError):
    """사용자에게 그대로 보여 줄 실패 이유."""


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class RunState:
    """state.json. 이 프로세스만 쓰고 대시보드는 읽기만 한다.

    updated_at은 살아 있다는 신호이기도 하다. 작업 중에는 몇 초마다 갱신된다.
    """

    def __init__(self, run_dir: Path, fields: dict[str, Any]) -> None:
        self.path = run_dir / "state.json"
        self.data: dict[str, Any] = {
            "run_id": run_dir.name,
            "phase": "starting",
            **fields,
            "pid": os.getpid(),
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


def record_run(run_dir: Path, fields: dict[str, Any], work: Callable[[RunState, Log], None]) -> int:
    """work를 돌리며 상태와 로그를 남기고 종료 코드를 돌려준다."""
    run_dir.mkdir(parents=True, exist_ok=True)
    stop_file = run_dir / stopping.STOP_FILE
    stop_file.unlink(missing_ok=True)
    stopping.listen(stop_file)
    with (run_dir / "pipeline.log").open("a", encoding="utf-8") as handle:

        def log(message: str) -> None:
            line = f"[{datetime.now():%H:%M:%S}] {redact(message)}"
            handle.write(line + "\n")
            handle.flush()
            if sys.stdout.isatty():  # 터미널에서 직접 실행했을 때. 대시보드는 출력을 이 파일로 받는다
                print(line, flush=True)

        state = RunState(run_dir, fields)
        try:
            work(state, log)
        except KeyboardInterrupt:
            log("중지됨")
            state.finish("stopped")
            return EXIT_STOPPED
        except Exception as exc:  # noqa: BLE001 — 실패 이유를 상태 파일에 남긴다
            plain = isinstance(exc, (RunFailed, SettingError))
            message = redact(exc if plain else f"{type(exc).__name__}: {exc}")
            log(f"실패: {message}")
            state.finish("failed", message)
            return 1
        log("끝났습니다")
        state.finish("done")
    return 0
