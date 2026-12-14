"""AR7c-4B suspension probe (#1077), gated by an owner-approved installation record.

Run through ``ar7c4b_github_probe.py suspension --approval <file>``, never
directly.

**Why a record.** Suspending an installation removes the test App's access
to every repository it covers. Whether ``GET /installation/repositories``
lists all of them is exactly what #1077 has not verified. So that listing
can never be the only proof that the installation is disposable. The probe
suspends only when two sources agree:

- **The owner's record** (:class:`ApprovedInstallation`, a JSON file the
  owner writes after looking at the installation's settings page). It names
  the App id and slug, the installation id, the account, and every selected
  repository, each an allowlisted disposable one.
- **GitHub's own view**, read in full:
  - the installation is the recorded one, on the owner's account, with
    "selected" repositories, ``metadata: read`` only, and not suspended;
  - every page of ``GET /installation/repositories``, followed through
    ``Link: rel="next"``, is consistent (one ``total_count``, no
    duplicate, as many repositories as ``total_count``, no page unread)
    and lists exactly the recorded repositories;
  - for each recorded repository, the JWT-only
    ``GET /repos/{repo}/installation`` names the recorded installation.

Any refusal, unreadable page or disagreement stops the probe **before**
``PUT /app/installations/{id}/suspended``.

**Defense in depth.** The test App must hold ``metadata: read`` and nothing
else, both as registered (``GET /app``) and as installed. Even an
installation wider than recorded then gives the App no access worth
protecting, and suspending it removes only that App's own read access.

**Failure.** From the ``PUT`` on, an exception is recorded as
``report.failure`` (stage, error, what is known about the suspension), and
the probe's verdicts become ``INCONCLUSIVE``. It never escapes past the
restoration. A ``PUT`` that raised may still have reached GitHub, so it is
restored and checked like a confirmed one.

**Restoration.** A suspension counts only on a ``204``. The ``finally``
block always unsuspends, then checks three things: a ``204``, an
installation whose ``suspended_at`` is empty again, and a fresh token. If
any fails, the report carries an ``incident`` with exact recovery steps,
and the command exits non-zero. A restoration is never claimed unless it
was checked.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from scripts.probes.ar7c4b_github_probe import (
    ALLOWED_OWNER,
    Capture,
    Refused,
    Report,
    named_target,
    now,
    record,
)
from scripts.probes.ar7c4b_installation import (
    ALLOWED_APP,
    NO_CONTENT,
    OK,
    REPORT_SCOPE,
    Call,
    _app,
    _mint,
)

MAX_PAGES: Final = 10
PER_PAGE: Final = 100
_NEXT: Final = re.compile(r'rel="next"')
_FIELDS: Final = frozenset(
    {"app_id", "app_slug", "installation_id", "account", "repositories", "reviewed_at"}
)


@dataclass(frozen=True)
class ApprovedInstallation:
    """The owner's reviewed record of the disposable test installation."""

    app_id: int
    app_slug: str
    installation_id: int
    account: str
    repositories: tuple[str, ...]
    reviewed_at: str


def load_approval(path: Path) -> ApprovedInstallation:
    """The record in ``path``; anything not exactly the expected shape is refused."""
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as error:
        raise Refused(f"approval record unreadable: {error}") from error
    if not isinstance(data, dict) or set(data) != _FIELDS:
        raise Refused(f"approval record must hold exactly {sorted(_FIELDS)}")
    repositories = data["repositories"]
    if not isinstance(repositories, list) or not repositories:
        raise Refused("approval record names no repository")
    if len(set(repositories)) != len(repositories):
        raise Refused("approval record names a repository twice")
    for name in repositories:
        named_target(str(name))
    approval = ApprovedInstallation(
        app_id=data["app_id"],
        app_slug=data["app_slug"],
        installation_id=data["installation_id"],
        account=data["account"],
        repositories=tuple(sorted(repositories)),
        reviewed_at=data["reviewed_at"],
    )
    numbers = (approval.app_id, approval.installation_id)
    if not all(isinstance(n, int) and not isinstance(n, bool) and n > 0 for n in numbers):
        raise Refused("approval record ids must be positive integers")
    if not isinstance(approval.app_slug, str) or not ALLOWED_APP.fullmatch(approval.app_slug):
        raise Refused("approval record names an App that is not an allowlisted test App")
    if approval.account != ALLOWED_OWNER:
        raise Refused("approval record names another account")
    return approval


