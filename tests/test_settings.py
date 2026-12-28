"""연결 설정(.env 저장, DB·키 확인)과 자료 준비 단계. 실제 .env와 운영 DB, 실제 API는 쓰지 않는다."""
from __future__ import annotations

import io
import json
import os
import stat
import sys
import tempfile
import time
import unittest
from contextlib import closing, redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock

import psycopg2
import requests
from fastapi.testclient import TestClient

import dashboard_api
from ax_db_updater import public_api
from common import config
from dashboard import prepare, settings
from dashboard.pipeline_control import PipelineControl, PipelineError
from tests.support import db, pg
from tests.support.processes import left_behind, wait_until_closed

NAMES = ("HOST", "PORT", "DB", "PASSWORD", "ADMIN_PASSWORD", "UPLOADER_PASSWORD", "CRAWLER_PASSWORD")
OURS = {*(f"POSTGRES_{name}" for name in NAMES), "DB_HOST", "DB_PORT", "DB_NAME", "DB_PASSWORD", "API_SERVICE_KEY"}


def clean_environment() -> dict[str, str]:
    return {name: value for name, value in os.environ.items() if name not in OURS}


def local_client(**headers: str) -> TestClient:
    return TestClient(
        dashboard_api.app, client=("127.0.0.1", 50000), headers={"host": "127.0.0.1:8000", **headers},
        raise_server_exceptions=False,
    )


class EnvFileCase(unittest.TestCase):
    """임시 .env만 보게 한다."""

    environment: dict[str, str] = {}

    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.folder / ".env"
        self.old_path = self.folder / "old.env"
        self.enterContext(mock.patch.object(config, "ENV_PATH", self.path))
        self.enterContext(mock.patch.object(config, "OLD_ENV_PATH", self.old_path))
        self.enterContext(mock.patch.dict(os.environ, {**clean_environment(), **self.environment}, clear=True))


class SaveTest(EnvFileCase):
    def assert_private(self) -> None:
        if sys.platform != "win32":  # Windows에는 이런 권한 숫자가 없다
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    def test_keeps_other_lines_and_applies_at_once(self) -> None:
        self.path.write_text("# 내 메모\nCRAWL_PROXIES=direct\nPOSTGRES_PASSWORD=old\n", encoding="utf-8")
        settings.save({"password": r" p'a\s #1 ", "api_key": "abc%2Bdef%3D%3D", "host": "", "port": "5433"})
        text = self.path.read_text(encoding="utf-8")
        self.assertIn("# 내 메모\nCRAWL_PROXIES=direct\n", text)
        self.assertNotIn("old", text)
        self.assertNotIn("POSTGRES_HOST", text, "비운 칸은 적지 않는다")
        self.assertEqual(config.role_password("crawler"), r"p'a\s #1")
        # 서버를 다시 켠 것과 같은 상황
        for name in OURS:
            os.environ.pop(name, None)
        self.assertEqual(config.role_password("crawler"), r"p'a\s #1")
        self.assertEqual((config.database_address(), config.service_key()), (("127.0.0.1", "5433"), "abc+def=="))
        self.assert_private()

    def test_first_save_starts_from_the_example(self) -> None:
        settings.save({"password": "word"})
        text = self.path.read_text(encoding="utf-8")
        self.assertIn("POSTGRES_PASSWORD='word'", text)
        self.assertIn("CRAWL_BROWSER_PATH", text)
        self.assert_private()

    def test_first_save_keeps_values_from_the_old_file(self) -> None:
        self.old_path.write_text("API_SERVICE_KEY=old-key\n", encoding="utf-8")
        settings.save({"password": "word"})
        for name in OURS:  # 서버를 다시 켠 상황
            os.environ.pop(name, None)
        self.assertEqual((config.service_key(), config.role_password("admin")), ("old-key", "word"))

    def test_same_values_do_not_touch_the_file(self) -> None:
        settings.save({"host": "127.0.0.1", "port": "5432", "database": "ax_consult"})
        self.assertFalse(self.path.exists())

    def test_bad_values_are_refused_before_writing(self) -> None:
        cases = {
            "port": ("0", "70000", "오천"), "host": ("http://db", "db 1", "db/x"),
            "password": ("a\nPOSTGRES_HOST=x", "${HOME}"),
        }
        for field, values in cases.items():
            for value in values:
                with self.subTest(field=field, value=value), self.assertRaises(config.SettingError):
                    settings.save({"api_key": "good", field: value})
        self.assertFalse(self.path.exists())


