"""scripts/ci/select_engine.py: the engine commit the nightly sync runs.

A real git history in tmp_path, and a real local HTTP server answering with
GitHub's REST shapes for the ruleset, check runs and compare endpoints.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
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
SCRIPT = _ROOT / "scripts" / "ci" / "select_engine.py"
REPO = "/repos/bartoszkobylinski/lovspor"
ACTIONS = 15368
LEGS = ["test (3.12)", "test (3.13)", "test (3.14)", "fast-ci"]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("select_engine", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


select_engine = _load()


class _GitHub(BaseHTTPRequestHandler):
    routes: ClassVar[dict[str, Any]] = {}

    def do_GET(self) -> None:
        body = self.routes.get(self.path)
        if body is None:
            self.send_response(404)
            self.end_headers()
            return
        data = json.dumps(body).encode()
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
    threading.Thread(target=server.serve_forever, daemon=True).start()
    checks = [{"context": c, "integration_id": ACTIONS} for c in [*LEGS, "mutation"]]
    routes[f"{REPO}/rules/branches/main"] = [
        {"type": "required_status_checks", "parameters": {"required_status_checks": checks}}
    ]
    yield f"http://127.0.0.1:{server.server_port}", routes
    server.shutdown()


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)
    return done.stdout.strip()


@pytest.fixture
def history(tmp_path: Path) -> tuple[Path, list[str]]:
    """Three commits on main; the list runs newest first, as rev-list does."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    shas = []
    for name in ("old", "mid", "head"):
        (repo / name).write_text(name, encoding="utf-8")
        _git(repo, "add", name)
        _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", name)
        shas.append(_git(repo, "rev-parse", "HEAD"))
    return repo, shas[::-1]


def _set(routes: dict[str, Any], sha: str, conclusion: str | None, main: str = "ahead") -> None:
    runs = [
        {
            "id": i,
            "name": leg,
            "head_sha": sha,
            "status": "completed" if conclusion else "in_progress",
            "conclusion": conclusion if leg == "test (3.13)" else (conclusion and "success"),
            "app": {"id": ACTIONS},
        }
        for i, leg in enumerate(LEGS, start=1)
    ]
    routes[f"{REPO}/commits/{sha}/check-runs?filter=all&per_page=100&page=1"] = {"check_runs": runs}
    routes[f"{REPO}/compare/{sha}...main"] = {"status": main}


def _choose(api: str, repo: Path, head: str, sleep: Any = None) -> tuple[int, str]:
    out = repo.parent / "output"
    out.unlink(missing_ok=True)
    argv = ["--head", head, "--repo", str(repo), "--api", api]
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("GITHUB_OUTPUT", str(out))
        code = select_engine.main(argv, sleep or (lambda _s: None))
    return code, out.read_text(encoding="utf-8") if out.exists() else ""


class TestChoice:
    def test_a_passing_head_is_run(self, github: Any, history: Any) -> None:
        api, routes = github
        repo, (head, _mid, _old) = history
        _set(routes, head, "success")
        assert _choose(api, repo, head) == (0, f"sha={head}\nfallback=false\n")

    def test_a_red_head_falls_back_to_the_newest_passing_commit(
        self, github: Any, history: Any
    ) -> None:
        api, routes = github
        repo, (head, mid, old) = history
        _set(routes, head, "failure")
        _set(routes, mid, "success")
        _set(routes, old, "success")
        assert _choose(api, repo, head) == (0, f"sha={mid}\nfallback=true\n")

    def test_a_red_parent_is_skipped_too(self, github: Any, history: Any) -> None:
        api, routes = github
        repo, (head, mid, old) = history
        _set(routes, head, "failure")
        _set(routes, mid, "failure")
        _set(routes, old, "success")
        assert _choose(api, repo, head)[1] == f"sha={old}\nfallback=true\n"

    def test_a_skipped_leg_is_not_a_pass(self, github: Any, history: Any) -> None:
        api, routes = github
        repo, (head, mid, _old) = history
        _set(routes, head, "skipped")
        _set(routes, mid, "success")
        assert _choose(api, repo, head)[1] == f"sha={mid}\nfallback=true\n"

    def test_a_passing_commit_main_does_not_hold_is_not_run(
        self, github: Any, history: Any
    ) -> None:
        api, routes = github
        repo, (head, mid, _old) = history
        _set(routes, head, "success", main="diverged")
        _set(routes, mid, "success")
        assert _choose(api, repo, head)[1] == f"sha={mid}\nfallback=true\n"


