"""자바스크립트로 그려지는 화면을 실제 브라우저로 열어 HTML을 얻는다.

설치된 Chrome·Edge·Chromium을 쓴다. 없으면 브라우저 없이 받은 HTML만으로 진행한다.
다른 위치에 있으면 .env의 CRAWL_BROWSER_PATH로 알려준다.

화면 하나마다 별도 프로그램(python -m crawling.browser 주소)으로 띄운다. 스크립트가 끝나지 않는
홈페이지는 브라우저 안에서 멈출 방법이 없어, 시간이 지나면 프로그램째 끊는다.
"""

from __future__ import annotations

import html as html_lib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from functools import lru_cache
from pathlib import Path

from common.config import PROJECT_ROOT, env

from .http_gate import BROWSER_USER_AGENT

PAGE_TIMEOUT_MS = 15_000
NETWORK_IDLE_TIMEOUT_MS = 3_000
SETTLE_MS = 750
TOTAL_SECONDS = 40
INSTALLED_PATHS = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
)
COMMANDS = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge")


@lru_cache(maxsize=1)
def browser_path() -> str:
    configured = env("CRAWL_BROWSER_PATH")
    if configured:
        return configured if Path(configured).is_file() else ""
    for path in INSTALLED_PATHS:
        if Path(path).is_file():
            return path
    return next((found for name in COMMANDS if (found := shutil.which(name))), "")


def render(url: str) -> tuple[str, str] | None:
    """(그려진 HTML, 최종 주소). 브라우저가 없거나 화면을 열지 못하면 None."""
    if not browser_path():
        return None
    try:
        finished = subprocess.run(
            [sys.executable, "-m", "crawling.browser", url],
            cwd=PROJECT_ROOT,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=TOTAL_SECONDS,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        result = json.loads(finished.stdout or b"null")
    except (subprocess.TimeoutExpired, ValueError):
        return None
    return (result[0], result[1]) if result else None


def _render_here(url: str) -> tuple[str, str] | None:
    executable = browser_path()
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        return None

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=executable,
                headless=True,
                args=["--disable-gpu", "--disable-dev-shm-usage"],
            )
            try:
                page = browser.new_context(
                    user_agent=BROWSER_USER_AGENT, locale="ko-KR", ignore_https_errors=True
                ).new_page()
                response = page.goto(url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)
                if response is not None and response.status >= 400:
                    return None
                try:
                    page.wait_for_load_state("networkidle", timeout=NETWORK_IDLE_TIMEOUT_MS)
                except Error:
                    page.wait_for_timeout(SETTLE_MS)
                # 화면에 보이는 글을 덧붙인다. HTML만으로는 안 읽히는 글(shadow DOM 등)이 있다.
                visible = page.evaluate("document.body ? document.body.innerText : ''")
                section = f"<section>{html_lib.escape(visible or '')}</section>"
                content = page.content()
                if re.search(r"</body\s*>", content, re.IGNORECASE):
                    content = re.sub(
                        r"</body\s*>", lambda end: section + end.group(0), content, count=1, flags=re.IGNORECASE
                    )
                else:
                    content += section
                return content, page.url
            finally:
                browser.close()
    except Error:
        return None


if __name__ == "__main__":
    # 부른 쪽이 먼저 끊겨도 브라우저와 함께 스스로 끝난다
    limit = threading.Timer(TOTAL_SECONDS + 5, os._exit, args=(1,))
    limit.daemon = True
    limit.start()
    sys.stdout.buffer.write(json.dumps(_render_here(sys.argv[1])).encode())
