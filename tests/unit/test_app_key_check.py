"""Tests for scripts/ci/app_key_check.py (#1254).

The CI push App's key has no expiry of its own; the owner's policy rotates it
every 90 days from the date recorded in LOVSPOR_CI_APP_KEY_ROTATED_AT. The
check must also prove the key works and that the App reaches `lovspor` only,
and must never read "cannot tell" as a pass.
"""

from __future__ import annotations

import argparse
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

_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = _ROOT / "scripts" / "ci" / "app_key_check.py"
NAME = "LOVSPOR_CI_APP_PRIVATE_KEY"
REPO = "bartoszkobylinski/lovspor"
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
FAKE_TOKEN = "ghs_abc"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("app_key_check", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


check = _load()


def _args(policy_days: int = 90, warn_days: int = 14) -> argparse.Namespace:
    return argparse.Namespace(name=NAME, repo=REPO, policy_days=policy_days, warn_days=warn_days)


def _ok() -> Any:
    return check.Answer(200, (REPO,))


class TestDeadline:
    def test_is_the_rotation_date_plus_the_policy_at_utc_midnight(self) -> None:
        assert check.deadline("2026-12-10", 90) == datetime(2027, 3, 10, tzinfo=UTC)

    @pytest.mark.parametrize("value", ["", "soon", "2026-13-01", "10.12.2026"])
    def test_an_unreadable_date_has_no_deadline(self, value: str) -> None:
        assert check.deadline(value, 90) is None


class TestJudge:
    def test_a_fresh_key_passes_and_names_its_due_date(self) -> None:
        result = check.judge(_ok(), "2026-12-10", NOW, _args())
        assert result.kind == "valid"
        assert result.ok
        assert result.expires == "2027-03-10T00:00:00+00:00"
        assert result.message.startswith(f"{NAME} is due for rotation 2027-03-10 (")

    def test_inside_the_warning_window_fails_but_stays_valid(self) -> None:
        rotated = (NOW - timedelta(days=80)).date().isoformat()
        result = check.judge(_ok(), rotated, NOW, _args())
        assert result.kind == "valid"
        assert not result.ok
        assert result.message.endswith("; rotate it")

    @pytest.mark.parametrize(
        ("seconds_before_due", "ok"), [(14 * 86400, False), (14 * 86400 + 1, True)]
    )
    def test_warning_window_boundary(self, seconds_before_due: int, ok: bool) -> None:
        due = datetime(2027, 3, 10, tzinfo=UTC)
        result = check.judge(
            _ok(), "2026-12-10", due - timedelta(seconds=seconds_before_due), _args()
        )
        assert (result.kind, result.ok, result.expires) == ("valid", ok, due.isoformat())

    def test_an_overdue_key_is_still_reported_as_due_not_as_rejected(self) -> None:
        rotated = (NOW - timedelta(days=120)).date().isoformat()
        result = check.judge(_ok(), rotated, NOW, _args())
        assert (result.kind, result.ok) == ("valid", False)

    def test_no_minted_token_is_invalid(self) -> None:
        result = check.judge(None, "2026-12-10", NOW, _args())
        assert (result.kind, result.ok) == ("invalid", False)
        assert "no installation token could be minted" in result.message

    @pytest.mark.parametrize("status", [401, 403, 404])
    def test_a_refused_token_is_invalid(self, status: int) -> None:
        result = check.judge(check.Answer(status), "2026-12-10", NOW, _args())
        assert (result.kind, result.ok) == ("invalid", False)

    @pytest.mark.parametrize(("status", "where"), [(0, "unreachable"), (500, "HTTP 500")])
    def test_no_answer_is_unverifiable(self, status: int, where: str) -> None:
        result = check.judge(check.Answer(status), "2026-12-10", NOW, _args())
        assert (result.kind, result.ok) == ("unverifiable", False)
        assert where in result.message

    @pytest.mark.parametrize(
        "repos", [(), ("bartoszkobylinski/lovverk",), (REPO, "bartoszkobylinski/lovverk")]
    )
    def test_any_scope_but_lovspor_alone_is_invalid(self, repos: tuple[str, ...]) -> None:
        result = check.judge(check.Answer(200, repos), "2026-12-10", NOW, _args())
        assert (result.kind, result.ok) == ("invalid", False)
        assert f"not only {REPO}" in result.message

    def test_a_missing_rotation_date_is_unverifiable(self) -> None:
        result = check.judge(_ok(), "", NOW, _args())
        assert (result.kind, result.ok) == ("unverifiable", False)
        assert "LOVSPOR_CI_APP_KEY_ROTATED_AT" in result.message


class _Api(BaseHTTPRequestHandler):
    status = 200
    repos: ClassVar[list[str]] = []
    seen: ClassVar[list[dict[str, str]]] = []

    def do_GET(self) -> None:
        type(self).seen.append({"path": self.path, **dict(self.headers.items())})
        page = int(parse_qs(urlsplit(self.path).query)["page"][0])
        batch = type(self).repos[(page - 1) * 100 : page * 100]
        raw = json.dumps({"repositories": [{"full_name": name} for name in batch]}).encode()
        self.send_response(type(self).status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, format: str, *args: Any) -> None:
        return


@pytest.fixture
def api() -> Iterator[str]:
    _Api.status, _Api.repos, _Api.seen = 200, [REPO], []
    server = HTTPServer(("127.0.0.1", 0), _Api)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def _run(api: str, monkeypatch: pytest.MonkeyPatch, out: Path, token: str = FAKE_TOKEN) -> int:
    monkeypatch.setenv("APP_TOKEN", token)
    monkeypatch.setenv("ROTATED_AT", datetime.now(UTC).date().isoformat())
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    argv = [
        "--name",
        NAME,
        "--repo",
        REPO,
        "--token-env",
        "APP_TOKEN",
        "--rotated-at-env",
        "ROTATED_AT",
        "--api-url",
        api,
        "--json-out",
        str(out),
    ]
    code: int = check.main(argv)
    return code


class TestAgainstALiveServer:
    def test_a_working_scoped_key_passes_and_writes_a_valid_result(
        self, api: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        out = tmp_path / "result.json"
        assert _run(api, monkeypatch, out) == 0
        result = json.loads(out.read_text(encoding="utf-8"))
        assert result["secret"] == NAME
        assert result["kind"] == "valid"
        assert result["expires"].endswith("T00:00:00+00:00")
        (request,) = _Api.seen
        assert request["path"].startswith("/installation/repositories?")
        assert request["Authorization"] == f"Bearer {FAKE_TOKEN}"

    def test_reads_every_page_before_judging_the_scope(
        self, api: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        _Api.repos = [f"bartoszkobylinski/r{n}" for n in range(150)]
        out = tmp_path / "result.json"
        assert _run(api, monkeypatch, out) == 1
        assert len(_Api.seen) == 2
        assert json.loads(out.read_text(encoding="utf-8"))["kind"] == "invalid"

    def test_a_failed_later_page_is_not_treated_as_complete(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[int] = []

        def page(api_url: str, token: str, number: int) -> tuple[Any, list[str]]:
            calls.append(number)
            if number == 1:
                return check.Answer(200), [REPO] * 100
            return check.Answer(500), []

        monkeypatch.setattr(check, "_page", page)
        answer = check.ask("https://api.github.com", FAKE_TOKEN)
        result = check.judge(answer, "2026-12-10", NOW, _args())
        assert calls == [1, 2]
        assert (result.kind, result.ok) == ("unverifiable", False)

    def test_a_refused_token_fails_and_never_prints_it(
        self,
        api: str,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        _Api.status = 401
        out = tmp_path / "result.json"
        assert _run(api, monkeypatch, out, token="ghs_secret_value") == 1
        assert "ghs_secret_value" not in capsys.readouterr().out
        assert "ghs_secret_value" not in out.read_text(encoding="utf-8")

    def test_no_token_fails_without_calling_the_api(
        self, api: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        out = tmp_path / "result.json"
        assert _run(api, monkeypatch, out, token="  ") == 1
        assert _Api.seen == []
        assert json.loads(out.read_text(encoding="utf-8"))["kind"] == "invalid"

    def test_a_closed_port_is_unverifiable(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        server = HTTPServer(("127.0.0.1", 0), _Api)
        port = server.server_address[1]
        server.server_close()
        out = tmp_path / "result.json"
        assert _run(f"http://127.0.0.1:{port}", monkeypatch, out) == 1
        assert json.loads(out.read_text(encoding="utf-8"))["kind"] == "unverifiable"

    def test_refuses_a_non_http_api_url(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        with pytest.raises(SystemExit, match="must be an http"):
            _run("file:///etc/passwd", monkeypatch, tmp_path / "r.json")


@pytest.mark.parametrize("payload", [b"[]", b'{"repositories": [null]}'])
def test_unexpected_api_response_is_unverifiable(
    payload: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An accepted response that cannot describe the scope is not a verdict."""

    class Response:
        def __enter__(self) -> Response:
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def read(self) -> bytes:
            return payload

    monkeypatch.setattr(check.urllib.request, "urlopen", lambda *args, **kwargs: Response())
    answer = check.ask("https://api.github.com", FAKE_TOKEN)
    result = check.judge(answer, "2026-12-10", NOW, _args())
    assert (result.kind, result.ok) == ("unverifiable", False)


@pytest.mark.parametrize(
    "payload",
    [b"", b"not json", b"\xff", b"{}", b'{"repositories": {}}', b'{"repositories": [{}]}'],
)
def test_malformed_later_page_cannot_validate_partial_scope(
    payload: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An accepted but unreadable page cannot establish the installation scope."""
    pages = iter([json.dumps({"repositories": [{"full_name": REPO}] * 100}).encode(), payload])

    class Response:
        def __enter__(self) -> Response:
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def read(self) -> bytes:
            return next(pages)

    monkeypatch.setattr(check.urllib.request, "urlopen", lambda *args, **kwargs: Response())
    answer = check.ask("https://api.github.com", FAKE_TOKEN)
    result = check.judge(answer, "2026-12-10", NOW, _args())
    assert (result.kind, result.ok) == ("unverifiable", False)
    assert "not a repository list" in result.message
