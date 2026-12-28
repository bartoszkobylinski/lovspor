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
`enqueue` with those numbers, then `run`.

Authorisation. Only `enqueue` grants it, for the PRs the owner named. It is an agent's
assertion that the owner said so, recorded as structured metadata only (an id, the
PRs, their approved heads, a time, a status); the owner's words never enter this
public repository. A green or ready PR is never merged because it is green. The
approved head is pinned. A later head is accepted only when git proves it is a
mechanical refresh: a merge commit whose first parent is an accepted head, whose
second parent is a commit of `main`, and whose tree is exactly the tree `git
merge-tree` computes from those two parents. Anything else, a conflict resolution
included, stops the PR with `needs re-authorisation`.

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
import http.client
import itertools
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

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
MAX_OUTAGES = 30  # passes in a row on which GitHub or git could not be reached
LEASE_MARGIN = timedelta(minutes=min(1.0, LEASE_MINUTES / 4))  # lease left to act
MAX_CHAIN = 10  # consecutive refreshes followed back to the approved head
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
    mirror: Path | None = None  # the train's bare repository, for git proofs
    holder: str | None = None  # this runner's lease holder, once it runs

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
    # Only the status: the state that may record this message is public, and an API
    # body can echo text from elsewhere.
    text = f"{method} {path}: HTTP {error.code}"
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
    authorisation: str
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
    outages: int = 0
    verified_heads: list[str] = field(default_factory=list)
    refreshed_from: list[str] = field(default_factory=list)


@dataclass
class State:
    items: list[Item] = field(default_factory=list)
    lease: dict[str, str] | None = None
    log: list[str] = field(default_factory=list)
    authorisations: list[dict[str, object]] = field(default_factory=list)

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
    grants = data.get("authorisations", [])
    return State(items, lease if isinstance(lease, dict) else None, list(log), list(grants))  # type: ignore[arg-type]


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


EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
MIN_GIT = (2, 42)  # merge-tree --write-tree (2.38) and attr.tree (2.42)
MAIN_REF = "refs/merge-train/main"
MIRRORS = Path.home() / "lovspor-ops" / "merge-train" / "mirrors"
GIT_ENV = {
    # No global or system configuration: no merge driver, rerere or alias of the
    # machine's or a session's may change what git computes here.
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_TERMINAL_PROMPT": "0",
}


MARKER = "merge-train-mirror"
RISKY_LOCAL = (
    r"^(url\.|merge\.|include|includeif|core\.attributesfile|core\.hookspath|filter\.|diff\.)"
)


def _env(mirror: Path) -> dict[str, str]:
    """A git environment of the train's own: an empty HOME next to the mirror (no
    ~/.config/git/attributes or config), no global or system configuration."""
    home = mirror.parent / ".home"
    home.mkdir(parents=True, exist_ok=True)
    return {"PATH": os.environ.get("PATH", ""), "HOME": str(home), **GIT_ENV}


def git(mirror: Path, *args: str) -> tuple[int, str]:
    done = subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["git", "--git-dir", str(mirror), "-c", "core.attributesFile=/dev/null", *args],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
        env=_env(mirror),
    )
    return done.returncode, done.stdout.strip()


