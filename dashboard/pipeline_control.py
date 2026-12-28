"""대시보드에서 긴 작업을 실행·중지하고 상태를 읽는다.

작업은 두 종류(kind)다. crawl은 연락처 수집(run_pipeline_from_db.py), prepare는 자료 준비
(dashboard/prepare.py)다. 같은 테이블을 고치므로 둘을 합쳐 한 번에 하나만 돌린다.

상태의 원본은 실행마다 만들어지는 <실행 폴더>/state.json이다. 터미널에서 직접 실행한
작업도 같은 폴더에 남으므로 화면에 함께 보인다.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from common import stopping
from common.config import PROJECT_ROOT, RUN_ROOT, database_label
from common.files import replace_text
from common.redact import redact
from dashboard.prepare import STEPS

FINISHED_PHASES = {"done", "failed", "stopped"}
HISTORY_LIMIT = 10
LOG_TAIL_BYTES = 6000
START_WAIT_SECONDS = 15
# 수집 중에는 state.json이 몇 초마다 갱신된다. 이보다 오래 멈춰 있으면 같은 번호를
# 물려받은 다른 프로그램을 수집기로 잘못 본 것이다. (대상 조회와 중지에 걸리는 시간은 감안)
STALE_SECONDS = 600
# 멈춘 자료 준비를 이만큼 안에 다시 실행하면 끝난 부분을 건너뛴다. 더 지났으면 자료가 바뀌었을 수 있다
RESUME_SECONDS = 24 * 60 * 60


class PipelineError(RuntimeError):
    """사용자에게 그대로 보여줄 실행·중지 실패 이유."""


@contextmanager
def _windows_process(pid: int, started_at: str) -> Iterator[bool]:
    """started_at에 작업을 시작한 그 프로그램이 아직 돌고 있는지.

    Windows는 끝난 프로그램의 번호를 금방 다시 쓴다. 작업을 시작한 뒤에 켜진 프로그램이면 번호만
    물려받은 것이다. 이 안에 있는 동안에는 핸들을 쥐고 있어 번호가 넘어가지 않는다.
    """
    import ctypes
    from ctypes import wintypes

    query_limited_information, still_active = 0x1000, 259
    kernel32 = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    handle = wintypes.HANDLE(kernel32.OpenProcess(query_limited_information, False, pid))
    if not handle:
        yield False
        return
    try:
        code = wintypes.DWORD()
        created, *others = (wintypes.FILETIME() for _ in range(4))
        read = kernel32.GetExitCodeProcess(handle, ctypes.byref(code)) and kernel32.GetProcessTimes(
            handle, ctypes.byref(created), *map(ctypes.byref, others)
        )
        # FILETIME은 1601년부터 센 100나노초 단위다
        created_at = ((created.dwHighDateTime << 32) + created.dwLowDateTime) / 10_000_000 - 11_644_473_600
        # started_at은 켜진 직후에 초 단위로 내려 적히므로 1초까지는 먼저 켜진 것으로 본다
        original = time.time() - created_at > _seconds_since(started_at) - 1
        yield bool(read) and code.value == still_active and original
    finally:
        kernel32.CloseHandle(handle)


def _alive(pid: int, started_at: str) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        with _windows_process(pid, started_at) as alive:
            return alive
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _seconds_since(value: Any) -> float:
    try:
        return (datetime.now() - datetime.fromisoformat(str(value))).total_seconds()
    except ValueError:
        return float("inf")


class PipelineControl:
    def __init__(self, run_root: Path = RUN_ROOT) -> None:
        self.run_root = run_root
        self._lock = threading.Lock()
        self._process: subprocess.Popen[bytes] | None = None

    # ── 상태 읽기 ──

    def runs(self) -> list[dict[str, Any]]:
        """최근 실행부터. 말없이 사라진 실행은 실패로 바로잡아 돌려준다."""
        if self._process is not None:
            self._process.poll()  # 끝난 자식 프로세스를 거둬야 '살아 있음'으로 보이지 않는다
        found = []
        for path in self.run_root.glob("*/state.json"):
            try:
                state = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            running = (
                state.get("phase") not in FINISHED_PHASES
                and _alive(int(state.get("pid") or 0), str(state.get("started_at")))
                and _seconds_since(state.get("updated_at")) < STALE_SECONDS
            )
            if not running and state.get("phase") not in FINISHED_PHASES:
                state["phase"] = "failed"
                state["error"] = state.get("error") or "프로그램이 예고 없이 종료됐습니다"
                state["finished_at"] = state.get("finished_at") or state.get("updated_at")
            if state.get("error"):
                state["error"] = redact(state["error"])
            found.append({"kind": "crawl", **state, "run_id": path.parent.name, "running": running})
        return sorted(found, key=lambda item: str(item.get("started_at")), reverse=True)

    def status(self, kind: str = "crawl") -> dict[str, Any]:
        runs = [run for run in self.runs() if run["kind"] == kind]
        current = next((run for run in runs if run["running"]), runs[0] if runs else None)
        return {
            "running": bool(current and current["running"]),
            "current": current,
            "history": [{**run, "progress": None} for run in runs[:HISTORY_LIMIT]],
        }

    def log_tail(self, run_id: str) -> str:
        try:
            with (self.run_root / run_id / "pipeline.log").open("rb") as handle:
                size = handle.seek(0, os.SEEK_END)
                handle.seek(max(0, size - LOG_TAIL_BYTES))
                text = handle.read().decode("utf-8", errors="replace")
        except OSError:
            return ""
        return redact(text if size <= LOG_TAIL_BYTES else text.partition("\n")[2])

    def steps(self) -> dict[str, dict[str, Any]]:
        """자료 준비 단계마다 마지막 실행과, 이어서 하면 건너뛸 명령 수."""
        latest: dict[str, dict[str, Any]] = {}
        for run in self.runs():
            if run["kind"] == "prepare":
                latest.setdefault(run["step"], run)
        prepared_at = str(latest.get("database", {}).get("started_at", ""))

        def skip(name: str) -> int:
            """받아 둔 것이 지금 DB에 그대로 있을 때만 건너뛴다. DB 준비는 금방 끝나므로 늘 처음부터 한다."""
            last = latest.get(name)
            resumable = (
                name != "database"
                and last is not None
                and last["phase"] in {"failed", "stopped"}
                and last.get("database") == database_label()
                and str(last["started_at"]) > prepared_at
                and _seconds_since(last.get("finished_at")) < RESUME_SECONDS
            )
            return int(last["completed"]) if last and resumable else 0

        return {
            name: {"label": step.label, "last": latest.get(name), "skip": skip(name)}
            for name, step in STEPS.items()
        }

    # ── 실행과 중지 ──

    def start(self, *, limit: int | None, skip_existing: bool, dry_run: bool) -> str:
        options = ["--limit", str(limit)] if limit is not None else []
        options += ["--skip-existing"] * skip_existing + ["--dry-run"] * dry_run
        return self._launch(lambda: [str(PROJECT_ROOT / "run_pipeline_from_db.py"), *options])

    def prepare(self, step: str, *, reset_passwords: bool = False) -> str:
        def command() -> list[str]:
            skip = self.steps()[step]["skip"]
            options = ["--reset-passwords"] * reset_passwords
            return ["-m", "dashboard.prepare", step, "--skip", str(0 if reset_passwords else skip), *options]

        return self._launch(command)

    def _launch(self, arguments: Callable[[], list[str]]) -> str:
        with self._lock:
            if running := next((run for run in self.runs() if run["running"]), None):
                name = "연락처 수집" if running["kind"] == "crawl" else f"자료 준비({running['label']})"
                raise PipelineError(f"지금 {name}이 돌고 있습니다. 끝나거나 멈춘 뒤에 실행하세요")
            run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
            run_dir = self.run_root / run_id
            command = [sys.executable, *arguments(), "--run-id", run_id, "--run-root", str(self.run_root)]
            run_dir.mkdir(parents=True, exist_ok=True)
            detached: dict[str, Any] = {"start_new_session": True}
            if sys.platform == "win32":
                # 보이지 않는 창에서 돌린다. 창이 아예 없으면(DETACHED_PROCESS) 하위 프로그램마다 검은 창이 뜬다
                flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
                detached = {"creationflags": flags}
            with (run_dir / "pipeline.log").open("ab") as log:
                self._process = subprocess.Popen(
                    command, cwd=PROJECT_ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=log, **detached
                )
            # 상태 파일이 생길 때까지 기다린다. 켜지자마자 죽었다면 이유를 바로 알려 준다.
            deadline = time.monotonic() + START_WAIT_SECONDS
            while time.monotonic() < deadline and not (run_dir / "state.json").is_file():
                if self._process.poll() is not None:
                    last_line = (self.log_tail(run_id).strip().splitlines() or ["이유를 알 수 없음"])[-1]
                    raise PipelineError(f"시작하지 못했습니다: {last_line}")
                time.sleep(0.05)
            return run_id

    def stop(self, kind: str = "crawl") -> str:
        """중지를 요청한다. 처리가 끝난 만큼 저장하고 멈추며, 다시 누르면 바로 끊는다."""
        with self._lock:
            run = next((run for run in self.runs() if run["running"] and run["kind"] == kind), None)
            if run is None:
                raise PipelineError("돌고 있는 작업이 없습니다")
            pid = int(run["pid"])
            if run["phase"] != "stopping":
                (self.run_root / run["run_id"] / stopping.STOP_FILE).touch()
            elif sys.platform == "win32":
                with _windows_process(pid, run["started_at"]) as alive:
                    if alive:
                        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False)
                self._mark_stopped(run["run_id"])
            else:
                # 화면에서 켠 작업은 하위 프로그램까지 한 묶음이다. 터미널에서 켠 것은 그 프로그램만 끊는다
                if os.getpgid(pid) == pid:
                    os.killpg(pid, signal.SIGKILL)
                else:
                    os.kill(pid, signal.SIGKILL)
                self._mark_stopped(run["run_id"])
            return str(run["run_id"])

    def _mark_stopped(self, run_id: str) -> None:
        path = self.run_root / run_id / "state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        state.update(phase="stopped", finished_at=datetime.now().isoformat(timespec="seconds"))
        replace_text(path, json.dumps(state, ensure_ascii=False, indent=2))
