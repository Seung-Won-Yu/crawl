"""기업 1개 처리 워커 — 크롤링 엔진의 심장.

runner.py가 스레드풀로 이 모듈의 process_company()를 호출한다.
처리 순서: 사람인 검색·매칭 → (동시) 비즈노 조회 → 공식 홈페이지 랜딩 크롤
→ Stage2 추출 → payload 병합 → COMPANIES/CONTACTS 행 생성.

2026-08-04 재구성: 구 run.py(stage1 헬퍼) + run_saramin_only_pipeline.py(사람인
매칭/행 헬퍼) + run_saramin_parallel_test.py(병렬 워커) + preprocessed_company_
fallback.py(DB 값 폴백)를 한 모듈로 합쳤다. CSV 전용 폴백 체인(잡코리아/
인크루트/Perplexity)은 현행 파이프라인에서 쓰지 않아 제거했다 — 전체 버전은
원본 crawling_project에 있다.
"""
from __future__ import annotations

import csv
import json
import random
import re
import sys
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
VENV_SITE_PACKAGES = PROJECT_ROOT / ".venv" / "Lib" / "site-packages"
if VENV_SITE_PACKAGES.exists():
    sys.path.append(str(VENV_SITE_PACKAGES))

import requests

from payload import postgres_payload

from . import bizno_resolver
from . import build_llm_payload
from . import crawler
from . import run_stage2
from . import saramin_resolver

BLOCKED_STATUS_CODES = {403, 429, 503}
BLOCK_PAGE_MARKERS = ("captcha", "access denied", "unusual traffic")
FINAL_REASONS = {"success", "failed", "check"}


# ---------------------------------------------------------------------------
# 공용 헬퍼 (구 run.py)
# ---------------------------------------------------------------------------

def final_reason(value: str, default: str) -> str:
    return value if value in FINAL_REASONS else default


def row_value(row: dict[str, Any], *names: str) -> str:
    for name in names:
        value = row.get(name)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def load_companies(csv_path: Path, limit: int | None, offset: int) -> list[dict[str, str]]:
    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    rows = rows[offset:]
    if limit is not None:
        rows = rows[:limit]
    return rows


def compact_text_sections(sections: list[dict[str, Any]]) -> list[dict[str, str]]:
    compacted: list[dict[str, str]] = []
    for section in sections:
        text = str(section.get("text") or "").strip()
        source_url = str(section.get("source_url") or section.get("url") or "").strip()
        if text:
            compacted.append({"text": text, "source_url": source_url})
    return compacted


def compact_saramin_resolution(resolution: dict[str, Any]) -> dict[str, Any]:
    if not resolution:
        return {}
    compacted = {
        "status": resolution.get("status", ""),
        "selected_url": resolution.get("selected_url", ""),
        "homepage_found": resolution.get("homepage_found", False),
        "homepage_url": resolution.get("homepage_url", ""),
        "fields": resolution.get("fields") or {},
        "match": resolution.get("match") or {},
        "reason": resolution.get("reason", ""),
    }
    return {key: value for key, value in compacted.items() if value not in ("", None, {}, [])}


def compact_bizno_resolution(resolution: dict[str, Any], include_fields: bool = True) -> dict[str, Any]:
    if not resolution:
        return {}
    compacted = {
        "status": resolution.get("status", ""),
        "bizno_url": resolution.get("bizno_url", ""),
        "homepage_found": bool(resolution.get("selected_url")),
        "homepage_url": resolution.get("selected_url", ""),
        "fields": resolution.get("fields") or {} if include_fields else {},
        "reason": resolution.get("reason", ""),
    }
    return {key: value for key, value in compacted.items() if value not in ("", None, {}, [])}


def empty_url_map() -> dict[str, list[str]]:
    return {category: [] for category in crawler.EXTRA_CATEGORIES}


