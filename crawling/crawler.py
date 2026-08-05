"""1李?URL ?꾨낫 ?좊퀎湲?

?뚯궗 ?덊럹?댁???泥?HTML(由щ떎?대젆???꾨젅?꾩뀑 ?쒕뵫 ?ы븿)?먯꽌 留곹겕瑜?諛쒓껄?섍퀬,
?섏쐞 ?섏씠吏瑜?諛붾줈 諛⑸Ц?섏? ?딆? 梨?URL/留곹겕 ?띿뒪???대?吏 alt/title/二쇰? 援ъ“留뚯쑝濡?
?뚯궗?뚭컻, ?곕씫泥? ?꾩튂 ?꾨낫 URL??怨좊Ⅸ??

2李??щ·??異붿텧湲곕뒗 ??manifest??candidate_urls留??ㅼ젣濡?諛⑸Ц?섎㈃ ?쒕떎.
"""
from __future__ import annotations

import json
import html as html_lib
import os
import re
import time
import unicodedata
import urllib.parse
import urllib.robotparser
from dataclasses import dataclass, field
from typing import Any

import requests
import urllib3
from bs4 import BeautifulSoup
from bs4.element import Tag

USER_AGENT = "Mozilla/5.0 (compatible; AXCrawler/1.0; research use)"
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
FALLBACK_REQUEST_HEADERS = {"User-Agent": USER_AGENT}
REQUEST_TIMEOUT = 10
DYNAMIC_BROWSER_TIMEOUT_MS = 15_000
DYNAMIC_BROWSER_SETTLE_MS = 750
DYNAMIC_BROWSER_EXECUTABLES = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
)
MAX_CONTACT_DEPTH1_PAGES = 8
LANDING_EMAIL_RE = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.IGNORECASE)
PLACEHOLDER_LANDING_EMAIL_RE = re.compile(
    r"^(?:test|example|sample|admin)@|@(?:example|test|sample)\.",
    re.IGNORECASE,
)
INVALID_EMAIL_TLDS = {
    "css", "eot", "gif", "ico", "jpeg", "jpg", "js", "map", "png",
    "svg", "ttf", "webp", "woff", "woff2",
}
DYNAMIC_CONTACT_MIN_SCRIPT_COUNT = 3
FORCED_CONTACT_RENDER_MIN_SCRIPT_COUNT = 8

CONTACT_DEPTH1_KEYWORDS = (
    "contact us", "contact", "inquiry", "support", "customer service",
    "customer", "help", "location", "q&a", "qna",
    "about us", "company profile", "company overview", "corporate profile",
    "문의하기", "고객문의", "상담문의", "견적문의", "영업문의", "제휴문의",
    "연락처", "고객센터", "문의", "상담", "오시는 길", "오시는길",
    "회사소개", "기업소개", "회사 안내", "기업 안내", "회사개요", "기업개요",
)

CONTACT_DEPTH1_HIGH_PRIORITY_KEYWORDS = (
    "contact us", "contact", "location", "about us", "company profile",
    "문의하기", "고객문의", "상담문의", "견적문의", "연락처", "고객센터",
    "오시는 길", "오시는길", "회사소개", "기업소개",
)

MAX_CANDIDATES_PER_CATEGORY = 5
MAX_URL_MAP_PER_CATEGORY = 15
MAX_SCRIPT_FILES = 5
MAX_API_MENU_SCRIPT_FILES = 25
MAX_API_MENU_ENDPOINTS = 6
MAX_XE_MID_PROBES = 12
MAX_LOCALE_LANDING_PROBES = 4
MAX_COMMON_PATH_PROBES = 12

TARGET_CATEGORIES = ("company_intro", "contact", "location")
URL_MAP_CATEGORIES = (
    "product", "business", "certification", "facility", "customer_support",
    "recruit", "news", "ir", "pdf",
)
EXTRA_CATEGORIES = list(URL_MAP_CATEGORIES) + ["other"]
CATEGORY_KEYWORDS = {
    "company_intro": [
        "회사소개", "기업소개", "회사개요", "기업정보", "개요", "소개", "인사말",
        "대표인사말", "ceo인사말", "비전", "연혁", "조직도", "스토리", "브랜드",
        "ceo", "about", "about us", "overview", "company", "intro", "history",
        "vision", "greeting", "greet", "organization", "story", "our story",
    ],
    "contact": [
        "문의", "문의하기", "문의처", "연락처", "고객센터", "상담", "견적문의",
        "영업문의", "제휴문의", "제안", "상담문의", "오시는길",
        "contact", "contact us", "inquiry", "customer", "support", "q&a", "a/s", "as",
    ],
    "location": [
        "오시는길", "오시는 길", "찾아오시는길", "찾아오시는 길", "위치", "주소",
        "본사", "사업장", "사업장소개", "공장", "지도", "약도",
        "location", "map", "directions", "address", "branch",
    ],
    "product": [
        "제품", "제품소개", "상품", "품목", "소재", "원재료", "카탈로그", "이카탈로그",
        "e-catalog", "ecatalog", "product", "products", "catalog", "catalogue",
        "item", "goods", "parts", "component", "components", "machine", "software",
        "cnc", "3d-printer", "elbow", "reducer", "flange", "tee", "valve", "wire",
    ],
    "business": [
        "사업분야", "사업소개", "사업영역", "사업안내", "사업부문", "서비스",
        "솔루션", "포트폴리오", "프로젝트", "실적", "시공", "적용사례", "고객사",
        "business", "service", "services", "solution", "solutions", "application",
        "applications", "saleinfo", "partners", "partner", "portfolio", "case",
        "project", "reference",
    ],
    "certification": [
        "인증", "인증서", "특허", "수상", "허가", "표창", "품질", "quality",
        "certification", "certificate", "cert", "patent", "award", "awards",
        "standard", "esg",
    ],
    "facility": [
        "설비", "장비", "시설", "공장", "생산", "연구개발", "기술", "기술소개",
        "r&d", "rnd", "facility", "facilities", "equipment", "production",
        "factory", "research", "technology", "tech",
    ],
    "customer_support": [
        "고객지원", "고객센터", "자료실", "다운로드", "문의", "공지", "faq",
        "q&a", "qna", "support", "customer", "download", "downloads", "inquiry",
    ],
    "recruit": ["채용", "인재채용", "인재", "recruit", "career", "careers", "job"],
    "news": [
        "뉴스", "소식", "공지", "공지사항", "보도", "홍보", "이벤트", "갤러리",
        "자료", "자료실", "홍보센터", "동영상", "미디어", "news", "notice",
        "press", "pr", "event", "events", "media", "gallery", "youtube",
        "resource", "resources", "prcenter",
    ],
    "ir": ["ir", "투자", "공시", "재무", "주주", "investor", "disclosure", "finance"],
}
CATEGORY_PRIORITY = [
    "location", "contact", "company_intro", "product", "business", "recruit", "news", "ir",
]

TARGET_BASE_SCORES = {
    "company_intro": 100,
    "contact": 100,
    "location": 100,
}

URL_MAP_BASE_SCORE = 50

PDF_EXTENSION_RE = re.compile(r"\.(pdf|hwp|hwpx|xlsx?|docx?|pptx?|zip)(\?|$)", re.IGNORECASE)

EXCLUDE_URL_KEYWORDS = [
    "login", "logout", "admin", "member", "mypage", "cart", "order", "payment",
    "search", "privacy", "terms", "provision", "javascript:", "/api/", "/ajax/",
    "/json/", "/graphql", "wishlist", "mileage", "deposits", "coupon", "basket",
    "checkout", "password", "delete", "sms_restock", "email_restock", "stocklayer",
    "recent", "wish", "compare", "/myshop/", "/ind-script/", "%7b", "{",
    "register.php", "/js/poll/", "user-reset", "my-favorites", "bannerhit.php",
    "/bannerhit", "adclick", "click.php",
]

LANDING_TEXT_PLACEHOLDER_PHRASES = [
    "domain is not connected",
    "under construction",
    "coming soon",
    "service unavailable",
    "parking",
    "may be for sale",
    "is for sale",
    "buy this domain",
    "도메인이 연결되지 않았습니다",
    "쇼핑몰이 잠시 쉬고 있어요",
    "도메인 연결",
    "도메인이 성공적으로 등록되었습니다",
    "홈페이지도 만들어보세요",
    "서비스를 종료하였습니다",
    "서비스 종료",
    "서비스중지",
    "서버장애안내",
    "서비스 장애 안내",
    "홈페이지 접근이 불가",
    "it works! apache httpd",
    "apache2 debian default page",
    "welcome to nginx",
]

PLACEHOLDER_LANDING_URL_HINTS = (
    "homepage.mailplug.net/parking",
    "forsale.godaddy.com/forsale",
    "afternic.com/forsale",
    "above.com/marketplace",
    "expire.mireene.com",
    "/expired/",
    "servicestop",
)

PLACEHOLDER_HOMEPAGE_VALUES = {
    "-", "--", "―", "‐", "‑", "－", "/", ".", "..", "`", "x", "www.",
    "없슴", "없음", "해당사항없음", "해당없음", "none", "na", "n/a", "폐업", "",
}

DYNAMIC_SIGNATURES = [
    "__next_data__", 'id="root"', 'id="app"', "ng-version",
    "data-reactroot", "window.__nuxt__",
]

LOCALE_LANDING_PATHS = ("/kr/", "/ko/", "/kor/", "/main/")

COMMON_CORE_PATH_PROBES = (
    ("/pages/about", "회사소개 about"),
    ("/pages/company", "회사소개 company"),
    ("/pages/contact", "오시는길 contact"),
    ("/pages/location", "오시는길 location"),
    ("/about", "회사소개 about"),
    ("/about-us", "회사소개 about us"),
    ("/company", "회사소개 company"),
    ("/company/about", "회사소개 about"),
    ("/intro", "회사소개 intro"),
    ("/contact", "문의 contact"),
    ("/location", "오시는길 location"),
    ("/map", "오시는길 map"),
)

