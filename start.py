"""설치부터 서버 켜기까지 한 번에 한다. 두 번째부터는 바뀐 것만 다시 설치한다.

  macOS·Linux : start.command 를 더블클릭하거나  python3 start.py
  Windows     : start.bat 을 더블클릭하거나      py -3 start.py

끄려면 이 창에서 Ctrl+C를 누르거나 창을 닫는다.
맨 처음 실행에 쓰는 파이썬은 오래된 것일 수 있어 3.8에서도 읽히는 문법만 쓴다.
"""

import hashlib
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
SCREEN = ROOT / "dashboard_src"
WINDOWS = sys.platform == "win32"
VENV_PYTHON = VENV / ("Scripts/python.exe" if WINDOWS else "bin/python")
PYTHONS = ((3, 12), (3, 11))  # requirements.txt의 numpy 1.26이 3.13부터는 바로 설치되지 않는다
NODE_NEEDED = (20, 19)
PORT = int(os.environ.get("PYXIS_PORT", "8000"))
ADDRESS = "http://127.0.0.1:{}".format(PORT)


def stop(message):
    print("\n[멈춤] " + message)
    sys.exit(1)


def run(title, command, folder=ROOT):
    print("\n· " + title, flush=True)
    if subprocess.run([str(part) for part in command], cwd=str(folder)).returncode:
        stop(title + "에 실패했습니다. 바로 위의 메시지를 확인하세요.")


def version_of(command):
    """python·node의 (주, 부) 버전. 실행할 수 없으면 (0, 0)."""
    try:
        done = subprocess.run(command + ["--version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=20)
        major, minor = done.stdout.decode("ascii", "ignore").split()[-1].lstrip("v").split(".")[:2]
        return int(major), int(minor)
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return 0, 0


def find_python():
    candidates = []
    for major, minor in PYTHONS:
        name = "{}.{}".format(major, minor)
        if WINDOWS:
            candidates.append(["py", "-" + name])
        else:
            candidates += [[folder + "python" + name] for folder in ("", "/opt/homebrew/bin/", "/usr/local/bin/")]
    for command in candidates + [[sys.executable]]:
        if version_of(command) in PYTHONS:
            return command
    stop("Python 3.12나 3.11이 필요합니다. https://www.python.org/downloads/ 에서 3.12를 설치한 뒤 다시 실행하세요.")


def unchanged(stamp, *sources):
    """지난번 설치 뒤로 파일이 그대로인지와, 새로 적어 둘 값."""
    digest = hashlib.sha256()
    for source in sources:
        digest.update(source.read_bytes())
    value = digest.hexdigest()
    return stamp.is_file() and stamp.read_text() == value, value


def install_python():
    if version_of([str(VENV_PYTHON)]) not in PYTHONS:
        clear = ["--clear"] if VENV.exists() else []  # 맞지 않는 파이썬으로 만든 것은 다시 만든다
        run("파이썬 환경 만들기 (.venv)", find_python() + ["-m", "venv"] + clear + [VENV])
    stamp = VENV / ".installed"
    same, value = unchanged(stamp, ROOT / "requirements.txt")
    if not same:
        run(
            "파이썬 패키지 설치 (처음에는 몇 분 걸립니다)",
            [VENV_PYTHON, "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", "requirements.txt"],
        )
        stamp.write_text(value)


def screen_sources():
    names = ["package.json", "package-lock.json", "index.html", "vite.config.ts"]
    files = [SCREEN / name for name in names]
    files += sorted(path for folder in ("src", "public") for path in (SCREEN / folder).rglob("*") if path.is_file())
    return [path for path in files if path.is_file() and "static-data" not in path.parts]


def build_screen():
    built = SCREEN / "dist" / "index.html"
    stamp = SCREEN / "dist" / ".built"
    same, value = unchanged(stamp, *screen_sources())
    if same and built.is_file():
        return
    npm = shutil.which("npm") or next(
        (path for path in ("/opt/homebrew/bin/npm", "/usr/local/bin/npm") if Path(path).is_file()), None
    )
    node = shutil.which("node") or (str(Path(npm).with_name("node")) if npm else "node")
    if npm is None or version_of([node]) < NODE_NEEDED:
        message = "화면을 만들려면 Node.js 20.19 이상이 필요합니다. https://nodejs.org 에서 LTS를 설치하세요."
        if not built.is_file():
            stop(message)
        print("\n[알림] " + message + " 이번에는 전에 만든 화면을 씁니다.")
        return
    os.environ["PATH"] = str(Path(npm).parent) + os.pathsep + os.environ.get("PATH", "")
    lock = SCREEN / "package-lock.json"
    modules_stamp = SCREEN / "node_modules" / ".installed"
    installed, lock_value = unchanged(modules_stamp, lock)
    if not installed:
        run("화면 도구 설치", [npm, "ci", "--no-audit", "--no-fund"], SCREEN)
        modules_stamp.write_text(lock_value)
    run("화면 만들기", [npm, "run", "build"], SCREEN)
    stamp.write_text(value)


def answers():
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 회사 프록시를 거치지 않는다
    try:
        with direct.open(ADDRESS + "/openapi.json", timeout=2) as response:
            return b"Pyxis" in response.read()
    except (OSError, ValueError):
        return False


def open_when_ready():
    for _ in range(120):
        if answers():
            print("\n준비됐습니다: {}\n끄려면 Ctrl+C를 누르세요. 돌고 있는 수집은 서버를 꺼도 계속됩니다.".format(ADDRESS), flush=True)
            if "PYXIS_NO_BROWSER" not in os.environ:
                webbrowser.open(ADDRESS)
            return
        time.sleep(0.5)


def main():
    os.environ.setdefault("PYTHONUTF8", "1")  # 한글 Windows의 pip이 requirements.txt를 읽을 수 있게
    if answers():
        print("이미 켜져 있습니다: " + ADDRESS)
        print("새 버전을 받은 뒤라면 서버를 켠 창을 닫고 다시 실행하세요.")
        if "PYXIS_NO_BROWSER" not in os.environ:
            webbrowser.open(ADDRESS)
        return 0
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", PORT)) == 0:
            stop("{}번 포트를 다른 프로그램이 쓰고 있습니다. 그 프로그램을 끄고 다시 실행하세요.".format(PORT))
    install_python()
    build_screen()
    threading.Thread(target=open_when_ready, daemon=True).start()
    print("\n· 서버 켜기", flush=True)
    command = [str(VENV_PYTHON), "-m", "uvicorn", "dashboard_api:app", "--host", "127.0.0.1", "--port", str(PORT)]
    try:
        return subprocess.run(command + ["--log-level", "warning"], cwd=str(ROOT)).returncode
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
