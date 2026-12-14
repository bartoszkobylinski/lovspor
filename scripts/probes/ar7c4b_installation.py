"""AR7c-4B installation-scope probe (#1077): what a test App's token lists.

Run through ``ar7c4b_github_probe.py installation-scope``, never directly.
It reads only, apart from minting short-lived tokens. The suspension probe,
which changes state, is :mod:`scripts.probes.ar7c4b_suspension`.

Both need a **test GitHub App**, which is an owner act in GitHub's web UI:

- name: matches :data:`ALLOWED_APP` (``lovspor-ar7c4b-probe-<suffix>``);
- permissions: Repository ``Metadata: read`` only; no webhook;
- installable only on the owner's account;
- installed with "Only select repositories" on exactly the disposable
  repositories passed as ``--expect`` (two of them);
- a private key downloaded to a file only its owner can read.

Before any request beyond ``GET /app``, the probe refuses an App whose slug
is not allowlisted.
"""

import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final

import jwt
from scripts.probes.ar7c4b_github_probe import (
    API_VERSION,
    Capture,
    Refused,
    Report,
    named_target,
    now,
    record,
    sanitized,
)

API: Final = "https://api.github.com"
ALLOWED_APP: Final = re.compile(r"^lovspor-ar7c4b-probe-[a-z0-9-]{1,32}$")
REPORT_SCOPE: Final = {"metadata": "read"}
OK: Final = 200
CREATED: Final = 201
NO_CONTENT: Final = 204
_KEEP: Final = ("x-github-request-id", "date", "x-github-api-version-selected", "link")

#: method, path, authorization ("jwt" or a token), payload -> capture and raw body.
Call = Callable[[str, str, str, Any], tuple[Capture, Any]]


def http_call(app_id: int, key: bytes) -> Call:
    """Calls to api.github.com as the test App: ``auth`` is ``"jwt"`` or an installation token."""

    def call(method: str, path: str, auth: str, payload: Any = None) -> tuple[Capture, Any]:
        stamp = int(time.time())
        claims = {"iat": stamp - 30, "exp": stamp + 300, "iss": str(app_id)}
        bearer = jwt.encode(claims, key, algorithm="RS256") if auth == "jwt" else auth
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {bearer}",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": "lovspor-ar7c4b-probe",
        }
        data = None if payload is None else json.dumps(payload).encode()
        request = urllib.request.Request(f"{API}{path}", data, headers, method=method)  # noqa: S310
        try:
            with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310  # nosec B310
                status, kept, raw = response.status, response.headers, response.read()
        except urllib.error.HTTPError as error:
            status, kept, raw = error.code, error.headers, error.read()
        body = json.loads(raw) if raw.strip() else None
        shown = {k.lower(): v for k, v in kept.items() if k.lower() in _KEEP}
        return Capture(method, path, sanitized(payload), status, shown, sanitized(body)), body

    return call


def _app(call: Call, report: Report) -> dict[str, Any]:
    capture, body = call("GET", "/app", "jwt", None)
    record(report, "GET /app with the App JWT", "allowed", capture)
    slug = body.get("slug") if isinstance(body, dict) else None
    if not isinstance(slug, str) or not ALLOWED_APP.fullmatch(slug):
        raise Refused(f"App {slug!r} is not an allowlisted test App")
    return dict(body)


def _mint(
    call: Call, report: Report, installation: int, name: str, extra: Any = None
) -> str | None:
    payload = {"permissions": REPORT_SCOPE} | (extra or {})
    path = f"/app/installations/{installation}/access_tokens"
    capture, body = call("POST", path, "jwt", payload)
    record(report, name, "allowed", capture)
    return body.get("token") if capture.status == CREATED and isinstance(body, dict) else None


def _listing(call: Call, report: Report, token: str, name: str, query: str = "per_page=100") -> Any:
    capture, body = call("GET", f"/installation/repositories?{query}", token, None)
    record(report, name, "allowed", capture)
    return capture, body


def _names(body: Any) -> list[str]:
    repositories = body.get("repositories") if isinstance(body, dict) else None
    return sorted(str(r.get("full_name")) for r in repositories or [] if isinstance(r, dict))


def run_installation_scope(call: Call, installation: int, expect: list[str]) -> Report:
    for name in expect:
        named_target(name)
    report = Report("installation-scope", f"installation {installation}", now())
    _app(call, report)
    detail, _ = call("GET", f"/app/installations/{installation}", "jwt", None)
    record(report, "GET /app/installations/{id} with the App JWT", "allowed", detail)
    token = _mint(call, report, installation, "mint metadata: read, no repository_ids")
    if token is None:
        report.judge("installation_repositories_lists_every_repository", "INCONCLUSIVE", "no token")
        return report
    _, body = _listing(call, report, token, "GET /installation/repositories, per_page=100")
    listed, total = _names(body), (body or {}).get("total_count")
    _, first_page = _listing(
        call, report, token, "GET /installation/repositories, per_page=1", "per_page=1"
    )
    paged = report.steps[-1].capture
    first_id = ((body or {}).get("repositories") or [{}])[0].get("id")
    narrow = _mint(
        call,
        report,
        installation,
        "mint restricted to one repository_id",
        {"repository_ids": [first_id]},
    )
    narrow_body = (
        _listing(call, report, narrow, "GET /installation/repositories, restricted token")[1]
        if narrow
        else None
    )
    _judge_scope(report, (sorted(expect), listed, total), (first_page, paged), narrow_body)
    return report


def _judge_scope(
    report: Report,
    full: tuple[list[str], list[str], Any],
    paged: tuple[Any, Capture | None],
    narrow: Any,
) -> None:
    expected, listed, total = full
    report.judge(
        "installation_repositories_lists_every_repository",
        "LIVE VERIFIED" if listed == expected else "LIVE CONTRADICTED",
        f"listed {listed}, installed on {expected}",
    )
    report.judge(
        "total_count_is_the_installation_scope",
        "LIVE VERIFIED" if total == len(expected) else "LIVE CONTRADICTED",
        f"total_count {total} for {len(expected)} installed repositories",
    )
    page, capture = paged
    link = (capture.headers.get("link") if capture else "") or ""
    hidden = len(_names(page)) < len(expected) and 'rel="next"' in link
    report.judge(
        "a_single_page_can_hide_repositories_and_says_so",
        "LIVE VERIFIED" if hidden else "INCONCLUSIVE",
        f"per_page=1 listed {len(_names(page))}, Link next: {'rel="next"' in link}",
    )
    narrowed = None if narrow is None else (narrow or {}).get("total_count")
    report.judge(
        "a_repository_restricted_token_lists_only_its_repositories",
        "INCONCLUSIVE"
        if narrowed is None
        else ("LIVE VERIFIED" if narrowed == 1 else "LIVE CONTRADICTED"),
        f"restricted token total_count {narrowed}",
    )


def read_key(location: Path) -> bytes:
    if location.stat().st_mode & 0o077:
        raise Refused("the test App key must be readable by its owner only")
    return location.read_bytes()
