#!/usr/bin/env python3
"""Choose the engine commit the nightly sync runs: the newest one CI passed.

The sync used to run whatever `main` held when it started. On 2026-12-06 that
was 3fc89392. Its Test run was still going, and it then failed on all three
interpreters. Over 34 nights from 2026-11-12 the head was PASS 25 times,
PENDING 8 times (a merge shortly before the sync) and FAIL once.

So, starting from the commit the run was triggered on (`--head`):
1. If the head is PENDING or MISSING, wait up to 30 minutes for its checks.
2. If the head is PASS and on `main`, run it.
3. Otherwise, walk `main`'s first-parent history back (at most 20 commits) and
   run the newest commit that is PASS and on `main`.

The laws are still published that night, by the last engine CI passed. A
fallback commit is published as itself. Nothing claims the newer head is
sound, and a green ancestor never stands in for the head's own verdict
(scripts/ci/published_sha.py).

Fail closed. If no commit in that history passes, or GitHub cannot be read,
nothing is chosen and the script exits 1, so the sync does not run.

Writes `sha=<chosen>` and `fallback=true|false` to $GITHUB_OUTPUT. Prints one
JSON line per commit it judged.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import published_sha

WAIT_SECONDS = 1800
POLL_SECONDS = 60
DEPTH = 20


def judge(api: str, sha: str, token: str | None) -> published_sha.Report:
    args = published_sha.parse(["--sha", sha, "--path", "select", "--api", api])
    report = published_sha.evaluate(args, token)
    print(json.dumps(asdict(report), sort_keys=True))
    return report


def judge_head(api: str, head: str, token: str | None, sleep: Callable[[float], None]) -> bool:
    """The head's verdict, waiting while it may still change: True only for PASS on main.

    MISSING is waited for too: a merge seconds before the run has no check runs
    yet. A head main does not hold is never waited for.
    """
    report = judge(api, head, token)
    for _ in range(WAIT_SECONDS // POLL_SECONDS):
        if report.verdict not in ("PENDING", "MISSING") or report.on_main is False:
            break
        sleep(POLL_SECONDS)
        report = judge(api, head, token)
    return report.verdict == "PASS" and report.on_main is True


def history(head: str, repo: Path) -> list[str]:
    # A fixed argv, no shell; `head` was checked to be a 40-character SHA.
    done = subprocess.run(  # noqa: S603
        ["git", "-C", str(repo), "rev-list", "--first-parent", f"--max-count={DEPTH}", head],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.split()


def choose(
    args: argparse.Namespace, token: str | None, sleep: Callable[[float], None]
) -> str | None:
    if judge_head(args.api, args.head, token, sleep):
        return args.head
    for sha in history(args.head, args.repo)[1:]:
        report = judge(args.api, sha, token)
        if report.verdict == "PASS" and report.on_main is True:
            return sha
    return None


def write_output(chosen: str, head: str) -> None:
    fallback = chosen != head
    if fallback:
        print(
            f"::warning::engine: {head} has no passing CI; "
            f"the sync runs {chosen}, the newest commit that has"
        )
    print(f"engine: {chosen} (fallback={str(fallback).lower()})", file=sys.stderr)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with Path(out).open("a", encoding="utf-8") as handle:
            handle.write(f"sha={chosen}\nfallback={str(fallback).lower()}\n")


def parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--head", required=True, help="the full SHA the run was triggered on")
    parser.add_argument(
        "--repo", type=Path, default=Path.cwd(), help="a checkout holding that history"
    )
    parser.add_argument("--api", default=os.environ.get("GITHUB_API_URL", published_sha.API))
    args = parser.parse_args(argv)
    published_sha.parse(["--sha", args.head, "--path", "select", "--api", args.api])
    return args


def main(argv: list[str] | None = None, sleep: Callable[[float], None] = time.sleep) -> int:
    args = parse(sys.argv[1:] if argv is None else argv)
    try:
        chosen = choose(args, os.environ.get("GH_TOKEN") or None, sleep)
    except (subprocess.CalledProcessError, OSError) as error:
        print(f"engine: history of {args.head} not readable: {error}", file=sys.stderr)
        return 1
    if chosen is None:
        print(
            f"engine: no commit in the last {DEPTH} of {args.head} passed CI; not syncing",
            file=sys.stderr,
        )
        return 1
    write_output(chosen, args.head)
    return 0


if __name__ == "__main__":
    sys.exit(main())
