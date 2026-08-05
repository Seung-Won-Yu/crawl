from __future__ import annotations

import argparse
import json
import re
import urllib.parse
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import requests
from bs4 import BeautifulSoup
from bs4.element import Tag


BASE_URL = "https://www.saramin.co.kr"
SEARCH_PATH = "/zf_user/search/company"
DEFAULT_TIMEOUT = 15
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36"
)
REQUEST_HEADERS = {
    "User-Agent": DEFAULT_USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    "Connection": "close",
}

SPACE_RE = re.compile(r"\s+")
HTTP_URL_RE = re.compile(r"^https?://", re.IGNORECASE)
COMPANY_NAME_REMOVE_RE = re.compile(
    r"주식회사|유한회사|농업회사법인|영농조합법인|어업회사법인|재단법인|사단법인|"
    r"\(주\)|（주）|\(유\)|（유）|㈜|\(재\)|（재）|\(사\)|（사）|"
    r"법인|회사|주\."
)
NON_NAME_RE = re.compile(r"[^0-9A-Za-z가-힣]+")

REGION_ALIASES = {
    "서울특별시": "서울특별시",
    "서울": "서울특별시",
    "부산광역시": "부산광역시",
    "부산": "부산광역시",
    "대구광역시": "대구광역시",
    "대구": "대구광역시",
    "인천광역시": "인천광역시",
    "인천": "인천광역시",
    "광주광역시": "광주광역시",
    "광주": "광주광역시",
    "대전광역시": "대전광역시",
    "대전": "대전광역시",
    "울산광역시": "울산광역시",
    "울산": "울산광역시",
    "세종특별자치시": "세종특별자치시",
    "세종": "세종특별자치시",
    "경기도": "경기도",
    "경기": "경기도",
    "강원특별자치도": "강원특별자치도",
    "강원도": "강원특별자치도",
    "강원": "강원특별자치도",
    "충청북도": "충청북도",
    "충북": "충청북도",
    "충청남도": "충청남도",
    "충남": "충청남도",
    "전라북도": "전라북도",
    "전북": "전라북도",
    "전라남도": "전라남도",
    "전남": "전라남도",
    "경상북도": "경상북도",
    "경북": "경상북도",
    "경상남도": "경상남도",
    "경남": "경상남도",
    "제주특별자치도": "제주특별자치도",
    "제주도": "제주특별자치도",
    "제주": "제주특별자치도",
}


@dataclass
class SaraminCandidate:
    company_name: str
    detail_url: str
    address: str
    region: str
    representative: str
    fields: dict[str, str]
    name_score: float
    region_match: bool
    representative_match: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "company_name": self.company_name,
            "detail_url": self.detail_url,
            "address": self.address,
            "region": self.region,
            "representative": self.representative,
            "fields": self.fields,
            "name_score": round(self.name_score, 4),
            "region_match": self.region_match,
            "representative_match": self.representative_match,
        }


def normalize_space(value: str) -> str:
    return SPACE_RE.sub(" ", (value or "").replace("\xa0", " ")).strip()


def normalize_company_name(value: str) -> str:
    text = normalize_space(value).lower()
    text = COMPANY_NAME_REMOVE_RE.sub("", text)
    return NON_NAME_RE.sub("", text)


def normalize_search_company_name(value: str) -> str:
    text = normalize_space(value)
    text = COMPANY_NAME_REMOVE_RE.sub(" ", text)
    text = SPACE_RE.sub(" ", text).strip()
    return text or normalize_space(value)


def company_name_score(expected: str, actual: str) -> float:
    expected_key = normalize_company_name(expected)
    actual_key = normalize_company_name(actual)
    if not expected_key or not actual_key:
        return 0.0
    if expected_key == actual_key:
        return 1.0
    if expected_key in actual_key or actual_key in expected_key:
        return min(len(expected_key), len(actual_key)) / max(len(expected_key), len(actual_key))
    return SequenceMatcher(None, expected_key, actual_key).ratio()


def extract_region(address: str) -> str:
    text = normalize_space(address)
    if not text:
        return ""
    first_token = text.split(" ", 1)[0]
    for alias, canonical in sorted(REGION_ALIASES.items(), key=lambda item: len(item[0]), reverse=True):
        if first_token == alias or first_token.startswith(alias):
            return canonical
    for alias, canonical in sorted(REGION_ALIASES.items(), key=lambda item: len(item[0]), reverse=True):
        if alias in text:
            return canonical
    return ""


