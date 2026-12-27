"""AR7b-2: a publication's quarantine source, bound to the engine-selected witness log (#1037).

AR5 verifies whatever quarantine chain the caller offers (#1037): a second
chain under another ledger id, a copy on another witness store, or a witness
and chain rolled back together each verify as completely as the real one. A
signature proves who made a record, not that it is the publication's. This
module is the separate, fail-closed gate that decides which chain is.

**Authority.** Only :func:`~lovspor.forarbeider.witness_log_registry.require_selected`
names it: the engine's reviewed registry maps the repository and the purpose
:data:`~lovspor.forarbeider.publication_source_models.SOURCE_PURPOSE` to one
owner-approved log, whose AR7a checkpoint is the one its independent authority
pins. Nothing the request names (a witness, a directory, a chain, a pin) is
authority. The selected log must be judged under the request's own trust root.

**Ledger identity (AR7b-3, #1056).** Which chain the selected log speaks for
is the owner's: its v2 bootstrap, signed by the owner, names one
``quarantine_ledger_id`` (:func:`owner_ledger`). A v1 log names none and is
``source_log_bootstrap_not_v2``; a chain under any other id is
``quarantine_ledger_not_the_bootstraps``, before any root is compared. The
witness-signed opening entry no longer chooses it: the entries are recomputed
under the bootstrap's ledger id.

**Inclusion.** The log's entry 0 opens it for that chain (repository and ledger
id); entry ``k`` is the digest of the chain's ``k``-th stored succession record
(:func:`~lovspor.forarbeider.publication_source_models.source_entries`). The
chain is the selected source only when the pinned checkpoint's root is the
root over exactly those entries and its sequence counts exactly them. So:

- a chain on another store with other records, or a log opened for another
  ledger, is ``quarantine_source_not_the_logs``;
- a chain or witness rolled back behind the log is ``quarantine_source_behind_log``;
- a record the log does not hold yet is ``quarantine_source_unlogged``: the
  writer logs it (:func:`log_source`) before anything publishes from it;
- another owner-approved log, a stale or diverged checkpoint, a missing
  registry mapping or a caller's trust root is ``log_selection_<status>``.

The AR5 reading (:func:`~lovspor.forarbeider.publication_quarantine.witnessed_quarantine`)
still proves the chain's content: every transition replayed, every clearance
verified now. AR7b-2 adds which chain, never what it says.

**Binding.** :func:`bind_source` returns a
:class:`~lovspor.forarbeider.publication_source_models.PublicationSourceBinding`
naming the log, the registry, the checkpoint, the exact chain head and the
transaction, policy and plan. Authorization seals it in its evidence; the final
check before the send binds again and requires the identical binding. Any
change in between (a new record, an advanced checkpoint, another log) refuses
the stale authorization; nothing is carried across a checkpoint change.

**Recovery.** :func:`source_authority` judges a published commit's sealed
binding against the selected log's current history: ``verified`` only when the
bound checkpoint is in that history and logs exactly the bound head;
``conflicting`` when the history contradicts it; ``unknown`` when the binding,
the log or its selection cannot be read. A runner's claim never makes it
``verified``.

**Lock ordering.** :func:`log_source` takes the chain's lock, then the
checkpoint store's (a leaf). The send holds the chain's lock, and from the
final check to the end of the send also the selected log's store lock
(:func:`log_held`): no engine writer logs a record or advances the pin in
between.

**What the send can and cannot promise.** Authorization promises that the
sealed binding is the selected log's *current* checkpoint, not merely one
that is still in its history. The final check proves it at one instant, and
the store lock keeps every engine writer from moving the pin until the remote
has answered. A witness key holder that writes the store or moves the
authority's ref itself can still move it in that window: the authority is
another repository than the publication's remote, and neither adapter has a
send that the remote accepts only while the authority pins one commit. That
missing conditional send is the atomicity this gate does not have. Such a
move is detected after the send (:func:`unproven_at_send`): the publication
stands, as it was made, and the stop latch is set.
"""

import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING, Literal, NamedTuple

from pydantic import ValidationError