def _git_version() -> None:
    version = subprocess.run(
        ["git", "version"],  # noqa: S607 - git from PATH
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    found = re.search(r"(\d+)\.(\d+)", version)
    if not found or (int(found.group(1)), int(found.group(2))) < MIN_GIT:
        raise TrainError(f"git 2.42 or later is needed (merge-tree, attr.tree), found {version!r}")


def ensure_mirror(mirror: Path, url: str) -> Path:
    """The train's own bare repository for proofs, never a session's clone: no working
    tree whose `.gitattributes` or configuration could change a merge, and an `origin`
    that is the repository the train merges into (from --repo, not from a checkout).

    A directory that exists but is not one the train made (its marker, bare) is
    refused rather than adopted, and so is a mirror with local attributes or with
    local configuration that could rewrite URLs, merges, filters or hooks."""
    _git_version()
    if not mirror.exists():
        mirror.parent.mkdir(parents=True, exist_ok=True)
        done = subprocess.run(  # noqa: S603 - fixed argv
            ["git", "init", "--quiet", "--bare", "--template=", str(mirror)],  # noqa: S607
            capture_output=True, check=False, env=_env(mirror),
        )  # fmt: skip
        if done.returncode != 0:
            raise TrainError(f"git cannot create the mirror at {mirror}")
        (mirror / MARKER).write_text("created by scripts/ops/merge_train.py\n")
    _refuse_foreign(mirror)
    git(mirror, "remote", "remove", "origin")
    if git(mirror, "remote", "add", "origin", url)[0] != 0:
        raise TrainError(f"git cannot point the mirror at {url}")
    return mirror


def _refuse_foreign(mirror: Path) -> None:
    if not (mirror / MARKER).is_file() or git(mirror, "config", "core.bare")[1] != "true":
        raise TrainError(f"{mirror} is not a mirror the train made; refusing to use it")
    if (mirror / "info" / "attributes").exists():
        raise TrainError(f"{mirror}/info/attributes exists; refusing to compute merges there")
    keys = git(mirror, "config", "--local", "--name-only", "--list")[1].splitlines()
    risky = [k for k in keys if re.match(RISKY_LOCAL, k)]
    if risky:
        raise TrainError(f"{mirror} has local configuration {risky}; refusing to use it")


def _parents(mirror: Path, commit: str) -> list[str]:
    code, out = git(mirror, "rev-list", "--parents", "-n", "1", commit)
    if code != 0:
        raise TrainError(f"git cannot read {commit}")
    return out.split()[1:]


def _mechanical(mirror: Path, commit: str, accepted: set[str]) -> str | None:
    """Why `commit` is not a mechanical refresh of an accepted head, or None if it is."""
    parents = _parents(mirror, commit)
    if len(parents) != 2:  # noqa: PLR2004 - a merge commit has exactly two parents
        return f"{commit[:8]} is not a merge of main"
    head, base = parents
    if head not in accepted:
        return f"{commit[:8]} does not build on an approved or verified head"
    if git(mirror, "merge-base", "--is-ancestor", base, MAIN_REF)[0] != 0:
        return f"{commit[:8]} merged {base[:8]}, which is not on main"
    code, tree = git(
        mirror,
        "-c",
        f"attr.tree={EMPTY_TREE}",
        "merge-tree",
        "--write-tree",
        "--no-messages",
        head,
        base,
    )
    if code != 0:
        return f"{commit[:8]} needed a conflict resolution"
    if git(mirror, "rev-parse", f"{commit}^{{tree}}")[1] != tree.splitlines()[0]:
        return f"{commit[:8]} holds a tree other than the clean merge of its parents"
    return None


def proven(mirror: Path, item: Item, head: str) -> tuple[list[str], str | None]:
    """The heads from the approved one to `head`, each a mechanical refresh of the one
    before, and why not if the chain breaks. `main` and the PR's head are fetched into
    the train's own refs first, so no tag or branch named like them can stand in.

    A fetch that fails, or a PR ref that does not yet point at `head`, raises: that
    is GitHub or the network, retried on a later pass, not a reason to block."""
    accepted = {item.approved_head, *item.verified_heads}
    if head in accepted:
        return [], None
    pull = f"refs/merge-train/pull/{item.pr}"
    specs = [f"+refs/heads/main:{MAIN_REF}", f"+refs/pull/{item.pr}/head:{pull}"]
    if git(mirror, "fetch", "--quiet", "--no-tags", "origin", *specs)[0] != 0:
        raise TrainError("git could not fetch main and the PR's head (retried later)")
    if git(mirror, "rev-parse", pull)[1] != head:
        raise TrainError(f"refs/pull/{item.pr}/head is not {head[:8]} yet (retried later)")
    try:
        chain = _walk(mirror, accepted, head)
    except TrainError as error:
        return [], str(error)
    if isinstance(chain, str):
        return [], chain
    return _check_chain(mirror, accepted, chain)


def _walk(mirror: Path, accepted: set[str], head: str) -> list[str] | str:
    """The commits from `head` back to the first one built on an accepted head."""
    chain, cursor = [], head
    for _ in range(MAX_CHAIN):
        chain.append(cursor)
        parents = _parents(mirror, cursor)
        if parents and parents[0] in accepted:
            break
        if len(parents) != 2:  # noqa: PLR2004 - a merge commit has exactly two parents
            return f"{cursor[:8]} is a new commit on the PR, not a refresh"
        cursor = parents[0]
    else:
        return f"no approved head within {MAX_CHAIN} commits of {head[:8]}"
    return chain


def _check_chain(
    mirror: Path, accepted: set[str], chain: list[str]
) -> tuple[list[str], str | None]:
    proven_heads: list[str] = []
    for commit in reversed(chain):
        try:
            why = _mechanical(mirror, commit, accepted | set(proven_heads))
        except TrainError as error:
            return [], str(error)
        if why is not None:
            return [], why
        proven_heads.append(commit)
    return proven_heads, None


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
    proven: list[str] = field(default_factory=list)  # heads git proved mechanical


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
    # The head is proven before anything is spent on it: an unapproved change is
    # stopped before a refresh would run the whole matrix for it.
    heads, unproven = _proof(gh, item, head)
    if unproven is not None:
        return Step("blocked", f"{unproven}: needs re-authorisation")
    fresh = _freshness(item, pr.get("mergeable_state"), head)
    if fresh is not None:
        fresh.proven = heads
        return fresh
    labels = [label["name"] for label in pr.get("labels", [])]  # type: ignore[union-attr,index]
    outcome, why, stalled = verdict(gh, head, labels)
    if outcome == "fail":
        return Step("blocked", why)
    if outcome == "wait":
        step = _waiting(item, head, why, stalled)
        step.proven = heads
        return step
    step = _mergeable(pr.get("mergeable_state"), why, _waited(item, head))
    step.proven = heads
    return step


def _proof(gh: GitHub, item: Item, head: str) -> tuple[list[str], str | None]:
    """The newly proven heads and None when `head` is the approved head or git proves
    it a mechanical refresh of it; else the reason."""
    if head == item.approved_head or head in item.verified_heads:
        return [], None
    if gh.mirror is None:
        return [], f"{head[:8]} is not the approved head and no mirror can prove a refresh"
    return proven(gh.mirror, item, head)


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
    gh.holder = holder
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
        left = _parse_time(lease["expires"]) - datetime.now(UTC) if lease.get("expires") else None
        live = lease.get("holder") == holder and left is not None and left > LEASE_MARGIN
        if not live:
            raise AbortError("this runner no longer holds the lease")
        item.refreshes += step.act == "refresh"
        item.fallback_label = item.fallback_label or step.act == "label"
        state.note(f"#{pr} acting: {step.act}")

    return change


def _act_checked(gh: GitHub, item: Item, step: Step, head: str) -> str:
    if step.act == "merge" and not (
        _still_mergeable(gh, item.pr, head) and _still_authorised(gh, item)
    ):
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
    """Everything the merge rests on, read once more right before it: open, not a draft,
    base `main`, the same head, no blocking label, mergeable, every required check and
    `ready` passed on that head, and, read directly rather than from GitHub's cached
    merge state, the head containing `main`'s tip. The owner's account bypasses
    `strict`, so this is what keeps a stale head out of `main`. It is not atomic with
    the merge call that follows (docs/merge-train.md, "Base freshness")."""
    now = gh.call("GET", f"/pulls/{pr}")
    if not isinstance(now, dict) or not _same_pr(now, head):
        return False
    labels = [label["name"] for label in now.get("labels", [])]  # type: ignore[union-attr,index]
    if verdict(gh, head, labels)[0] != "pass":
        return False
    compare = gh.call("GET", f"/compare/main...{head}?per_page=1")
    return isinstance(compare, dict) and compare.get("behind_by") == 0


def _still_authorised(gh: GitHub, item: Item) -> bool:
    """Read last, right before the merge call: the PR is still authorised at the same
    approval, and this runner still holds a live lease."""
    state, _ = read_state(gh)
    now, lease = state.item(item.pr), state.lease or {}
    if now is None or now.status in TERMINAL or now.approved_head != item.approved_head:
        return False
    live = lease.get("expires") and _parse_time(lease["expires"]) > datetime.now(UTC) + LEASE_MARGIN
    return bool(live) and lease.get("holder") == gh.holder


def _same_pr(now: dict[str, object], head: str) -> bool:
    return (
        now.get("state") == "open"
        and not now.get("draft")
        and now.get("base", {}).get("ref") == "main"  # type: ignore[union-attr]
        and now.get("head", {}).get("sha") == head  # type: ignore[union-attr]
        and now.get("mergeable_state") in MERGEABLE
    )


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
    item.errors = item.outages = 0
    item.verified_heads = [
        *item.verified_heads,
        *(h for h in step.proven if h not in item.verified_heads),
    ]
    if step.act == "refresh" and done:
        item.refreshed_from = [*item.refreshed_from, head]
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
            item.outages += 1
            item.note = f"unavailable {item.outages}/{MAX_OUTAGES}, retried later: {error}"
            if item.outages >= MAX_OUTAGES:
                item.status = "blocked"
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
    # Random, nothing about the machine: the state is public.
    holder = f"runner-{uuid.uuid4().hex[:12]}"
    gh.holder = holder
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
    """Record that the owner authorised these PRs at their current heads.

    It is the calling agent's assertion: nothing here authenticates the owner. Only
    structured metadata is stored (this repository is public); the session keeps the
    owner's words, if it must, outside the repository (--private-note).
    """
    grant = f"auth-{uuid.uuid4().hex[:12]}"
    entries = [_entry(gh, pr, grant) for pr in args.pr]
    if args.chain:
        for before, after in itertools.pairwise(entries):
            after.after = before.pr
    record = {
        "id": grant,
        "repository": gh.repo,
        "prs": [e.pr for e in entries],
        "approved_heads": {str(e.pr): e.approved_head for e in entries},
        "at": _now(),
        "scope": "merge" + (" as a chain" if args.chain else ""),
        "status": "active",
        "source": "asserted by the enqueuing agent session, not authenticated",
    }
    mutate(gh, _add(entries, record))
    _private_note(args.private_note, grant, args.pr)
    for entry in entries:
        print(f"#{entry.pr} queued at {entry.approved_head[:8]} under {grant}", flush=True)
    return 0


PRIVATE_NOTES = Path.home() / "lovspor-ops" / "merge-train" / "authorisations.jsonl"


def _private_note(note: str | None, grant: str, prs: list[int]) -> None:
    """The owner's words, if given, go to a file outside the repository, never to it."""
    if not note:
        return
    PRIVATE_NOTES.parent.mkdir(parents=True, exist_ok=True)
    with PRIVATE_NOTES.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"id": grant, "prs": prs, "at": _now(), "note": note}) + "\n")


