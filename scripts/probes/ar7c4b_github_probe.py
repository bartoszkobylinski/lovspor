"""AR7c-4B: opt-in live probes of GitHub behaviour AR7c assumes (#1077, #1071, #1046).

**Live, opt-in, disposable only.** Nothing here runs in CI or in the test
suite. A probe runs only when all of these hold:

- ``LOVSPOR_LIVE_GITHUB_PROBE`` equals :data:`OPT_IN`;
- the target repository's name matches :data:`ALLOWED_REPO`, under
  :data:`ALLOWED_OWNER`, and is not one of :data:`NEVER`;
- before any mutation, GitHub itself shows the repository private, not a
  fork, and with exactly the description :data:`MARKER`.

Lovspor's own repositories (:data:`NEVER`) are refused by name before any
request.

**Credentials.** The ruleset probe calls ``gh api`` and lets ``gh`` hold the
owner's token. The App probes read the test App's private key from a file
and keep tokens in memory. Neither is ever written out or printed. Every
capture passes through :func:`sanitized`.

**Probes:**

- ``rulesets``: on a disposable repository, a tag ruleset for
  ``refs/tags/forarbeider-attestation-*`` and a branch ruleset for ``main``
  and ``refs/heads/probe-protected``. It tries creation, update (a move) and
  deletion through the REST API and through ``git push``, beside unprotected
  control refs. It deletes its rulesets at the end.
- ``installation-scope`` and ``suspension`` (#1077): need a test GitHub App
  and its installation on two disposable repositories. Both are owner acts in
  GitHub's web UI. The probes take the App id, key file and installation id.
  ``suspension`` needs the owner's reviewed installation record
  (``--approval``) and refuses before suspending unless GitHub's complete
  view agrees with it (``ar7c4b_suspension``). It always unsuspends in a
  ``finally`` block and checks that it worked. The report is always written
  first. The exit code is 3 for a restoration incident (even beside a probe
  failure), 4 for a probe failure whose restoration was checked, and 0
  otherwise.

Each step records the expected outcome, the sanitized request and response
(status, request id, date, API version, body), and the outcome. Each probe
also records a verdict per assumption: ``LIVE VERIFIED``, ``LIVE CONTRADICTED``,
``INCONCLUSIVE`` or ``NOT RUN``.

**Cleanup and recovery** (also printed by each probe):

- the rulesets are deleted by the probe itself; ``gh api
  repos/<owner>/<repo>/rulesets`` lists any left behind;
- the disposable repository is deleted by the owner, because the probe's
  token cannot: ``gh repo delete <owner>/<repo> --yes`` (needs the
  ``delete_repo`` scope: ``gh auth refresh -s delete_repo``);
- a test installation left suspended is restored with
  ``DELETE /app/installations/<id>/suspended`` (App JWT), or in the App's
  installation settings.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal

OPT_IN: Final = "i-understand-this-mutates-a-disposable-github-repository"
ALLOWED_OWNER: Final = "bartoszkobylinski"
ALLOWED_REPO: Final = re.compile(r"^lovspor-ar7c4b-probe-[a-z0-9-]{1,32}$")
NEVER: Final = frozenset(
    {"lovspor", "lovverk", "lovverk-forarbeider", "norwegian-dynaword", "skandibarn"}
)
MARKER: Final = "DISPOSABLE AR7c-4B probe (#1077, #1046); safe to delete"
API_VERSION: Final = "2022-11-28"
TAG_PREFIX: Final = "forarbeider-attestation-"
Verdict = Literal["LIVE VERIFIED", "LIVE CONTRADICTED", "INCONCLUSIVE", "NOT RUN"]
_SECRET_KEYS: Final = frozenset(
    {"token", "access_token", "refresh_token", "authorization", "private_key", "client_secret"}
)
_SECRET_VALUE: Final = re.compile(
    r"(ghs|ghp|gho|ghu|ghr|github_pat)_[A-Za-z0-9_]+|-----BEGIN [A-Z ]*PRIVATE KEY"
    # A private repository's raw download URL carries a short-lived token.
    r"|(?<=[?&]token=)[^&\s\"]+"
)
_KEEP_HEADERS: Final = ("x-github-request-id", "date", "x-github-api-version-selected")


class Refused(Exception):  # noqa: N818 - a refusal to probe, not a bug
    """The probe will not touch this target."""


def sanitized(value: Any) -> Any:
    """``value`` with every token-shaped key or value replaced by ``<redacted>``."""
    if isinstance(value, dict):
        return {
            k: "<redacted>" if str(k).lower() in _SECRET_KEYS else sanitized(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [sanitized(item) for item in value]
    if isinstance(value, str):
        return _SECRET_VALUE.sub("<redacted>", value)
    return value


def named_target(full_name: str) -> tuple[str, str]:
    """The owner and name of an allowlisted disposable repository, refused by name first."""
    owner, _, name = full_name.partition("/")
    if name in NEVER or owner != ALLOWED_OWNER or not ALLOWED_REPO.fullmatch(name):
        raise Refused(f"{full_name!r} is not an allowlisted disposable repository")
    return owner, name


def proven_disposable(repository: dict[str, Any]) -> None:
    """GitHub's own view of the repository must mark it disposable before any mutation."""
    named_target(str(repository.get("full_name")))
    shown = (repository.get("private"), repository.get("fork"), repository.get("description"))
    if shown != (True, False, MARKER):
        raise Refused(f"repository is (private, fork, description) {shown!r}, not disposable")


