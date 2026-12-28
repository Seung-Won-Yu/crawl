"""환경설정과 DB 접속의 유일한 정의처.

값의 우선순위: 셸 환경변수 → 저장소 루트의 .env → 기본값.

DB 계정은 역할이 다르다.
- crawler  : 대시보드 조회, 수집 결과 저장 (companies/contacts/company_facets)
- uploader : 원천 데이터 갱신 (raws/preprocessed/상태표)
- admin    : 스키마 생성, 재무 테이블 재생성

비밀번호는 역할마다 따로 줄 수 있다(POSTGRES_CRAWLER_PASSWORD 등).
따로 주지 않으면 POSTGRES_PASSWORD를 함께 쓴다.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

import psycopg2
from dotenv import dotenv_values

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
RUN_ROOT = DATA_DIR / "pipeline_web_runs"
ENV_PATH = PROJECT_ROOT / ".env"
OLD_ENV_PATH = PROJECT_ROOT / "ax_db_updater" / ".env"


class SettingError(RuntimeError):
    """.env 값이 없거나 잘못됐다."""


def load_env() -> None:
    """.env를 읽는다. 이미 있는 환경변수는 덮지 않고, 빈 칸은 적지 않은 것으로 본다."""
    # 예전에 ax_db_updater 폴더에 따로 두던 설정도 계속 읽는다 (루트 .env가 우선).
    for path in (ENV_PATH, OLD_ENV_PATH):
        for name, value in dotenv_values(path).items():
            if value:
                os.environ.setdefault(name, value)


def env(*names: str, default: str = "") -> str:
    """앞에서부터 값이 있는 첫 환경변수를 돌려준다."""
    load_env()
    for name in names:
        value = (os.getenv(name) or "").strip()
        if value:
            return value
    return default


# 수집 결과의 파일 사본 (폴더 이름은 처음 전체 수집 때 정한 것을 그대로 쓴다)
CRAWL_BACKUP_DIR = Path(
    env("CRAWL_BACKUP_DIR")
    or DATA_DIR / "pipeline_runs" / "saramin_only_full_002" / "postgresql_payload"
)


def env_flag(name: str) -> bool:
    return env(name).lower() in {"1", "true", "yes", "on"}


def env_number(name: str, default: float) -> float:
    raw = env(name)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise SettingError(f"{name}은(는) 숫자여야 합니다") from exc


@dataclass(frozen=True)
class Role:
    user_keys: tuple[str, ...]
    default_user: str
    password_keys: tuple[str, ...]


ROLES = {
    "crawler": Role(
        ("POSTGRES_USER",), "db_crawler", ("POSTGRES_CRAWLER_PASSWORD", "POSTGRES_PASSWORD")
    ),
    "uploader": Role(
        ("POSTGRES_UPLOADER_USER", "DB_USER"),
        "db_uploader",
        ("POSTGRES_UPLOADER_PASSWORD", "DB_PASSWORD", "POSTGRES_PASSWORD"),
    ),
    "admin": Role(
        ("POSTGRES_ADMIN_USER",), "postgres", ("POSTGRES_ADMIN_PASSWORD", "POSTGRES_PASSWORD")
    ),
}


def role_user(role: str) -> str:
    settings = ROLES[role]
    return env(*settings.user_keys, default=settings.default_user)


def role_password(role: str) -> str:
    password = env(*ROLES[role].password_keys)
    if not password:
        raise SettingError(
            "DB 비밀번호가 없습니다. 대시보드의 '연결 설정'에서 넣거나 .env에 POSTGRES_PASSWORD를 적으세요."
        )
    return password


def password_name(role: str) -> str:
    """그 계정의 비밀번호를 어느 환경변수에서 가져오는지."""
    names = ROLES[role].password_keys
    return next((name for name in names if env(name)), names[-1])


def database_address() -> tuple[str, str]:
    return (
        env("POSTGRES_HOST", "DB_HOST", default="127.0.0.1"),
        env("POSTGRES_PORT", "DB_PORT", default="5432"),
    )


def database_name() -> str:
    return env("POSTGRES_DB", "DB_NAME", default="ax_consult")


def database_label() -> str:
    host, port = database_address()
    return f"{host}:{port}/{database_name()}"


def connect(
    role: str = "crawler",
    *,
    application_name: str,
    readonly: bool = False,
    database: str | None = None,
) -> psycopg2.extensions.connection:
    host, port = database_address()
    if not port.isdigit():
        raise SettingError("POSTGRES_PORT는 숫자여야 합니다")
    try:
        connection = psycopg2.connect(
            host=host,
            port=int(port),
            dbname=database or database_name(),
            user=role_user(role),
            password=role_password(role),
            connect_timeout=int(env_number("DB_CONNECT_TIMEOUT", 10)),
            sslmode=env("POSTGRES_SSLMODE", default="disable"),
            application_name=application_name,
            options="-c timezone=Asia/Seoul",  # 수집 시각과 기준일을 한국 시간으로 읽고 쓴다
        )
    except UnicodeDecodeError as exc:
        # 한글 Windows의 PostgreSQL은 거절한 이유를 cp949로 보내서 psycopg2가 읽지 못한다
        raise psycopg2.OperationalError(exc.object.decode("cp949", errors="replace")) from None
    if readonly:
        connection.set_session(readonly=True, autocommit=True)
    return connection


def service_key(explicit: str | None = None) -> str:
    """공공데이터포털 서비스 키 (금융위 기업·재무 + 국세청 상태조회 공용)."""
    value = (explicit or "").strip() or env("API_SERVICE_KEY")
    if not value:
        raise SettingError(
            "공공데이터포털 키가 없습니다. 대시보드의 '연결 설정'에서 넣거나 .env에 API_SERVICE_KEY를 적으세요."
        )
    # 포털은 키를 원문과 URL 인코딩본 두 가지로 준다. 요청할 때 한 번 인코딩되므로 원문으로 맞춘다.
    return unquote(value) if "%" in value else value
