from __future__ import annotations

import argparse
import csv
import json
import re
import urllib.parse
import warnings
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning


DEFAULT_INPUT_DIR = Path("data/output_stage2")
DEFAULT_OUTPUT_DIR = Path("data/output_stage2_llm_payload")
SUMMARY_NAME = "_summary.csv"

MIN_BLOCK_CHARS = 2
FUZZY_MIN_CHARS = 40
FUZZY_THRESHOLD = 0.96
URL_MAP_CATEGORY_LABELS = {
    "product": "product",
    "제품": "product",
    "business": "business_sector",
    "사업분야": "business_sector",
    "certification": "certification",
    "인증": "certification",
    "facility": "facility",
    "시설": "facility",
    "customer_support": "customer_support",
    "고객지원": "customer_support",
    "recruit": "recruitment",
    "채용": "recruitment",
    "news": "news",
    "뉴스": "news",
    "ir": "ir",
    "IR": "ir",
    "pdf": "pdf",
    "PDF": "pdf",
    "other": "example",
    "기타": "example",
}
EMPTY_LOCALIZED_URL_MAP = {label: [] for label in URL_MAP_CATEGORY_LABELS.values()}
DB_FIELD_KEYS = [
    "대표자명",
    "업종",
    "기업주소",
    "기업형태",
    "사원수",
    "매출액",
    "사업내용",
    "전화번호",
    "팩스번호",
    "이메일",
    "SNS",
]
DB_FIELD_SOURCE_PRIORITY = ("saramin", "bizno", "jobkorea")
DB_CONTACT_FIELD_SOURCE_PRIORITY = ("homepage", "perplexity", "saramin", "bizno", "jobkorea")
DB_CONTACT_FIELD_KEYS = {"전화번호", "팩스번호", "이메일", "SNS"}
DB_FIELD_SOURCE_LABELS = {
    "대표자명": {
        "saramin": ("대표자명", "대표자"),
        "bizno": ("대표자명", "대표자"),
        "jobkorea": ("대표자", "대표자명"),
    },
    "업종": {
        "saramin": ("업종",),
        "bizno": ("종목", "종 목", "업종", "업 태", "업태"),
        "jobkorea": ("산업",),
    },
    "기업주소": {
        "saramin": ("기업주소", "주소"),
        "bizno": ("회사주소", "주소"),
        "jobkorea": ("주소",),
    },
    "기업형태": {
        "saramin": ("기업형태",),
        "bizno": ("기업규모",),
        "jobkorea": ("기업구분",),
    },
    "사원수": {
        "saramin": ("사원수",),
        "bizno": ("종업원수", "사원수"),
        "jobkorea": ("사원수",),
    },
    "매출액": {
        "saramin": ("매출액",),
        "bizno": ("매출액",),
        "jobkorea": ("매출액",),
    },
    "사업내용": {
        "saramin": ("사업내용",),
        "bizno": ("주요제품", "사업내용"),
        "jobkorea": ("주요사업",),
    },
    "전화번호": {
        "homepage": ("전화번호",),
        "perplexity": ("전화번호",),
        "saramin": ("전화번호", "연락처"),
        "bizno": ("전화번호",),
        "jobkorea": ("전화번호", "연락처"),
    },
    "팩스번호": {
        "homepage": ("팩스번호",),
        "perplexity": ("팩스번호",),
        "saramin": ("팩스번호", "팩스", "FAX"),
        "bizno": ("팩스번호", "팩스", "FAX"),
        "jobkorea": ("팩스번호", "팩스", "FAX"),
    },
    "이메일": {
        "homepage": ("이메일",),
        "perplexity": ("이메일",),
        "saramin": ("이메일", "회사이메일", "회사 이메일", "E-mail", "email"),
        "bizno": ("회사이메일", "회사 이메일", "이메일", "E-mail", "email"),
        "jobkorea": ("이메일", "회사이메일", "회사 이메일", "E-mail", "email"),
    },
    "SNS": {
        "homepage": ("SNS",),
        "perplexity": ("SNS",),
        "saramin": ("SNS", "소셜", "소셜링크"),
        "bizno": ("SNS", "소셜", "소셜링크"),
        "jobkorea": ("SNS", "소셜", "소셜링크"),
    },
}
DB_FIELD_SCHEMA_KEYS = {
    "대표자명": "owner",
    "업종": "industry",
    "기업주소": "registered_address",
    "기업형태": "company_type",
    "사원수": "employee_count",
    "매출액": "revenue",
    "사업내용": "business_overview",
    "전화번호": "phone_number",
    "팩스번호": "fax_number",
    "이메일": "email",
    "SNS": "sns",
}
CONTACT_TYPE_KEYS = {
    "전화번호": "phone_number",
    "팩스번호": "fax_number",
    "이메일": "email",
    "SNS": "sns",
}


SPACE_RE = re.compile(r"\s+")
COMPARE_REMOVE_RE = re.compile(r"[\s\-_:;/|,.!?()\[\]{}<>'\"`~·ㆍ•]+")
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?。！？])\s+")

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)


@dataclass
class TextBlock:
    text: str
    compare_key: str
    source_urls: list[str] = field(default_factory=list)
    html_saved_paths: list[str] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    occurrence_count: int = 0

    def add_occurrence(self, source_url: str, html_saved_path: str, category: str) -> None:
        self.occurrence_count += 1
        if source_url and source_url not in self.source_urls:
            self.source_urls.append(source_url)
        if html_saved_path and html_saved_path not in self.html_saved_paths:
            self.html_saved_paths.append(html_saved_path)
        if category and category not in self.categories:
            self.categories.append(category)

    def as_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "occurrence_count": self.occurrence_count,
            "source_urls": self.source_urls,
            "html_saved_paths": self.html_saved_paths,
            "categories": self.categories,
        }


def normalize_space(value: str) -> str:
    return SPACE_RE.sub(" ", (value or "").replace("\xa0", " ")).strip()


def compare_key(value: str) -> str:
    text = normalize_space(value).lower()
    return COMPARE_REMOVE_RE.sub("", text)


def resolve_html_path(raw_path: str, project_root: Path) -> Path | None:
    if not raw_path:
        return None
    path = Path(raw_path)
    if not path.is_absolute():
        path = project_root / path
    return path if path.exists() else None


