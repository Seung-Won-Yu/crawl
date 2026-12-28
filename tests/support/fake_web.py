"""시험용 가짜 웹. 등록한 주소만 응답하고 실제 네트워크로는 절대 나가지 않는다."""
from __future__ import annotations

import io
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator
from unittest import mock

import requests
from requests.adapters import HTTPAdapter
from urllib3.response import HTTPResponse


@dataclass
class Page:
    body: str | bytes = ""
    status: int = 200
    content_type: str = "text/html; charset=utf-8"
    location: str = ""


@dataclass
class FakeWeb:
    """url -> Page 또는 예외. 등록되지 않은 주소는 접속 실패로 처리하고 기록한다."""

    pages: dict[str, Page | Exception]
    requested: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)

    def send(self, _adapter: HTTPAdapter, request: requests.PreparedRequest, **kwargs: Any) -> requests.Response:
        url = str(request.url)
        self.requested.append(url)
        page = self.pages.get(url)
        if page is None:
            self.unknown.append(url)
            raise requests.ConnectionError(f"fake web: unregistered url {url}")
        if isinstance(page, Exception):
            raise page
        body = page.body.encode("utf-8") if isinstance(page.body, str) else page.body
        headers = {"Content-Type": page.content_type} if page.content_type else {}
        if page.location:
            headers["Location"] = page.location
        response = requests.Response()
        response.status_code = page.status
        response.headers.update(headers)
        response.url = url
        response.request = request
        response.encoding = requests.utils.get_encoding_from_headers(response.headers)
        response.raw = HTTPResponse(
            body=io.BytesIO(body),
            headers=headers,
            status=page.status,
            preload_content=False,
        )
        return response

    @contextmanager
    def installed(self) -> Iterator["FakeWeb"]:
        with mock.patch.object(
            HTTPAdapter,
            "send",
            lambda adapter, request, **kwargs: self.send(adapter, request, **kwargs),
        ):
            yield self
