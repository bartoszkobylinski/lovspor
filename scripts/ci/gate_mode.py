#!/usr/bin/env python3
"""Decide what the Test workflow does on this event: run, carry or none.

In the PR Pipeline (E9, `--pipeline-ready`), decide whether the matrix runs after
`ready`: see decide_pipeline.

The ruleset reads the newest Test run on a PR head. A run whose matrix jobs are
skipped before they expand reports no `test (3.x)` check, and it hides an older
green run on the same head: a PR body edit after a push left green PRs BLOCKED
(#1360), and the label gate (docs/ci-performance.md, "Merge gate") would do the
same on every other label. Measured on a sandbox repository with the same
ruleset shape (2026-12-18).

- run: the event asks for the full matrix (`--gate true`, decided in test.yml).
- carry: it does not, and the newest Test run on this exact head and PR that ran
  its shards passed every one, and its evidence is still kept. The verdict job then
  checks that evidence again (scripts/ci/suite_shards.py gate, plus the head and
  base each shard recorded) instead of running the suite twice.
- none: neither. The verdict job is skipped, the required checks stay absent,
  and the PR stays blocked until a run is asked for.

Fail closed: a draft, a retarget, label mode without the `merge-gate` label, a run
with no PR (a fork's), an unreadable answer (a run id among them), a newer run that
is red, cancelled or still running, a run whose own conclusion is not `success`, or
expired evidence is `none`, never `carry`.
Writes `mode=` and `run_id=` to $GITHUB_OUTPUT, prints one JSON line.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import published_sha

SHARD_PREFIX = "test shard (3."
ARTIFACT_PREFIX = "test-shard-"
MAX_RUNS = 20


def _list(body: object, key: str, what: str) -> list[dict[str, object]]:
    items = body.get(key) if isinstance(body, dict) else None
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise published_sha.GitHubUnreadableError(f"no {key} list for {what}")
    return items


def _runs(args: argparse.Namespace, token: str | None) -> list[dict[str, object]]:
    """Every Test run on the head for this PR, newest first, whatever its status."""
    url = (
        f"{args.api}/repos/{args.repo}/actions/workflows/test.yml/runs"
        f"?head_sha={args.head}&event=pull_request&per_page={MAX_RUNS}"
    )
    runs = _list(published_sha._get(url, token), "workflow_runs", args.head)
    if any(_run_id(r) is None for r in runs):
        # Without every id the order is unknown: the unreadable run may be the newest.
        raise published_sha.GitHubUnreadableError(f"a Test run on {args.head} has no usable id")
    mine = [r for r in runs if r.get("head_sha") == args.head and _for_pr(r, args.pr)]
    return sorted(mine, key=lambda r: _run_id(r) or 0, reverse=True)


def _run_id(run: dict[str, object]) -> int | None:
    value = run.get("id")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _for_pr(run: dict[str, object], pr: int) -> bool:
    prs = run.get("pull_requests")
    return isinstance(prs, list) and any(isinstance(p, dict) and p.get("number") == pr for p in prs)


def _shard_jobs(args: argparse.Namespace, run_id: int, token: str | None) -> list[object]:
    url = f"{args.api}/repos/{args.repo}/actions/runs/{run_id}/jobs?filter=latest&per_page=100"
    jobs = _list(published_sha._get(url, token), "jobs", f"run {run_id}")
    return [j.get("conclusion") for j in jobs if str(j.get("name", "")).startswith(SHARD_PREFIX)]


def _evidence_kept(args: argparse.Namespace, run_id: int, token: str | None) -> int:
    url = f"{args.api}/repos/{args.repo}/actions/runs/{run_id}/artifacts?per_page=100"
    artifacts = _list(published_sha._get(url, token), "artifacts", f"run {run_id}")
    return sum(
        1
        for a in artifacts
        if str(a.get("name", "")).startswith(ARTIFACT_PREFIX) and a.get("expired") is False
    )


def carried_run(args: argparse.Namespace, token: str | None) -> int | None:
    """The newest Test run on this head that ran its shards, if every one passed.

    A run with no shard jobs of its own (one that carried or did nothing) is passed
    over. The newest run that did run shards decides: red, cancelled or still running
    is no carry, even when an older run on the same head was green.
    """
    for run in _runs(args, token):
        run_id = _run_id(run)
        if run_id is None or run_id == args.this_run:
            continue
        shards = _shard_jobs(args, run_id, token)
        if not shards:
            continue
        finished = run.get("status") == "completed" and run.get("conclusion") == "success"
        if not finished or any(c != "success" for c in shards):
            return None
        return run_id if _evidence_kept(args, run_id, token) == len(shards) else None
    return None


GATE_MODES = frozenset({"auto", "label"})


def _current_pr(args: argparse.Namespace, token: str | None) -> dict[str, object]:
    body = published_sha._get(f"{args.api}/repos/{args.repo}/pulls/{args.pr}", token)
    if not isinstance(body, dict):
        raise published_sha.GitHubUnreadableError(f"no pull request {args.pr}")
    return body


def _field(body: dict[str, object], key: str, name: str) -> object:
    part = body.get(key)
    return part.get(name) if isinstance(part, dict) else None


def _not_ready(args: argparse.Namespace) -> str | None:
    if args.merge_gate_mode not in GATE_MODES:
        return "the merge gate is off (MERGE_GATE_MODE)"
    if args.pipeline_ready != "success" or args.pr is None or args.draft:
        return f"not ready on this head ({args.pipeline_ready})"
    return None


def _not_current(pr: dict[str, object], head: str) -> str | None:
    if pr.get("state") != "open" or pr.get("draft") is True:
        return "the PR is closed or a draft now"
    if _field(pr, "head", "sha") != head:
        return f"{head} is no longer the PR's head"
    if _field(pr, "base", "ref") != "main":
        return "the base is not main: the retarget runs the matrix"
    return None


def decide_pipeline(args: argparse.Namespace, token: str | None) -> dict[str, object]:
    """E9: the PR Pipeline runs the matrix once `ready` passed, on the PR's current head.

    A head a newer push superseded, a base other than main (a stacked PR: the matrix
    runs on its retarget, in test.yml) and a draft run nothing. If GitHub cannot be read
    the matrix runs: running is never a false green.
    """
    reason = _not_ready(args)
    if reason is None:
        try:
            reason = _not_current(_current_pr(args, token), args.head)
        except published_sha.GitHubUnreadableError as error:
            return {"mode": "run", "reason": f"PR state unreadable, running anyway: {error}"}
    if reason is not None:
        return {"mode": "none", "reason": reason}
    return {"mode": "run", "reason": f"ready passed on the current head {args.head}"}


def _decide_test(args: argparse.Namespace, token: str | None) -> dict[str, object]:
    if args.draft or args.retarget or args.pr is None:
        return {"mode": "none", "reason": "a draft, a retarget or no PR carries nothing"}
    if not args.label_ok:
        return {"mode": "none", "reason": "label mode and no merge-gate label: nothing carries"}
    try:
        run_id = carried_run(args, token)
    except published_sha.GitHubUnreadableError as error:
        return {"mode": "none", "reason": f"unreadable: {error}"}
    if run_id is None:
        return {"mode": "none", "reason": f"no Test run to carry on {args.head}"}
    return {"mode": "carry", "run_id": run_id, "reason": f"run {run_id} passed on {args.head}"}


def decide(args: argparse.Namespace, token: str | None) -> dict[str, object]:
    if args.pipeline_ready is not None:
        return decide_pipeline(args, token)
    if args.gate:
        return {"mode": "run", "reason": "this event asks for the full matrix"}
    return _decide_test(args, token)


def write_output(result: dict[str, object]) -> None:
    print(json.dumps(result, sort_keys=True))
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with Path(output).open("a", encoding="utf-8") as handle:
            handle.write(f"mode={result['mode']}\nrun_id={result.get('run_id', '')}\n")


def _flag(value: str) -> bool:
    if value not in ("true", "false"):
        raise argparse.ArgumentTypeError(f"expected true or false, got {value!r}")
    return value == "true"


def _api_allowed(api: str) -> bool:
    url = urllib.parse.urlsplit(api)
    return url.scheme == "https" or (url.scheme == "http" and url.hostname in published_sha.LOCAL)


def parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--head", required=True, help="the PR head SHA (or the pushed SHA)")
    parser.add_argument("--gate", required=True, type=_flag, help="test.yml's gate: true|false")
    parser.add_argument("--draft", required=True, type=_flag, help="the PR is a draft: true|false")
    parser.add_argument(
        "--retarget", default=False, type=_flag, help="the base changed: true|false"
    )
    parser.add_argument(
        "--label-ok",
        default=True,
        type=_flag,
        help="false in label mode when the PR lacks the merge-gate label: true|false",
    )
    parser.add_argument(
        "--pipeline-ready", help="E9, in the PR Pipeline: the `ready` job's result on this run"
    )
    parser.add_argument(
        "--merge-gate-mode", default="", help="the MERGE_GATE_MODE variable (PR Pipeline only)"
    )
    parser.add_argument("--pr", type=int, help="the PR number; none on a push")
    parser.add_argument("--this-run", type=int, help="this run's id, never carried")
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", published_sha.REPO))
    parser.add_argument("--api", default=os.environ.get("GITHUB_API_URL", published_sha.API))
    args = parser.parse_args(argv)
    if not published_sha.SHA_RE.match(args.head):
        parser.error(f"--head must be a full 40-character lowercase SHA, got {args.head!r}")
    if not _api_allowed(args.api):
        parser.error(f"--api must be https (http only on this machine), got {args.api!r}")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse(sys.argv[1:] if argv is None else argv)
    write_output(decide(args, os.environ.get("GH_TOKEN") or None))
    return 0


if __name__ == "__main__":
    sys.exit(main())