def html_lines(html: str) -> list[str]:
    soup = BeautifulSoup(html or "", "lxml")
    for tag in soup(["script", "style", "noscript", "svg", "canvas"]):
        tag.decompose()
    lines: list[str] = []
    for raw_line in soup.get_text("\n", strip=True).splitlines():
        line = normalize_space(raw_line)
        if line:
            lines.append(line)
    return lines


def field_label(value: str) -> str:
    label = normalize_space(value).rstrip(":：")
    label = re.sub(r"\s+", " ", label)
    return label[:80]


def field_line(label: str, value: str) -> str:
    label = field_label(label)
    value = normalize_space(value)
    if not label or not value:
        return ""
    return f"{label}: {value}"


def add_field_line(lines: list[str], seen: set[str], label: str, value: str) -> None:
    line = field_line(label, value)
    if not line:
        return
    key = compare_key(line)
    if not key or key in seen:
        return
    seen.add(key)
    lines.append(line)


def html_field_lines(html: str) -> list[str]:
    soup = BeautifulSoup(html or "", "lxml")
    for tag in soup(["script", "style", "noscript", "svg", "canvas"]):
        tag.decompose()

    lines: list[str] = []
    seen: set[str] = set()

    title = normalize_space(soup.title.get_text(" ", strip=True) if soup.title else "")
    add_field_line(lines, seen, "페이지 제목", title)
    for meta in soup.find_all("meta"):
        name = normalize_space(str(meta.get("name") or meta.get("property") or ""))
        content = normalize_space(str(meta.get("content") or ""))
        if name and content and name.lower() in {"description", "og:description", "keywords", "og:title"}:
            add_field_line(lines, seen, f"메타 {name}", content)

    for row in soup.select("tr"):
        cells = row.find_all(["th", "td"], recursive=False)
        if not cells:
            continue
        index = 0
        while index < len(cells):
            cell = cells[index]
            if cell.name != "th":
                index += 1
                continue
            label = normalize_space(cell.get_text(" ", strip=True))
            values: list[str] = []
            index += 1
            while index < len(cells) and cells[index].name == "td":
                value = normalize_space(cells[index].get_text(" ", strip=True))
                if value:
                    values.append(value)
                index += 1
            if label and values:
                add_field_line(lines, seen, label, " ".join(values))

    for dl in soup.find_all("dl"):
        pending_label = ""
        for child in dl.find_all(["dt", "dd"], recursive=False):
            text = normalize_space(child.get_text(" ", strip=True))
            if not text:
                continue
            if child.name == "dt":
                pending_label = text
            elif pending_label:
                add_field_line(lines, seen, pending_label, text)
                pending_label = ""

    return lines


def fallback_text_lines(text: str) -> list[str]:
    text = normalize_space(text)
    if not text:
        return []

    newline_lines = [normalize_space(line) for line in text.splitlines()]
    newline_lines = [line for line in newline_lines if line]
    if len(newline_lines) > 1:
        return newline_lines

    parts = [normalize_space(part) for part in SENTENCE_SPLIT_RE.split(text)]
    parts = [part for part in parts if part]
    if len(parts) > 1:
        return parts

    tokens = text.split()
    if len(tokens) <= 80:
        return [text]

    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for token in tokens:
        current.append(token)
        current_len += len(token) + 1
        if current_len >= 500:
            chunks.append(" ".join(current))
            current = []
            current_len = 0
    if current:
        chunks.append(" ".join(current))
    return chunks


def fallback_field_lines(text: str, default_label: str = "본문") -> list[str]:
    lines: list[str] = []
    for index, line in enumerate(fallback_text_lines(text), start=1):
        label = default_label if index == 1 else f"{default_label} {index}"
        field = field_line(label, line)
        if field:
            lines.append(field)
    return lines


def page_lines(page: dict[str, Any], project_root: Path) -> list[str]:
    html_path = resolve_html_path(page.get("html_saved_path", ""), project_root)
    if html_path is not None:
        try:
            html = html_path.read_text(encoding="utf-8", errors="replace")
            structured = html_field_lines(html)
            if structured:
                return structured
            return fallback_field_lines("\n".join(html_lines(html)))
        except OSError:
            pass

    lines: list[str] = []
    seen: set[str] = set()
    add_field_line(lines, seen, "페이지 제목", str(page.get("title") or ""))
    for description in page.get("meta_descriptions") or []:
        add_field_line(lines, seen, "메타 설명", str(description))
    for line in fallback_field_lines(page.get("text", "")):
        key = compare_key(line)
        if key and key not in seen:
            seen.add(key)
            lines.append(line)
    return lines


def is_fuzzy_duplicate(new_key: str, old_key: str) -> bool:
    if len(new_key) < FUZZY_MIN_CHARS or len(old_key) < FUZZY_MIN_CHARS:
        return False
    if new_key in old_key or old_key in new_key:
        shorter = min(len(new_key), len(old_key))
        longer = max(len(new_key), len(old_key))
        return shorter / longer >= 0.90
    return SequenceMatcher(None, new_key, old_key).ratio() >= FUZZY_THRESHOLD


def add_block(
    blocks: list[TextBlock],
    line: str,
    source_url: str,
    html_saved_path: str,
    category: str,
) -> None:
    text = normalize_space(line)
    if len(text) < MIN_BLOCK_CHARS:
        return

    key = compare_key(text)
    if not key:
        return

    for block in blocks:
        if key == block.compare_key or is_fuzzy_duplicate(key, block.compare_key):
            if len(text) > len(block.text):
                block.text = text
                block.compare_key = key
            block.add_occurrence(source_url, html_saved_path, category)
            return

    block = TextBlock(text=text, compare_key=key)
    block.add_occurrence(source_url, html_saved_path, category)
    blocks.append(block)


def add_mapped_field(fields: dict[str, Any], label: str, value: str) -> None:
    label = field_label(label)
    value = normalize_space(value)
    if not label or not value:
        return
    existing = fields.get(label)
    if existing in (None, "", [], {}):
        fields[label] = value
    elif isinstance(existing, list):
        if value not in existing:
            existing.append(value)
    elif existing != value:
        fields[label] = [existing, value]


