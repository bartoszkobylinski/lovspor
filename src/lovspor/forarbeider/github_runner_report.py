"""AR7c-7: the path-A runner makes its own signed installation report (#1071, #738).

AR7c-4A defined the report
(:class:`~lovspor.forarbeider.github_runner_identity_models.RunnerIdentityReport`)
and how the engine judges it; AR7c-5 bound it to one attempt by its
challenge; AR7c-6 rechecks it immediately before the mutation. Nothing made
one: :func:`~lovspor.forarbeider.github_runner_identity.capture_report` was
reached only by tests, with a recorded-shape read. :func:`produce_report` is
that missing producer, and only that.

**What the runner gives it:** the attempt and transaction ids of the attempt
it executes (the runner learns them from that attempt, for example
:func:`~lovspor.forarbeider.publication_execute.next_attempt_id`), and its two
credentials (:class:`RunnerCredentials`):

- the runner App's PEM private key, for its JWT and its installation token;
- its runner-identity signing key, behind a :class:`Signer`.

**What it decides itself, from the engine's own files:**

- which App, installation and repository: the owner's approval
  ``trust/runner-installation``, pinned by
  :data:`~lovspor.forarbeider.github_runner_identity.ENGINE_RUNNER_APPROVAL_SHA256`;
- which reads, with which token type: exactly
  :func:`~lovspor.forarbeider.github_runner_identity_models.runner_reads`;
  :class:`RunnerClient` requests no other path;
- the token's scope: :data:`~lovspor.forarbeider.github_runner_identity_models.REPORT_SCOPE`,
  with no repository list, and any other grant is refused;
- the nonce: :func:`~lovspor.forarbeider.github_runner_identity.runner_challenge`
  of the two ids;
- the namespace: :data:`~lovspor.forarbeider.policy_trust.RUNNER_IDENTITY_NAMESPACE`.

The reads go through AR7c-3's transport (:class:`~lovspor.forarbeider.github_transport.AppClient`):
verified TLS to ``api.github.com``, no redirect, no unread next page, a fresh
``Date``, a JSON body.

**Before it hands the report over,** the runner judges what it signed with the
engine's own judgement (:func:`~lovspor.forarbeider.github_runner_identity.approved_report`,
over the engine-pinned trust root). A report the engine would not accept is
refused here: a foreign, unbound or revoked key, another App or
installation, wider permissions or scope, a suspension, an unread or stale
read. That is a fail-closed courtesy, not a verdict. The engine judges the
report again, from scratch, at authorization and before the send.

**What it never does:** accept a verdict, an endpoint, a permission, an App,
an installation or a namespace from its caller; hold or return a token;
create, install or rotate a credential. Without the owner's approval or the
engine-pinned trust root it refuses before any request.
"""

import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Final, NamedTuple, Protocol

from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.github_reader_config import engine_directory
from lovspor.forarbeider.github_runner_identity import (
    ReportTarget,
    RunnerRead,
    SignedRunnerReport,
    approved_report,
    capture_report,
    load_runner_approval,
    report_bytes,
    runner_challenge,
)
from lovspor.forarbeider.github_runner_identity_models import (
    REPORT_SCOPE,
    RunnerInstallationApproval,
    TokenType,
    runner_reads,
)
from lovspor.forarbeider.github_transport import (
    CREATED,
    AppClient,
    TransportRefused,
    read_private_key,
)
from lovspor.forarbeider.policy_trust import (
    RUNNER_IDENTITY_NAMESPACE,
    TrustRoot,
    load_trust_root,
)

_ID: Final = re.compile(r"^[0-9a-f]{64}$")


def _utc_now() -> datetime:
    return datetime.now(UTC)


#: The runner's clock; trusted wiring only.
_CLOCK: Callable[[], datetime] = _utc_now


class Signer(Protocol):
    """The runner-identity signing key; the producer chooses the namespace."""

    def sign(self, payload: bytes, namespace: str) -> bytes: ...


class RunnerCredentials(NamedTuple):
    """What only the runner holds: its App's private key and its report-signing key."""

    app_key: bytes
    signer: Signer


def _refused(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.RELEASE_NOT_ELIGIBLE, detail)


