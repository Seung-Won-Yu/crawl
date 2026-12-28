"""기업 홈페이지에서 글과 SNS 주소를 모은다.

첫 화면만 본다. 첫 화면에 이메일도 SNS도 없을 때만 '문의·오시는 길·회사소개' 같은
화면을 몇 개 더 연다. 연락처를 골라내는 일은 contacts.py가 한다.
"""

from __future__ import annotations

import ipaddress
import json
import re
import threading
import time
import unicodedata
import urllib.parse
from collections.abc import Iterator
from concurrent.futures import Future
from dataclasses import dataclass, field
from typing import Any

import requests
import urllib3
from bs4 import BeautifulSoup
from bs4.element import Tag

from . import browser
from .http_gate import REQUEST_HEADERS

REQUEST_TIMEOUT = 10
MAX_REDIRECT_HOPS = 3
MAX_CONTACT_PAGES = 8
MAX_PAGE_BYTES = 5_000_000
# 기업 하나의 홈페이지에 쓰는 시간. 문의 화면은 앞의 시간까지만 새로 열고,
# 뒤의 시간이 지나도 안 끝나면(조금씩 끝없이 보내는 서버) 포기한다.
OPEN_PAGES_SECONDS = 120
GIVE_UP_SECONDS = 180

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


@dataclass
class HomepageResult:
    homepage: str = ""
    texts: list[str] = field(default_factory=list)
    sns: list[str] = field(default_factory=list)
    problem: str = ""  # 글을 읽지 못한 이유
    unreachable: bool = False


@dataclass
class Page:
    url: str
    html: str
    soup: BeautifulSoup = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self.soup = BeautifulSoup(self.html, "lxml")

    @property
    def text(self) -> str:
        return " ".join(self.soup.get_text(" ", strip=True).split())


# ── 주소 ──

NO_HOMEPAGE_VALUES = {
    "-", "--", "―", "‐", "‑", "－", "/", ".", "..", "`", "x", "www.",
    "없슴", "없음", "해당사항없음", "해당없음", "none", "na", "n/a", "폐업", "",
}
# 연락처가 있을 리 없거나 누르면 안 되는 주소
EXCLUDED_URL_PARTS = (
    "login", "logout", "admin", "member", "mypage", "cart", "order", "payment",
    "search", "privacy", "terms", "provision", "javascript:", "/api/", "/ajax/",
    "/json/", "/graphql", "wishlist", "mileage", "deposits", "coupon", "basket",
    "checkout", "password", "delete", "sms_restock", "email_restock", "stocklayer",
    "recent", "wish", "compare", "/myshop/", "/ind-script/", "%7b", "{",
    "register.php", "/js/poll/", "user-reset", "my-favorites", "bannerhit.php",
    "/bannerhit", "adclick", "click.php",
)
NON_WEB_SCHEMES = ("mailto:", "tel:", "sms:", "fax:", "data:", "javascript:")


def normalize_homepage(raw: str | None) -> str:
    """사람이 적은 홈페이지 값을 접속할 수 있는 주소로 맞춘다. 주소가 아니면 빈 문자열."""
    value = unicodedata.normalize("NFKC", (raw or "").strip())
    if value.lower() in NO_HOMEPAGE_VALUES or re.search(r"\s", value):
        return ""
    if "," in value:
        # 점 대신 쉼표를 찍은 오타 하나만 고친다
        if value.count(",") != 1 or not value.isascii():
            return ""
        value = value.replace(",", ".")
    value = re.sub(r"^(https?://)?www\.www\.", r"\1www.", value, flags=re.IGNORECASE)
    if not re.match(r"https?://", value, re.IGNORECASE):
        value = "https://" + value.lstrip("/")

    parsed = urllib.parse.urlparse(value)
    if parsed.scheme.lower() not in {"http", "https"} or parsed.username or parsed.password:
        return ""
    try:
        host = (parsed.hostname or "").rstrip(".").encode("idna").decode("ascii").lower()
        port = parsed.port
    except (UnicodeError, ValueError):
        return ""
    label = r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?"
    if not re.fullmatch(rf"{label}(?:\.{label})+", host):
        return ""
    if re.fullmatch(r"[\d.]+", host):
        # 숫자 주소는 인터넷에 공개된 것만. 이 컴퓨터나 사내망 주소를 열지 않는다
        try:
            if not ipaddress.ip_address(host).is_global:
                return ""
        except ValueError:
            return ""
    netloc = host if port is None else f"{host}:{port}"
    return urllib.parse.urlunparse(parsed._replace(scheme=parsed.scheme.lower(), netloc=netloc))


