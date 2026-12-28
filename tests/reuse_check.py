"""taskkill /T가 번호를 물려받은 프로그램의 '옛 자식'까지 끊는지 본다. Windows에서 한 번만 돌리는 확인용.

1. 하위 프로그램(ping)을 켜고 자기는 끝나는 프로그램을 여러 개 돌려, 주인 없는 부모 번호를 만든다.
2. 새 프로그램이 그 번호 가운데 하나를 받을 때까지 프로그램을 켠다.
3. 새 프로그램을 taskkill /T로 끊고, 먼저 켜져 있던 옛 자식이 남는지 본다.
"""
import subprocess
import sys
import time

QUIET = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
PING = ["ping", "-n", "600", "127.0.0.1"]
LEAVE = (
    "import os, subprocess; q = subprocess.DEVNULL; "
    f"c = subprocess.Popen({PING!r}, stdin=q, stdout=q, stderr=q); print(os.getpid(), c.pid)"
)

orphans = {}
for _ in range(60):
    old_parent, child = map(int, subprocess.run([sys.executable, "-c", LEAVE], capture_output=True, text=True, check=True).stdout.split())
    orphans[old_parent] = child
print(f"주인 없는 부모 번호 {len(orphans)}개", flush=True)

began, tried, hit = time.monotonic(), 0, None
while hit is None and time.monotonic() - began < 180:
    batch = [subprocess.Popen(PING, **QUIET) for _ in range(120)]
    tried += len(batch)
    hit = next((process for process in batch if process.pid in orphans), None)
    for process in batch:
        if process is not hit:
            process.kill()
            process.wait()
    del batch
if hit is None:
    print(f"재현 못 함: {tried}개를 켜도 번호가 겹치지 않음")
else:
    child = orphans[hit.pid]
    print(f"{tried}개째 안에서 번호 {hit.pid}가 겹침. 먼저 켜져 있던 옛 자식은 {child}")
    result = subprocess.run(["taskkill", "/PID", str(hit.pid), "/T", "/F"], capture_output=True, text=True, errors="replace")
    print(result.stdout, result.stderr)
    time.sleep(1)
    alive = str(child) in subprocess.run(["tasklist", "/FI", f"PID eq {child}", "/NH"], capture_output=True, text=True, errors="replace").stdout
    print("결과: 옛 자식이", "남았다 → /T는 상관없는 프로그램을 끊지 않음" if alive else "꺼졌다 → /T가 상관없는 프로그램까지 끊음")
subprocess.run(["taskkill", "/IM", "ping.exe", "/F"], capture_output=True)
