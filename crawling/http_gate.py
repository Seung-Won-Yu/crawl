"""사람인·비즈노에 보내는 요청의 간격, 차단 대기, 실패 판정.

작업 스레드가 몇 개든 한 사이트로 가는 요청은 RequestGate 하나를 함께 지난다.
기업 홈페이지는 회사마다 다른 서버라 여기를 거치지 않는다 (homepage.py).
"""

from __future__ import annotations

import random
import threading
import time
from dataclasses import dataclass, field

import requests

BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36"
)
REQUEST_HEADERS = {
    "User-Agent": BROWSER_USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    "Connection": "close",
}
BLOCKED_STATUS_CODES = {403, 429, 503}
# 정상 응답(200)으로 온 차단·점검 안내에 나오는 말
BLOCK_PAGE_MARKERS = (
    "captcha", "access denied", "unusual traffic", "too many requests", "just a moment",
    "잠시 후 다시", "잠시후 다시", "비정상적인 접근", "비정상적인 접속", "접근이 차단", "접속이 차단",
    "접근이 제한", "접속이 제한", "로봇이 아닙니다", "자동입력 방지", "자동 입력 방지", "서비스 점검", "시스템 점검",
)


class SourceUnavailable(RuntimeError):
    """출처 사이트를 읽지 못했다. '회사가 없다'와 다르므로 나중에 다시 시도해야 한다."""


class RequestGate:
    """요청 시작 시각 사이의 간격을 모든 스레드에 걸쳐 지킨다."""

    def __init__(
        self,
        interval: float,
        jitter: float = 0.0,
        blocked_cooldown: float = 0.0,
        failure_cooldown: float = 0.0,
    ) -> None:
        self.interval = max(0.0, interval)
        self.jitter = max(0.0, jitter)
        self.blocked_cooldown = max(0.0, blocked_cooldown)
        self.failure_cooldown = max(0.0, failure_cooldown)
        self._stopped = threading.Event()
        self._lock = threading.Lock()
        self._next_request_at = 0.0

    def acquire(self) -> None:
        while True:
            with self._lock:
                now = time.monotonic()
                wait_seconds = self._next_request_at - now
                if wait_seconds <= 0:
                    self._next_request_at = now + self.interval + random.uniform(0.0, self.jitter)
                    return
            if self._stopped.wait(wait_seconds):
                raise SourceUnavailable("중지 요청을 받음")

    def cool_down(self, seconds: float) -> None:
        """거절당했거나 접속이 안 될 때 모든 스레드를 함께 쉬게 한다."""
        with self._lock:
            self._next_request_at = max(self._next_request_at, time.monotonic() + seconds)

    def stop(self) -> None:
        """차례를 기다리던 스레드를 바로 깨워 끝낸다."""
        self._stopped.set()


@dataclass
class SourceClient:
    """출처 사이트 하나에 보내는 GET 요청."""

    name: str
    gate: RequestGate
    timeout: float = 15
    user_agent: str = BROWSER_USER_AGENT
    proxy: str = ""
    _local: threading.local = field(default_factory=threading.local, repr=False)

    def _session(self) -> requests.Session:
        session = getattr(self._local, "session", None)
        if session is None:
            session = self._local.session = requests.Session()
            session.headers.update({**REQUEST_HEADERS, "User-Agent": self.user_agent})
            if self.proxy:
                session.proxies = {"http": self.proxy, "https": self.proxy}
        return session

    def get(self, url: str) -> requests.Response:
        """응답을 돌려준다. 접속 실패·차단·서버 오류는 SourceUnavailable."""
        self.gate.acquire()
        try:
            response = self._session().get(url, timeout=self.timeout)
        except requests.RequestException as exc:
            # 예외 문구에는 프록시 주소가 들어 있을 수 있어 종류만 남긴다.
            self.gate.cool_down(self.gate.failure_cooldown)
            raise SourceUnavailable(f"{self.name} 접속 실패 ({type(exc).__name__})") from exc
        if response.status_code in BLOCKED_STATUS_CODES:
            self.gate.cool_down(self.gate.blocked_cooldown)
            raise SourceUnavailable(f"{self.name}에서 요청을 거절함 (HTTP {response.status_code})")
        if response.status_code >= 500:
            raise SourceUnavailable(f"{self.name} 서버 오류 (HTTP {response.status_code})")
        return response

    def raise_if_block_page(self, response: requests.Response) -> None:
        """200으로 온 차단 안내 화면. 기대한 내용이 없을 때만 부른다."""
        sample = response.text[:20000].casefold()
        if any(marker in sample for marker in BLOCK_PAGE_MARKERS):
            self.gate.cool_down(self.gate.blocked_cooldown)
            raise SourceUnavailable(f"{self.name}에서 차단 안내 화면을 보냄")