def opted_in(environ: dict[str, str]) -> None:
    if environ.get("LOVSPOR_LIVE_GITHUB_PROBE") != OPT_IN:
        raise Refused(f"set LOVSPOR_LIVE_GITHUB_PROBE={OPT_IN} to run a live probe")


@dataclass
class Capture:
    """One request and GitHub's answer, sanitized."""

    method: str
    path: str
    request: Any
    status: int
    headers: dict[str, str]
    body: Any


@dataclass
class Step:
    name: str
    expected: str
    capture: Capture | None
    outcome: str


@dataclass
class Report:
    probe: str
    target: str
    started_at: str
    steps: list[Step] = field(default_factory=list)
    verdicts: dict[str, dict[str, str]] = field(default_factory=dict)
    cleanup: list[str] = field(default_factory=list)
    #: Set by a probe that changes state and must undo it: whether undoing was checked.
    restored: bool | None = None
    #: An operational incident: what is wrong, why, and the exact recovery steps.
    incident: dict[str, Any] | None = None
    #: The probe's own failure, kept beside the restoration outcome, never instead of it.
    failure: dict[str, Any] | None = None

    def judge(self, assumption: str, verdict: Verdict, why: str) -> None:
        self.verdicts[assumption] = {"verdict": verdict, "why": why}


def parse_included(text: str) -> tuple[int, dict[str, str], Any]:
    """Status, kept headers and JSON body from ``gh api --include`` output."""
    head, _, body = text.replace("\r\n", "\n").partition("\n\n")
    lines = head.splitlines()
    match = re.match(r"HTTP/\S+ (\d{3})", lines[0] if lines else "")
    status = int(match.group(1)) if match else 0
    headers = {}
    for line in lines[1:]:
        key, _, value = line.partition(":")
        if key.strip().lower() in _KEEP_HEADERS:
            headers[key.strip().lower()] = value.strip()
    try:
        parsed = json.loads(body) if body.strip() else None
    except ValueError:
        parsed = body.strip()[:500]
    return status, headers, parsed


Api = Callable[[str, str, Any], Capture]


def gh_api(method: str, path: str, payload: Any = None) -> Capture:
    """One REST call through ``gh api``, which holds the owner's token."""
    command = ["gh", "api", "--include", "-X", method, path]
    command += ["-H", f"X-GitHub-Api-Version: {API_VERSION}"]
    if payload is not None:
        command += ["--input", "-"]
    done = subprocess.run(  # noqa: S603 - fixed argv, no shell
        command,
        input=None if payload is None else json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )
    status, headers, body = parse_included(done.stdout)
    return Capture(method, path, sanitized(payload), status, headers, sanitized(body))


