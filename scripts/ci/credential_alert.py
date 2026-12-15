#!/usr/bin/env python3
"""File the credential check's result as one actionable GitHub issue (#1250).

`token-expiry.yml` warned twice that `LOVSPOR_CI_PUSH_TOKEN` would expire on
2026-12-09, and both warnings were failed scheduled runs: an e-mail nobody read.
The token lapsed and four PRs blocked at `actions/checkout` (#1244). A failed
run is a poor alert because it does not stay where work is tracked.

This reads the result `token_expiry.py --json-out` wrote and keeps exactly one
open issue per credential and kind of trouble:

- `expiry`: the token is valid but expires within 30 days. The issue escalates
  with a comment at 30, 14, 7 and 1 day before the date, and only then: a
  daily run that finds the same stage changes nothing.
- `invalid`: GitHub refused the token, or the token cannot reach the repo.
  That is a different action (it already fails every run), so it is a
  different issue, and it closes the `expiry` one.
- `unverifiable`: the check reached no verdict (API error, unreadable header,
  missing result). Silence is not a pass, so this is an issue too.

A credential that is valid and more than 30 days from expiry closes every open
alert with a comment. The script authenticates with the run's own
`GITHUB_TOKEN` (`--token-env`, default `GH_TOKEN`), never with the credential
it reports on: a dead push token cannot silence its own alert. A failed
delivery exits nonzero, so the run turns red and the run notification is the
fallback.

Stdlib only, so the workflow runs it with the runner's own python3.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

STAGES = (1, 7, 14, 30)
LABEL = "agentic-ci"
NO_VALUE = "-"
_MARKER = "<!-- credential-alert secret={secret} kind={kind} stage={stage} expires={expires} -->"
_MARKER_RE = re.compile(
    r"<!-- credential-alert secret=(?P<secret>\S+) kind=(?P<kind>\S+) "
    r"stage=(?P<stage>\S+) expires=(?P<expires>\S+) -->"
)
_PAGE = 100


class DeliveryError(Exception):
    """GitHub did not accept an alert call; the run must fail loudly."""


@dataclass(frozen=True)
class Alert:
    """The one alert a credential needs now: its kind, stage and expiry."""

    kind: str
    stage: str = NO_VALUE
    expires: str = NO_VALUE


@dataclass(frozen=True)
class Context:
    """What every message names: the secret, the check's words, the repo, the run."""

    secret: str
    message: str
    repo: str
    run_url: str
    # #1254: `pat` (a token with an expiry date) or `app-key` (the CI push
    # App's private key, whose date is the owner's 90-day rotation policy).
    credential: str = "pat"


def stage_for(days: float) -> int | None:
    """The tightest escalation stage `days` has reached, or None beyond 30."""
    for stage in STAGES:
        if days <= stage:
            return stage
    return None


def desired(result: dict[str, Any], now: datetime) -> Alert | None:
    """The alert the check's result calls for; None means all is well."""
    kind = result.get("kind")
    if kind in ("invalid", "unverifiable"):
        return Alert(kind)
    if kind != "valid":
        return Alert("unverifiable")
    expires = result.get("expires")
    if not expires:
        return None
    try:
        when = datetime.fromisoformat(expires)
    except (TypeError, ValueError):
        return Alert("unverifiable")
    stage = stage_for((when - now).total_seconds() / 86400)
    return None if stage is None else Alert("expiry", str(stage), when.isoformat())


def load_result(path: Path) -> dict[str, Any]:
    """The check's result; a missing or unreadable file is an empty result."""
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