MIN_MEANINGFUL_TEXT_LENGTH = 60
MAX_REDIRECT_HOPS = 3
META_REFRESH_RE = re.compile(r'http-equiv=["\']refresh["\'][^>]*content=["\'][^;]*;\s*url=["\']?([^"\'>]+)', re.IGNORECASE)
JS_REDIRECT_RE = re.compile(
    r'(?:location\.replace|location\.href\s*=|window\.location(?:\.href)?\s*=)\s*\(?\s*["\']([^"\'#]+)["\']',
    re.IGNORECASE,
)
MOBILE_HOST_RE = re.compile(r"^(m|mobile|wap)\.", re.IGNORECASE)
FOOTER_HINT_RE = re.compile(r"(^|[-_])(footer|foot|ft)([-_0-9]|$)", re.IGNORECASE)
SCRIPT_URL_RE = re.compile(
    r"""["']((?:https?://|/|\.{1,2}/)?[a-z0-9_./-]+\.(?:html?|php|asp|aspx|jsp|do)(?:\?[^"']*)?)["']""",
    re.IGNORECASE,
)
SCRIPT_ROUTE_RE = re.compile(
    r"""["'](/(?!/)[a-z0-9][a-z0-9_./-]{1,80}(?:#[a-z0-9_-]+)?)["']""",
    re.IGNORECASE,
)
LOCALE_ROOT_ROUTE_RE = re.compile(r"^/(ko|kr|en|eng|ja|jp|zh|cn)$", re.IGNORECASE)
LOCALE_PREFIX_RE = re.compile(r"^/(ko|kr|en|eng|ja|jp|zh|cn)(/|$)", re.IGNORECASE)
API_URL_LITERAL_RE = re.compile(r"""["'](https?://[^"']+)["']""", re.IGNORECASE)
MAIN_MENU_ROUTE_RE = re.compile(r"""["'](/v1/main/menu)["']""", re.IGNORECASE)
JSONLD_INTERESTING_KEYS = {
    "@type", "name", "legalName", "alternateName", "description", "url",
    "email", "telephone", "faxNumber", "address", "streetAddress",
    "addressLocality", "addressRegion", "postalCode", "addressCountry",
    "contactPoint", "contactType",
}
JSONLD_SKIP_KEYS = {"@context", "@id", "logo", "image", "sameAs", "brand"}
MAX_STRUCTURED_DATA_SECTIONS = 10
MAX_STRUCTURED_DATA_TEXT_LENGTH = 4000
CATEGORY_TYPE_PATHS = {
    1: "html",
    3: "custom",
    4: "board",
    5: "gallery",
    6: "faq",
    7: "inquiry",
}
MENU_API_LANGS = ("KR", "kr", "ko")
MENU_API_TYPES = ("menu", "product")

NAV_CONTAINER_HINTS = ["gnb", "lnb", "menu", "nav", "quick", "sitemap", "header", "footer"]
MAIN_CONTENT_FRAME_HINTS = ["main", "body", "content", "index", "home"]
XE_MID_PROBE_VALUES = (
    "mainpage", "mainpage_en", "story", "story_en",
    "company", "company_en", "about", "about_en",
    "intro", "intro_en", "contact", "contact_en",
)


@dataclass
class UrlCandidate:
    url: str
    category: str
    score: int
    reason: list[str] = field(default_factory=list)
    link_text: str = ""
    source_url: str = ""
    source_type: str = "main_page"
    parent_area: str = "unknown"

    def to_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "score": self.score,
            "reason": self.reason,
            "link_text": self.link_text,
            "source_url": self.source_url,
            "source_type": self.source_type,
            "parent_area": self.parent_area,
        }


@dataclass
class CrawlResult:
    status: str  # "1李? | "2李? | "3李?
    homepage: str | None
    reason: str
    landing_url: str | None = None
    candidate_urls: dict[str, list[UrlCandidate]] = field(
        default_factory=lambda: {category: [] for category in TARGET_CATEGORIES}
    )
    extra_urls: dict[str, list[str]] = field(default_factory=lambda: {category: [] for category in EXTRA_CATEGORIES})
    footer_sections: list[dict[str, Any]] = field(default_factory=list)
    landing_text_sections: list[dict[str, Any]] = field(default_factory=list)
    structured_data_sections: list[dict[str, Any]] = field(default_factory=list)
    sns_links: list[dict[str, str]] = field(default_factory=list)
    discovered_url_count: int = 0
    fetched_pages: int = 0
    is_dynamic: bool = False
    warnings: list[str] = field(default_factory=list)


def normalize_homepage(raw: str | None) -> str | None:
    """CSV??吏?遺꾪븳 ?덊럹?댁? 媛믪쓣 ?뺣━?쒕떎. ?좏슚?섏? ?딆쑝硫?None."""
    if raw is None:
        return None
    value = unicodedata.normalize("NFKC", raw.strip())
    if not value or value.lower() in PLACEHOLDER_HOMEPAGE_VALUES:
        return None
    if re.search(r"\s", value):
        return None
    if "," in value:
        if value.count(",") != 1 or re.search(r"[^\x00-\x7f]", value):
            return None
        value = value.replace(",", ".")
    value = re.sub(r"^(https?://)?www\.www\.", r"\1www.", value, flags=re.IGNORECASE)

    candidate = value if re.match(r"^https?://", value, re.IGNORECASE) else "https://" + value.lstrip("/")
    parsed = urllib.parse.urlparse(candidate)
    if parsed.scheme.lower() not in {"http", "https"} or parsed.username or parsed.password:
        return None

    unicode_host = (parsed.hostname or "").rstrip(".")
    try:
        host = unicode_host.encode("idna").decode("ascii").lower()
        port = parsed.port
    except (UnicodeError, ValueError):
        return None
    if not host or "." not in host:
        return None
    if not re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+", host):
        return None

    netloc = host if port is None else f"{host}:{port}"
    return urllib.parse.urlunparse(
        (parsed.scheme.lower(), netloc, parsed.path, parsed.params, parsed.query, parsed.fragment)
    )


def domain_of(url: str) -> str:
    return urllib.parse.urlparse(url).netloc.lower().removeprefix("www.")


def canonical_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url.strip())
    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    if scheme == "http" and netloc.endswith(":80"):
        netloc = netloc[:-3]
    if scheme == "https" and netloc.endswith(":443"):
        netloc = netloc[:-4]
    path = parsed.path or "/"
    return urllib.parse.urlunparse((scheme, netloc, path, parsed.params, parsed.query, ""))


def same_site(url_a: str, url_b: str) -> bool:
    return bool(url_a and url_b) and domain_of(url_a) == domain_of(url_b)


def should_skip_url(url: str) -> bool:
    lowered = urllib.parse.unquote(url).lower()
    if lowered.startswith(("mailto:", "tel:", "sms:", "fax:", "data:", "javascript:")):
        return True
    return any(keyword in lowered for keyword in EXCLUDE_URL_KEYWORDS)


def load_robots(homepage: str, session: requests.Session) -> urllib.robotparser.RobotFileParser | None:
    return None


def session_get(
    session: requests.Session,
    url: str,
    *,
    verify: bool = True,
    deadline: float | None = None,
) -> requests.Response:
    def request_timeout() -> float:
        if deadline is None:
            return REQUEST_TIMEOUT
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise requests.Timeout("landing_timeout")
        return max(0.1, min(float(REQUEST_TIMEOUT), remaining))

    try:
        return session.get(
            url,
            timeout=request_timeout(),
            headers=REQUEST_HEADERS,
            allow_redirects=True,
            verify=verify,
        )
    except requests.RequestException:
        return session.get(
            url,
            timeout=request_timeout(),
            headers=FALLBACK_REQUEST_HEADERS,
            allow_redirects=True,
            verify=verify,
        )


def fetch_without_tls_verification(
    session: requests.Session,
    url: str,
    *,
    deadline: float | None = None,
) -> requests.Response | None:
    try:
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        return session_get(session, url, verify=False, deadline=deadline)
    except requests.RequestException:
        return None


def alternate_scheme_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme == "https":
        return "http://" + url[len("https://"):]
    if parsed.scheme == "http":
        return "https://" + url[len("http://"):]
    return url


def landing_fetch_variants(homepage: str) -> list[str]:
    parsed = urllib.parse.urlparse(homepage)
    if not parsed.scheme or not parsed.netloc:
        return [homepage]

    hosts = [parsed.netloc]
    if parsed.netloc.lower().startswith("www."):
        hosts.append(parsed.netloc[4:])
    else:
        hosts.append(f"www.{parsed.netloc}")

    schemes = [parsed.scheme, "https" if parsed.scheme == "http" else "http"]
    variants: list[str] = []
    for scheme in schemes:
        for host in hosts:
            candidate = urllib.parse.urlunparse((scheme, host, parsed.path or "/", parsed.params, parsed.query, ""))
            if candidate not in variants:
                variants.append(candidate)
    return variants


def fetch(
    session: requests.Session,
    url: str,
    *,
    deadline: float | None = None,
) -> tuple[requests.Response | None, str, list[str]]:
    """http/https ?ㅽ궡 ?ㅽ뙣 ???쒕줈 fallback ?쒕룄."""
    try:
        return session_get(session, url, deadline=deadline), "", []
    except requests.RequestException as exc:
        warnings: list[str] = []
        fallback_url = alternate_scheme_url(url)
        if fallback_url != url:
            try:
                return session_get(session, fallback_url, deadline=deadline), "", [f"scheme_fallback:{url}->{fallback_url}"]
            except requests.RequestException as exc2:
                if isinstance(exc, requests.exceptions.SSLError) or isinstance(exc2, requests.exceptions.SSLError):
                    insecure_resp = fetch_without_tls_verification(session, url, deadline=deadline)
                    if insecure_resp is not None:
                        warnings.append("tls_verify_disabled")
                        return insecure_resp, "", warnings
                return None, f"{type(exc2).__name__}: {exc2}", warnings

        if isinstance(exc, requests.exceptions.SSLError):
            insecure_resp = fetch_without_tls_verification(session, url, deadline=deadline)
            if insecure_resp is not None:
                warnings.append("tls_verify_disabled")
                return insecure_resp, "", warnings

        return None, f"{type(exc).__name__}: {exc}", warnings


def decode_response_text(resp: requests.Response) -> str:
    content_type = resp.headers.get("Content-Type", "")
    if "charset=" not in content_type.lower():
        resp.encoding = resp.apparent_encoding
    return resp.text


def is_dynamic_page(html: str, soup: BeautifulSoup) -> bool:
    lowered = html.lower()
    body_text_len = len(soup.get_text(strip=True))
    if any(sig in lowered for sig in DYNAMIC_SIGNATURES) and body_text_len < 200:
        return True
    script_count = len(soup.find_all("script"))
    return script_count > 15 and body_text_len < 300


def needs_dynamic_browser(html: str, soup: BeautifulSoup) -> bool:
    if is_dynamic_page(html, soup):
        return True

    lowered = html.lower()
    body_text_len = len(soup.get_text(" ", strip=True))
    link_count = len(soup.find_all("a", href=True))
    has_framework_signature = any(signature in lowered for signature in DYNAMIC_SIGNATURES)
    has_app_root = soup.find(id=re.compile(r"^(root|app|__next)$", re.IGNORECASE)) is not None
    script_count = len(soup.find_all("script"))

    if body_text_len < 100 and link_count == 0 and script_count >= DYNAMIC_CONTACT_MIN_SCRIPT_COUNT:
        return True

    if has_framework_signature and (body_text_len < 800 or link_count < 3):
        return True
    return bool(has_app_root and script_count >= 5 and link_count < 3)


def dynamic_browser_executable() -> str | None:
    return next((path for path in DYNAMIC_BROWSER_EXECUTABLES if os.path.isfile(path)), None)


