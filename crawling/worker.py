"""기업 하나를 처음부터 끝까지 처리한다.

사람인·비즈노를 동시에 조회하고, 거기서 알게 된 홈페이지를 읽은 뒤 저장할 행으로 합친다.
"""

from __future__ import annotations

from collections.abc import Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from . import bizno, homepage, merge, saramin
from .http_gate import SourceClient
from .saramin import SourceInfo


@dataclass
class CompanyResult:
    company: dict[str, Any]
    contacts: list[dict[str, str]]
    reason: str = ""
    keep_existing: bool = False  # 일부를 읽지 못한 결과라 이미 저장된 값이 있으면 덮지 않는다
    unreadable: bool = False  # 출처 화면이 예상과 달랐다. 계속되면 차단됐거나 화면이 바뀐 것이다


@dataclass
class Crawler:
    """수집에 쓰는 연결과 설정. 모든 작업 스레드가 하나를 함께 쓴다."""

    saramin: SourceClient
    bizno: SourceClient | None
    homepage_timeout: float = 30.0
    address_threshold: float = 0.55
    lookup_threads: int = 2
    _lookups: ThreadPoolExecutor = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._lookups = ThreadPoolExecutor(self.lookup_threads, thread_name_prefix="bizno")

    def close(self) -> None:
        for client in (self.saramin, self.bizno):
            if client is not None:
                client.gate.stop()
        self._lookups.shutdown(wait=True, cancel_futures=True)

    def _find_saramin(self, row: Mapping[str, Any]) -> SourceInfo | None:
        return saramin.find_company(
            self.saramin,
            name=row["company_name"],
            address=row["registered_address"],
            representative=row["representative"],
            address_threshold=self.address_threshold,
        )

    def _find_bizno(self, row: Mapping[str, Any]) -> SourceInfo | None:
        if self.bizno is None:
            return None
        return bizno.find_company(self.bizno, row["business_registration_number"])

    def process(self, row: Mapping[str, Any]) -> CompanyResult:
        """사람인·비즈노를 읽지 못하면 SourceUnavailable. '정보 없음'과 구별해야
        다음 실행에서 다시 시도하고, 이미 저장된 값을 빈 값으로 덮지 않는다."""
        bizno_lookup: Future[SourceInfo | None] = self._lookups.submit(self._find_bizno, row)
        sources = merge.Sources(
            saramin=self._find_saramin(row) or SourceInfo(),
            bizno=bizno_lookup.result() or SourceInfo(),
        )
        for source in (sources.saramin, sources.bizno):
            if address := homepage.normalize_homepage(source.homepage):
                sources.homepage = homepage.collect(address, timeout=self.homepage_timeout)
                break
        contacts = merge.build_contact_rows(row, sources)
        company = merge.build_company_row(row, sources, contacts)
        troubles = {sources.saramin.trouble, sources.bizno.trouble} - {""}
        return CompanyResult(
            company,
            contacts,
            _reason(company, sources),
            keep_existing=sources.homepage.unreachable or bool(troubles),
            unreadable="unreadable" in troubles,
        )


def _reason(company: Mapping[str, Any], sources: merge.Sources) -> str:
    """이메일·SNS를 얻지 못한 이유. 화면에 그대로 보여준다."""
    if company["status"] == "success":
        return ""
    if sources.homepage.homepage:
        return sources.homepage.problem or "홈페이지에 이메일·SNS가 없음"
    if sources.saramin.trouble == "unreadable":
        return "사람인 기업 화면을 읽을 수 없음"
    if not sources.saramin.fields and not sources.bizno.fields:
        return "사람인·비즈노에서 같은 회사를 찾지 못함"
    return "사람인·비즈노에 홈페이지 주소가 없음"