class TestWaiting:
    def test_a_pending_head_is_waited_for_and_run_once_it_passes(
        self, github: Any, history: Any
    ) -> None:
        api, routes = github
        repo, (head, mid, _old) = history
        _set(routes, head, None)
        _set(routes, mid, "success")
        slept: list[float] = []

        def sleep(seconds: float) -> None:
            slept.append(seconds)
            if len(slept) == 3:
                _set(routes, head, "success")

        assert _choose(api, repo, head, sleep) == (0, f"sha={head}\nfallback=false\n")
        assert slept == [60, 60, 60]

    def test_a_head_still_pending_after_thirty_minutes_falls_back(
        self, github: Any, history: Any
    ) -> None:
        api, routes = github
        repo, (head, mid, _old) = history
        _set(routes, head, None)
        _set(routes, mid, "success")
        slept: list[float] = []
        assert _choose(api, repo, head, slept.append)[1] == f"sha={mid}\nfallback=true\n"
        assert sum(slept) == 1800

    def test_a_red_head_is_not_waited_for(self, github: Any, history: Any) -> None:
        api, routes = github
        repo, (head, mid, _old) = history
        _set(routes, head, "failure")
        _set(routes, mid, "success")
        slept: list[float] = []
        _choose(api, repo, head, slept.append)
        assert slept == []


class TestWaitingEdges:
    def test_a_head_with_no_check_runs_yet_is_waited_for(self, github: Any, history: Any) -> None:
        api, routes = github
        repo, (head, mid, _old) = history
        routes[f"{REPO}/commits/{head}/check-runs?filter=all&per_page=100&page=1"] = {
            "check_runs": []
        }
        routes[f"{REPO}/compare/{head}...main"] = {"status": "ahead"}
        _set(routes, mid, "success")
        slept: list[float] = []

        def sleep(seconds: float) -> None:
            slept.append(seconds)
            _set(routes, head, "success")

        assert _choose(api, repo, head, sleep) == (0, f"sha={head}\nfallback=false\n")
        assert slept == [60]

    def test_a_head_main_does_not_hold_is_not_waited_for(self, github: Any, history: Any) -> None:
        api, routes = github
        repo, (head, mid, _old) = history
        _set(routes, head, None, main="diverged")
        _set(routes, mid, "success")
        slept: list[float] = []
        assert _choose(api, repo, head, slept.append)[1] == f"sha={mid}\nfallback=true\n"
        assert slept == []


class TestFailClosed:
    def test_no_passing_commit_chooses_nothing(self, github: Any, history: Any) -> None:
        api, routes = github
        repo, (head, mid, old) = history
        for sha in (head, mid, old):
            _set(routes, sha, "failure")
        assert _choose(api, repo, head) == (1, "")

    def test_an_unreadable_github_chooses_nothing(self, history: Any) -> None:
        repo, (head, _mid, _old) = history
        assert _choose("http://127.0.0.1:9", repo, head) == (1, "")

    def test_a_head_outside_the_checkout_chooses_nothing(self, github: Any, history: Any) -> None:
        api, routes = github
        repo, _shas = history
        unknown = "c" * 40
        _set(routes, unknown, "failure")
        assert _choose(api, repo, unknown) == (1, "")

    def test_only_a_full_sha_is_accepted(self, history: Any) -> None:
        repo, _shas = history
        with pytest.raises(SystemExit) as exit_info:
            select_engine.parse(["--head", "main", "--repo", str(repo)])
        assert exit_info.value.code == 2


