"""수집할 기업 고르기. 실행기(대상 수 표시)와 수집기(대상 조회)가 같은 조건을 쓴다."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from psycopg2.extras import RealDictCursor

# 계속사업자·영리 기업만 통과하는 뷰 (database/crawl_targets.sql).
# 실측 기준 폐업·휴업·사업자번호 없음이 전체의 46%였고 그 구간의 수집 성공률은 0.02~3.4%였다.
FILTERED_SOURCE = "public.crawl_targets"
UNFILTERED_SOURCE = "public.preprocessed"

COLUMNS = """
       p.crno,
       btrim(p."corpNm")                                  AS company_name,
       p."bzno"                                           AS business_registration_number,
       btrim(concat_ws(' ', p."enpBsadr", p."enpDtadr"))  AS registered_address,
       p."enpHmpgUrl"                                     AS homepage,
       p."enpRprFnm"                                      AS representative,
       p."enpTlno"                                        AS phone_number,
       p."enpFxno"                                        AS fax_number,
       p."sicNm"                                          AS source_industry,
       p."enpMainBizNm"                                   AS source_business_overview,
       p."enpEmpeCnt"                                     AS source_employee_count,
       p."smenpYn"                                        AS source_small_company_yn
"""


@dataclass(frozen=True)
class Targets:
    skip_existing: bool = False  # 이미 저장된 기업 제외 (중단 후 이어하기도 이것으로 된다)
    max_crno: str = ""  # 이 번호 미만만
    shard_count: int = 1  # 여러 레인이 겹치지 않게 나눈 조각 수
    shard_index: int = 0
    source: str = FILTERED_SOURCE

    def _where(self) -> tuple[str, list[Any]]:
        conditions = ["p.crno ~ '^[0-9]{13}$'", """btrim(p."corpNm") <> ''"""]
        params: list[Any] = []
        if self.skip_existing:
            conditions.append(
                "NOT EXISTS (SELECT 1 FROM public.companies AS c WHERE c.crno = p.crno)"
            )
        if self.shard_count > 1:
            # 끝 두 자리의 나머지로 나누면 조각 크기가 고르다 (실측 편차 0.06%)
            conditions.append("mod(substr(p.crno, 12, 2)::int, %s) = %s")
            params += [self.shard_count, self.shard_index]
        if self.max_crno:
            conditions.append("p.crno < %s")
            params.append(self.max_crno)
        return " AND ".join(conditions), params

    def count(self, connection: Any) -> int:
        where, params = self._where()
        with connection.cursor() as cursor:
            cursor.execute(
                f"SELECT count(DISTINCT p.crno) FROM {self.source} AS p WHERE {where}", params
            )
            return int(cursor.fetchone()[0])

    def fetch(self, connection: Any, *, after_crno: str, size: int) -> list[dict[str, str]]:
        """after_crno 다음 기업부터 size개. 빈 값은 빈 문자열로 맞춘다."""
        where, params = self._where()
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                f"SELECT DISTINCT ON (p.crno) {COLUMNS} FROM {self.source} AS p "
                f"WHERE {where} AND p.crno > %s ORDER BY p.crno LIMIT %s",
                [*params, after_crno, size],
            )
            return [
                {name: str(value or "").strip() for name, value in row.items()}
                for row in cursor.fetchall()
            ]
