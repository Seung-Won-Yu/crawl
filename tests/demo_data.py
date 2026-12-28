"""표본 화면(npm run demo)에 쓰는 지어낸 데이터를 만든다.

  python -m tests.demo_data

임시 PostgreSQL에 가짜 기업을 넣고 실제 조회 코드로 내보내므로, 표본 화면은 실제
화면과 같은 형식을 쓴다. 회사명·대표자·전화번호·주소는 모두 지어낸 것이다.
(전화 국번 0xx는 배정되지 않는 번호이고 .example은 등록할 수 없는 도메인이다.)
"""
from __future__ import annotations

import io
import json
import os
import random
from contextlib import closing, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest import mock

from psycopg2.extras import execute_values

import load_financial_postgres
from crawling.progress import Progress
from dashboard import facets, static_export
from tests.support import db, pg

FOLDER = Path(__file__).resolve().parent.parent / "dashboard_src" / "demo-data"
KST = timezone(timedelta(hours=9))
LAST_CRAWL = datetime(2026, 1, 15, 18, 0, tzinfo=KST)
COMPANY_COUNT = 72

REGIONS = {
    "서울특별시 강남구": 8, "서울특별시 마포구": 4, "서울특별시 금천구": 4, "경기도 수원시": 6, "경기도 화성시": 6,
    "경기도 성남시": 5, "인천광역시 남동구": 4, "부산광역시 사상구": 4, "부산광역시 강서구": 3,
    "대구광역시 달서구": 3, "광주광역시 광산구": 2, "대전광역시 유성구": 3, "울산광역시 남구": 2,
    "세종특별자치시 조치원읍": 1, "강원특별자치도 원주시": 2, "충청북도 청주시": 3, "충청남도 천안시": 3,
    "전북특별자치도 전주시": 2, "전라남도 여수시": 1, "경상북도 구미시": 3, "경상남도 창원시": 3, "제주특별자치도 제주시": 1,
}
INDUSTRIES = {
    ("자동차 부품 제조업", "정밀"): "절삭 가공 부품과 금형 제작",
    ("식료품 제조업", "푸드"): "냉동 식품 생산",
    ("소프트웨어 개발 및 공급업", "소프트"): "업무용 소프트웨어 개발",
    ("산업용 기계 도매업", "상사"): "산업 자재 유통",
    ("건물 건설업", "건설"): "소규모 건축과 시설 보수",
    ("화물 운송업", "물류"): "화물 운송과 창고 보관",
    ("환경 정화 및 폐기물 처리업", "환경"): "폐수 처리 설비 운영",
    ("경영 컨설팅업", "컨설팅"): "생산 공정 진단",
}
WORDS = "한빛 누리 솔잎 가람 미리내 옛터 바다 이슬 새벽 도담 마루 늘봄 해솔 다온 라온 온새 비단 초롱".split()
OWNERS = [a + b for a in "김이박최정강조윤" for b in ("가온", "다온", "누리", "해든", "여울")]
SIZES = [("중소기업", 4, 9), ("중소기업", 10, 48), ("중소기업", 50, 98), ("중견기업", 100, 290), ("대기업", 300, 2400), (None, 0, 0)]


def _companies(pick: random.Random) -> list[dict[str, Any]]:
    addresses = [address for address, weight in REGIONS.items() for _ in range(weight)]
    items = []
    for index in range(COMPANY_COUNT):
        (industry, suffix), overview = pick.choice(list(INDUSTRIES.items()))
        address = addresses[index % len(addresses)]
        size, low, high = pick.choices(SIZES, (3, 6, 3, 2, 1, 2))[0]
        reach = pick.choices(("success", "check", "failed"), (11, 4, 3))[0]
        site = f"company{index + 1:02d}.example"
        phone = f"{pick.choice(('02', '031', '051', '070'))}-0{pick.randint(10, 99)}-{pick.randint(1000, 9999)}"
        contacts = [("phone_number", phone)] if pick.random() < 0.8 else []
        if pick.random() < 0.4:
            contacts.append(("fax_number", phone[:-4] + f"{pick.randint(1000, 9999)}"))
        if reach == "success":
            if pick.random() < 0.85:
                contacts.append(("email", f"{pick.choice(('info', 'sales', 'contact'))}@{site}"))
            if pick.random() < 0.35 or contacts[-1][0] != "email":
                contacts.append(("sns", f"https://sns.example/company{index + 1:02d}"))
        items.append(
            {
                "crno": f"99990000{index + 1:05d}",
                "company_name": f"(주)표본{pick.choice(WORDS)}{suffix}",
                "owner": pick.choice(OWNERS),
                "industry": industry,
                "company_address": f"{address} 가상로 {pick.randint(1, 200)}",
                "business_description": overview,
                "homepage": None if reach == "failed" else f"https://{site}/",
                "company_type": size,
                "employee_count": f"{pick.randint(low, high):,}명" if size else None,
                "revenue": None,
                "status": reach.upper(),
                "update_at": LAST_CRAWL - timedelta(minutes=pick.randint(0, 60 * 24 * 20)),
                "contacts": contacts,
                "sales": pick.randint(5, 900) * 100_000_000 if size and pick.random() < 0.8 else None,
            }
        )
    return items