def _installation(call: Call, report: Report, approval: ApprovedInstallation) -> None:
    """GitHub's view of the installation equals the record, metadata-only and not suspended."""
    path = f"/app/installations/{approval.installation_id}"
    capture, body = call("GET", path, "jwt", None)
    record(report, "guard: GET /app/installations/{id} (JWT)", "allowed", capture)
    body = body if capture.status == OK and isinstance(body, dict) else {}
    found = (
        body.get("id"),
        body.get("app_id"),
        body.get("app_slug"),
        (body.get("account") or {}).get("login"),
        body.get("repository_selection"),
        body.get("permissions"),
        body.get("suspended_at"),
    )
    wanted = (
        approval.installation_id,
        approval.app_id,
        approval.app_slug,
        approval.account,
        "selected",
        REPORT_SCOPE,
        None,
    )
    if found != wanted:
        raise Refused(f"installation is {found!r}, not the approved {wanted!r}")


def _page(call: Call, report: Report, token: str, number: int) -> tuple[Capture, dict[str, Any]]:
    query = f"per_page={PER_PAGE}&page={number}"
    capture, body = call("GET", f"/installation/repositories?{query}", token, None)
    record(report, f"guard: GET /installation/repositories page {number}", "allowed", capture)
    if capture.status != OK or not isinstance(body, dict):
        raise Refused(f"repository page {number} unreadable ({capture.status})")
    if not isinstance(body.get("total_count"), int) or not isinstance(
        body.get("repositories"), list
    ):
        raise Refused(f"repository page {number} has no total_count or repositories")
    return capture, body


def _all_repositories(call: Call, report: Report, token: str) -> list[str]:
    """Every page of the installation's repositories, consistent, or a refusal."""
    names: list[str] = []
    totals: set[int] = set()
    for number in range(1, MAX_PAGES + 1):
        capture, body = _page(call, report, token, number)
        totals.add(body["total_count"])
        for repository in body["repositories"]:
            name = repository.get("full_name") if isinstance(repository, dict) else None
            if not isinstance(name, str):
                raise Refused(f"repository page {number} holds an entry without a full_name")
            names.append(name)
        if not _NEXT.search(capture.headers.get("link") or ""):
            break
    else:
        raise Refused(f"more than {MAX_PAGES} repository pages")
    if len(totals) != 1:
        raise Refused(f"total_count changed between pages: {sorted(totals)}")
    if len(names) != totals.pop() or len(set(names)) != len(names):
        raise Refused(f"listed {len(names)} repositories, inconsistent with total_count")
    return sorted(names)


def _corroborated(call: Call, report: Report, approval: ApprovedInstallation) -> None:
    """Each approved repository's installation, read with the JWT, is the approved one."""
    for name in approval.repositories:
        capture, body = call("GET", f"/repos/{name}/installation", "jwt", None)
        record(report, f"guard: GET /repos/{name}/installation (JWT)", "allowed", capture)
        got = body.get("id") if capture.status == OK and isinstance(body, dict) else None
        if got != approval.installation_id:
            raise Refused(f"{name} is not covered by installation {approval.installation_id}")


def proven_disposable_installation(
    call: Call, report: Report, approval: ApprovedInstallation, token: str
) -> None:
    """Every check that must pass before the suspension. Refuses on the first failure."""
    _installation(call, report, approval)
    listed = _all_repositories(call, report, token)
    if not listed:
        raise Refused("the installation lists no repository")
    if listed != list(approval.repositories):
        raise Refused(f"the installation lists {listed}, not the approved {approval.repositories}")
    for name in listed:
        named_target(name)
    _corroborated(call, report, approval)


def run_suspension(call: Call, approval: ApprovedInstallation) -> Report:
    installation = approval.installation_id
    report = Report("suspension", f"installation {installation}", now())
    app = _app(call, report)
    if (app.get("id"), app.get("slug"), app.get("permissions")) != (
        approval.app_id,
        approval.app_slug,
        REPORT_SCOPE,
    ):
        raise Refused("GET /app is not the approved metadata-only test App")
    before = _mint(call, report, installation, "baseline: mint")
    if before is None:
        raise Refused("no healthy baseline: the installation cannot mint")
    proven_disposable_installation(call, report, approval, before)
    state, minted, completed = _suspend_and_observe(call, report, installation, before)
    _judge(report, state, minted, completed)
    return report


SuspensionState = str  # "not_requested" | "unknown" | "refused" | "confirmed"


