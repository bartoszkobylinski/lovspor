#!/usr/bin/env python3
"""Merge train: merge the PRs the owner named, one at a time, each on a fresh base (E10).

Why. `main` is `strict`: a PR merges only when its head contains `main`'s tip. Every
merge makes every other open PR BEHIND, and each refresh is a new head that needs the
whole required matrix again. Sessions that refresh and merge on their own race each
other and spend matrices on bases that are obsolete minutes later. The train takes
the PRs the owner authorised and brings one at a time to `main`: refresh it if it is
behind, wait for its required checks on that head, merge it pinned to that head, then
the next. A queued PR is not refreshed before its turn, so no matrix runs for a base
that is about to move. The owner says "merge #1401, #1402 and #1403"; a session runs
`enqueue` with those numbers and that sentence, then `run`.

Authorisation. Only `enqueue` grants it, for a PR the owner named, with the owner's
words recorded verbatim. A green or ready PR is never merged because it is green.
The train records the PR's own change at that moment (a fingerprint of its diff
against its base) and merges only while the change is the same: a refresh that only
brings `main` in is mechanical and needs no new word; anything else stops the PR
with `needs re-authorisation`.

State. One JSON document in the git ref `refs/merge-train/state` of the repository,
each version a commit whose parent is the previous one. A write is a fast-forward
update of the ref, so two writers that read the same version cannot both win: the
loser re-reads and retries. It survives crashes, restarts and other machines. The
run lease (holder, expiry) lives in the same document: one runner at a time, and an
expired lease is taken over.

Never: `--admin`, a bypass, a force-push, a ruleset or setting change, a merge without
every required check passed on the exact head merged.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.client
import itertools
import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta

API = "https://api.github.com"
REPO = "bartoszkobylinski/lovspor"
STATE_REF = "merge-train/state"
STATE_FILE = "state.json"
ACTIONS_APP = 15368
# Bounds; the environment may shorten them (a sandbox drill, a test).
LEASE_MINUTES = float(os.environ.get("MERGE_TRAIN_LEASE_MINUTES", "15"))
CHECK_WAIT_MINUTES = float(os.environ.get("MERGE_TRAIN_CHECK_WAIT_MINUTES", "120"))
FALLBACK_AFTER_MINUTES = float(os.environ.get("MERGE_TRAIN_FALLBACK_MINUTES", "20"))
BLOCKED_GRACE_MINUTES = float(os.environ.get("MERGE_TRAIN_BLOCKED_GRACE_MINUTES", "5"))
MAX_REFRESHES = 3
LOG_KEEP = 200
MAX_BACKOFF_SECONDS = 900.0
MAX_PAGES = 5
MAX_ERRORS = 3
MAX_FILES = 300  # GitHub's compare answer lists at most this many files
TERMINAL = frozenset({"merged", "blocked", "revoked", "dropped"})
MERGEABLE = frozenset({"clean", "has_hooks"})
BLOCKING_LABELS = frozenset({"needs-implementation-fix", "needs-human:pipeline"})
FALLBACK_LABEL = "merge-gate"
LOCAL = frozenset({"127.0.0.1", "localhost"})


class TrainError(Exception):
    """GitHub could not be read or written as the train needs."""


class StaleStateError(TrainError):
    """Another writer moved the state between this read and this write."""


class BusyError(TrainError):
    """Another runner holds a live lease."""


# --- GitHub ---------------------------------------------------------------


@dataclass
class GitHub:
    api: str
    repo: str
    token: str | None
    retries: int = 4
    pause: float = 2.0

    def call(self, method: str, path: str, body: object = None) -> object:
        for attempt in range(self.retries + 1):
            try:
                return self._once(method, path, body)
            except TrainError as error:
                if attempt == self.retries or not _transient(error, method):
                    raise
                time.sleep(_backoff(error, self.pause * (2**attempt)))
        raise TrainError("unreachable")  # pragma: no cover

    def _once(self, method: str, path: str, body: object) -> object:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(  # noqa: S310 - scheme checked in parse()
            f"{self.api}/repos/{self.repo}{path}", data=data, method=method
        )
        request.add_header("Accept", "application/vnd.github+json")
        if self.token:
            request.add_unredirected_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
                raw = response.read()
        except urllib.error.HTTPError as error:
            raise TrainError(_http_error(method, path, error)) from error
        except (OSError, http.client.HTTPException) as error:
            raise TrainError(f"{method} {path}: {error}") from error
        return json.loads(raw) if raw else None


def _http_error(method: str, path: str, error: urllib.error.HTTPError) -> str:
    text = f"{method} {path}: HTTP {error.code} {error.read()[:200]!r}"
    retry = error.headers.get("Retry-After") if error.headers else None
    if not retry and error.headers and error.headers.get("X-RateLimit-Remaining") == "0":
        reset = error.headers.get("X-RateLimit-Reset", "0")
        retry = str(max(1, int(reset) - int(time.time()))) if reset.isdigit() else "60"
    return f"{text} rate limit retry-after={retry}" if retry else text


def _backoff(error: TrainError, default: float) -> float:
    match = re.search(r"retry-after=(\d+)", str(error))
    return min(float(match.group(1)), MAX_BACKOFF_SECONDS) if match else default


def _transient(error: TrainError, method: str = "GET") -> bool:
    """Worth a retry: a server error or a rate limit; no answer at all only for a read.

    A write that got no answer may have happened (a merge, a refresh), so it is not
    sent again: the next pass reads what GitHub holds.
    """
    text = str(error)
    if re.search(r"HTTP (5\d\d|429)\b", text) or "rate limit" in text.lower():
        return True
    return "HTTP " not in text and method == "GET"


# --- state ----------------------------------------------------------------


@dataclass
class Item:
    pr: int
    approved_head: str
    fingerprint: str
    authorised_by: str
    authorised_at: str
    after: int | None = None
    status: str = "queued"
    note: str = ""
    refreshes: int = 0
    waiting_since: str | None = None
    waiting_head: str | None = None
    fallback_label: bool = False
    merged_as: str | None = None
    errors: int = 0


@dataclass
class State:
    items: list[Item] = field(default_factory=list)
    lease: dict[str, str] | None = None
    log: list[str] = field(default_factory=list)

    def item(self, pr: int) -> Item | None:
        return next((i for i in self.items if i.pr == pr), None)

    def note(self, line: str) -> None:
        self.log = [*self.log, f"{_now()} {line}"][-LOG_KEEP:]


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_time(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def state_from(data: dict[str, object]) -> State:
    items = [Item(**i) for i in data.get("items", [])]  # type: ignore[union-attr,arg-type]
    lease = data.get("lease")
    log = data.get("log", [])
    return State(items, lease if isinstance(lease, dict) else None, list(log))  # type: ignore[arg-type]


def read_state(gh: GitHub) -> tuple[State, str | None]:
    try:
        ref = gh.call("GET", f"/git/ref/{STATE_REF}")
    except TrainError as error:
        if "HTTP 404" in str(error):
            return State(), None
        raise
    commit_sha = ref["object"]["sha"]  # type: ignore[index]
    commit = gh.call("GET", f"/git/commits/{commit_sha}")
    tree = gh.call("GET", f"/git/trees/{commit['tree']['sha']}")  # type: ignore[index]
    entry = next(e for e in tree["tree"] if e["path"] == STATE_FILE)  # type: ignore[index]
    blob = gh.call("GET", f"/git/blobs/{entry['sha']}")
    return state_from(json.loads(base64.b64decode(blob["content"]))), commit_sha  # type: ignore[index]


def write_state(gh: GitHub, state: State, parent: str | None) -> str:
    text = json.dumps(asdict(state), indent=1, sort_keys=True) + "\n"
    blob = gh.call("POST", "/git/blobs", {"content": text, "encoding": "utf-8"})
    entry = {"path": STATE_FILE, "mode": "100644", "type": "blob", "sha": blob["sha"]}  # type: ignore[index]
    tree = gh.call("POST", "/git/trees", {"tree": [entry]})
    body = {
        "message": "merge-train state",
        "tree": tree["sha"],
        "parents": [parent] if parent else [],
    }  # type: ignore[index]
    commit = gh.call("POST", "/git/commits", body)["sha"]  # type: ignore[index]
    try:
        if parent is None:
            gh.call("POST", "/git/refs", {"ref": f"refs/{STATE_REF}", "sha": commit})
        else:
            gh.call("PATCH", f"/git/refs/{STATE_REF}", {"sha": commit, "force": False})
    except TrainError as error:
        if "HTTP 422" in str(error) or "HTTP 409" in str(error):
            raise StaleStateError(str(error)) from error
        raise
    return commit


def mutate(gh: GitHub, change: object, attempts: int = 6) -> State:
    """Read, apply `change(state)`, write; retry from a fresh read if another writer won."""
    for _ in range(attempts):
        state, parent = read_state(gh)
        change(state)  # type: ignore[operator]
        try:
            write_state(gh, state, parent)
        except StaleStateError:
            continue
        return state
    raise TrainError("the state kept moving under this writer")


# --- lease ----------------------------------------------------------------


def take_lease(holder: str) -> object:
    def change(state: State) -> None:
        lease = state.lease
        live = lease and _parse_time(lease["expires"]) > datetime.now(UTC)
        if live and lease["holder"] != holder:  # type: ignore[index]
            raise BusyError(f"held by {lease['holder']} until {lease['expires']}")  # type: ignore[index]
        expires = (datetime.now(UTC) + timedelta(minutes=LEASE_MINUTES)).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        state.lease = {"holder": holder, "expires": expires}

    return change


def drop_lease(holder: str) -> object:
    def change(state: State) -> None:
        if state.lease and state.lease.get("holder") == holder:
            state.lease = None

    return change


# --- the PR's own change --------------------------------------------------


def fingerprint(gh: GitHub, base: str, head: str) -> str:
    """The PR's own change: the lines its diff against the merge base adds and removes.

    A refresh that only brings `main` in leaves it unchanged (positions and context
    move, the PR's own lines do not). A file GitHub sends without a patch (binary, too
    large) is identified by its blob at the head, so any change to it reads as a change.
    """
    compare = gh.call("GET", f"/compare/{urllib.parse.quote(base)}...{head}?per_page={MAX_FILES}")
    files = compare.get("files") if isinstance(compare, dict) else None
    if not isinstance(files, list) or len(files) >= MAX_FILES:
        raise TrainError(f"compare {base}...{head} is not readable in one answer")
    digest = hashlib.sha256()
    for entry in sorted(files, key=lambda f: f["filename"]):
        patch = entry.get("patch")
        body = _own_lines(patch) if isinstance(patch, str) else f"blob {entry.get('sha')}"
        name = f"{entry.get('previous_filename', '')}\0{entry['filename']}\0{entry['status']}"
        digest.update(f"{name}\0{body}\0".encode())
    return digest.hexdigest()


def _own_lines(patch: str) -> str:
    """The lines the PR adds and removes. Context lines and hunk headers move when
    `main` edits nearby lines, so they are not the PR's change."""
    return "\n".join(
        line
        for line in patch.splitlines()
        if line[:1] in "+-" and not line.startswith(("+++", "---"))
    )