def fields_from_lines(lines: list[str]) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for index, line in enumerate(lines, start=1):
        text = normalize_space(line)
        if not text:
            continue
        if ":" in text:
            label, value = text.split(":", 1)
        elif "：" in text:
            label, value = text.split("：", 1)
        else:
            label, value = f"본문 {index}", text
        add_mapped_field(fields, label, value)
    return fields


def compact_fields(fields: dict[str, Any]) -> dict[str, Any]:
    compacted: dict[str, Any] = {}
    for key, value in fields.items():
        label = field_label(str(key))
        if not label:
            continue
        if isinstance(value, list):
            values = [normalize_space(str(item)) for item in value if normalize_space(str(item))]
            if values:
                compacted[label] = values[0] if len(values) == 1 else values
        elif isinstance(value, dict):
            text = json.dumps(value, ensure_ascii=False)
            if text and text != "{}":
                compacted[label] = text
        else:
            text = normalize_space(str(value or ""))
            if text:
                compacted[label] = text
    return compacted


def db_field_lookup_key(value: str) -> str:
    return re.sub(r"[\s:：_/\\\-()]+", "", normalize_space(value).lower())


def db_value(value: Any) -> str | None:
    if value in ("", None, [], {}):
        return None
    if isinstance(value, list):
        values = [normalize_space(str(item)) for item in value if normalize_space(str(item))]
        return " / ".join(values) if values else None
    if isinstance(value, dict):
        text = json.dumps(value, ensure_ascii=False)
        return text if text and text != "{}" else None
    text = normalize_space(str(value))
    return text or None


def source_field_value(fields: dict[str, Any], labels: tuple[str, ...]) -> str | None:
    lookup = {db_field_lookup_key(str(key)): value for key, value in fields.items()}
    for label in labels:
        value = db_value(lookup.get(db_field_lookup_key(label)))
        if value:
            return value
    return None


# 비즈노는 폐업 사업자의 주소를 가리고 안내 문구를 덧붙인다.
#   예: "서울특별시 강남구 강****** (폐업자는 주소 일부가 ** 표시됩니다)"
# 이런 값은 주소로 쓸 수 없으므로 값이 없는 것으로 취급한다. 그러면
# 우선순위 체인이 다음 소스로 넘어가고, 최종적으로 preprocessed의
# 실제 주소가 채워진다(없으면 NULL로 남는다).
MASKED_ADDRESS_NOTICE_RE = re.compile(r"\s*[（(]?\s*폐업자는[^)）]*[)）]?\s*$")


# 소스가 "값 없음"을 표현하는 문자들 — 그대로 저장되면 화면에 "-"로 노출된다.
PLACEHOLDER_FIELD_VALUES = {"-", "--", "―", "n/a", "N/A", "없음", "해당없음", "null", "None"}


def sanitize_db_field_value(target_key: str, value: str | None) -> str | None:
    """소스에서 고른 값을 DB에 넣기 전에 정리한다. 못 쓰는 값이면 None."""
    if not value:
        return None
    text = normalize_space(value)
    if text in PLACEHOLDER_FIELD_VALUES or text.casefold() in {"n/a", "null", "none"}:
        return None
    if target_key == "기업주소":
        text = normalize_space(MASKED_ADDRESS_NOTICE_RE.sub("", text))
        if "*" in text:
            return None
    return text or None


def append_unique(values: list[str], value: str) -> None:
    value = normalize_space(value)
    if value and value not in values:
        values.append(value)


def candidate_values_and_urls(items: list[Any]) -> tuple[list[str], list[str]]:
    values: list[str] = []
    source_urls: list[str] = []
    for item in items or []:
        if isinstance(item, dict):
            append_unique(values, str(item.get("value") or ""))
            for url in item.get("source_urls") or []:
                append_unique(source_urls, str(url))
            append_unique(source_urls, str(item.get("source_url") or ""))
        else:
            append_unique(values, str(item))
    return values, source_urls


def contact_point_values_and_urls(points: list[dict[str, Any]], key: str) -> tuple[list[str], list[str]]:
    values: list[str] = []
    source_urls: list[str] = []
    for point in points or []:
        if not isinstance(point, dict):
            continue
        point_values = point.get(key) or []
        if isinstance(point_values, str):
            point_values = [point_values]
        point_had_values = False
        for value in point_values:
            point_had_values = point_had_values or bool(normalize_space(str(value)))
            append_unique(values, str(value))
        if point_had_values:
            append_unique(source_urls, str(point.get("source_url") or ""))
    return values, source_urls


def merge_values_and_urls(
    primary_values: list[str],
    primary_urls: list[str],
    extra_values: list[str],
    extra_urls: list[str],
) -> tuple[list[str], list[str]]:
    values = list(primary_values)
    urls = list(primary_urls)
    for value in extra_values:
        append_unique(values, value)
    for url in extra_urls:
        append_unique(urls, url)
    return values, urls


def homepage_contact_source(
    contact_candidates: dict[str, Any],
    contact_points: list[dict[str, Any]],
    sns_links: list[dict[str, str]],
    homepage: str,
) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    field_source_urls: dict[str, list[str]] = {}
    contact_mapping = {
        "전화번호": ("phones", "phones"),
        "팩스번호": ("faxes", "faxes"),
        "이메일": ("emails", "emails"),
    }
    for field_key, (candidate_key, point_key) in contact_mapping.items():
        values, urls = candidate_values_and_urls(contact_candidates.get(candidate_key) or [])
        point_values, point_urls = contact_point_values_and_urls(contact_points, point_key)
        values, urls = merge_values_and_urls(values, urls, point_values, point_urls)
        if values:
            fields[field_key] = " / ".join(values)
            field_source_urls[field_key] = urls or ([homepage] if homepage else [])

    sns_values: list[str] = []
    sns_source_urls: list[str] = []
    for item in sns_links or []:
        platform = normalize_space(str(item.get("platform") or "SNS"))
        url = normalize_space(str(item.get("url") or ""))
        if not url:
            continue
        append_unique(sns_values, url)
        append_unique(sns_source_urls, str(item.get("source_url") or ""))
    if sns_values:
        fields["SNS"] = " / ".join(sns_values)
        field_source_urls["SNS"] = sns_source_urls or ([homepage] if homepage else [])

    return {
        "fields": fields,
        "source_url": homepage,
        "field_source_urls": field_source_urls,
    }