def _canonical(url: str) -> str:
    parsed = urllib.parse.urlparse(url.strip())
    scheme, netloc = parsed.scheme.lower(), parsed.netloc.lower()
    netloc = netloc.removesuffix({"http": ":80", "https": ":443"}.get(scheme, " "))
    return urllib.parse.urlunparse(
        parsed._replace(scheme=scheme, netloc=netloc, path=parsed.path or "/", fragment="")
    )


def _domain(url: str) -> str:
    return urllib.parse.urlparse(url).netloc.lower().removeprefix("www.")


def _same_site(left: str, right: str) -> bool:
    return bool(_domain(left)) and _domain(left) == _domain(right)


def _is_excluded(url: str) -> bool:
    lowered = urllib.parse.unquote(url).lower()
    return lowered.startswith(NON_WEB_SCHEMES) or any(part in lowered for part in EXCLUDED_URL_PARTS)


# ── 요청 ──


def _get(session: requests.Session, url: str, deadline: float | None = None) -> requests.Response | None:
    """한 번 요청한다. 접속하지 못했거나 오류 응답이면 None."""

    def request(verify: bool) -> requests.Response:
        remaining = REQUEST_TIMEOUT if deadline is None else deadline - time.monotonic()
        if remaining <= 0:
            raise requests.Timeout("deadline")
        return session.get(url, timeout=min(REQUEST_TIMEOUT, remaining), verify=verify, stream=True)

    try:
        try:
            response = request(verify=True)
        except requests.exceptions.SSLError:
            # 인증서가 만료됐거나 잘못된 회사 홈페이지가 많다. 공개된 글을 읽기만 한다.
            response = request(verify=False)
        with response:
            if response.status_code >= 400:
                return None
            # 홈페이지 주소가 동영상이나 압축 파일일 때도 있어 앞부분만 받는다
            body = bytearray()
            for chunk in response.iter_content(65536):
                body += chunk
                if len(body) >= MAX_PAGE_BYTES:
                    break
            response._content = bytes(body)  # response.text가 이 값을 쓴다
    except requests.RequestException:
        return None
    return response


def _page(response: requests.Response) -> Page:
    if "charset=" not in response.headers.get("Content-Type", "").lower():
        response.encoding = response.apparent_encoding
    return Page(response.url, response.text)


def _render(url: str) -> Page | None:
    rendered = browser.render(url)
    return Page(rendered[1], rendered[0]) if rendered else None


# ── 첫 화면 찾기 ──

MIN_MEANINGFUL_TEXT = 60
SPARSE_SCORE = 120
LOCALE_PATHS = ("/kr/", "/ko/", "/kor/", "/main/")
MAIN_FRAME_HINTS = ("main", "body", "content", "index", "home")
META_REFRESH_RE = re.compile(
    r'http-equiv=["\']refresh["\'][^>]*content=["\'][^;]*;\s*url=["\']?([^"\'>]+)', re.IGNORECASE
)
JS_REDIRECT_RE = re.compile(
    r'(?:location\.replace|location\.href\s*=|window\.location(?:\.href)?\s*=)\s*\(?\s*["\']([^"\'#]+)["\']',
    re.IGNORECASE,
)
KOREAN_LINK_WORDS = ("한글", "한국어", "kor", "korean")
ENGLISH_LINK_WORDS = ("영문", "english", "eng")


def _landing_variants(homepage: str) -> list[str]:
    """www 유무와 http/https를 바꾼 주소들. 적힌 주소가 먼저다."""
    parsed = urllib.parse.urlparse(homepage)
    host = parsed.netloc
    hosts = [host, host[4:] if host.startswith("www.") else f"www.{host}"]
    schemes = [parsed.scheme, "https" if parsed.scheme == "http" else "http"]
    return [
        urllib.parse.urlunparse(
            parsed._replace(scheme=scheme, netloc=name, path=parsed.path or "/", fragment="")
        )
        for scheme in schemes
        for name in hosts
    ]