def _suspend_and_observe(
    call: Call, report: Report, installation: int, before: str
) -> tuple[SuspensionState, bool, bool]:
    """Suspend, observe, and always restore; a failure is recorded, never lost.

    From the moment the ``PUT`` is attempted, the request may have reached
    GitHub, even when the transport raised. So restoration always runs, and
    an exception becomes ``report.failure`` instead of escaping and taking
    the restoration incident with it.
    """
    path = f"/app/installations/{installation}/suspended"
    state: SuspensionState = "not_requested"
    minted = completed = False
    stage = "suspend"
    try:
        state = "unknown"
        capture, _ = call("PUT", path, "jwt", None)
        record(report, "suspend the installation (JWT)", "allowed", capture)
        state = "confirmed" if capture.status == NO_CONTENT else "refused"
        if state == "confirmed":
            stage = "suspended: mint"
            minted = _mint(call, report, installation, "suspended: mint") is not None
            stage = "suspended: installation read"
            detail, _ = call("GET", f"/app/installations/{installation}", "jwt", None)
            record(report, "suspended: GET /app/installations/{id} (JWT)", "allowed", detail)
            stage = "suspended: earlier token read"
            read, _ = call("GET", f"/installation/repositories?per_page={PER_PAGE}", before, None)
            record(report, "suspended: read with the token minted before", "allowed", read)
        completed = True
    except Exception as error:
        report.failure = {
            "stage": stage,
            "error": f"{type(error).__name__}: {error}",
            "suspension_state": state,
        }
    finally:
        _restore(call, report, installation, state)
    return state, minted, completed


def _restore(call: Call, report: Report, installation: int, state: str = "confirmed") -> None:
    """Unsuspend, then check it; anything short of that is an incident, never a success.

    ``state`` says what is known about the suspension. ``unknown`` (the ``PUT``
    raised) is treated as possibly suspended: the same three checks decide.
    """
    path = f"/app/installations/{installation}/suspended"
    problems = []
    try:
        undone, _ = call("DELETE", path, "jwt", None)
        record(report, "restore: unsuspend the installation (JWT)", "allowed", undone)
        if undone.status != NO_CONTENT:
            problems.append(f"DELETE {path} answered {undone.status}")
        detail, body = call("GET", f"/app/installations/{installation}", "jwt", None)
        record(report, "restore: GET /app/installations/{id} (JWT)", "allowed", detail)
        if detail.status != OK or not isinstance(body, dict) or body.get("suspended_at"):
            problems.append("the installation still shows suspended_at, or could not be read")
        if _mint(call, report, installation, "restored: mint") is None:
            problems.append("the installation cannot mint after unsuspending")
    except Exception as error:
        problems.append(f"restoration raised {type(error).__name__}: {error}")
    report.restored = not problems
    if problems:
        report.incident = {
            "what": "the test installation may still be suspended",
            "suspension_state": state,
            "problems": problems,
            "recover": [
                f"DELETE {path} with the test App's JWT (expect 204)",
                "or: GitHub → Settings → Applications → Installed GitHub Apps → the test App "
                "→ Unsuspend",
                f"then check GET /app/installations/{installation} shows suspended_at: null",
            ],
        }
        report.cleanup = list(report.incident["recover"])


def _judge(report: Report, state: str, minted: bool, completed: bool) -> None:
    steps = {s.name: s for s in report.steps}
    if state != "confirmed" or not completed:
        if report.failure is not None:
            why = f"interrupted at {report.failure['stage']}: {report.failure['error']}"
        else:
            put = steps["suspend the installation (JWT)"].capture
            why = f"not suspended: PUT /suspended answered {put.status if put else '?'}"
        for name in (
            "a_suspended_installation_cannot_mint_a_token",
            "a_token_minted_before_suspension_stops_working",
            "the_app_jwt_still_reads_a_suspended_installation_and_sees_suspended_at",
        ):
            report.judge(name, "INCONCLUSIVE", why)
    else:
        read = steps["suspended: read with the token minted before"].capture
        detail = steps["suspended: GET /app/installations/{id} (JWT)"].capture
        report.judge(
            "a_suspended_installation_cannot_mint_a_token",
            "LIVE CONTRADICTED" if minted else "LIVE VERIFIED",
            f"mint while suspended: {steps['suspended: mint'].capture.status}",  # type: ignore[union-attr]
        )
        report.judge(
            "a_token_minted_before_suspension_stops_working",
            "LIVE VERIFIED" if read and read.status >= 400 else "LIVE CONTRADICTED",  # noqa: PLR2004
            f"read with the earlier token: {read.status if read else '?'}",
        )
        shows = (
            isinstance(detail.body, dict) and detail.body.get("suspended_at") if detail else None
        )
        report.judge(
            "the_app_jwt_still_reads_a_suspended_installation_and_sees_suspended_at",
            "LIVE VERIFIED" if detail and detail.status == OK and shows else "INCONCLUSIVE",
            f"status {detail.status if detail else '?'}, suspended_at shown: {bool(shows)}",
        )
    report.judge(
        "the_installation_was_restored",
        "LIVE VERIFIED" if report.restored else "LIVE CONTRADICTED",
        "unsuspend answered 204, suspended_at cleared, and a token minted"
        if report.restored
        else "INCIDENT: see the report's incident field",
    )