from lovspor.forarbeider import (
    publication_anchors,
    publication_attempts,
    publication_ledger,
    witness_checkpoint,
)
from lovspor.forarbeider.control_plane_anchor import AnchorAuthority
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.publication_execution_models import AuthorizationEvidence
from lovspor.forarbeider.publication_ledger import BudgetLedger
from lovspor.forarbeider.publication_path_b import Signer
from lovspor.forarbeider.publication_prepare import PreparationOutcome, PreparationRequest
from lovspor.forarbeider.publication_quarantine import (
    WitnessedPlan,
    WitnessedSource,
    plan_witnessed,
    prepare_witnessed,
    witnessed_quarantine,
)
from lovspor.forarbeider.publication_quarantine import Witnessing as QuarantineWitnessing
from lovspor.forarbeider.publication_source_models import (
    SOURCE_PURPOSE,
    PublicationSourceBinding,
    SourceEntry,
    entry_sha256,
    root_over,
    source_entries,
)
from lovspor.forarbeider.quarantine_succession import (
    QuarantineStore,
    VerifiedQuarantine,
    policies_of,
    read_quarantine,
)
from lovspor.forarbeider.quarantine_succession_models import succession_bytes
from lovspor.forarbeider.release_quarantine_run import QuarantineRequest
from lovspor.forarbeider.version_release_models import PolicyReference, digest_of
from lovspor.forarbeider.witness_checkpoint import Witnessing
from lovspor.forarbeider.witness_checkpoint_models import (
    BOOTSTRAP_V2_VERSION,
    Checkpoint,
    LogBootstrapV2,
    checkpoint_digest,
)
from lovspor.forarbeider.witness_log_registry import SelectedCheckpoint, require_selected, select

if TYPE_CHECKING:
    from lovspor.forarbeider.publication_execute import ExecutionRequest

SourceAuthority = Literal["verified", "unknown", "conflicting"]
#: Where the send keeps the evidence it was authorized by, by digest, for recovery.
EVIDENCE_FOLDER = "source-evidence"


class SourceClaim(NamedTuple):
    """What the publication's evidence says of its source, to be bound to the selected log."""

    repository: str
    trust_root_sha256: str
    #: Every quarantine-set digest the evidence names (the sealed assessment's, the plan's).
    bound: tuple[str | None, ...]
    transaction_id: str | None = None
    plan_id: str | None = None
    policy: PolicyReference | None = None


class LoggedSource(NamedTuple):
    status: Literal["logged", "already_logged"]
    checkpoint: Checkpoint


def _refused(detail: str) -> ForarbeiderRefusedError:
    reason = RefusalReason.RELEASE_NOT_ELIGIBLE
    return ForarbeiderRefusedError(reason, f"quarantine_source:{detail}")


def _chain(store: QuarantineStore) -> BudgetLedger:
    return BudgetLedger(store.root, store.ledger_id)


def _selected(source_log: Witnessing, repository: str) -> SelectedCheckpoint:
    try:
        selected = require_selected(source_log)
    except ForarbeiderRefusedError as error:
        raise _refused(error.detail) from error
    if selected.purpose != SOURCE_PURPOSE:
        raise _refused("source_log_purpose_not_quarantine")
    if selected.repository != repository:
        raise _refused("source_log_not_the_repositorys")
    return selected


def owner_ledger(identity: tuple[str, str | None], ledger_id: str) -> str:
    """The ledger the selected log's owner-signed bootstrap names, when ``ledger_id`` is it.

    ``identity`` is the bootstrap's version and its ``quarantine_ledger_id``.
    Only a v2 bootstrap names a ledger (#1056): a v1 log, whose ledger only a
    witness-signed opening entry fixes, never satisfies this gate, and a chain
    under any other id is refused however consistent its own signatures, its
    checkpoint and its root are.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible: quarantine_source:<why>``.
    """
    version, approved = identity
    if version != BOOTSTRAP_V2_VERSION:
        raise _refused("source_log_bootstrap_not_v2")
    if approved is None or ledger_id != approved:
        raise _refused("quarantine_ledger_not_the_bootstraps")
    return approved