def _language_links(page: Page) -> list[str]:
    """'한국어 / English'만 있는 첫 화면에서 다음 화면 주소. 한국어가 먼저다."""
    links = page.soup.find_all("a", href=True)
    text = page.text.lower()
    if len(text) > 300 or len(links) > 6:
        return []
    ranked: list[tuple[int, str]] = []
    for link in links:
        label = link.get_text(" ", strip=True).lower()
        korean = any(word in label for word in KOREAN_LINK_WORDS)
        if not korean and not any(word in label for word in ENGLISH_LINK_WORDS):
            continue
        url = urllib.parse.urljoin(page.url, link["href"].strip())
        if _canonical(url) == _canonical(page.url) or not _same_site(url, page.url):
            continue
        is_root = urllib.parse.urlparse(url).path.lower() in ("/", "/index.php", "/index.html", "/index.htm")
        ranked.append(((0 if korean else 1) + (3 if is_root else 0), url))
    return [url for _, url in sorted(ranked, key=lambda item: item[0])]


def _next_pages(page: Page) -> list[str]:
    """이 화면이 넘겨주는 다음 주소들: 자동 이동 → 스크립트 이동 → 프레임 → 언어 선택."""
    targets: list[str] = []
    if meta := META_REFRESH_RE.search(page.html):
        targets.append(meta.group(1).strip())
    scripted = [match.group(1).strip() for match in JS_REDIRECT_RE.finditer(page.html)]
    desktop = [
        url
        for url in scripted
        if not re.match(r"(?:m|mobile|wap)\.", _domain(urllib.parse.urljoin(page.url, url)))
    ]
    targets += (desktop or scripted)[-1:]
    frames = [(tag.get("src") or "").strip() for tag in page.soup.find_all(["frame", "iframe"])]
    targets += sorted(
        filter(None, frames),
        key=lambda src: (
            "blank" in src.lower() or src.endswith("#"),
            not any(hint in urllib.parse.urljoin(page.url, src).lower() for hint in MAIN_FRAME_HINTS),
        ),
    )
    urls = [urllib.parse.urljoin(page.url, target) for target in targets] + _language_links(page)
    return [url for url in dict.fromkeys(urls) if _canonical(url) != _canonical(page.url)]


def _is_gateway(page: Page) -> bool:
    """내용 없이 다른 화면으로 넘기기만 하는 화면인지."""
    return bool(
        len(page.text) < MIN_MEANINGFUL_TEXT
        or page.soup.find("frameset")
        or (page.soup.find(["frame", "iframe"]) and "this page uses frames" in page.text.lower())
        or _language_links(page)
    )


def _content_score(page: Page) -> int:
    return len(page.text) + 20 * len(page.soup.find_all("a", href=True))


def _open_landing(session: requests.Session, homepage: str, timeout: float) -> Page | None:
    deadline = time.monotonic() + timeout
    page: Page | None = None
    for url in _landing_variants(homepage):
        response = _get(session, url, deadline)
        if response is None:
            continue
        page = _page(response)
        if _next_pages(page) or not _is_unusable(page):
            break
    if page is None:
        return None

    for _ in range(MAX_REDIRECT_HOPS):
        targets = _next_pages(page) if _is_gateway(page) else []
        response = _get(session, targets[0], deadline) if targets else None
        if response is None:
            break
        page = _page(response)

    if _content_score(page) < SPARSE_SCORE:
        # 첫 화면이 거의 비어 있으면 흔한 한국어 첫 화면 주소도 본다
        urls = [urllib.parse.urljoin(page.url, path) for path in LOCALE_PATHS]
        found = [_get(session, url, deadline) for url in urls if url != _canonical(page.url)]
        page = max([page, *(_page(item) for item in found if item is not None)], key=_content_score)
    return page


# ── 쓸 수 없는 화면 (도메인 판매, 공사 중, 빈 화면) ──

PLACEHOLDER_PHRASES = (
    "domain is not connected", "under construction", "coming soon", "service unavailable",
    "parking", "may be for sale", "is for sale", "buy this domain",
    "도메인이 연결되지 않았습니다", "쇼핑몰이 잠시 쉬고 있어요", "도메인 연결",
    "도메인이 성공적으로 등록되었습니다", "홈페이지도 만들어보세요",
    "서비스를 종료하였습니다", "서비스 종료", "서비스중지", "서버장애안내",
    "서비스 장애 안내", "홈페이지 접근이 불가",
    "it works! apache httpd", "apache2 debian default page", "welcome to nginx",
    # 주소에 나타나는 표시
    "homepage.mailplug.net/parking", "forsale.godaddy.com/forsale", "afternic.com/forsale",
    "above.com/marketplace", "expire.mireene.com", "/expired/", "servicestop",
)
PARKING_MARKERS = ("parking-lander", "lander_system", "wsimg.com/parking", "window._trfd")


