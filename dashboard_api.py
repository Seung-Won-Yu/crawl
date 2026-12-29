#!/usr/bin/env python3
"""대시보드 웹 서버. 화면(dashboard_src/dist)과 /api를 함께 제공한다.

  python -m uvicorn dashboard_api:app --host 127.0.0.1 --port 8000

조회는 dashboard/queries.py, 연결 설정은 dashboard/settings.py, 수집과 자료 준비의
실행·중지는 dashboard/pipeline_control.py가 맡는다.
"""

from __future__ import annotations

import ipaddress
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

import psycopg2
import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from common import config
from dashboard import queries, settings
from dashboard.facets import connect as connect_facets
from dashboard.facets import sync_facets
from dashboard.pipeline_control import PipelineControl, PipelineError

DIST_DIR = config.PROJECT_ROOT / "dashboard_src" / "dist"
STATS_CACHE_SECONDS = config.env_number("DASHBOARD_CACHE_SECONDS", 30)
FACET_SYNC_SECONDS = config.env_number("DASHBOARD_FACET_SYNC_SECONDS", 30)
MAX_PAGE_SIZE = 200


class BuiltFiles(StaticFiles):
    """빌드한 JS·CSS. 내용이 바뀌면 파일 이름도 바뀌므로 브라우저가 다시 묻지 않아도 된다."""

    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


app = FastAPI(title="Pyxis Company Dashboard API", version="1.1.0")
app.add_middleware(GZipMiddleware, minimum_size=1_000)
app.mount("/assets", BuiltFiles(directory=DIST_DIR / "assets", check_dir=False), name="assets")
# 배경 영상은 브라우저가 나눠 받을 수 있어야 해서 StaticFiles로 붙인다
app.mount("/hero", StaticFiles(directory=DIST_DIR / "hero", check_dir=False), name="hero")
pipeline = PipelineControl()


@app.exception_handler(psycopg2.Error)
@app.exception_handler(config.SettingError)
def database_unavailable(_: Request, exc: Exception) -> JSONResponse:
    # 자세한 이유는 서버 로그에만 남긴다 (접속 정보가 섞여 있을 수 있다)
    print(f"[db] {type(exc).__name__}: {exc}", file=sys.stderr)
    detail = "DB에 연결할 수 없습니다. PostgreSQL이 켜져 있는지와 '연결 설정'의 DB 정보를 확인하세요."
    if isinstance(exc, psycopg2.errors.UndefinedTable):
        detail = "DB에 테이블이 없습니다. '연결 설정'에서 'DB 준비'를 먼저 실행하세요."
    return JSONResponse({"detail": detail}, status_code=503)


@contextmanager
def database() -> Iterator[Any]:
    connection = config.connect("crawler", application_name="pyxis_dashboard", readonly=True)
    try:
        yield connection
    finally:
        connection.close()


# ── 필터 캐시 테이블을 수집 결과에 맞춰 두기 ──


