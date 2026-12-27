"""AR7c-4A: the path-A runner's identity, from the authorities that can establish it (#1071).

:func:`runner_identity` judges the ``runner_identity`` requirement of a signed
protection verdict. Its contract and the authority for each field are in
:mod:`~lovspor.forarbeider.github_runner_identity_models`. In short, the
requirement passes only when all of these hold:

- **C**, the owner's approval of the runner installation, is the
  engine-pinned ``trust/runner-installation``, names the pinned runner, and
  has not expired;
- **B**, the runner's report, is signed in
  :data:`~lovspor.forarbeider.policy_trust.RUNNER_IDENTITY_NAMESPACE` by a key
  whose trust-root principal binds it to the pinned runner App and that holds
  no other namespace (never also a bot key, #1129). The report holds
  exactly the reads of
  :func:`~lovspor.forarbeider.github_runner_identity_models.runner_reads`, each
  with the token type GitHub requires, and it was read after C was approved
  and within :data:`~lovspor.forarbeider.github_protection_models.OBSERVATION_FRESH_SECONDS`
  of the judgement;
- every field B shows equals C and the pin.

The outcome when one of them does not hold:

- **fail:** B shows anything wider, other or suspended (a runner is believed
  when it reports trouble), or C names another runner than the pin;
- **unknown:** anything is missing, unsigned, stale, malformed, or read
  through an endpoint its credential cannot use.

On path B the publishing principal is not a GitHub App, and no GitHub
authority identifies it, so the requirement stays ``unknown``.

The observer's evidence never supplies a runner field. The observer reads
with its own installation token, which cannot read the runner's
installation.
"""

import json
import re
from collections.abc import Callable
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any, Final, NamedTuple

from pydantic import ValidationError

from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.github_protection_models import (
    OBSERVATION_FRESH_SECONDS,
    ApiResponse,
    ProtectionExpectation,
    Requirement,
    RequirementName,
)
from lovspor.forarbeider.github_runner_identity_models import (
    REPORT_SCOPE,
    USER_TOKEN_PREFIX,
    RunnerIdentityReport,
    RunnerInstallationApproval,
    TokenType,
    app_installation_path,
    app_path,
    installation_repositories_path,
    repository_installation_path,
    runner_reads,
)
from lovspor.forarbeider.policy_trust import (
    RUNNER_IDENTITY_NAMESPACE,
    TRUST_DIRECTORY,
    SignatureCheck,
    SignedBytes,
    TrustRoot,
    check_signature,
)
from lovspor.forarbeider.publication_execution_models import AppIdentity
from lovspor.forarbeider.version_models import canonical_text

NAME: Final[RequirementName] = "runner_identity"
OK: Final = 200
APPROVAL_FILE: Final = "runner-installation"
MAX_APPROVAL_BYTES: Final = 64 * 1024
#: The pinned digest of ``trust/runner-installation``; ``None`` while none is approved.
ENGINE_RUNNER_APPROVAL_SHA256: str | None = None
_DIRECTORY: Final = TRUST_DIRECTORY
#: Domain separation for :func:`runner_challenge`; never a digest of anything else.
CHALLENGE_DOMAIN: Final = "lovspor-forarbeider-runner-challenge/1"
#: The reviewed binding of a runner-identity key to one runner App.
RUNNER_PRINCIPAL: Final = re.compile(r"^runner-app-([1-9][0-9]{0,18})(?:\.[a-z0-9-]{1,32})?$")


class SignedRunnerReport(NamedTuple):
    """A runner report's exact bytes and the runner's detached signature over them."""

    data: bytes
    signature: bytes


class RunnerRead(NamedTuple):
    """The runner's signed report and the engine's own approval, or why one is absent.

    ``challenge`` is what the report's ``nonce`` must be: the engine's
    :func:`runner_challenge` for one publication attempt (AR7c-5). ``None``
    binds the report to no attempt, and then only the freshness window limits
    a replay; the publication path always sets it.
    """

    signed: SignedRunnerReport | None
    approval: RunnerInstallationApproval | None
    refused: str = ""
    challenge: str | None = None


Read = Callable[[str, TokenType], tuple[int, Any]]


class ReportTarget(NamedTuple):
    """Whose installation a report is about: the runner App and the publication repository."""

    runner: AppIdentity
    repository: str
    repository_id: int


def capture_report(
    target: ReportTarget,
    reading: tuple[Read, dict[str, Any]],
    clock: Callable[[], datetime],
    nonce: str,
) -> RunnerIdentityReport:
    """The runner's own reads: each path of :func:`runner_reads`, with its token type.

    ``reading`` is a GET by path and token type, and the grant of the
    installation token the runner minted with
    :data:`~lovspor.forarbeider.github_runner_identity_models.REPORT_SCOPE`.
    """
    read, grant = reading
    started = clock()
    responses, tokens = [], {}
    for path, token in runner_reads(target.runner, target.repository):
        status, body = read(path, token)
        responses.append(ApiResponse(path=path, status=status, fetched_at=clock(), body=body))
        tokens[path] = token
    return RunnerIdentityReport(
        repository=target.repository,
        repository_id=target.repository_id,
        runner=target.runner,
        nonce=nonce,
        started_at=started,
        ended_at=max(r.fetched_at for r in responses),
        grant={key: value for key, value in grant.items() if key != "token"},
        responses=tuple(responses),
        tokens=tokens,
    )