def profile_from_homepage_contact(
    *,
    name: str,
    business_number: str,
    input_address: str,
    input_homepage: str,
    homepage_url: str,
    source_type: str,
    reason: str,
    saramin_resolution: dict[str, Any] | None = None,
    bizno_resolution: dict[str, Any] | None = None,
    bizno_include_fields: bool = True,
    homepage_landing_timeout: float | None = None,
) -> dict[str, Any]:
    """공식 홈페이지 랜딩을 크롤링해 stage1 프로필을 만든다."""
    result = crawler.crawl_company(
        name,
        homepage_url,
        target_categories=(),
        landing_timeout_seconds=homepage_landing_timeout,
    )
    reason_value = final_reason(reason, "check")
    if getattr(result, "status", "1차") != "1차":
        reason_value = "check"
    profile = {
        "company_name": name,
        "business_number": business_number,
        "input_address": input_address,
        "input_homepage": input_homepage,
        "homepage": result.homepage,
        "landing_url": result.landing_url,
        "status": "ready",
        "reason": reason_value,
        "source_type": source_type,
        "candidate_urls": {},
        "url_map": result.extra_urls,
        "landing_contact_sections": compact_text_sections(result.landing_text_sections),
        "sns_links": result.sns_links,
        "footer_sections": [],
    }
    if saramin_resolution is not None:
        profile["saramin_resolution"] = compact_saramin_resolution(saramin_resolution)
    if bizno_resolution is not None:
        profile["bizno_resolution"] = compact_bizno_resolution(
            bizno_resolution,
            include_fields=bizno_include_fields,
        )
    return profile


# ---------------------------------------------------------------------------
# 사람인 매칭 (구 run_saramin_only_pipeline.py)
# ---------------------------------------------------------------------------

ADDRESS_REGION_ALIASES = {
    "서울시": "서울특별시",
    "부산시": "부산광역시",
    "대구시": "대구광역시",
    "인천시": "인천광역시",
    "광주시": "광주광역시",
    "대전시": "대전광역시",
    "울산시": "울산광역시",
    "세종시": "세종특별자치시",
    "경기": "경기도",
    "강원": "강원특별자치도",
    "충북": "충청북도",
    "충남": "충청남도",
    "전북": "전북특별자치도",
    "전남": "전라남도",
    "경북": "경상북도",
    "경남": "경상남도",
    "제주": "제주특별자치도",
}
ADDRESS_PARENTHETICAL_RE = re.compile(r"\([^)]*\)|\[[^]]*\]")
ADDRESS_POSTCODE_RE = re.compile(r"^(?:우편번호\s*)?\d{5}\s+")
ADDRESS_NON_WORD_RE = re.compile(r"[^0-9a-z가-힣]")


def normalize_address_for_similarity(value: str) -> str:
    """Normalize common Korean address notation differences before comparison."""
    text = unicodedata.normalize("NFKC", str(value or "")).strip().lower()
    text = ADDRESS_POSTCODE_RE.sub("", text)
    text = text.replace("대한민국", "").replace("지도보기", "")
    text = ADDRESS_PARENTHETICAL_RE.sub("", text)
    for alias, canonical in ADDRESS_REGION_ALIASES.items():
        if text == alias or text.startswith(alias + " "):
            text = canonical + text[len(alias):]
            break
    return ADDRESS_NON_WORD_RE.sub("", text)


def address_similarity(expected: str, actual: str) -> float:
    expected_key = normalize_address_for_similarity(expected)
    actual_key = normalize_address_for_similarity(actual)
    if not expected_key or not actual_key:
        return 0.0
    if expected_key == actual_key:
        return 1.0
    return SequenceMatcher(None, expected_key, actual_key).ratio()