def build_search_url(company_name: str) -> str:
    search_company_name = normalize_search_company_name(company_name)
    query = urllib.parse.urlencode(
        {
            "search_area": "main",
            "search_done": "y",
            "search_optional_item": "n",
            "searchType": "search",
            "searchword": search_company_name,
        }
    )
    return urllib.parse.urljoin(BASE_URL, SEARCH_PATH) + "?" + query


def tag_text(tag: Tag | None) -> str:
    if tag is None:
        return ""
    return normalize_space(tag.get_text(" ", strip=True))


def compact_field_key(value: str) -> str:
    return re.sub(r"\s+", "", normalize_space(value)).lower()


def field_value(fields: dict[str, Any], *keys: str) -> str:
    compact = {compact_field_key(str(key)): value for key, value in fields.items()}
    for key in keys:
        value = fields.get(key)
        if value in (None, "", [], {}):
            value = compact.get(compact_field_key(key))
        if isinstance(value, list):
            value = ", ".join(str(item).strip() for item in value if str(item).strip())
        elif isinstance(value, dict):
            value = json.dumps(value, ensure_ascii=False)
        else:
            value = str(value or "").strip()
        if value:
            return value
    return ""


def normalize_representative_name(value: str) -> str:
    return re.sub(r"[^0-9A-Za-z가-힣]", "", normalize_space(value).lower())


def split_representative_names(value: str) -> list[str]:
    names: list[str] = []
    for item in re.split(r"[,/·ㆍ&]|및|외", normalize_space(value)):
        normalized = normalize_representative_name(item)
        if normalized and normalized not in names:
            names.append(normalized)
    return names


def representative_names_match(expected: str, actual: str) -> bool:
    expected_names = split_representative_names(expected)
    actual_names = split_representative_names(actual)
    if not expected_names or not actual_names:
        return False
    return any(expected == actual for expected in expected_names for actual in actual_names)


def absolute_url(url: str, base_url: str) -> str:
    url = normalize_space(url)
    if not url or url.lower().startswith(("javascript:", "mailto:", "tel:", "#")):
        return ""
    return urllib.parse.urljoin(base_url or BASE_URL, url)


def link_items(container: Tag | None, base_url: str) -> list[dict[str, str]]:
    if container is None:
        return []
    items: list[dict[str, str]] = []
    for link in container.select("a[href]"):
        url = absolute_url(str(link.get("href") or ""), base_url)
        if not url:
            continue
        text = tag_text(link) or normalize_space(str(link.get("title") or "")) or url
        item = {"text": text, "url": url}
        if item not in items:
            items.append(item)
    return items


def first_http_link(container: Tag | None, base_url: str) -> str:
    for item in link_items(container, base_url):
        if HTTP_URL_RE.match(item["url"]):
            return item["url"]
    return ""


def merge_field(fields: dict[str, Any], key: str, value: Any) -> None:
    key = normalize_space(key)
    if not key or value in ("", None, [], {}):
        return
    if key not in fields:
        fields[key] = value
        return
    if fields[key] == value:
        return
    if isinstance(fields[key], list):
        values = value if isinstance(value, list) else [value]
        for item in values:
            if item not in fields[key]:
                fields[key].append(item)
        return
    fields[key] = [fields[key], value]


def extract_corp_fields(item: Tag) -> dict[str, str]:
    fields: dict[str, str] = {}
    corp_info = item.select_one("div.corp_info")
    if corp_info is None:
        return fields

    for dl in corp_info.select("dl"):
        dt = tag_text(dl.select_one("dt"))
        dd = tag_text(dl.select_one("dd"))
        if dt and dd:
            fields[dt] = dd
    return fields


def extract_summary_fields(summary: Tag | None) -> dict[str, str]:
    fields: dict[str, str] = {}
    if summary is None:
        return fields
    summary_labels = {
        "기업형태",
        "사원수",
        "매출액",
        "평균연봉",
        "자본금",
        "설립일",
        "업종",
    }

    for item in summary.select("li"):
        key_tag = item.select_one(".tit, .title, .name, strong, dt")
        key = tag_text(key_tag)
        if not key:
            continue
        value_tag = item.select_one(".desc, .txt, .text, .value, p, dd")
        if value_tag is not None and value_tag is not key_tag:
            value = tag_text(value_tag)
        else:
            value = tag_text(item)
            if value.startswith(key):
                value = normalize_space(value[len(key):])
        if value:
            if value in summary_labels and key not in summary_labels:
                key, value = value, key
            fields[key] = value
    return fields


