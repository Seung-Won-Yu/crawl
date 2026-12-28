"""다른 프로그램이 읽고 있을 수 있는 파일을 안전하게 바꿔 쓴다."""
from __future__ import annotations

import time
from pathlib import Path

RETRY_COUNT = 20
RETRY_SECONDS = 0.05


def replace_text(path: Path, text: str) -> bool:
    """파일 내용을 통째로 바꾼다. 읽는 쪽이 반쯤 쓴 내용을 보지 않는다.

    Windows에서는 누가(대시보드, 백신) 열어 둔 파일을 바꿀 수 없어 잠깐씩 다시 시도한다.
    끝내 안 되면 False. 진행 기록 한 번을 못 썼다고 수집을 멈추지 않게 예외로 알리지 않는다.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    for _ in range(RETRY_COUNT):
        try:
            temporary.write_text(text, encoding="utf-8")
            temporary.replace(path)
            return True
        except PermissionError:
            time.sleep(RETRY_SECONDS)
    return False