def selected_field_source_urls(source: dict[str, Any], target_key: str) -> list[str]:
    source_urls_by_field = source.get("field_source_urls") if isinstance(source.get("field_source_urls"), dict) else {}
    urls = source_urls_by_field.get(target_key) if isinstance(source_urls_by_field, dict) else []
    if isinstance(urls, str):
        urls = [urls]
    urls = [normalize_space(str(url)) for url in urls or [] if normalize_space(str(url))]
    if urls:
        return list(dict.fromkeys(urls))
    source_url = normalize_space(str(source.get("source_url") or ""))
    return [source_url] if source_url else []


def load_stage1_data(data: dict[str, Any], project_root: Path) -> dict[str, Any]:
    stage1 = data.get("stage1") if isinstance(data.get("stage1"), dict) else {}
    # Stage1을 디스크에 쓰지 않는 실행에서는 원본 dict를 그대로 실어 보낸다.
    embedded = stage1.get("data")
    if isinstance(embedded, dict) and embedded:
        return embedded
    raw_path = str(stage1.get("file") or "")
    if not raw_path:
        return {}
    path = Path(raw_path)
    if not path.is_absolute():
        path = project_root / path
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def split_contact_values(value: str | None) -> list[str]:
    if not value:
        return []
    values: list[str] = []
    for item in str(value).split(" / "):
        append_unique(values, item)
    return values


def contact_records(fields: dict[str, str | None]) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    for field_key in ("전화번호", "팩스번호", "이메일", "SNS"):
        for value in split_contact_values(fields.get(field_key)):
            records.append({"c_type": CONTACT_TYPE_KEYS.get(field_key, field_key), "c_value": value})
    return records


def db_update_time() -> str:
    return datetime.now(timezone(timedelta(hours=9))).strftime("%Y.%m.%d.%H.%M.%S")


def english_field_trace(
    field_sources: dict[str, str | None],
    field_source_urls: dict[str, list[str]],
    business_number: str | None,
    registered_address: str | None,
    representative_name: str | None,
) -> tuple[dict[str, str | None], dict[str, list[str]]]:
    translated_sources = {
        DB_FIELD_SCHEMA_KEYS.get(key, key): value
        for key, value in field_sources.items()
    }
    translated_urls = {
        DB_FIELD_SCHEMA_KEYS.get(key, key): value
        for key, value in field_source_urls.items()
    }
    translated_sources["business_registration_number"] = "csv" if business_number else None
    translated_urls.setdefault("business_registration_number", [])
    if registered_address and not translated_sources.get("registered_address"):
        translated_sources["registered_address"] = "csv"
        translated_urls.setdefault("registered_address", [])
    translated_sources["role"] = None
    translated_urls.setdefault("role", [])
    return translated_sources, translated_urls


def comparable_url(value: str | None) -> str:
    return normalize_space(str(value or "")).lower().rstrip("/")


def homepage_field_trace(data: dict[str, Any], stage1: dict[str, Any], homepage: str | None) -> tuple[str | None, list[str]]:
    homepage_key = comparable_url(homepage)
    if not homepage_key:
        return None, []

    source_configs = [
        ("saramin", "saramin_resolution", ("homepage_url",), ("selected_url", "saramin_url")),
        ("bizno", "bizno_resolution", ("homepage_url", "selected_url"), ("bizno_url",)),
        ("jobkorea", "jobkorea_resolution", ("homepage_url", "selected_url"), ("jobkorea_url", "selected_url")),
        ("incruit", "incruit_resolution", ("homepage_url", "selected_url"), ("incruit_url", "selected_url")),
        ("perplexity", "perplexity_resolution", ("homepage_url", "selected_url"), ("selected_url",)),
    ]
    for source_name, resolution_key, homepage_keys, source_url_keys in source_configs:
        resolution = data.get(resolution_key) if isinstance(data.get(resolution_key), dict) else {}
        if not resolution:
            resolution = stage1.get(resolution_key) if isinstance(stage1.get(resolution_key), dict) else {}
        if not resolution:
            continue
        homepage_values = {comparable_url(str(resolution.get(key) or "")) for key in homepage_keys}
        if homepage_key not in homepage_values:
            continue
        source_urls = [
            normalize_space(str(resolution.get(key) or ""))
            for key in source_url_keys
            if normalize_space(str(resolution.get(key) or ""))
        ]
        return source_name, source_urls[:1] or [homepage]

    return "homepage", [homepage]