class ApiTest(EnvFileCase):
    environment = {"POSTGRES_PASSWORD": "hidden-word", "API_SERVICE_KEY": "hidden-key"}

    def test_secrets_are_never_sent_back(self) -> None:
        client = local_client()
        bodies = [
            client.get("/api/settings").text,
            client.post("/api/settings", json={"password": "hidden-word2", "api_key": "hidden-key2"}).text,
            client.post("/api/settings", json={"password": "hidden\nword"}).text,
        ]
        for body in bodies:
            self.assertNotIn("hidden", body)
        self.assertEqual(json.loads(bodies[1])["password_set"], True)
        self.assertIn("hidden-word2", self.path.read_text(encoding="utf-8"))

    def test_only_this_computer_even_when_remote_control_is_open(self) -> None:
        os.environ["DASHBOARD_ALLOW_REMOTE_PIPELINE"] = "1"
        remote = TestClient(dashboard_api.app, client=("192.168.0.20", 1), headers={"host": "192.168.0.10:8000"})
        for client in (remote, local_client(origin="https://evil.example"), local_client(host="pyxis.example")):
            for method, path in (
                ("GET", "settings"), ("POST", "settings"), ("GET", "settings/database"),
                ("POST", "settings/check-key"), ("GET", "prepare/status"), ("POST", "prepare/run"),
                ("POST", "prepare/stop"),
            ):
                with self.subTest(path=path):
                    response = client.request(method, f"/api/{path}", json={"password": "x", "step": "database"})
                    self.assertEqual(response.status_code, 403)
        self.assertFalse(self.path.exists())

    def test_unknown_step(self) -> None:
        self.assertEqual(local_client().post("/api/prepare/run", json={"step": "drop"}).status_code, 422)


class KeyCheckTest(EnvFileCase):
    environment = {"API_SERVICE_KEY": "hidden-key"}

    def check(self, answer: Any) -> list[dict[str, Any]]:
        with (
            mock.patch.object(public_api.requests, "get", side_effect=answer) as get,
            mock.patch.object(public_api.requests, "post", side_effect=answer) as post,
        ):
            result = settings.check_api_key()
        self.assertEqual((get.call_count, post.call_count), (2, 1), "확인은 자료마다 요청 한 건이다")
        self.assertNotIn("hidden-key", json.dumps(result))
        return result

    @staticmethod
    def answer(status: int, body: str) -> Any:
        def respond(url: str, **_: Any) -> requests.Response:
            response = requests.Response()
            response.status_code, response._content = status, body.encode()
            response.url = f"{url}?serviceKey=hidden-key"
            return response

        return respond

    def test_working_key(self) -> None:
        page = {"response": {"header": {"resultCode": "00"}, "body": {"totalCount": 9, "items": {"item": [{"crno": "1"}]}}}}
        body = json.dumps({**page, "data": [{"b_no": "0000000000", "b_stt": ""}]})
        self.assertEqual([item["ok"] for item in self.check(self.answer(200, body))], [True] * 3)

    def test_reasons_become_next_steps(self) -> None:
        def portal(name: str) -> str:
            return f"<OpenAPI_ServiceResponse><cmmMsgHeader><returnAuthMsg>{name}</returnAuthMsg></cmmMsgHeader></OpenAPI_ServiceResponse>"

        cases = (
            (200, portal("SERVICE_KEY_IS_NOT_REGISTERED_ERROR"), "등록되지 않은 키"),
            (401, "Unauthorized", "등록되지 않은 키"),
            (200, portal("SERVICE_ACCESS_DENIED_ERROR"), "활용신청"),
            (403, "Forbidden", "활용신청"),
            (200, portal("LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR"), "요청 수를 다"),
            (200, portal("DEADLINE_HAS_EXPIRED_ERROR"), "기간이 끝난"),
            (500, "", "확인하지 못했습니다"),
        )
        for status, body, expected in cases:
            with self.subTest(body=body, status=status):
                for item in self.check(self.answer(status, body)):
                    self.assertFalse(item["ok"])
                    self.assertIn(expected, item["message"])

    def test_no_connection(self) -> None:
        def fail(url: str, **_: Any) -> None:
            raise requests.ConnectionError(f"Max retries exceeded with url: {url}?serviceKey=hidden-key")

        self.assertIn("인터넷 연결", self.check(fail)[0]["message"])

    def test_missing_key(self) -> None:
        del os.environ["API_SERVICE_KEY"]
        response = local_client().post("/api/settings/check-key")
        self.assertEqual((response.status_code, response.json()["detail"]), (400, "먼저 API 키를 입력하세요"))


