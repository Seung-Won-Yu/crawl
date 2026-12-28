"""공공데이터포털(금융위원회 기업·재무, 국세청 사업자상태) 요청.

오류 메시지에는 서비스 키가 든 주소가 섞일 수 있어 항상 가린 뒤 내보낸다.
"""

from __future__ import annotations

import concurrent.futures
import re
import time
from datetime import date
from typing import Any, Callable, Iterable, Iterator, TypeVar

import requests

from common.redact import redact

# 2026-08 기준 http 요청에는 응답하지 않는다(read timeout) — https 필수.
COMPANY_URL = "https://apis.data.go.kr/1160100/service/GetCorpBasicInfoService_V2/getCorpOutline_V2"
FINANCE_BASE_URL = "https://apis.data.go.kr/1160100/service/GetFinaStatInfoService_V2"
STATUS_URL = "https://api.odcloud.kr/api/nts-businessman/v1/status"
STATUS_BATCH_LIMIT = 100
MAX_WAIT_SECONDS = 16

Item = TypeVar("Item")
Result = TypeVar("Result")


class PublicApiError(RuntimeError):
    """재시도 끝에도 쓸 수 있는 응답을 받지 못했다."""


def _with_retries(label: str, request: Callable[[], Result], max_retries: int) -> Result:
    for attempt in range(1, max_retries + 1):
        try:
            return request()
        except (requests.RequestException, ValueError, TypeError, KeyError) as exc:
            reason = redact(exc) or type(exc).__name__
            if attempt == max_retries:
                # 원인 예외에는 키가 든 주소가 그대로 있으므로 이어 붙이지 않는다.
                raise PublicApiError(f"{label}: {max_retries}번 시도했지만 실패 ({reason})") from None
            print(f"{label}: 실패, 다시 시도합니다 {attempt}/{max_retries} ({reason})", flush=True)
            time.sleep(min(2 ** (attempt - 1), MAX_WAIT_SECONDS))
    raise ValueError("max_retries는 1 이상이어야 합니다")


def _json(response: requests.Response) -> Any:
    """키나 활용신청에 문제가 있으면 포털은 JSON 대신 XML로 이유를 보낸다. 그 이유를 살린다."""
    if response.content.lstrip().startswith(b"<"):
        text = response.content.decode("utf-8", errors="replace")
        if reason := re.search(r"<returnAuthMsg>\s*([^<]+?)\s*</returnAuthMsg>", text):
            raise ValueError(f"API 오류 {reason[1]}")
    response.raise_for_status()
    return response.json()


def _items(value: Any) -> list[dict[str, Any]]:
    """결과가 0건이면 items가 빈 문자열, 1건이면 목록이 아닌 dict 하나로 온다."""
    if isinstance(value, dict) and "item" in value:
        value = value["item"]
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    return []


def fetch_page(
    url: str, key: str, page: int, page_size: int, *, max_retries: int = 5, timeout: int = 60
) -> tuple[int, int, list[dict[str, Any]]]:
    """한 페이지를 받아 (페이지 번호, 전체 건수, 항목)을 돌려준다.

    항목 수가 전체 건수와 맞지 않는 응답은 실패로 보고 다시 받는다. 빈 응답을 받은
    페이지를 완료로 기록하면 그 페이지의 기업이 통째로 빠지기 때문이다.
    """

    def request() -> tuple[int, int, list[dict[str, Any]]]:
        response = requests.get(
            url,
            params={"serviceKey": key, "pageNo": page, "numOfRows": page_size, "resultType": "json"},
            timeout=timeout,
        )
        payload = _json(response)["response"]
        header = payload.get("header") or {}
        if str(header.get("resultCode")) != "00":
            raise ValueError(f"API 오류 {header.get('resultCode')} {header.get('resultMsg')}")
        body = payload["body"]
        total = int(body["totalCount"])
        items = _items(body.get("items"))
        expected = max(min(page_size, total - (page - 1) * page_size), 0)
        if len(items) != expected:
            raise ValueError(f"항목 {expected}건이 와야 하는데 {len(items)}건이 왔습니다")
        return page, total, items

    return _with_retries(f"{url.rsplit('/', 1)[-1]} {page}페이지", request, max_retries)


def fetch_business_status(
    rows: list[tuple[str, str]], key: str, *, max_retries: int = 3, timeout: int = 30
) -> list[tuple[str, str, date]]:
    """(crno, 사업자번호) 묶음의 국세청 상태를 (crno, 상태, 확인일)로 돌려준다."""
    numbers = [number for _, number in rows]

    def request() -> list[tuple[str, str, date]]:
        response = requests.post(
            STATUS_URL,
            params={"serviceKey": key},
            json={"b_no": numbers},
            headers={"Accept": "application/json"},
            timeout=timeout,
        )
        data = _json(response).get("data")
        # data 없는 응답을 받아들이면 묶음 전체가 'Unknown'으로 저장된다.
        if not isinstance(data, list) or not data:
            raise ValueError("상태 목록이 없는 응답입니다")
        statuses = {
            str(item.get("b_no") or "").strip(): str(item.get("b_stt") or "").strip()
            for item in data
            if isinstance(item, dict)
        }
        if not any(number in statuses for number in numbers):
            raise ValueError("요청한 사업자번호가 응답에 없습니다")
        today = date.today()
        return [(crno, statuses.get(number) or "Unknown", today) for crno, number in rows]

    return _with_retries(f"국세청 상태조회 {len(rows)}건", request, max_retries)


def run_bounded(
    work: Callable[[Item], Result], items: Iterable[Item], workers: int
) -> Iterator[Result]:
    """동시에 workers개씩 처리하고 끝난 순서대로 돌려준다.

    앞서 받은 결과가 메모리에 쌓이지 않게 조금씩만 맡긴다. 하나가 실패하면 새 작업은
    맡기지 않고, 이미 받고 있던 것까지 돌려준 뒤 그 실패를 던진다.
    """
    queue = iter(items)
    failure: Exception | None = None
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        pending: set[concurrent.futures.Future[Result]] = set()
        while True:
            while failure is None and len(pending) < workers * 2:
                try:
                    pending.add(executor.submit(work, next(queue)))
                except StopIteration:
                    break
            if not pending:
                break
            done, pending = concurrent.futures.wait(
                pending, return_when=concurrent.futures.FIRST_COMPLETED
            )
            for future in done:
                error = future.exception()
                if error is None:
                    yield future.result()
                elif isinstance(error, Exception):
                    failure = failure or error
                else:
                    raise error
    if failure is not None:
        raise failure