def field_evidence_records(
    field_sources: dict[str, str | None],
    field_source_urls: dict[str, list[str]],
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    keys = list(dict.fromkeys([*field_sources.keys(), *field_source_urls.keys()]))
    for key in keys:
        urls = field_source_urls.get(key) or []
        if isinstance(urls, str):
            urls = [urls]
        source_urls = [normalize_space(str(url)) for url in urls if normalize_space(str(url))]
        records.append(
            {
                "e_type": key,
                "source": field_sources.get(key),
                "source_url": source_urls[0] if source_urls else None,
            }
        )
    return records


def url_map_records(url_map: dict[str, Any]) -> list[dict[str, str | None]]:
    return [
        {"u_type": key, "u_value": value}
        for key, value in localize_url_map(url_map).items()
    ]


def build_company_schema_payload(
    data: dict[str, Any],
    project_root: Path,
    fields: dict[str, str | None],
    field_sources: dict[str, str | None],
    field_source_urls: dict[str, list[str]],
) -> dict[str, Any]:
    stage1 = load_stage1_data(data, project_root)
    company_name = (
        normalize_space(str(stage1.get("company_name") or ""))
        or normalize_space(str(data.get("company_name") or ""))
        or None
    )
    business_number = normalize_space(str(stage1.get("business_number") or data.get("business_number") or "")) or None
    registered_address = fields.get("기업주소") or normalize_space(
        str(stage1.get("input_address") or data.get("input_address") or "")
    ) or None
    representative_name = fields.get("대표자명")
    homepage = data.get("homepage") or data.get("selected_url") or data.get("homepage_url") or None
    english_sources, english_source_urls = english_field_trace(
        field_sources,
        field_source_urls,
        business_number,
        registered_address,
        representative_name,
    )
    homepage_source, homepage_source_urls = homepage_field_trace(data, stage1, str(homepage or ""))
    if homepage:
        english_sources["homepage"] = homepage_source
        english_source_urls["homepage"] = homepage_source_urls

    return {
        "COMPANY": [
            {
                "status": data.get("reason") or data.get("status", ""),
                "company_name": company_name,
                "business_registration_number": business_number,
                "owner": representative_name,
                "registered_address": registered_address,
                "industry": fields.get("업종"),
                "business_overview": fields.get("사업내용"),
                "homepage": homepage,
                "PEOPLES": [
                    {
                        "name": representative_name,
                        "role": "대표자",
                        "contacts": contact_records(fields),
                    }
                ],
                "SCALE": [
                    {
                        "revenue": fields.get("매출액"),
                        "employee_count": fields.get("사원수"),
                        "company_type": fields.get("기업형태"),
                    }
                ],
                "url_map": url_map_records(data.get("url_map") or {}),
                "meta": {
                    "update_time": db_update_time(),
                    "field_evidence": field_evidence_records(english_sources, english_source_urls),
                },
            }
        ]
    }


def resolution_fields_and_url(
    resolution: dict[str, Any],
    *url_keys: str,
) -> tuple[dict[str, Any], str]:
    fields = resolution.get("fields") if isinstance(resolution.get("fields"), dict) else {}
    source_url = ""
    for key in url_keys:
        source_url = str(resolution.get(key) or "").strip()
        if source_url:
            break
    return compact_fields(fields), source_url


def source_payloads_for_db(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    if is_bizno_result(data):
        fields = data.get("fields") if isinstance(data.get("fields"), dict) else {}
        return {
            "bizno": {
                "fields": compact_fields(fields),
                "source_url": str(data.get("bizno_url") or ""),
            }
        }

    saramin_resolution = data.get("saramin_resolution") if isinstance(data.get("saramin_resolution"), dict) else {}
    bizno_resolution = data.get("bizno_resolution") if isinstance(data.get("bizno_resolution"), dict) else {}
    jobkorea_resolution = data.get("jobkorea_resolution") if isinstance(data.get("jobkorea_resolution"), dict) else {}

    saramin_fields, saramin_source_url = resolution_fields_and_url(
        saramin_resolution,
        "selected_url",
        "saramin_url",
    )
    bizno_fields, bizno_source_url = resolution_fields_and_url(bizno_resolution, "bizno_url")
    jobkorea_fields, jobkorea_source_url = resolution_fields_and_url(
        jobkorea_resolution,
        "jobkorea_url",
        "selected_url",
    )
    return {
        "saramin": {"fields": saramin_fields, "source_url": saramin_source_url},
        "bizno": {"fields": bizno_fields, "source_url": bizno_source_url},
        "jobkorea": {"fields": jobkorea_fields, "source_url": jobkorea_source_url},
    }


def merge_db_fields(
    sources: dict[str, dict[str, Any]],
) -> tuple[dict[str, str | None], dict[str, str | None], dict[str, list[str]]]:
    fields: dict[str, str | None] = {}
    field_sources: dict[str, str | None] = {}
    field_source_urls: dict[str, list[str]] = {}

    for target_key in DB_FIELD_KEYS:
        fields[target_key] = None
        field_sources[target_key] = None
        field_source_urls[target_key] = []
        labels_by_source = DB_FIELD_SOURCE_LABELS.get(target_key, {})
        source_priority = DB_CONTACT_FIELD_SOURCE_PRIORITY if target_key in DB_CONTACT_FIELD_KEYS else DB_FIELD_SOURCE_PRIORITY
        for source_name in source_priority:
            source = sources.get(source_name) or {}
            source_fields = source.get("fields") if isinstance(source.get("fields"), dict) else {}
            labels = labels_by_source.get(source_name, ())
            value = sanitize_db_field_value(
                target_key, source_field_value(source_fields, labels)
            )
            if not value:
                continue
            fields[target_key] = value
            field_sources[target_key] = source_name
            field_source_urls[target_key] = selected_field_source_urls(source, target_key)
            break
    return fields, field_sources, field_source_urls


def collect_db_source_urls(
    sources: dict[str, dict[str, Any]],
    field_source_urls: dict[str, list[str]],
) -> list[str]:
    urls: list[str] = []
    for source in sources.values():
        for url in selected_field_source_urls(source, ""):
            append_unique(urls, url)
    for field_urls in field_source_urls.values():
        for url in field_urls or []:
            append_unique(urls, str(url))
    return urls


def build_db_payload(data: dict[str, Any], project_root: Path) -> dict[str, Any]:
    source_type = data.get("source_type", "") or ("bizno_only" if is_bizno_result(data) else "homepage")
    sources = source_payloads_for_db(data)
    if is_bizno_result(data):
        contact_candidates = build_bizno_payload(data).get("contact_candidates", {})
        homepage = data.get("selected_url") or data.get("homepage_url") or ""
        sns_links: list[dict[str, str]] = []
        contact_points: list[dict[str, Any]] = []
        sources["homepage"] = {"fields": {}, "source_url": ""}
    else:
        perplexity_contact_source = source_type.endswith("_perplexity_plus_verified_contact")
        contact_only_source = (
            source_type.endswith("_plus_homepage_contact")
            or source_type == "saramin_plus_homepage_contact"
            or perplexity_contact_source
        )
        contact_points = data.get("contact_point_candidates") or []
        contact_candidates = compact_contact_candidates(
            data.get("contact_candidates") or {},
            contact_points=contact_points,
            include_addresses=not contact_only_source,
        )
        homepage = data.get("homepage", "")
        sns_links = compact_sns_links(data.get("sns_links") or [])
        if perplexity_contact_source:
            sources["homepage"] = {"fields": {}, "source_url": ""}
            sources["perplexity"] = homepage_contact_source(
                contact_candidates,
                contact_points,
                sns_links,
                "",
            )
        else:
            sources["homepage"] = homepage_contact_source(
                contact_candidates,
                contact_points,
                sns_links,
                str(homepage or ""),
            )
    fields, field_sources, field_source_urls = merge_db_fields(sources)
    return build_company_schema_payload(
        data,
        project_root,
        fields,
        field_sources,
        field_source_urls,
    )


def build_category_payload(
    category: str,
    items: list[dict[str, Any]],
    project_root: Path,
    use_html: bool = True,
) -> dict[str, Any]:
    blocks: list[TextBlock] = []
    chars_before = 0

    for item in items:
        source_url = item.get("source_url") or item.get("url") or ""
        html_saved_path = item.get("html_saved_path") or ""
        if use_html:
            lines = page_lines(item, project_root)
        else:
            lines = fallback_text_lines(item.get("text", ""))
        chars_before += sum(len(line) for line in lines)
        for line in lines:
            add_block(blocks, line, source_url, html_saved_path, category)

    deduped_text = "\n".join(block.text for block in blocks)
    fields = fields_from_lines([block.text for block in blocks])
    chars_after = len(deduped_text)
    reduction_ratio = 0.0
    if chars_before:
        reduction_ratio = round(1 - (chars_after / chars_before), 4)

    return {
        "fields": fields,
        "source_urls": list(dict.fromkeys(url for block in blocks for url in block.source_urls if url)),
        "input_item_count": len(items),
        "block_count": len(blocks),
        "chars_before": chars_before,
        "chars_after": chars_after,
        "reduction_ratio": reduction_ratio,
    }


def footer_payload(footer_texts: list[dict[str, Any]]) -> dict[str, Any]:
    blocks: list[TextBlock] = []
    chars_before = 0
    for footer in footer_texts:
        source_urls = footer.get("source_urls") or [""]
        lines = fallback_field_lines(footer.get("text", ""), default_label="푸터")
        chars_before += sum(len(line) for line in lines)
        for source_url in source_urls:
            for line in lines:
                add_block(blocks, line, source_url, "", "footer")

    deduped_text = "\n".join(block.text for block in blocks)
    fields = fields_from_lines([block.text for block in blocks])
    chars_after = len(deduped_text)
    return {
        "fields": fields,
        "source_urls": list(dict.fromkeys(url for block in blocks for url in block.source_urls if url)),
        "input_item_count": len(footer_texts),
        "block_count": len(blocks),
        "chars_before": chars_before,
        "chars_after": chars_after,
        "reduction_ratio": round(1 - (chars_after / chars_before), 4) if chars_before else 0.0,
    }


def group_pages_by_category(candidate_pages: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for page in candidate_pages:
        categories = page.get("categories") or ["uncategorized"]
        for category in categories:
            grouped.setdefault(category, []).append(page)
    return grouped


def compact_value_candidate(item: dict[str, Any]) -> dict[str, Any]:
    compact: dict[str, Any] = {}
    for key in ("value", "source_urls"):
        value = item.get(key)
        if value not in (None, "", [], {}):
            compact[key] = value
    return compact


def compact_contact_candidates(
    contact_candidates: dict[str, Any],
    contact_points: list[dict[str, Any]] | None = None,
    include_addresses: bool = True,
) -> dict[str, list[dict[str, Any]]]:
    compacted = {
        "emails": [compact_value_candidate(item) for item in contact_candidates.get("emails") or []],
        "phones": [compact_value_candidate(item) for item in contact_candidates.get("phones") or []],
        "faxes": [compact_value_candidate(item) for item in contact_candidates.get("faxes") or []],
    }
    compacted_points = compact_contact_points(contact_points or [], include_addresses=include_addresses)
    if compacted_points:
        compacted["contact_points"] = compacted_points
    return compacted


def compact_sns_links(sns_links: list[dict[str, Any]]) -> list[dict[str, str]]:
    compacted: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in sns_links or []:
        if not isinstance(item, dict):
            continue
        platform = normalize_space(str(item.get("platform") or ""))
        url = normalize_space(str(item.get("url") or ""))
        if not platform or not url:
            continue
        key = (platform.lower(), url)
        if key in seen:
            continue
        seen.add(key)
        record = {"platform": platform, "url": url}
        source_url = normalize_space(str(item.get("source_url") or ""))
        text = normalize_space(str(item.get("text") or ""))
        if source_url:
            record["source_url"] = source_url
        if text:
            record["text"] = text
        compacted.append(record)
    return compacted


def compact_contact_point(point: dict[str, Any], include_addresses: bool = True) -> dict[str, Any]:
    compact: dict[str, Any] = {}
    keys = ("label", "addresses", "phones", "faxes", "emails", "source_url") if include_addresses else (
        "label", "phones", "faxes", "emails", "source_url"
    )
    for key in keys:
        value = point.get(key)
        if value not in (None, "", [], {}):
            compact[key] = value
    return compact


def compact_contact_points(contact_points: list[dict[str, Any]], include_addresses: bool = True) -> list[dict[str, Any]]:
    return [compact_contact_point(point, include_addresses=include_addresses) for point in contact_points]


def url_map_candidate_url(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        return str(value.get("url") or "").strip()
    return ""


def is_tracking_url_map_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    path = urllib.parse.unquote(parsed.path or "").lower()
    query = urllib.parse.unquote(parsed.query or "").lower()
    if any(token in path for token in ("bannerhit", "adclick", "click.php", "/click/")):
        return True
    query_keys = {key.lower() for key, _ in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)}
    return bool({"redirect", "redirect_url", "return_url", "target_url"} & query_keys) or (
        "url=" in query and any(token in path for token in ("banner", "hit", "click", "ad"))
    )


def product_like_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    path = urllib.parse.unquote(parsed.path or "").lower()
    query = urllib.parse.unquote(parsed.query or "").lower()
    return any(token in path or token in query for token in ("product", "products", "shop", "goods", "item", "catalog", "ca_id"))


def representative_url_score(label: str, url: str) -> int:
    parsed = urllib.parse.urlparse(url)
    path = urllib.parse.unquote(parsed.path or "/").lower()
    query = urllib.parse.unquote(parsed.query or "").lower()
    score = 0
    if not query:
        score += 10
    score -= path.count("/") * 2
    if label == "product":
        if path.rstrip("/") in ("/shop", "/product", "/products", "/goods", "/catalog"):
            score += 220
        if any(token in path for token in ("/shop/list", "/product/list", "/products/list", "/goods/list", "/category")):
            score += 90
        if "ca_id=" in query:
            score += 70
        if any(token in path for token in ("/shop/item", "/product/detail", "/products/detail", "/goods/view")):
            score -= 50
        if any(token in query for token in ("it_id=", "item_id=", "goods_no=", "product_no=")):
            score -= 40
    return score


def select_representative_url(label: str, values: list[Any], fallback_values: list[Any] | None = None) -> str:
    candidates: list[str] = []
    for value in values or []:
        url = url_map_candidate_url(value)
        if url and not is_tracking_url_map_url(url):
            append_unique(candidates, url)
    if label == "product":
        for value in fallback_values or []:
            url = url_map_candidate_url(value)
            if url and product_like_url(url) and not is_tracking_url_map_url(url):
                append_unique(candidates, url)
    if not candidates:
        return ""
    return sorted(candidates, key=lambda url: representative_url_score(label, url), reverse=True)[0]


def localize_url_map(url_map: dict[str, Any]) -> dict[str, str | None]:
    localized: dict[str, str | None] = {label: None for label in URL_MAP_CATEGORY_LABELS.values()}
    if not isinstance(url_map, dict):
        return localized
    raw_by_label: dict[str, list[Any]] = {}
    for category, values in url_map.items():
        label = URL_MAP_CATEGORY_LABELS.get(str(category), str(category))
        raw_by_label.setdefault(label, []).extend(values or [])
    fallback_other_values = raw_by_label.get("example", [])
    for label, values in raw_by_label.items():
        localized.setdefault(label, None)
        representative = select_representative_url(label, values, fallback_other_values)
        if representative:
            localized[label] = representative
    used_specific_urls = {
        url
        for label, url in localized.items()
        if label != "example"
        if url
    }
    if localized.get("example") and localized["example"] in used_specific_urls:
        other_candidates = [
            url_map_candidate_url(value)
            for value in fallback_other_values
            if url_map_candidate_url(value)
            and url_map_candidate_url(value) not in used_specific_urls
            and not is_tracking_url_map_url(url_map_candidate_url(value))
        ]
        localized["example"] = other_candidates[0] if other_candidates else None
    return localized


def field_value(fields: dict[str, Any], *keys: str) -> str:
    normalized_fields = {
        re.sub(r"\s+", "", str(key)): value
        for key, value in fields.items()
    }
    for key in keys:
        value = fields.get(key)
        if value in (None, "", [], {}):
            value = normalized_fields.get(re.sub(r"\s+", "", key))
        if value not in (None, "", [], {}):
            return normalize_space(str(value))
    return ""


def value_candidate(value: str, source_url: str, kind: str = "") -> dict[str, Any]:
    candidate: dict[str, Any] = {"value": value, "source_urls": [source_url] if source_url else []}
    if kind:
        candidate["kind"] = kind
    return candidate


def build_bizno_text(fields: dict[str, Any], summary: str) -> str:
    lines: list[str] = []
    for key, value in fields.items():
        text = normalize_space(str(value or ""))
        if text:
            lines.append(f"{key}: {text}")
    summary = normalize_space(summary)
    if summary:
        lines.append(f"summary: {summary}")
    return "\n".join(lines)


def build_saramin_text(fields: dict[str, Any]) -> str:
    lines: list[str] = []
    for key, value in fields.items():
        if isinstance(value, list):
            text = ", ".join(normalize_space(str(item)) for item in value if normalize_space(str(item)))
        elif isinstance(value, dict):
            text = json.dumps(value, ensure_ascii=False)
        else:
            text = normalize_space(str(value or ""))
        if text:
            lines.append(f"{key}: {text}")
    return "\n".join(lines)


def build_bizno_payload(data: dict[str, Any]) -> dict[str, Any]:
    fields = data.get("fields") if isinstance(data.get("fields"), dict) else {}
    bizno_url = str(data.get("bizno_url") or "")
    selected_url = str(data.get("selected_url") or "").strip()
    homepage = selected_url or field_value(fields, "홈페이지", "본사홈페이지")
    email = field_value(fields, "회사이메일", "회사 이메일", "대표이메일", "대표 이메일", "이메일")
    phone = field_value(fields, "전화번호", "대표전화", "대표 전화")
    fax = field_value(fields, "팩스번호", "팩스")
    address = field_value(fields, "회사주소", "회사 주소", "본사주소", "본사 주소", "주소")

    contact_candidates = {"emails": [], "phones": [], "faxes": []}
    if email:
        contact_candidates["emails"].append(value_candidate(email, bizno_url))
    if phone:
        contact_candidates["phones"].append(value_candidate(phone, bizno_url))
    if fax:
        contact_candidates["faxes"].append(value_candidate(fax, bizno_url))

    location_candidates: list[dict[str, Any]] = []
    if address:
        location_candidates.append(value_candidate(address, bizno_url))

    contact_point: dict[str, Any] = {"label": "본사", "source_url": bizno_url}
    if address:
        contact_point["addresses"] = [address]
    if phone:
        contact_point["phones"] = [phone]
    if fax:
        contact_point["faxes"] = [fax]
    if email:
        contact_point["emails"] = [email]
    contact_points = [contact_point] if len(contact_point) > 2 else []

    text = build_bizno_text(fields, str(data.get("summary") or ""))
    mapped_fields = compact_fields(fields)
    summary = normalize_space(str(data.get("summary") or ""))
    if summary:
        mapped_fields["summary"] = summary
    return {
        "company_name": data.get("company_name", ""),
        "homepage": homepage or None,
        "status": data.get("status", "completed"),
        "reason": data.get("reason", ""),
        "source_type": "bizno_only",
        "text_by_category": {
            "bizno": {
                "fields": mapped_fields,
                "source_urls": [bizno_url] if bizno_url else [],
            }
        } if mapped_fields else {},
        "contact_candidates": compact_contact_candidates(
            contact_candidates,
            contact_points=contact_points,
        ),
        "url_map": dict(EMPTY_LOCALIZED_URL_MAP),
    }


def is_bizno_result(data: dict[str, Any]) -> bool:
    return data.get("method") == "bizno_business_number" or data.get("source_type") == "bizno_only"


def build_payload(data: dict[str, Any], project_root: Path) -> dict[str, Any]:
    if is_bizno_result(data):
        return build_bizno_payload(data)

    source_type = data.get("source_type", "") or "homepage"
    saramin_resolution = data.get("saramin_resolution") if isinstance(data.get("saramin_resolution"), dict) else {}
    saramin_fields = saramin_resolution.get("fields") if isinstance(saramin_resolution.get("fields"), dict) else {}
    saramin_source_url = str(saramin_resolution.get("selected_url") or saramin_resolution.get("saramin_url") or "")
    bizno_resolution = data.get("bizno_resolution") if isinstance(data.get("bizno_resolution"), dict) else {}
    bizno_fields = bizno_resolution.get("fields") if isinstance(bizno_resolution.get("fields"), dict) else {}
    bizno_source_url = str(bizno_resolution.get("bizno_url") or "")
    jobkorea_resolution = data.get("jobkorea_resolution") if isinstance(data.get("jobkorea_resolution"), dict) else {}
    jobkorea_fields = jobkorea_resolution.get("fields") if isinstance(jobkorea_resolution.get("fields"), dict) else {}
    jobkorea_source_url = str(jobkorea_resolution.get("jobkorea_url") or jobkorea_resolution.get("selected_url") or "")
    contact_only_source = (
        source_type.endswith("_plus_homepage_contact")
        or source_type == "saramin_plus_homepage_contact"
        or source_type.endswith("_perplexity_plus_verified_contact")
    )

    text_by_category: dict[str, Any] = {}
    if not contact_only_source:
        grouped = group_pages_by_category(data.get("candidate_pages") or [])
        for category in sorted(grouped):
            payload = build_category_payload(category, grouped[category], project_root)
            text_by_category[category] = {
                "fields": payload["fields"],
                "source_urls": payload["source_urls"],
            }

        footer_texts = data.get("footer_texts") or []
        if footer_texts:
            payload = footer_payload(footer_texts)
            text_by_category["footer"] = {
                "fields": payload["fields"],
                "source_urls": payload["source_urls"],
            }

    saramin_mapped_fields = compact_fields(saramin_fields)
    if saramin_mapped_fields:
        text_by_category["saramin"] = {
            "fields": saramin_mapped_fields,
            "source_urls": [saramin_source_url] if saramin_source_url else [],
        }
    bizno_mapped_fields = compact_fields(bizno_fields)
    if bizno_mapped_fields:
        text_by_category["bizno"] = {
            "fields": bizno_mapped_fields,
            "source_urls": [bizno_source_url] if bizno_source_url else [],
        }
    jobkorea_mapped_fields = compact_fields(jobkorea_fields)
    if jobkorea_mapped_fields:
        text_by_category["jobkorea"] = {
            "fields": jobkorea_mapped_fields,
            "source_urls": [jobkorea_source_url] if jobkorea_source_url else [],
        }

    result = {
        "company_name": data.get("company_name", ""),
        "homepage": data.get("homepage", ""),
        "source_type": source_type,
        "status": data.get("status", ""),
        "reason": data.get("reason", ""),
        "contact_candidates": compact_contact_candidates(
            data.get("contact_candidates") or {},
            contact_points=data.get("contact_point_candidates") or [],
            include_addresses=not contact_only_source,
        ),
        "sns_links": compact_sns_links(data.get("sns_links") or []),
        "url_map": localize_url_map(data.get("url_map") or {}),
    }
    if text_by_category:
        result["text_by_category"] = text_by_category
    return result


def safe_output_name(input_path: Path) -> str:
    return input_path.name


def iter_input_files(input_dir: Path, company: str | None, limit: int | None) -> list[Path]:
    files = sorted(path for path in input_dir.glob("*.json") if not path.name.startswith("_"))
    if company:
        files = [path for path in files if company in path.stem]
    if limit is not None:
        files = files[:limit]
    return files


def write_summary(output_dir: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    fieldnames = [
        "company_name",
        "status",
        "categories",
        "deduped_text_chars",
        "output_file",
    ]
    with (output_dir / SUMMARY_NAME).open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def category_chars(item: dict[str, Any]) -> int:
    fields = item.get("fields")
    if isinstance(fields, dict):
        return len(json.dumps(fields, ensure_ascii=False))
    return len(str(item.get("deduped_text") or ""))


def main() -> int:
    parser = argparse.ArgumentParser(description="Build deduplicated LLM payloads from Stage2 JSON files.")
    parser.add_argument("--input-dir", default=str(DEFAULT_INPUT_DIR))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    parser.add_argument("--company", default=None, help="Only process files whose stem contains this text.")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument(
        "--payload-format",
        choices=("llm", "db"),
        default="llm",
        help="Output payload shape. llm keeps source categories; db merges selected fields by source priority.",
    )
    parser.add_argument(
        "--input-type",
        choices=("auto", "stage2", "bizno"),
        default="auto",
        help="Input JSON type. auto detects Bizno resolver results by method.",
    )
    args = parser.parse_args()

    project_root = Path.cwd()
    input_dir = Path(args.input_dir)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    rows: list[dict[str, Any]] = []
    files = iter_input_files(input_dir, args.company, args.limit)
    for index, input_path in enumerate(files, start=1):
        data = json.loads(input_path.read_text(encoding="utf-8"))
        if args.input_type == "bizno":
            data["source_type"] = "bizno_only"
        elif args.input_type == "stage2":
            data.pop("source_type", None)
        if args.payload_format == "db":
            payload = build_db_payload(data, project_root)
        else:
            payload = build_payload(data, project_root)
        output_path = output_dir / safe_output_name(input_path)
        output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        if args.payload_format == "db":
            categories = {"COMPANY": {}}
            payload_chars = len(json.dumps(payload.get("COMPANY") or [], ensure_ascii=False))
            company_items = payload.get("COMPANY") if isinstance(payload.get("COMPANY"), list) else []
            summary_company_name = company_items[0].get("company_name", "") if company_items else ""
            summary_status = company_items[0].get("status", "") if company_items else ""
        else:
            categories = payload.get("text_by_category") or {}
            payload_chars = sum(category_chars(item) for item in categories.values())
            summary_company_name = payload.get("company_name", "")
            summary_status = payload.get("status", "")
        rows.append(
            {
                "company_name": summary_company_name,
                "status": summary_status,
                "categories": "|".join(sorted(categories)),
                "deduped_text_chars": payload_chars,
                "output_file": str(output_path),
            }
        )
        print(f"[{index}/{len(files)}] {input_path.name} -> {output_path.name}")

    write_summary(output_dir, rows)
    print(f"done: {len(rows)} payloads written to {output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