def _is_placeholder(page: Page) -> bool:
    html = page.html.lower()
    title = page.soup.title.get_text(" ", strip=True) if page.soup.title else ""
    visible = f"{page.url}\n{title}\n{page.text}\n{html[:2000]}".lower()
    return bool(
        any(phrase in visible for phrase in PLACEHOLDER_PHRASES)
        or (
            any(marker in html for marker in PARKING_MARKERS)
            and ("parking" in html or "lander" in html)
        )
        or (len(page.text) < 50 and re.search(r"location\.href\s*=\s*[\"']/lander[\"']", html))
        or ("click here to buy" in visible and "as your website name" in visible)
        or ("modoo!" in page.text and ("종료" in page.text or "더 이상 네이버에서 운영" in page.text))
        or ("gideon web solution" in visible and len(page.text) < 300)
    )


def _is_empty(page: Page) -> bool:
    return (
        len(page.text) < 30
        and not page.soup.find("a", href=True)
        and not page.soup.find(["frameset", "frame", "iframe"])
        and not _is_script_only(page)
    )


def _is_unusable(page: Page) -> bool:
    return _is_placeholder(page) or _is_empty(page)


# ── 자바스크립트로 그리는 화면 ──

FRAMEWORK_SIGNATURES = (
    "__next_data__", 'id="root"', 'id="app"', "ng-version", "data-reactroot", "window.__nuxt__",
)
MANY_SCRIPTS = 8


def _is_script_only(page: Page) -> bool:
    """받은 HTML에 글이 거의 없고 스크립트가 화면을 그리는 경우."""
    has_framework = any(signature in page.html.lower() for signature in FRAMEWORK_SIGNATURES)
    return (has_framework and len(page.text) < 200) or (
        len(page.soup.find_all("script")) > 15 and len(page.text) < 300
    )


def _needs_browser(page: Page) -> bool:
    if _is_script_only(page):
        return True
    links = len(page.soup.find_all("a", href=True))
    scripts = len(page.soup.find_all("script"))
    if len(page.text) < 100 and links == 0 and scripts >= 3:
        return True
    if any(signature in page.html.lower() for signature in FRAMEWORK_SIGNATURES):
        return len(page.text) < 800 or links < 3
    has_root = page.soup.find(id=re.compile(r"^(root|app|__next)$", re.IGNORECASE)) is not None
    return has_root and scripts >= 5 and links < 3


def _with_browser(page: Page) -> Page:
    """필요하면 브라우저로 다시 연다. 브라우저가 없으면 받은 화면을 그대로 쓴다."""
    if _needs_browser(page):
        return _render(page.url) or page
    if not _emails(page) and len(page.soup.find_all("script")) >= MANY_SCRIPTS:
        # 글은 있는데 이메일이 없고 스크립트가 많으면, 연락처만 나중에 그려질 수 있다
        rendered = _render(page.url)
        if rendered and _same_site(page.url, rendered.url):
            return rendered
    return page


# ── 화면에서 이메일·SNS·글 읽기 ──

EMAIL_RE = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.IGNORECASE)
PLACEHOLDER_EMAIL_RE = re.compile(
    r"^(?:test|example|sample|admin)@|@(?:example|test|sample)\.", re.IGNORECASE
)
FILE_EXTENSIONS = {
    "css", "eot", "gif", "ico", "jpeg", "jpg", "js", "map", "png",
    "svg", "ttf", "webp", "woff", "woff2",
}
JSONLD_KEYS = {
    "@type", "name", "legalName", "alternateName", "description", "url", "email", "telephone",
    "faxNumber", "address", "streetAddress", "addressLocality", "addressRegion", "postalCode",
    "addressCountry", "contactPoint", "contactType",
}