class GitHub:
    """The few REST calls the alert needs, over the stdlib."""

    def __init__(self, api_url: str, repo: str, token: str) -> None:
        if urllib.parse.urlsplit(api_url).scheme not in ("https", "http"):
            raise SystemExit(f"--api-url must be an http(s) URL, not {api_url!r}")
        self._base = f"{api_url.rstrip('/')}/repos/{repo}"
        self._token = token

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        """One request; anything but a 2xx answer is a DeliveryError."""
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(  # noqa: S310 - scheme checked in __init__
            f"{self._base}{path}",
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self._token}",
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raise DeliveryError(f"{method} {path} answered HTTP {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise DeliveryError(f"{method} {path} failed: {exc.reason}") from exc
        return json.loads(raw) if raw else None


def open_alerts(github: GitHub, secret: str) -> dict[str, tuple[int, Alert]]:
    """This secret's open alert issues, by kind, read from their markers."""
    found: dict[str, tuple[int, Alert]] = {}
    page = 1
    while True:
        query = f"?state=open&labels={LABEL}&per_page={_PAGE}&page={page}"
        issues = github.call("GET", f"/issues{query}") or []
        for issue in issues:
            match = _MARKER_RE.search(issue.get("body") or "")
            if match and "pull_request" not in issue and match["secret"] == secret:
                alert = Alert(match["kind"], match["stage"], match["expires"])
                found.setdefault(alert.kind, (issue["number"], alert))
        if len(issues) < _PAGE:
            return found
        page += 1


def title(alert: Alert, ctx: Context) -> str:
    """The issue title, which says what is wrong without opening it."""
    if alert.kind == "expiry":
        due = "is due for rotation" if ctx.credential == "app-key" else "expires"
        return f"credential: {ctx.secret} {due} within {alert.stage} day(s) ({alert.expires[:10]})"
    if alert.kind == "invalid":
        return f"credential: {ctx.secret} is rejected by GitHub; CI runs that use it fail"
    return f"credential: {ctx.secret} could not be checked"


def _renewal(ctx: Context) -> list[str]:
    if ctx.credential == "app-key":
        return _rotation(ctx)
    return [
        "To renew:",
        "1. At https://github.com/settings/personal-access-tokens, regenerate the token behind "
        f"`{ctx.secret}`, with the same repository access and permissions.",
        f"2. `gh secret set {ctx.secret} --repo {ctx.repo}` (paste the token at the prompt).",
        f"3. `gh workflow run token-expiry.yml --repo {ctx.repo}`. This issue closes itself "
        "when the check passes.",
    ]


def _rotation(ctx: Context) -> list[str]:
    return [
        "To rotate the `lovspor-ci-push` App key (owner only; docs/ci-push-app.md):",
        "1. At https://github.com/settings/apps/lovspor-ci-push, under Private keys, "
        "generate a new private key.",
        f'2. `gh secret set {ctx.secret} --repo {ctx.repo} < "<path to the new .pem>"`',
        f"3. `gh variable set LOVSPOR_CI_APP_KEY_ROTATED_AT --repo {ctx.repo} "
        '--body "$(date -u +%Y-%m-%d)"`, then delete the local `.pem`.',
        "4. On the same settings page, delete the old key, so exactly one is left.",
        f"5. `gh workflow run token-expiry.yml --repo {ctx.repo}`. This issue closes itself "
        "when the check passes.",
        "If the App reaches more than this repository, set its installation to this "
        "repository only before anything else.",
    ]


def body(alert: Alert, ctx: Context) -> str:
    """The issue body: the marker, the evidence, and what to do."""
    marker = _MARKER.format(
        secret=ctx.secret, kind=alert.kind, stage=alert.stage, expires=alert.expires
    )
    lines = [marker, "", f"The credential check reported: `{ctx.message}`", ""]
    if alert.kind == "unverifiable":
        lines += [
            "The check reached no verdict, which is not a pass. Re-run it:",
            f"`gh workflow run token-expiry.yml --repo {ctx.repo}`. If it persists, read the "
            "run's log; GitHub's API or the runner is the likely cause.",
        ]
    else:
        lines += _renewal(ctx)
    return "\n".join([*lines, "", f"Run: {ctx.run_url}"])


def _comment(github: GitHub, number: int, text: str) -> None:
    github.call("POST", f"/issues/{number}/comments", {"body": text})


def raise_alert(github: GitHub, want: Alert, have: tuple[int, Alert] | None, ctx: Context) -> int:
    """Open, escalate or leave alone the issue for `want`; return its number."""
    content = {"title": title(want, ctx), "body": body(want, ctx)}
    if have is None:
        created = github.call("POST", "/issues", {**content, "labels": [LABEL]})
        return int(created["number"])
    number, previous = have
    if previous != want:
        github.call("PATCH", f"/issues/{number}", content)
        _comment(
            github, number, f"{_change(previous, want)}: {title(want, ctx)}.\n\nRun: {ctx.run_url}"
        )
    return number


def _change(previous: Alert, want: Alert) -> str:
    """`Escalated` when the deadline moved closer; `Updated` for a new date."""
    if previous.stage.isdigit() and want.stage.isdigit() and int(want.stage) < int(previous.stage):
        return "Escalated"
    return "Updated"


def retire(github: GitHub, number: int, reason: str, ctx: Context) -> None:
    """Close an alert that no longer applies, saying why."""
    _comment(github, number, f"{reason}\n\nRun: {ctx.run_url}")
    github.call("PATCH", f"/issues/{number}", {"state": "closed", "state_reason": "completed"})


def reconcile(github: GitHub, want: Alert | None, ctx: Context) -> list[str]:
    """Bring the open issues in line with `want`; return what was done."""
    current = open_alerts(github, ctx.secret)
    done: list[str] = []
    kept = None
    if want is not None:
        kept = raise_alert(github, want, current.get(want.kind), ctx)
        done.append(f"{want.kind} alert #{kept}")
    for kind, (number, _alert) in sorted(current.items()):
        if want is not None and kind == want.kind:
            continue
        reason = (
            f"Superseded by #{kept}."
            if kept
            else f"Resolved: the check now passes for `{ctx.secret}`."
        )
        retire(github, number, reason, ctx)
        done.append(f"closed {kind} alert #{number}")
    return done


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--result", type=Path, required=True, help="token_expiry.py --json-out")
    parser.add_argument("--secret", required=True, help="the secret the result is about")
    parser.add_argument("--repo", required=True)
    parser.add_argument("--run-url", default="(run URL unknown)")
    parser.add_argument("--api-url", default="https://api.github.com")
    parser.add_argument("--token-env", default="GH_TOKEN", help="env var with the run's token")
    parser.add_argument("--credential", choices=("pat", "app-key"), default="pat")
    args = parser.parse_args(argv)

    result = load_result(args.result)
    if result.get("secret") not in (None, args.secret):
        result = {}
    message = str(result.get("message") or "the check wrote no result")
    ctx = Context(args.secret, message, args.repo, args.run_url, args.credential)
    want = desired(result, datetime.now(UTC))
    try:
        github = GitHub(args.api_url, args.repo, os.environ.get(args.token_env, ""))
        for line in reconcile(github, want, ctx) or ["no alert needed, none open"]:
            print(line)
    except DeliveryError as exc:
        print(f"::error::the credential alert was not delivered: {exc}")
        return 2
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
