"""켠 작업이 남긴 하위 프로그램 찾기."""
from __future__ import annotations

import subprocess
import sys
import time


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
