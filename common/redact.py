"""로그·상태 파일·화면에 비밀값이 남지 않게 가린다."""
from __future__ import annotations

import re

MASK = "***"

# 프록시·DB 주소의 아이디와 비밀번호: scheme://user:pass@host → scheme://***@host
# 비밀번호에 /나 @가 그대로 들어 있어도 남지 않게 마지막 @까지 가린다
_URL_CREDENTIALS_RE = re.compile(r"(?P<scheme>[a-z][a-z0-9+.\-]*://)[^\s'\"]+@", re.IGNORECASE)
# 공공데이터 API 주소에 붙는 서비스 키, 흔한 비밀값 표기
_KEY_VALUE_RE = re.compile(
    r"(?P<name>service_?key|api_?key|access_?token|token|password|passwd|pwd|secret)"
    r"(?P<gap>['\"]?\s*[=:]\s*['\"]?)[^\s&'\",;)]+",
    re.IGNORECASE,
)


def redact(text: object) -> str:
    value = _URL_CREDENTIALS_RE.sub(lambda match: f"{match['scheme']}{MASK}@", str(text))
    return _KEY_VALUE_RE.sub(lambda match: f"{match['name']}{match['gap']}{MASK}", value)


def proxy_label(proxy: str) -> str:
    """로그에 쓸 프록시 이름. 아이디·비밀번호 없이 주소만 남긴다."""
    return proxy.rsplit("@", 1)[-1] if proxy else "direct"