class DatabaseCheckTest(EnvFileCase):
    @property
    def environment(self) -> dict[str, str]:  # type: ignore[override]
        return pg.environment()

    def state(self, **changes: str) -> dict[str, Any]:
        with mock.patch.dict(os.environ, changes):
            result = settings.check_database()
        self.assertNotIn(pg.PASSWORD, json.dumps(result, ensure_ascii=False))
        return result

    def test_each_situation_names_the_next_step(self) -> None:
        db.reset()
        ready = self.state()
        self.assertEqual((ready["state"], ready["counts"]["contacts"]), ("ready", {"count": 0, "date": ""}))
        self.assertEqual(self.state(POSTGRES_PORT="1")["state"], "unreachable")
        self.assertEqual(self.state(POSTGRES_PASSWORD="", DB_PASSWORD="")["state"], "no_password")
        refused = self.state(POSTGRES_PASSWORD="wrong", DB_PASSWORD="wrong")
        self.assertEqual((refused["state"], "password" in refused["detail"]), ("refused", True))
        self.assertEqual(self.state(POSTGRES_DB="not_yet")["state"], "not_prepared")
        accounts = self.state(DB_PASSWORD="old-word")
        self.assertEqual(accounts["state"], "accounts")
        self.assertIn("자료 갱신 계정(db_uploader)", accounts["message"])
        self.assertNotIn("db_crawler", accounts["message"])
        admin = self.state(POSTGRES_ADMIN_PASSWORD="wrong")
        self.assertEqual(admin["state"], "ready")
        self.assertFalse(admin["admin_ok"])
        self.assertIn("관리 계정(postgres)", admin["message"])
        self.assertIn("POSTGRES_ADMIN_PASSWORD 값을 씁니다", admin["message"])

        with closing(db.connect_admin()) as connection, connection, connection.cursor() as cursor:
            cursor.execute("DROP TABLE company_facets")
        missing = self.state()
        self.assertEqual((missing["state"], missing["detail"]), ("not_prepared", "없는 테이블: company_facets"))

    def test_korean_windows_refusal_is_readable(self) -> None:
        reason = '치명적오류:  사용자 "postgres"의 password 인증을 실패했습니다'.encode("cp949")
        error = UnicodeDecodeError("utf-8", reason, 0, 1, "invalid start byte")
        with mock.patch.object(config.psycopg2, "connect", side_effect=error):
            with self.assertRaisesRegex(psycopg2.OperationalError, "인증을 실패"):
                config.connect("admin", application_name="test")