def select_saramin_candidate(
    candidates: list[saramin_resolver.SaraminCandidate],
    csv_address: str,
    *,
    address_match_threshold: float,
) -> tuple[saramin_resolver.SaraminCandidate | None, str, float]:
    representative_matches = [candidate for candidate in candidates if candidate.representative_match]
    if representative_matches:
        selected = max(representative_matches, key=lambda candidate: candidate.name_score)
        return selected, "representative", address_similarity(csv_address, selected.address)

    scored_candidates = [
        (address_similarity(csv_address, candidate.address), index, candidate)
        for index, candidate in enumerate(candidates)
        if candidate.address.strip()
    ]
    if not scored_candidates:
        return None, "", 0.0

    address_score, _, selected = max(scored_candidates, key=lambda item: (item[0], -item[1]))
    if address_score < address_match_threshold:
        return None, "", address_score
    return selected, "address_similarity", address_score


def resolve_saramin_company(
    company_name: str,
    csv_address: str,
    csv_representative: str,
    *,
    timeout: int,
    session: requests.Session,
    address_match_threshold: float,
) -> dict[str, Any]:
    result = saramin_resolver.result_base(company_name, csv_address, csv_representative)
    if not company_name.strip():
        result["reason"] = "missing_company_name"
        return result
    if not csv_representative.strip() and not csv_address.strip():
        result["reason"] = "missing_representative_and_address"
        return result

    try:
        response = session.get(
            result["search_url"],
            timeout=timeout,
            headers=saramin_resolver.REQUEST_HEADERS,
        )
        if response.status_code >= 400:
            result["reason"] = f"search_http_{response.status_code}"
            return result

        candidates = saramin_resolver.parse_search_results(
            response.text,
            response.url,
            company_name,
            csv_address,
            csv_representative,
        )
        selected, match_method, address_score = select_saramin_candidate(
            candidates,
            csv_address,
            address_match_threshold=address_match_threshold,
        )
        if selected is None:
            result["reason"] = "no_matching_saramin_company"
            result["match"] = {
                "method": "address_similarity",
                "address_score": round(address_score, 4),
                "address_threshold": address_match_threshold,
            }
            return result

        result.update(
            {
                "status": "completed",
                "reason": "saramin_company_selected",
                "saramin_url": selected.detail_url,
                "selected_url": selected.detail_url,
                "selected_company_name": selected.company_name,
                "saramin_region": selected.region,
                "saramin_representative": selected.representative,
                "fields": dict(selected.fields),
                "match": {
                    "method": match_method,
                    "name_score": round(selected.name_score, 4),
                    "address_score": round(address_score, 4),
                    "address_threshold": address_match_threshold,
                    "csv_region": result["csv_region"],
                    "saramin_region": selected.region,
                    "csv_address": csv_address,
                    "saramin_address": selected.address,
                    "csv_representative": csv_representative,
                    "saramin_representative": selected.representative,
                    "representative_match": selected.representative_match,
                },
            }
        )

        detail_response = session.get(
            selected.detail_url,
            timeout=timeout,
            headers=saramin_resolver.REQUEST_HEADERS,
        )
        workplace = saramin_resolver.parse_workplace_section(detail_response.text, detail_response.url)
        result["detail_fetch"] = {
            "ok": detail_response.status_code < 400,
            "status_code": detail_response.status_code,
            "final_url": detail_response.url,
            "html_chars": len(detail_response.text or ""),
        }
        if detail_response.status_code >= 400:
            result["reason"] = f"saramin_detail_http_{detail_response.status_code}"
        else:
            result["homepage_url"] = workplace.get("homepage_url", "")
            result["homepage_found"] = workplace.get("homepage_found", False)
            fields = dict(selected.fields)
            fields.update(workplace.get("fields", {}))
            result["fields"] = fields
        return result
    except requests.RequestException as exc:
        result["reason"] = f"request_error:{type(exc).__name__}: {exc}"
        return result


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    temporary_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary_path.replace(path)


