"""수집 진행 상황 파일(progress.json). 수집기가 쓰고 대시보드가 읽는다."""

from __future__ import annotations

import json
from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

RECENT_LIMIT = 20
COUNT_KEYS = ("total", "done", "saved", "contacts", "retry", "error")


@dataclass
class Progress:
    path: Path | None = None
    total: int = 0
    done: int = 0  # 처리를 마친 기업 (저장하지 않은 것 포함)
    saved: int = 0
    contacts: int = 0
    retry: int = 0  # 출처를 읽지 못해 저장하지 않음. 다음 실행에서 다시 시도한다
    error: int = 0  # 예상하지 못한 오류로 저장하지 않음
    statuses: Counter[str] = field(default_factory=Counter)
    reasons: Counter[str] = field(default_factory=Counter)
    recent: deque[dict[str, str]] = field(default_factory=lambda: deque(maxlen=RECENT_LIMIT))
    unavailable_in_a_row: int = 0  # 연달아 출처를 읽지 못한 기업 수 (파일에는 쓰지 않음)

    def record(self, company: str, status: str, reason: str) -> None:
        """status: success / check / failed (저장함) 또는 retry / error (저장하지 않음)."""
        self.done += 1
        if status in ("retry", "error"):
            setattr(self, status, getattr(self, status) + 1)
        else:
            self.statuses[status] += 1
        if reason:
            self.reasons[reason] += 1
            now = datetime.now().isoformat(timespec="seconds")
            self.recent.append({"company": company, "status": status, "reason": reason, "at": now})

    def write(self) -> None:
        if self.path is None:
            return
        data: dict[str, Any] = {key: getattr(self, key) for key in COUNT_KEYS}
        data["statuses"] = dict(self.statuses)
        data["reasons"] = dict(self.reasons.most_common())
        data["recent"] = list(self.recent)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        temporary.replace(self.path)


def combine(files: list[Path]) -> dict[str, Any] | None:
    """레인별 진행 상황을 하나로 더한다. 아직 아무 레인도 쓰지 않았으면 None."""
    parts = []
    for path in files:
        try:
            parts.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    if not parts:
        return None
    result: dict[str, Any] = {key: sum(part[key] for part in parts) for key in COUNT_KEYS}
    for name in ("statuses", "reasons"):
        merged: Counter[str] = Counter()
        for part in parts:
            merged.update(part[name])
        result[name] = dict(merged.most_common())
    recent = sorted((item for part in parts for item in part["recent"]), key=lambda item: item["at"])
    result["recent"] = recent[-RECENT_LIMIT:][::-1]
    return result