def report_bytes(report: RunnerIdentityReport) -> bytes:
    """The canonical bytes the runner signs."""
    return canonical_text(report).encode()


def runner_challenge(attempt_id: str, transaction_id: str) -> str:
    """The nonce a runner report must carry to count for one publication attempt (AR7c-5).

    The engine derives it from the attempt and the transaction it authorizes,
    so a genuine, fresh report made for one attempt never counts for another.
    The runner learns both ids from the attempt it is executing.
    """
    framed = json.dumps([CHALLENGE_DOMAIN, attempt_id, transaction_id], separators=(",", ":"))
    return sha256(framed.encode()).hexdigest()


def _refused(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.RELEASE_NOT_ELIGIBLE, detail)


def load_runner_approval() -> RunnerInstallationApproval:
    """The owner's approval shipped with the engine. It takes nothing: no caller supplies one.

    Raises:
        ForarbeiderRefusedError: ``runner_approval_absent``,
            ``runner_approval_not_engine_pinned`` or ``runner_approval_malformed``.
    """
    path = Path(_DIRECTORY) / APPROVAL_FILE
    if ENGINE_RUNNER_APPROVAL_SHA256 is None or not path.is_file():
        raise _refused("runner_approval_absent")
    data = path.read_bytes()[: MAX_APPROVAL_BYTES + 1]
    if len(data) > MAX_APPROVAL_BYTES or sha256(data).hexdigest() != ENGINE_RUNNER_APPROVAL_SHA256:
        raise _refused("runner_approval_not_engine_pinned")
    try:
        approval = RunnerInstallationApproval.model_validate_json(data)
    except ValidationError as error:
        raise _refused(f"runner_approval_malformed: {error.errors()[0]['msg']}") from error
    if canonical_text(approval).encode() != data:
        raise _refused("runner_approval_malformed: not canonical")
    return approval


def _not(status: str, *reasons: str) -> Requirement:
    return Requirement(name=NAME, status=status, reasons=reasons)  # type: ignore[arg-type]


def bound_runner(principal: str) -> int | None:
    """The runner App a trust-root principal binds its key to; ``None`` for no App."""
    match = RUNNER_PRINCIPAL.fullmatch(principal)
    return int(match.group(1)) if match else None


def runner_identity(
    expectation: ProtectionExpectation, root: TrustRoot, read: RunnerRead | None, now: datetime
) -> Requirement:
    """The ``runner_identity`` requirement, from B and C against the pin; never from A alone."""
    pin = expectation.runner
    if pin is None:
        return _not(
            "unknown",
            "path B: the publishing principal is not a GitHub App; no GitHub authority names it",
        )
    if read is None:
        return _not("unknown", "no runner identity read by the engine")
    if read.approval is None:
        return _not("unknown", f"no owner approval of the runner installation: {read.refused}")
    return _approved(expectation, root, read, now)


def _approved(
    expectation: ProtectionExpectation, root: TrustRoot, read: RunnerRead, now: datetime
) -> Requirement:
    approval, pin = read.approval, expectation.runner
    assert approval is not None and pin is not None  # noqa: S101 - checked by the caller
    wanted = (expectation.repository, expectation.repository_id, pin)
    if (approval.repository, approval.repository_id, approval.runner) != wanted:
        return _not("fail", "the owner approval names another runner or repository than the pin")
    return approved_report(root, read, now)


def approved_report(root: TrustRoot, read: RunnerRead, now: datetime) -> Requirement:
    """B judged against C alone, for the runner and repository C names.

    The engine calls it once C matches its pin. The runner calls the same
    judgement on the report it has just signed, before it hands it over
    (AR7c-7, :mod:`~lovspor.forarbeider.github_runner_report`); it never
    replaces the engine's.
    """
    approval = read.approval
    if approval is None:
        return _not("unknown", f"no owner approval of the runner installation: {read.refused}")
    if not approval.approved_at <= now < approval.valid_until:
        return _not("unknown", f"the owner approval is not current (until {approval.valid_until})")
    if read.signed is None:
        return _not("unknown", "no runner report")
    report = _signed(root, read.signed, approval.runner)
    if isinstance(report, Requirement):
        return report
    if read.challenge is not None and report.nonce != read.challenge:
        return _not("unknown", "the runner report does not answer this attempt's challenge")
    return _reported(report, approval, now)


