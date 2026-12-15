#!/usr/bin/env python3
"""Say what CI concluded about the exact commit a publication path runs (shadow).

Nothing checked CI before code was published. On 2026-12-06 the nightly sync
ran the engine at 3fc89392 while the Test run on that commit was red on all
three interpreters. Neither sync nor release asked.

This script asks, for one SHA:
- the required status checks of `main`'s ruleset (read live, so a context added
  later is not silently left out);
- the check runs GitHub Actions reported on that exact commit.

It prints one verdict:
- PASS: every required context finished `success` on this SHA;
- FAIL: one finished another way;
- PENDING: one is still running;
- MISSING: one never reported, or reported only `skipped` or `neutral`. A skipped
  job is not evidence that tests passed;
- UNKNOWN: GitHub could not be read, or the answer was not understood.

Only this SHA counts. A green ancestor is never evidence for a newer commit.
The SHA is the one the checkout runs (`git rev-parse HEAD`); when it differs
from the one the path meant to run (`--expected`), the verdict is UNKNOWN.

Shadow mode: it only reports, and exits 0 whatever the verdict. A publication
path calls it and goes on exactly as before. Exit 2 means only a usage error.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path

API = "https://api.github.com"
REPO = "bartoszkobylinski/lovspor"
BRANCH = "main"
# `mutation` is a trivial pass kept for the ruleset, and its job runs on pull
# requests only, so no commit on main ever carries it (CLAUDE.md, testing).
NOT_RUN_ON_PUSH = frozenset({"mutation"})
PAGE = 100
MAX_PAGES = 10
LOCAL = frozenset({"127.0.0.1", "localhost"})
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
FAILED = frozenset(
    {"failure", "cancelled", "timed_out", "action_required", "startup_failure", "stale"}
)
NOT_EVIDENCE = frozenset({"skipped", "neutral"})


class GitHubUnreadableError(Exception):
    """GitHub did not answer, or answered something this script cannot read."""


@dataclass(frozen=True)
class Required:
    context: str
    app_id: int


@dataclass
class Report:
    path: str
    sha: str
    verdict: str
    contexts: dict[str, str] = field(default_factory=dict)
    expected: str | None = None
    expected_matches: bool | None = None
    on_main: bool | None = None
    reason: str = ""


def _fetch(url: str, token: str | None) -> object:
    request = urllib.request.Request(  # noqa: S310 - scheme checked in parse()
        url, headers={"Accept": "application/vnd.github+json"}
    )
    if token:
        # Unredirected: a redirect to another host must not carry the token.
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310 - scheme checked in parse()
        return json.load(response)


def _get(url: str, token: str | None) -> object:
    """GET, with the token first. A refused token is retried without one.

    The repository is public. A job token that was not granted `checks: read`
    (sync and release keep their permissions as they are) can be refused where
    an anonymous read is allowed.
    """
    try:
        try:
            return _fetch(url, token)
        except urllib.error.HTTPError as error:
            if token and error.code in (401, 403):
                return _fetch(url, None)
            raise
    except (OSError, http.client.HTTPException, ValueError) as error:
        raise GitHubUnreadableError(f"{url}: {error}") from error


def required_contexts(api: str, token: str | None) -> list[Required]:
    rules = _get(f"{api}/repos/{REPO}/rules/branches/{BRANCH}", token)
    try:
        found = [
            Required(check["context"], int(check["integration_id"]))
            for rule in _as_list(rules)
            if rule.get("type") == "required_status_checks"
            for check in rule["parameters"]["required_status_checks"]
        ]
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise GitHubUnreadableError(f"ruleset answer not understood: {error!r}") from error
    if not found:
        raise GitHubUnreadableError(f"no required status checks on {BRANCH}")
    if not all(isinstance(r.context, str) and r.context for r in found):
        raise GitHubUnreadableError("ruleset answer not understood: a context is not a name")
    return [r for r in found if r.context not in NOT_RUN_ON_PUSH]


def check_runs(api: str, sha: str, token: str | None) -> list[dict[str, object]]:
    runs: list[dict[str, object]] = []
    for page in range(1, MAX_PAGES + 1):
        url = f"{api}/repos/{REPO}/commits/{sha}/check-runs?filter=all&per_page={PAGE}&page={page}"
        body = _get(url, token)
        batch = body.get("check_runs") if isinstance(body, dict) else None
        if not isinstance(batch, list):
            raise GitHubUnreadableError(f"no check_runs list for {sha}")
        runs.extend(batch)
        if len(batch) < PAGE:
            return runs
    raise GitHubUnreadableError(f"more than {PAGE * MAX_PAGES} check runs on {sha}")


def on_main(api: str, sha: str, token: str | None) -> bool | None:
    try:
        body = _get(f"{api}/repos/{REPO}/compare/{sha}...{BRANCH}", token)
    except GitHubUnreadableError:
        return None
    status = body.get("status") if isinstance(body, dict) else None
    return status in ("ahead", "identical") if isinstance(status, str) else None


def _as_list(value: object) -> list[dict[str, object]]:
    if not isinstance(value, list):
        raise GitHubUnreadableError("expected a list")
    return value


def _state(run: dict[str, object] | None) -> str:
    if run is None:
        return "missing"
    if run.get("status") != "completed":
        return "pending"
    conclusion = run.get("conclusion")
    if conclusion == "success":
        return "pass"
    if conclusion in NOT_EVIDENCE:
        return f"missing ({conclusion})"
    return "fail" if conclusion in FAILED else "unknown"


def latest(runs: list[dict[str, object]], want: Required, sha: str) -> dict[str, object] | None:
    """The newest run of this context, by this app, on exactly this commit."""
    own = [
        run
        for run in runs
        if run.get("name") == want.context
        and run.get("head_sha") == sha
        and isinstance(run.get("app"), dict)
        and run["app"].get("id") == want.app_id
    ]
    return max(own, key=lambda run: int(run["id"]), default=None)


def judge(states: dict[str, str]) -> str:
    values = list(states.values())
    if not values or any(v == "unknown" for v in values):
        return "UNKNOWN"
    for verdict, prefix in (("FAIL", "fail"), ("PENDING", "pending"), ("MISSING", "missing")):
        if any(v.startswith(prefix) for v in values):
            return verdict
    return "PASS"


def contexts_for(api: str, sha: str, token: str | None) -> dict[str, str]:
    required = required_contexts(api, token)
    runs = check_runs(api, sha, token)
    try:
        return {r.context: _state(latest(runs, r, sha)) for r in required}
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise GitHubUnreadableError(f"check runs not understood: {error!r}") from error


def evaluate(args: argparse.Namespace, token: str | None) -> Report:
    """The verdict is about `--sha`, the commit that runs; `--expected` is what was meant to."""
    report = Report(path=args.path, sha=args.sha, verdict="UNKNOWN", expected=args.expected)
    if args.expected is not None and args.expected != args.sha:
        report.expected_matches = False
        report.reason = f"the checkout runs {args.sha}, not the expected {args.expected}"
        return report
    report.expected_matches = None if args.expected is None else True
    try:
        report.contexts = contexts_for(args.api, args.sha, token)
    except GitHubUnreadableError as error:
        report.reason = str(error)
        return report
    report.verdict = judge(report.contexts)
    report.on_main = on_main(args.api, args.sha, token)
    return report


def emit(report: Report) -> None:
    line = json.dumps(asdict(report), sort_keys=True)
    print(line)
    verdict = f"{report.verdict} for {report.sha}"
    print(f"published-sha {report.path}: {verdict} (shadow, not enforced)", file=sys.stderr)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with Path(summary).open("a", encoding="utf-8") as out:
            out.write(f"published-sha `{report.path}`: **{verdict}** (shadow)\n\n")
            out.write(f"```json\n{line}\n```\n")


def parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sha", required=True, help="the full SHA that runs: HEAD of the checkout")
    parser.add_argument("--path", required=True, help="the path that asks: sync, release, ...")
    parser.add_argument("--expected", help="the SHA the path meant to run, e.g. $GITHUB_SHA")
    parser.add_argument("--api", default=os.environ.get("GITHUB_API_URL", API))
    args = parser.parse_args(argv)
    for name in ("sha", "expected"):
        value = getattr(args, name)
        if value is not None and not SHA_RE.match(value):
            parser.error(f"--{name} must be a full 40-character lowercase SHA, got {value!r}")
    url = urllib.parse.urlsplit(args.api)
    if not (url.scheme == "https" or (url.scheme == "http" and url.hostname in LOCAL)):
        parser.error(f"--api must be https (http only on this machine), got {args.api!r}")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse(sys.argv[1:] if argv is None else argv)
    emit(evaluate(args, os.environ.get("GH_TOKEN") or None))
    return 0


if __name__ == "__main__":
    sys.exit(main())