def git_push(clone: Path, refspec: str, force: bool) -> Capture:
    """One ``git push`` over HTTPS, with ``gh`` as the credential helper."""
    command = ["git", "-C", str(clone), "-c", "credential.helper="]
    command += ["-c", "credential.helper=!gh auth git-credential", "push", "--porcelain"]
    command += ["--force"] if force else []
    command += ["origin", refspec]
    done = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
    lines = [line for line in (done.stdout + done.stderr).splitlines() if line.strip()]
    return Capture("GIT PUSH", refspec, {"force": force}, done.returncode, {}, sanitized(lines))


def record(report: Report, name: str, expected: str, capture: Capture) -> Capture:
    rejected = capture.status >= 400 or (capture.method == "GIT PUSH" and capture.status != 0)  # noqa: PLR2004
    outcome = "rejected" if rejected else "allowed"
    report.steps.append(Step(name, expected, capture, outcome))
    return capture


def rule_violation(capture: Capture) -> bool:
    """Whether GitHub refused the change because of a repository rule, not auth."""
    text = json.dumps(capture.body).lower()
    if capture.method == "GIT PUSH":
        return capture.status != 0 and ("rule" in text or "gh013" in text)
    return capture.status == 422 and "rule" in text  # noqa: PLR2004


def write_report(report: Report, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(asdict(report), indent=2, sort_keys=True) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="probe", required=True)
    rules = sub.add_parser("rulesets")
    rules.add_argument("--repo", required=True, help="owner/name of the disposable repository")
    rules.add_argument("--out", type=Path, required=True)
    for name in ("installation-scope", "suspension"):
        app = sub.add_parser(name)
        app.add_argument("--app-id", type=int, required=True)
        app.add_argument("--key-file", type=Path, required=True)
        app.add_argument("--installation-id", type=int, required=True)
        app.add_argument(
            "--expect", nargs="*", default=[], help="owner/name of each installed repo"
        )
        app.add_argument("--out", type=Path, required=True)
        if name == "suspension":
            app.add_argument(
                "--approval",
                type=Path,
                required=True,
                help="the owner's reviewed installation record (JSON)",
            )
    args = parser.parse_args(argv)
    # One module object for the probe's own names, whether run as ``-m`` or imported.
    from scripts.probes import ar7c4b_github_probe as probe  # noqa: PLC0415
    from scripts.probes import ar7c4b_installation as installs  # noqa: PLC0415
    from scripts.probes import ar7c4b_suspension as suspension  # noqa: PLC0415
    from scripts.probes.ar7c4b_rulesets import run_rulesets  # noqa: PLC0415

    try:
        probe.opted_in(dict(os.environ))
        if args.probe == "rulesets":
            workdir = Path(tempfile.mkdtemp())
            report = run_rulesets(args.repo, probe.gh_api, probe.git_push, workdir)
        else:
            call = installs.http_call(args.app_id, installs.read_key(args.key_file))
            if args.probe == "installation-scope":
                report = installs.run_installation_scope(call, args.installation_id, args.expect)
            else:
                approval = suspension.load_approval(args.approval)
                if (approval.app_id, approval.installation_id) != (
                    args.app_id,
                    args.installation_id,
                ):
                    raise probe.Refused("--app-id/--installation-id differ from the approval")
                report = suspension.run_suspension(call, approval)
    except probe.Refused as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
        return 2
    write_report(report, args.out)
    for assumption, verdict in report.verdicts.items():
        print(f"{verdict['verdict']:18} {assumption}: {verdict['why']}")
    print("cleanup:", *report.cleanup, sep="\n  ")
    if report.failure is not None:
        print("PROBE FAILED:", json.dumps(report.failure, indent=2), file=sys.stderr)
    if report.incident is not None:
        print("INCIDENT:", json.dumps(report.incident, indent=2), file=sys.stderr)
        return 3
    return 4 if report.failure is not None else 0


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


if __name__ == "__main__":
    sys.exit(main())
