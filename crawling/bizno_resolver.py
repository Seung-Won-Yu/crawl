from __future__ import annotations

import argparse
import html
import json
import re
import sys
import urllib.parse
import urllib.robotparser
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from bs4 import BeautifulSoup


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")


BIZNO_BASE_URL = "https://bizno.net"
DEFAULT_OUTPUT_DIR = Path("data/bizno_tests")
DEFAULT_TIMEOUT = 15
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0 Safari/537.36"
)
URL_TEXT_RE = re.compile(
    r"(?:https?://)?(?:www\.)?[A-Za-z0-9가-힣.-]+\.[A-Za-z]{2,24}"
    r"(?:/[^\s<>'\"]*)?",
    re.I,
)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
JUNK_TAGS = ("script", "style", "ins", "iframe", "noscript")
EMPTY_FIELD_VALUES = {"", "-", "--", "없음", "해당없음", "N/A", "n/a", "null", "None"}
SUMMARY_FIELD_KEYS = (
    "회사명(영문)",
    "주요제품",
    "기업규모",
    "법인구분",
    "과세유형",
    "법인형태",
    "본사/지사",
    "홈페이지",
    "IR홈페이지",
    "회사이메일",
    "국세청산업분류",
    "업종분류",
    "업 태",
    "업태",
    "종 목",
    "업종",
    "통신판매업번호",
    "사업자 현재 상태(※국세청 홈택스 실시간 정보제공)",
    "사업자 현재 상태",
    "설립일(신고/인허가일)",
    "등록일",
    "대표자명",
    "전화번호",
    "팩스번호",
    "회사주소",
    "영문주소",
    "종업원수",
    "사업자등록번호",
    "법인등록번호",
    "우편번호",
    "관할세무서",
    "결산월",
)
ALLOWED_FIELD_KEYS = {
    "종업원수",
    "회사주소",
    "대표자명",
    "회사이메일",
    "홈페이지",
    "본사/지사",
    "기업규모",
    "팩스번호",
    "전화번호",
    "종목",
    "업태",
    "주요제품",
    "매출액",
}


def clean_text(value: Any) -> str:
    text = html.unescape(str(value or ""))
    return re.sub(r"\s+", " ", text).strip()


def normalized_field_key(value: str) -> str:
    return re.sub(r"\s+", "", clean_text(value))


def should_keep_field(key: str) -> bool:
    return normalized_field_key(key) in ALLOWED_FIELD_KEYS


def business_number_digits(value: str) -> str:
    text = str(value or "").strip()
    if re.fullmatch(r"\d+\.0+", text):
        text = text.split(".", 1)[0]
    return re.sub(r"\D", "", text)


def bizno_url_from_business_number(value: str) -> str:
    digits = business_number_digits(value)
    return f"{BIZNO_BASE_URL}/article/{digits}" if digits else ""


def safe_filename(value: str) -> str:
    cleaned = re.sub(r"[^\w-]+", "_", value or "", flags=re.UNICODE).strip("_")
    return cleaned or "bizno"


def default_output_path(company_name: str, business_number: str) -> Path:
    name = safe_filename(company_name) if company_name.strip() else business_number_digits(business_number)
    return DEFAULT_OUTPUT_DIR / f"{name}.json"


def canonical_url(value: str) -> str:
    url = html.unescape(str(value or "")).strip()
    if not url:
        return ""
    if url.lower().startswith("mailto:"):
        return url
    if url.lower().startswith("tel:"):
        return url
    parsed = urllib.parse.urlsplit(url)
    if not parsed.scheme:
        parsed = urllib.parse.urlsplit("https://" + url)
    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    path = parsed.path or "/"
    if path != "/":
        path = path.rstrip("/")
    return urllib.parse.urlunsplit((scheme, netloc, path, parsed.query, ""))


def first_url_from_text(value: str) -> str:
    match = URL_TEXT_RE.search(value or "")
    return canonical_url(match.group(0)) if match else ""


def first_email_from_text(value: str) -> str:
    match = EMAIL_RE.search(value or "")
    return match.group(0) if match else ""


def homepage_url_from_text(value: str) -> str:
    text = clean_text(value)
    if text in EMPTY_FIELD_VALUES:
        return ""
    return first_url_from_text(text)