def _inclusion(selected: SelectedCheckpoint, entries: tuple[str, ...]) -> None:
    """The pinned checkpoint logs exactly ``entries``, from genesis: nothing more, nothing else."""
    pinned, history = selected.checkpoint, selected.history
    if pinned.sequence == len(entries) and pinned.root_sha256 == root_over(
        selected.log_id, entries
    ):
        return
    if pinned.sequence < len(entries):
        logged = root_over(selected.log_id, entries[: pinned.sequence]) == pinned.root_sha256
        raise _refused("quarantine_source_unlogged" if logged else "quarantine_source_not_the_logs")
    earlier = history[len(entries)].root_sha256 == root_over(selected.log_id, entries)
    raise _refused("quarantine_source_behind_log" if earlier else "quarantine_source_not_the_logs")


class _Logged(NamedTuple):
    selected: SelectedCheckpoint
    records: tuple[bytes, ...]


def _logged_chain(
    source_log: Witnessing | None,
    source: WitnessedSource,
    held: tuple[str, str],
    verified: VerifiedQuarantine,
) -> _Logged:
    """The selected log, and the chain's records, proved to be exactly what it logs."""
    repository, trust_root_sha256 = held
    if source_log is None:
        raise _refused("source_log_missing")
    selected = _selected(source_log, repository)
    if source_log.log.root.sha256 != trust_root_sha256:
        raise _refused("source_trust_root_not_the_requests")
    identity = (selected.bootstrap_version, selected.quarantine_ledger_id)
    ledger_id = owner_ledger(identity, source.store.ledger_id)
    try:
        records = publication_ledger.entries(_chain(source.store))
    except ForarbeiderRefusedError as error:
        raise _refused(error.detail) from error
    head = verified.head
    moved = head is not None and records[-1:] != (succession_bytes(head),)
    if len(records) != verified.sequence or moved:
        raise _refused("quarantine_source_moved")
    _inclusion(selected, source_entries(repository, ledger_id, records))
    return _Logged(selected, records)


def _held(
    held: tuple[WitnessedSource | None, AnchorAuthority | None],
) -> tuple[WitnessedSource, AnchorAuthority]:
    source, authority = held
    if source is None:
        raise _refused("quarantine_source_missing")
    if authority is None:
        raise _refused("anchor_authority_missing")
    return source, authority


def bind_source(
    source_log: Witnessing | None,
    held: tuple[WitnessedSource | None, AnchorAuthority | None],
    claim: SourceClaim,
    at: datetime,
) -> PublicationSourceBinding:
    """The publication's source, proved to be the selected log's, at its pinned checkpoint.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible: quarantine_source:<why>``.
    """
    if source_log is None:
        raise _refused("source_log_missing")
    source, authority = _held(held)
    try:
        witnessed = witnessed_quarantine(source, claim.repository, authority, at)
    except ForarbeiderRefusedError as error:
        raise _refused(error.detail) from error
    verified = witnessed.verified
    selected, records = _logged_chain(
        source_log, source, (claim.repository, claim.trust_root_sha256), verified
    )
    found = digest_of(witnessed.found)
    if not claim.bound or any(item != found for item in claim.bound):
        raise _refused("quarantine_not_the_bound_source")
    return _binding(claim, selected, (source.store.ledger_id, verified, records), found)


def _binding(
    claim: SourceClaim,
    selected: SelectedCheckpoint,
    chain: tuple[str, VerifiedQuarantine, tuple[bytes, ...]],
    found: str,
) -> PublicationSourceBinding:
    ledger_id, verified, records = chain
    return PublicationSourceBinding(
        repository=claim.repository,
        log_id=selected.log_id,
        registry_sha256=selected.registry_sha256,
        trust_root_sha256=claim.trust_root_sha256,
        checkpoint_sequence=selected.checkpoint.sequence,
        checkpoint_root_sha256=selected.checkpoint.root_sha256,
        checkpoint_sha256=checkpoint_digest(selected.checkpoint),
        quarantine_ledger_id=ledger_id,
        quarantine_sequence=verified.sequence,
        quarantine_head_sha256=sha256(records[-1]).hexdigest() if records else None,
        quarantine_ledger_sha256=verified.ledger_sha256,
        quarantine_set_sha256=found,
        transaction_id=claim.transaction_id,
        plan_id=claim.plan_id,
        policy=claim.policy,
    )