class FacetSync:
    """조회 요청이 오면 뒤에서 새 수집분을 company_facets에 반영한다 (30초에 한 번).

    70만 건 대조에 1초쯤 걸려서 조회 요청을 붙잡지 않도록 따로 돌린다.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._next_at = 0.0

    def request(self) -> None:
        with self._lock:
            if time.monotonic() < self._next_at:
                return
            self._next_at = time.monotonic() + FACET_SYNC_SECONDS
        threading.Thread(target=self.run, name="facet-sync", daemon=True).start()

    @staticmethod
    def run() -> None:
        try:
            connection = connect_facets()
            try:
                sync_facets(connection, log=lambda *_: None)
            finally:
                connection.close()
        except (psycopg2.Error, config.SettingError) as exc:
            # 실패해도 조회는 이전 내용으로 계속된다. 밀린 분은 다음 차례에 함께 반영된다.
            print(f"[facets] {type(exc).__name__}: {exc}", file=sys.stderr)


class Cached:
    """계산이 무거운 값을 잠깐 기억한다. 동시에 여러 요청이 와도 한 번만 계산한다."""

    def __init__(self, seconds: float, load: Callable[[], dict[str, Any]]) -> None:
        self.seconds, self.load = seconds, load
        self._lock = threading.Lock()
        self._value: dict[str, Any] | None = None
        self._expires_at = 0.0

    def get(self) -> dict[str, Any]:
        with self._lock:
            if self._value is None or time.monotonic() >= self._expires_at:
                self._value = self.load()
                self._expires_at = time.monotonic() + self.seconds
            return self._value

    def forget(self) -> None:
        with self._lock:
            self._value = None


def load_stats() -> dict[str, Any]:
    with database() as connection:
        return queries.stats(connection)


facets = FacetSync()
stats_cache = Cached(STATS_CACHE_SECONDS, load_stats)


# ── 조회 ──


@app.get("/api/stats")
def stats() -> JSONResponse:
    facets.request()
    return JSONResponse(stats_cache.get())


@app.get("/api/companies")
def companies_page(
    query: Annotated[str, Query(max_length=200)] = "",
    region: Annotated[list[str], Query()] = [],
    district: Annotated[list[str], Query()] = [],
    industry: Annotated[list[str], Query()] = [],
    scale: Annotated[list[str], Query()] = [],
    status: Annotated[list[str], Query()] = [],
    contact: Annotated[list[str], Query()] = [],
    employees: Annotated[list[str], Query()] = [],
    sort: str = "name",
    page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
) -> JSONResponse:
    facets.request()
    wanted = queries.CompanyFilter(
        query, region, district, industry, scale, status, contact, employees
    )
    with database() as connection:
        return JSONResponse(
            queries.company_page(connection, wanted, sort=sort, page=page, page_size=page_size)
        )


@app.get("/api/companies/{crno}")
def company_detail(crno: str) -> JSONResponse:
    with database() as connection:
        found = queries.companies(connection, [crno.strip()])
    if not found:
        raise HTTPException(status_code=404, detail="기업을 찾을 수 없습니다")
    return JSONResponse(found[0])


@app.get("/api/companies/{crno}/financial-history")
def financial_history(crno: str) -> JSONResponse:
    with database() as connection:
        entries = queries.financial_history(connection, crno.strip())
    return JSONResponse({"crno": crno.strip(), "entries": entries})


@app.get("/api/health")
def health() -> dict[str, Any]:
    with database() as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT (SELECT count(*) FROM public.companies), (SELECT count(*) FROM public.contacts)"
        )
        companies, contacts = cursor.fetchone()
    return {"status": "ok", "companies": companies, "contacts": contacts}


# ── 수집 실행·중지 ──
#
# 로그인이 없는 서버라서 실행·중지와 로그 보기는 이 컴퓨터의 브라우저에만 연다.
# 외부에 공유한 주소(터널·사내망)나 다른 웹사이트가 몰래 보낸 요청은 거절한다.

TUNNEL_HEADERS = ("forwarded", "ngrok-trace-id", "cf-ray", "cf-connecting-ip")


def is_this_computer(host: str | None) -> bool:
    if host == "localhost":
        return True
    try:
        address = ipaddress.ip_address(host or "")
    except ValueError:
        return False
    return (getattr(address, "ipv4_mapped", None) or address).is_loopback  # ::ffff:127.0.0.1도


def forwarded_from_elsewhere(request: Request) -> bool:
    """중간에 거쳐 온 요청이 다른 컴퓨터에서 시작됐는지. 개발 서버(npm run dev)도 중간에 선다."""
    if any(header in request.headers for header in TUNNEL_HEADERS):
        return True
    clients = [item.strip() for item in ",".join(request.headers.getlist("x-forwarded-for")).split(",")]
    hosts = [urlsplit(f"//{host.strip()}").hostname for host in request.headers.getlist("x-forwarded-host")]
    if clients == [""]:  # 거쳐 왔다면서 어디서 왔는지 말하지 않는다
        return bool(hosts) or "x-forwarded-proto" in request.headers
    return not all(map(is_this_computer, [*clients, *hosts]))


def from_this_computer(request: Request) -> bool:
    origin = request.headers.get("origin")
    return (
        request.client is not None
        and is_this_computer(request.client.host)
        and is_this_computer(urlsplit(f"//{request.headers.get('host', '')}").hostname)
        and (origin is None or is_this_computer(urlsplit(origin).hostname))
        and not forwarded_from_elsewhere(request)
    )


def can_control_pipeline(request: Request) -> bool:
    return config.env_flag("DASHBOARD_ALLOW_REMOTE_PIPELINE") or from_this_computer(request)


def require_control(request: Request) -> None:
    if not can_control_pipeline(request):
        raise HTTPException(
            status_code=403,
            detail="수집 실행·중지는 서버를 켠 컴퓨터에서 http://127.0.0.1 주소로 접속했을 때만 됩니다.",
        )


class PipelineRunRequest(BaseModel):
    limit: int | None = Field(default=None, gt=0)
    dry_run: bool = False
    # 기본은 신규 기업만. 이미 저장된 결과를 실수로 덮어쓰지 않게 한다
    skip_existing: bool = True


@app.get("/api/pipeline/status")
def pipeline_status(request: Request) -> JSONResponse:
    result = pipeline.status()
    result["can_control"] = can_control_pipeline(request)
    if result["current"] and result["can_control"]:
        result["current"]["log_tail"] = pipeline.log_tail(result["current"]["run_id"])
    return JSONResponse(result)


@app.post("/api/pipeline/run", dependencies=[Depends(require_control)])
def pipeline_run(options: PipelineRunRequest) -> JSONResponse:
    try:
        run_id = pipeline.start(
            limit=options.limit, skip_existing=options.skip_existing, dry_run=options.dry_run
        )
    except PipelineError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return JSONResponse({"run_id": run_id})


@app.post("/api/pipeline/stop", dependencies=[Depends(require_control)])
def pipeline_stop() -> JSONResponse:
    try:
        return JSONResponse({"stopping": pipeline.stop()})
    except PipelineError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# ── 연결 설정과 자료 준비 ──
#
# 비밀번호와 키를 다루므로 DASHBOARD_ALLOW_REMOTE_PIPELINE과 상관없이 이 컴퓨터에서만 된다.


def require_this_computer(request: Request) -> None:
    if not from_this_computer(request):
        raise HTTPException(
            status_code=403,
            detail="연결 설정은 서버를 켠 컴퓨터에서 http://127.0.0.1 주소로 접속했을 때만 볼 수 있습니다.",
        )


this_computer_only = [Depends(require_this_computer)]


class SettingsRequest(BaseModel):
    """빈 값은 그대로 둔다는 뜻이다."""

    host: str = ""
    port: str = ""
    database: str = ""
    password: str = ""
    api_key: str = ""


class PrepareRequest(BaseModel):
    step: Literal["database", "companies", "finance"]
    reset_passwords: bool = False


@app.get("/api/settings", dependencies=this_computer_only)
def read_settings() -> JSONResponse:
    return JSONResponse(settings.current())


@app.post("/api/settings", dependencies=this_computer_only)
def save_settings(values: SettingsRequest) -> JSONResponse:
    try:
        settings.save(values.model_dump())
    except config.SettingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f".env 파일에 쓰지 못했습니다 ({exc.strerror})") from exc
    stats_cache.forget()
    return JSONResponse(settings.current())


@app.get("/api/settings/database", dependencies=this_computer_only)
def check_database() -> JSONResponse:
    return JSONResponse(settings.check_database())


@app.post("/api/settings/check-key", dependencies=this_computer_only)
def check_api_key() -> JSONResponse:
    try:
        return JSONResponse({"services": settings.check_api_key()})
    except config.SettingError as exc:
        raise HTTPException(status_code=400, detail="먼저 API 키를 입력하세요") from exc


@app.get("/api/prepare/status", dependencies=this_computer_only)
def prepare_status() -> JSONResponse:
    current = pipeline.status("prepare")["current"]
    if current:
        current["log_tail"] = pipeline.log_tail(current["run_id"])
    crawling = pipeline.status()["running"]
    return JSONResponse({"current": current, "steps": pipeline.steps(), "crawling": crawling})


@app.post("/api/prepare/run", dependencies=this_computer_only)
def prepare_run(options: PrepareRequest) -> JSONResponse:
    try:
        run_id = pipeline.prepare(options.step, reset_passwords=options.reset_passwords)
    except PipelineError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return JSONResponse({"run_id": run_id})


@app.post("/api/prepare/stop", dependencies=this_computer_only)
def prepare_stop() -> JSONResponse:
    try:
        return JSONResponse({"stopping": pipeline.stop("prepare")})
    except PipelineError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# ── 화면 ──


@app.get("/", include_in_schema=False)
def dashboard() -> FileResponse:
    index_path = DIST_DIR / "index.html"
    if not index_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="화면이 아직 만들어지지 않았습니다. dashboard_src에서 npm ci && npm run build 를 실행하세요.",
        )
    # 새로 빌드하면 바로 새 화면이 뜨도록, 첫 페이지는 열 때마다 바뀌었는지 확인하게 한다
    return FileResponse(index_path, headers={"Cache-Control": "no-cache"})


@app.get("/favicon.svg", include_in_schema=False)
def favicon() -> FileResponse:
    return FileResponse(config.PROJECT_ROOT / "dashboard_src" / "public" / "favicon.svg")


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