def extract_detail_groups(details: Tag | None, page_url: str) -> tuple[dict[str, Any], str, dict[str, list[str]]]:
    fields: dict[str, Any] = {}
    homepage_url = ""
    sns_fields: dict[str, list[str]] = {}
    if details is None:
        return fields, homepage_url, sns_fields

    groups = details.select("div.company_details_group")
    if not groups and "company_details_group" in (details.get("class") or []):
        groups = [details]

    for group in groups:
        title = tag_text(group.select_one("dt.tit")) or tag_text(group.select_one("dt"))
        desc = group.select_one("dd.desc") or group.select_one("dd")
        desc_text = tag_text(desc)
        links = link_items(desc, page_url)
        key = compact_field_key(title)
        urls = [item["url"] for item in links]

        if key == "홈페이지":
            homepage_url = first_http_link(desc, page_url)
            if homepage_url:
                fields[title] = homepage_url
            elif desc_text:
                fields[title] = desc_text
            continue

        if "sns" in key:
            sns_urls = [url for url in urls if HTTP_URL_RE.match(url)]
            if sns_urls:
                sns_fields[title or "SNS"] = sns_urls
                fields[title or "SNS"] = sns_urls
            continue

        if links and len(links) == 1 and desc_text in {"", links[0]["text"], links[0]["url"]}:
            value: Any = links[0]["url"]
        elif links and len(links) > 1:
            value = [{"text": item["text"], "url": item["url"]} for item in links]
        else:
            value = desc_text
        merge_field(fields, title, value)
    return fields, homepage_url, sns_fields


def parse_workplace_section(html: str, page_url: str) -> dict[str, Any]:
    soup = BeautifulSoup(html or "", "lxml")
    section = soup.select_one("section.section.workplace_section") or soup.select_one("section.workplace_section")
    result: dict[str, Any] = {
        "homepage_found": False,
        "homepage_url": "",
        "fields": {},
    }
    if section is None:
        return result

    content = section.select_one("div.section_content") or section
    summary = content.select_one("ul.company_summary")
    details = content.select_one("dl.company_details") or content
    detail_fields, homepage_url, sns_fields = extract_detail_groups(details, page_url)
    result["homepage_found"] = bool(homepage_url)
    result["homepage_url"] = homepage_url

    fields: dict[str, Any] = {}
    for key, value in extract_summary_fields(summary).items():
        merge_field(fields, key, value)
    for key, value in detail_fields.items():
        merge_field(fields, key, value)
    for key, value in sns_fields.items():
        merge_field(fields, key, value)
    result["fields"] = fields
    return result


def parse_search_results(
    html: str,
    search_url: str,
    company_name: str,
    csv_address: str,
    csv_representative: str = "",
) -> list[SaraminCandidate]:
    soup = BeautifulSoup(html or "", "lxml")
    section = soup.select_one("section.section_search#company_info")
    if section is None:
        return []

    company_info_list = section.select_one('div#company_info_list[main-search="n"]') or section.select_one(
        "div#company_info_list"
    )
    if company_info_list is None:
        return []

    csv_region = extract_region(csv_address)
    candidates: list[SaraminCandidate] = []
    for item in company_info_list.select("div.content div.item_corp"):
        link = item.select_one("h2.corp_name a[href]")
        if link is None:
            continue

        fields = extract_corp_fields(item)
        address = fields.get("기업주소", "") or fields.get("주소", "")
        region = extract_region(address)
        representative = field_value(fields, "대표자명", "대표자")
        detail_url = urllib.parse.urljoin(search_url or BASE_URL, str(link.get("href") or ""))
        actual_name = normalize_space(str(link.get("title") or "")) or tag_text(link)
        candidates.append(
            SaraminCandidate(
                company_name=actual_name,
                detail_url=detail_url,
                address=address,
                region=region,
                representative=representative,
                fields=fields,
                name_score=company_name_score(company_name, actual_name),
                region_match=bool(csv_region and region and csv_region == region),
                representative_match=representative_names_match(csv_representative, representative),
            )
        )
    return candidates


def select_candidate(candidates: list[SaraminCandidate], require_representative: bool = False) -> SaraminCandidate | None:
    representative_matches = [candidate for candidate in candidates if candidate.representative_match]
    if representative_matches:
        return sorted(representative_matches, key=lambda candidate: candidate.name_score, reverse=True)[0]
    if require_representative:
        return None
    region_matches = [candidate for candidate in candidates if candidate.region_match]
    if not region_matches:
        return None
    return sorted(region_matches, key=lambda candidate: candidate.name_score, reverse=True)[0]