def normalize_field_value(key: str, value: str) -> str:
    normalized_key = normalized_field_key(key)
    text = clean_text(value)
    if normalized_key in {"홈페이지", "IR홈페이지"}:
        return homepage_url_from_text(text)
    if normalized_key == "회사이메일":
        return first_email_from_text(text) or text
    return text


def parse_summary_fields(summary: str) -> dict[str, str]:
    text = clean_text(summary)
    if not text:
        return {}

    matches: list[tuple[int, int, str]] = []
    for key in SUMMARY_FIELD_KEYS:
        pattern = re.compile(rf"{re.escape(key)}\s*:")
        for match in pattern.finditer(text):
            matches.append((match.start(), match.end(), key))

    matches.sort(key=lambda item: (item[0], -(item[1] - item[0])))
    deduped: list[tuple[int, int, str]] = []
    last_start = -1
    for start, end, key in matches:
        if start == last_start:
            continue
        deduped.append((start, end, key))
        last_start = start

    fields: dict[str, str] = {}
    for index, (_start, end, key) in enumerate(deduped):
        next_start = deduped[index + 1][0] if index + 1 < len(deduped) else len(text)
        value = normalize_field_value(key, text[end:next_start])
        fields[key] = value
    return fields


def cleaned_cell_text(cell: Any) -> str:
    cell_copy = BeautifulSoup(str(cell), "html.parser")
    for tag in cell_copy.select(",".join(JUNK_TAGS)):
        tag.decompose()
    return clean_text(cell_copy.get_text(" ", strip=True))


def extract_links(cell: Any) -> list[dict[str, str]]:
    links: list[dict[str, str]] = []
    for anchor in cell.find_all("a", href=True):
        href = clean_text(anchor.get("href"))
        text = clean_text(anchor.get_text(" ", strip=True))
        if href or text:
            links.append({"href": href, "text": text})
    return links


def value_from_cell(key: str, cell: Any) -> tuple[str, list[dict[str, str]]]:
    text = cleaned_cell_text(cell)
    links = extract_links(cell)
    normalized_key = normalized_field_key(key)

    if normalized_key in {"홈페이지", "IR홈페이지"}:
        for link in links:
            href = link.get("href", "")
            if href and not href.lower().startswith(("mailto:", "tel:")):
                return canonical_url(href), links
        return homepage_url_from_text(text), links

    if normalized_key == "회사이메일":
        for link in links:
            href = link.get("href", "")
            if href.lower().startswith("mailto:"):
                return clean_text(href.split(":", 1)[1].split("?", 1)[0]), links
        return first_email_from_text(text) or text, links

    return text, links


def extract_bizno_table(html_text: str) -> dict[str, Any]:
    soup = BeautifulSoup(html_text, "html.parser")
    table = soup.select_one("table.table_guide01")
    if not table:
        return {
            "found": False,
            "summary": "",
            "fields": {},
            "field_links": {},
        }

    summary = clean_text(table.get("summary", ""))
    fields: dict[str, str] = {}
    field_links: dict[str, list[dict[str, str]]] = {}

    for row in table.find_all("tr"):
        th = row.find("th")
        td = row.find("td")
        if not th or not td:
            continue
        key = clean_text(th.get_text(" ", strip=True))
        if not key:
            continue
        if not should_keep_field(key):
            continue
        value, links = value_from_cell(key, td)
        fields[key] = value
        if links:
            field_links[key] = links

    summary_fields = parse_summary_fields(summary)
    for key, value in summary_fields.items():
        if not should_keep_field(key):
            continue
        if key not in fields or not fields[key]:
            fields[key] = value

    return {
        "found": True,
        "summary": summary,
        "fields": fields,
        "field_links": field_links,
    }


def is_allowed_by_robots(url: str, user_agent: str, timeout: int = DEFAULT_TIMEOUT) -> tuple[bool, str]:
    parsed = urllib.parse.urlsplit(url)
    robots_url = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, "/robots.txt", "", ""))
    try:
        response = requests.get(
            robots_url,
            headers={"User-Agent": user_agent},
            timeout=timeout,
        )
        if response.status_code == 404:
            return True, "robots_not_found"
        if response.status_code >= 400:
            return False, f"robots_fetch_http_{response.status_code}"
        parser = urllib.robotparser.RobotFileParser()
        parser.set_url(robots_url)
        parser.parse(response.text.splitlines())
        allowed = parser.can_fetch(user_agent, url)
        return allowed, "robots_allowed" if allowed else "robots_disallowed"
    except requests.RequestException as exc:
        return False, f"robots_fetch_error:{type(exc).__name__}: {exc}"


