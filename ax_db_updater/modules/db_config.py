from __future__ import annotations

import os
from pathlib import Path


def _strip_quotes(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        return value[1:-1]
    return value


def _read_env_file(env_path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    if not env_path.exists():
        return data

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip()
        value = _strip_quotes(value.strip())
        if key:
            data[key] = value

    return data


def _get_db_env() -> dict[str, str]:
    module_path = Path(__file__).resolve()
    candidate_paths = [
        module_path.parents[1] / ".env",  # project/.env
        module_path.parents[2] / ".env",  # workspace root .env
    ]

    values: dict[str, str] = {}
    for path in candidate_paths:
        values.update(_read_env_file(path))

    # Shell environment overrides .env file values.
    for key in [
        "DB_NAME",
        "DB_USER",
        "DB_PASSWORD",
        "DB_HOST",
        "DB_PORT",
        "DB_CONNECT_TIMEOUT",
        "POSTGRES_DB",
        "POSTGRES_PASSWORD",
        "POSTGRES_HOST",
        "POSTGRES_PORT",
    ]:
        if key in os.environ and os.environ[key] != "":
            values[key] = os.environ[key]

    values["DB_NAME"] = values.get("DB_NAME") or values.get("POSTGRES_DB") or "ax_consult"
    values["DB_USER"] = values.get("DB_USER") or "db_uploader"
    values["DB_PASSWORD"] = values.get("DB_PASSWORD") or values.get("POSTGRES_PASSWORD") or ""
    values["DB_HOST"] = values.get("DB_HOST") or values.get("POSTGRES_HOST") or "127.0.0.1"
    values["DB_PORT"] = values.get("DB_PORT") or values.get("POSTGRES_PORT") or "5432"

    missing = [key for key in ["DB_PASSWORD"] if not values.get(key)]
    if missing:
        raise RuntimeError(
            "DB 설정이 누락되었습니다. 프로젝트 폴더의 .env 파일에 다음 키를 설정하세요: "
            + ", ".join(missing)
        )

    return values


def _build_db_config() -> dict[str, object]:
    values = _get_db_env()
    try:
        db_port = int(values["DB_PORT"])
        db_connect_timeout = int(values.get("DB_CONNECT_TIMEOUT", "5"))
    except ValueError as exc:
        raise RuntimeError("DB_PORT / DB_CONNECT_TIMEOUT 값은 정수여야 합니다.") from exc

    return {
        "dbname": values["DB_NAME"],
        "user": values["DB_USER"],
        "password": values["DB_PASSWORD"],
        "host": values["DB_HOST"],
        "port": db_port,
        "connect_timeout": db_connect_timeout,
    }


DB_CONFIG = _build_db_config()