def row_inputs(row: dict[str, Any], fallback_index: int) -> dict[str, str]:
    return {
        "company_name": row_value(row, "회사명", "company_name", "name") or f"company_{fallback_index}",
        "business_number": row_value(
            row,
            "사업자번호",
            "사업자등록번호",
            "business_registration_number",
            "business_number",
            "biz_no",
        ),
        "crno": postgres_payload.digits(
            row_value(
                row,
                "법인등록번호",
                "crno",
                "corporate_registration_number",
            )
        ),
        "address": row_value(row, "주소", "기업주소", "address", "registered_address"),
        "representative": row_value(
            row,
            "대표자",
            "대표자명",
            "representative",
            "representative_name",
            "ceo",
            "rep_name",
        ),
        "input_homepage": row_value(row, "홈페이지", "homepage", "website", "url"),
        "csv_phone": row_value(row, "연락처", "전화번호", "phone", "phone_number"),
        "csv_fax": row_value(row, "팩스번호", "fax", "fax_number"),
    }


def empty_stage1_profile(
    inputs: dict[str, str],
    saramin_resolution: dict[str, Any],
    *,
    source_type: str,
) -> dict[str, Any]:
    return {
        "crno": inputs["crno"],
        "company_name": inputs["company_name"],
        "business_number": inputs["business_number"],
        "input_address": inputs["address"],
        "input_homepage": inputs["input_homepage"],
        "homepage": "",
        "landing_url": str(saramin_resolution.get("selected_url") or ""),
        "status": "skipped",
        "reason": "failed",
        "source_type": source_type,
        "candidate_urls": {},
        "url_map": empty_url_map(),
        "landing_contact_sections": [],
        "sns_links": [],
        "footer_sections": [],
        "contact_candidates": {"emails": [], "phones": [], "faxes": []},
        "saramin_resolution": compact_saramin_resolution(saramin_resolution),
    }


def build_saramin_stage1(
    row: dict[str, Any],
    fallback_index: int,
    *,
    session: requests.Session,
    timeout: int,
    homepage_timeout: float,
    address_match_threshold: float,
) -> dict[str, Any]:
    inputs = row_inputs(row, fallback_index)
    resolution = resolve_saramin_company(
        inputs["company_name"],
        inputs["address"],
        inputs["representative"],
        timeout=timeout,
        session=session,
        address_match_threshold=address_match_threshold,
    )

    if resolution.get("status") != "completed":
        return empty_stage1_profile(
            inputs,
            resolution,
            source_type="saramin_only_no_match",
        )

    homepage_url = str(resolution.get("homepage_url") or "").strip()
    if not homepage_url:
        return empty_stage1_profile(
            inputs,
            resolution,
            source_type="saramin_only_no_homepage",
        )

    profile = profile_from_homepage_contact(
        name=inputs["company_name"],
        business_number=inputs["business_number"],
        input_address=inputs["address"],
        input_homepage=inputs["input_homepage"],
        homepage_url=homepage_url,
        source_type="saramin_only_plus_homepage_contact",
        reason="check",
        saramin_resolution=resolution,
        homepage_landing_timeout=homepage_timeout,
    )
    profile["crno"] = inputs["crno"]
    return profile


def failed_stage1(inputs: dict[str, str], exc: Exception) -> dict[str, Any]:
    return {
        "crno": inputs["crno"],
        "company_name": inputs["company_name"],
        "business_number": inputs["business_number"],
        "input_address": inputs["address"],
        "input_homepage": inputs["input_homepage"],
        "homepage": "",
        "landing_url": "",
        "status": "error",
        "reason": "failed",
        "source_type": "saramin_only_error",
        "candidate_urls": {},
        "url_map": empty_url_map(),
        "footer_sections": [],
        "saramin_resolution": {
            "status": "error",
            "reason": f"{type(exc).__name__}: {exc}",
        },
    }


def company_from_db_payload(payload: dict[str, Any]) -> dict[str, Any]:
    companies = payload.get("COMPANY") if isinstance(payload.get("COMPANY"), list) else []
    return companies[0] if companies and isinstance(companies[0], dict) else {}