def render_dynamic_page(url: str) -> tuple[str, str, str]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return "", url, "playwright_not_installed"

    executable_path = dynamic_browser_executable()
    if not executable_path:
        return "", url, "browser_executable_not_found"

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=executable_path,
                headless=True,
                args=["--disable-gpu", "--disable-dev-shm-usage", "--no-sandbox"],
            )
            context = browser.new_context(
                user_agent=BROWSER_USER_AGENT,
                locale="ko-KR",
                ignore_https_errors=True,
            )
            page = context.new_page()
            try:
                navigation = page.goto(url, wait_until="domcontentloaded", timeout=DYNAMIC_BROWSER_TIMEOUT_MS)
                if navigation is not None and navigation.status >= 400:
                    return "", page.url, f"http_{navigation.status}"
                try:
                    page.wait_for_load_state("networkidle", timeout=3_000)
                except Exception:
                    page.wait_for_timeout(DYNAMIC_BROWSER_SETTLE_MS)
                rendered_html = page.content()
                try:
                    rendered_text = page.evaluate("document.body ? document.body.innerText : ''")
                except Exception:
                    rendered_text = ""
                if rendered_text:
                    text_section = (
                        '<section data-crawler-rendered-text="true">'
                        f"{html_lib.escape(rendered_text)}"
                        "</section>"
                    )
                    if re.search(r"</body\s*>", rendered_html, flags=re.IGNORECASE):
                        rendered_html = re.sub(
                            r"</body\s*>",
                            lambda _match: f"{text_section}</body>",
                            rendered_html,
                            count=1,
                            flags=re.IGNORECASE,
                        )
                    else:
                        rendered_html += text_section
                return rendered_html, page.url, ""
            finally:
                context.close()
                browser.close()
    except Exception as exc:
        message = " ".join(str(exc).split())[:300]
        return "", url, f"{type(exc).__name__}:{message}"


def maybe_render_dynamic_html(
    html: str,
    source_url: str,
    warnings: list[str],
    *,
    force: bool = False,
) -> tuple[str, str, BeautifulSoup, bool, int]:
    soup = BeautifulSoup(html, "lxml")
    detected = needs_dynamic_browser(html, soup)
    if not detected and not force:
        return html, source_url, soup, False, 0

    rendered_html, rendered_url, error = render_dynamic_page(source_url)
    if error or not rendered_html:
        warnings.append(f"dynamic_browser_fallback_failed:{source_url}:{error or 'empty_rendered_html'}")
        return html, source_url, soup, True, 0

    warning_type = "dynamic_contact_rendered" if force and not detected else "dynamic_browser_rendered"
    warnings.append(f"{warning_type}:{source_url}->{rendered_url}")
    return (
        rendered_html,
        rendered_url,
        BeautifulSoup(rendered_html, "lxml"),
        True,
        1,
    )


def detect_redirect_targets(html: str, base_url: str) -> list[str]:
    """meta refresh / JS location / frame src ?꾨낫瑜??쒖꽌?濡?諛섑솚?쒕떎."""
    targets: list[str] = []
    meta_match = META_REFRESH_RE.search(html)
    if meta_match:
        targets.append(urllib.parse.urljoin(base_url, meta_match.group(1).strip()))

    js_targets = [m.group(1).strip() for m in JS_REDIRECT_RE.finditer(html)]
    js_targets = [t for t in js_targets if t and t != "#"]
    if js_targets:
        def is_mobile_target(value: str) -> bool:
            host = urllib.parse.urlparse(urllib.parse.urljoin(base_url, value)).netloc
            return bool(MOBILE_HOST_RE.match(host))

        non_mobile = [t for t in js_targets if not is_mobile_target(t)]
        chosen = non_mobile[-1] if non_mobile else js_targets[-1]
        targets.append(urllib.parse.urljoin(base_url, chosen))

    try:
        soup = BeautifulSoup(html, "lxml")
        frame_srcs = []
        for tag in soup.find_all(["frame", "iframe"]):
            src = (tag.get("src") or "").strip()
            if not src:
                continue
            frame_srcs.append(urllib.parse.urljoin(base_url, src))
        if frame_srcs:
            def frame_rank(value: str) -> tuple[int, int]:
                low = value.lower()
                is_blank = "blank" in low or low.endswith("#")
                has_main_hint = any(hint in low for hint in MAIN_CONTENT_FRAME_HINTS)
                return (0 if not is_blank else 1, 0 if has_main_hint else 1)

            for frame_url in sorted(frame_srcs, key=frame_rank):
                targets.append(frame_url)

        language_targets = detect_language_gateway_targets(soup, base_url)
        targets.extend(language_targets)
    except Exception:
        pass

    seen: set[str] = set()
    result: list[str] = []
    for target in targets:
        key = canonical_url(target)
        if key and key not in seen:
            seen.add(key)
            result.append(target)
    return result


def detect_language_gateway_targets(soup: BeautifulSoup, base_url: str) -> list[str]:
    links: list[tuple[int, str]] = []
    body_text = soup.get_text(" ", strip=True).lower()
    language_links = soup.find_all("a", href=True)
    if len(body_text) > 300 or len(language_links) > 6:
        return []
    if not any(token in body_text for token in ("한글", "한국어", "kor", "korean", "영문", "english", "eng")):
        return []

    for tag in language_links:
        link_text = tag.get_text(" ", strip=True).lower()
        href = (tag.get("href") or "").strip()
        if not href:
            continue
        url = urllib.parse.urljoin(base_url, href)
        if canonical_url(url) == canonical_url(base_url) or not same_site(url, base_url):
            continue

        path = urllib.parse.urlparse(url).path.lower()
        is_korean = any(token in link_text for token in ("한글", "한국어", "kor", "korean"))
        is_english = any(token in link_text for token in ("영문", "english", "eng"))
        if not (is_korean or is_english):
            continue

        score = 0 if is_korean else 1
        if path in ("/", "/index.php", "/index.html", "/index.htm"):
            score += 3
        links.append((score, url))

    links.sort(key=lambda item: item[0])
    return [url for _, url in links]


def should_follow_landing_redirect(html: str, soup: BeautifulSoup) -> bool:
    text = soup.get_text(" ", strip=True)
    lowered = text.lower()
    if len(text) < MIN_MEANINGFUL_TEXT_LENGTH:
        return True
    if soup.find("frameset"):
        return True
    if soup.find(["frame", "iframe"]) and "this page uses frames" in lowered:
        return True
    return False


def resolve_landing_page(
    session: requests.Session,
    homepage: str,
    warnings: list[str],
    timeout_seconds: float | None = None,
) -> tuple[requests.Response | None, str, int]:
    """?덊럹?댁? 1?μ쓣 媛?몄삤怨? 鍮??쒕뵫/?꾨젅?꾩뀑?대㈃ ?ㅼ젣 泥??붾㈃源뚯?留??곕씪媛꾨떎."""
    resp: requests.Response | None = None
    error = ""
    fetched_count = 0
    attempted: list[str] = []
    deadline = (
        time.monotonic() + max(0.1, float(timeout_seconds))
        if timeout_seconds is not None
        else None
    )
    for candidate_homepage in landing_fetch_variants(homepage):
        if deadline is not None and time.monotonic() >= deadline:
            warnings.append(f"landing_timeout:{timeout_seconds:g}s")
            return resp, "landing_timeout", fetched_count
        attempted.append(candidate_homepage)
        resp, error, fetch_warnings = fetch(session, candidate_homepage, deadline=deadline)
        warnings.extend(fetch_warnings)
        fetched_count += 1 if resp is not None else 0
        if deadline is not None and time.monotonic() >= deadline:
            warnings.append(f"landing_timeout:{timeout_seconds:g}s")
            return resp, "landing_timeout", fetched_count
        if not error and resp is not None and resp.status_code < 400:
            candidate_html = decode_response_text(resp)
            candidate_soup = BeautifulSoup(candidate_html, "lxml")
            candidate_reason = (
                detect_placeholder_landing(candidate_html, candidate_soup, resp.url)
                or detect_unusable_landing(candidate_html, candidate_soup)
            )
            has_redirect_target = bool(detect_redirect_targets(candidate_html, resp.url))
            if candidate_reason and not has_redirect_target:
                warnings.append(
                    f"landing_fetch_variant_rejected:{candidate_homepage}:{candidate_reason}"
                )
                continue
            if candidate_homepage != homepage:
                warnings.append(f"landing_fetch_variant_used:{homepage}->{candidate_homepage}")
            break
        warnings.append(f"landing_fetch_failed:{candidate_homepage}:{error or (f'http_{resp.status_code}' if resp is not None else 'fetch_failed')}")

    if error or resp is None or resp.status_code >= 400:
        if len(attempted) > 1:
            warnings.append("landing_fetch_variants_exhausted")
        return resp, error or (f"http_{resp.status_code}" if resp is not None else "fetch_failed"), fetched_count

    html = decode_response_text(resp)
    soup = BeautifulSoup(html, "lxml")
    hops = 0
    while (
        should_follow_landing_redirect(html, soup)
        or detect_language_gateway_targets(soup, resp.url)
    ) and hops < MAX_REDIRECT_HOPS:
        targets = detect_redirect_targets(html, resp.url)
        target = next((t for t in targets if canonical_url(t) != canonical_url(resp.url)), None)
        if not target:
            break
        next_resp, next_error, next_warnings = fetch(session, target, deadline=deadline)
        warnings.extend(next_warnings)
        fetched_count += 1 if next_resp is not None else 0
        if deadline is not None and time.monotonic() >= deadline:
            warnings.append(f"landing_timeout:{timeout_seconds:g}s")
            return next_resp, "landing_timeout", fetched_count
        if next_resp is None or next_error or next_resp.status_code >= 400:
            if soup.find("frameset"):
                return next_resp, next_error or (f"http_{next_resp.status_code}" if next_resp is not None else "fetch_failed"), fetched_count
            break
        if not same_site(resp.url, next_resp.url):
            warnings.append(f"external_landing_followed: {resp.url} -> {next_resp.url}")
        else:
            warnings.append(f"landing_followed: {resp.url} -> {next_resp.url}")
        resp = next_resp
        html = decode_response_text(resp)
        soup = BeautifulSoup(html, "lxml")
        hops += 1

    return resp, "", fetched_count


def sparse_landing_score(soup: BeautifulSoup) -> int:
    text_len = len(soup.get_text(" ", strip=True))
    link_count = len(soup.find_all("a", href=True))
    return text_len + (link_count * 20)


def maybe_probe_locale_landing(
    session: requests.Session,
    resp: requests.Response,
    robots: urllib.robotparser.RobotFileParser | None,
    warnings: list[str],
) -> tuple[requests.Response, int]:
    html = decode_response_text(resp)
    soup = BeautifulSoup(html, "lxml")
    current_score = sparse_landing_score(soup)
    if current_score >= 120:
        return resp, 0

    parsed = urllib.parse.urlparse(resp.url)
    base_url = f"{parsed.scheme}://{parsed.netloc}"
    best_resp = resp
    best_score = current_score
    fetched_count = 0

    for path in LOCALE_LANDING_PATHS[:MAX_LOCALE_LANDING_PROBES]:
        probe_url = urllib.parse.urljoin(base_url, path)
        if canonical_url(probe_url) == canonical_url(resp.url):
            continue
        try:
            probe_resp = session.get(
                probe_url,
                timeout=REQUEST_TIMEOUT,
                headers={"User-Agent": USER_AGENT},
                allow_redirects=True,
            )
        except requests.RequestException:
            continue
        fetched_count += 1
        if probe_resp.status_code >= 400:
            continue
        probe_html = decode_response_text(probe_resp)
        probe_soup = BeautifulSoup(probe_html, "lxml")
        probe_score = sparse_landing_score(probe_soup)
        if probe_score > best_score:
            best_resp = probe_resp
            best_score = probe_score

    if canonical_url(best_resp.url) != canonical_url(resp.url):
        warnings.append(f"locale_landing_probe_followed: {resp.url} -> {best_resp.url}")

    return best_resp, fetched_count


