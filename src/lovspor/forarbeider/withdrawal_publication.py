"""FC9 withdrawal v2, slice 2: prepare one withdrawal for publication, path A only (#738; §9.3).

:func:`prepare_withdrawal_publication` takes the slice 1 withdrawal request,
the owner's detached signature on the instruction and the owner's
:class:`~lovspor.forarbeider.withdrawal_remediation.RemediationAuthorization`,
plus a local source repository and a private work directory. In order, the
first failure refusing (``withdrawal_refused: <detail>``):

1. **Route.** Path A only (``withdrawal_path_b_not_a_remediation_route``); the
   detached signature offered is the one the instruction is verified with.
2. **Clone.** The release preparation's clone and its reuse rules
   (:mod:`lovspor.forarbeider.publication_prepare`), keyed
   ``withdrawal-<instruction sha[:16]>-A``, locked with the same ``flock``.
3. **Pending journal.** One not ``prepared`` refuses (``checkout_pending_change``):
   recovery settles it first. A ``prepared`` journal of another transaction
   refuses the same way; one of exactly this transaction is ``unchanged``.
4. **Proposal.** The slice 1 :func:`~lovspor.forarbeider.withdrawal_proposal.prepare_withdrawal`
   over the clone's base tree (:func:`~lovspor.forarbeider.publication_stage.base_files`),
   then :func:`~lovspor.forarbeider.withdrawal_remediation.verified_remediation`.
   A withdrawal already in the register is ``already_withdrawn``.
5. **Transaction** (:func:`withdrawal_transaction_of`), built only from the
   proposal and the two owner digests, so the same inputs give the same id.
6. **Bounds.** Its counts stay within the authorization's ``max_files`` and
   ``max_bytes`` (``remediation_limits_exceeded``).
7. **Write.** The AR4a journal (:mod:`lovspor.forarbeider.publication_stage`):
   new bytes and the previous bytes of every changed or removed file are
   staged, then written, then read back. A failed write or read-back rolls
   back, a removed file restored.
8. **Private record.** The owner's detached instruction signature is kept,
   create-only, at ``.git/lovspor-withdrawal-instructions/<instruction sha>.sig``,
   and read back as the bytes whose digest the transaction binds.

A crash leaves a journal that
:func:`~lovspor.forarbeider.publication_prepare.recover_preparation`
reconstructs or rolls back. Nothing here authorizes, commits, pushes or
publishes, and nothing here touches the ledger, the latch or a STOP.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from hashlib import sha256
from pathlib import Path
from typing import Final, Literal, NamedTuple

from lovspor.forarbeider import publication_stage
from lovspor.forarbeider.corpus_leaves import directory, read_leaf, write_leaf
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.publication_clone import (
    changed_paths,
    main_of,
    make_clone,
    work_directory,
)
from lovspor.forarbeider.publication_models import (
    PreparationJournal,
    WithdrawalFile,
    WithdrawalTransaction,
    WithdrawalTransactionContent,
    remediation_counts_of,
    role_of,
)
from lovspor.forarbeider.publication_prepare import _require_reusable
from lovspor.forarbeider.publication_proposal import stage_payloads
from lovspor.forarbeider.release_lock import release_lock
from lovspor.forarbeider.version_release_models import digest_of
from lovspor.forarbeider.withdrawal_proposal import (
    WithdrawalProposal,
    WithdrawalRequest,
    prepare_withdrawal,
)
from lovspor.forarbeider.withdrawal_remediation import (
    RemediationAuthorization,
    verified_remediation,
)

INSTRUCTION_SIGNATURES: Final = ".git/lovspor-withdrawal-instructions"
_DIRECTORY: Final = Path(INSTRUCTION_SIGNATURES).name


class WithdrawalPublicationRequest(NamedTuple):
    """A withdrawal to prepare for publication; nothing in it is trusted until verified.

    ``withdrawal.base`` is ignored: the base tree is read from the clone.
    """

    withdrawal: WithdrawalRequest
    instruction_signature: bytes
    remediation: SignedRecord


class WithdrawalPreparation(NamedTuple):
    """Prepared (or unchanged) with its transaction, or already withdrawn with none."""

    status: Literal["prepared", "already_withdrawn", "unchanged"]
    transaction: WithdrawalTransaction | None
    clone: Path


def _refused(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.WITHDRAWAL_REFUSED, detail)


def instruction_sha256_of(request: WithdrawalPublicationRequest) -> str:
    return sha256(request.withdrawal.instruction.record).hexdigest()


def withdrawal_clone_path(work: Path, request: WithdrawalPublicationRequest) -> Path:
    """Where the clone for ``request`` lives below ``work``: one per instruction, path A."""
    return work / f"withdrawal-{instruction_sha256_of(request)[:16]}-A"


# --- the transaction ---------------------------------------------------------------------------


def withdrawal_transaction_of(
    proposal: WithdrawalProposal, instruction_signature_sha256: str, remediation_sha256: str
) -> WithdrawalTransaction:
    """The transaction of a prepared proposal: its manifest's files plus the manifest itself.

    The path and base are the manifest's own ``publication``, so they are bound twice over.
    """
    manifest = proposal.manifest
    if proposal.status != "prepared" or manifest is None:
        raise _refused("nothing_to_prepare")
    own, digest = _manifest_file(proposal)
    files = tuple(sorted([*manifest.files, own], key=lambda item: item.path))
    content = WithdrawalTransactionContent(
        publication=manifest.publication,
        document_id=manifest.instruction.document_id,
        instruction_sha256=proposal.instruction_sha256,
        instruction_signature_sha256=instruction_signature_sha256,
        remediation_sha256=remediation_sha256,
        withdrawal_manifest_path=own.path,
        withdrawal_manifest_sha256=digest,
        files=files,
        counts=remediation_counts_of(files),
    )
    return WithdrawalTransaction(transaction_id=digest_of(content), content=content)


def _manifest_file(proposal: WithdrawalProposal) -> tuple[WithdrawalFile, str]:
    """The proposal's own ``withdrawals/<sha256>.json`` as a new file, and its digest."""
    path, data = next(
        (path, data)
        for path, data in proposal.payloads.items()
        if role_of(path) == "withdrawal_manifest"
    )
    digest = sha256(data).hexdigest()
    own = WithdrawalFile(
        path=path,
        role="withdrawal_manifest",
        sha256=digest,
        size_bytes=len(data),
        previous_sha256=None,
    )
    return own, digest


