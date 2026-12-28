"""수집 중지. 실행 폴더에 stop 파일이 생기면 Ctrl+C를 누른 것처럼 멈춘다.

Windows에는 다른 프로그램에 '정리하고 끝내라'고 알리는 신호가 없어서 파일로 알린다.
모든 운영체제가 같은 방법을 쓴다. SIGTERM과 Ctrl+C도 똑같이 처리한다.
"""

from __future__ import annotations

import _thread
import signal
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

STOP_FILE = "stop"
CHECK_SECONDS = 0.5

_stopping = threading.Event()


def _on_signal(number: int, _frame: object) -> None:
    """첫 요청에만 멈춘다. Ctrl+C 뒤에 stop 파일까지 보고 정리하던 중에 또 끊기지 않게."""
    repeated = _stopping.is_set()
    _stopping.set()
    if not repeated or number == signal.SIGINT:
        raise KeyboardInterrupt


def _interrupt_main_thread() -> None:
    if sys.platform == "win32":
        _thread.interrupt_main(signal.SIGTERM)
    else:
        signal.pthread_kill(threading.main_thread().ident, signal.SIGTERM)


def listen(stop_file: Path | None) -> None:
    """중지 요청이 오면 메인 스레드에 KeyboardInterrupt를 일으킨다."""
    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, _on_signal)

    def watch(path: Path) -> None:
        while not path.exists():
            time.sleep(CHECK_SECONDS)
        _interrupt_main_thread()

    if stop_file is not None:
        threading.Thread(target=watch, args=(stop_file,), name="stop-file", daemon=True).start()


def request(stop_file: Path) -> None:
    """이 파일을 보고 있는 다른 프로그램을 멈춘다. 부른 쪽은 이미 멈추는 중이라 걸리지 않는다."""
    _stopping.set()
    stop_file.touch()


@contextmanager
def postponed() -> Iterator[None]:
    """이 안에서 온 중지 요청은 끝난 뒤에 처리한다. 저장이 반만 되는 것을 막는다."""
    received: list[int] = []
    previous = {
        name: signal.signal(name, lambda number, _: received.append(number))
        for name in (signal.SIGINT, signal.SIGTERM)
    }
    try:
        yield
    finally:
        for name, handler in previous.items():
            signal.signal(name, handler)
        if received:
            _stopping.set()
            raise KeyboardInterrupt
