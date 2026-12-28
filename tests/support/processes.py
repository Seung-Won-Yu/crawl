"""화면에서 켠 작업이 닫히기를 기다리고, 남은 하위 프로그램을 찾는다."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from typing import Any

from dashboard.pipeline_control import PipelineControl, _pid_alive


def wait_until_closed(control: PipelineControl) -> None:
    """상태에 '끝남'을 적은 뒤에도 잠깐 살아서 로그 파일을 쥐고 있다. Windows는 그동안 폴더를 지우지 못한다."""
    if control._process is not None:
        control._process.wait(10)


def hold(pids: list[int]) -> None:
    """시험이 끝날 때까지 이 번호를 다른 프로그램이 물려받지 못하게 한다. Windows에서만 필요하다."""
    if sys.platform == "win32":
        import ctypes

        for pid in pids:
            ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # 열어 둔 동안 번호가 풀리지 않는다


def survivors(pids: list[int], seconds: float = 5) -> list[int]:
    """아직 돌고 있는 번호. 끝나는 중인 것은 잠깐 기다린다."""
    deadline = time.monotonic() + seconds
    while (running := [pid for pid in pids if _pid_alive(pid)]) and time.monotonic() < deadline:
        time.sleep(0.1)
    return running


def end(pid: int) -> None:
    """시험이 켠 프로그램을 끈다. 이미 꺼졌으면 그냥 둔다."""
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        pass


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