def _statements(pick: random.Random, crno: str, sales: float) -> list[tuple[Any, ...]]:
    rows = []
    assets = sales * pick.uniform(0.6, 1.4)
    for year in range(2020, 2025):
        sales *= pick.uniform(0.88, 1.22)
        assets *= pick.uniform(0.95, 1.12)
        profit = sales * pick.uniform(-0.04, 0.14)
        debt = assets * pick.uniform(0.25, 0.7)
        amounts = (sales, profit, profit * 0.78, assets, debt, assets - debt)
        ratio = f"{debt / (assets - debt) * 100:.2f}"
        rows.append(
            ("summary", f"{year}1231", crno, str(year), "120", "요약재무제표(별도)",
             *(str(round(amount, -6))[:-2] for amount in amounts), ratio)
        )
    return rows


def fill(connection: Any) -> None:
    pick = random.Random(20260115)
    items = _companies(pick)
    columns = [name for name in items[0] if name not in ("contacts", "sales")]
    statements = [row for item in items if item["sales"] for row in _statements(pick, item["crno"], item["sales"])]
    with connection, connection.cursor() as cursor:
        execute_values(
            cursor,
            'INSERT INTO preprocessed (crno, "corpNm", verified_at) VALUES %s',
            [(item["crno"], item["company_name"], "2026-01-12") for item in items],
        )
        execute_values(
            cursor,
            f"INSERT INTO companies ({', '.join(columns)}) VALUES %s",
            [tuple(item[name] for name in columns) for item in items],
        )
        execute_values(
            cursor,
            "INSERT INTO contacts (crno, contact_type, contact_value) VALUES %s",
            [(item["crno"], *contact) for item in items for contact in item["contacts"]],
        )
        execute_values(
            cursor,
            "INSERT INTO financial_statements_raw (statement_type, bas_dt, crno, biz_year, fncl_dcd, "
            "fncl_dcd_nm, enp_sale_amt, enp_bzop_pft, enp_crtm_npf, enp_tast_amt, enp_tdbt_amt, "
            "enp_tcpt_amt, fncl_debt_rto) VALUES %s",
            statements,
        )


def pipeline_status() -> dict[str, Any]:
    """수집이 절반쯤 진행된 화면."""
    progress = Progress(total=240, saved=100, contacts=214)
    outcomes = [("success", "", 71), ("check", "홈페이지에 이메일·SNS가 없음", 14),
                ("check", "홈페이지에 접속할 수 없음", 6), ("failed", "사람인·비즈노에서 같은 회사를 찾지 못함", 9),
                ("failed", "사람인·비즈노에 홈페이지 주소가 없음", 5), ("retry", "사람인 접속 실패 (ConnectTimeout)", 2)]
    queue = [(status, reason) for status, reason, count in outcomes for _ in range(count)]
    random.Random(7).shuffle(queue)
    for index, (status, reason) in enumerate(queue):
        progress.record(f"(주)표본{WORDS[index % len(WORDS)]}상사", status, reason)
    current = {
        "run_id": "20260115_171200", "phase": "crawling", "running": True, "dry_run": False, "limit": 240,
        "skip_existing": True, "company_count": 240, "error": None,
        "started_at": "2026-01-15T17:12:00", "updated_at": "2026-01-15T17:40:00", "finished_at": None,
        "progress": {
            **{name: getattr(progress, name) for name in ("total", "done", "saved", "contacts", "retry", "error")},
            "statuses": dict(progress.statuses),
            "reasons": dict(progress.reasons.most_common()),
            "recent": [{**item, "at": "2026-01-15T17:39:00"} for item in list(progress.recent)[::-1]],
        },
        "log_tail": "[17:12:00] 수집 대상 240개 (public.crawl_targets, 신규만)\n"
                    "[17:39:42] [lane0] 저장: 기업 50개, 연락처 107개\n",
    }
    finished = {"dry_run": False, "limit": None, "skip_existing": True, "error": None, "running": False}
    return {
        "running": True,
        "can_control": False,
        "current": current,
        "history": [
            {**current, "progress": None, "log_tail": ""},
            {**finished, "run_id": "20260114_090000", "phase": "done", "company_count": 1200,
             "started_at": "2026-01-14T09:00:00", "finished_at": "2026-01-14T11:26:00"},
            {**finished, "run_id": "20260113_100000", "phase": "stopped", "company_count": 1200,
             "started_at": "2026-01-13T10:00:00", "finished_at": "2026-01-13T10:31:00"},
        ],
    }


def generate(folder: Path) -> None:
    with mock.patch.dict(os.environ, pg.environment()):
        db.reset()
        with closing(db.connect_admin()) as connection:
            fill(connection)
            with connection, connection.cursor() as cursor, redirect_stdout(io.StringIO()):
                load_financial_postgres.rebuild_summary_tables(cursor)
        with closing(facets.connect()) as connection:
            facets.sync_facets(connection, log=lambda *_: None)
            static_export.export(connection, folder)
    text = json.dumps(pipeline_status(), ensure_ascii=False, separators=(",", ":"))
    (folder / "pipeline-status.json").write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    generate(FOLDER)
    print(f"표본 데이터를 {FOLDER}에 저장했습니다")
