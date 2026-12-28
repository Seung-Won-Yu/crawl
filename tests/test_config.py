from __future__ import annotations

import os
import unittest
from unittest import mock

from common import config, redact


class RedactTest(unittest.TestCase):
    def test_proxy_credentials(self) -> None:
        text = redact.redact("--proxy http://user:p%40ss@proxy.example:8080 --limit 1")
        self.assertEqual("--proxy http://***@proxy.example:8080 --limit 1", text)

    def test_service_key_in_error_url(self) -> None:
        text = redact.redact("404 for url: https://apis.example/a?serviceKey=abc%2Fdef%3D%3D&pageNo=1")
        self.assertEqual("404 for url: https://apis.example/a?serviceKey=***&pageNo=1", text)

    def test_plain_text_is_untouched(self) -> None:
        text = "selected 1,234 companies from https://a.example/b?page=1 (mail a@b.example)"
        self.assertEqual(text, redact.redact(text))

    def test_proxy_label(self) -> None:
        self.assertEqual("proxy.example:8080", redact.proxy_label("http://u:p@proxy.example:8080"))
        self.assertEqual("direct", redact.proxy_label(""))


class RoleSettingsTest(unittest.TestCase):
    def with_env(self, **values: str):
        return mock.patch.dict(os.environ, values, clear=True)

    def setUp(self) -> None:
        patcher = mock.patch.object(config, "load_env")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_shared_password_is_the_fallback(self) -> None:
        with self.with_env(POSTGRES_PASSWORD="shared", POSTGRES_ADMIN_PASSWORD="admin-only"):
            self.assertEqual("shared", config.role_password("crawler"))
            self.assertEqual("shared", config.role_password("uploader"))
            self.assertEqual("admin-only", config.role_password("admin"))

    def test_old_uploader_keys_still_work(self) -> None:
        with self.with_env(DB_USER="old_user", DB_PASSWORD="old", POSTGRES_PASSWORD="shared"):
            self.assertEqual(("old_user", "old"), (config.role_user("uploader"), config.role_password("uploader")))
            self.assertEqual("db_crawler", config.role_user("crawler"))

    def test_missing_values_are_explained(self) -> None:
        with self.with_env():
            with self.assertRaisesRegex(RuntimeError, "POSTGRES_PASSWORD"):
                config.role_password("crawler")
            with self.assertRaisesRegex(RuntimeError, "API_SERVICE_KEY"):
                config.service_key()


if __name__ == "__main__":
    unittest.main()