def _entry(gh: GitHub, pr: int, grant: str) -> Item:
    raw = gh.call("GET", f"/pulls/{pr}")
    if not isinstance(raw, dict) or raw.get("state") != "open":
        raise TrainError(f"#{pr} is not an open pull request")
    return Item(pr, raw["head"]["sha"], grant, _now())


def _add(entries: list[Item], record: dict[str, object]) -> object:
    def change(state: State) -> None:
        added = False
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
            state.note(f"#{entry.pr} authorised under {record['id']} at {entry.approved_head[:8]}")
            added = True
        if added:
            state.authorisations = [*state.authorisations, record]

    return change


def revoke(gh: GitHub, args: argparse.Namespace) -> int:
    def change(state: State) -> None:
        for pr in args.pr:
            item = state.item(pr)
            if item and item.status not in TERMINAL:
                item.status, item.note = "revoked", "authorisation revoked"
                state.note(f"#{pr} revoked")
                _revoke_grant(state, item.authorisation, pr)

    if args.reason:
        print(f"revoked {args.pr}: {args.reason} (not stored)", flush=True)

    mutate(gh, change)
    return 0


def _revoke_grant(state: State, grant: str, pr: int) -> None:
    for record in state.authorisations:
        if record.get("id") == grant:
            revoked = [*record.get("revoked_prs", []), pr]  # type: ignore[misc]
            record["revoked_prs"] = revoked
            if set(revoked) >= set(record.get("prs", [])):  # type: ignore[arg-type]
                record["status"] = "revoked"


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
    parser.add_argument(
        "--mirror", type=Path, help=f"the train's bare repository (default under {MIRRORS})"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    queue = commands.add_parser("enqueue", help="authorise and queue PRs, in this order")
    queue.add_argument("--pr", type=int, nargs="+", required=True)
    queue.add_argument(
        "--private-note",
        help=f"the owner's words, kept outside the repository ({PRIVATE_NOTES})",
    )
    queue.add_argument("--chain", action="store_true", help="each PR waits for the one before")
    stop = commands.add_parser("revoke", help="withdraw the authorisation of PRs")
    stop.add_argument("--pr", type=int, nargs="+", required=True)
    stop.add_argument("--reason", default="", help="printed, never stored")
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


def _token(api: str) -> str | None:
    """`GH_TOKEN` when set, else the token `gh` is logged in with, so that no session has
    to export it. Only for github.com: another --api never receives gh's token."""
    given = os.environ.get("GH_TOKEN")
    if given or api.rstrip("/") != API:
        return given or None
    try:
        done = subprocess.run(
            ["gh", "auth", "token", "--hostname", "github.com"],  # noqa: S607 - gh from PATH
            capture_output=True, text=True, check=False, timeout=30,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() or None if done.returncode == 0 else None


COMMANDS = {"enqueue": enqueue, "revoke": revoke, "status": status, "run": run}


def main(argv: list[str] | None = None) -> int:
    args = parse(sys.argv[1:] if argv is None else argv)
    gh = GitHub(args.api, args.repo, _token(args.api))
    if args.command == "run":
        path = args.mirror or MIRRORS / f"{args.repo.replace('/', '__')}.git"
        gh.mirror = ensure_mirror(path, f"https://github.com/{args.repo}.git")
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