def append_summary(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    fieldnames = [
        "crno",
        "company_name",
        "status",
        "homepage",
        "stage1_file",
        "stage2_file",
        "company_file",
        "contacts_file",
        "elapsed_seconds",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


# ---------------------------------------------------------------------------
# preprocessed 값 폴백 (구 preprocessed_company_fallback.py)
# ---------------------------------------------------------------------------

def _fallback_text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _fallback_employee_count(value: Any) -> str | None:
    raw = _fallback_text(value)
    if not raw:
        return None
    match = re.search(r"\d[\d,]*", raw)
    if not match:
        return None
    count = int(match.group(0).replace(",", ""))
    if count <= 0:
        return None
    return f"{count}명"


def _fallback_company_type(value: Any) -> str | None:
    return "중소기업" if _fallback_text(value).upper() == "Y" else None


def _fallback_homepage(value: Any) -> str | None:
    return crawler.normalize_homepage(_fallback_text(value))


def apply_company_fallback(
    company: dict[str, Any],
    source: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    """크롤링이 못 채운 빈 필드만 preprocessed 원천값으로 보강한다."""
    result = dict(company)
    changed: list[str] = []

    fallbacks = {
        "owner": _fallback_text(source.get("representative")) or None,
        "company_address": _fallback_text(source.get("registered_address")) or None,
        "industry": _fallback_text(source.get("source_industry")) or None,
        "business_description": _fallback_text(source.get("source_business_overview")) or None,
        "homepage": _fallback_homepage(source.get("homepage")),
        "company_type": _fallback_company_type(source.get("source_small_company_yn")),
        "employee_count": _fallback_employee_count(source.get("source_employee_count")),
    }
    for field, value in fallbacks.items():
        if _fallback_text(result.get(field)) or value is None:
            continue
        result[field] = value
        changed.append(field)

    if "homepage" in changed and _fallback_text(result.get("status")).lower() == "failed":
        original = _fallback_text(result.get("status"))
        result["status"] = "CHECK" if original.isupper() else "check"
        changed.append("status")

    return result, changed


# ---------------------------------------------------------------------------
# 병렬 실행 리소스 (구 run_saramin_parallel_test.py)
# ---------------------------------------------------------------------------

class GlobalRequestGate:
    """Space request start times across every worker."""

    def __init__(self, interval: float, jitter: float, blocked_cooldown: float) -> None:
        self.interval = max(0.0, interval)
        self.jitter = max(0.0, jitter)
        self.blocked_cooldown = max(0.0, blocked_cooldown)
        self._lock = threading.Lock()
        self._next_request_at = 0.0

    def acquire(self) -> None:
        while True:
            with self._lock:
                now = time.monotonic()
                wait_seconds = self._next_request_at - now
                if wait_seconds <= 0:
                    spacing = self.interval + random.uniform(0.0, self.jitter)
                    self._next_request_at = now + spacing
                    return
            time.sleep(wait_seconds)

    def apply_blocked_cooldown(self) -> None:
        if self.blocked_cooldown <= 0:
            return
        with self._lock:
            self._next_request_at = max(
                self._next_request_at,
                time.monotonic() + self.blocked_cooldown,
            )


class GloballyRateLimitedSession(requests.Session):
    """Use a worker-local session with one shared request gate."""

    def __init__(self, gate: GlobalRequestGate) -> None:
        super().__init__()
        self.gate = gate

    def request(self, method: str, url: str, *args: Any, **kwargs: Any) -> requests.Response:
        self.gate.acquire()
        response = super().request(method, url, *args, **kwargs)
        sample = (response.text or "")[:20000].casefold()
        if response.status_code in BLOCKED_STATUS_CODES or any(
            marker in sample for marker in BLOCK_PAGE_MARKERS
        ):
            self.gate.apply_blocked_cooldown()
        return response


class WorkerResources:
    """Create one requests session and Stage2 cache per executor thread."""

    def __init__(
        self,
        gate: GlobalRequestGate,
        bizno_gate: GlobalRequestGate | None = None,
        source_workers: int = 2,
        proxy: str | None = None,
    ) -> None:
        self.gate = gate
        self.bizno_gate = bizno_gate
        # 채용 사이트 요청만 프록시를 태운다. Stage2의 기업 홈페이지 fetch는
        # 별도 세션이라 프록시를 타지 않는다 → 트래픽 비용이 크게 줄고
        # 프록시 대역폭은 사람인 요청에만 쓰인다.
        self.proxy = (proxy or "").strip() or None
        self.source_executor = ThreadPoolExecutor(
            max_workers=max(2, source_workers),
            thread_name_prefix="company-source",
        )
        self.local = threading.local()
        self._sessions: list[GloballyRateLimitedSession] = []
        self._sessions_lock = threading.Lock()

    def session(self) -> GloballyRateLimitedSession:
        session = getattr(self.local, "session", None)
        if session is None:
            session = GloballyRateLimitedSession(self.gate)
            if self.proxy:
                session.proxies = {"http": self.proxy, "https": self.proxy}
            self.local.session = session
            with self._sessions_lock:
                self._sessions.append(session)
        return session

    def robots(self) -> run_stage2.RobotsCache:
        robots = getattr(self.local, "robots", None)
        if robots is None:
            robots = run_stage2.RobotsCache()
            self.local.robots = robots
        return robots

    def acquire_bizno(self) -> None:
        if self.bizno_gate is not None:
            self.bizno_gate.acquire()

    def apply_bizno_blocked_cooldown(self) -> None:
        if self.bizno_gate is not None:
            self.bizno_gate.apply_blocked_cooldown()

    def close(self) -> None:
        self.source_executor.shutdown(wait=True, cancel_futures=True)
        with self._sessions_lock:
            sessions = list(self._sessions)
            self._sessions.clear()
        for session in sessions:
            session.close()


def validate_runtime() -> None:
    try:
        from lxml import etree  # noqa: F401
    except ImportError as exc:
        raise SystemExit(
            "Missing required HTML parser 'lxml'. Install project dependencies with: "
            "python -m pip install -r requirements.txt"
        ) from exc


# ---------------------------------------------------------------------------
# 기업 1개 처리 (사람인 + 비즈노 동시 조회 → 병합)
# ---------------------------------------------------------------------------

def resolve_bizno_for_inputs(
    inputs: dict[str, str],
    *,
    args: Any,
    resources: WorkerResources,
) -> dict[str, Any]:
    if not getattr(args, "resolve_bizno", False):
        return {}

    business_number = inputs.get("business_number", "")
    if len(postgres_payload.digits(business_number)) != 10:
        return {}

    try:
        resources.acquire_bizno()
        resolution = bizno_resolver.resolve_bizno(
            business_number,
            company_name=inputs["company_name"],
            timeout=args.timeout,
        )
    except Exception as exc:
        resolution = {
            "status": "error",
            "method": "bizno_business_number",
            "company_name": inputs["company_name"],
            "business_number": postgres_payload.digits(business_number),
            "bizno_url": bizno_resolver.bizno_url_from_business_number(business_number),
            "fields": {},
            "reason": f"{type(exc).__name__}: {exc}",
        }

    fetch = resolution.get("fetch") if isinstance(resolution.get("fetch"), dict) else {}
    if fetch.get("status_code") in BLOCKED_STATUS_CODES:
        resources.apply_bizno_blocked_cooldown()
    return resolution


def merge_stage1_with_bizno(
    stage1: dict[str, Any],
    inputs: dict[str, str],
    resolution: dict[str, Any],
    *,
    args: Any,
) -> dict[str, Any]:
    if not resolution:
        return stage1

    bizno_homepage = str(resolution.get("selected_url") or "").strip()
    saramin_resolution = (
        stage1.get("saramin_resolution")
        if isinstance(stage1.get("saramin_resolution"), dict)
        else {}
    )

    if not stage1.get("homepage") and bizno_homepage:
        profile = profile_from_homepage_contact(
            name=inputs["company_name"],
            business_number=inputs.get("business_number", ""),
            input_address=inputs["address"],
            input_homepage=inputs["input_homepage"],
            homepage_url=bizno_homepage,
            source_type="saramin_bizno_plus_homepage_contact",
            reason="check",
            bizno_resolution=resolution,
            homepage_landing_timeout=args.homepage_timeout,
        )
        profile["crno"] = inputs["crno"]
        if saramin_resolution:
            profile["saramin_resolution"] = saramin_resolution
        return profile

    enriched = dict(stage1)
    enriched["bizno_resolution"] = compact_bizno_resolution(
        resolution,
        include_fields=True,
    )
    enriched["source_type"] = f"{stage1.get('source_type') or 'saramin'}_bizno_company_info"
    return enriched


def enrich_stage1_with_bizno(
    stage1: dict[str, Any],
    inputs: dict[str, str],
    *,
    args: Any,
    resources: WorkerResources,
) -> dict[str, Any]:
    if stage1.get("bizno_resolution"):
        return stage1
    resolution = resolve_bizno_for_inputs(inputs, args=args, resources=resources)
    return merge_stage1_with_bizno(stage1, inputs, resolution, args=args)


def build_stage1_with_sources(
    row: dict[str, Any],
    inputs: dict[str, str],
    *,
    position: int,
    args: Any,
    resources: WorkerResources,
) -> dict[str, Any]:
    def build_saramin() -> dict[str, Any]:
        try:
            return build_saramin_stage1(
                row,
                args.offset + position,
                session=resources.session(),
                timeout=args.timeout,
                homepage_timeout=args.homepage_timeout,
                address_match_threshold=args.address_match_threshold,
            )
        except Exception as exc:
            if args.stop_on_error:
                raise
            return failed_stage1(inputs, exc)

    if not getattr(args, "resolve_bizno", False):
        return build_saramin()

    # The tasks are independent I/O operations. Final source priority is
    # applied only after both complete, so completion order cannot change data.
    saramin_future = resources.source_executor.submit(build_saramin)
    bizno_future = resources.source_executor.submit(
        resolve_bizno_for_inputs,
        inputs,
        args=args,
        resources=resources,
    )
    stage1 = saramin_future.result()
    bizno_resolution = bizno_future.result()

    return merge_stage1_with_bizno(
        stage1,
        inputs,
        bizno_resolution,
        args=args,
    )


def process_company(
    row: dict[str, Any],
    *,
    position: int,
    total: int,
    args: Any,
    resources: WorkerResources,
    run_dir: Path,
) -> dict[str, Any]:
    inputs = row_inputs(row, args.offset + position)
    if not re.fullmatch(r"\d{13}", inputs["crno"]):
        raise ValueError(
            f"invalid corporate registration number for "
            f"{inputs['company_name']}: {inputs['crno']!r}"
        )

    filename = f"{inputs['crno']}.json"
    stage1_path = run_dir / "stage1" / filename
    stage2_path = run_dir / "stage2" / filename
    # 대량 실행에서 기업당 2개씩 쌓이는 중간 JSON을 만들지 않는 모드.
    # Stage1은 메모리로 Stage2에 전달하고, 페이로드는 호출자가 DB에 직접 커밋한다.
    write_stage_files = not bool(getattr(args, "no_stage_files", False))
    payload_dir = run_dir / "postgresql_payload"
    company_path = payload_dir / "companies" / filename
    contacts_path = payload_dir / "contacts" / filename
    write_payload_files = not bool(getattr(args, "no_payload_files", False))

    if (
        write_payload_files
        and args.resume_existing
        and company_path.exists()
        and contacts_path.exists()
    ):
        return {
            "outcome": "skipped",
            "position": position,
            "company_name": inputs["company_name"],
        }

    started = time.perf_counter()
    try:
        if write_stage_files and args.resume_existing and stage1_path.exists():
            stage1 = json.loads(stage1_path.read_text(encoding="utf-8"))
            stage1 = enrich_stage1_with_bizno(
                stage1,
                inputs,
                args=args,
                resources=resources,
            )
        else:
            stage1 = build_stage1_with_sources(
                row,
                inputs,
                position=position,
                args=args,
                resources=resources,
            )
        if write_stage_files:
            write_json(stage1_path, stage1)

        reuse_stage2 = write_stage_files and args.resume_existing and stage2_path.exists()
        if reuse_stage2 and args.resolve_bizno:
            cached_stage2 = json.loads(stage2_path.read_text(encoding="utf-8"))
            cached_stage1 = cached_stage2.get("stage1")
            cached_stage1_data = (
                cached_stage1.get("data")
                if isinstance(cached_stage1, dict)
                and isinstance(cached_stage1.get("data"), dict)
                else {}
            )
            if cached_stage1_data.get("bizno_resolution"):
                stage2 = cached_stage2
            else:
                reuse_stage2 = False
        elif reuse_stage2:
            stage2 = json.loads(stage2_path.read_text(encoding="utf-8"))

        if reuse_stage2:
            pass
        elif write_stage_files:
            stage2 = run_stage2.process_stage1_file(
                stage1_path,
                run_dir / "stage2",
                save_pages=args.save_pages,
                include_stage1_text=not args.no_stage1_text,
                robots=resources.robots(),
            )
            stage2["crno"] = inputs["crno"]
            write_json(stage2_path, stage2)
        else:
            # 파일 없이 Stage1 dict을 그대로 Stage2에 넘긴다.
            stage2 = run_stage2.process_stage1_data(
                stage1,
                run_dir / "stage2",
                save_pages=args.save_pages,
                include_stage1_text=not args.no_stage1_text,
                robots=resources.robots(),
                source_label=f"memory://{inputs['crno']}",
                fallback_name=inputs["crno"],
            )
            stage2["crno"] = inputs["crno"]
            # build_llm_payload가 Stage1을 디스크에서 다시 읽지 않도록 원본을 실어 보낸다.
            if isinstance(stage2.get("stage1"), dict):
                stage2["stage1"]["data"] = stage1

        merged_payload = build_llm_payload.build_db_payload(stage2, PROJECT_ROOT)
        merged_company = company_from_db_payload(merged_payload)
        company = postgres_payload.build_company_row(
            merged_company,
            {"crno": inputs["crno"], "company_name": inputs["company_name"]},
        )
        company, fallback_fields = apply_company_fallback(company, row)
        contacts = postgres_payload.build_contact_rows(
            merged_company,
            inputs["crno"],
            inputs,
        )
        if write_payload_files:
            postgres_payload.write_postgres_row_files(payload_dir, company, contacts)
        elapsed = round(time.perf_counter() - started, 3)
        return {
            "outcome": "processed",
            "position": position,
            "company_name": inputs["company_name"],
            "status": company.get("status", ""),
            "elapsed": elapsed,
            "company_row": company,
            "contact_rows": contacts,
            "summary": {
                "crno": inputs["crno"],
                "company_name": company.get("company_name") or inputs["company_name"],
                "status": company.get("status", ""),
                "homepage": company.get("homepage") or "",
                "stage1_file": str(stage1_path) if write_stage_files else "",
                "stage2_file": str(stage2_path) if write_stage_files else "",
                "company_file": str(company_path) if write_payload_files else "",
                "contacts_file": str(contacts_path) if write_payload_files else "",
                "elapsed_seconds": elapsed,
            },
        }
    except Exception as exc:
        return {
            "outcome": "failed",
            "position": position,
            "company_name": inputs["company_name"],
            "error": f"{type(exc).__name__}: {exc}",
        }