def _jsonld_strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _jsonld_strings(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _jsonld_strings(item)


def _jsonld_text(soup: BeautifulSoup) -> str:
    """검색엔진용 회사 정보(JSON-LD)에 적힌 글."""
    strings: list[str] = []
    for script in soup.find_all("script", type=re.compile(r"ld\+json", re.IGNORECASE)):
        try:
            data = json.loads(script.string or "")
        except json.JSONDecodeError:
            continue
        nodes = data if isinstance(data, list) else [data]
        nodes += [item for node in nodes if isinstance(node, dict) for item in _as_list(node.get("@graph"))]
        for node in nodes:
            if isinstance(node, dict):
                strings += _jsonld_strings([node[key] for key in node if key in JSONLD_KEYS])
    return " ".join(strings)


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _hrefs(soup: BeautifulSoup) -> list[str]:
    tags = soup.find_all(["a", "area", "iframe"])
    return [(tag.get("href") or tag.get("src") or "").strip() for tag in tags]


def _emails(page: Page) -> list[str]:
    found = EMAIL_RE.findall(page.text)
    found += [href[7:].split("?", 1)[0] for href in _hrefs(page.soup) if href[:7].lower() == "mailto:"]
    found += EMAIL_RE.findall(_jsonld_text(page.soup))
    for tag in page.soup.find_all(True):
        for name in ("data-email", "data-mail", "data-contact", "onclick"):
            found += EMAIL_RE.findall(str(tag.get(name) or ""))
        if tag.get("data-user") and tag.get("data-domain"):
            found.append(f"{tag['data-user'].strip()}@{tag['data-domain'].strip()}")
    return [
        email
        for email in dict.fromkeys(value.strip().lower() for value in found)
        if EMAIL_RE.fullmatch(email)
        and not PLACEHOLDER_EMAIL_RE.search(email)
        and email.rsplit(".", 1)[-1] not in FILE_EXTENSIONS
    ]


def _page_text(page: Page) -> str:
    """화면의 글 뒤에 링크·속성에만 있는 연락처를 이름표와 함께 덧붙인다."""
    parts = [page.text]
    for href in _hrefs(page.soup):
        scheme, _, value = href.partition(":")
        label = {"tel": "Tel", "fax": "Fax"}.get(scheme.lower())
        if label and value.strip():
            parts.append(f"{label}: {value.split('?', 1)[0].strip()}")
    parts += [f"Email: {email}" for email in _emails(page)]
    return " ".join(filter(None, dict.fromkeys(parts)))


SNS_HOSTS = (
    "instagram.com", "facebook.com", "fb.com", "youtube.com", "youtu.be", "blog.naver.com",
    "pf.kakao.com", "linkedin.com", "twitter.com", "x.com",
)


def _label(tag: Tag) -> str:
    """링크의 이름. 글이 없으면 그림의 설명을 쓴다."""
    parts = [" ".join(tag.get_text(" ", strip=True).split())]
    for source in [tag, *tag.find_all("img")]:
        parts += [(source.get(name) or "").strip() for name in ("title", "aria-label", "alt")]
    return " ".join(dict.fromkeys(filter(None, parts)))


def _is_sns(url: str, label: str) -> bool:
    host = _domain(url)
    if host == "naver.me":
        return "blog" in label.lower()
    return any(host == name or host.endswith(f".{name}") for name in SNS_HOSTS)


def _sns_links(page: Page) -> list[str]:
    links: dict[str, str] = {}
    for tag in page.soup.find_all(["a", "area", "iframe"]):
        href = (tag.get("href") or tag.get("src") or "").strip()
        if not href or href.lower().startswith(NON_WEB_SCHEMES):
            continue
        url = urllib.parse.urljoin(page.url, href)
        if _is_sns(url, _label(tag)):
            links.setdefault(_canonical(url), url)
    return list(links.values())


# ── 문의 화면 ──

# 연락처가 있을 가능성이 높은 낱말일수록 점수가 높다
CONTACT_WORDS = {
    175: (
        "contact us", "contact", "문의하기", "견적문의", "오시는 길", "오시는길", "회사소개", "about us",
    ),
    150: ("location", "company profile", "고객문의", "상담문의", "연락처", "고객센터", "기업소개"),
    100: (
        "inquiry", "support", "customer service", "customer", "help", "q&a", "qna",
        "company overview", "corporate profile", "영업문의", "제휴문의", "문의", "상담",
        "회사 안내", "기업 안내", "회사개요", "기업개요",
    ),
}
BOARD_WORDS = ("공지", "공지사항", "notice", "news", "q&a", "qna", "faq", "채용", "recruit")


def _has_word(text: str, word: str) -> bool:
    if re.fullmatch(r"[가-힣]{1,2}", word):
        # '문의'가 '전문의약품'에 걸리지 않게 앞뒤가 글자가 아닐 때만 인정한다
        return bool(re.search(rf"(?<![가-힣a-z0-9]){word}(?![가-힣a-z0-9])", text))
    if len(word) <= 3 or "&" in word:
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])", text))
    return word in text