def load_runner_credentials(key_file: str, signer: Signer) -> RunnerCredentials:
    """The runner's credentials from its own host: the App key file, and its signer.

    The key file must be a regular file only its owner can read (AR7c-3's
    rule for the reader's key). Where it lives is the runner's own
    configuration, never a publication input.

    Raises:
        ForarbeiderRefusedError: ``runner_report_credentials: ...``.
    """
    try:
        return RunnerCredentials(read_private_key(key_file, "runner"), signer)
    except TransportRefused as error:
        raise _refused(f"runner_report_credentials: {error}") from error


class RunnerClient(AppClient):
    """The runner App's report reads: its JWT, a metadata-read token, and the planned GETs only."""

    _AGENT = "lovspor-forarbeider-runner-report"

    def __init__(self, target: ReportTarget, clock: Callable[[], datetime], key: bytes) -> None:
        super().__init__(target.runner.app_id, clock, key)
        self._planned = dict(runner_reads(target.runner, target.repository))
        self._installation = target.runner.installation_id

    def mint(self) -> dict[str, Any]:
        """A token for :data:`REPORT_SCOPE` on all the installation's repositories, tokenless."""
        path = f"/app/installations/{self._installation}/access_tokens"
        status, grant = self._request(
            "POST", path, f"Bearer {self._jwt()}", {"permissions": REPORT_SCOPE}
        )
        if status != CREATED or not isinstance(grant, dict):
            raise TransportRefused(f"installation {self._installation}: no token ({status})")
        found = (grant.get("permissions"), isinstance(grant.get("token"), str))
        if found != (REPORT_SCOPE, True):
            raise TransportRefused(f"the token grant is {found[0]!r}, not {REPORT_SCOPE!r}")
        self._token = str(grant["token"])
        return {key: value for key, value in grant.items() if key != "token"}

    def read(self, path: str, token: TokenType) -> tuple[int, Any]:
        """One planned read, with the one token type GitHub accepts for it."""
        if self._planned.get(path) != token:
            raise TransportRefused(f"not a runner report read: {path!r} with {token}")
        if token == "jwt":  # noqa: S105 - a token type, not a secret
            return self._request("GET", path, f"Bearer {self._jwt()}")
        if self._token is None:
            raise TransportRefused("no token minted")
        return self._request("GET", path, f"Bearer {self._token}")


def produce_report(
    attempt_id: str, transaction_id: str, credentials: RunnerCredentials
) -> SignedRunnerReport:
    """The runner's signed report of its own installation, answering this attempt's challenge.

    Raises:
        ForarbeiderRefusedError: ``runner_report_attempt_invalid``,
            ``runner_report_credentials``, the approval and trust-root refusals,
            ``runner_report_unread: ...`` (the transport refused a read) or
            ``runner_report_refused: ...`` (the engine's judgement would not
            accept it). Nothing is returned then.
    """
    if not (_ID.fullmatch(attempt_id) and _ID.fullmatch(transaction_id)):
        raise _refused("runner_report_attempt_invalid")
    if b"PRIVATE KEY-----" not in credentials.app_key:
        raise _refused("runner_report_credentials: no runner App private key")
    approval = load_runner_approval()
    root = load_trust_root(engine_directory())
    if root.origin != "engine_pinned":
        raise _refused("runner_report_refused: trust root not engine-pinned")
    challenge = runner_challenge(attempt_id, transaction_id)
    signed = _signed(_read(approval, credentials.app_key, challenge), credentials.signer)
    _accepted(root, RunnerRead(signed, approval, challenge=challenge))
    return signed


def _read(approval: RunnerInstallationApproval, key: bytes, challenge: str) -> Any:
    target = ReportTarget(approval.runner, approval.repository, approval.repository_id)
    client = RunnerClient(target, _CLOCK, key)
    try:
        return capture_report(target, (client.read, client.mint()), _CLOCK, challenge)
    except TransportRefused as error:
        raise _refused(f"runner_report_unread: {error}") from error


def _signed(report: Any, signer: Signer) -> SignedRunnerReport:
    data = report_bytes(report)
    return SignedRunnerReport(data, signer.sign(data, RUNNER_IDENTITY_NAMESPACE))


def _accepted(root: TrustRoot, read: RunnerRead) -> None:
    """The engine's own judgement of the signed report, now; anything but ``pass`` refuses."""
    found = approved_report(root, read, _CLOCK())
    if found.status != "pass":
        raise _refused(f"runner_report_refused: {found.status}: {'; '.join(found.reasons)}")
