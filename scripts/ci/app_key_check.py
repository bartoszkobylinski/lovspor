#!/usr/bin/env python3
"""Check the CI push App's key: does it work, is it scoped, is it due (#1254).

`lovspor-ci-push` is a GitHub App whose private key is stored as the Actions
secret `LOVSPOR_CI_APP_PRIVATE_KEY`. A private key has no expiry date of its
own, so the owner's policy gives it one: rotate every 90 days. GitHub exposes
no key creation date to a workflow, so the owner records each rotation in the
repository variable `LOVSPOR_CI_APP_KEY_ROTATED_AT` (an ISO date), and the
policy deadline is that date plus `--policy-days`.

The workflow mints an installation token with the key (metadata read only, no
repository narrowing, so the token sees the whole installation) and hands it
here. One request answers both remaining questions:

- the key works: `GET /installation/repositories` is accepted;
- the scope holds: the installation reaches exactly `--repo`. An App that also
  reaches another repository breaks the owner decision of 2026-12-10, so that
  is reported as `invalid`, not as a pass.

The result has the shape `token_expiry.py --json-out` writes, so
`credential_alert.py` files it: `valid` with the policy deadline as `expires`
(escalated at 30, 14, 7 and 1 day), `invalid` (no token minted, rejected, or
scope wider than one repository), or `unverifiable` (any other answer, or no
recorded rotation date). The token never reaches the output.

Stdlib only, so the workflow runs it with the runner's own python3.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

HTTP_OK = 200
_REJECTED = frozenset({401, 403, 404})
UNREACHABLE = 0
# An accepted answer that does not list repositories: not a scope to judge.
MALFORMED = -1
_PAGE = 100


@dataclass(frozen=True)
class Answer:
    """What the API said: a status and, when accepted, the repositories reached."""

    status: int
    repositories: tuple[str, ...] = ()


@dataclass(frozen=True)
class Result:
    """The verdict and the fields `credential_alert.py` reads."""

    kind: str
    ok: bool
    message: str
    expires: str | None = None


def ask(api_url: str, token: str) -> Answer:
    """List the installation's repositories with the minted token."""
    if urllib.parse.urlsplit(api_url).scheme not in ("https", "http"):
        raise SystemExit(f"--api-url must be an http(s) URL, not {api_url!r}")
    names: list[str] = []
    page = 1
    while True:
        answer, batch = _page(api_url, token, page)
        if answer.status != HTTP_OK:
            return answer
        names += batch
        if len(batch) < _PAGE:
            return Answer(HTTP_OK, tuple(sorted(names)))
        page += 1


def _page(api_url: str, token: str, page: int) -> tuple[Answer, list[str]]:
    request = urllib.request.Request(  # noqa: S310 - scheme checked in ask()
        f"{api_url.rstrip('/')}/installation/repositories?per_page={_PAGE}&page={page}",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            body = response.read()
    except urllib.error.HTTPError as exc:
        return Answer(exc.code), []
    except urllib.error.URLError:
        return Answer(UNREACHABLE), []
    repos = _names(body)
    if repos is None:
        return Answer(MALFORMED), []
    return Answer(HTTP_OK), repos


def _names(body: bytes) -> list[str] | None:
    """The page's repository names, or None when the body is not that list."""
    try:
        payload: Any = json.loads(body or b"{}")
    except ValueError:
        return None
    items = payload.get("repositories") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        return None
    names = [item.get("full_name") if isinstance(item, dict) else None for item in items]
    if not all(isinstance(name, str) for name in names):
        return None
    return [str(name) for name in names]


def deadline(rotated_at: str, policy_days: int) -> datetime | None:
    """The policy deadline: the recorded rotation date plus the policy."""
    try:
        day = date.fromisoformat(rotated_at.strip())
    except ValueError:
        return None
    start = datetime(day.year, day.month, day.day, tzinfo=UTC)
    return start + timedelta(days=policy_days)


def _access(answer: Answer | None, repo: str, name: str) -> Result | None:
    """A verdict about access alone, or None when the key works as scoped."""
    if answer is None:
        return Result("invalid", False, f"{name}: no installation token could be minted")
    if answer.status in _REJECTED:
        return Result("invalid", False, f"{name}: GitHub refused the token (HTTP {answer.status})")
    if answer.status != HTTP_OK:
        why = {
            UNREACHABLE: "the API was unreachable",
            MALFORMED: "the API's answer was not a repository list",
        }.get(answer.status, f"the API answered HTTP {answer.status}")
        return Result("unverifiable", False, f"{name} could not be checked: {why}")
    if answer.repositories != (repo,):
        reached = ", ".join(answer.repositories) or "no repository"
        return Result("invalid", False, f"{name}: the App reaches {reached}, not only {repo}")
    return None


def judge(
    answer: Answer | None, rotated_at: str, now: datetime, args: argparse.Namespace
) -> Result:
    """Turn the access answer and the rotation date into one verdict."""
    refused = _access(answer, args.repo, args.name)
    if refused is not None:
        return refused
    due = deadline(rotated_at, args.policy_days)
    if due is None:
        return Result(
            "unverifiable",
            False,
            f"{args.name}: LOVSPOR_CI_APP_KEY_ROTATED_AT is not an ISO date ({rotated_at!r})",
        )
    days = (due - now).total_seconds() / 86400
    when = f"{args.name} is due for rotation {due:%Y-%m-%d} ({days:.1f} days from now)"
    ok = days > args.warn_days
    return Result("valid", ok, when if ok else f"{when}; rotate it", due.isoformat())


def _report(result: Result) -> None:
    print(f"::{'notice' if result.ok else 'error'}::{result.message}")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with Path(summary).open("a", encoding="utf-8") as handle:
            handle.write(f"{'✅' if result.ok else '❌'} {result.message}\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True, help="the secret the result is about")
    parser.add_argument("--repo", required=True, help="the one owner/name the App may reach")
    parser.add_argument("--token-env", required=True, help="env var with the minted token")
    parser.add_argument("--rotated-at-env", required=True, help="env var with the rotation date")
    parser.add_argument("--policy-days", type=int, default=90)
    parser.add_argument("--warn-days", type=int, default=14)
    parser.add_argument("--api-url", default="https://api.github.com")
    parser.add_argument("--json-out", type=Path)
    args = parser.parse_args(argv)

    token = os.environ.get(args.token_env, "").strip()
    answer = ask(args.api_url, token) if token else None
    rotated_at = os.environ.get(args.rotated_at_env, "")
    result = judge(answer, rotated_at, datetime.now(UTC), args)
    _report(result)
    if args.json_out is not None:
        record = {
            "secret": args.name,
            "kind": result.kind,
            "expires": result.expires,
            "ok": result.ok,
            "message": result.message,
        }
        args.json_out.write_text(json.dumps(record, sort_keys=True) + "\n", encoding="utf-8")
    return 0 if result.ok else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
