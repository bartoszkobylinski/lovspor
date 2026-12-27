"""Tests for scripts/ci/credential_alert.py and its workflow wiring (#1250).

The push token's expiry was announced twice by failed scheduled runs and
lapsed anyway (#1244). The alert must be one tracked issue per kind of trouble,
escalate at 30/14/7/1 days, stay quiet when nothing changed, close itself on
recovery, never authenticate with the credential it reports on, and fail the
run when it could not be delivered.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import ModuleType
from typing import Any, ClassVar
from urllib.parse import parse_qs, urlsplit

import pytest
import yaml  # type: ignore[import-untyped]

_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = _ROOT / "scripts" / "ci" / "credential_alert.py"
WORKFLOW = _ROOT / ".github" / "workflows" / "token-expiry.yml"
NAME = "LOVSPOR_CI_PUSH_TOKEN"
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
RUN_TOKEN = "run-token-abc"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("credential_alert", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


alert = _load()


def _valid(days: float) -> dict[str, Any]:
    expires = (NOW + timedelta(days=days)).isoformat()
    return {"secret": NAME, "kind": "valid", "expires": expires, "message": "m"}


class TestDesired:
    @pytest.mark.parametrize(
        ("days", "stage"),
        [
            (30, "30"),
            (29.9, "30"),
            (14, "14"),
            (10, "14"),
            (7, "7"),
            (1.5, "7"),
            (1, "1"),
            (0.2, "1"),
            (-1, "1"),
        ],
    )
    def test_the_tightest_stage_reached(self, days: float, stage: str) -> None:
        want = alert.desired(_valid(days), NOW)
        assert want.kind == "expiry"
        assert want.stage == stage

    def test_more_than_thirty_days_needs_no_alert(self) -> None:
        assert alert.desired(_valid(30.01), NOW) is None

    def test_a_token_without_expiry_needs_no_alert(self) -> None:
        assert alert.desired({"kind": "valid", "expires": None}, NOW) is None

    @pytest.mark.parametrize("kind", ["invalid", "unverifiable"])
    def test_invalid_and_unverifiable_are_their_own_kinds(self, kind: str) -> None:
        assert alert.desired({"kind": kind}, NOW) == alert.Alert(kind)

    @pytest.mark.parametrize(
        "result",
        [
            {},
            {"kind": "surprise"},
            {"kind": "valid", "expires": "not a date"},
            {"kind": "valid", "expires": 5},
        ],
    )
    def test_anything_unreadable_is_unverifiable_never_a_pass(self, result: dict[str, Any]) -> None:
        assert alert.desired(result, NOW) == alert.Alert("unverifiable")

    def test_a_missing_or_garbled_result_file_reads_as_empty(self, tmp_path: Path) -> None:
        assert alert.load_result(tmp_path / "absent.json") == {}
        garbled = tmp_path / "garbled.json"
        garbled.write_text("{not json", encoding="utf-8")
        assert alert.load_result(garbled) == {}
        listed = tmp_path / "list.json"
        listed.write_text("[1]", encoding="utf-8")
        assert alert.load_result(listed) == {}


class _GitHub(BaseHTTPRequestHandler):
    """An in-memory issues API: just the calls the alert script makes."""

    issues: ClassVar[dict[int, dict[str, Any]]] = {}
    comments: ClassVar[list[tuple[int, str]]] = []
    auth: ClassVar[list[str]] = []
    fail_writes: ClassVar[bool] = False

    def _reply(self, status: int, payload: Any) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _payload(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        loaded: dict[str, Any] = json.loads(self.rfile.read(length) or b"{}")
        return loaded

    def do_GET(self) -> None:
        type(self).auth.append(self.headers.get("Authorization", ""))
        query = parse_qs(urlsplit(self.path).query)
        page, per_page = int(query["page"][0]), int(query["per_page"][0])
        label = query["labels"][0]
        found = [
            issue
            for issue in sorted(type(self).issues.values(), key=lambda i: i["number"])
            if issue["state"] == "open" and label in issue["labels"]
        ]
        self._reply(200, found[(page - 1) * per_page : page * per_page])

    def do_POST(self) -> None:
        type(self).auth.append(self.headers.get("Authorization", ""))
        if type(self).fail_writes:
            self._reply(500, {"message": "boom"})
            return
        payload = self._payload()
        path = urlsplit(self.path).path
        if path.endswith("/comments"):
            type(self).comments.append((int(path.split("/")[-2]), payload["body"]))
            self._reply(201, {})
            return
        number = max(type(self).issues, default=0) + 1
        type(self).issues[number] = {"number": number, "state": "open", **payload}
        self._reply(201, type(self).issues[number])

    def do_PATCH(self) -> None:
        type(self).auth.append(self.headers.get("Authorization", ""))
        number = int(urlsplit(self.path).path.split("/")[-1])
        type(self).issues[number].update(self._payload())
        self._reply(200, type(self).issues[number])

    def log_message(self, format: str, *args: Any) -> None:
        return


@pytest.fixture
def api() -> Iterator[str]:
    _GitHub.issues, _GitHub.comments, _GitHub.auth, _GitHub.fail_writes = {}, [], [], False
    server = HTTPServer(("127.0.0.1", 0), _GitHub)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def _run(api: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, result: Any) -> int:
    path = tmp_path / "result.json"
    if result is None:
        path.unlink(missing_ok=True)
    else:
        path.write_text(json.dumps(result), encoding="utf-8")
    monkeypatch.setenv("GH_TOKEN", RUN_TOKEN)
    monkeypatch.setenv(NAME, "monitored-secret-value")
    argv = [
        "--result",
        str(path),
        "--secret",
        NAME,
        "--repo",
        "o/r",
        "--run-url",
        "https://example.invalid/run/1",
        "--api-url",
        api,
    ]
    code: int = alert.main(argv)
    return code


def _expiring(days: float) -> dict[str, Any]:
    expires = (datetime.now(UTC) + timedelta(days=days)).isoformat()
    return {"secret": NAME, "kind": "valid", "expires": expires, "message": "expires soon"}


def _open() -> list[dict[str, Any]]:
    return [issue for issue in _GitHub.issues.values() if issue["state"] == "open"]


class TestDelivery:
    def test_invalid_utf8_result_files_an_unverifiable_issue(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        result = tmp_path / "result.json"
        result.write_bytes(b"\xff")
        monkeypatch.setenv("GH_TOKEN", RUN_TOKEN)
        calls: list[tuple[str, str, Any]] = []

        def call(_self: Any, method: str, path: str, body: Any = None) -> Any:
            calls.append((method, path, body))
            return [] if method == "GET" else {"number": 1}

        monkeypatch.setattr(alert.GitHub, "call", call)
        assert alert.main(["--result", str(result), "--secret", NAME, "--repo", "o/r"]) == 0
        (_, path, issue) = calls[-1]
        assert path == "/issues"
        assert issue["title"] == f"credential: {NAME} could not be checked"
        assert "not a pass" in issue["body"]

    def test_an_expiring_token_opens_one_actionable_issue(
        self, api: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        assert _run(api, tmp_path, monkeypatch, _expiring(20)) == 0
        (issue,) = _open()
        assert issue["labels"] == ["agentic-ci"]
        assert issue["title"].startswith(f"credential: {NAME} expires within 30 day(s) (")
        assert f"<!-- credential-alert secret={NAME} kind=expiry stage=30 " in issue["body"]
        assert f"gh secret set {NAME} --repo o/r" in issue["body"]
        assert "gh workflow run token-expiry.yml --repo o/r" in issue["body"]
        assert "https://example.invalid/run/1" in issue["body"]

    def test_authenticates_with_the_run_token_never_the_monitored_one(
        self, api: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _run(api, tmp_path, monkeypatch, {"secret": NAME, "kind": "invalid", "message": "401"})
        assert _GitHub.auth
        assert set(_GitHub.auth) == {f"Bearer {RUN_TOKEN}"}
        assert all("monitored-secret-value" not in i["body"] for i in _GitHub.issues.values())

    def test_the_same_stage_twice_is_one_issue_and_no_comment(
        self, api: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        result = _expiring(10)
        _run(api, tmp_path, monkeypatch, result)
        before = json.dumps(_GitHub.issues, sort_keys=True)
        assert _run(api, tmp_path, monkeypatch, result) == 0
        assert json.dumps(_GitHub.issues, sort_keys=True) == before
        assert _GitHub.comments == []

    @pytest.mark.parametrize(
        ("first", "then", "stage"), [(20, 10, "14"), (10, 5, "7"), (5, 0.5, "1")]
    )
    def test_a_closer_deadline_escalates_the_same_issue(
        self,
        api: str,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        first: float,
        then: float,
        stage: str,
    ) -> None:
        # Same instant for both runs, so only the stage differs.
        result = _valid(30)
        expires = datetime.fromisoformat(result["expires"])
        monkeypatch.setattr(alert, "datetime", _FrozenDatetime(expires - timedelta(days=first)))
        _run(api, tmp_path, monkeypatch, result)
        monkeypatch.setattr(alert, "datetime", _FrozenDatetime(expires - timedelta(days=then)))
        assert _run(api, tmp_path, monkeypatch, result) == 0
        (issue,) = _open()
        assert issue["number"] == 1
        assert f"expires within {stage} day(s)" in issue["title"]
        ((number, text),) = _GitHub.comments
        assert number == 1
        assert text.startswith(f"Escalated: credential: {NAME} expires within {stage} day(s)")

    def test_a_new_date_updates_rather_than_escalates(
        self, api: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _run(api, tmp_path, monkeypatch, _expiring(5))
        assert _run(api, tmp_path, monkeypatch, _expiring(25)) == 0
        (issue,) = _open()
        assert "expires within 30 day(s)" in issue["title"]
        ((_, text),) = _GitHub.comments
        assert text.startswith("Updated: ")

    def test_a_rejected_token_is_a_separate_issue_that_supersedes_expiry(
        self, api: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _run(api, tmp_path, monkeypatch, _expiring(1))
        result = {"secret": NAME, "kind": "invalid", "message": "rejected (HTTP 401)"}
        assert _run(api, tmp_path, monkeypatch, result) == 0
        (issue,) = _open()
        assert issue["number"] == 2
        assert (
            issue["title"] == f"credential: {NAME} is rejected by GitHub; CI runs that use it fail"
        )
        assert "rejected (HTTP 401)" in issue["body"]
        assert _GitHub.issues[1]["state"] == "closed"
        assert (1, "Superseded by #2.\n\nRun: https://example.invalid/run/1") in _GitHub.comments

    @pytest.mark.parametrize(
        "result", [None, {"secret": NAME, "kind": "unverifiable", "message": "HTTP 502"}]
    )
    def test_no_verdict_is_an_unverifiable_issue(
        self, api: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, result: Any
    ) -> None:
        assert _run(api, tmp_path, monkeypatch, result) == 0
        (issue,) = _open()
        assert issue["title"] == f"credential: {NAME} could not be checked"
        assert "not a pass" in issue["body"]

    def test_a_result_about_another_secret_is_no_verdict(
        self, api: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _run(api, tmp_path, monkeypatch, {"secret": "OTHER", "kind": "valid", "expires": None})
        (issue,) = _open()
        assert "could not be checked" in issue["title"]

    @pytest.mark.parametrize(
        "result", [_valid(400), {"secret": NAME, "kind": "valid", "expires": None}]
    )
    def test_recovery_closes_every_open_alert(
        self, api: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, result: dict[str, Any]
    ) -> None:
        _run(api, tmp_path, monkeypatch, _expiring(3))
        _run(api, tmp_path, monkeypatch, {"secret": NAME, "kind": "invalid", "message": "x"})
        assert _run(api, tmp_path, monkeypatch, result) == 0
        assert _open() == []
        assert _GitHub.comments[-1][1].startswith(f"Resolved: the check now passes for `{NAME}`.")

    def test_nothing_wrong_and_nothing_open_writes_nothing(
        self, api: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        assert _run(api, tmp_path, monkeypatch, _valid(400)) == 0
        assert _GitHub.issues == {}
        assert _GitHub.comments == []

    def test_ignores_other_secrets_pull_requests_and_unmarked_issues(
        self, api: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        other = "<!-- credential-alert secret=OTHER kind=invalid stage=- expires=- -->"
        mine = f"<!-- credential-alert secret={NAME} kind=invalid stage=- expires=- -->"
        _GitHub.issues = {
            1: {"number": 1, "state": "open", "labels": ["agentic-ci"], "body": other},
            2: {
                "number": 2,
                "state": "open",
                "labels": ["agentic-ci"],
                "body": mine,
                "pull_request": {},
            },
            3: {"number": 3, "state": "open", "labels": ["agentic-ci"], "body": None},
        }
        assert _run(api, tmp_path, monkeypatch, _valid(400)) == 0
        assert [i["state"] for i in _GitHub.issues.values()] == ["open", "open", "open"]

    def test_reads_every_page_of_open_issues(
        self, api: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        mine = f"<!-- credential-alert secret={NAME} kind=invalid stage=- expires=- -->"
        _GitHub.issues = {
            n: {"number": n, "state": "open", "labels": ["agentic-ci"], "body": "x"}
            for n in range(1, 151)
        }
        _GitHub.issues[150]["body"] = mine
        assert _run(api, tmp_path, monkeypatch, _valid(400)) == 0
        assert _GitHub.issues[150]["state"] == "closed"


class TestTheAppKeyWording:
    """#1254: the CI push App's key is rotated by policy, not renewed like a PAT."""

    def _app_key(self, api: str, tmp_path: Path, result: dict[str, Any]) -> int:
        path = tmp_path / "result.json"
        path.write_text(json.dumps(result), encoding="utf-8")
        secret = "LOVSPOR_CI_APP_PRIVATE_KEY"
        argv = [
            "--result",
            str(path),
            "--secret",
            secret,
            "--credential",
            "app-key",
            "--repo",
            "o/r",
            "--run-url",
            "https://example.invalid/run/1",
            "--api-url",
            api,
        ]
        code: int = alert.main(argv)
        return code

    def test_a_due_rotation_names_the_rotation_steps(
        self, api: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("GH_TOKEN", RUN_TOKEN)
        expires = (datetime.now(UTC) + timedelta(days=12)).isoformat()
        result = {
            "secret": "LOVSPOR_CI_APP_PRIVATE_KEY",
            "kind": "valid",
            "expires": expires,
            "message": "due",
        }
        assert self._app_key(api, tmp_path, result) == 0
        (issue,) = _open()
        assert issue["title"].startswith(
            "credential: LOVSPOR_CI_APP_PRIVATE_KEY is due for rotation within 14 day(s) ("
        )
        assert "https://github.com/settings/apps/lovspor-ci-push" in issue["body"]
        assert "gh variable set LOVSPOR_CI_APP_KEY_ROTATED_AT --repo o/r" in issue["body"]
        assert "delete the old key" in issue["body"]
        assert "personal-access-tokens" not in issue["body"]

    def test_a_pat_keeps_the_pat_wording(
        self, api: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        assert _run(api, tmp_path, monkeypatch, _expiring(12)) == 0
        (issue,) = _open()
        assert f"credential: {NAME} expires within 14 day(s)" in issue["title"]
        assert "personal-access-tokens" in issue["body"]
        assert "lovspor-ci-push" not in issue["body"]

    def test_refuses_an_unknown_credential_kind(self, tmp_path: Path) -> None:
        with pytest.raises(SystemExit):
            alert.main(
                [
                    "--result",
                    str(tmp_path / "r.json"),
                    "--secret",
                    "X",
                    "--repo",
                    "o/r",
                    "--credential",
                    "ssh-key",
                ]
            )


class TestDeliveryFailure:
    def test_a_refused_write_fails_the_run_with_an_error(
        self,
        api: str,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        _GitHub.fail_writes = True
        assert _run(api, tmp_path, monkeypatch, _expiring(5)) == 2
        out = capsys.readouterr().out
        assert out.startswith(
            "::error::the credential alert was not delivered: POST /issues answered HTTP 500"
        )
        assert RUN_TOKEN not in out

    def test_an_unreachable_api_fails_the_run(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        server = HTTPServer(("127.0.0.1", 0), _GitHub)
        port = server.server_address[1]
        server.server_close()
        assert _run(f"http://127.0.0.1:{port}", tmp_path, monkeypatch, _expiring(5)) == 2
        assert (
            "::error::the credential alert was not delivered: GET /issues"
            in capsys.readouterr().out
        )

    def test_refuses_a_non_http_api_url(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        with pytest.raises(SystemExit, match="must be an http"):
            _run("file:///etc/passwd", tmp_path, monkeypatch, _expiring(5))


class _FrozenDatetime:
    """Stands in for `datetime` in the script so `now()` is a chosen instant."""

    def __init__(self, now: datetime) -> None:
        self._now = now

    def now(self, tz: Any = None) -> datetime:
        return self._now

    def fromisoformat(self, value: str) -> datetime:
        return datetime.fromisoformat(value)


class TestWorkflow:
    def _job(self) -> dict[str, Any]:
        loaded: dict[str, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        job: dict[str, Any] = loaded["jobs"]["push-token"]
        return job

    def _step(self, needle: str) -> dict[str, Any]:
        return next(s for s in self._job()["steps"] if needle in s.get("run", ""))

    def test_the_job_may_write_issues_and_nothing_else(self) -> None:
        assert self._job()["permissions"] == {"contents": "read", "issues": "write"}

    def test_the_alert_step_never_sees_the_monitored_secret(self) -> None:
        step = self._step("credential_alert.py")
        assert step["if"] == "always()"
        assert step["env"] == {"GH_TOKEN": "${{ secrets.GITHUB_TOKEN }}"}
        assert "LOVSPOR_CI_PUSH_TOKEN }}" not in json.dumps(step)
        assert '--result "$RUNNER_TEMP/token-check.json"' in step["run"]
        assert f"--secret {NAME}" in step["run"]
        # A head without the script is a failed delivery, never a quiet skip.
        assert "if [ -x scripts/ci/credential_alert.py ]; then" in step["run"]
        assert 'else\n  echo "::error::scripts/ci/credential_alert.py is missing' in step["run"]
        assert step["run"].rstrip().endswith("exit 1\nfi")

    def test_the_check_hands_its_result_over_and_still_fails_the_run(self) -> None:
        check = self._step("token_expiry.py")
        assert check["id"] == "check"
        assert check["continue-on-error"] is True
        assert '--json-out "$RUNNER_TEMP/token-check.json"' in check["run"]
        steps = self._job()["steps"]
        assert steps[-1]["if"] == "steps.check.outcome == 'failure'"
        assert "exit 1" in steps[-1]["run"]
        names = [s.get("name") for s in steps]
        assert names.index("File, escalate or close the credential issue") < len(steps) - 1
