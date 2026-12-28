"""연결 설정 화면: .env에 값 저장, DB 접속 확인, 공공데이터 키 확인.

비밀번호와 키는 저장만 하고 다시 돌려주지 않는다. 화면에는 들어 있는지만 알려 준다.
"""

from __future__ import annotations

import io
import os
import re
import shutil
import socket
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from typing import Any

import dotenv
import psycopg2

from ax_db_updater import public_api
from common import config
from common.redact import redact
from crawling.browser import browser_path

# 화면 항목 → .env 이름
NAMES = {
    "host": "POSTGRES_HOST",
    "port": "POSTGRES_PORT",
    "database": "POSTGRES_DB",
    "password": "POSTGRES_PASSWORD",
    "api_key": "API_SERVICE_KEY",
}
LABELS = {
    "host": "DB 주소", "port": "포트", "database": "DB 이름", "password": "비밀번호", "api_key": "API 키",
}
REACH_SECONDS = 3
KEY_CHECK_SECONDS = 20
ROLE_LABELS = {"crawler": "조회·수집 계정", "uploader": "자료 갱신 계정"}
TABLES = (
    "raws", "preprocessed", "profit_status", "company_status", "crawl_targets", "companies", "contacts",
    "company_facets", "financial_statements_raw", "company_financial_summary_yearly",
    "company_financial_summary_latest",
)


# ── 값 읽기와 저장 ──


def current() -> dict[str, Any]:
    address = config.database_address()
    return {
        "values": {"host": address[0], "port": address[1], "database": config.database_name()},
        "password_set": bool(config.env(*config.ROLES["crawler"].password_keys)),
        "api_key_set": bool(config.env("API_SERVICE_KEY")),
        "browser_found": bool(browser_path()),
    }


def _checked(field: str, value: str) -> str:
    value = value.strip()
    label = LABELS[field]
    if any(not character.isprintable() for character in value):
        raise config.SettingError(f"{label}에 줄바꿈이나 보이지 않는 문자가 들어 있습니다")
    if field == "port" and not (value.isdigit() and 0 < int(value) < 65536):
        raise config.SettingError("포트는 1부터 65535 사이의 숫자여야 합니다 (보통 5432)")
    if field == "host" and not re.fullmatch(r"[\w.:-]+", value):
        raise config.SettingError("DB 주소에는 127.0.0.1이나 db.example.com처럼 컴퓨터 주소만 적으세요")
    # .env는 ${이름}을 다른 값으로 바꿔 읽는다
    quoted = value.replace("\\", "\\\\").replace("'", "\\'")
    if dotenv.dotenv_values(stream=io.StringIO(f"VALUE='{quoted}'\n")).get("VALUE") != value:
        raise config.SettingError(f"{label}에 .env 파일에 적을 수 없는 글자(${{ 등)가 있습니다")
    return value


def save(values: dict[str, str]) -> None:
    """비어 있지 않고 지금과 다른 값만 .env에 쓴다. 다른 줄과 주석은 그대로 둔다."""
    changed = {
        NAMES[field]: checked
        for field, value in values.items()
        if value.strip() and (checked := _checked(field, value)) != _effective(field)
    }
    if not changed:
        return
    path = config.ENV_PATH
    if not path.exists():
        shutil.copyfile(config.PROJECT_ROOT / ".env.example", path)
    path.chmod(0o600)  # 비밀번호가 들어 있다. 같은 컴퓨터의 다른 사용자가 읽지 못하게 한다
    for name, value in changed.items():
        dotenv.set_key(path, name, value)
        os.environ[name] = value  # 서버를 다시 켜지 않아도 바로 쓰인다


def _effective(field: str) -> str:
    if field in ("host", "port"):
        return config.database_address()[field == "port"]
    return config.database_name() if field == "database" else config.env(NAMES[field])


# ── DB 확인 ──


