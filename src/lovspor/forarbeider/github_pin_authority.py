"""M9-2: an AR7a pin authority on a ref of the owner's private GitHub pin repository (#738).

:class:`GitHubPinAuthority` keeps the
:class:`~lovspor.forarbeider.pin_authority.PinAuthority` contract for a
``github_ref`` locator (M9 design §2, §4):

- **reads** (the reader App, Contents: read and Administration: read on the pin
  repository): the tip and the whole first-parent lineage through
  :class:`~lovspor.forarbeider.github_pin_git.PinGit`;
- **bootstrap** (the witness App): a root commit through the Git Data API, then
  GraphQL ``createRef``, which GitHub refuses when the ref exists (create-once);
- **advance** (the witness App): GraphQL ``createCommitOnBranch`` with
  ``expectedHeadOid`` = the verified pin commit, built by path A's
  :func:`~lovspor.forarbeider.publication_path_a.commit_on_branch` and judged
  by its :func:`~lovspor.forarbeider.publication_path_a.judged`. GitHub refuses
  it unless the branch head is exactly that commit: the **exact CAS**. A
  ``PATCH /git/refs`` with ``force=false`` checks only ancestry and is never
  sent; nothing here can delete or force-move a ref;
- **monotonic**: :func:`~lovspor.forarbeider.pin_protection.judge` over the
  reader's view of the rulesets now and every observation pinned in the pin
  repository's own ``github-protection`` log, from its owner-signed
  declaration on (bootstrap, first observation, renewals).

The caller supplies :class:`PinAccess` (transport, the protection log, the
observer's evidence) through ``Witnessing.github``; the repository and the ref
always come from the owner-signed bootstrap's locator. Access for another
repository leaves the log ``authority_unsupported``.

Only stub transports and synthetic keys reach this code in this repository:
live enforcement is checked by the owner's probes (runbook R6b, M9-6).
"""

from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any, Final, NamedTuple

from lovspor.forarbeider.github_observation import SignedEvidence
from lovspor.forarbeider.github_pin_git import Get, PinGit, Post
from lovspor.forarbeider.pin_authority import (
    AuthorityFactory,
    MoveOutcome,
    NotMonotonic,
    PinAuthority,
    PinAuthorityUnavailableError,
    PinCommit,
    Unresolved,
)
from lovspor.forarbeider.pin_protection import (
    EvidenceContext,
    Observed,
    ProtectionState,
    ReaderView,
    evidence_of,
    judge,
    protection_of,
)
from lovspor.forarbeider.publication_execution_models import AppIdentity
from lovspor.forarbeider.publication_path_a import commit_on_branch, judged
from lovspor.forarbeider.witness_checkpoint import TrustedLog, approved_bootstrap, pinned_chain
from lovspor.forarbeider.witness_checkpoint_models import (
    PROTECTION_PURPOSE,
    Checkpoint,
    GitHubRefLocator,
    LogBootstrapV3,
    PinProtectionDeclaration,
)

CREATE_REF: Final = (
    "mutation($input: CreateRefInput!) { createRef(input: $input) { ref { name target { oid } } } }"
)
GRAPHQL: Final = "/graphql"
_OK: Final = 200


class PinAccess(NamedTuple):
    """What a caller lends the GitHub authority; never where the pin is."""

    repository: str
    repository_id: int
    #: The reader App's GETs on the pin repository.
    reads: Get
    #: The witness App's POSTs (Git Data API, GraphQL); ``None`` for a reader.
    writes: Post | None
    #: The pin repository's ``github-protection`` log, owner-signed with its declaration.
    protection: TrustedLog
    #: The observer's signed evidence by its digest (the protection log's entries).
    evidence: Callable[[str], SignedEvidence | None]
    observer: AppIdentity
    clock: Callable[[], datetime]


def authorities(access: PinAccess) -> AuthorityFactory:
    """The factory ``Witnessing.github`` takes: the authority of a locator ``access`` reaches."""

    def build(locator: GitHubRefLocator) -> PinAuthority | Unresolved:
        if locator.repository != access.repository:
            return "authority_unsupported"
        return GitHubPinAuthority(locator, access)

    return build


def _refusal(reason: str) -> NotMonotonic:
    return NotMonotonic("authority_not_monotonic", reason)


