"""크롤링 엔진을 가짜 웹 위에서 돌려 저장될 행을 돌려주는 시험용 연결부."""
from __future__ import annotations

import argparse
import tempfile
from pathlib import Path
from typing import Any

from crawling import build_llm_payload, extractor, run_stage2, worker

from .fake_web import FakeWeb
from .samples import Scenario


def run_company(scenario: Scenario) -> dict[str, Any]:
    web = FakeWeb(scenario.pages)
    args = argparse.Namespace(
        resolve_bizno=True,
        timeout=5,
        homepage_timeout=30.0,
        address_match_threshold=0.55,
        stop_on_error=False,
        no_stage_files=True,
        no_payload_files=True,
        resume_existing=False,
        save_pages=False,
        no_stage1_text=False,
        offset=0,
    )
    resources = worker.WorkerResources(
        worker.GlobalRequestGate(0, 0, 0),
        worker.GlobalRequestGate(0, 0, 0),
        source_workers=2,
    )
    try:
        with web.installed(), tempfile.TemporaryDirectory() as directory:
            result = worker.process_company(
                scenario.row,
                position=1,
                total=1,
                args=args,
                resources=resources,
                run_dir=Path(directory),
            )
    finally:
        resources.close()

    if result["outcome"] != "processed":
        return {"outcome": result["outcome"], "error": result.get("error", "")}
    company = dict(result["company_row"])
    assert company.pop("update_at"), "수집 시각이 비어 있다"
    return {
        "outcome": "processed",
        "company": company,
        "contacts": [[row["contact_type"], row["contact_value"]] for row in result["contact_rows"]],
    }


def text_contacts(text: str) -> dict[str, list[str]]:
    """홈페이지 평문 하나에서 뽑히는 연락처 (검증 게이트를 지나기 전 값)."""
    page = run_stage2.synthetic_stage1_text_page(
        {"landing_contact_sections": [{"text": text, "source_url": "https://sample.example/"}]}
    )
    profile = extractor.extract_stage2_profile([page] if page else [])
    points = profile["contact_point_candidates"]
    candidates = build_llm_payload.compact_contact_candidates(
        profile["contact_candidates"], contact_points=points, include_addresses=False
    )
    fields = build_llm_payload.homepage_contact_source(candidates, points, [], "")["fields"]
    return {
        key: build_llm_payload.split_contact_values(fields.get(label))
        for key, label in (("phones", "전화번호"), ("faxes", "팩스번호"), ("emails", "이메일"))
    }
