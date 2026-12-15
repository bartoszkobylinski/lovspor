"""scripts/ci/published_sha.py: the shadow CI verdict for a published commit.

Served by a real local HTTP server (the transport is not mocked), with the
shapes GitHub's REST API returns for the ruleset, check-runs and compare
endpoints.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import ModuleType
from typing import Any, ClassVar

import pytest
import yaml  # type: ignore[import-untyped]

_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = _ROOT / "scripts" / "ci" / "published_sha.py"
SHA = "a" * 40
OTHER = "b" * 40
ACTIONS = 15368
CONTEXTS = ["test (3.12)", "test (3.13)", "test (3.14)", "fast-ci", "mutation"]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("published_sha", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


published_sha = _load()


def _run(name: str, run_id: int, conclusion: str | None = "success", **over: Any) -> dict[str, Any]:
    run = {
        "id": run_id,
        "name": name,
        "head_sha": SHA,
        "status": "completed" if conclusion else "in_progress",
        "conclusion": conclusion,
        "app": {"id": ACTIONS},
    }
    run.update(over)
    return run


def _green() -> list[dict[str, Any]]:
    return [_run(name, i) for i, name in enumerate(CONTEXTS[:4], start=1)]


class _GitHub(BaseHTTPRequestHandler):
    routes: ClassVar[dict[str, Any]] = {}

    def do_GET(self) -> None:
        body = self.routes.get(self.path)
        if self.routes.get("refuse_tokens") and self.headers.get("Authorization"):
            body = None
            self.send_response(403)
            self.end_headers()
            return
        if body is None:
            self.send_response(404)
            self.end_headers()
            return
        data = self.routes["raw"] if "raw" in self.routes else json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_: object) -> None:
        pass


@pytest.fixture
def github() -> Iterator[tuple[str, dict[str, Any]]]:
    routes: dict[str, Any] = {}
    handler = type("Handler", (_GitHub,), {"routes": routes})
    server = HTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}", routes
    server.shutdown()


def _serve(routes: dict[str, Any], runs: list[dict[str, Any]], *, compare: str = "ahead") -> None:
    repo = "/repos/bartoszkobylinski/lovspor"
    checks = [{"context": c, "integration_id": ACTIONS} for c in CONTEXTS]
    routes[f"{repo}/rules/branches/main"] = [
        {"type": "deletion"},
        {"type": "required_status_checks", "parameters": {"required_status_checks": checks}},
    ]
    routes[f"{repo}/commits/{SHA}/check-runs?filter=all&per_page=100&page=1"] = {"check_runs": runs}
    routes[f"{repo}/compare/{SHA}...main"] = {"status": compare}


def _ask(api: str, *extra: str) -> dict[str, Any]:
    args = published_sha.parse(["--sha", SHA, "--path", "sync", "--api", api, *extra])
    report = published_sha.evaluate(args, None)
    return json.loads(json.dumps(published_sha.asdict(report)))


class TestVerdict:
    def test_every_required_context_green_on_this_sha_passes(self, github: Any) -> None:
        api, routes = github
        _serve(routes, _green())
        report = _ask(api)
        assert report["verdict"] == "PASS"
        assert report["on_main"] is True
        assert set(report["contexts"]) == set(CONTEXTS[:4])

    def test_mutation_is_not_asked_of_a_commit_on_main(self, github: Any) -> None:
        api, routes = github
        _serve(routes, _green())
        assert "mutation" not in _ask(api)["contexts"]

    def test_a_red_test_leg_fails(self, github: Any) -> None:
        api, routes = github
        _serve(routes, [*_green(), _run("test (3.13)", 9, "failure")])
        report = _ask(api)
        assert report["verdict"] == "FAIL"
        assert report["contexts"]["test (3.13)"] == "fail"

    def test_a_running_leg_is_pending_not_pass(self, github: Any) -> None:
        api, routes = github
        _serve(routes, [*_green(), _run("test (3.12)", 9, None)])
        assert _ask(api)["verdict"] == "PENDING"

    def test_a_leg_that_never_reported_is_missing(self, github: Any) -> None:
        api, routes = github
        _serve(routes, _green()[1:])
        report = _ask(api)
        assert report["verdict"] == "MISSING"
        assert report["contexts"]["test (3.12)"] == "missing"

    @pytest.mark.parametrize("conclusion", ["skipped", "neutral"])
    def test_a_skipped_job_is_not_evidence(self, github: Any, conclusion: str) -> None:
        api, routes = github
        _serve(routes, [*_green(), _run("test (3.14)", 9, conclusion)])
        report = _ask(api)
        assert report["verdict"] == "MISSING"
        assert report["contexts"]["test (3.14)"] == f"missing ({conclusion})"

    def test_the_newest_run_decides_not_an_older_green_one(self, github: Any) -> None:
        api, routes = github
        _serve(routes, [_run("fast-ci", 50, "cancelled"), *_green()])
        assert _ask(api)["contexts"]["fast-ci"] == "fail"

    def test_a_failure_outranks_pending_and_missing(self) -> None:
        states = {"a": "pending", "b": "missing", "c": "fail"}
        assert published_sha.judge(states) == "FAIL"

    def test_an_unrecognised_conclusion_is_unknown(self, github: Any) -> None:
        api, routes = github
        _serve(routes, [*_green(), _run("fast-ci", 9, "something_new")])
        assert _ask(api)["verdict"] == "UNKNOWN"


class TestIdentity:
    def test_a_run_on_another_commit_is_not_evidence(self, github: Any) -> None:
        api, routes = github
        _serve(routes, [*_green()[1:], _run("test (3.12)", 9, head_sha=OTHER)])
        assert _ask(api)["contexts"]["test (3.12)"] == "missing"

    def test_a_same_named_check_from_another_app_is_not_evidence(self, github: Any) -> None:
        api, routes = github
        _serve(routes, [*_green()[1:], _run("test (3.12)", 9, app={"id": 1})])
        assert _ask(api)["contexts"]["test (3.12)"] == "missing"

    def test_the_expected_sha_matching_the_checkout_is_recorded(self, github: Any) -> None:
        api, routes = github
        _serve(routes, _green())
        report = _ask(api, "--expected", SHA)
        assert report["verdict"] == "PASS"
        assert report["expected_matches"] is True

    def test_a_checkout_running_another_commit_is_unknown_even_if_green(self, github: Any) -> None:
        api, routes = github
        _serve(routes, _green())
        report = _ask(api, "--expected", OTHER)
        assert report["verdict"] == "UNKNOWN"
        assert report["expected_matches"] is False
        assert OTHER in report["reason"]

    @pytest.mark.parametrize(("status", "contained"), [("identical", True), ("behind", False)])
    def test_main_contains_the_sha_only_when_ahead_or_identical(
        self, github: Any, status: str, contained: bool
    ) -> None:
        api, routes = github
        _serve(routes, _green(), compare=status)
        assert _ask(api)["on_main"] is contained

    def test_a_commit_main_does_not_contain_is_reported(self, github: Any) -> None:
        api, routes = github
        _serve(routes, _green(), compare="diverged")
        report = _ask(api)
        assert report["verdict"] == "PASS"
        assert report["on_main"] is False


class TestUnreadable:
    def test_no_ruleset_answer_is_unknown(self, github: Any) -> None:
        api, routes = github
        _serve(routes, _green())
        del routes["/repos/bartoszkobylinski/lovspor/rules/branches/main"]
        report = _ask(api)
        assert report["verdict"] == "UNKNOWN"
        assert "rules/branches/main" in report["reason"]

    def test_a_ruleset_without_required_checks_is_unknown(self, github: Any) -> None:
        api, routes = github
        _serve(routes, _green())
        routes["/repos/bartoszkobylinski/lovspor/rules/branches/main"] = [{"type": "deletion"}]
        assert _ask(api)["verdict"] == "UNKNOWN"

    def test_a_full_page_reads_the_next_one(self, github: Any) -> None:
        api, routes = github
        filler = [_run(f"other {i}", 1000 + i) for i in range(100)]
        _serve(routes, filler)
        page2 = f"/repos/bartoszkobylinski/lovspor/commits/{SHA}/check-runs?filter=all&per_page=100"
        routes[f"{page2}&page=2"] = {"check_runs": _green()}
        assert _ask(api)["verdict"] == "PASS"

    @pytest.mark.parametrize("context", [[], None, "", 7])
    def test_a_required_check_without_a_name_is_unknown(self, github: Any, context: Any) -> None:
        api, routes = github
        _serve(routes, _green())
        checks = [{"context": context, "integration_id": ACTIONS}]
        routes["/repos/bartoszkobylinski/lovspor/rules/branches/main"] = [
            {"type": "required_status_checks", "parameters": {"required_status_checks": checks}}
        ]
        report = _ask(api)
        assert report["verdict"] == "UNKNOWN"
        assert "not understood" in report["reason"]

    def test_a_refused_token_is_retried_without_one(self, github: Any) -> None:
        api, routes = github
        _serve(routes, _green())
        routes["refuse_tokens"] = True
        args = published_sha.parse(["--sha", SHA, "--path", "sync", "--api", api])
        assert published_sha.evaluate(args, "job-token").verdict == "PASS"

    def test_a_body_that_is_not_json_is_unknown(self, github: Any) -> None:
        api, routes = github
        _serve(routes, _green())
        routes["raw"] = b"\xff\xfe not json"
        assert _ask(api)["verdict"] == "UNKNOWN"

    def test_a_malformed_check_run_is_unknown_not_a_crash(self, github: Any) -> None:
        api, routes = github
        _serve(routes, [*_green(), {"name": "fast-ci", "head_sha": SHA, "app": {"id": ACTIONS}}])
        report = _ask(api)
        assert report["verdict"] == "UNKNOWN"
        assert "not understood" in report["reason"]

    def test_the_verdict_goes_to_the_step_summary(
        self, github: Any, tmp_path: Path, monkeypatch: Any
    ) -> None:
        api, routes = github
        _serve(routes, _green())
        summary = tmp_path / "summary.md"
        monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
        published_sha.main(["--sha", SHA, "--path", "sync", "--api", api])
        assert f"**PASS for {SHA}**" in summary.read_text(encoding="utf-8")

    def test_an_unreachable_api_is_unknown_and_still_exits_zero(self, capsys: Any) -> None:
        code = published_sha.main(
            ["--sha", SHA, "--path", "release", "--api", "http://127.0.0.1:9"]
        )
        assert code == 0
        report = json.loads(capsys.readouterr().out)
        assert report["verdict"] == "UNKNOWN"
        assert report["path"] == "release"


class TestUsage:
    @pytest.mark.parametrize("value", ["abc", "A" * 40, "a" * 39, "refs/heads/main"])
    def test_only_a_full_sha_is_accepted(self, value: str) -> None:
        with pytest.raises(SystemExit) as exit_info:
            published_sha.parse(["--sha", value, "--path", "sync"])
        assert exit_info.value.code == 2

    @pytest.mark.parametrize("api", ["file:///etc", "http://api.github.com", "ftp://x"])
    def test_only_https_or_a_local_http_api_is_accepted(self, api: str) -> None:
        with pytest.raises(SystemExit) as exit_info:
            published_sha.parse(["--sha", SHA, "--path", "sync", "--api", api])
        assert exit_info.value.code == 2


def _steps(workflow: str, job: str) -> list[dict[str, Any]]:
    data = yaml.safe_load((_ROOT / ".github" / "workflows" / workflow).read_text(encoding="utf-8"))
    return list(data["jobs"][job]["steps"])


def _shadow(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [step for step in steps if "scripts/ci/published_sha.py" in str(step.get("run", ""))]


class TestWiring:
    """Shadow mode: every call logs and none can stop or redirect a publication."""

    @pytest.mark.parametrize(
        ("workflow", "job", "expected"),
        [("sync.yml", "sync", "$ENGINE_SHA"), ("release.yml", "build", "$GITHUB_SHA")],
    )
    def test_each_path_asks_about_its_checkout_and_never_blocks(
        self, workflow: str, job: str, expected: str
    ) -> None:
        (step,) = _shadow(_steps(workflow, job))
        assert step["continue-on-error"] is True
        assert f'--sha "$(git rev-parse HEAD)" --expected "{expected}"' in step["run"]
        assert set(step["env"]) == {"GH_TOKEN"}

    def test_sync_asks_before_the_write_key_and_rechecks_in_shell_before_the_push(
        self,
    ) -> None:
        steps = _steps("sync.yml", "sync")
        names = [step.get("name", "") for step in steps]
        (shadow,) = _shadow(steps)
        assert names.index(shadow["name"]) == names.index("Checkout lovspor (engine)") + 1
        assert names.index(shadow["name"]) < names.index("Configure SSH for lovverk push")
        recheck = steps[names.index("Push corpus changes if any") - 1]
        assert recheck["name"] == "Engine checkout unchanged before the push (shadow)"
        assert recheck["continue-on-error"] is True
        assert "python" not in recheck["run"]
        assert "env" not in recheck
        assert "::warning::" in recheck["run"]

    def test_the_seal_job_runs_no_python(self) -> None:
        assert not _shadow(_steps("sync.yml", "seal"))
