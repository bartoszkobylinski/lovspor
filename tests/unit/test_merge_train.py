"""scripts/ops/merge_train.py: the merge train (E10).

Served by a real local HTTP server that keeps GitHub's state for one repository: the
git data API behind the state ref (blobs, trees, commits, refs with fast-forward-only
updates), pull requests, check runs, the ruleset, compare, update-branch and merge.
The transport is real; only GitHub is a stand-in.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.util
import json
import re
import sys
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "ops" / "merge_train.py"
REQUIRED = ["test (3.12)", "test (3.13)", "test (3.14)", "fast-ci", "mutation"]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("merge_train", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


mt = _load()


def sha(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()  # noqa: S324 - test ids, not security


@dataclass
class Repo:
    """GitHub, as far as the train sees it."""

    objects: dict[str, Any] = field(default_factory=dict)
    refs: dict[str, str] = field(default_factory=dict)
    pulls: dict[int, dict[str, Any]] = field(default_factory=dict)
    checks: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    compare: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    calls: list[tuple[str, str, Any]] = field(default_factory=list)
    fail_next: list[int] = field(default_factory=list)
    parents: dict[str, list[str]] = field(default_factory=dict)
    behind: dict[str, int] = field(default_factory=dict)

    def pr(self, number: int, head: str, **over: Any) -> None:
        pull = {
            "number": number,
            "state": "open",
            "merged": False,
            "head": {"sha": head},
            "base": {"ref": "main"},
            "mergeable_state": "clean",
            "labels": [],
        }
        pull.update(over)
        self.pulls[number] = pull
        self.compare.setdefault(
            head,
            [
                {
                    "filename": f"src/f{number}.py",
                    "status": "modified",
                    "patch": f"@@ -1,2 +1,2 @@\n-a\n+b{number}",
                }
            ],
        )

    def green(self, head: str, **over: str) -> None:
        names = [*REQUIRED, "ready"]
        self.checks[head] = [
            {
                "id": i + 1,
                "name": n,
                "status": "completed",
                "conclusion": over.get(n, "success"),
                "app": {"id": 15368},
            }
            for i, n in enumerate(names)
        ]


class _Handler(BaseHTTPRequestHandler):
    repo: Repo

    def _send(self, code: int, body: Any = None) -> None:
        data = b"" if body is None else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> Any:
        length = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(length)) if length else None

    def do_GET(self) -> None:
        self._route("GET")

    def do_POST(self) -> None:
        self._route("POST")

    def do_PUT(self) -> None:
        self._route("PUT")

    def do_PATCH(self) -> None:
        self._route("PATCH")

    def log_message(self, *_: object) -> None:
        pass

    def _route(self, method: str) -> None:
        repo, body = self.repo, self._body()
        path = self.path.split("/repos/o/r", 1)[1]
        repo.calls.append((method, path, body))
        if repo.fail_next:
            code = repo.fail_next.pop(0)
            self.send_response(code)
            if code == 429:
                self.send_header("Retry-After", "0")
            self.end_headers()
            self.wfile.write(b'{"message": "injected"}')
            return
        for pattern, handler in ROUTES:
            match = re.fullmatch(pattern[1], path)
            if pattern[0] == method and match:
                code, answer = handler(repo, body, *match.groups())
                self._send(code, answer)
                return
        self._send(404, {"message": f"no route {method} {path}"})


def _blob(repo: Repo, body: Any) -> tuple[int, Any]:
    key = sha("blob" + body["content"])
    repo.objects[key] = {"content": base64.b64encode(body["content"].encode()).decode()}
    return 201, {"sha": key}


def _tree(repo: Repo, body: Any) -> tuple[int, Any]:
    key = sha("tree" + json.dumps(body))
    repo.objects[key] = {"tree": body["tree"]}
    return 201, {"sha": key}


def _commit(repo: Repo, body: Any) -> tuple[int, Any]:
    key = sha("commit" + json.dumps(body))
    repo.objects[key] = {"tree": {"sha": body["tree"]}}
    repo.parents[key] = body["parents"]
    return 201, {"sha": key}


def _get_object(repo: Repo, _: Any, key: str) -> tuple[int, Any]:
    return (200, repo.objects[key]) if key in repo.objects else (404, {})


def _get_ref(repo: Repo, _: Any, name: str) -> tuple[int, Any]:
    return (200, {"object": {"sha": repo.refs[name]}}) if name in repo.refs else (404, {})


def _create_ref(repo: Repo, body: Any) -> tuple[int, Any]:
    name = body["ref"].removeprefix("refs/")
    if name in repo.refs:
        return 422, {"message": "Reference already exists"}
    repo.refs[name] = body["sha"]
    return 201, {}


def _update_ref(repo: Repo, body: Any, name: str) -> tuple[int, Any]:
    if repo.refs.get(name) not in repo.parents.get(body["sha"], []):
        return 422, {"message": "Update is not a fast forward"}
    repo.refs[name] = body["sha"]
    return 200, {}


def _pull(repo: Repo, _: Any, number: str) -> tuple[int, Any]:
    pull = repo.pulls.get(int(number))
    return (200, pull) if pull else (404, {})


def _checks(repo: Repo, _: Any, head: str, page: str) -> tuple[int, Any]:
    start = (int(page) - 1) * 100
    return 200, {"check_runs": repo.checks.get(head, [])[start : start + 100]}


def _rules(repo: Repo, _: Any) -> tuple[int, Any]:
    checks = [{"context": c, "integration_id": 15368} for c in REQUIRED]
    return 200, [
        {"type": "required_status_checks", "parameters": {"required_status_checks": checks}}
    ]


def _compare(repo: Repo, _: Any, base: str, head: str) -> tuple[int, Any]:
    return 200, {"files": repo.compare.get(head, []), "behind_by": repo.behind.get(head, 0)}


def _update_branch(repo: Repo, body: Any, number: str) -> tuple[int, Any]:
    pull = repo.pulls[int(number)]
    if body.get("expected_head_sha") != pull["head"]["sha"]:
        return 422, {"message": "expected head sha did not match"}
    new = sha("refresh" + pull["head"]["sha"])
    repo.compare[new] = repo.compare[pull["head"]["sha"]]
    pull["head"]["sha"], pull["mergeable_state"] = new, "blocked"
    return 202, {}


def _merge(repo: Repo, body: Any, number: str) -> tuple[int, Any]:
    pull = repo.pulls[int(number)]
    if body.get("sha") != pull["head"]["sha"] or pull["mergeable_state"] not in (
        "clean",
        "has_hooks",
    ):
        return 409, {"message": "Head branch was modified"}
    pull["merged"], pull["state"] = True, "closed"
    return 200, {"sha": sha("merged" + number), "merged": True}


def _label(repo: Repo, body: Any, number: str) -> tuple[int, Any]:
    repo.pulls[int(number)]["labels"].append({"name": body["labels"][0]})
    return 200, []


ROUTES = [
    (("POST", r"/git/blobs"), _blob),
    (("POST", r"/git/trees"), _tree),
    (("POST", r"/git/commits"), _commit),
    (("GET", r"/git/(?:blobs|trees|commits)/(\w+)"), _get_object),
    (("GET", r"/git/ref/(.+)"), _get_ref),
    (("POST", r"/git/refs"), _create_ref),
    (("PATCH", r"/git/refs/(.+)"), _update_ref),
    (("GET", r"/pulls/(\d+)"), _pull),
    (("GET", r"/commits/(\w+)/check-runs\?.*page=(\d+)"), _checks),
    (("GET", r"/rules/branches/main"), _rules),
    (("GET", r"/compare/([^.]+)\.\.\.(\w+)\?.*"), _compare),
    (("PUT", r"/pulls/(\d+)/update-branch"), _update_branch),
    (("PUT", r"/pulls/(\d+)/merge"), _merge),
    (("POST", r"/issues/(\d+)/labels"), _label),
]


@pytest.fixture
def repo() -> Iterator[tuple[Any, Repo]]:
    state = Repo()
    handler = type("Handler", (_Handler,), {"repo": state})
    server = HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    gh = mt.GitHub(f"http://127.0.0.1:{server.server_port}", "o/r", None, retries=1, pause=0)
    yield gh, state
    server.shutdown()


def _args(**over: Any) -> argparse.Namespace:
    base = {
        "pr": [],
        "private_note": None,
        "chain": False,
        "reason": "",
        "json": False,
    }
    base |= {"dry_run": False, "once": False, "max_minutes": 0.02, "poll": 0.0}
    return argparse.Namespace(**(base | over))


H1, H2, H3 = sha("h1"), sha("h2"), sha("h3")


def _queue(gh: Any, *prs: int, chain: bool = False) -> None:
    mt.enqueue(gh, _args(pr=list(prs), chain=chain))


def _item(gh: Any, pr: int) -> Any:
    return mt.read_state(gh)[0].item(pr)


def _adv(gh: Any, pr: int) -> Any:
    """One step as a runner holding the lease."""
    mt.mutate(gh, mt.take_lease("t"))
    try:
        return mt.advance(gh, pr, "t")
    finally:
        mt.mutate(gh, mt.drop_lease("t"))


class TestState:
    def test_a_fresh_repository_has_an_empty_state(self, repo: Any) -> None:
        gh, _ = repo
        state, version = mt.read_state(gh)
        assert (state.items, state.lease, version) == ([], None, None)

    def test_a_written_state_reads_back(self, repo: Any) -> None:
        gh, _ = repo
        state = mt.State()
        state.note("hello")
        mt.write_state(gh, state, None)
        assert mt.read_state(gh)[0].log[-1].endswith("hello")

    def test_two_writers_of_one_version_cannot_both_win(self, repo: Any) -> None:
        gh, _ = repo
        first = mt.write_state(gh, mt.State(), None)
        mt.write_state(gh, mt.State(log=["a"]), first)
        with pytest.raises(mt.StaleStateError):
            mt.write_state(gh, mt.State(log=["b"]), first)
        assert mt.read_state(gh)[0].log == ["a"]

    def test_a_writer_that_lost_retries_on_the_new_version(self, repo: Any) -> None:
        gh, _ = repo
        mt.write_state(gh, mt.State(), None)
        calls = []

        def change(state: Any) -> None:
            calls.append(1)
            if len(calls) == 1:
                version = mt.read_state(gh)[1]
                mt.write_state(gh, mt.State(log=["other"]), version)
            state.note("mine")

        result = mt.mutate(gh, change)
        assert len(calls) == 2
        assert result.log[0] == "other"


class TestLease:
    def test_a_live_lease_of_another_runner_refuses(self, repo: Any) -> None:
        gh, _ = repo
        mt.mutate(gh, mt.take_lease("a"))
        with pytest.raises(mt.BusyError):
            mt.mutate(gh, mt.take_lease("b"))

    def test_an_expired_lease_is_taken_over(self, repo: Any) -> None:
        gh, _ = repo
        past = (datetime.now(UTC) - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        mt.write_state(gh, mt.State(lease={"holder": "crashed", "expires": past}), None)
        mt.mutate(gh, mt.take_lease("b"))
        assert mt.read_state(gh)[0].lease["holder"] == "b"

    def test_only_the_holder_drops_its_lease(self, repo: Any) -> None:
        gh, _ = repo
        mt.mutate(gh, mt.take_lease("a"))
        mt.mutate(gh, mt.drop_lease("b"))
        assert mt.read_state(gh)[0].lease["holder"] == "a"
        mt.mutate(gh, mt.drop_lease("a"))
        assert mt.read_state(gh)[0].lease is None

    def test_run_refuses_while_another_runner_is_live(self, repo: Any) -> None:
        gh, _ = repo
        mt.mutate(gh, mt.take_lease("elsewhere"))
        with pytest.raises(mt.BusyError):
            mt.run(gh, _args())


class TestAuthorisation:
    def test_enqueue_records_structured_metadata_and_the_approved_head(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1)
        _queue(gh, 1)
        state = mt.read_state(gh)[0]
        item = state.item(1)
        grant = state.authorisations[0]
        assert (item.approved_head, item.status) == (H1, "queued")
        assert item.authorisation == grant["id"]
        assert grant["prs"] == [1] and grant["approved_heads"] == {"1": H1}
        assert grant["status"] == "active" and "not authenticated" in grant["source"]

    def test_the_owners_words_never_enter_the_public_state(
        self, repo: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        gh, github = repo
        github.pr(1, H1)
        monkeypatch.setattr(mt, "PRIVATE_NOTES", tmp_path / "notes.jsonl")
        secret = "owner: merge #1, and the private reason is XYZZY"
        mt.enqueue(gh, _args(pr=[1], private_note=secret))
        public = json.dumps(list(github.objects.values()))
        assert "XYZZY" not in public
        assert "XYZZY" in (tmp_path / "notes.jsonl").read_text()

    def test_a_closed_pr_cannot_be_authorised(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1, state="closed")
        with pytest.raises(mt.TrainError):
            _queue(gh, 1)

    def test_a_duplicate_request_changes_nothing(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1)
        _queue(gh, 1)
        _queue(gh, 1)
        state = mt.read_state(gh)[0]
        assert len(state.items) == 1
        assert state.log[-1].endswith("already queued at " + H1[:8])

    def test_a_chain_waits_in_order(self, repo: Any) -> None:
        gh, github = repo
        for n, head in ((1, H1), (2, H2), (3, H3)):
            github.pr(n, head)
        _queue(gh, 1, 2, 3, chain=True)
        assert [i.after for i in mt.read_state(gh)[0].items] == [None, 1, 2]

    def test_revoke_ends_the_authorisation(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1)
        _queue(gh, 1)
        mt.revoke(gh, _args(pr=[1], reason="owner withdrew"))
        state = mt.read_state(gh)[0]
        assert state.item(1).status == "revoked"
        assert state.authorisations[0]["status"] == "revoked"
        assert "owner withdrew" not in json.dumps(mt.asdict(state))

    def test_a_green_pr_nobody_queued_is_never_touched(self, repo: Any) -> None:
        gh, github = repo
        github.pr(9, H1)
        github.green(H1)
        mt.run(gh, _args())
        assert not [c for c in github.calls if c[0] == "PUT"]


class TestMerge:
    def test_a_fresh_green_pr_merges_pinned_to_its_head_by_squash(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1)
        github.green(H1)
        _queue(gh, 1)
        mt.run(gh, _args())
        merges = [c for c in github.calls if c[0] == "PUT" and c[1].endswith("/merge")]
        assert merges == [("PUT", "/pulls/1/merge", {"merge_method": "squash", "sha": H1})]
        assert _item(gh, 1).status == "merged"

    def test_a_behind_pr_is_refreshed_with_its_head_pinned(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1, mergeable_state="behind")
        _queue(gh, 1)
        _adv(gh, 1)
        assert ("PUT", "/pulls/1/update-branch", {"expected_head_sha": H1}) in github.calls
        assert _item(gh, 1).refreshes == 1

    def test_a_new_head_without_a_checkout_to_prove_it_stops(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1)
        _queue(gh, 1)
        github.pulls[1]["head"]["sha"] = H2
        github.green(H2)
        _adv(gh, 1)
        assert _item(gh, 1).status == "blocked"
        assert "needs re-authorisation" in _item(gh, 1).note
        assert not [c for c in github.calls if c[1].endswith("/merge")]

    def test_an_unproven_head_is_stopped_before_any_refresh(self, repo: Any) -> None:
        """Sandbox, 2026-12-21 (#69): a PR with new code was refreshed first and refused
        after, spending a matrix on a change nobody approved."""
        gh, github = repo
        github.pr(1, H1)
        _queue(gh, 1)
        github.pulls[1].update(head={"sha": H2}, mergeable_state="behind")
        _adv(gh, 1)
        assert _item(gh, 1).status == "blocked"
        assert not [c for c in github.calls if c[1].endswith("/update-branch")]

    def test_dry_run_reads_only(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1)
        github.green(H1)
        _queue(gh, 1)
        before = len(github.calls)
        mt.run(gh, _args(dry_run=True))
        assert all(c[0] == "GET" for c in github.calls[before:])


class TestNeverMergesWithoutEvidence:
    @pytest.mark.parametrize("name", [*REQUIRED, "ready"])
    @pytest.mark.parametrize(
        "conclusion", ["failure", "cancelled", "skipped", "neutral", "timed_out"]
    )
    def test_any_required_check_or_ready_not_success_blocks(
        self, repo: Any, name: str, conclusion: str
    ) -> None:
        gh, github = repo
        github.pr(1, H1)
        github.green(H1, **{name: conclusion})
        _queue(gh, 1)
        _adv(gh, 1)
        assert _item(gh, 1).status == "blocked"
        assert not [c for c in github.calls if c[1].endswith("/merge")]

    def test_a_green_workflow_without_the_required_checks_waits(self, repo: Any) -> None:
        """The E5 failure: Test succeeded with its matrix skipped, so no test (3.x)."""
        gh, github = repo
        github.pr(1, H1, mergeable_state="blocked")
        github.checks[H1] = [
            {
                "id": 1,
                "name": "ready",
                "status": "completed",
                "conclusion": "success",
                "app": {"id": 15368},
            }
        ]
        _queue(gh, 1)
        step = _adv(gh, 1)
        assert (step.status, step.act) == ("validating", None)

    def test_a_check_from_another_app_is_no_evidence(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1)
        github.green(H1)
        github.checks[H1][0]["app"] = {"id": 1}
        _queue(gh, 1)
        assert _adv(gh, 1).act is None

    def test_the_newest_run_of_a_name_decides(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1)
        github.green(H1)
        github.checks[H1].append(
            {
                "id": 99,
                "name": "test (3.12)",
                "status": "completed",
                "conclusion": "failure",
                "app": {"id": 15368},
            }
        )
        _queue(gh, 1)
        _adv(gh, 1)
        assert _item(gh, 1).status == "blocked"

    @pytest.mark.parametrize("label", sorted(mt.BLOCKING_LABELS))
    def test_a_blocking_label_blocks(self, repo: Any, label: str) -> None:
        gh, github = repo
        github.pr(1, H1, labels=[{"name": label}])
        github.green(H1)
        _queue(gh, 1)
        _adv(gh, 1)
        assert _item(gh, 1).status == "blocked"

    @pytest.mark.parametrize(
        ("state", "status"),
        [("dirty", "blocked"), ("unstable", "blocked"), ("unknown", "validating")],
    )
    def test_a_pr_github_will_not_merge_cleanly_is_not_merged(
        self, repo: Any, state: str, status: str
    ) -> None:
        gh, github = repo
        github.pr(1, H1, mergeable_state=state)
        github.green(H1)
        _queue(gh, 1)
        _adv(gh, 1)
        assert _item(gh, 1).status == status
        assert not [c for c in github.calls if c[1].endswith("/merge")]

    def test_main_moving_again_and_again_stops_the_pr(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1, mergeable_state="behind")
        _queue(gh, 1)
        for _ in range(mt.MAX_REFRESHES + 1):
            # The refresh's own head is proven in test_merge_train_proof.py; here only
            # the count matters, so the head stays the approved one.
            github.pulls[1]["head"]["sha"] = H1
            github.pulls[1]["mergeable_state"] = "behind"
            _adv(gh, 1)
        assert _item(gh, 1).status == "blocked"
        assert len([c for c in github.calls if c[1].endswith("/update-branch")]) == mt.MAX_REFRESHES


class TestRequiredReview:
    def test_blocked_with_every_check_green_waits_briefly_then_says_why(self, repo: Any) -> None:
        """A CODEOWNERS path of a PR the owner's account wrote: GitHub waits for a review
        the author cannot give. After a short grace (GitHub recomputes its merge state
        once the last check ends) the PR stops with the reason instead of holding the
        train for hours."""
        gh, github = repo
        github.pr(1, H1, mergeable_state="blocked")
        github.green(H1)
        _queue(gh, 1)
        assert _adv(gh, 1).status == "validating"
        TestWaiting._stale(None, gh, 1, int(mt.BLOCKED_GRACE_MINUTES) + 1)  # type: ignore[arg-type]
        _adv(gh, 1)
        assert _item(gh, 1).status == "blocked"
        assert "required review" in _item(gh, 1).note

    def test_has_hooks_is_mergeable(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1, mergeable_state="has_hooks")
        github.green(H1)
        _queue(gh, 1)
        assert _adv(gh, 1).act == "merge"


class TestWaiting:
    def _stale(self, gh: Any, pr: int, minutes: int) -> None:
        def change(state: Any) -> None:
            item = state.item(pr)
            when = datetime.now(UTC) - timedelta(minutes=minutes)
            item.waiting_since = when.strftime("%Y-%m-%dT%H:%M:%SZ")

        mt.mutate(gh, change)

    @staticmethod
    def _ready(minutes_ago: int) -> dict[str, Any]:
        done = (datetime.now(UTC) - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
        return {
            "id": 1,
            "name": "ready",
            "status": "completed",
            "conclusion": "success",
            "completed_at": done,
            "app": {"id": 15368},
        }

    def test_a_matrix_that_never_starts_after_ready_gets_the_fallback_label_once(
        self, repo: Any
    ) -> None:
        gh, github = repo
        github.pr(1, H1, mergeable_state="blocked")
        github.checks[H1] = [self._ready(int(mt.FALLBACK_AFTER_MINUTES) + 1)]
        _queue(gh, 1)
        _adv(gh, 1)
        _adv(gh, 1)
        labels = [c for c in github.calls if "/labels" in c[1]]
        assert labels == [("POST", "/issues/1/labels", {"labels": ["merge-gate"]})]

    def test_no_fallback_while_the_pipeline_has_not_reached_ready(self, repo: Any) -> None:
        """Sandbox, 2026-12-21: a time-based fallback fired while E9's own matrix was
        on its way, and a second matrix ran for nothing."""
        gh, github = repo
        github.pr(1, H1, mergeable_state="blocked")
        github.checks[H1] = [
            {"id": 1, "name": "fast-ci", "status": "in_progress", "app": {"id": 15368}}
        ]
        _queue(gh, 1)
        _adv(gh, 1)
        self._stale(gh, 1, int(mt.FALLBACK_AFTER_MINUTES) + 5)
        _adv(gh, 1)
        assert not [c for c in github.calls if "/labels" in c[1]]

    def test_fallback_waits_for_ready_to_age_even_if_head_waited_longer(self) -> None:
        item = mt.Item(1, H1, "auth-test", mt._now())
        item.waiting_head = H1
        item.waiting_since = (
            datetime.now(UTC) - timedelta(minutes=mt.FALLBACK_AFTER_MINUTES + 5)
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
        stalled = mt.matrix_stalled({"ready": self._ready(0)})
        step = mt._waiting(item, H1, "matrix missing", stalled)
        assert step.status == "validating"
        assert step.act is None

    @pytest.mark.parametrize("conclusion", ["failure", "cancelled", None])
    def test_unsuccessful_ready_never_requests_fallback(self, conclusion: str | None) -> None:
        ready = self._ready(int(mt.FALLBACK_AFTER_MINUTES) + 5)
        ready["conclusion"] = conclusion
        assert not mt.matrix_stalled({"ready": ready})

    @pytest.mark.parametrize("name", ["test shard (3.12, 1/4)", "test (3.12)"])
    def test_no_fallback_while_the_matrix_is_queued_or_running(self, repo: Any, name: str) -> None:
        gh, github = repo
        github.pr(1, H1, mergeable_state="blocked")
        github.checks[H1] = [
            self._ready(int(mt.FALLBACK_AFTER_MINUTES) + 5),
            {"id": 2, "name": name, "status": "queued", "app": {"id": 15368}},
        ]
        _queue(gh, 1)
        _adv(gh, 1)
        assert not [c for c in github.calls if "/labels" in c[1]]

    def test_checks_that_never_finish_end_in_blocked(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1, mergeable_state="blocked")
        _queue(gh, 1)
        _adv(gh, 1)
        self._stale(gh, 1, mt.CHECK_WAIT_MINUTES + 1)
        _adv(gh, 1)
        assert _item(gh, 1).status == "blocked"


class TestQueue:
    def test_an_external_merge_is_recorded_not_repeated(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1)
        _queue(gh, 1)
        github.pulls[1].update(merged=True, state="closed", merge_commit_sha="abc")
        _adv(gh, 1)
        assert _item(gh, 1).status == "merged"

    def test_a_closed_pr_is_dropped(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1)
        _queue(gh, 1)
        github.pulls[1]["state"] = "closed"
        _adv(gh, 1)
        assert _item(gh, 1).status == "dropped"

    def test_a_blocked_first_pr_does_not_starve_the_next(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1, mergeable_state="dirty")
        github.pr(2, H2)
        github.green(H2)
        _queue(gh, 1, 2)
        mt.run(gh, _args())
        assert (_item(gh, 1).status, _item(gh, 2).status) == ("blocked", "merged")

    def test_a_chain_member_waits_for_its_predecessor_and_its_base(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1, mergeable_state="dirty")
        github.pr(2, H2, base={"ref": "feat/one"})
        _queue(gh, 1, 2, chain=True)
        mt.run(gh, _args())
        assert _item(gh, 1).status == "blocked"
        assert _item(gh, 2).status == "blocked"
        assert "#1 ended blocked" in _item(gh, 2).note

    def test_a_chain_merges_in_order_once_retargeted(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1)
        github.pr(2, H2, base={"ref": "feat/one"})
        github.green(H1)
        github.green(H2)
        _queue(gh, 1, 2, chain=True)
        assert mt.candidates(mt.read_state(gh)[0])[0].pr == 1
        _adv(gh, 1)
        github.pulls[2]["base"] = {"ref": "main"}
        mt.run(gh, _args())
        merges = [c[1] for c in github.calls if c[1].endswith("/merge")]
        assert merges == ["/pulls/1/merge", "/pulls/2/merge"]

    def test_a_pr_waiting_for_its_base_yields_to_the_next(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1, base={"ref": "feat/x"})
        github.pr(2, H2)
        github.green(H2)
        _queue(gh, 1, 2)
        mt.run(gh, _args(max_minutes=0.005))
        assert (_item(gh, 1).status, _item(gh, 2).status) == ("queued", "merged")


class TestResilience:
    def test_a_server_error_is_retried(self, repo: Any) -> None:
        gh, github = repo
        github.fail_next = [502]
        assert mt.read_state(gh)[1] is None

    def test_a_refusal_is_not_retried(self, repo: Any) -> None:
        gh, github = repo
        github.fail_next = [403, 403]
        with pytest.raises(mt.TrainError):
            mt.read_state(gh)
        assert len(github.calls) == 1

    @pytest.mark.parametrize(
        ("text", "transient"),
        [
            ("GET x: HTTP 502 b''", True),
            ("GET x: HTTP 429 b''", True),
            ("x: API rate limit exceeded", True),
            ("GET x: HTTP 404 b''", False),
            ("GET x: HTTP 422 b''", False),
            ("GET x: timed out", True),
        ],
    )
    def test_what_is_worth_a_retry(self, text: str, transient: bool) -> None:
        assert mt._transient(mt.TrainError(text)) is transient

    def test_a_pr_that_keeps_failing_is_blocked_and_the_next_one_merges(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1)
        github.pr(2, H2)
        github.green(H2)
        _queue(gh, 1, 2)
        del github.pulls[1]
        mt.run(gh, _args())
        assert (_item(gh, 1).status, _item(gh, 2).status) == ("blocked", "merged")
        assert mt.read_state(gh)[0].lease is None

    def test_an_outage_does_not_block_the_queue(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1)
        _queue(gh, 1)
        for _ in range(mt.MAX_ERRORS + 1):
            mt.mutate(gh, mt._failed(1, mt.TrainError("GET /pulls/1: HTTP 502 b''")))
        assert _item(gh, 1).status == "queued"
        assert _item(gh, 1).errors == 0

    def test_an_outage_that_never_ends_blocks_eventually(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1)
        _queue(gh, 1)
        for _ in range(mt.MAX_OUTAGES):
            mt.mutate(gh, mt._failed(1, mt.TrainError("git could not fetch main (retried later)")))
        assert _item(gh, 1).status == "blocked"

    def test_a_rate_limit_waits_for_retry_after_and_retries(self, repo: Any) -> None:
        gh, github = repo
        github.fail_next = [429]
        assert mt.read_state(gh)[1] is None

    def test_a_write_without_an_answer_is_not_sent_again(self) -> None:
        assert mt._transient(mt.TrainError("PUT /pulls/1/merge: timed out"), "PUT") is False
        assert mt._transient(mt.TrainError("GET /pulls/1: timed out"), "GET") is True

    def test_a_refresh_counts_even_if_the_runner_dies_after_it(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1, mergeable_state="behind")
        _queue(gh, 1)
        real = mt.act

        def crash(*_: Any) -> str:
            raise mt.TrainError("PUT update-branch: HTTP 422 b''")

        mt.act = crash
        try:
            with pytest.raises(mt.TrainError):
                _adv(gh, 1)
        finally:
            mt.act = real
        assert _item(gh, 1).refreshes == 1

    def test_check_runs_beyond_the_first_page_count(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1)
        github.checks[H1] = [
            {
                "id": i,
                "name": f"other {i}",
                "status": "completed",
                "conclusion": "success",
                "app": {"id": 15368},
            }
            for i in range(100, 200)
        ]
        github.checks[H1] += [
            {
                "id": 900 + i,
                "name": n,
                "status": "completed",
                "conclusion": "success",
                "app": {"id": 15368},
            }
            for i, n in enumerate([*REQUIRED, "ready"])
        ]
        _queue(gh, 1)
        assert _adv(gh, 1).act == "merge"


class TestRaces:
    """Independent review of the first draft: a revoke or a new head between plan and act."""

    def test_a_stale_clean_answer_does_not_merge_a_head_behind_main(self, repo: Any) -> None:
        """GitHub's merge state lags after main moves; the bypass would merge anyway."""
        gh, github = repo
        github.pr(1, H1)
        github.green(H1)
        github.behind[H1] = 1
        _queue(gh, 1)
        assert _adv(gh, 1).status == "validating"
        assert not [c for c in github.calls if c[1].endswith("/merge")]

    def test_a_late_step_does_not_end_a_fresh_authorisation(
        self, repo: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        gh, github = repo
        github.pr(1, H1, mergeable_state="dirty")
        _queue(gh, 1)
        real = mt.plan

        def reauthorise_meanwhile(*a: Any) -> Any:
            out = real(*a)
            github.pulls[1]["head"]["sha"] = H2
            github.pr(1, H2, mergeable_state="dirty")
            mt.enqueue(gh, _args(pr=[1]))
            return out

        monkeypatch.setattr(mt, "plan", reauthorise_meanwhile)
        _adv(gh, 1)
        item = _item(gh, 1)
        assert (item.approved_head, item.status) == (H2, "queued")

    def test_a_revoke_during_the_plan_stops_the_merge(
        self, repo: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        gh, github = repo
        github.pr(1, H1)
        github.green(H1)
        _queue(gh, 1)
        real = mt.plan

        def revoke_meanwhile(*a: Any) -> Any:
            out = real(*a)
            mt.revoke(gh, _args(pr=[1], reason="owner withdrew"))
            return out

        monkeypatch.setattr(mt, "plan", revoke_meanwhile)
        mt.mutate(gh, mt.take_lease("t"))
        with pytest.raises(mt.AbortError):
            mt.advance(gh, 1, "t")
        assert not [c for c in github.calls if c[1].endswith("/merge")]
        assert _item(gh, 1).status == "revoked"

    def test_a_new_head_just_before_the_merge_stops_it(
        self, repo: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        gh, github = repo
        github.pr(1, H1)
        github.green(H1)
        _queue(gh, 1)
        real = mt.plan

        def push_meanwhile(*a: Any) -> Any:
            out = real(*a)
            github.pulls[1]["head"]["sha"] = H2
            return out

        monkeypatch.setattr(mt, "plan", push_meanwhile)
        step = _adv(gh, 1)
        assert step.status == "validating"
        assert not [c for c in github.calls if c[1].endswith("/merge")]

    def test_a_runner_that_lost_its_lease_does_not_act(self, repo: Any) -> None:
        gh, github = repo
        github.pr(1, H1)
        github.green(H1)
        _queue(gh, 1)
        mt.mutate(gh, mt.take_lease("other"))
        with pytest.raises(mt.AbortError):
            mt.advance(gh, 1, "t")
        assert not [c for c in github.calls if c[1].endswith("/merge")]

    def test_a_merge_whose_answer_was_lost_is_recorded_from_github(
        self, repo: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        gh, github = repo
        github.pr(1, H1)
        github.green(H1)
        _queue(gh, 1)
        real = mt.act

        def lost(gh_: Any, item: Any, step: Any, head: str) -> str:
            real(gh_, item, step, head)
            raise mt.TrainError("PUT merge: timed out")

        monkeypatch.setattr(mt, "act", lost)
        _adv(gh, 1)
        assert _item(gh, 1).status == "merged"


class TestCli:
    def test_only_https_or_this_machine(self) -> None:
        with pytest.raises(SystemExit):
            mt.parse(["--api", "http://example.com", "status"])
        assert mt.parse(["--api", "http://127.0.0.1:1", "status"]).command == "status"

    def test_a_busy_train_exits_3_and_an_error_2(
        self, repo: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        gh, _ = repo
        mt.mutate(gh, mt.take_lease("elsewhere"))
        argv = ["--api", gh.api, "--repo", "o/r", "--mirror", str(tmp_path / "m.git"), "run"]
        assert mt.main(argv) == 3
        assert mt.main(["--api", "http://127.0.0.1:9", "--repo", "o/r", "status"]) == 2

    @pytest.mark.parametrize(
        ("env", "api", "gh", "token"),
        [
            ("", mt.API, "echo from-gh", "from-gh"),
            ("", mt.API + "/", "echo from-gh", "from-gh"),
            ("given", mt.API, "echo from-gh", "given"),
            ("", mt.API, "echo half; exit 1", None),
            ("", mt.API, "exit 0", None),
            ("", mt.API, None, None),
            ("", "https://ghe.example.com", "echo from-gh", None),
            ("given", "http://127.0.0.1:9", "echo from-gh", "given"),
        ],
    )
    def test_the_token_comes_from_the_environment_or_gh(
        self,
        env: str,
        api: str,
        gh: str | None,
        token: str | None,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        if gh is not None:
            fake = tmp_path / "gh"
            check = '[ "$*" = "auth token --hostname github.com" ] || exit 9'
            fake.write_text(f"#!/bin/sh\n{check}\n{gh}\n")
            fake.chmod(0o755)
        monkeypatch.setenv("PATH", str(tmp_path))
        monkeypatch.setenv("GH_TOKEN", env)
        assert mt._token(api) == token

    @pytest.mark.parametrize(
        ("api", "env", "expected", "invoked"),
        [
            (mt.API, None, "from-gh", True),
            (mt.API, "explicit", "explicit", False),
            ("https://ghe.example.com", None, None, False),
        ],
    )
    def test_main_passes_selected_token_to_command(
        self,
        api: str,
        env: str | None,
        expected: str | None,
        invoked: bool,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        marker = tmp_path / "invoked"
        fake = tmp_path / "gh"
        fake.write_text(f"#!/bin/sh\ntouch '{marker}'\necho '  from-gh  '\n")
        fake.chmod(0o755)
        monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
        if env is None:
            monkeypatch.delenv("GH_TOKEN", raising=False)
        else:
            monkeypatch.setenv("GH_TOKEN", env)
        received: list[Any] = []
        monkeypatch.setitem(mt.COMMANDS, "status", lambda gh, args: received.append(gh) or 0)

        assert mt.main(["--api", api, "--repo", "o/r", "status"]) == 0
        assert len(received) == 1
        assert received[0].api == api
        assert received[0].token == expected
        assert marker.exists() is invoked

    def test_gh_token_timeout_returns_no_token(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("GH_TOKEN", raising=False)

        def timeout(*args: Any, **kwargs: Any) -> Any:
            raise mt.subprocess.TimeoutExpired(args[0], kwargs["timeout"])

        monkeypatch.setattr(mt.subprocess, "run", timeout)
        assert mt._token(mt.API) is None

    def test_the_script_is_executable(self) -> None:
        assert SCRIPT.stat().st_mode & 0o111