def _signed(
    root: TrustRoot, signed: SignedRunnerReport, pin: AppIdentity
) -> RunnerIdentityReport | Requirement:
    try:
        report = RunnerIdentityReport.model_validate_json(signed.data)
    except ValidationError as error:
        return _not("unknown", f"runner report malformed: {error.errors()[0]['msg']}")
    if report_bytes(report) != signed.data:
        return _not("unknown", "runner report not canonical")
    check = check_signature(
        root, SignedBytes(signed.data, signed.signature), RUNNER_IDENTITY_NAMESPACE, report.ended_at
    )
    refused = _signer_refusal(check, pin)
    if refused is not None:
        return refused
    if report.runner != pin:
        return _not("fail", "the runner report names another runner than the pin")
    return report


def _signer_refusal(check: SignatureCheck, pin: AppIdentity) -> Requirement | None:
    """Why the signature is not the runner's own key's: unverified, unbound, or shared (#1129)."""
    if not check.verified or check.entry is None:
        return _not("unknown", f"runner report signature: {check.reason}")
    if bound_runner(check.entry.principal) != pin.app_id:
        return _not("unknown", "runner report signed by a key not bound to the runner App")
    if check.entry.namespaces != {RUNNER_IDENTITY_NAMESPACE}:
        return _not("unknown", "runner report signed by a key that holds other namespaces")
    return None


def _reported(
    report: RunnerIdentityReport, approval: RunnerInstallationApproval, now: datetime
) -> Requirement:
    refused = _unusable(report, approval, now)
    if refused is not None:
        return refused
    bodies = {r.path: r.body for r in report.responses if r.status == OK}
    unread = sorted(p for p in report.tokens if not isinstance(bodies.get(p), dict))
    if unread:
        return _not("unknown", f"the runner could not read {unread}")
    found = _found_identity(bodies, approval) | _found_scope(bodies, report.grant, approval)
    wanted = _wanted(approval)
    differ = [key for key in wanted if found[key] != wanted[key]]
    reasons = [f"{key} is {found[key]!r}, not {wanted[key]!r}" for key in differ]
    return _not("fail", *reasons) if reasons else Requirement(name=NAME, status="pass")


def _unusable(
    report: RunnerIdentityReport, approval: RunnerInstallationApproval, now: datetime
) -> Requirement | None:
    """Why the report cannot be compared at all: stale, elsewhere, or not the planned reads."""
    limit = timedelta(seconds=OBSERVATION_FRESH_SECONDS)
    if (
        not approval.approved_at
        <= report.started_at
        <= report.ended_at
        <= now
        <= (report.ended_at + limit)
    ):
        return _not("unknown", "the runner report is not fresh, or predates the owner approval")
    if (report.repository, report.repository_id) != (approval.repository, approval.repository_id):
        return _not("fail", "the runner report is about another repository")
    planned = dict(runner_reads(approval.runner, approval.repository))
    misread = sorted(p for p in report.tokens if p.startswith(USER_TOKEN_PREFIX))
    if misread:
        return _not("unknown", f"user-access-token endpoints are never runner evidence: {misread}")
    if report.tokens != planned:
        return _not("unknown", f"the report's reads are {report.tokens!r}, not exactly {planned!r}")
    return None


def _found_identity(
    bodies: dict[str, Any], approval: RunnerInstallationApproval
) -> dict[str, object]:
    """Which App and which installation the runner's JWT reads showed."""
    app = bodies[app_path()]
    installation = bodies[app_installation_path(approval.runner.installation_id)]
    on_repository = bodies[repository_installation_path(approval.repository)]
    return {
        "app": (app.get("id"), app.get("slug"), app.get("permissions")),
        "installation": tuple(installation.get(k) for k in ("id", "app_id", "app_slug")),
        "repository_installation": (on_repository.get("id"), on_repository.get("app_id")),
        "installation_suspended_at": installation.get("suspended_at"),
    }


def _found_scope(
    bodies: dict[str, Any], grant: dict[str, object], approval: RunnerInstallationApproval
) -> dict[str, object]:
    """What the installation may do, and where: permissions, account and repositories."""
    installation = bodies[app_installation_path(approval.runner.installation_id)]
    repositories = bodies[installation_repositories_path()]
    account = installation.get("account")
    listed = [r.get("id") for r in repositories.get("repositories") or [] if isinstance(r, dict)]
    return {
        "installation_permissions": installation.get("permissions"),
        "installation_selection": installation.get("repository_selection"),
        "installation_account": account.get("type") if isinstance(account, dict) else None,
        "repositories": (repositories.get("total_count"), listed),
        "report_grant": grant.get("permissions"),
    }


def _wanted(approval: RunnerInstallationApproval) -> dict[str, object]:
    """What the pinned runner and the owner's approval say every field must be."""
    runner = approval.runner
    return {
        "app": (runner.app_id, runner.slug, approval.permissions),
        "installation": (runner.installation_id, runner.app_id, runner.slug),
        "repository_installation": (runner.installation_id, runner.app_id),
        "installation_suspended_at": None,
        "installation_permissions": approval.permissions,
        "installation_selection": approval.repository_selection,
        "installation_account": approval.account_type,
        "repositories": (len(approval.repository_ids), list(approval.repository_ids)),
        "report_grant": REPORT_SCOPE,
    }