def source_reasons(
    source_log: Witnessing | None,
    held: tuple[WitnessedSource | None, AnchorAuthority | None],
    claim: SourceClaim,
    at: datetime,
) -> tuple[PublicationSourceBinding | None, tuple[str, ...]]:
    """The binding, or why the source is not the selected log's; never both."""
    try:
        return bind_source(source_log, held, claim, at), ()
    except ForarbeiderRefusedError as error:
        return None, (error.detail.removeprefix("quarantine_source:"),)


def require_same(
    held: tuple[Witnessing | None, WitnessedSource | None, AnchorAuthority | None],
    evidence: AuthorizationEvidence,
    scope: tuple[str, str],
    at: datetime,
) -> None:
    """The final check: bound again now, the source is exactly the one ``evidence`` sealed.

    ``held`` is the offered source log, chain and anchor authority; ``scope`` the
    request's repository and trust root digest.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible:
            authorization_stale:quarantine_source:<why>`` (no binding sealed, the
            source no longer binds, or it binds to another log, checkpoint or head).
    """
    sealed = evidence.quarantine_source
    if sealed is None:
        raise _stale("no_binding_sealed")
    repository, trust_root_sha256 = scope
    claim = SourceClaim(
        repository,
        trust_root_sha256,
        (evidence.quarantine_sha256,),
        evidence.transaction_id,
        evidence.plan_id,
        evidence.policy,
    )
    source_log, source, authority = held
    binding, reasons = source_reasons(source_log, (source, authority), claim, at)
    if binding is None:
        raise _stale(",".join(reasons))
    if binding != sealed:
        raise _stale("binding_changed")


def same_source(
    request: "ExecutionRequest", evidence: AuthorizationEvidence, now: datetime
) -> None:
    """:func:`require_same` for one execution: its source, bound again now, is the sealed one."""
    authority = publication_anchors.attempts_authority_of(request)
    held = (request.source_log, request.quarantine, authority)
    scope = (request.inputs.settings.repository, request.root.sha256)
    require_same(held, evidence, scope, now)


def _stale(detail: str) -> ForarbeiderRefusedError:
    reason = RefusalReason.RELEASE_NOT_ELIGIBLE
    return ForarbeiderRefusedError(reason, f"authorization_stale:quarantine_source:{detail}")


@contextmanager
def log_held(source_log: Witnessing | None) -> Iterator[None]:
    """Hold the selected log's checkpoint store lock: no engine writer advances the log.

    :func:`~lovspor.forarbeider.witness_checkpoint.advance`,
    :func:`~lovspor.forarbeider.witness_checkpoint.bootstrap` and
    :func:`log_source` all take it, so from the final check to the end of the
    send the pin they could move stays the bound one. A key holder that writes
    the store or moves the authority's ref itself takes no lock; nothing here
    can stop it, and :func:`unproven_at_send` detects it after the send.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible: store_unavailable``.
    """
    with nullcontext() if source_log is None else source_log.store.locked():
        yield


def unproven_at_send(final_check: Callable[[], None]) -> tuple[str, ...]:
    """After the send: why ``final_check`` (:func:`require_same`, bound again) now refuses.

    Empty when it still holds. Otherwise the source changed, or became
    unreadable, while the send ran: the remote result stands, and the caller
    sets the stop latch with these reasons.
    """
    try:
        final_check()
    except ForarbeiderRefusedError as error:
        why = error.detail.removeprefix("authorization_stale:quarantine_source:")
        return (f"quarantine_source_unproven_at_send:{why}",)
    return ()


# --- planning and preparation -------------------------------------------------------------------


def plan_selected(
    request: QuarantineRequest,
    source: WitnessedSource,
    held: tuple[str, AnchorAuthority],
    source_log: Witnessing | None,
) -> WitnessedPlan:
    """AR5's :func:`~lovspor.forarbeider.publication_quarantine.plan_witnessed`, from the selected
    source only: the chain is the one the selected log includes, under the authority's root.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible: quarantine_source:<why>`` and
            everything ``plan_witnessed`` raises.
    """
    repository, authority = held
    try:
        verified = read_quarantine(
            source.store, repository, authority, policies_of(*source.policies)
        )
    except ForarbeiderRefusedError as error:
        raise _refused(error.detail) from error
    _logged_chain(source_log, source, (repository, authority.root.sha256), verified)
    return plan_witnessed(request, source, repository, authority)


