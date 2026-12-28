"""기준 출력(tests/golden/*.json) 비교.

규칙을 일부러 바꿨을 때만 `UPDATE_GOLDEN=1 python -m unittest`로 다시 만들고,
달라진 줄을 git diff로 확인한 뒤 커밋한다.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

GOLDEN_DIR = Path(__file__).resolve().parent.parent / "golden"


def check(case: Any, name: str, actual: Any) -> None:
    path = GOLDEN_DIR / f"{name}.json"
    if os.getenv("UPDATE_GOLDEN") == "1":
        path.write_text(json.dumps(actual, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    expected = json.loads(path.read_text(encoding="utf-8"))
    case.maxDiff = None
    case.assertEqual(expected, json.loads(json.dumps(actual, ensure_ascii=False)))