class GitHubPinAuthority:
    """One ``refs/heads/witness/<log>`` ref of the pin repository."""

    __slots__ = ("_access", "_git", "_locator")

    def __init__(self, locator: GitHubRefLocator, access: PinAccess) -> None:
        self._locator, self._access = locator, access
        self._git = PinGit(access.repository, access.reads, access.writes)

    @property
    def location(self) -> Path | None:
        return None

    def tip(self) -> str | None:
        return self._git.tip(self._locator.ref)

    def lineage(self, tip: str) -> tuple[PinCommit, ...]:
        return self._git.lineage(tip)

    # --- the monotonic proof ---------------------------------------------------------------------

    def monotonic(self) -> bool | NotMonotonic:
        now = self._access.clock()
        declared = _declaration(self._access, now)
        if isinstance(declared, str):
            return _refusal(declared)
        declaration, own_locator = declared
        observed = self._observed(declaration, own_locator, now)
        if isinstance(observed, str):
            return _refusal(observed)
        view = self._view()
        own = own_locator == self._locator
        return judge(ProtectionState(declaration, observed), view, now, own)

    def _view(self) -> ReaderView:
        base = f"/repos/{self._access.repository}"
        branch = self._locator.ref.removeprefix("refs/heads/")
        return ReaderView(
            self._list(f"{base}/rulesets"), self._list(f"{base}/rules/branches/{branch}")
        )

    def _list(self, path: str) -> Any:
        status, body = self._access.reads(path)
        if status != _OK or not isinstance(body, list):
            raise PinAuthorityUnavailableError(f"github pin: {path}: status {status}")
        return body

    def _observed(
        self, declaration: PinProtectionDeclaration, locator: GitHubRefLocator, now: datetime
    ) -> tuple[Observed, ...] | str:
        return _observations(self._access, (declaration, locator), now)

    # --- moving the pin (the witness App) --------------------------------------------------------

    def advance(
        self, expected: str | None, files: Mapping[str, bytes], at: datetime
    ) -> MoveOutcome:
        if self._access.writes is None:
            return "unknown"
        try:
            if expected is None:
                return self._create(files, at)
            return self._move(expected, files, at)
        except PinAuthorityUnavailableError:
            return "unknown"

    def _message(self, at: datetime) -> tuple[str, str]:
        return f"witness {self._locator.ref}", f"at {at.isoformat()}\n"

    def _post(self, payload: dict[str, Any]) -> Any:
        writes = self._access.writes
        if writes is None:
            raise PinAuthorityUnavailableError("github pin: no writer")
        status, answer = writes(GRAPHQL, payload)
        return answer if status == _OK else None

    def _move(self, expected: str, files: Mapping[str, bytes], at: datetime) -> MoveOutcome:
        branch = (self._access.repository, self._locator.ref.removeprefix("refs/heads/"))
        payload = commit_on_branch(branch, expected, self._message(at), (dict(files), ()))
        answer = self._post(payload)
        sent = judged(answer, self.tip())
        moved: dict[str, MoveOutcome] = {"published": "advanced", "refused": "moved"}
        return moved.get(sent.status, "unknown")

    def _create(self, files: Mapping[str, bytes], at: datetime) -> MoveOutcome:
        if self.tip() is not None:
            return "moved"
        headline, body = self._message(at)
        commit = self._git.root(files, f"{headline}\n\n{body}")
        node = self._git.node_id(self._access.repository_id)
        given = {"repositoryId": node, "name": self._locator.ref, "oid": commit}
        answer = self._post({"query": CREATE_REF, "variables": {"input": given}})
        return _created(answer, commit, self.tip())


def _created(answer: Any, commit: str, read: str | None) -> MoveOutcome:
    """``advanced`` only when GitHub created the ref at ``commit`` and it reads so."""
    if read is not None and read != commit:
        return "moved"
    data = answer.get("data") if isinstance(answer, dict) else None
    created = data.get("createRef") if isinstance(data, dict) else None
    ref = created.get("ref") if isinstance(created, dict) else None
    target = ref.get("target") if isinstance(ref, dict) else None
    oid = target.get("oid") if isinstance(target, dict) else None
    clean = isinstance(answer, dict) and not answer.get("errors")
    return "advanced" if clean and oid == commit == read else "unknown"


def pinned_protection(
    access: PinAccess, now: datetime
) -> tuple[PinProtectionDeclaration, tuple[Observed, ...]] | str:
    """The owner's declaration and every observation pinned since, or why there are none.

    The observer reads it before announcing a new observation (M9-2): the
    first must equal the declaration, every later one must renew the last.

    Raises:
        PinAuthorityUnavailableError: the pin repository cannot be read.
    """
    declared = _declaration(access, now)
    if isinstance(declared, str):
        return declared
    observed = _observations(access, declared, now)
    return observed if isinstance(observed, str) else (declared[0], observed)


def _observations(
    access: PinAccess, declared: tuple[PinProtectionDeclaration, GitHubRefLocator], now: datetime
) -> tuple[Observed, ...] | str:
    git = PinGit(access.repository, access.reads)
    tip = git.tip(declared[1].ref)
    if tip is None:
        return ()
    chain = pinned_chain(access.protection, now, git.lineage(tip), tip)
    if isinstance(chain, str):
        return f"protection_log_{chain}"
    context = EvidenceContext(access.protection.root, access.observer, declared[0])
    found: list[Observed] = []
    for pinned in chain[1:]:
        observed = _observation(context, access, pinned)
        if isinstance(observed, str):
            return f"{observed}_at_sequence_{pinned.sequence}"
        found.append(observed)
    return tuple(found)


def _declaration(
    access: PinAccess, now: datetime
) -> tuple[PinProtectionDeclaration, GitHubRefLocator] | str:
    """The owner's declaration and the protection log's ref, when the log is this repository's."""
    found = approved_bootstrap(access.protection, now)
    if isinstance(found, str):
        return f"protection_bootstrap_{found}"
    authority = found.authority
    if not isinstance(found, LogBootstrapV3) or found.expected_protection is None:
        return "protection_bootstrap_declares_no_protection"
    if found.purpose != PROTECTION_PURPOSE or not isinstance(authority, GitHubRefLocator):
        return "protection_bootstrap_not_a_github_protection_log"
    declaration = found.expected_protection
    if (authority.repository, declaration.repository_id) != (
        access.repository,
        access.repository_id,
    ):
        return "protection_bootstrap_of_another_repository"
    return declaration, authority


def _observation(context: EvidenceContext, access: PinAccess, pinned: Checkpoint) -> Observed | str:
    entry = pinned.entry_sha256
    signed = None if entry is None else access.evidence(entry)
    if signed is None:
        return "protection_evidence_missing"
    evidence = evidence_of(context, signed, (pinned.sequence, entry))
    if isinstance(evidence, str):
        return evidence
    protection = protection_of(evidence)
    return protection if isinstance(protection, str) else Observed(evidence, protection)