def _contact_score(url: str, label: str) -> int:
    """연락처가 있을 만한 정도. 0이면 열지 않는다."""
    parsed = urllib.parse.urlparse(url)
    path = re.sub(r"[-_./?&=]+", " ", urllib.parse.unquote(f"{parsed.path} {parsed.query}").lower())
    label = " ".join(label.lower().split())
    texts = (label, path)
    score = 0
    for base, words in CONTACT_WORDS.items():
        if any(_has_word(text, word) for word in words for text in texts):
            in_label = any(_has_word(label, word) for word in words)
            score = max(score, base + (25 if in_label else 0))
    if not score:
        return 0
    if any(_has_word(text, word) for word in BOARD_WORDS for text in texts):
        score -= 35
    return score - (5 if parsed.query else 0)


def _contact_pages(landing: Page) -> list[str]:
    scores: dict[str, int] = {}
    for tag in landing.soup.find_all(["a", "area"], href=True):
        href = tag["href"].strip()
        url = _canonical(urllib.parse.urljoin(landing.url, href))
        if (
            not href
            or _is_excluded(href)
            or _is_excluded(url)
            or url == _canonical(landing.url)
            or not url.startswith(("http://", "https://"))
            or not _same_site(url, landing.url)
        ):
            continue
        score = _contact_score(url, _label(tag))
        if score > scores.get(url, 0):
            scores[url] = score
    return sorted(scores, key=lambda url: scores[url], reverse=True)[:MAX_CONTACT_PAGES]


def _open_contact_page(session: requests.Session, url: str) -> Page | None:
    response = _get(session, url)
    if response is None or not _same_site(url, response.url):
        return None
    content_type = response.headers.get("Content-Type", "").lower()
    if content_type and "html" not in content_type and "text/" not in content_type:
        return None
    page = _with_browser(_page(response))
    return page if _same_site(url, page.url) else None


# ── 진입점 ──


def collect(homepage: str, *, timeout: float) -> HomepageResult:
    """homepage는 normalize_homepage()를 거친 주소. timeout은 첫 화면을 찾는 데 쓰는 전체 시간."""
    outcome: Future[HomepageResult] = Future()

    def work() -> None:
        try:
            outcome.set_result(_collect(homepage, timeout))
        except BaseException as exc:  # noqa: BLE001 — 부른 쪽 스레드에서 다시 일으킨다
            outcome.set_exception(exc)

    # requests의 제한 시간은 조각과 조각 사이만 재므로 전체 시간은 바깥에서 잰다.
    # 멈춘 스레드는 데몬이라 프로그램이 끝나는 것을 막지 않는다.
    threading.Thread(target=work, name="homepage", daemon=True).start()
    try:
        return outcome.result(timeout=GIVE_UP_SECONDS)
    except TimeoutError:
        return HomepageResult(homepage, problem="홈페이지 응답이 끝나지 않음", unreachable=True)


def _collect(homepage: str, timeout: float) -> HomepageResult:
    result = HomepageResult(homepage)
    deadline = time.monotonic() + OPEN_PAGES_SECONDS
    with requests.Session() as session:
        session.headers.update(REQUEST_HEADERS)
        landing = _open_landing(session, homepage, timeout)
        if landing is None:
            landing = _render(homepage)
        elif not _is_unusable(landing):
            landing = _with_browser(landing)
        if landing is None:
            result.problem = "홈페이지에 접속할 수 없음"
            result.unreachable = True
            return result
        if _is_unusable(landing):
            result.problem = "홈페이지가 비어 있거나 운영하지 않음"
            return result
        pages = [landing]
        if not _emails(landing) and not _sns_links(landing):
            opened = (
                _open_contact_page(session, url)
                for url in _contact_pages(landing)
                if time.monotonic() < deadline
            )
            pages += [page for page in opened if page is not None]

    sns: dict[str, str] = {}
    for page in pages:
        result.texts.append(_page_text(page))
        for url in _sns_links(page):
            sns.setdefault(_canonical(url), url)
    result.sns = list(sns.values())
    return result
