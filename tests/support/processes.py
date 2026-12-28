"""화면에서 켠 작업이 닫히기를 기다리고, 남은 하위 프로그램을 찾는다."""
from __future__ import annotations

import subprocess
import sys
import time

from dashboard.pipeline_control import PipelineControl


def wait_until_closed(control: PipelineControl) -> None:
    """상태에 '끝남'을 적은 뒤에도 잠깐 살아서 로그 파일을 쥐고 있다. Windows는 그동안 폴더를 지우지 못한다."""
    if control._process is not None:
        control._process.wait(10)


def left_behind(leader: int, seconds: float = 5) -> list[str]:
    """leader(화면에서 켠 작업)와 그 하위 프로그램 가운데 남은 것. 끝나는 중인 것은 잠깐 기다린다."""
    deadline = time.monotonic() + seconds
    while (running := _running(leader)) and time.monotonic() < deadline:
        time.sleep(0.1)
    return running


def _running(leader: int) -> list[str]:
    if sys.platform == "win32":
        query = f"Get-CimInstance Win32_Process -Filter 'ParentProcessId={leader} OR ProcessId={leader}'"
        command = ["powershell", "-NoProfile", "-Command", f"{query} | ForEach-Object CommandLine"]
        return subprocess.run(command, capture_output=True, text=True, check=True).stdout.splitlines()
    listed = subprocess.run(["ps", "-axo", "pgid,stat,command"], capture_output=True, text=True, check=True).stdout
    rows = [line.split(None, 2) for line in listed.splitlines()[1:]]
    return [row[-1] for row in rows if row[0] == str(leader) and not row[1].startswith("Z")]