class TestHistory:
    def test_a_passing_commit_beyond_twenty_is_not_selected(
        self, history: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo, (_head, _mid, old) = history
        for i in range(18):
            _git(
                repo,
                "-c",
                "user.name=t",
                "-c",
                "user.email=t@example.invalid",
                "commit",
                "--allow-empty",
                "-qm",
                f"extra {i}",
            )
        head = _git(repo, "rev-parse", "HEAD")
        shas = _git(repo, "rev-list", "--first-parent", head).splitlines()
        assert len(shas) == 21 and shas[-1] == old
        monkeypatch.setattr(
            select_engine,
            "judge",
            lambda _api, sha, _token: select_engine.published_sha.Report(
                path="select", sha=sha, verdict="PASS" if sha == old else "FAIL", on_main=True
            ),
        )
        assert _choose("http://localhost", repo, head) == (1, "")

    def test_a_passing_merge_side_commit_is_not_selected(
        self, history: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo, (head, mid, old) = history  # noqa: RUF059
        _git(repo, "checkout", "-qb", "side", mid)
        _git(
            repo,
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.invalid",
            "commit",
            "--allow-empty",
            "-qm",
            "side commit",
        )
        side = _git(repo, "rev-parse", "HEAD")
        _git(repo, "checkout", "-q", "main")
        _git(
            repo,
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.invalid",
            "merge",
            "--no-ff",
            "-qm",
            "merge side",
            "side",
        )
        merge = _git(repo, "rev-parse", "HEAD")
        monkeypatch.setattr(
            select_engine,
            "judge",
            lambda _api, sha, _token: select_engine.published_sha.Report(
                path="select",
                sha=sha,
                verdict="PASS" if sha in (side, old) else "FAIL",
                on_main=True,
            ),
        )
        assert _choose("http://localhost", repo, merge) == (0, f"sha={old}\nfallback=true\n")


def _sync() -> dict[str, Any]:
    text = (_ROOT / ".github" / "workflows" / "sync.yml").read_text(encoding="utf-8")
    return dict(yaml.safe_load(text)["jobs"])


class TestWiring:
    def test_the_sync_job_runs_only_the_chosen_engine(self) -> None:
        jobs = _sync()
        sync = jobs["sync"]
        assert "select_engine" in sync["needs"]
        assert "needs.select_engine.result == 'success'" in sync["if"]
        checkout = sync["steps"][1]
        assert checkout["name"] == "Checkout lovspor (engine)"
        assert checkout["with"]["ref"] == "${{ needs.select_engine.outputs.sha }}"
        assert sync["env"]["ENGINE_SHA"] == "${{ needs.select_engine.outputs.sha }}"

    def test_the_choice_runs_without_the_write_key(self) -> None:
        job = _sync()["select_engine"]
        assert "environment" not in job
        assert job["permissions"] == {"contents": "read", "issues": "write"}
        assert "secrets." not in json.dumps(job)

    def test_a_missing_chooser_stops_the_night_instead_of_running_the_head(self) -> None:
        steps = _sync()["select_engine"]["steps"]
        choose = next(step for step in steps if step.get("id") == "choose")["run"]
        fallback = choose.split("else", 1)[1]
        assert "exit 1" in fallback
        assert "GITHUB_OUTPUT" not in fallback

    def test_only_a_full_sha_reaches_the_engine_checkout(self) -> None:
        sync = _sync()["sync"]
        assert "needs.select_engine.outputs.sha != ''" in sync["if"]
        guard, checkout = sync["steps"][0], sync["steps"][1]
        assert "^[0-9a-f]{40}$" in guard["run"] and "exit 1" in guard["run"]
        assert checkout["name"] == "Checkout lovspor (engine)"

    def test_a_cancelled_or_failed_choice_files_the_issue(self) -> None:
        steps = _sync()["select_engine"]["steps"]
        report = next(
            step for step in steps if step["name"] == "Report a night with no engine to run"
        )
        assert report["if"] == "failure() || cancelled()"

    def test_the_engine_identity_recorded_is_the_chosen_commit(self) -> None:
        text = json.dumps(_sync()["sync"])
        assert '--run \\"$ENGINE_SHA:$GITHUB_RUN_ID\\"' in text
        assert '--expected \\"$ENGINE_SHA\\"' in text
