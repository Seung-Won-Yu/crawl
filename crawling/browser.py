"""자바스크립트로 그려지는 화면을 실제 브라우저로 열어 HTML을 얻는다.

설치된 Chrome·Edge·Chromium을 쓴다. 없으면 브라우저 없이 받은 HTML만으로 진행한다.
다른 위치에 있으면 .env의 CRAWL_BROWSER_PATH로 알려준다.
"""

from __future__ import annotations

import html as html_lib
import re
import shutil
from functools import lru_cache
from pathlib import Path

from common.config import env

from .http_gate import BROWSER_USER_AGENT

PAGE_TIMEOUT_MS = 15_000
NETWORK_IDLE_TIMEOUT_MS = 3_000
SETTLE_MS = 750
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
    executable = browser_path()
    if not executable:
        return None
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