# --- checks ---------------------------------------------------------------


def required_contexts(gh: GitHub) -> list[str]:
    rules = gh.call("GET", "/rules/branches/main")
    names = [
        check["context"]
        for rule in rules  # type: ignore[union-attr]
        if rule.get("type") == "required_status_checks"
        for check in rule["parameters"]["required_status_checks"]
    ]
    if not names or not all(isinstance(n, str) and n for n in names):
        raise TrainError("no readable required status checks on main")
    return names


def latest_runs(gh: GitHub, head: str) -> dict[str, dict[str, object]]:
    """The newest Actions check run per name on `head`."""
    runs: list[dict[str, object]] = []
    for page in range(1, MAX_PAGES + 1):
        url = f"/commits/{head}/check-runs?filter=latest&per_page=100&page={page}"
        body = gh.call("GET", url)
        batch = body.get("check_runs") if isinstance(body, dict) else None
        if not isinstance(batch, list):
            raise TrainError(f"no check runs list for {head}")
        runs += batch
        if len(batch) < 100:  # noqa: PLR2004 - the page size asked for
            break
    newest: dict[str, dict[str, object]] = {}
    for run in runs:
        if run.get("app", {}).get("id") != ACTIONS_APP:
            continue
        name = run["name"]
        if name not in newest or run["id"] > newest[name]["id"]:
            newest[name] = run
    return newest