def prepare_selected(
    request: PreparationRequest,
    witnessing: QuarantineWitnessing,
    source_log: Witnessing | None,
    paths: tuple[Path, Path],
) -> PreparationOutcome:
    """AR4a's preparation at the publishing boundary, from the selected source only.

    ``paths`` are the source repository and the work folder, as for
    :func:`~lovspor.forarbeider.publication_quarantine.prepare_witnessed`.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible: quarantine_source:<why>`` and
            everything ``prepare_witnessed`` raises.
    """
    plan = request.plan.plan
    planned = plan.basis.quarantine_sha256 if plan else None
    claim = SourceClaim(
        repository=witnessing.repository,
        trust_root_sha256=witnessing.authority.root.sha256,
        bound=(request.quarantine.quarantine_sha256, planned),
        plan_id=plan.plan_id if plan else None,
        policy=plan.basis.policy if plan else None,
    )
    bind_source(source_log, (witnessing.source, witnessing.authority), claim, witnessing.at)
    return prepare_witnessed(request, witnessing, *paths)


# --- the writer ----------------------------------------------------------------------------------


def log_source(
    source_log: Witnessing,
    signer: Signer,
    source: WitnessedSource,
    held: tuple[str, AnchorAuthority],
) -> LoggedSource:
    """Log the chain's opening and every record the selected log lacks, in order.

    Only a chain the AR5 reader verifies is logged, and only onto a log whose
    pinned history is a prefix of the chain's entries; a crash between the
    store write and the pin is completed by the next call (AR7a ``advance``).

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible: quarantine_source:<why>``;
            ``corpus_locked: ledger`` while a send or another writer holds the chain.
    """
    repository, authority = held
    store = source.store
    ledger_id = _writable(source_log, repository, store.ledger_id)
    with publication_ledger.ledger_lock(_chain(store)):
        try:
            read_quarantine(store, repository, authority, policies_of(*source.policies))
            records = publication_ledger.entries(_chain(store))
        except ForarbeiderRefusedError as error:
            raise _refused(error.detail) from error
        entries = source_entries(repository, ledger_id, records)
        return _logged(source_log, signer, entries)


def _writable(source_log: Witnessing, repository: str, ledger_id: str) -> str:
    """The selected log's owner-approved ledger, before the writer touches anything."""
    verdict = select(source_log)
    bootstrap = verdict.bootstrap
    if not verdict.authoritative or bootstrap is None:
        raise _refused(f"log_selection_{verdict.status}")
    if bootstrap.purpose != SOURCE_PURPOSE:
        raise _refused("source_log_purpose_not_quarantine")
    if bootstrap.repository != repository:
        raise _refused("source_log_not_the_repositorys")
    approved = bootstrap.quarantine_ledger_id if isinstance(bootstrap, LogBootstrapV2) else None
    return owner_ledger((bootstrap.bootstrap_version, approved), ledger_id)


def _logged(source_log: Witnessing, signer: Signer, entries: tuple[str, ...]) -> LoggedSource:
    status: Literal["logged", "already_logged"] = "already_logged"
    while True:
        verdict = witness_checkpoint.current(source_log)
        reached = verdict.head if verdict.status == "pending_advance" else verdict.pinned
        if verdict.status not in ("verified", "pending_advance") or reached is None:
            raise _refused(f"checkpoint_{verdict.status}")
        if reached.sequence > len(entries) or reached.root_sha256 != root_over(
            reached.log_id, entries[: reached.sequence]
        ):
            raise _refused("source_log_not_the_chains")
        if verdict.status == "verified" and reached.sequence == len(entries):
            return LoggedSource(status, reached)
        witness_checkpoint.advance(
            source_log, signer, _next_entry(verdict.status, reached, entries)
        )
        status = "logged"


