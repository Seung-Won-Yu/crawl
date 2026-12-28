"""수집 결과의 파일 사본. DB를 다시 만들 때 재수집 없이 되돌리는 용도다.

<폴더>/companies/<법인등록번호>.json 과 <폴더>/contacts/<법인등록번호>.json 한 쌍이
기업 하나다. 예전 실행이 만든 companies.jsonl·contacts.jsonl만 있어도 읽는다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from common.files import replace_text


def _write(path: Path, value: Any) -> None:
    if not replace_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n"):
        print(f"사본을 쓰지 못함 (DB에는 저장됨): {path.name}", flush=True)


def write_company(folder: Path, company: dict[str, Any], contacts: list[dict[str, Any]]) -> None:
    name = f"{company['crno']}.json"
    _write(folder / "contacts" / name, contacts)
    _write(folder / "companies" / name, company)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def read_all(folder: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(기업 행, 연락처 행) 전체. 같은 기업이 양쪽에 있으면 기업별 파일이 최신이다."""
    company_files = {path.stem: path for path in sorted((folder / "companies").glob("*.json"))}
    companies: list[dict[str, Any]] = []
    contacts: list[dict[str, Any]] = []
    if (folder / "companies.jsonl").is_file():
        for name, rows in (("companies.jsonl", companies), ("contacts.jsonl", contacts)):
            rows += [row for row in _read_jsonl(folder / name) if row["crno"] not in company_files]
    elif not company_files:
        raise FileNotFoundError(f"수집 결과 사본이 없습니다: {folder}")
    for path in company_files.values():
        companies.append(json.loads(path.read_text(encoding="utf-8")))
        contacts += json.loads((folder / "contacts" / path.name).read_text(encoding="utf-8"))
    return companies, contacts
