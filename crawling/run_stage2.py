"""Run Stage 2 extraction from Stage 1 URL candidate manifests.

Stage 2 fetches candidate URLs, saves their HTML, and asks extractor.py to
extract source-preserved text, contacts, and locations. Candidate URLs from
company_intro/contact/location are treated as equal evidence pages.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import re
import time
import urllib.parse
import urllib.robotparser
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from bs4 import BeautifulSoup
from requests import Response

from . import extractor

DEFAULT_STAGE1_DIR = Path("data/output_stage1")
DEFAULT_OUTPUT_DIR = Path("data/output_stage2")
CORE_CATEGORIES = ("company_intro", "contact", "location")
REQUEST_TIMEOUT = 15
REQUEST_DELAY_SECONDS = 0.3
USER_AGENT = "Mozilla/5.0 (compatible; AX-Stage2-Extractor/1.0; +public-company-research)"
TRACKING_QUERY_KEYS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "utm_id", "fbclid", "gclid", "yclid", "msclkid", "igshid",
}
SUMMARY_FIELDNAMES = [
    "company_name", "status", "reason", "pages_fetched", "pages_failed",
    "emails", "phones", "faxes", "locations", "candidate_pages", "url_map_count", "warnings",
]
FINAL_REASONS = {"success", "failed", "check"}
SUCCESS_EMAIL_RE = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.IGNORECASE)
PLACEHOLDER_SUCCESS_EMAIL_RE = re.compile(
    r"^(?:test|example|sample|admin)@|@(?:example|test|sample)\.",
    re.IGNORECASE,
)


def final_reason(value: str, default: str) -> str:
    return value if value in FINAL_REASONS else default

URL_MAP_CATEGORY_LABELS = {
    "product": "제품",
    "business": "사업분야",
    "certification": "인증",
    "facility": "시설",
    "customer_support": "고객지원",
    "recruit": "채용",
    "news": "뉴스",
    "ir": "IR",
    "pdf": "PDF",
    "other": "기타",
}


def safe_filename(value: str) -> str:
    cleaned = re.sub(r"[^\w-]+", "_", value, flags=re.UNICODE).strip("_")
    return cleaned or "company"


def url_hash(url: str) -> str:
    return hashlib.sha1(url.encode("utf-8", errors="ignore")).hexdigest()[:16]


def normalize_fetch_url(url: str) -> str:
    """Normalize only fetch-safe duplicates.

    This removes fragments and common tracking query params, but keeps all
    content-bearing query parameters such as id, idx, bo_table, mid, page, etc.
    """
    cleaned_url = (
        (url or "")
        .strip()
        .replace("？", "?")
        .replace("＆", "&")
        .replace("＝", "=")
        .replace("＃", "#")
    )
    parsed = urllib.parse.urlsplit(cleaned_url)
    scheme = (parsed.scheme or "http").lower()
    netloc = parsed.netloc.lower()
    path = urllib.parse.unquote(parsed.path or "/")
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")

    query_pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    kept_pairs = [
        (key, value)
        for key, value in query_pairs
        if key.lower() not in TRACKING_QUERY_KEYS and not key.lower().startswith("utm_")
    ]
    query = urllib.parse.urlencode(kept_pairs, doseq=True)
    return urllib.parse.urlunsplit((scheme, netloc, path, query, ""))


def same_fetch_group_url(url: str) -> str:
    normalized = normalize_fetch_url(url)
    parsed = urllib.parse.urlsplit(normalized)
    # Default ports do not distinguish content.
    netloc = parsed.netloc
    if parsed.scheme == "http" and netloc.endswith(":80"):
        netloc = netloc[:-3]
    if parsed.scheme == "https" and netloc.endswith(":443"):
        netloc = netloc[:-4]
    return urllib.parse.urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, ""))


def stage1_json_files(stage1_dir: Path) -> list[Path]:
    return sorted(path for path in stage1_dir.glob("*.json") if not path.name.startswith("_"))


def load_stage1(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def normalize_url_map(stage1: dict[str, Any]) -> dict[str, list[str]]:
    url_map = stage1.get("url_map") or {}
    if not isinstance(url_map, dict):
        return {}

    normalized: dict[str, list[str]] = {label: [] for label in URL_MAP_CATEGORY_LABELS.values()}
    for category, values in url_map.items():
        if not isinstance(category, str):
            continue
        label = URL_MAP_CATEGORY_LABELS.get(category, category)
        normalized.setdefault(label, [])
        urls: list[str] = []
        for value in values or []:
            if isinstance(value, str):
                url = value.strip()
            elif isinstance(value, dict):
                url = str(value.get("url") or "").strip()
            else:
                url = ""
            if url and url not in urls:
                urls.append(url)
        for url in urls:
            if url not in normalized[label]:
                normalized[label].append(url)
    return normalized


def group_candidate_urls(stage1: dict[str, Any]) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    candidate_urls = stage1.get("candidate_urls") or {}

    for category in CORE_CATEGORIES:
        for candidate in candidate_urls.get(category) or []:
            url = (candidate.get("url") or "").strip()
            if not url:
                continue
            fetch_url = normalize_fetch_url(url)
            key = same_fetch_group_url(fetch_url)
            item = grouped.setdefault(
                key,
                {
                    "fetch_url": fetch_url,
                    "original_urls": [],
                    "stage1_categories": [],
                    "source_candidates": [],
                },
            )
            if url not in item["original_urls"]:
                item["original_urls"].append(url)
            if category not in item["stage1_categories"]:
                item["stage1_categories"].append(category)
            item["source_candidates"].append(
                {
                    "original_url": url,
                    "stage1_category": category,
                    "link_text": candidate.get("link_text", ""),
                    "score": candidate.get("score"),
                    "reason": candidate.get("reason", []),
                    "source_url": candidate.get("source_url", ""),
                    "source_type": candidate.get("source_type", ""),
                    "parent_area": candidate.get("parent_area", ""),
                }
            )

    return list(grouped.values())


def base_url_for(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, "/", "", ""))


class RobotsCache:
    def __init__(self) -> None:
        self._cache: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._session = requests.Session()

    def get(self, url: str) -> urllib.robotparser.RobotFileParser | None:
        return None

    def can_fetch(self, url: str) -> bool:
        # robots.txt checks are disabled for this pipeline.
        return True


def decode_response_text(resp: Response) -> str:
    content_type = resp.headers.get("Content-Type", "")
    if "charset=" not in content_type.lower():
        resp.encoding = resp.apparent_encoding
    return resp.text


def detect_error_document(html: str, final_url: str) -> str:
    lowered_url = final_url.lower()
    text = re.sub(r"\s+", " ", BeautifulSoup(html, "lxml").get_text(" ", strip=True)).lower()

    if "errdoc.gabia.io/403.html" in lowered_url:
        return "blocked_error_page:gabia_403"
    if (
        "403 forbidden" in text
        and "요청한 페이지에 접근 권한이 없습니다" in text
        and "hosting@gabia.com" in text
    ):
        return "blocked_error_page:gabia_403"
    if "403 forbidden" in text and "access denied" in text:
        return "blocked_error_page:403"
    return ""


def fetch_html(session: requests.Session, url: str) -> tuple[str, str, str, list[str]]:
    warnings: list[str] = []
    try:
        resp = session.get(url, timeout=REQUEST_TIMEOUT, headers={"User-Agent": USER_AGENT}, allow_redirects=True)
    except requests.exceptions.SSLError:
        resp = session.get(
            url,
            timeout=REQUEST_TIMEOUT,
            headers={"User-Agent": USER_AGENT},
            allow_redirects=True,
            verify=False,
        )
        warnings.append("tls_verify_disabled")
    except requests.RequestException as exc:
        return "", url, f"{type(exc).__name__}: {exc}", warnings

    if resp.status_code >= 400:
        return "", resp.url, f"http_{resp.status_code}", warnings

    content_type = resp.headers.get("Content-Type", "").lower()
    if content_type and "html" not in content_type and "text/" not in content_type:
        return "", resp.url, f"non_html_content_type:{content_type}", warnings

    html = decode_response_text(resp)
    error_document = detect_error_document(html, resp.url)
    if error_document:
        return "", resp.url, error_document, warnings

    return html, resp.url, "", warnings


def save_html(html: str, pages_dir: Path, company_name: str, url: str) -> str:
    company_dir = pages_dir / safe_filename(company_name)
    company_dir.mkdir(parents=True, exist_ok=True)
    path = company_dir / f"{url_hash(url)}.html"
    path.write_text(html, encoding="utf-8")
    return str(path)


def synthetic_stage1_text_page(stage1: dict[str, Any]) -> dict[str, Any] | None:
    landing_sections = stage1.get("landing_contact_sections") or []
    footer_sections = stage1.get("footer_sections") or []
    structured_sections = stage1.get("structured_data_sections") or []
    parts: list[str] = []

    for section in landing_sections:
        text = (section.get("text") or "").strip()
        if text:
            parts.append(f"<section>{html.escape(text)}</section>")
    for section in footer_sections:
        text = (section.get("text") or "").strip()
        if text:
            parts.append(f"<footer>{html.escape(text)}</footer>")
    for section in structured_sections:
        text = (section.get("text") or "").strip()
        if text:
            parts.append(f"<section>{html.escape(text)}</section>")

    if not parts:
        return None

    url = stage1.get("landing_url") or stage1.get("homepage") or ""
    return {
        "url": url,
        "fetch_url": url,
        "final_url": url,
        "original_urls": [url] if url else [],
        "stage1_categories": ["stage1_landing_text"],
        "source_candidates": [],
        "status": "stage1_text",
        "reason": "",
        "html": "<html><body>" + "\n".join(parts) + "</body></html>",
        "html_saved_path": "",
    }


def build_pages(
    stage1: dict[str, Any],
    output_dir: Path,
    save_pages: bool,
    include_stage1_text: bool,
    robots: RobotsCache,
) -> tuple[list[dict[str, Any]], list[str]]:
    company_name = stage1.get("company_name") or "company"
    pages_dir = output_dir / "pages"
    pages: list[dict[str, Any]] = []
    warnings: list[str] = []
    session = requests.Session()

    for group in group_candidate_urls(stage1):
        fetch_url = group["fetch_url"]
        page: dict[str, Any] = {
            "url": fetch_url,
            "fetch_url": fetch_url,
            "final_url": fetch_url,
            "original_urls": group["original_urls"],
            "stage1_categories": group["stage1_categories"],
            "source_candidates": group["source_candidates"],
            "status": "pending",
            "reason": "",
            "html": "",
            "html_saved_path": "",
        }

        html, final_url, error, fetch_warnings = fetch_html(session, fetch_url)
        warnings.extend(fetch_warnings)
        page["final_url"] = final_url
        if error:
            page["status"] = "fetch_failed"
            page["reason"] = error
        else:
            page["status"] = "fetched"
            page["html"] = html
            if save_pages:
                page["html_saved_path"] = save_html(html, pages_dir, company_name, final_url)
        pages.append(page)
        time.sleep(REQUEST_DELAY_SECONDS)

    if include_stage1_text:
        synthetic = synthetic_stage1_text_page(stage1)
        if synthetic is not None:
            pages.append(synthetic)

    return pages, list(dict.fromkeys(warnings))


def strip_internal_resolution(profile: dict[str, Any]) -> dict[str, Any]:
    profile.pop("homepage_resolution", None)
    return profile


def is_valid_success_email(candidate: Any) -> bool:
    if isinstance(candidate, dict):
        if candidate.get("is_placeholder"):
            return False
        value = str(candidate.get("normalized") or candidate.get("value") or "")
    else:
        value = str(candidate or "")
    email = value.strip().lower()
    return bool(
        SUCCESS_EMAIL_RE.fullmatch(email)
        and not PLACEHOLDER_SUCCESS_EMAIL_RE.search(email)
    )


def has_email_or_sns(profile: dict[str, Any], sns_links: list[Any]) -> bool:
    contacts = profile.get("contact_candidates") or {}
    if any(is_valid_success_email(candidate) for candidate in contacts.get("emails") or []):
        return True
    for point in profile.get("contact_point_candidates") or []:
        if not isinstance(point, dict):
            continue
        if any(is_valid_success_email(candidate) for candidate in point.get("emails") or []):
            return True
    return bool(sns_links)


def merge_contact_candidates(
    primary: dict[str, Any],
    extra: dict[str, Any],
) -> dict[str, list[dict[str, Any]]]:
    merged: dict[str, list[dict[str, Any]]] = {}
    for category in ("emails", "phones", "faxes"):
        records: dict[str, dict[str, Any]] = {}
        for item in [*(primary.get(category) or []), *(extra.get(category) or [])]:
            if not isinstance(item, dict):
                continue
            key = str(item.get("normalized") or item.get("value") or "").strip().lower()
            if not key:
                continue
            if key not in records:
                records[key] = dict(item)
                continue
            existing = records[key]
            for source_url in item.get("source_urls") or []:
                if source_url and source_url not in existing.setdefault("source_urls", []):
                    existing["source_urls"].append(source_url)
            existing_evidence = existing.setdefault("evidence", [])
            seen_evidence = {
                (evidence.get("source_url"), evidence.get("context"))
                for evidence in existing_evidence
                if isinstance(evidence, dict)
            }
            for evidence in item.get("evidence") or []:
                if not isinstance(evidence, dict):
                    continue
                evidence_key = (evidence.get("source_url"), evidence.get("context"))
                if evidence_key not in seen_evidence:
                    existing_evidence.append(evidence)
                    seen_evidence.add(evidence_key)
        merged[category] = list(records.values())
    return merged


def passthrough_skipped_profile(stage1: dict[str, Any], source_label: str, company_name: str, reason: str) -> dict[str, Any]:
    contact_candidates = stage1.get("contact_candidates") or {"emails": [], "phones": [], "faxes": []}
    contact_points = stage1.get("contact_point_candidates") or []
    sns_links = stage1.get("sns_links") or []
    has_contact_info = has_email_or_sns(
        {
            "contact_candidates": contact_candidates,
            "contact_point_candidates": contact_points,
        },
        sns_links,
    )
    if has_contact_info:
        resolved_reason = "success"
        resolved_status = "completed"
    else:
        resolved_reason = "check" if stage1.get("homepage") or stage1.get("selected_url") else "failed"
        resolved_status = "skipped"
    return strip_internal_resolution({
        "company_name": company_name,
        "homepage": stage1.get("homepage") or "",
        "source_type": stage1.get("source_type", ""),
        "saramin_resolution": stage1.get("saramin_resolution") or {},
        "bizno_resolution": stage1.get("bizno_resolution") or {},
        "jobkorea_resolution": stage1.get("jobkorea_resolution") or {},
        "incruit_resolution": stage1.get("incruit_resolution") or {},
        "perplexity_resolution": stage1.get("perplexity_resolution") or {},
        "sns_links": sns_links,
        "stage1": {
            "file": source_label,
            "status": stage1.get("status", ""),
            "reason": stage1.get("reason", ""),
        },
        "status": resolved_status,
        "reason": resolved_reason,
        "candidate_pages": [],
        "url_map": normalize_url_map(stage1),
        "footer_texts": [],
        "contact_candidates": contact_candidates,
        "contact_point_candidates": contact_points,
        "location_candidates": [],
        "meta": {"processed_at": datetime.now(timezone.utc).isoformat(), "warnings": []},
    })


def stage2_skip_reason(stage1: dict[str, Any], pages: list[dict[str, Any]]) -> str:
    return "check" if stage1.get("homepage") or stage1.get("selected_url") else "failed"


def stage2_completed_reason(stage1: dict[str, Any]) -> str:
    return "success"


def process_stage1_file(path: Path, output_dir: Path, save_pages: bool, include_stage1_text: bool, robots: RobotsCache) -> dict[str, Any]:
    return process_stage1_data(
        load_stage1(path),
        output_dir,
        save_pages,
        include_stage1_text,
        robots,
        source_label=str(path),
        fallback_name=path.stem,
    )


def process_stage1_data(
    stage1: dict[str, Any],
    output_dir: Path,
    save_pages: bool,
    include_stage1_text: bool,
    robots: RobotsCache,
    *,
    source_label: str = "",
    fallback_name: str = "",
) -> dict[str, Any]:
    """Stage2 처리 본체.

    Stage1을 디스크에 쓰지 않고 메모리로 넘기려면 이 함수를 직접 호출한다.
    source_label은 프로파일의 stage1.file 자리에 기록되는 출처 표시다.
    """
    company_name = stage1.get("company_name") or fallback_name

    if stage1.get("source_type") == "bizno_only" or (
        stage1.get("method") == "bizno_business_number" and not stage1.get("selected_url")
    ):
        profile = dict(stage1)
        profile.update(
            {
                "company_name": company_name,
                "homepage": stage1.get("homepage") or stage1.get("selected_url") or None,
                "source_type": "bizno_only",
                "reason": "check" if stage1.get("homepage") or stage1.get("selected_url") else "failed",
                "stage1": {
                    "file": source_label,
                    "status": stage1.get("status", ""),
                    "reason": stage1.get("reason", ""),
                },
                "candidate_pages": [],
                "url_map": stage1.get("url_map") or {},
                "footer_texts": [],
                "contact_candidates": {"emails": [], "phones": [], "faxes": []},
                "contact_point_candidates": [],
                "location_candidates": [],
                "meta": {
                    "processed_at": datetime.now(timezone.utc).isoformat(),
                    "warnings": [],
                    "bizno_passthrough": True,
                },
            }
        )
        return strip_internal_resolution(profile)

    if stage1.get("status") == "skipped":
        return passthrough_skipped_profile(
            stage1,
            source_label,
            company_name,
            stage1.get("reason") or "Stage1에서 스킵됨",
        )

    if stage1.get("status") not in {"ready", "1차"}:
        return passthrough_skipped_profile(
            stage1,
            source_label,
            company_name,
            stage1.get("reason") or "Stage1에서 홈페이지 처리 준비가 되지 않음",
        )

    pages, warnings = build_pages(stage1, output_dir, save_pages, include_stage1_text, robots)
    profile = extractor.extract_stage2_profile(
        pages,
        company_name=company_name,
        homepage=stage1.get("homepage") or "",
    )
    profile["contact_candidates"] = merge_contact_candidates(
        profile.get("contact_candidates") or {},
        stage1.get("contact_candidates") or {},
    )
    pages_fetched = sum(1 for page in pages if page.get("status") in {"fetched", "stage1_text"})
    pages_failed = sum(1 for page in pages if page.get("status") == "fetch_failed")
    pages_skipped = sum(1 for page in pages if page.get("status") == "skipped")
    stage1_sns_links = stage1.get("sns_links") or []
    has_contact_info = has_email_or_sns(profile, stage1_sns_links)
    no_contact_reason = stage2_skip_reason(stage1, pages)

    profile.update(
        {
            "source_type": stage1.get("source_type", ""),
            "saramin_resolution": stage1.get("saramin_resolution") or {},
            "bizno_resolution": stage1.get("bizno_resolution") or {},
            "jobkorea_resolution": stage1.get("jobkorea_resolution") or {},
            "incruit_resolution": stage1.get("incruit_resolution") or {},
            "perplexity_resolution": stage1.get("perplexity_resolution") or {},
            "sns_links": stage1_sns_links,
            "stage1": {
                "file": source_label,
                "status": stage1.get("status", ""),
                "reason": stage1.get("reason", ""),
            },
            "url_map": normalize_url_map(stage1),
            "status": "completed" if has_contact_info else "skipped",
            "reason": stage2_completed_reason(stage1) if has_contact_info else no_contact_reason,
            "meta": {
                "processed_at": datetime.now(timezone.utc).isoformat(),
                "candidate_url_groups": len(group_candidate_urls(stage1)),
                "pages_fetched": pages_fetched,
                "pages_failed": pages_failed,
                "pages_skipped": pages_skipped,
                "warnings": warnings,
            },
        }
    )
    return strip_internal_resolution(profile)


def summary_row(profile: dict[str, Any]) -> dict[str, Any]:
    contacts = profile.get("contact_candidates") or {}
    meta = profile.get("meta") or {}
    url_map = profile.get("url_map") or {}
    return {
        "company_name": profile.get("company_name", ""),
        "status": profile.get("status", ""),
        "reason": profile.get("reason", ""),
        "pages_fetched": meta.get("pages_fetched", 0),
        "pages_failed": meta.get("pages_failed", 0),
        "emails": len(contacts.get("emails") or []),
        "phones": len(contacts.get("phones") or []),
        "faxes": len(contacts.get("faxes") or []),
        "locations": len(profile.get("location_candidates") or []),
        "candidate_pages": len(profile.get("candidate_pages") or []),
        "url_map_count": sum(len(values or []) for values in url_map.values()),
        "warnings": "; ".join(meta.get("warnings") or []),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run Stage 2 extraction from Stage 1 JSON manifests")
    parser.add_argument("--stage1-dir", default=str(DEFAULT_STAGE1_DIR))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--company", default="", help="Process only files whose company name or filename contains this text")
    parser.add_argument("--resume-existing", action="store_true")
    parser.add_argument("--no-save-pages", action="store_true", help="Do not save fetched HTML files")
    parser.add_argument("--no-stage1-text", action="store_true", help="Do not include Stage 1 landing footer/structured text")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    stage1_dir = Path(args.stage1_dir)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    files = stage1_json_files(stage1_dir)
    if args.company:
        needle = args.company.lower()
        files = [
            path for path in files
            if needle in path.stem.lower()
            or needle in (load_stage1(path).get("company_name") or "").lower()
        ]
    files = files[args.offset:]
    if args.limit is not None:
        files = files[:args.limit]

    robots = RobotsCache()
    summary_rows: list[dict[str, Any]] = []
    for index, path in enumerate(files, start=1):
        stage1 = load_stage1(path)
        company_name = stage1.get("company_name") or path.stem
        out_path = output_dir / f"{safe_filename(company_name)}.json"
        if args.resume_existing and out_path.exists():
            print(f"[{index}/{len(files)}] skip existing: {company_name}", flush=True)
            profile = json.loads(out_path.read_text(encoding="utf-8"))
            summary_rows.append(summary_row(profile))
            continue

        print(f"[{index}/{len(files)}] {company_name}", flush=True)
        profile = process_stage1_file(
            path,
            output_dir,
            save_pages=not args.no_save_pages,
            include_stage1_text=not args.no_stage1_text,
            robots=robots,
        )
        out_path.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
        summary_rows.append(summary_row(profile))

    summary_path = output_dir / "_summary.csv"
    with summary_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SUMMARY_FIELDNAMES)
        writer.writeheader()
        writer.writerows(summary_rows)

    print(f"done: {len(files)} companies -> {output_dir}")


if __name__ == "__main__":
    main()