def _next_entry(status: str, reached: Checkpoint, entries: tuple[str, ...]) -> str:
    """The entry to log next: the chain's next one, or the pending checkpoint's to complete it."""
    if status == "verified":
        return entries[reached.sequence]
    if reached.entry_sha256 is None:
        raise _refused("checkpoint_pending_genesis")
    return reached.entry_sha256


# --- recovery ------------------------------------------------------------------------------------


def seal_evidence(workspace: Path, digest: str, evidence: bytes) -> None:
    """Keep the exact authorization evidence a send rests on, once, under its digest.

    Raises:
        ForarbeiderRefusedError: ``corpus_tree_mismatch: attempts`` for an existing
            name or an unsafe folder; nothing is replaced.
    """
    folder = workspace / EVIDENCE_FOLDER
    if not os.path.lexists(folder):
        folder.mkdir(mode=0o700)
    publication_attempts.create_once(folder, f"{digest}.json", evidence)


def sealed_binding(workspace: Path, digest: str | None) -> PublicationSourceBinding | None:
    """The binding of the evidence whose digest is ``digest``; ``None`` when it cannot be shown.

    A file that is missing, a link, not that digest's bytes or no evidence is no
    binding: what the runner keeps is never taken on its word.
    """
    if digest is None:
        return None
    path = workspace / EVIDENCE_FOLDER / f"{digest}.json"
    try:
        if path.is_symlink() or not path.is_file():
            return None
        raw = path.read_bytes()
    except OSError:
        return None
    if sha256(raw).hexdigest() != digest:
        return None
    try:
        return AuthorizationEvidence.model_validate_json(raw).quarantine_source
    except ValidationError:
        return None


def source_authority(
    source_log: Witnessing | None, binding: PublicationSourceBinding | None
) -> tuple[SourceAuthority, tuple[str, ...]]:
    """Whether the selected log's current history still proves a published commit's binding."""
    if binding is None:
        return "unknown", ("source_binding_unavailable",)
    if source_log is None:
        return "unknown", ("source_log_missing",)
    try:
        selected = _selected(source_log, binding.repository)
    except ForarbeiderRefusedError as error:
        return "unknown", (error.detail.removeprefix("quarantine_source:"),)
    if selected.log_id != binding.log_id:
        return "unknown", ("source_log_not_selected_now",)
    owners = _owners_standing(selected, binding)
    return owners if owners is not None else _logged_at(selected.history, binding)


def _owners_standing(
    selected: SelectedCheckpoint, binding: PublicationSourceBinding
) -> tuple[SourceAuthority, tuple[str, ...]] | None:
    """Whether the selected log's v2 bootstrap names the bound ledger; ``None`` when it does.

    A v1 log names no ledger: what it once logged is ``unknown`` under this gate,
    never ``verified``.
    """
    if selected.bootstrap_version != BOOTSTRAP_V2_VERSION:
        return "unknown", ("source_log_bootstrap_not_v2",)
    if binding.quarantine_ledger_id != selected.quarantine_ledger_id:
        return "conflicting", ("source_ledger_not_the_bootstraps",)
    return None


def _logged_at(
    history: tuple[Checkpoint, ...], binding: PublicationSourceBinding
) -> tuple[SourceAuthority, tuple[str, ...]]:
    """Whether ``history`` holds the bound checkpoint, and that checkpoint logs the bound head."""
    if binding.checkpoint_sequence >= len(history):
        return "conflicting", ("source_checkpoint_beyond_the_pin",)
    logged = history[binding.checkpoint_sequence]
    if (
        checkpoint_digest(logged) != binding.checkpoint_sha256
        or logged.root_sha256 != binding.checkpoint_root_sha256
    ):
        return "conflicting", ("source_checkpoint_not_in_history",)
    head = SourceEntry(
        repository=binding.repository,
        quarantine_ledger_id=binding.quarantine_ledger_id,
        index=binding.quarantine_sequence,
        record_sha256=binding.quarantine_head_sha256,
    )
    if logged.entry_sha256 != entry_sha256(head):
        return "conflicting", ("source_head_not_logged",)
    return "verified", ()