def _require_within(transaction: WithdrawalTransaction, bound: RemediationAuthorization) -> None:
    counts = transaction.content.counts
    if counts.files > bound.max_files or counts.bytes > bound.max_bytes:
        raise _refused("remediation_limits_exceeded")


# --- 1-3. route, clone, pending journal -----------------------------------------------------


def _require_route(request: WithdrawalPublicationRequest) -> None:
    if request.withdrawal.path != "A":
        raise _refused("withdrawal_path_b_not_a_remediation_route")
    if request.instruction_signature != request.withdrawal.instruction.signature:
        raise _refused("instruction_signature_mismatch")


def _clone(request: WithdrawalPublicationRequest, source: Path, work: Path) -> Path:
    base_commit = request.withdrawal.base_commit
    if main_of(source) != base_commit:
        raise _refused("base_commit_mismatch")
    clone = withdrawal_clone_path(work_directory(work, source), request)
    if clone.exists():
        _require_reusable(clone, base_commit)
    else:
        make_clone(source, clone, base_commit)
    return clone


def prepare_withdrawal_publication(
    request: WithdrawalPublicationRequest, source: Path, work: Path
) -> WithdrawalPreparation:
    """Write the exact withdrawal into an isolated clone through the AR4a journal; never publish.

    Raises:
        ForarbeiderRefusedError: ``withdrawal_refused: <detail>``, the first that
            holds; ``checkout_pending_change`` for a journal recovery must settle
            first; ``corpus_locked`` while another preparation holds the clone.
    """
    _require_route(request)
    clone = _clone(request, source, work)
    with release_lock(clone):
        return _locked(request, clone)


def _locked(request: WithdrawalPublicationRequest, clone: Path) -> WithdrawalPreparation:
    journal = publication_stage.pending_journal(clone)
    if journal is not None and journal.state != "prepared":
        raise ForarbeiderRefusedError(RefusalReason.CHECKOUT_PENDING_CHANGE, "journal")
    if journal is None:
        publication_stage.clear_orphan_staging(clone)
    base = _base(clone, journal)
    proposal = prepare_withdrawal(request.withdrawal._replace(base=base))
    if proposal.status == "already_withdrawn":
        return WithdrawalPreparation("already_withdrawn", None, clone)
    transaction = _transaction(request, proposal)
    if journal is None:
        _written(clone, transaction, _staged(proposal, base))
    elif journal.transaction != transaction:
        raise ForarbeiderRefusedError(RefusalReason.CHECKOUT_PENDING_CHANGE, "journal")
    else:
        publication_stage.verify_proposal(clone, transaction)
    keep_instruction_signature(clone, transaction, request.instruction_signature)
    return WithdrawalPreparation("unchanged" if journal else "prepared", transaction, clone)