class PrepareTest(EnvFileCase):
    @property
    def environment(self) -> dict[str, str]:  # type: ignore[override]
        return pg.environment()

    def setUp(self) -> None:
        super().setUp()
        self.control = PipelineControl(self.folder / "runs")

    def wait(self) -> dict[str, Any]:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            current = self.control.status("prepare")["current"]
            if current and not current["running"]:
                wait_until_closed(self.control)
                return current
            time.sleep(0.05)
        self.fail("끝나지 않음")

    def past_run(self, name: str, **fields: Any) -> None:
        folder = self.folder / "runs" / name
        folder.mkdir(parents=True)
        (folder / "state.json").write_text(json.dumps({"kind": "prepare", "label": "", **fields}), encoding="utf-8")

    def test_database_step_builds_an_empty_server(self) -> None:
        with closing(db._connect("postgres", "postgres")) as connection:
            connection.autocommit = True
            connection.cursor().execute(f"DROP DATABASE IF EXISTS {db.DATABASE} WITH (FORCE)")
        self.assertEqual(settings.check_database()["state"], "not_prepared")
        self.control.prepare("database")
        with self.assertRaisesRegex(PipelineError, r"자료 준비\(DB 준비\)"):
            self.control.start(limit=1, skip_existing=True, dry_run=True)
        current = self.wait()
        self.assertEqual((current["phase"], current["completed"], current["error"]), ("done", 2, None))
        self.assertEqual(settings.check_database()["state"], "ready")
        self.assertIsNone(self.control.status()["current"], "자료 준비는 수집 기록에 섞이지 않는다")

    def test_passwords_change_only_when_asked(self) -> None:
        db.reset()
        self.enterContext(mock.patch.dict(os.environ, POSTGRES_UPLOADER_PASSWORD="new-word"))
        self.addCleanup(db.reset)
        self.control.prepare("database")
        self.assertEqual((self.wait()["phase"], settings.check_database()["state"]), ("done", "accounts"))
        time.sleep(1.1)  # 실행 폴더 이름은 초 단위다
        self.control.prepare("database", reset_passwords=True)
        self.assertEqual((self.wait()["phase"], settings.check_database()["state"]), ("done", "ready"))
        os.environ["POSTGRES_UPLOADER_PASSWORD"] = pg.PASSWORD
        with closing(db.connect_admin()) as connection, connection, connection.cursor() as cursor:
            cursor.execute("ALTER ROLE db_uploader PASSWORD %s", (pg.PASSWORD,))

    def test_missing_key_is_the_reason_shown(self) -> None:
        self.control.prepare("companies")
        current = self.wait()
        self.assertEqual(current["phase"], "failed")
        self.assertTrue(current["error"].startswith("공공데이터포털 키가 없습니다"), current["error"])

    def test_stop_leaves_nothing_running(self) -> None:
        nowhere = "http://127.0.0.1:1"  # 공공 API로 나가지 않고 접속 실패를 되풀이한다
        self.enterContext(mock.patch.dict(os.environ, API_SERVICE_KEY="sample", HTTPS_PROXY=nowhere, HTTP_PROXY=nowhere))
        db.reset()
        run_id = self.control.prepare("companies")
        deadline = time.monotonic() + 15
        while "다시 시도합니다" not in self.control.log_tail(run_id) and time.monotonic() < deadline:
            time.sleep(0.05)
        with self.assertRaisesRegex(PipelineError, "돌고 있는 작업이 없습니다"):
            self.control.stop()  # 수집 화면의 중지 버튼은 자료 준비를 멈추지 않는다
        self.control.stop("prepare")
        current = self.wait()
        self.assertEqual(current["phase"], "stopped")
        self.assertEqual(left_behind(current["pid"]), [], "하위 프로그램이 남아 있으면 안 된다")

    def test_resume_skips_what_finished_recently(self) -> None:
        def ago(**delta: int) -> str:
            return (datetime.now() - timedelta(**delta)).isoformat(timespec="seconds")

        def skips() -> dict[str, int]:
            return {name: step["skip"] for name, step in self.control.steps().items()}

        here = {"database": config.database_label()}
        self.past_run("1", **here, step="companies", phase="failed", completed=2, started_at=ago(hours=3), finished_at=ago(hours=2))
        self.past_run("2", **here, step="finance", phase="stopped", completed=1, started_at=ago(days=3), finished_at=ago(days=2))
        self.past_run("3", **here, step="database", phase="done", completed=2, started_at=ago(hours=4), finished_at=ago(hours=4))
        self.assertEqual(skips(), {"database": 0, "companies": 2, "finance": 0})
        with mock.patch.dict(os.environ, POSTGRES_DB="another"):
            self.assertEqual(skips()["companies"], 0, "다른 DB에는 받아 둔 것이 없다")
        self.past_run("4", **here, step="database", phase="failed", completed=1, started_at=ago(hours=1), finished_at=ago(hours=1))
        self.assertEqual(skips(), {"database": 0, "companies": 0, "finance": 0}, "DB를 다시 만들었으면 처음부터")
        self.past_run("5", **here, step="companies", phase="stopped", completed=1, started_at=ago(minutes=9), finished_at=ago(minutes=8))
        self.assertEqual(skips()["companies"], 1)
        self.past_run("6", **here, step="companies", phase="done", completed=3, started_at=ago(minutes=5), finished_at=ago(minutes=4))
        self.assertEqual(skips()["companies"], 0)

    def run_step(self, *commands: str, skip: int = 0) -> tuple[int, dict[str, Any], str]:
        step = prepare.Step("시험", tuple((f"{index}번", ("-c", code)) for index, code in enumerate(commands, 1)))
        root = self.folder / "direct"
        arguments = ["prepare", "database", "--skip", str(skip), "--run-id", "x", "--run-root", str(root)]
        with (
            mock.patch.dict(prepare.STEPS, database=step), mock.patch.object(sys, "argv", arguments),
            mock.patch("common.stopping.listen"), redirect_stdout(io.StringIO()),
        ):
            code = prepare.main()
        state = json.loads((root / "x" / "state.json").read_text(encoding="utf-8"))
        return code, state, (root / "x" / "pipeline.log").read_text(encoding="utf-8")

    def test_failure_stops_there_and_explains(self) -> None:
        fail = "print('진행: 받기 1,200/2,400쪽', flush=True); import time; time.sleep(2.5); raise ValueError('자리가 없습니다')"
        code, state, log = self.run_step("print('하나')", fail, "print('셋')")
        self.assertEqual((code, state["phase"], state["completed"]), (1, "failed", 1))
        self.assertEqual((state["part"], state["error"]), ("2번", "자리가 없습니다"))
        self.assertEqual(state["progress"], {"label": "받기", "done": 1200, "total": 2400})
        self.assertIn("하나", log)
        self.assertNotIn("셋", log)

    def test_resume_runs_the_rest(self) -> None:
        code, state, log = self.run_step("print('하나')", "print('둘')", skip=1)
        self.assertEqual((code, state["phase"], state["completed"]), (0, "done", 2))
        self.assertNotIn("하나\n", log)
        self.assertIn("둘\n", log)


if __name__ == "__main__":
    unittest.main()
