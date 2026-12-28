"""저장소에 든 표본 화면 데이터가 지금 코드로 만든 것과 같고, 지어낸 값만 담는지 확인한다."""
from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from tests import demo_data

NAMES = ("stats", "companies", "financial-history", "pipeline-status")


class DemoData(unittest.TestCase):
    def test_up_to_date(self) -> None:
        """실패하면 화면이 받는 형식이 바뀐 것이다. python -m tests.demo_data로 다시 만든다."""
        with tempfile.TemporaryDirectory() as folder:
            demo_data.generate(Path(folder))
            for name in NAMES:
                with self.subTest(name):
                    made = json.loads((Path(folder) / f"{name}.json").read_text("utf-8"))
                    kept = json.loads((demo_data.FOLDER / f"{name}.json").read_text("utf-8"))
                    self.assertTrue(made == kept, f"demo-data/{name}.json이 지금 코드의 결과와 다릅니다")

    def test_only_invented_values(self) -> None:
        for company in json.loads((demo_data.FOLDER / "companies.json").read_text("utf-8")):
            self.assertTrue(company["company_name"].startswith("(주)표본"))
            self.assertRegex(company["id"], r"^99990000\d{5}$")
            for contact in company["contacts"]:
                if contact["type"] in ("phone_number", "fax_number"):
                    self.assertRegex(contact["value"], r"^0\d+-0\d{2}-\d{4}$")  # 배정되지 않는 국번
                else:
                    self.assertTrue(re.search(r"[@/.]\w*\.?example(/|$)", contact["value"]), contact)


if __name__ == "__main__":
    unittest.main()
