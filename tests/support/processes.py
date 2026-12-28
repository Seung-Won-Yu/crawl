"""화면에서 켠 작업이 닫히기를 기다리고, 남은 하위 프로그램을 찾는다."""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from typing import Any

from dashboard.pipeline_control import PipelineControl


def wait_until_closed(control: PipelineControl) -> None:
    """상태에 '끝남'을 적은 뒤에도 잠깐 살아서 로그 파일을 쥐고 있다. Windows는 그동안 폴더를 지우지 못한다."""
    if control._process is not None:
        control._process.wait(10)


class Watched:
    """번호로 지켜보는 프로그램. Windows에서는 핸들을 쥐고 있어 다른 프로그램이 그 번호를 물려받지 못한다."""

    def __init__(self, pids: list[int]) -> None:
        self.handles: dict[int, int] = dict.fromkeys(pids, 0)
        if sys.platform == "win32":
            synchronize = 0x100000
            self.handles = {pid: ctypes.windll.kernel32.OpenProcess(synchronize, False, pid) for pid in pids}

    def running(self, seconds: float = 5) -> list[int]:
        """아직 돌고 있는 번호. 끝나는 중인 것은 잠깐 기다린다."""
        deadline = time.monotonic() + seconds
        while (alive := [pid for pid in self.handles if self._alive(pid)]) and time.monotonic() < deadline:
            time.sleep(0.1)
        return alive

    def _alive(self, pid: int) -> bool:
        if sys.platform == "win32":
            still_running = 258
            return ctypes.windll.kernel32.WaitForSingleObject(self.handles[pid], 0) == still_running
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True


def left_behind(run: dict[str, Any], seconds: float = 5) -> list[str]:
    """이미 닫힌 작업(pid, started_at)이 남긴 하위 프로그램. 끝나는 중인 것은 잠깐 기다린다."""
    deadline = time.monotonic() + seconds
    while (running := _children(run["pid"], run["started_at"])) and time.monotonic() < deadline:
        time.sleep(0.1)
    return running


def _children(leader: int, started_at: str) -> list[str]:
    if sys.platform == "win32":
        # Windows는 끝난 프로그램의 번호를 금방 다시 쓴다. 전에 그 번호를 쓰던 프로그램의 자식은 뺀다
        query = (
            f"Get-CimInstance Win32_Process -Filter 'ParentProcessId={int(leader)}'"
            f" | Where-Object {{ $_.CreationDate -ge [datetime]'{started_at}' }}"
            " | ForEach-Object { 'PID ' + $_.ProcessId + ' ' + $_.CommandLine }"
        )
        command = ["powershell", "-NoProfile", "-Command", query]
        return subprocess.run(command, capture_output=True, text=True, check=True).stdout.splitlines()
    listed = subprocess.run(["ps", "-axo", "pgid,stat,command"], capture_output=True, text=True, check=True).stdout
    rows = [line.split(None, 2) for line in listed.splitlines()[1:]]
    return [row[-1] for row in rows if row[0] == str(leader) and not row[1].startswith("Z")]