def verdict(gh: GitHub, head: str, labels: list[str]) -> tuple[str, str, bool]:
    """pass, wait or fail, with the reason, for every required check and `ready` on
    `head`; and whether the matrix has stalled (see matrix_stalled)."""
    runs = latest_runs(gh, head)
    blocking = sorted(set(labels) & BLOCKING_LABELS)
    if blocking:
        return "fail", f"labelled {', '.join(blocking)}", False
    for name in [*required_contexts(gh), "ready"]:
        run = runs.get(name)
        if run is None or run.get("status") != "completed":
            return "wait", f"{name} not completed on {head[:8]}", matrix_stalled(runs)
        if run.get("conclusion") != "success":
            return "fail", f"{name} concluded {run.get('conclusion')} on {head[:8]}", False
    return "pass", f"every required check and ready passed on {head[:8]}", False


def matrix_stalled(runs: dict[str, dict[str, object]]) -> bool:
    """`ready` passed FALLBACK_AFTER_MINUTES ago and not one matrix job exists on the
    head: nothing is going to start it (a PR whose ready came before E9, a pipeline
    that answered none). While the PR Pipeline is still on its way to `ready`, or its
    matrix is queued or running, it has not stalled."""
    ready = runs.get("ready")
    if not ready or ready.get("conclusion") != "success" or not ready.get("completed_at"):
        return False
    if any(name.startswith(("test (", "test shard (")) for name in runs):
        return False
    done = datetime.strptime(str(ready["completed_at"]), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    return datetime.now(UTC) - done > timedelta(minutes=FALLBACK_AFTER_MINUTES)


# --- one step of one PR ---------------------------------------------------


@dataclass
class Step:
    status: str
    note: str
    act: str | None = None  # refresh | merge | label | None


def plan(gh: GitHub, item: Item, state: State) -> tuple[Step, dict[str, object]]:
    pr = gh.call("GET", f"/pulls/{item.pr}")
    if not isinstance(pr, dict):
        raise TrainError(f"pull request {item.pr} unreadable")
    if pr.get("merged"):
        return Step(
            "merged",
            f"found merged on GitHub as {pr.get('merge_commit_sha')} (by another run or by hand)",
        ), pr
    if pr.get("state") != "open":
        return Step("dropped", "closed without merge"), pr
    waiting = _dependency(state, item) or _base(pr)
    if waiting:
        ended = "ended" in waiting
        return Step("blocked" if ended else "queued", waiting), pr
    return _on_main(gh, item, pr), pr


def _dependency(state: State, item: Item) -> str | None:
    if item.after is None:
        return None
    before = state.item(item.after)
    if before is None or before.status == "merged":
        return None
    if before.status in TERMINAL:
        return f"#{item.after} ended {before.status}; this chain stops here"
    return f"waits for #{item.after}"


def _base(pr: dict[str, object]) -> str | None:
    base = pr.get("base", {}).get("ref")  # type: ignore[union-attr]
    return None if base == "main" else f"base is {base}, not main yet"


def _on_main(gh: GitHub, item: Item, pr: dict[str, object]) -> Step:
    head = pr["head"]["sha"]  # type: ignore[index]
    fresh = _freshness(item, pr.get("mergeable_state"), head)
    if fresh is not None:
        return fresh
    labels = [label["name"] for label in pr.get("labels", [])]  # type: ignore[union-attr,index]
    outcome, why, stalled = verdict(gh, head, labels)
    if outcome == "fail":
        return Step("blocked", why)
    if outcome == "wait":
        return _waiting(item, head, why, stalled)
    if fingerprint(gh, "main", head) != item.fingerprint:
        why = f"the change differs from the approved one at {head[:8]}: needs re-authorisation"
        return Step("blocked", why)
    return _mergeable(pr.get("mergeable_state"), why, _waited(item, head))


def _mergeable(mergeable: object, why: str, waited: float) -> Step:
    """Every check passed: what GitHub's own merge state still says."""
    if mergeable in MERGEABLE:
        return Step("validating", why, act="merge")
    if mergeable == "blocked":
        if waited < BLOCKED_GRACE_MINUTES:  # GitHub recomputes after the last check
            return Step("validating", "checks passed; GitHub still recomputing the merge state")
        # Still blocked: a rule other than checks holds it, a required review (a
        # CODEOWNERS path of a PR the owner's account wrote).
        return Step("blocked", "checks passed but GitHub still blocks: a required review?")
    return Step("blocked", f"checks passed but GitHub says {mergeable}: needs the owner")


STOPS = {
    "dirty": "conflicts with main: needs the author",
    "unstable": "a check outside the required ones failed: needs the owner",
    "draft": "the PR is a draft again",
}


def _freshness(item: Item, mergeable: object, head: str) -> Step | None:
    """What the PR's place against main says before any check is read."""
    if isinstance(mergeable, str) and mergeable in STOPS:
        return Step("blocked", STOPS[mergeable])
    if mergeable == "behind":
        if item.refreshes >= MAX_REFRESHES:
            return Step("blocked", f"main moved {MAX_REFRESHES} times during validation")
        return Step("validating", f"behind main at {head[:8]}: refresh", act="refresh")
    if mergeable in (None, "unknown"):
        return Step("validating", "GitHub is computing mergeability")
    return None


def _waited(item: Item, head: str) -> float:
    """Minutes this head has been waited on (0 for a head seen the first time)."""
    since = item.waiting_since if item.waiting_head == head and item.waiting_since else _now()
    return (datetime.now(UTC) - _parse_time(since)).total_seconds() / 60


def _waiting(item: Item, head: str, why: str, stalled: bool) -> Step:
    waited = _waited(item, head)
    if waited > CHECK_WAIT_MINUTES:
        return Step("blocked", f"{why} after {round(waited)} min")
    if stalled and not item.fallback_label:
        return Step(
            "validating", f"{why}: asking for the matrix with the fallback label", act="label"
        )
    return Step("validating", why)


def act(gh: GitHub, item: Item, step: Step, head: str) -> str:
    if step.act == "refresh":
        gh.call("PUT", f"/pulls/{item.pr}/update-branch", {"expected_head_sha": head})
        return f"refreshed from {head[:8]}"
    if step.act == "label":
        gh.call("POST", f"/issues/{item.pr}/labels", {"labels": [FALLBACK_LABEL]})
        return "fallback label added"
    if step.act == "merge":
        body = {"merge_method": "squash", "sha": head}
        merged = gh.call("PUT", f"/pulls/{item.pr}/merge", body)
        return f"merged {head[:8]} as {merged.get('sha')}"  # type: ignore[union-attr]
    return ""


# --- the loop -------------------------------------------------------------


def candidates(state: State) -> list[Item]:
    """Unfinished PRs in queue order; one whose predecessor is still open waits.

    A PR that ended (blocked, revoked) does not hold the others up, and a chain member
    whose predecessor ended is offered so that `plan` can stop it with the reason.
    """
    ready: list[Item] = []
    for item in state.items:
        if item.status in TERMINAL:
            continue
        waiting = _dependency(state, item)
        if waiting is None or "ended" in waiting:
            ready.append(item)
    return ready


class AbortError(TrainError):
    """The step no longer applies: the PR's authorisation, head or this lease moved."""


def advance(gh: GitHub, pr: int, holder: str) -> Step:
    """One step of one PR: plan it, claim it in the state, act, record the outcome.

    The claim is a write to the state before any action on GitHub: it fails if the
    PR was revoked, re-authorised or finished meanwhile, or if this runner no longer
    holds the lease. A merge re-reads the PR just before it and goes ahead only on
    the same head, still mergeable.
    """
    state, _ = read_state(gh)
    item = state.item(pr)
    if item is None or item.status in TERMINAL:
        return Step(item.status if item else "dropped", "nothing to do")
    step, raw = plan(gh, item, state)
    head = raw.get("head", {}).get("sha", "")  # type: ignore[union-attr]
    done = ""
    if step.act is not None:
        mutate(gh, _claim(pr, holder, step, item.approved_head))
        done = _act_checked(gh, item, step, head)
        if not done:
            step = Step("validating", "the PR changed just before the merge; re-reading")
    mutate(gh, _record(pr, step, head, done, item.approved_head))
    return step


def _claim(pr: int, holder: str, step: Step, approved: str) -> object:
    def change(state: State) -> None:
        item, lease = state.item(pr), state.lease or {}
        if item is None or item.status in TERMINAL or item.approved_head != approved:
            raise AbortError(f"#{pr} was revoked, finished or re-authorised meanwhile")
        live = lease.get("holder") == holder and _parse_time(lease["expires"]) > datetime.now(UTC)
        if not live:
            raise AbortError("this runner no longer holds the lease")
        item.refreshes += step.act == "refresh"
        item.fallback_label = item.fallback_label or step.act == "label"
        state.note(f"#{pr} acting: {step.act}")

    return change


def _act_checked(gh: GitHub, item: Item, step: Step, head: str) -> str:
    if step.act == "merge" and not _still_mergeable(gh, item.pr, head):
        return ""
    try:
        return act(gh, item, step, head)
    except TrainError:
        if step.act != "merge":
            raise
        after = gh.call("GET", f"/pulls/{item.pr}")
        if isinstance(after, dict) and after.get("merged"):
            return f"merged {head[:8]} as {after.get('merge_commit_sha')}"
        raise


def _still_mergeable(gh: GitHub, pr: int, head: str) -> bool:
    """Same head, still mergeable and, read directly rather than from GitHub's cached
    merge state, containing `main`'s tip. The owner's account bypasses `strict`, so
    this is what keeps a stale head out of `main`."""
    now = gh.call("GET", f"/pulls/{pr}")
    if not isinstance(now, dict) or now.get("head", {}).get("sha") != head:  # type: ignore[union-attr]
        return False
    if now.get("mergeable_state") not in MERGEABLE:
        return False
    compare = gh.call("GET", f"/compare/main...{head}?per_page=1")
    return isinstance(compare, dict) and compare.get("behind_by") == 0


def _record(pr: int, step: Step, head: str, done: str, approved: str) -> object:
    def change(state: State) -> None:
        item = state.item(pr)
        if item is None or (item.status in TERMINAL and not done.startswith("merged")):
            return
        if item.approved_head != approved and not done.startswith("merged"):
            return  # re-authorised meanwhile: this step was about the old approval
        _apply(item, step, head, done)
        state.note(f"#{pr} {item.status}: {item.note}")

    return change


def _apply(item: Item, step: Step, head: str, done: str) -> None:
    item.note = f"{step.note}; {done}" if done else step.note
    merged = step.act == "merge" and done.startswith("merged")
    item.status = "merged" if merged else step.status
    item.errors = 0
    if merged:
        item.merged_as = done.rsplit(" ", 1)[-1]
    if item.status == "queued":
        item.waiting_head = item.waiting_since = None
    elif item.waiting_head != head:
        item.waiting_head, item.waiting_since = head, _now()


def _failed(pr: int, error: TrainError) -> object:
    def change(state: State) -> None:
        item = state.item(pr)
        if item is None or item.status in TERMINAL:
            return
        if _transient(error):
            item.note = f"GitHub unavailable, retried later: {error}"
            state.note(f"#{pr} {item.note}")
            return
        item.errors += 1
        item.note = f"error {item.errors}/{MAX_ERRORS}: {error}"
        if item.errors >= MAX_ERRORS:
            item.status = "blocked"
        state.note(f"#{pr} {item.note}")

    return change


def run(gh: GitHub, args: argparse.Namespace) -> int:
    if args.dry_run:
        return preview(gh)
    holder = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
    mutate(gh, take_lease(holder))
    deadline = time.monotonic() + args.max_minutes * 60
    try:
        while time.monotonic() < deadline:
            busy = cycle(gh, mutate(gh, take_lease(holder)), holder)
            if busy is None or args.once:
                break
            if busy:
                time.sleep(args.poll)
    finally:
        mutate(gh, drop_lease(holder))
    return 0


def preview(gh: GitHub) -> int:
    """--dry-run: what the next pass would do. Reads only: no lease, no state, no PR."""
    state, _ = read_state(gh)
    for item in candidates(state):
        step, _raw = plan(gh, item, state)
        print(f"#{item.pr} would be {step.status}: {step.note} (act: {step.act})", flush=True)
    return 0


def cycle(gh: GitHub, state: State, holder: str) -> bool | None:
    """One pass: the first PR in queue order that can move, moved one step.

    A PR waiting for something outside the train (its base, a predecessor) yields to
    the next, and so does one whose step failed: after MAX_ERRORS failures in a row
    it is blocked. Returns None when nothing is left, True when a PR is being
    validated (wait before the next pass), False when the pass changed something.
    """
    offered = candidates(state)
    if not offered:
        return None
    for item in offered:
        try:
            step = advance(gh, item.pr, holder)
        except AbortError as error:
            print(f"#{item.pr} skipped: {error}", flush=True)
            return False
        except TrainError as error:
            mutate(gh, _failed(item.pr, error))
            print(f"#{item.pr} error: {error}", flush=True)
            continue
        print(f"#{item.pr} {step.status}: {step.note}", flush=True)
        if step.status in ("queued", "blocked"):
            continue
        return step.status == "validating" and step.act != "merge"
    return True


# --- commands -------------------------------------------------------------


def enqueue(gh: GitHub, args: argparse.Namespace) -> int:
    if not args.authorised_by.strip():
        raise TrainError("--authorised-by must quote the owner's instruction")
    entries = [_entry(gh, pr, args) for pr in args.pr]
    if args.chain:
        for before, after in itertools.pairwise(entries):
            after.after = before.pr
    mutate(gh, _add(entries))
    for entry in entries:
        print(f"#{entry.pr} queued at {entry.approved_head[:8]}", flush=True)
    return 0


def _entry(gh: GitHub, pr: int, args: argparse.Namespace) -> Item:
    raw = gh.call("GET", f"/pulls/{pr}")
    if not isinstance(raw, dict) or raw.get("state") != "open":
        raise TrainError(f"#{pr} is not an open pull request")
    head, base = raw["head"]["sha"], raw["base"]["ref"]
    return Item(pr, head, fingerprint(gh, base, head), args.authorised_by.strip(), _now())


def _add(entries: list[Item]) -> object:
    def change(state: State) -> None:
        for entry in entries:
            known = state.item(entry.pr)
            if (
                known
                and known.status not in TERMINAL
                and known.approved_head == entry.approved_head
            ):
                state.note(f"#{entry.pr} already queued at {entry.approved_head[:8]}")
                continue
            state.items = [i for i in state.items if i.pr != entry.pr] + [entry]
            state.note(f"#{entry.pr} authorised: {entry.authorised_by}")

    return change


def revoke(gh: GitHub, args: argparse.Namespace) -> int:
    def change(state: State) -> None:
        for pr in args.pr:
            item = state.item(pr)
            if item and item.status not in TERMINAL:
                item.status, item.note = "revoked", args.reason or "authorisation revoked"
                state.note(f"#{pr} revoked")

    mutate(gh, change)
    return 0


def status(gh: GitHub, args: argparse.Namespace) -> int:
    state, version = read_state(gh)
    if args.json:
        print(json.dumps({"version": version, **asdict(state)}, indent=1))
        return 0
    print(f"state {version[:8] if version else '(none)'}; lease {state.lease or 'free'}")
    for item in state.items:
        where = f"approved@{item.approved_head[:8]} after={item.after}"
        print(f"#{item.pr} {item.status} {where}: {item.note}")
    return 0


def _api_allowed(api: str) -> bool:
    url = urllib.parse.urlsplit(api)
    return url.scheme == "https" or (url.scheme == "http" and url.hostname in LOCAL)


def parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", REPO))
    parser.add_argument("--api", default=os.environ.get("GITHUB_API_URL", API))
    commands = parser.add_subparsers(dest="command", required=True)
    queue = commands.add_parser("enqueue", help="authorise and queue PRs, in this order")
    queue.add_argument("--pr", type=int, nargs="+", required=True)
    queue.add_argument("--authorised-by", required=True, help="the owner's instruction, verbatim")
    queue.add_argument("--chain", action="store_true", help="each PR waits for the one before")
    stop = commands.add_parser("revoke", help="withdraw the authorisation of PRs")
    stop.add_argument("--pr", type=int, nargs="+", required=True)
    stop.add_argument("--reason", default="")
    show = commands.add_parser("status", help="print the queue (read-only)")
    show.add_argument("--json", action="store_true")
    go = commands.add_parser("run", help="process the queue, one PR at a time")
    go.add_argument(
        "--dry-run", action="store_true", help="decide and report, change nothing on PRs"
    )
    go.add_argument("--once", action="store_true", help="one step, then stop")
    go.add_argument("--max-minutes", type=float, default=360.0)
    go.add_argument("--poll", type=float, default=60.0)
    args = parser.parse_args(argv)
    if not _api_allowed(args.api):
        parser.error(f"--api must be https (http only on this machine), got {args.api!r}")
    return args


COMMANDS = {"enqueue": enqueue, "revoke": revoke, "status": status, "run": run}


def main(argv: list[str] | None = None) -> int:
    args = parse(sys.argv[1:] if argv is None else argv)
    gh = GitHub(args.api, args.repo, os.environ.get("GH_TOKEN") or None)
    try:
        return COMMANDS[args.command](gh, args)
    except BusyError as error:
        print(f"merge-train: another runner is active ({error})", file=sys.stderr)
        return 3
    except TrainError as error:
        print(f"merge-train: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