def _refusal(role: str, database: str) -> str:
    """접속되면 빈 문자열, 아니면 서버가 거절한 이유."""
    try:
        config.connect(role, application_name="pyxis_settings", database=database).close()
    except (psycopg2.Error, config.SettingError) as exc:
        return redact(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
    return ""


def _result(state: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"state": state, "message": message, "detail": "", "counts": None, "admin_ok": True, **extra}


def _own_password(role: str) -> str:
    """화면의 비밀번호 칸이 아닌 다른 .env 항목을 쓰는 계정이면 그 이름을 알려 준다."""
    name = config.password_name(role)
    return "" if name == NAMES["password"] else f" 이 계정의 비밀번호는 .env의 {name} 값을 씁니다."


def check_database() -> dict[str, Any]:
    """state: no_password | unreachable | refused | not_prepared | accounts | ready

    화면이 다음에 할 일을 정확히 말할 수 있게, 안 되는 이유를 나눠서 돌려준다.
    """
    try:
        config.role_password("admin")
    except config.SettingError:
        return _result("no_password", "PostgreSQL 비밀번호를 입력하세요.")
    host, port = config.database_address()
    try:
        socket.create_connection((host, int(port)), timeout=REACH_SECONDS).close()
    except (OSError, ValueError) as exc:
        return _result(
            "unreachable",
            f"{host}:{port}에서 PostgreSQL이 응답하지 않습니다. 켜져 있는지, 주소와 포트가 맞는지 확인하세요.",
            detail=str(exc),
        )

    name = config.database_name()
    problems = {role: reason for role in ROLE_LABELS if (reason := _refusal(role, name))}
    # 관리 계정은 'DB 준비'와 재무 적재에만 쓴다. 아직 DB가 없을 수 있어 항상 있는 postgres로 확인한다
    admin_problem = _refusal("admin", "postgres")
    if problems:
        return _missing(name, problems, admin_problem)

    with closing(config.connect("crawler", application_name="pyxis_settings", readonly=True)) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT name FROM unnest(%s) AS name WHERE to_regclass('public.' || name) IS NULL", (list(TABLES),))
            missing = [row[0] for row in cursor.fetchall()]
            if missing:
                return _result(
                    "not_prepared", "접속됩니다. 아직 만들지 않은 테이블이 있으니 아래에서 'DB 준비'를 누르세요.",
                    detail=f"없는 테이블: {', '.join(missing)}",
                )
            cursor.execute(
                "SELECT (SELECT count(*) FROM public.preprocessed), (SELECT max(verified_at)::text FROM public.preprocessed), "
                "(SELECT count(*) FROM public.company_financial_summary_latest), "
                "(SELECT max(bas_dt) FROM public.company_financial_summary_latest), "
                "(SELECT count(*) FROM public.companies), (SELECT max(update_at)::date::text FROM public.companies)"
            )
            row = cursor.fetchone()
    counts = {
        "companies": {"count": row[0], "date": row[1] or ""},
        "finance": {"count": row[2], "date": row[3] or ""},
        "contacts": {"count": row[4], "date": row[5] or ""},
    }
    if admin_problem:
        message = f"접속됩니다. 다만 관리 계정({config.role_user('admin')})이 거절돼 'DB 준비'와 '재무 받기'는 할 수 없습니다."
        message += _own_password("admin")
        return _result("ready", message, detail=admin_problem, counts=counts, admin_ok=False)
    return _result("ready", "접속됩니다.", counts=counts)


def _missing(database: str, problems: dict[str, str], admin_problem: str) -> dict[str, Any]:
    """조회·갱신 계정으로 접속되지 않을 때, 아직 안 만든 것인지 비밀번호가 다른 것인지 가린다."""
    if admin_problem:
        return _result(
            "refused",
            "PostgreSQL은 켜져 있지만 접속을 거절했습니다. PostgreSQL을 설치할 때 정한 비밀번호가 맞는지 확인하세요."
            + _own_password("admin"),
            detail=admin_problem,
        )
    with closing(config.connect("admin", application_name="pyxis_settings", database="postgres")) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_database WHERE datname = %s", (database,))
            has_database = cursor.fetchone() is not None
            cursor.execute("SELECT rolname FROM pg_roles")
            existing = {row[0] for row in cursor.fetchall()}
    names = {role: config.role_user(role) for role in problems}
    if not has_database or not existing.issuperset(names.values()):
        what = f"DB '{database}'가" if not has_database else "수집·갱신용 계정이"
        return _result("not_prepared", f"접속됩니다. 아직 {what} 없으니 아래에서 'DB 준비'를 누르세요.")
    listed = ", ".join(f"{ROLE_LABELS[role]}({name})" for role, name in names.items())
    return _result(
        "accounts",
        f"DB는 있지만 {listed}의 비밀번호가 설정한 값과 다릅니다. "
        "예전 비밀번호를 넣거나, 아래에서 계정 비밀번호를 설정한 값으로 맞추세요."
        + "".join(_own_password(role) for role in names),
        detail=next(iter(problems.values())),
    )


# ── 공공데이터 키 확인 ──

SERVICES = (
    (
        "기업 목록 (금융위)",
        "https://www.data.go.kr/data/15043184/openapi.do",
        lambda key: public_api.fetch_page(
            public_api.COMPANY_URL, key, 1, 1, max_retries=1, timeout=KEY_CHECK_SECONDS
        ),
    ),
    (
        "기업 재무 (금융위)",
        "https://www.data.go.kr/data/15043459/openapi.do",
        lambda key: public_api.fetch_page(
            f"{public_api.FINANCE_BASE_URL}/getSummFinaStat_V2", key, 1, 1, max_retries=1, timeout=KEY_CHECK_SECONDS
        ),
    ),
    (
        "영업 상태 (국세청)",
        "https://www.data.go.kr/data/15081808/openapi.do",
        lambda key: public_api.fetch_business_status(
            [("", "0000000000")], key, max_retries=1, timeout=KEY_CHECK_SECONDS
        ),
    ),
)


def _key_problem(reason: str) -> str:
    """포털이 준 영문 이유를 다음에 할 일로 바꾼다."""
    if re.search(r"NOT_REGISTERED|\b401\b|Unauthorized", reason, re.IGNORECASE):
        return "등록되지 않은 키입니다. 포털에서 복사한 값이 맞는지 확인하세요. 방금 발급했다면 잠시 뒤 다시 확인하세요."
    if re.search(r"ACCESS_DENIED|\b403\b|Forbidden", reason, re.IGNORECASE):
        return "이 자료의 활용신청이 필요합니다. 오른쪽 링크에서 신청한 뒤 다시 확인하세요."
    if re.search(r"EXCEEDS|\b429\b", reason, re.IGNORECASE):
        return "오늘 쓸 수 있는 요청 수를 다 썼습니다. 내일 다시 하세요."
    if re.search(r"EXPIRED", reason, re.IGNORECASE):
        return "사용 기간이 끝난 키입니다. 포털에서 기간을 연장하세요."
    if re.search(r"Timeout|timed out|ConnectionError|Max retries|NameResolution", reason, re.IGNORECASE):
        return "포털이 응답하지 않습니다. 인터넷 연결을 확인하고 잠시 뒤 다시 하세요."
    return "확인하지 못했습니다."


def check_api_key() -> list[dict[str, Any]]:
    """세 자료에 요청을 한 건씩 보낸다. 포털은 자료마다 활용신청을 따로 받는다."""
    key = config.service_key()

    def check(service: tuple[str, str, Any]) -> dict[str, Any]:
        name, page, request = service
        try:
            request(key)
        except public_api.PublicApiError as exc:
            detail = redact(exc).replace(key, "***")
            return {"name": name, "page": page, "ok": False, "message": _key_problem(detail), "detail": detail}
        return {"name": name, "page": page, "ok": True, "message": "사용할 수 있습니다", "detail": ""}

    with ThreadPoolExecutor(len(SERVICES)) as executor:
        return list(executor.map(check, SERVICES))
