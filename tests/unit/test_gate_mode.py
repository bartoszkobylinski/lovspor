"""scripts/ci/gate_mode.py: what the Test workflow does on an event.

Served by a real local HTTP server (the transport is not mocked), with the
shapes GitHub's REST API returns for a workflow's runs and a run's jobs.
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

_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = _ROOT / "scripts" / "ci" / "gate_mode.py"
REPO = "/repos/bartoszkobylinski/lovspor"
HEAD = "a" * 40
OTHER = "b" * 40
SHARDS = [
    f"test shard ({v}, {n}/{t})" for v, t in (("3.12", 4), ("3.13", 3)) for n in range(1, t + 1)
]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gate_mode", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


gate_mode = _load()


class _GitHub(BaseHTTPRequestHandler):
    routes: ClassVar[dict[str, Any]] = {}

    def do_GET(self) -> None:
        body = self.routes.get(self.path)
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


PR = 41


def _runs_path(head: str = HEAD) -> str:
    return f"{REPO}/actions/workflows/test.yml/runs?head_sha={head}&event=pull_request&per_page=20"


def _jobs_path(run_id: int) -> str:
    return f"{REPO}/actions/runs/{run_id}/jobs?filter=latest&per_page=100"


def _artifacts_path(run_id: int) -> str:
    return f"{REPO}/actions/runs/{run_id}/artifacts?per_page=100"


def _jobs(conclusion: str | None = "success", names: list[str] | None = None) -> dict[str, Any]:
    jobs = [{"name": "decide", "conclusion": "success"}]
    jobs += [{"name": n, "conclusion": conclusion} for n in (SHARDS if names is None else names)]
    jobs += [{"name": "test (3.12)", "conclusion": "success"}]
    return {"jobs": jobs}


def _artifacts(count: int = len(SHARDS), *, expired: bool = False) -> dict[str, Any]:
    kept = [{"name": f"test-shard-3.12-{n}", "expired": expired} for n in range(count)]
    return {"artifacts": [*kept, {"name": "other", "expired": False}]}


def _run(run_id: int, **over: Any) -> dict[str, Any]:
    run = {
        "id": run_id,
        "head_sha": HEAD,
        "status": "completed",
        "conclusion": "success",
        "pull_requests": [{"number": PR}],
    }
    run.update(over)
    return run


def _serve(routes: dict[str, Any], runs: list[dict[str, Any]], jobs: dict[int, Any]) -> None:
    routes[_runs_path()] = {"workflow_runs": runs}
    for run_id, body in jobs.items():
        routes[_jobs_path(run_id)] = body
        routes[_artifacts_path(run_id)] = _artifacts()


def _decide(api: str, *extra: str, gate: str = "false", draft: str = "false") -> dict[str, Any]:
    argv = ["--head", HEAD, "--gate", gate, "--draft", draft, "--api", api]
    argv += ["--repo", "bartoszkobylinski/lovspor", "--pr", str(PR), "--this-run", "99", *extra]
    return dict(gate_mode.decide(gate_mode.parse(argv), None))


class TestRun:
    def test_an_event_the_gate_admits_runs_the_matrix_without_asking_github(self) -> None:
        assert _decide("http://127.0.0.1:9", gate="true")["mode"] == "run"

    def test_a_push_runs_the_matrix(self) -> None:
        argv = ["--head", HEAD, "--gate", "true", "--draft", "false", "--api", "http://127.0.0.1:9"]
        assert gate_mode.decide(gate_mode.parse(argv), None)["mode"] == "run"


class TestCarry:
    def test_the_newest_run_with_every_shard_passed_is_carried(self, github: Any) -> None:
        api, routes = github
        _serve(routes, [_run(7)], {7: _jobs()})
        assert _decide(api) == {"mode": "carry", "run_id": 7, "reason": f"run 7 passed on {HEAD}"}

    def test_runs_that_carried_or_did_nothing_are_passed_over(self, github: Any) -> None:
        """A carry or none run has no shard jobs of its own: it is no evidence."""
        api, routes = github
        _serve(
            routes,
            [_run(9), _run(8), _run(4)],
            {9: _jobs(names=[]), 8: _jobs(names=[]), 4: _jobs()},
        )
        assert _decide(api)["run_id"] == 4

    def test_this_run_is_never_its_own_evidence(self, github: Any) -> None:
        api, routes = github
        _serve(routes, [_run(99), _run(4)], {99: _jobs(), 4: _jobs()})
        assert _decide(api)["run_id"] == 4


class TestNewestRealRunDecides:
    """Review of the first draft: a green run must not stand in for a newer red one."""

    @pytest.mark.parametrize("conclusion", ["failure", "cancelled", "skipped", None])
    def test_a_newer_run_whose_shards_did_not_all_pass_is_no_carry(
        self, github: Any, conclusion: str | None
    ) -> None:
        api, routes = github
        _serve(routes, [_run(9), _run(4)], {9: _jobs(conclusion), 4: _jobs()})
        assert _decide(api)["mode"] == "none"

    def test_a_newer_run_still_in_progress_is_no_carry(self, github: Any) -> None:
        api, routes = github
        _serve(routes, [_run(9, status="in_progress"), _run(4)], {9: _jobs(), 4: _jobs()})
        assert _decide(api)["mode"] == "none"

    def test_one_shard_short_of_success_is_not_carried(self, github: Any) -> None:
        api, routes = github
        jobs = _jobs()
        jobs["jobs"][2]["conclusion"] = "skipped"
        _serve(routes, [_run(7)], {7: jobs})
        assert _decide(api)["mode"] == "none"

    def test_the_order_github_lists_them_in_does_not_matter(self, github: Any) -> None:
        api, routes = github
        _serve(routes, [_run(4), _run(9)], {9: _jobs("failure"), 4: _jobs()})
        assert _decide(api)["mode"] == "none"


class TestOnlyThisPrsEvidence:
    def test_a_run_for_another_head_is_not_carried(self, github: Any) -> None:
        api, routes = github
        _serve(routes, [_run(7, head_sha=OTHER)], {7: _jobs()})
        assert _decide(api)["mode"] == "none"

    @pytest.mark.parametrize("prs", [[{"number": PR + 1}], [], None, "x"])
    def test_a_run_for_another_or_no_pr_is_not_carried(self, github: Any, prs: Any) -> None:
        api, routes = github
        _serve(routes, [_run(7, pull_requests=prs)], {7: _jobs()})
        assert _decide(api)["mode"] == "none"

    def test_a_retarget_never_carries(self, github: Any) -> None:
        api, routes = github
        _serve(routes, [_run(7)], {7: _jobs()})
        assert _decide(api, "--retarget", "true")["mode"] == "none"

    def test_no_pr_number_carries_nothing(self, github: Any) -> None:
        api, routes = github
        _serve(routes, [_run(7)], {7: _jobs()})
        argv = ["--head", HEAD, "--gate", "false", "--draft", "false", "--api", api]
        assert gate_mode.decide(gate_mode.parse(argv), None)["mode"] == "none"


class TestEvidenceKept:
    def test_expired_evidence_is_no_carry(self, github: Any) -> None:
        api, routes = github
        _serve(routes, [_run(7)], {7: _jobs()})
        routes[_artifacts_path(7)] = _artifacts(expired=True)
        assert _decide(api)["mode"] == "none"

    def test_evidence_for_fewer_shards_than_ran_is_no_carry(self, github: Any) -> None:
        api, routes = github
        _serve(routes, [_run(7)], {7: _jobs()})
        routes[_artifacts_path(7)] = _artifacts(len(SHARDS) - 1)
        assert _decide(api)["mode"] == "none"


class TestNone:
    def test_a_draft_carries_nothing(self, github: Any) -> None:
        api, routes = github
        _serve(routes, [_run(7)], {7: _jobs()})
        assert _decide(api, draft="true")["mode"] == "none"

    def test_a_head_with_no_run_is_none(self, github: Any) -> None:
        api, routes = github
        _serve(routes, [], {})
        assert _decide(api)["mode"] == "none"

    def test_an_unreachable_github_is_none(self) -> None:
        result = _decide("http://127.0.0.1:9")
        assert result["mode"] == "none"
        assert result["reason"].startswith("unreadable:")

    @pytest.mark.parametrize("body", [{"workflow_runs": "x"}, {"workflow_runs": [1]}, []])
    def test_runs_not_understood_are_none(self, github: Any, body: Any) -> None:
        api, routes = github
        routes[_runs_path()] = body
        assert _decide(api)["mode"] == "none"

    @pytest.mark.parametrize("run_id", [None, "not-an-id", 7.5, True])
    def test_a_run_whose_id_is_not_a_number_is_passed_over(self, github: Any, run_id: Any) -> None:
        """Codex round on #1377: a run id that is not an integer crashed the sort."""
        api, routes = github
        _serve(routes, [_run(7, id=run_id)], {})
        assert _decide(api)["mode"] == "none"

    def test_a_bad_id_beside_an_older_green_run_is_none(self, github: Any) -> None:
        """Review of #1377 (P2): a run whose id cannot be read may be the newest one,
        so the order of the runs is unknown and nothing is carried."""
        api, routes = github
        _serve(routes, [_run(7, id="x"), _run(4)], {4: _jobs()})
        assert _decide(api)["mode"] == "none"

    @pytest.mark.parametrize("route", [_jobs_path, _artifacts_path])
    def test_jobs_or_artifacts_not_understood_are_none(self, github: Any, route: Any) -> None:
        api, routes = github
        _serve(routes, [_run(7)], {7: _jobs()})
        routes[route(7)] = {"jobs": "x", "artifacts": "x"}
        assert _decide(api)["mode"] == "none"

    def test_invalid_json_is_none(self, github: Any) -> None:
        api, routes = github
        _serve(routes, [_run(7)], {7: _jobs()})
        routes["raw"] = b"{not json"
        assert _decide(api)["mode"] == "none"