def _base(clone: Path, journal: PreparationJournal | None) -> dict[str, bytes]:
    try:
        return publication_stage.base_files(clone, journal)
    except ForarbeiderRefusedError as error:
        raise _refused("base_tree_inconsistent") from error


def _transaction(
    request: WithdrawalPublicationRequest, proposal: WithdrawalProposal
) -> WithdrawalTransaction:
    withdrawal = request.withdrawal
    bound, bound_sha = verified_remediation(
        withdrawal.root, request.remediation, proposal.instruction_sha256, withdrawal.checked_at
    )
    signature_sha = sha256(request.instruction_signature).hexdigest()
    transaction = withdrawal_transaction_of(proposal, signature_sha, bound_sha)
    _require_within(transaction, bound)
    return transaction


# --- 6. the journaled write ---------------------------------------------------------------------


def _staged(proposal: WithdrawalProposal, base: dict[str, bytes]) -> dict[str, bytes]:
    """New bytes and every previous byte string, removed files included, by digest."""
    staged = dict(stage_payloads(proposal.payloads, base))
    for path in proposal.removed:
        staged[sha256(base[path]).hexdigest()] = base[path]
    return staged


def _written(clone: Path, transaction: WithdrawalTransaction, staged: dict[str, bytes]) -> None:
    """Stage, write and read back; anything refused rolls the clone back before refusing."""
    if changed_paths(clone):
        raise _refused("unexpected_change")
    journal = publication_stage.begin(clone, transaction, staged)
    try:
        journal = publication_stage.write_all(clone, journal)
        publication_stage.read_back(clone, journal)
    except ForarbeiderRefusedError as error:
        _abandon(clone)
        raise _refused(error.detail or "write_refused") from error
    except OSError as error:
        _abandon(clone)
        raise _refused("write_failed") from error


def _abandon(clone: Path) -> None:
    journal = publication_stage.pending_journal(clone)
    if journal is not None:
        publication_stage.roll_back(clone, journal)


# --- 7. the owner's instruction signature, kept privately -----------------------------------


@contextmanager
def _records(clone: Path, create: bool) -> Iterator[int]:
    with directory(clone / ".git", "instruction_signature") as git:
        if create:
            with suppress(FileExistsError):
                os.mkdir(_DIRECTORY, 0o700, dir_fd=git)
        with directory(Path(_DIRECTORY), "instruction_signature", git) as records:
            yield records


def _existing(records: int, name: str) -> bytes | None:
    try:
        return read_leaf(records, name, "instruction_signature")
    except FileNotFoundError:
        return None


def keep_instruction_signature(
    clone: Path, transaction: WithdrawalTransaction, signature: bytes
) -> None:
    """Record the owner's instruction signature create-only; it must be the bound one.

    Raises:
        ForarbeiderRefusedError: ``withdrawal_refused: instruction_signature_exists``
            for other bytes already recorded, ``instruction_signature_record`` when
            the record is not the signature the transaction binds.
    """
    content = transaction.content
    name = f"{content.instruction_sha256}.sig"
    with _records(clone, create=True) as records:
        held = _existing(records, name)
        if held is None:
            write_leaf(records, f"{name}.next", signature, "instruction_signature")
            os.replace(f"{name}.next", name, src_dir_fd=records, dst_dir_fd=records)
        elif held != signature:
            raise _refused("instruction_signature_exists")
        held = _existing(records, name)
    if held is None or sha256(held).hexdigest() != content.instruction_signature_sha256:
        raise _refused("instruction_signature_record")


def held_instruction_signature(clone: Path, instruction_sha256: str) -> bytes | None:
    """The recorded owner signature on this instruction, ``None`` when there is none."""
    try:
        with _records(clone, create=False) as records:
            return _existing(records, f"{instruction_sha256}.sig")
    except FileNotFoundError:
        return None