def fetch_bizno_page(url: str, timeout: int = DEFAULT_TIMEOUT, user_agent: str = DEFAULT_USER_AGENT) -> dict[str, Any]:
    try:
        response = requests.get(
            url,
            headers={
                "User-Agent": user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
            },
            timeout=timeout,
            allow_redirects=True,
        )
        text = response.text if response.text else ""
        return {
            "ok": response.ok,
            "status_code": response.status_code,
            "url": url,
            "final_url": canonical_url(response.url),
            "content_type": response.headers.get("content-type", ""),
            "html": text,
        }
    except requests.RequestException as exc:
        return {
            "ok": False,
            "url": url,
            "error": f"{type(exc).__name__}: {exc}",
            "html": "",
        }


def resolve_bizno(
    business_number: str,
    company_name: str = "",
    timeout: int = DEFAULT_TIMEOUT,
    user_agent: str = DEFAULT_USER_AGENT,
    check_robots: bool = False,
) -> dict[str, Any]:
    digits = business_number_digits(business_number)
    bizno_url = bizno_url_from_business_number(digits)
    result: dict[str, Any] = {
        "status": "skipped",
        "method": "bizno_business_number",
        "company_name": company_name.strip(),
        "business_number": digits,
        "bizno_url": bizno_url,
        "selected_url": "",
        "fields": {},
        "field_links": {},
        "summary": "",
        "resolved_at": datetime.now(timezone.utc).isoformat(),
    }

    if not digits:
        result["reason"] = "missing_business_number"
        return result
    if len(digits) != 10:
        result["reason"] = "invalid_business_number_length"
        return result

    if check_robots:
        allowed, robots_reason = is_allowed_by_robots(bizno_url, user_agent=user_agent, timeout=timeout)
        result["robots"] = {"allowed": allowed, "reason": robots_reason}
        if not allowed:
            result["reason"] = robots_reason
            return result

    fetch_result = fetch_bizno_page(bizno_url, timeout=timeout, user_agent=user_agent)
    result["fetch"] = {key: value for key, value in fetch_result.items() if key != "html"}
    if not fetch_result.get("ok"):
        result["reason"] = fetch_result.get("error") or f"http_{fetch_result.get('status_code')}"
        return result

    extracted = extract_bizno_table(fetch_result.get("html", ""))
    result["summary"] = extracted["summary"]
    result["fields"] = extracted["fields"]
    result["field_links"] = extracted["field_links"]
    if not extracted["found"]:
        result["reason"] = "missing_table_guide01"
        return result

    homepage = result["fields"].get("홈페이지", "")
    result["selected_url"] = canonical_url(homepage) if homepage else ""
    if result["selected_url"]:
        result["status"] = "resolved"
        result["reason"] = "homepage_field_found"
    else:
        result["status"] = "completed"
        result["reason"] = "bizno_fields_extracted_without_homepage"
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Resolve a homepage or fallback company fields from Bizno by business number.")
    parser.add_argument("business_number", help="Business registration number. Dashes are allowed.")
    parser.add_argument("--company-name", default="")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    parser.add_argument("--user-agent", default=DEFAULT_USER_AGENT)
    parser.add_argument("--robots-check", action="store_true", help="Check robots.txt before fetching.")
    parser.add_argument(
        "--output",
        default="",
        help="Optional JSON output path. Defaults to data/bizno_tests/<company-or-business-number>.json.",
    )
    parser.add_argument("--no-save", action="store_true", help="Print JSON only and do not write an output file.")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    result = resolve_bizno(
        args.business_number,
        company_name=args.company_name,
        timeout=args.timeout,
        user_agent=args.user_agent,
        check_robots=args.robots_check,
    )
    if not args.no_save:
        output_path = Path(args.output) if args.output else default_output_path(args.company_name, args.business_number)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        result["_saved_to"] = str(output_path)
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("status") in {"resolved", "completed"} else 1


if __name__ == "__main__":
    sys.exit(main())
