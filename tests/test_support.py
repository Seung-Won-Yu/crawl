"""시험 도구가 놓치는 것 없이 잡아내는지 본다."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import unittest
from datetime import datetime

from tests.support.processes import left_behind

# 하위 프로그램을 켜 두고 자기만 끝나는 작업
LEAVES_CHILD = """
import os, subprocess, sys
quiet = subprocess.DEVNULL
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdin=quiet, stdout=quiet, stderr=quiet)
print(os.getpid(), child.pid)
"""


class LeftBehindTest(unittest.TestCase):
    def test_finds_only_what_this_run_left(self) -> None:
        started_at = datetime.now().isoformat(timespec="seconds")
        command = [sys.executable, "-W", "ignore", "-c", LEAVES_CHILD]
        done = subprocess.Popen(command, stdout=subprocess.PIPE, text=True, start_new_session=True)
        leader, child = map(int, done.communicate(timeout=30)[0].split())
        run = {"pid": leader, "started_at": started_at}
        try:
            self.assertEqual(len(left_behind(run, seconds=0)), 1)
            if sys.platform == "win32":  # 이 작업보다 먼저 켜진 것은 번호가 같아도 남의 것이다
                self.assertEqual(left_behind({**run, "started_at": "2099-01-01T00:00:00"}, seconds=0), [])
        finally:
            os.kill(child, signal.SIGTERM)
        self.assertEqual(left_behind(run), [])


if __name__ == "__main__":
    unittest.main()
