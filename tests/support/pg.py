"""시험 전용 PostgreSQL. 임시 폴더에 새 클러스터를 띄우고 끝나면 지운다.

운영 DB(ax_consult)에는 접속하지 않는다. PostgreSQL 실행 파일이 없으면 DB 시험은 건너뛴다.
"""
from __future__ import annotations

import atexit
import os
import shutil
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path

PASSWORD = "test-only"
_BIN_CANDIDATES = (
    "/opt/homebrew/opt/postgresql@16/bin",
    "/opt/homebrew/opt/postgresql@17/bin",
    "/opt/homebrew/bin",
    "/usr/lib/postgresql/17/bin",
    "/usr/lib/postgresql/16/bin",
    "/usr/lib/postgresql/15/bin",
    "/usr/local/bin",
)
_port: int | None = None


def _bin_dir() -> Path | None:
    found = shutil.which("initdb")
    if found:
        return Path(found).parent
    for candidate in _BIN_CANDIDATES:
        if (Path(candidate) / "initdb").exists():
            return Path(candidate)
    return None


def _free_port() -> int:
    with socket.socket() as handle:
        handle.bind(("127.0.0.1", 0))
        return int(handle.getsockname()[1])


def start() -> int:
    """클러스터를 한 번만 띄우고 포트를 돌려준다."""
    global _port
    if _port is not None:
        return _port
    binaries = _bin_dir()
    if binaries is None:
        raise unittest.SkipTest("PostgreSQL 실행 파일(initdb)이 없어 DB 시험을 건너뜁니다")

    root = Path(tempfile.mkdtemp(prefix="pyxis-test-pg-"))
    password_file = root / "password"
    password_file.write_text(PASSWORD, encoding="utf-8")
    env = {**os.environ, "LC_ALL": "C"}
    data = root / "data"
    subprocess.run(
        [
            str(binaries / "initdb"), "-D", str(data), "-U", "postgres", "-E", "UTF8",
            "--no-locale", "-A", "scram-sha-256", f"--pwfile={password_file}", "--no-sync",
        ],
        check=True, capture_output=True, env=env,
    )
    port = _free_port()
    no_socket = "" if os.name == "nt" else " -c unix_socket_directories=''"  # Windows는 원래 만들지 않는다
    subprocess.run(
        [
            str(binaries / "pg_ctl"), "-D", str(data), "-l", str(root / "log"), "-w",
            "-o", f"-p {port} -c listen_addresses=127.0.0.1 -c fsync=off{no_socket}",
            "start",
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
    )

    def stop() -> None:
        subprocess.run(
            [str(binaries / "pg_ctl"), "-D", str(data), "-m", "immediate", "stop"],
            capture_output=True, env=env, check=False,
        )
        shutil.rmtree(root, ignore_errors=True)

    atexit.register(stop)
    _port = port
    return port


def environment() -> dict[str, str]:
    """앱이 시험용 DB만 보게 하는 환경변수. .env보다 우선한다."""
    port = start()
    return {
        "POSTGRES_HOST": "127.0.0.1",
        "POSTGRES_PORT": str(port),
        "POSTGRES_DB": "pyxis_test",
        "POSTGRES_PASSWORD": PASSWORD,
        "POSTGRES_USER": "db_crawler",
        "POSTGRES_ADMIN_USER": "postgres",
        "DB_NAME": "pyxis_test",
        "DB_USER": "db_uploader",
        "DB_PASSWORD": PASSWORD,
        "DB_HOST": "127.0.0.1",
        "DB_PORT": str(port),
    }
