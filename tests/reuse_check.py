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

def info(pid):
    query = f"Get-CimInstance Win32_Process -Filter 'ProcessId={pid}' | ForEach-Object {{ '부모 ' + $_.ParentProcessId + ', 켜진 시각 ' + $_.CreationDate.ToString('HH:mm:ss.fff') }}"
    command = ["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + query]
    return subprocess.run(command, capture_output=True, encoding="utf-8").stdout.strip()


began, tried, kept, killed = time.monotonic(), 0, 0, 0
while kept + killed < 6 and time.monotonic() - began < 200:
    batch = [subprocess.Popen(PING, **QUIET) for _ in range(120)]
    tried += len(batch)
    for hit in [process for process in batch if process.pid in orphans]:
        child = orphans.pop(hit.pid)
        print(f"새 프로그램 {hit.pid} ({info(hit.pid)}) / 옛 자식 {child} ({info(child)})")
        subprocess.run(["taskkill", "/PID", str(hit.pid), "/T", "/F"], capture_output=True)
        hit.wait(10)
        alive = info(child) != ""
        kept, killed = kept + alive, killed + (not alive)
        print("  → 옛 자식이", "남음" if alive else "꺼짐", flush=True)
        if kept + killed >= 6:
            break
    for process in batch:
        process.kill()
        process.wait()
    del batch, process
print(f"결과: 프로그램 {tried}개를 켜서 번호가 겹친 {kept + killed}번 가운데 옛 자식이 남은 것 {kept}번, 꺼진 것 {killed}번")
subprocess.run(["taskkill", "/IM", "ping.exe", "/F"], capture_output=True)