def element_text(tag: Tag) -> str:
    return " ".join(tag.get_text(" ", strip=True).split())


def link_display_text(a: Tag) -> tuple[str, list[str]]:
    """a ?띿뒪?멸? ?놁쑝硫??대?吏 alt/title, a title/aria-label??留곹겕 ?띿뒪???꾨낫濡??대떎."""
    parts: list[str] = []
    reasons: list[str] = []

    visible = element_text(a)
    if visible:
        parts.append(visible)
        reasons.append("link_text")

    for attr in ("title", "aria-label", "alt"):
        value = (a.get(attr) or "").strip()
        if value:
            parts.append(value)
            reasons.append(f"a_{attr}")

    for img in a.find_all("img"):
        for attr in ("alt", "title", "aria-label"):
            value = (img.get(attr) or "").strip()
            if value:
                parts.append(value)
                reasons.append(f"img_{attr}")

    combined = " ".join(dict.fromkeys(p for p in parts if p))
    return combined, reasons


def classify_sns_url(url: str, link_text: str = "") -> str:
    parsed = urllib.parse.urlparse(url)
    host = parsed.netloc.lower().removeprefix("www.")
    text = (link_text or "").lower()

    if host == "instagram.com" or host.endswith(".instagram.com"):
        return "instagram"
    if host == "facebook.com" or host.endswith(".facebook.com") or host == "fb.com" or host.endswith(".fb.com"):
        return "facebook"
    if host == "youtube.com" or host.endswith(".youtube.com") or host == "youtu.be":
        return "youtube"
    if host == "blog.naver.com" or host.endswith(".blog.naver.com") or (host == "naver.me" and "blog" in text):
        return "blog"
    if host == "pf.kakao.com" or host.endswith(".pf.kakao.com"):
        return "kakao"
    if host == "linkedin.com" or host.endswith(".linkedin.com"):
        return "linkedin"
    if host in {"x.com", "twitter.com"} or host.endswith(".twitter.com"):
        return "x"
    return ""


def collect_sns_links(soup: BeautifulSoup, source_url: str) -> list[dict[str, str]]:
    links: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for tag in soup.find_all(["a", "area", "iframe"]):
        href = (tag.get("href") or tag.get("src") or "").strip()
        if not href or href.lower().startswith(("mailto:", "tel:", "javascript:", "sms:", "fax:")):
            continue
        url = urllib.parse.urljoin(source_url, href)
        text, _ = link_display_text(tag)
        platform = classify_sns_url(url, text)
        if not platform:
            continue
        key = (platform, canonical_url(url))
        if key in seen:
            continue
        seen.add(key)
        links.append({
            "platform": platform,
            "url": url,
            "text": text,
            "source_url": source_url,
        })
    return links


def merge_sns_links(*groups: list[dict[str, str]]) -> list[dict[str, str]]:
    merged: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for group in groups:
        for item in group:
            platform = (item.get("platform") or "").strip()
            url = (item.get("url") or "").strip()
            if not platform or not url:
                continue
            key = (platform, canonical_url(url))
            if key in seen:
                continue
            seen.add(key)
            merged.append(item)
    return merged


def detect_parent_area(a: Tag) -> str:
    role_map = {
        "navigation": "nav",
        "banner": "header",
        "contentinfo": "footer",
        "main": "main",
    }
    for parent in a.parents:
        if not isinstance(parent, Tag):
            continue
        name = (parent.name or "").lower()
        if name in ("nav", "header", "footer", "main"):
            return name
        role = (parent.get("role") or "").lower()
        if role in role_map:
            return role_map[role]
        classes = parent.get("class", [])
        node_id = parent.get("id", "") or ""
        haystack = f"{' '.join(classes)} {node_id}".lower()
        for hint, area in (
            ("gnb", "nav"), ("lnb", "nav"), ("menu", "nav"),
            ("header", "header"), ("footer", "footer"),
            ("quick", "nav"),
        ):
            if hint in haystack:
                return area
    return "unknown"


def nav_menu_depth(tag: Tag, max_levels: int = 8) -> int:
    node = tag.parent
    depth = 0
    levels = 0
    while node is not None and levels < max_levels:
        if getattr(node, "name", None) in ("ul", "ol"):
            depth += 1
        node = node.parent
        levels += 1
    return depth


def keyword_matches(value: str, keyword: str) -> bool:
    kw = keyword.lower()
    if not kw:
        return False
    if re.fullmatch(r"[a-z0-9]{1,3}", kw):
        return re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", value) is not None
    if re.search(r"[^a-z0-9가-힣\s]", kw):
        return re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", value) is not None
    if re.fullmatch(r"[가-힣]{1,2}", kw):
        return re.search(rf"(?<![가-힣a-z0-9]){re.escape(kw)}(?![가-힣a-z0-9])", value) is not None
    return kw in value


def classify_url(url: str, link_text: str) -> str:
    if PDF_EXTENSION_RE.search(url):
        return "pdf"

    haystacks = category_haystacks(url, link_text)
    for category in CATEGORY_PRIORITY:
        if matches_category(haystacks, category):
            return category
    return "other"


def category_haystacks(url: str, link_text: str) -> list[tuple[str, str]]:
    parsed = urllib.parse.urlparse(url)
    path = urllib.parse.unquote(parsed.path).lower()
    query = urllib.parse.unquote(parsed.query).lower()
    text = (link_text or "").lower()
    return [("link_text", text), ("url_path", path), ("url_query", query)]


def matches_category(haystacks: list[tuple[str, str]], category: str) -> bool:
    keywords = CATEGORY_KEYWORDS.get(category, [])
    for _, value in haystacks:
        if any(keyword_matches(value, keyword) for keyword in keywords):
            return True
    return False


def is_gateway_homepage_link(url: str, source_url: str, link_text: str) -> bool:
    if canonical_url(url) == canonical_url(source_url):
        return False
    if domain_of(url) != domain_of(source_url):
        return False

    parsed = urllib.parse.urlparse(url)
    path = urllib.parse.unquote(parsed.path or "/").lower()
    query = urllib.parse.unquote(parsed.query or "").lower()
    if any(token in query for token in ("tr_uuid=", "cheq=", "fp=")):
        return False

    text = (link_text or "").strip().lower()
    if not any(token in text for token in ("홈페이지", "website", "web site")):
        return False

    if path in ("/", "/index.php", "/index.html", "/index.htm", "/main/index.asp"):
        return True
    if path.endswith(("/index.php", "/index.html", "/index.htm")):
        return True
    return False


def matched_url_map_categories(url: str, link_text: str) -> list[str]:
    if PDF_EXTENSION_RE.search(url):
        return ["pdf"]

    haystacks = category_haystacks(url, link_text)
    return [
        category
        for category in URL_MAP_CATEGORIES
        if matches_category(haystacks, category)
    ]


def score_url(url: str, category: str, link_text: str, parent_area: str, text_sources: list[str]) -> tuple[int, list[str]]:
    parsed = urllib.parse.urlparse(url)
    path = urllib.parse.unquote(parsed.path).lower()
    query = urllib.parse.unquote(parsed.query).lower()
    text = (link_text or "").lower()
    keywords = CATEGORY_KEYWORDS.get(category, [])
    score = TARGET_BASE_SCORES.get(category, URL_MAP_BASE_SCORE)
    reasons: list[str] = []

    for keyword in keywords:
        if keyword_matches(text, keyword):
            score += 12
            reasons.append(f"link_text matched: {keyword}")
        if keyword_matches(path, keyword):
            score += 8
            reasons.append(f"url_path matched: {keyword}")
        if query and keyword_matches(query, keyword):
            score += 4
            reasons.append(f"url_query matched: {keyword}")

    if parent_area in ("nav", "header"):
        score += 5
        reasons.append(f"parent_area: {parent_area}")
    elif parent_area == "footer":
        if category in ("contact", "location"):
            score += 3
        else:
            score -= 4
        reasons.append("parent_area: footer")

    if any(source.startswith("img_") for source in text_sources):
        score += 4
        reasons.append("image_text_used")

    if nav_menu_depth_score := nav_menu_depth_hint(parent_area, link_text):
        score += nav_menu_depth_score
        reasons.append(f"nav_depth_bonus: {nav_menu_depth_score}")

    low_url = url.lower()
    if category == "location" and any(word in low_url or word in text for word in ("sitemap", "?由ъ젏", "dealer", "agency")):
        score -= 30
        reasons.append("location_noise_penalty")
    if category == "contact" and any(word in text or word in low_url for word in ("입금", "결제", "회원", "약관", "privacy", "terms")):
        score -= 25
        reasons.append("contact_policy_or_task_page_penalty")

    return score, list(dict.fromkeys(reasons))


def nav_menu_depth_hint(parent_area: str, link_text: str) -> int:
    if parent_area not in ("nav", "header"):
        return 0
    text = (link_text or "").strip()
    if not text:
        return 0
    if len(text) <= 20:
        return 2
    return 0


def add_unique_url(bucket: list[str], url: str, limit: int = MAX_URL_MAP_PER_CATEGORY) -> None:
    if len(bucket) >= limit:
        return
    key = canonical_url(url)
    if all(canonical_url(existing) != key for existing in bucket):
        bucket.append(url)


