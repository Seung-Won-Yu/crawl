"""DB 없이 볼 수 있는 화면(정적 빌드)용 데이터를 파일로 내보낸다.

  python -m dashboard.static_export        # dashboard_src/public/static-data/ 에 저장
  cd dashboard_src && npm run build:static

실제 기업의 연락처가 그대로 들어간다. 이 파일이나 빌드 결과를 공개된 곳에 올리지 말 것.
"""

from __future__ import annotations

import argparse
import json
from contextlib import closing
from pathlib import Path
from typing import Any

from common import config

from . import queries

DEFAULT_FOLDER = config.PROJECT_ROOT / "dashboard_src" / "public" / "static-data"
MAX_COMPANIES = 50_000  # 브라우저가 한 번에 받는 파일이라 이보다 많으면 열리지 않는다


def export(connection: Any, folder: Path) -> int:
    stats = queries.stats(connection)
    if stats["total"] > MAX_COMPANIES:
        raise SystemExit(
            f"기업이 {stats['total']:,}개라 정적 화면으로 만들 수 없습니다 (최대 {MAX_COMPANIES:,}개). "
            "dashboard_api로 띄우세요."
        )
    companies = list(queries.every_company(connection))
    history = {
        company["id"]: queries.financial_history(connection, company["id"])
        for company in companies
        if company["financials"]
    }
    folder.mkdir(parents=True, exist_ok=True)
    for name, value in {"stats": stats, "companies": companies, "financial-history": history}.items():
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        (folder / f"{name}.json").write_text(text + "\n", encoding="utf-8")
    return len(companies)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_FOLDER)
    args = parser.parse_args()
    with closing(config.connect("crawler", application_name="pyxis_export", readonly=True)) as connection:
        count = export(connection, args.output)
    print(f"{count:,}개 기업을 {args.output}에 저장했습니다. 실제 연락처가 들어 있으니 공개하지 마세요.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
