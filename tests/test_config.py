from __future__ import annotations

import os
import unittest
from unittest import mock

import run_pipeline_from_db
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

    def test_password_with_special_characters(self) -> None:
        for password in ("hid/den", "hid@den", "hid#den"):
            text = redact.redact(f"ProxyError: http://user:{password}@proxy.example:8080 연결 실패")
            self.assertEqual("ProxyError: http://***@proxy.example:8080 연결 실패", text)
            self.assertEqual("proxy.example:8080", redact.proxy_label(f"http://user:{password}@proxy.example:8080"))

    def test_malformed_proxy_is_refused_without_showing_it(self) -> None:
        for entry in ("proxy.example:8080:user:hidden", "http://proxy.example:8080:user:hidden", "http://user:hid/den@h.example:80"):
            with mock.patch.dict(os.environ, CRAWL_PROXIES=f"direct,{entry}"):
                with self.assertRaises(config.SettingError) as caught:
                    run_pipeline_from_db.lane_proxies()
            self.assertIn("2번째", str(caught.exception))
            self.assertNotIn("hid", str(caught.exception))
        good = "direct,http://user:p%40ss@proxy.example:8080,proxy.example:3128"
        with mock.patch.dict(os.environ, CRAWL_PROXIES=good):
            self.assertEqual(["", *good.split(",")[1:]], run_pipeline_from_db.lane_proxies())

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