def is_low_value_other_url(url: str, source_url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    source = urllib.parse.urlparse(source_url)
    path = (parsed.path or "/").lower()
    query = (parsed.query or "").lower()

    if canonical_url(url) == canonical_url(source_url):
        return True
    if path in ("/", "/index.php", "/index.html", "/index.htm", "/main/index.asp"):
        return True
    if path.endswith(("/index.php", "/index.html", "/index.htm")) and not query:
        return True
    if any(noise in path for noise in ("/sitemap", "/site-map", "/js/", "/config")):
        return True
    if parsed.netloc == source.netloc and path.count("/") <= 1 and path in ("/kr", "/en", "/eng", "/cn", "/chn", "/jp", "/jpn"):
        return True
    return False


def guessed_link_text_from_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    query = urllib.parse.parse_qs(parsed.query)
    mid = (query.get("mid") or [""])[0]
    if mid:
        return re.sub(r"[-_]+", " ", urllib.parse.unquote(mid)).strip()
    name = parsed.path.rsplit("/", 1)[-1]
    stem = re.sub(r"\.[a-z0-9]+$", "", name, flags=re.IGNORECASE)
    return re.sub(r"[-_]+", " ", urllib.parse.unquote(stem)).strip()


def add_classified_url(
    url: str,
    link_text: str,
    source_url: str,
    source_type: str,
    parent_area: str,
    text_sources: list[str],
    candidates: list[UrlCandidate],
    extra_urls: dict[str, list[str]],
    warnings: list[str],
) -> None:
    category = classify_url(url, link_text)
    map_categories = matched_url_map_categories(url, link_text)
    if any(source.startswith("img_") for source in text_sources):
        warnings.append("image_menu_detected")

    for map_category in map_categories:
        add_unique_url(extra_urls[map_category], url)

    if category == "other" and is_gateway_homepage_link(url, source_url, link_text):
        candidates.append(
            UrlCandidate(
                url=url,
                category="company_intro",
                score=68,
                reason=["gateway_homepage_link", f"text: {link_text}"],
                link_text=link_text,
                source_url=source_url,
                source_type=source_type,
                parent_area=parent_area,
            )
        )
        warnings.append("gateway_homepage_link_detected")
        return

    if category in TARGET_CATEGORIES:
        score, reasons = score_url(url, category, link_text, parent_area, text_sources)
        reasons.extend([f"text_source: {source}" for source in text_sources])
        candidates.append(
            UrlCandidate(
                url=url,
                category=category,
                score=score,
                reason=list(dict.fromkeys(reasons)),
                link_text=link_text,
                source_url=source_url,
                source_type=source_type,
                parent_area=parent_area,
            )
        )
    elif category in URL_MAP_CATEGORIES:
        add_unique_url(extra_urls[category], url)
    else:
        if is_low_value_other_url(url, source_url):
            return
        add_unique_url(extra_urls["other"], url)


def is_footer_tag(tag: Tag) -> bool:
    name = (tag.name or "").lower()
    if name == "footer":
        return True
    role = (tag.get("role") or "").lower()
    if role == "contentinfo":
        return True
    classes = tag.get("class", [])
    node_id = tag.get("id", "") or ""
    tokens = [str(value).lower() for value in classes]
    if node_id:
        tokens.append(node_id.lower())
    return any(FOOTER_HINT_RE.search(token) for token in tokens)


def footer_text(tag: Tag) -> str:
    parts = [element_text(tag)]
    for img in tag.find_all("img"):
        for attr in ("alt", "title", "aria-label"):
            value = (img.get(attr) or "").strip()
            if value:
                parts.append(value)
    return " ".join(dict.fromkeys(part for part in parts if part))


def collect_footer_sections(soup: BeautifulSoup, source_url: str) -> list[dict[str, Any]]:
    sections: list[dict[str, Any]] = []
    seen_nodes: set[int] = set()

    for tag in soup.find_all(is_footer_tag):
        node_id = id(tag)
        if node_id in seen_nodes:
            continue
        if any(isinstance(parent, Tag) and id(parent) in seen_nodes for parent in tag.parents):
            continue
        seen_nodes.add(node_id)

        text = footer_text(tag)
        if text:
            sections.append({
                "source_url": source_url,
                "text": text,
            })

    return sections


def jsonld_nodes(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        nodes = [value]
        graph = value.get("@graph")
        if isinstance(graph, list):
            for item in graph:
                nodes.extend(jsonld_nodes(item))
        return nodes
    if isinstance(value, list):
        nodes: list[dict[str, Any]] = []
        for item in value:
            nodes.extend(jsonld_nodes(item))
        return nodes
    return []


def stringify_jsonld_scalar(value: Any) -> str:
    if isinstance(value, str):
        return " ".join(value.split())
    if isinstance(value, (int, float)):
        return str(value)
    return ""


def jsonld_type_name(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(str(item) for item in value if item)
    if value:
        return str(value)
    return ""


def collect_jsonld_lines(value: Any, prefix: str = "") -> list[str]:
    lines: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            if key in JSONLD_SKIP_KEYS:
                continue
            child_prefix = f"{prefix}.{key}" if prefix else key
            if key not in JSONLD_INTERESTING_KEYS and prefix == "":
                continue
            lines.extend(collect_jsonld_lines(child, child_prefix))
    elif isinstance(value, list):
        scalar_values = [stringify_jsonld_scalar(item) for item in value]
        scalar_values = [item for item in scalar_values if item]
        if scalar_values:
            lines.append(f"{prefix}: {', '.join(dict.fromkeys(scalar_values))}")
        else:
            for item in value:
                lines.extend(collect_jsonld_lines(item, prefix))
    else:
        text = stringify_jsonld_scalar(value)
        if text:
            lines.append(f"{prefix}: {text}")
    return lines


def collect_structured_data_sections(soup: BeautifulSoup, source_url: str) -> list[dict[str, Any]]:
    sections: list[dict[str, Any]] = []
    seen_texts: set[str] = set()

    for script in soup.find_all("script"):
        script_type = (script.get("type") or "").lower()
        if "ld+json" not in script_type:
            continue
        raw = (script.string or script.get_text() or "").strip()
        if not raw:
            continue
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            continue

        for node in jsonld_nodes(parsed):
            lines = list(dict.fromkeys(collect_jsonld_lines(node)))
            text = "\n".join(lines).strip()
            if not text or text in seen_texts:
                continue
            seen_texts.add(text)
            sections.append({
                "source_url": source_url,
                "type": jsonld_type_name(node.get("@type")),
                "name": stringify_jsonld_scalar(node.get("name") or node.get("legalName")),
                "text": text[:MAX_STRUCTURED_DATA_TEXT_LENGTH],
            })
            if len(sections) >= MAX_STRUCTURED_DATA_SECTIONS:
                return sections

    return sections


def collect_link_candidates(html: str, source_url: str, base_domain: str) -> tuple[list[UrlCandidate], dict[str, list[str]], list[str]]:
    soup = BeautifulSoup(html, "lxml")
    candidates: list[UrlCandidate] = []
    extra_urls: dict[str, list[str]] = {category: [] for category in EXTRA_CATEGORIES}
    warnings: list[str] = []
    seen_links: set[str] = set()

    for a in soup.find_all(["a", "area"], href=True):
        href = (a.get("href") or "").strip()
        if not href or should_skip_url(href):
            continue
        absolute = canonical_url(urllib.parse.urljoin(source_url, href))
        if should_skip_url(absolute):
            continue
        if domain_of(absolute) != base_domain:
            continue
        text, text_sources = link_display_text(a)
        key = f"{canonical_url(absolute)}\t{text.lower()}"
        if key in seen_links:
            continue
        seen_links.add(key)

        parent_area = detect_parent_area(a)
        add_classified_url(
            absolute,
            text,
            source_url,
            "main_page",
            parent_area,
            text_sources,
            candidates,
            extra_urls,
            warnings,
        )

    return candidates, extra_urls, list(dict.fromkeys(warnings))


def contact_depth1_score(url: str, link_text: str) -> int:
    parsed = urllib.parse.urlparse(url)
    decoded_url = urllib.parse.unquote(f"{parsed.path} {parsed.query}").lower()
    normalized_url = re.sub(r"[-_./?&=]+", " ", decoded_url)
    normalized_text = re.sub(r"\s+", " ", (link_text or "").lower()).strip()
    haystacks = (normalized_text, normalized_url)

    matched = [
        keyword
        for keyword in CONTACT_DEPTH1_KEYWORDS
        if any(keyword_matches(value, keyword) for value in haystacks)
    ]
    if not matched:
        return 0

    score = 100
    if any(keyword in CONTACT_DEPTH1_HIGH_PRIORITY_KEYWORDS for keyword in matched):
        score += 50
    if any(keyword_matches(normalized_text, keyword) for keyword in matched):
        score += 25
    if any(
        keyword_matches(normalized_text, keyword) or keyword_matches(normalized_url, keyword)
        for keyword in (
            "contact us", "contact", "문의하기", "견적문의",
            "오시는 길", "오시는길", "회사소개", "about us",
        )
    ):
        score += 25
    if any(
        keyword_matches(normalized_text, keyword) or keyword_matches(normalized_url, keyword)
        for keyword in (
            "공지", "공지사항", "notice", "news", "q&a", "qna", "faq",
            "채용", "recruit",
        )
    ):
        score -= 35
    if parsed.query:
        score -= 5
    return score


def collect_contact_depth1_candidates(
    soup: BeautifulSoup,
    landing_url: str,
    base_domain: str,
    limit: int = MAX_CONTACT_DEPTH1_PAGES,
) -> list[str]:
    ranked: dict[str, tuple[int, int, str]] = {}
    landing_key = canonical_url(landing_url)

    for index, tag in enumerate(soup.find_all(["a", "area"], href=True)):
        href = (tag.get("href") or "").strip()
        if not href or should_skip_url(href):
            continue
        absolute = canonical_url(urllib.parse.urljoin(landing_url, href))
        if not absolute or absolute == landing_key or should_skip_url(absolute):
            continue
        parsed = urllib.parse.urlparse(absolute)
        if parsed.scheme not in {"http", "https"} or domain_of(absolute) != base_domain:
            continue

        link_text, _ = link_display_text(tag)
        score = contact_depth1_score(absolute, link_text)
        if score <= 0:
            continue

        current = ranked.get(absolute)
        candidate = (score, -index, absolute)
        if current is None or candidate > current:
            ranked[absolute] = candidate

    return [item[2] for item in sorted(ranked.values(), reverse=True)[:limit]]


def normalize_landing_email(value: str) -> str:
    email = value.strip().lower()
    if not LANDING_EMAIL_RE.fullmatch(email):
        return ""
    if PLACEHOLDER_LANDING_EMAIL_RE.search(email):
        return ""
    if email.rsplit(".", 1)[-1] in INVALID_EMAIL_TLDS:
        return ""
    return email


def contact_href_text(soup: BeautifulSoup) -> str:
    values: list[str] = []
    for tag in soup.find_all(["a", "area", "iframe"]):
        href = (tag.get("href") or tag.get("src") or "").strip()
        lowered = href.lower()
        if lowered.startswith("mailto:"):
            value = normalize_landing_email(href[7:].split("?", 1)[0])
            if value:
                values.append(f"Email: {value}")
        elif lowered.startswith("tel:"):
            value = href[4:].split("?", 1)[0].strip()
            if value:
                values.append(f"Tel: {value}")
        elif lowered.startswith("fax:"):
            value = href[4:].split("?", 1)[0].strip()
            if value:
                values.append(f"Fax: {value}")
    return " ".join(dict.fromkeys(values))


def collect_landing_emails(soup: BeautifulSoup, landing_text: str) -> list[str]:
    emails: list[str] = []

    def add_email(value: str) -> None:
        email = normalize_landing_email(value)
        if not email:
            return
        if email not in emails:
            emails.append(email)

    for match in LANDING_EMAIL_RE.finditer(landing_text or ""):
        add_email(match.group(0))
    for tag in soup.find_all(["a", "area", "iframe"]):
        href = (tag.get("href") or tag.get("src") or "").strip()
        if href.lower().startswith("mailto:"):
            add_email(href[7:].split("?", 1)[0])
    for tag in soup.find_all(True):
        for attr in ("data-email", "data-mail", "data-contact", "onclick"):
            value = str(tag.get(attr) or "")
            for match in LANDING_EMAIL_RE.finditer(value):
                add_email(match.group(0))
        user = str(tag.get("data-user") or "").strip()
        domain = str(tag.get("data-domain") or "").strip()
        if user and domain:
            add_email(f"{user}@{domain}")
    return emails


def should_force_contact_render(soup: BeautifulSoup) -> bool:
    return len(soup.find_all("script")) >= FORCED_CONTACT_RENDER_MIN_SCRIPT_COUNT


def should_collect_contact_depth1(
    landing_emails: list[str],
    landing_sns_links: list[dict[str, str]],
) -> bool:
    return not landing_emails and not landing_sns_links


def collect_contact_depth1_pages(
    session: requests.Session,
    soup: BeautifulSoup,
    landing_url: str,
    base_domain: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, str]], int, list[str]]:
    text_sections: list[dict[str, Any]] = []
    footer_sections: list[dict[str, Any]] = []
    sns_links: list[dict[str, str]] = []
    warnings: list[str] = []
    fetched_count = 0

    for url in collect_contact_depth1_candidates(soup, landing_url, base_domain):
        resp, error, fetch_warnings = fetch(session, url)
        warnings.extend(fetch_warnings)
        if resp is not None:
            fetched_count += 1
        if error or resp is None:
            warnings.append(f"contact_depth1_fetch_failed:{url}:{error or 'fetch_failed'}")
            continue
        if resp.status_code >= 400:
            warnings.append(f"contact_depth1_fetch_failed:{url}:http_{resp.status_code}")
            continue
        if not same_site(landing_url, resp.url):
            warnings.append(f"contact_depth1_external_redirect_skipped:{url}->{resp.url}")
            continue

        content_type = resp.headers.get("Content-Type", "").lower()
        if content_type and "html" not in content_type and "text/" not in content_type:
            warnings.append(f"contact_depth1_non_html_skipped:{url}:{content_type}")
            continue

        page_html = decode_response_text(resp)
        page_html, rendered_url, page_soup, page_is_dynamic, browser_fetch_count = maybe_render_dynamic_html(
            page_html,
            resp.url,
            warnings,
        )
        fetched_count += browser_fetch_count
        force_contact_render = should_force_contact_render(page_soup)
        page_text_preview = " ".join(
            part for part in (landing_body_text(page_soup), contact_href_text(page_soup)) if part
        )
        if (
            not page_is_dynamic
            and not collect_landing_emails(page_soup, page_text_preview)
            and force_contact_render
        ):
            forced_html, forced_url, forced_soup, _, forced_count = maybe_render_dynamic_html(
                page_html,
                rendered_url,
                warnings,
                force=True,
            )
            if forced_count and same_site(landing_url, forced_url):
                page_html, rendered_url, page_soup = forced_html, forced_url, forced_soup
                fetched_count += forced_count
        if not same_site(landing_url, rendered_url):
            warnings.append(f"contact_depth1_external_render_redirect_skipped:{url}->{rendered_url}")
            continue
        source_url = canonical_url(rendered_url)
        sns_links = merge_sns_links(sns_links, collect_sns_links(page_soup, source_url))
        footer_sections.extend(collect_footer_sections(page_soup, source_url))

        href_text = contact_href_text(page_soup)
        pure_text = landing_body_text(page_soup)
        combined_text = " ".join(part for part in (pure_text, href_text) if part).strip()
        page_emails = collect_landing_emails(page_soup, combined_text)
        if page_emails:
            combined_text = " ".join(
                part for part in (combined_text, " ".join(f"Email: {email}" for email in page_emails)) if part
            ).strip()
        if combined_text:
            text_sections.append({"source_url": source_url, "text": combined_text})

    return text_sections, footer_sections, sns_links, fetched_count, list(dict.fromkeys(warnings))


def same_site_script_urls(
    soup: BeautifulSoup,
    source_url: str,
    base_domain: str,
    limit: int = MAX_SCRIPT_FILES,
) -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()
    for script in soup.find_all("script", src=True):
        src = (script.get("src") or "").strip()
        if not src:
            continue
        absolute = canonical_url(urllib.parse.urljoin(source_url, src))
        if domain_of(absolute) != base_domain:
            continue
        if absolute in seen:
            continue
        seen.add(absolute)
        urls.append(absolute)
        if len(urls) >= limit:
            break
    return urls


def extract_script_url_literals(script_text: str, script_url: str, base_domain: str) -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()
    for match in SCRIPT_URL_RE.finditer(script_text):
        raw = match.group(1)
        absolute = canonical_url(urllib.parse.urljoin(script_url, raw))
        if should_skip_url(absolute):
            continue
        if domain_of(absolute) != base_domain:
            continue
        if absolute in seen:
            continue
        seen.add(absolute)
        urls.append(absolute)
    return urls


def extract_script_route_literals(script_text: str, script_url: str, base_domain: str) -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()
    raw_routes = [
        match.group(1)
        for match in SCRIPT_ROUTE_RE.finditer(script_text)
    ]
    locale_roots = [
        route
        for route in raw_routes
        if LOCALE_ROOT_ROUTE_RE.match(route)
    ]
    preferred_locale = next(
        (route for route in ("/ko", "/kr", "/en", "/eng") if route in locale_roots),
        locale_roots[0] if locale_roots else "",
    )

    expanded_routes: list[str] = []
    for raw in raw_routes:
        can_expand_with_locale = (
            preferred_locale
            and not LOCALE_PREFIX_RE.match(raw)
            and raw != "/"
            and raw.count("/") <= 1
        )
        if can_expand_with_locale:
            expanded_routes.append(preferred_locale + raw)
        else:
            expanded_routes.append(raw)

    for raw in expanded_routes:
        if any(raw.lower().startswith(prefix) for prefix in ("/static/", "/assets/", "/images/", "/img/", "/css/", "/js/")):
            continue
        absolute = canonical_url(urllib.parse.urljoin(script_url, raw))
        if should_skip_url(absolute):
            continue
        if domain_of(absolute) != base_domain:
            continue
        guessed_text = guessed_link_text_from_url(absolute)
        if classify_url(absolute, guessed_text) == "other" and not matched_url_map_categories(absolute, guessed_text):
            continue
        if absolute in seen:
            continue
        seen.add(absolute)
        urls.append(absolute)
    return urls


def collect_script_link_candidates(
    session: requests.Session,
    soup: BeautifulSoup,
    source_url: str,
    base_domain: str,
) -> tuple[list[UrlCandidate], dict[str, list[str]], list[str]]:
    candidates: list[UrlCandidate] = []
    extra_urls: dict[str, list[str]] = {category: [] for category in EXTRA_CATEGORIES}
    warnings: list[str] = []
    seen_urls: set[str] = set()
    url_literal_seen = False
    route_literal_seen = False

    for script_url in same_site_script_urls(soup, source_url, base_domain):
        try:
            resp = session.get(script_url, timeout=REQUEST_TIMEOUT, headers={"User-Agent": USER_AGENT})
            if resp.status_code >= 400:
                continue
            script_text = decode_response_text(resp)
        except requests.RequestException:
            continue

        for url in extract_script_url_literals(script_text, script_url, base_domain):
            key = canonical_url(url)
            if key in seen_urls:
                continue
            seen_urls.add(key)
            url_literal_seen = True
            add_classified_url(
                url,
                guessed_link_text_from_url(url),
                script_url,
                "script_url_literal",
                "script",
                ["script_url_literal"],
                candidates,
                extra_urls,
                warnings,
            )

        for url in extract_script_route_literals(script_text, script_url, base_domain):
            key = canonical_url(url)
            if key in seen_urls:
                continue
            seen_urls.add(key)
            route_literal_seen = True
            add_classified_url(
                url,
                guessed_link_text_from_url(url),
                script_url,
                "script_route_literal",
                "script",
                ["script_route_literal"],
                candidates,
                extra_urls,
                warnings,
            )

    if url_literal_seen:
        warnings.append("script_url_literals_detected")
    if route_literal_seen:
        warnings.append("script_route_literals_detected")

    return candidates, extra_urls, list(dict.fromkeys(warnings))


def collect_inline_literal_candidates(
    html: str,
    source_url: str,
    base_domain: str,
) -> tuple[list[UrlCandidate], dict[str, list[str]], list[str]]:
    candidates: list[UrlCandidate] = []
    extra_urls: dict[str, list[str]] = {category: [] for category in EXTRA_CATEGORIES}
    warnings: list[str] = []
    seen_urls: set[str] = set()
    url_literal_seen = False
    route_literal_seen = False

    for url in extract_script_url_literals(html, source_url, base_domain):
        key = canonical_url(url)
        if key in seen_urls:
            continue
        seen_urls.add(key)
        url_literal_seen = True
        add_classified_url(
            url,
            guessed_link_text_from_url(url),
            source_url,
            "inline_url_literal",
            "script",
            ["inline_url_literal"],
            candidates,
            extra_urls,
            warnings,
        )

    for url in extract_script_route_literals(html, source_url, base_domain):
        key = canonical_url(url)
        if key in seen_urls:
            continue
        seen_urls.add(key)
        route_literal_seen = True
        add_classified_url(
            url,
            guessed_link_text_from_url(url),
            source_url,
            "inline_route_literal",
            "script",
            ["inline_route_literal"],
            candidates,
            extra_urls,
            warnings,
        )

    if url_literal_seen:
        warnings.append("inline_url_literals_detected")
    if route_literal_seen:
        warnings.append("inline_route_literals_detected")

    return candidates, extra_urls, list(dict.fromkeys(warnings))


def menu_api_candidates_from_script_text(script_text: str) -> list[str]:
    if "/v1/main/menu" not in script_text:
        return []

    api_bases = [
        match.group(1).rstrip("/")
        for match in API_URL_LITERAL_RE.finditer(script_text)
        if "api." in match.group(1) or "/api" in match.group(1)
    ]
    routes = [match.group(1) for match in MAIN_MENU_ROUTE_RE.finditer(script_text)]
    endpoints: list[str] = []
    for api_base in dict.fromkeys(api_bases):
        for route in dict.fromkeys(routes or ["/v1/main/menu"]):
            endpoints.append(api_base + route)
            if len(endpoints) >= MAX_API_MENU_ENDPOINTS:
                return endpoints
    return endpoints


def iter_menu_nodes(value: Any, parent_names: list[str] | None = None) -> list[tuple[dict[str, Any], list[str]]]:
    parent_names = parent_names or []
    nodes: list[tuple[dict[str, Any], list[str]]] = []
    if isinstance(value, dict):
        current_name = stringify_jsonld_scalar(value.get("c_name"))
        current_path = parent_names + ([current_name] if current_name else [])
        nodes.append((value, parent_names))
        submenu = value.get("submenu")
        if isinstance(submenu, list):
            for child in submenu:
                nodes.extend(iter_menu_nodes(child, current_path))
    elif isinstance(value, list):
        for item in value:
            nodes.extend(iter_menu_nodes(item, parent_names))
    return nodes


def menu_node_url(node: dict[str, Any], source_url: str) -> str:
    link_url = stringify_jsonld_scalar(node.get("c_link_url"))
    if link_url:
        return canonical_url(urllib.parse.urljoin(source_url, link_url))

    content_type = node.get("c_content_type")
    type_id = None
    if isinstance(content_type, list) and content_type:
        try:
            type_id = int(content_type[0])
        except (TypeError, ValueError):
            type_id = None
    path_type = CATEGORY_TYPE_PATHS.get(type_id or 0)
    if not path_type:
        return ""

    node_id = node.get("id")
    if node_id is None:
        return ""

    original_parent = node.get("c_original_parent")
    if path_type == "html" and original_parent:
        return canonical_url(urllib.parse.urljoin(source_url, f"/html/{original_parent}/p/{node_id}"))
    return canonical_url(urllib.parse.urljoin(source_url, f"/{path_type}/{node_id}"))


def menu_node_text(node: dict[str, Any], parent_names: list[str]) -> str:
    parts = parent_names[:]
    for key in ("c_name", "c_description"):
        text = stringify_jsonld_scalar(node.get(key))
        if text:
            parts.append(text)
    return " ".join(dict.fromkeys(part for part in parts if part))


def collect_api_menu_candidates(
    session: requests.Session,
    soup: BeautifulSoup,
    source_url: str,
    base_domain: str,
) -> tuple[list[UrlCandidate], dict[str, list[str]], list[str]]:
    candidates: list[UrlCandidate] = []
    extra_urls: dict[str, list[str]] = {category: [] for category in EXTRA_CATEGORIES}
    warnings: list[str] = []
    endpoints: list[str] = []

    for script_url in same_site_script_urls(soup, source_url, base_domain, limit=MAX_API_MENU_SCRIPT_FILES):
        try:
            resp = session.get(script_url, timeout=REQUEST_TIMEOUT, headers={"User-Agent": USER_AGENT})
            if resp.status_code >= 400:
                continue
            script_text = decode_response_text(resp)
        except requests.RequestException:
            continue
        for endpoint in menu_api_candidates_from_script_text(script_text):
            if endpoint not in endpoints:
                endpoints.append(endpoint)

    if not endpoints:
        return candidates, extra_urls, warnings

    seen_urls: set[str] = set()
    for endpoint in endpoints[:MAX_API_MENU_ENDPOINTS]:
        for lang in MENU_API_LANGS:
            for menu_type in MENU_API_TYPES:
                api_url = f"{endpoint}?c_lang={urllib.parse.quote(lang)}&c_category_type={urllib.parse.quote(menu_type)}"
                try:
                    resp = session.get(
                        api_url,
                        timeout=REQUEST_TIMEOUT,
                        headers={
                            "User-Agent": BROWSER_USER_AGENT,
                            "Origin": f"{urllib.parse.urlparse(source_url).scheme}://{urllib.parse.urlparse(source_url).netloc}",
                            "Referer": source_url,
                        },
                    )
                    if resp.status_code >= 400:
                        continue
                    payload = resp.json()
                except (requests.RequestException, ValueError):
                    continue

                data = payload.get("data") if isinstance(payload, dict) else payload
                if not data:
                    continue
                for node, parent_names in iter_menu_nodes(data):
                    if stringify_jsonld_scalar(node.get("c_use_yn")) == "N":
                        continue
                    url = menu_node_url(node, source_url)
                    if not url or should_skip_url(url) or domain_of(url) != base_domain:
                        continue
                    key = canonical_url(url)
                    if key in seen_urls:
                        continue
                    seen_urls.add(key)
                    add_classified_url(
                        url,
                        menu_node_text(node, parent_names),
                        api_url,
                        "api_menu",
                        "nav",
                        ["api_menu"],
                        candidates,
                        extra_urls,
                        warnings,
                    )

    if seen_urls:
        warnings.append("api_menu_detected")

    return candidates, extra_urls, list(dict.fromkeys(warnings))


def looks_like_xpressengine(html: str, soup: BeautifulSoup) -> bool:
    generator = soup.find("meta", attrs={"name": re.compile(r"^generator$", re.IGNORECASE)})
    if generator and "xpressengine" in (generator.get("content") or "").lower():
        return True
    lowered = html.lower()
    return "/common/js/xe" in lowered or "xpressengine" in lowered


def is_sparse_check_landing(soup: BeautifulSoup) -> bool:
    if soup.find_all("a", href=True):
        return False
    text = soup.get_text(" ", strip=True).lower()
    title = soup.title.get_text(" ", strip=True).lower() if soup.title else ""
    return text in ("", "check", "chech") or (len(text) <= 20 and title in ("check", "chech"))


def collect_xe_mid_probe_candidates(
    session: requests.Session,
    html: str,
    soup: BeautifulSoup,
    source_url: str,
    base_domain: str,
) -> tuple[list[UrlCandidate], dict[str, list[str]], list[str], int]:
    candidates: list[UrlCandidate] = []
    extra_urls: dict[str, list[str]] = {category: [] for category in EXTRA_CATEGORIES}
    warnings: list[str] = []
    fetched_count = 0

    if not looks_like_xpressengine(html, soup) or not is_sparse_check_landing(soup):
        return candidates, extra_urls, warnings, fetched_count

    seen_urls: set[str] = set()
    for mid in XE_MID_PROBE_VALUES[:MAX_XE_MID_PROBES]:
        probe_url = canonical_url(urllib.parse.urljoin(source_url, f"/index.php?mid={urllib.parse.quote(mid)}"))
        if domain_of(probe_url) != base_domain or probe_url in seen_urls:
            continue
        seen_urls.add(probe_url)
        try:
            resp = session.get(probe_url, timeout=REQUEST_TIMEOUT, headers={"User-Agent": USER_AGENT})
            fetched_count += 1
            if resp.status_code >= 400:
                continue
            probe_html = decode_response_text(resp)
        except requests.RequestException:
            continue

        probe_soup = BeautifulSoup(probe_html, "lxml")
        if is_sparse_check_landing(probe_soup):
            continue

        title = probe_soup.title.get_text(" ", strip=True) if probe_soup.title else ""
        link_text = " ".join(part for part in (guessed_link_text_from_url(probe_url), title) if part)
        add_classified_url(
            probe_url,
            link_text,
            source_url,
            "xe_mid_probe",
            "nav",
            ["xe_mid_probe"],
            candidates,
            extra_urls,
            warnings,
        )

        page_candidates, page_extra_urls, page_warnings = collect_link_candidates(probe_html, probe_url, base_domain)
        candidates.extend(page_candidates)
        for category, urls in page_extra_urls.items():
            for url in urls:
                add_unique_url(extra_urls[category], url)
        warnings.extend(page_warnings)

    if candidates or any(extra_urls.values()):
        warnings.append("xpressengine_mid_probe_detected")

    return candidates, extra_urls, list(dict.fromkeys(warnings)), fetched_count


def collect_common_path_probe_candidates(
    session: requests.Session,
    source_url: str,
    base_domain: str,
) -> tuple[list[UrlCandidate], dict[str, list[str]], list[str], int]:
    candidates: list[UrlCandidate] = []
    extra_urls: dict[str, list[str]] = {category: [] for category in EXTRA_CATEGORIES}
    warnings: list[str] = []
    fetched_count = 0
    seen_urls: set[str] = set()

    for path, link_text in COMMON_CORE_PATH_PROBES[:MAX_COMMON_PATH_PROBES]:
        probe_url = canonical_url(urllib.parse.urljoin(source_url, path))
        if probe_url in seen_urls or domain_of(probe_url) != base_domain:
            continue
        seen_urls.add(probe_url)

        try:
            resp = session.get(probe_url, timeout=REQUEST_TIMEOUT, headers={"User-Agent": USER_AGENT})
            fetched_count += 1
        except requests.RequestException:
            continue

        if resp.status_code >= 400:
            continue

        probe_html = decode_response_text(resp)
        probe_soup = BeautifulSoup(probe_html, "lxml")
        if detect_placeholder_landing(probe_html, probe_soup, canonical_url(resp.url)):
            continue
        if detect_unusable_landing(probe_html, probe_soup):
            continue

        probe_text = landing_body_text(probe_soup)
        if len(probe_text) < MIN_MEANINGFUL_TEXT_LENGTH:
            continue

        add_classified_url(
            canonical_url(resp.url),
            link_text,
            source_url,
            "common_path_probe",
            "nav",
            ["common_path_probe"],
            candidates,
            extra_urls,
            warnings,
        )

    if candidates or any(extra_urls.values()):
        warnings.append("common_path_probe_detected")

    return candidates, extra_urls, list(dict.fromkeys(warnings)), fetched_count


def rank_candidates(candidates: list[UrlCandidate]) -> dict[str, list[UrlCandidate]]:
    result: dict[str, list[UrlCandidate]] = {category: [] for category in TARGET_CATEGORIES}
    for category in TARGET_CATEGORIES:
        used_urls: set[str] = set()
        items = [c for c in candidates if c.category == category]
        items.sort(key=lambda c: c.score, reverse=True)
        for item in items:
            key = canonical_url(item.url)
            if key in used_urls:
                continue
            result[category].append(item)
            used_urls.add(key)
            if len(result[category]) >= MAX_CANDIDATES_PER_CATEGORY:
                break
    return result


def fallback_score_for_other_url(url: str) -> tuple[int, str]:
    parsed = urllib.parse.urlparse(url)
    path = urllib.parse.unquote(parsed.path).lower()
    query = urllib.parse.unquote(parsed.query).lower()
    haystack = f"{path}?{query}"

    if "/sub1/" in path or "bo_table=sub1" in query:
        return 100, "numbered_menu_sub1"
    if re.search(r"/sub\d+/", path) or re.search(r"bo_table=sub\d+", query):
        return 60, "numbered_menu_subpage"
    if any(word in haystack for word in ("company", "about", "intro", "greeting", "ceo")):
        return 80, "url_intro_hint"
    return 10, "other_internal_link"


def add_fallback_intro_candidates(
    candidate_urls: dict[str, list[UrlCandidate]],
    extra_urls: dict[str, list[str]],
    landing_url: str,
    warnings: list[str],
) -> None:
    if any(candidate_urls.get(category) for category in TARGET_CATEGORIES):
        return

    fallback_urls = extra_urls.get("other") or []
    if not fallback_urls:
        return

    ranked = []
    for index, url in enumerate(fallback_urls):
        score, reason = fallback_score_for_other_url(url)
        ranked.append((score, -index, reason, url))
    ranked.sort(reverse=True)

    for score, _, reason, url in ranked[:MAX_CANDIDATES_PER_CATEGORY]:
        candidate_urls["company_intro"].append(
            UrlCandidate(
                url=url,
                category="company_intro",
                score=score,
                reason=["fallback_no_core_candidates", reason],
                link_text=guessed_link_text_from_url(url),
                source_url=landing_url,
                source_type="fallback_other_url",
                parent_area="unknown",
            )
        )
    warnings.append("fallback_other_urls_to_company_intro")


def landing_body_text(soup: BeautifulSoup) -> str:
    for tag in soup.find_all(["script", "style", "noscript", "svg"]):
        tag.decompose()
    text = element_text(soup)
    return text


def should_use_landing_text_fallback(soup: BeautifulSoup) -> bool:
    text = landing_body_text(soup)
    if len(text) < 250:
        return False

    lowered = text.lower()
    if any(phrase.lower() in lowered for phrase in LANDING_TEXT_PLACEHOLDER_PHRASES):
        return False

    if len(soup.find_all("a", href=True)) <= 2 and len(text) < 600:
        return False

    return True


def detect_placeholder_landing(html: str, soup: BeautifulSoup, landing_url: str) -> str:
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    text = soup.get_text(" ", strip=True)
    html_lowered = html.lower()
    lowered = f"{landing_url}\n{title}\n{text}\n{html_lowered[:2000]}".lower()

    if any(hint in lowered for hint in PLACEHOLDER_LANDING_URL_HINTS):
        return "placeholder_landing"
    if any(
        marker in html_lowered
        for marker in (
            "parking-lander",
            "lander_system",
            "wsimg.com/parking",
            "window._trfd",
        )
    ) and ("parking" in html_lowered or "lander" in html_lowered):
        return "placeholder_landing"
    if len(text) < 50 and re.search(r"location\.href\s*=\s*[\"']/lander[\"']", html_lowered):
        return "placeholder_landing"
    if any(phrase.lower() in lowered for phrase in LANDING_TEXT_PLACEHOLDER_PHRASES):
        return "placeholder_landing"
    if "may be for sale" in lowered or "is for sale" in lowered:
        return "placeholder_landing"
    if "click here to buy" in lowered and "as your website name" in lowered:
        return "placeholder_landing"
    if "modoo!" in text and ("종료" in text or "더 이상 네이버에서 운영" in text):
        return "placeholder_landing"
    if "gideon web solution" in lowered and len(text) < 300:
        return "placeholder_landing"

    return ""


def detect_unusable_landing(html: str, soup: BeautifulSoup) -> str:
    if is_dynamic_page(html, soup):
        return ""
    if soup.find("frameset") or soup.find(["frame", "iframe"]):
        return ""

    text = soup.get_text(" ", strip=True)
    if len(text) < 30 and not soup.find_all("a", href=True):
        return "empty_landing"
    return ""


def add_landing_text_fallback_candidate(
    candidate_urls: dict[str, list[UrlCandidate]],
    soup: BeautifulSoup,
    landing_url: str,
    warnings: list[str],
) -> None:
    if any(candidate_urls.get(category) for category in TARGET_CATEGORIES):
        return
    if not should_use_landing_text_fallback(soup):
        return

    candidate_urls["company_intro"].append(
        UrlCandidate(
            url=landing_url,
            category="company_intro",
            score=70,
            reason=["fallback_landing_text"],
            link_text=guessed_link_text_from_url(landing_url),
            source_url=landing_url,
            source_type="landing_text_fallback",
            parent_area="main",
        )
    )
    warnings.append("fallback_landing_text_to_company_intro")


def crawl_company(
    name: str,
    homepage_raw: str | None,
    target_categories: tuple[str, ...] = TARGET_CATEGORIES,
    landing_timeout_seconds: float | None = None,
) -> CrawlResult:
    homepage = normalize_homepage(homepage_raw)
    if homepage is None:
        return CrawlResult(status="3차", homepage=None, reason="no_valid_homepage")

    session = requests.Session()
    warnings: list[str] = []
    robots = None

    resp, error, fetched_count = resolve_landing_page(
        session,
        homepage,
        warnings,
        timeout_seconds=landing_timeout_seconds,
    )
    fetch_reason = error or (
        f"http_{resp.status_code}" if resp is not None and resp.status_code >= 400 else ""
    )
    if fetch_reason == "landing_timeout":
        return CrawlResult(
            status="2차",
            homepage=homepage,
            reason="landing_timeout",
            fetched_pages=fetched_count,
            warnings=list(dict.fromkeys(warnings)),
        )
    if resp is None or fetch_reason:
        html, rendered_url, browser_error = render_dynamic_page(homepage)
        if browser_error or not html:
            warnings.append(
                f"dynamic_browser_fetch_recovery_failed:{homepage}:"
                f"{browser_error or 'empty_rendered_html'}"
            )
            return CrawlResult(
                status="2차",
                homepage=homepage,
                reason=fetch_reason or "fetch_failed",
                fetched_pages=fetched_count,
                warnings=list(dict.fromkeys(warnings)),
            )
        warnings.append(f"dynamic_browser_fetch_recovered:{homepage}->{rendered_url}")
        soup = BeautifulSoup(html, "lxml")
        is_dynamic = True
        fetched_count += 1
    else:
        resp, locale_probe_fetched_count = maybe_probe_locale_landing(session, resp, robots, warnings)
        fetched_count += locale_probe_fetched_count
        if resp.status_code >= 400:
            return CrawlResult(
                status="2차",
                homepage=homepage,
                reason=f"http_{resp.status_code}",
                fetched_pages=fetched_count,
                warnings=list(dict.fromkeys(warnings)),
            )

        html = decode_response_text(resp)
        html, rendered_url, soup, is_dynamic, browser_fetch_count = maybe_render_dynamic_html(
            html,
            resp.url,
            warnings,
        )
        fetched_count += browser_fetch_count
    landing_url = canonical_url(rendered_url)
    base_domain = domain_of(landing_url)
    placeholder_reason = detect_placeholder_landing(html, soup, landing_url)
    if placeholder_reason:
        warnings.append("placeholder_landing_detected")
        return CrawlResult(
            status="2차",
            homepage=homepage,
            reason=placeholder_reason,
            landing_url=landing_url,
            fetched_pages=fetched_count,
            is_dynamic=is_dynamic,
            warnings=list(dict.fromkeys(warnings)),
        )

    unusable_reason = detect_unusable_landing(html, soup)
    if unusable_reason:
        warnings.append("unusable_landing_detected")
        return CrawlResult(
            status="2차",
            homepage=homepage,
            reason=unusable_reason,
            landing_url=landing_url,
            fetched_pages=fetched_count,
            is_dynamic=is_dynamic,
            warnings=list(dict.fromkeys(warnings)),
        )

    initial_landing_text = " ".join(
        part for part in (element_text(soup), contact_href_text(soup)) if part
    ).strip()
    if (
        not is_dynamic
        and not collect_landing_emails(soup, initial_landing_text)
        and should_force_contact_render(soup)
    ):
        forced_html, forced_url, forced_soup, _, forced_count = maybe_render_dynamic_html(
            html,
            landing_url,
            warnings,
            force=True,
        )
        if forced_count and same_site(landing_url, forced_url):
            html, landing_url, soup = forced_html, canonical_url(forced_url), forced_soup
            base_domain = domain_of(landing_url)
            is_dynamic = True
            fetched_count += forced_count

    footer_sections = collect_footer_sections(soup, landing_url)
    landing_text = " ".join(
        part for part in (element_text(soup), contact_href_text(soup)) if part
    ).strip()
    landing_text_sections = [{"source_url": landing_url, "text": landing_text}] if landing_text else []
    sns_links = collect_sns_links(soup, landing_url)
    structured_data_sections = collect_structured_data_sections(soup, landing_url)
    structured_data_text = " ".join(
        str(section.get("text") or "") for section in structured_data_sections
    )
    landing_emails = collect_landing_emails(
        soup,
        " ".join(part for part in (landing_text, structured_data_text) if part),
    )
    if landing_emails:
        landing_text = " ".join(
            part for part in (landing_text, " ".join(f"Email: {email}" for email in landing_emails)) if part
        ).strip()
        landing_text_sections = [{"source_url": landing_url, "text": landing_text}]
    if should_collect_contact_depth1(landing_emails, sns_links):
        warnings.append("contact_depth1_started:landing_email_and_sns_missing")
        (
            contact_depth1_sections,
            contact_depth1_footer_sections,
            contact_depth1_sns_links,
            contact_depth1_fetched_count,
            contact_depth1_warnings,
        ) = collect_contact_depth1_pages(session, soup, landing_url, base_domain)
        landing_text_sections.extend(contact_depth1_sections)
        footer_sections.extend(contact_depth1_footer_sections)
        sns_links = merge_sns_links(sns_links, contact_depth1_sns_links)
        fetched_count += contact_depth1_fetched_count
        warnings.extend(contact_depth1_warnings)
    else:
        warnings.append("contact_depth1_skipped:landing_email_or_sns_found")
    candidates: list[UrlCandidate] = []
    link_candidates, extra_urls, link_warnings = collect_link_candidates(html, landing_url, base_domain)
    warnings.extend(link_warnings)

    if target_categories:
        candidates = link_candidates
        inline_candidates, inline_extra_urls, inline_warnings = collect_inline_literal_candidates(
            html,
            landing_url,
            base_domain,
        )
        script_candidates, script_extra_urls, script_warnings = collect_script_link_candidates(
            session,
            soup,
            landing_url,
            base_domain,
        )
        api_menu_candidates, api_menu_extra_urls, api_menu_warnings = collect_api_menu_candidates(
            session,
            soup,
            landing_url,
            base_domain,
        )
        xe_mid_candidates, xe_mid_extra_urls, xe_mid_warnings, xe_mid_fetched_count = collect_xe_mid_probe_candidates(
            session,
            html,
            soup,
            landing_url,
            base_domain,
        )
        candidates.extend(inline_candidates)
        candidates.extend(script_candidates)
        candidates.extend(api_menu_candidates)
        candidates.extend(xe_mid_candidates)
        for category, urls in inline_extra_urls.items():
            for url in urls:
                add_unique_url(extra_urls[category], url)
        for category, urls in script_extra_urls.items():
            for url in urls:
                add_unique_url(extra_urls[category], url)
        for category, urls in api_menu_extra_urls.items():
            for url in urls:
                add_unique_url(extra_urls[category], url)
        for category, urls in xe_mid_extra_urls.items():
            for url in urls:
                add_unique_url(extra_urls[category], url)
        warnings.extend(inline_warnings)
        warnings.extend(script_warnings)
        warnings.extend(api_menu_warnings)
        warnings.extend(xe_mid_warnings)
        fetched_count += xe_mid_fetched_count

    if target_categories and not any(c.category in target_categories for c in candidates):
        common_candidates, common_extra_urls, common_warnings, common_fetched_count = collect_common_path_probe_candidates(
            session,
            landing_url,
            base_domain,
        )
        candidates.extend(common_candidates)
        for category, urls in common_extra_urls.items():
            for url in urls:
                add_unique_url(extra_urls[category], url)
        warnings.extend(common_warnings)
        fetched_count += common_fetched_count

    candidates = [candidate for candidate in candidates if candidate.category in target_categories]
    candidate_urls = rank_candidates(candidates)
    if "company_intro" in target_categories:
        add_fallback_intro_candidates(candidate_urls, extra_urls, landing_url, warnings)
        add_landing_text_fallback_candidate(candidate_urls, soup, landing_url, warnings)
    discovered_url_count = len({canonical_url(c.url) for c in candidates}) + sum(len(v) for v in extra_urls.values())

    if target_categories and all(not values for values in candidate_urls.values()):
        warnings.append("no_core_url_candidates")
        if is_dynamic:
            warnings.append("dynamic_page_needs_browser")

    return CrawlResult(
        status="1차",
        homepage=homepage,
        reason="",
        landing_url=landing_url,
        candidate_urls=candidate_urls,
        extra_urls=extra_urls,
        footer_sections=footer_sections,
        landing_text_sections=landing_text_sections,
        structured_data_sections=structured_data_sections,
        sns_links=sns_links,
        discovered_url_count=discovered_url_count,
        fetched_pages=fetched_count,
        is_dynamic=is_dynamic,
        warnings=list(dict.fromkeys(warnings)),
    )