def region_matched_candidates(candidates: list[SaraminCandidate]) -> list[SaraminCandidate]:
    return [candidate for candidate in candidates if candidate.region_match]


def result_base(company_name: str, csv_address: str, csv_representative: str = "") -> dict[str, Any]:
    search_company_name = normalize_search_company_name(company_name)
    return {
        "status": "skipped",
        "method": "saramin_company_search",
        "company_name": company_name,
        "search_company_name": search_company_name,
        "csv_address": csv_address,
        "csv_region": extract_region(csv_address),
        "csv_representative": csv_representative,
        "search_url": build_search_url(company_name),
        "saramin_url": "",
        "selected_url": "",
        "selected_company_name": "",
        "fields": {},
    }


def resolve_saramin_company(
    company_name: str,
    csv_address: str,
    csv_representative: str = "",
    timeout: int = DEFAULT_TIMEOUT,
    session: requests.Session | None = None,
    fetch_detail: bool = True,
) -> dict[str, Any]:
    result = result_base(company_name, csv_address, csv_representative)
    if not company_name.strip():
        result["reason"] = "missing_company_name"
        return result
    if not result["csv_representative"] and not result["csv_region"]:
        result["reason"] = "missing_representative_and_region"
        return result

    own_session = session is None
    session = session or requests.Session()
    try:
        response = session.get(result["search_url"], timeout=timeout, headers=REQUEST_HEADERS)
        if response.status_code >= 400:
            result["reason"] = f"search_http_{response.status_code}"
            return result

        candidates = parse_search_results(
            response.text,
            response.url,
            company_name,
            csv_address,
            csv_representative,
        )
        selected = select_candidate(candidates, require_representative=bool(csv_representative.strip()))
        if selected is None:
            result["reason"] = "no_matching_saramin_company"
            return result
        match_method = "representative" if selected.representative_match else "region"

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
                    "csv_region": result["csv_region"],
                    "saramin_region": selected.region,
                    "address": selected.address,
                    "csv_representative": result["csv_representative"],
                    "saramin_representative": selected.representative,
                    "representative_match": selected.representative_match,
                },
            }
        )

        if fetch_detail:
            detail_response = session.get(selected.detail_url, timeout=timeout, headers=REQUEST_HEADERS)
            workplace = parse_workplace_section(detail_response.text, detail_response.url)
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
    finally:
        if own_session:
            session.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Resolve a Saramin company-info URL by company name and CSV address.")
    parser.add_argument("company_name")
    parser.add_argument("--address", default="")
    parser.add_argument("--representative", default="")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    parser.add_argument("--html", default="", help="Parse a saved search-result HTML file instead of fetching Saramin.")
    parser.add_argument("--no-detail", action="store_true", help="Only select the company-info href; do not fetch it.")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.html:
        html_path = Path(args.html)
        search_url = build_search_url(args.company_name)
        candidates = parse_search_results(
            html_path.read_text(encoding="utf-8"),
            search_url,
            args.company_name,
            args.address,
            args.representative,
        )
        selected = select_candidate(candidates, require_representative=bool(args.representative.strip()))
        result = result_base(args.company_name, args.address, args.representative)
        if selected is not None:
            match_method = "representative" if selected.representative_match else "region"
            result.update(
                {
                    "status": "completed",
                    "reason": "saramin_company_selected",
                    "saramin_url": selected.detail_url,
                    "selected_url": selected.detail_url,
                    "selected_company_name": selected.company_name,
                    "saramin_region": selected.region,
                    "saramin_representative": selected.representative,
                    "fields": selected.fields,
                    "match": {
                        "method": match_method,
                        "name_score": round(selected.name_score, 4),
                        "csv_region": result["csv_region"],
                        "saramin_region": selected.region,
                        "address": selected.address,
                        "csv_representative": result["csv_representative"],
                        "saramin_representative": selected.representative,
                        "representative_match": selected.representative_match,
                    },
                }
            )
        else:
            result["reason"] = "no_matching_saramin_company"
    else:
        result = resolve_saramin_company(
            args.company_name,
            args.address,
            csv_representative=args.representative,
            timeout=args.timeout,
            fetch_detail=not args.no_detail,
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