class TestUsage:
    @pytest.mark.parametrize(
        "argv",
        [
            ["--head", "abc", "--gate", "false", "--draft", "false"],
            ["--head", HEAD, "--gate", "yes", "--draft", "false"],
            ["--head", HEAD, "--gate", "false", "--draft", "False"],
            ["--head", HEAD, "--gate", "false", "--draft", "false", "--retarget", "1"],
            ["--head", HEAD, "--gate", "false", "--draft", "false", "--pr", "x"],
            ["--head", HEAD, "--gate", "false", "--draft", "false", "--api", "http://example.com"],
        ],
    )
    def test_bad_arguments_stop_the_script(self, argv: list[str]) -> None:
        with pytest.raises(SystemExit) as stopped:
            gate_mode.parse(argv)
        assert stopped.value.code == 2

    def test_the_output_file_gets_mode_and_run_id(
        self, github: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
    ) -> None:
        api, routes = github
        _serve(routes, [_run(7)], {7: _jobs()})
        output = tmp_path / "out"
        monkeypatch.setenv("GITHUB_OUTPUT", str(output))
        argv = ["--head", HEAD, "--gate", "false", "--draft", "false", "--api", api]
        argv += ["--repo", "bartoszkobylinski/lovspor", "--pr", str(PR)]
        assert gate_mode.main(argv) == 0
        assert output.read_text() == "mode=carry\nrun_id=7\n"
        assert json.loads(capsys.readouterr().out)["mode"] == "carry"

    def test_none_writes_an_empty_run_id(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        output = tmp_path / "out"
        monkeypatch.setenv("GITHUB_OUTPUT", str(output))
        argv = ["--head", HEAD, "--gate", "false", "--draft", "true"]
        assert gate_mode.main(argv) == 0
        assert output.read_text() == "mode=none\nrun_id=\n"


class TestWorkflowConclusion:
    """Review of #1377 (P1): a carry needs the run itself to have succeeded."""

    @pytest.mark.parametrize(
        "conclusion", ["cancelled", "failure", "timed_out", "neutral", "skipped", "stale", None]
    )
    def test_a_completed_run_that_did_not_succeed_is_no_carry(
        self, github: Any, conclusion: str | None
    ) -> None:
        api, routes = github
        _serve(routes, [_run(7, conclusion=conclusion)], {7: _jobs()})
        assert _decide(api)["mode"] == "none"

    def test_a_run_with_no_conclusion_field_is_no_carry(self, github: Any) -> None:
        api, routes = github
        run = _run(7)
        del run["conclusion"]
        _serve(routes, [run], {7: _jobs()})
        assert _decide(api)["mode"] == "none"

    def test_a_successful_run_is_carried(self, github: Any) -> None:
        api, routes = github
        _serve(routes, [_run(7, conclusion="success")], {7: _jobs()})
        assert _decide(api)["mode"] == "carry"


def _pull(head: str = HEAD, base: str = "main", **over: Any) -> dict[str, Any]:
    pull = {"state": "open", "draft": False, "head": {"sha": head}, "base": {"ref": base}}
    pull.update(over)
    return pull


def _pipeline(api: str, *extra: str, ready: str = "success", mode: str = "auto") -> Any:
    argv = ["--head", HEAD, "--gate", "false", "--draft", "false", "--api", api]
    argv += ["--repo", "bartoszkobylinski/lovspor", "--pr", str(PR)]
    argv += ["--pipeline-ready", ready, "--merge-gate-mode", mode, *extra]
    return gate_mode.decide(gate_mode.parse(argv), None)


class TestPipeline:
    """E9: the PR Pipeline runs the matrix after `ready`, on the PR's current head."""

    @pytest.mark.parametrize("mode", ["auto", "label", "Auto", "LABEL"])
    def test_ready_on_the_current_head_of_a_pr_to_main_runs_the_matrix(
        self, github: Any, mode: str
    ) -> None:
        api, routes = github
        routes[f"{REPO}/pulls/{PR}"] = _pull()
        assert _pipeline(api, mode=mode)["mode"] == "run"

    @pytest.mark.parametrize("mode", ["", "legacy", "autox"])
    def test_with_the_gate_off_the_pipeline_runs_no_matrix(self, mode: str) -> None:
        assert _pipeline("http://127.0.0.1:9", mode=mode)["mode"] == "none"

    @pytest.mark.parametrize("ready", ["skipped", "failure", "cancelled", ""])
    def test_a_run_ready_did_not_pass_runs_no_matrix(self, ready: str) -> None:
        """A draft, a blocking author verdict, the run that hands an agent commit."""
        assert _pipeline("http://127.0.0.1:9", ready=ready)["mode"] == "none"

    def test_a_superseded_head_runs_no_matrix(self, github: Any) -> None:
        api, routes = github
        routes[f"{REPO}/pulls/{PR}"] = _pull(head=OTHER)
        result = _pipeline(api)
        assert result["mode"] == "none"
        assert "no longer the PR's head" in result["reason"]

    def test_a_stacked_pr_runs_no_matrix_until_its_retarget(self, github: Any) -> None:
        api, routes = github
        routes[f"{REPO}/pulls/{PR}"] = _pull(base="feat/x")
        assert _pipeline(api)["mode"] == "none"

    @pytest.mark.parametrize("over", [{"state": "closed"}, {"draft": True}])
    def test_a_closed_or_draft_pr_runs_no_matrix(self, github: Any, over: Any) -> None:
        api, routes = github
        routes[f"{REPO}/pulls/{PR}"] = _pull(**over)
        assert _pipeline(api)["mode"] == "none"

    def test_a_draft_event_runs_no_matrix_without_asking(self) -> None:
        argv = ["--head", HEAD, "--gate", "false", "--draft", "true", "--pr", str(PR)]
        argv += ["--pipeline-ready", "success", "--merge-gate-mode", "auto"]
        argv += ["--api", "http://127.0.0.1:9"]
        assert gate_mode.decide(gate_mode.parse(argv), None)["mode"] == "none"

    def test_a_push_to_main_runs_no_matrix_in_the_pipeline(self) -> None:
        """test.yml runs the merge's matrix; the pipeline's would be a second one."""
        argv = ["--head", HEAD, "--gate", "false", "--draft", "false"]
        argv += ["--pipeline-ready", "skipped", "--merge-gate-mode", "auto"]
        assert gate_mode.decide(gate_mode.parse(argv), None)["mode"] == "none"

    def test_successful_ready_without_a_pr_still_runs_no_matrix(self) -> None:
        argv = ["--head", HEAD, "--gate", "false", "--draft", "false"]
        argv += ["--pipeline-ready", "success", "--merge-gate-mode", "auto"]
        argv += ["--api", "http://127.0.0.1:9"]
        assert gate_mode.decide(gate_mode.parse(argv), None)["mode"] == "none"

    def test_pipeline_decision_takes_precedence_over_test_workflow_gate(self) -> None:
        argv = ["--head", HEAD, "--gate", "true", "--draft", "false", "--pr", str(PR)]
        argv += ["--pipeline-ready", "failure", "--merge-gate-mode", "auto"]
        argv += ["--api", "http://127.0.0.1:9"]
        assert gate_mode.decide(gate_mode.parse(argv), None)["mode"] == "none"

    @pytest.mark.parametrize("body", [[], "x"])
    def test_a_pr_answer_that_is_no_object_runs_the_matrix(self, github: Any, body: Any) -> None:
        api, routes = github
        routes[f"{REPO}/pulls/{PR}"] = body
        assert _pipeline(api)["mode"] == "run"

    @pytest.mark.parametrize("head", ["x", None, {"sha": OTHER}])
    def test_a_malformed_head_is_not_this_head(self, github: Any, head: Any) -> None:
        api, routes = github
        routes[f"{REPO}/pulls/{PR}"] = {**_pull(), "head": head}
        assert _pipeline(api)["mode"] == "none"

    def test_an_unreachable_github_runs_the_matrix(self) -> None:
        """Running is never a false green; a PR left without a matrix waits forever."""
        result = _pipeline("http://127.0.0.1:9")
        assert result["mode"] == "run"
        assert result["reason"].startswith("PR state unreadable")
