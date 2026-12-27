"""AR5a: each control-plane family's local chain, read and validated (#738; §9.9 AR5).

A :class:`LocalChain` is what a verifier compares with the witnessed anchors:
the digest of every record, in order, and the bytes of the last one. It is
built only from records whose canonical bytes and hash links verify; anything
else is returned with reasons and no digests, and is never trusted.

- **in the workspace**, read through the existing readers that already refuse
  edited, reordered or truncated-in-the-middle chains:
  ``publication_attempts`` (one transaction's attempt records),
  ``recovery_receipts`` (the workspace's receipts) and ``stop_latch`` (since
  AR5b, the append-only chain of latch transitions; the AR4b-1 single-file
  latch is never anchorable); since AR5d-1 also ``workspace_identity``, the
  workspace's identity record, a chain of exactly one, and ``workspace_writer``,
  the claims and releases of the identity's one writer;
- **held by the caller**, given as the exact bytes it holds:
  ``budget_ledger`` (AR1b entries, linked by the digest of the entry before),
  ``control_history`` (owner-signed control records, linked the same way;
  each entry's digest binds the record bytes **and** the exact detached
  signature bytes, so a removed or replaced signature changes the head; whether
  the signature is the owner's stays
  :func:`~lovspor.forarbeider.release_control.verify_control`'s to check, and an
  anchored entry is never an authorized one), ``quarantine_ledger`` (one
  canonical AR3 document, a chain of at most one: its digest) and, since
  AR5d-4, ``quarantine_succession`` (the ledger's proved successors, linked by
  the digest of the entry before; whether each proof holds stays
  :mod:`~lovspor.forarbeider.quarantine_succession`'s to check).
"""

import os
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple

from pydantic import BaseModel, ValidationError

from lovspor.forarbeider import (
    publication_attempts,
    publication_receipts,
    workspace_identity_models,
    workspace_writer_models,
)
from lovspor.forarbeider.control_plane_anchor_models import Family
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.quarantine_succession_models import QuarantineSuccession
from lovspor.forarbeider.release_control_models import ReleaseControl
from lovspor.forarbeider.release_ledger_models import entry_from_json
from lovspor.forarbeider.release_quarantine_models import QuarantineLedger
from lovspor.forarbeider.version_models import canonical_text

LATCH = "stop-latch.json"
_CONTROL_ENTRY = b"lovspor-forarbeider-control-entry/1\n"


class LocalChain(NamedTuple):
    """The digests of a family's records in order, the last record's bytes, or why not."""

    digests: tuple[str, ...]
    last: bytes | None
    reasons: tuple[str, ...]


def _of(raws: list[bytes]) -> LocalChain:
    return LocalChain(tuple(sha256(r).hexdigest() for r in raws), raws[-1] if raws else None, ())


def _invalid(reason: str) -> LocalChain:
    return LocalChain((), None, (reason,))


def _canonical(model: BaseModel, raw: bytes) -> bool:
    return canonical_text(model).encode() == raw


def _latch(workspace: Path) -> LocalChain:
    if os.path.lexists(workspace / LATCH):
        return _invalid("stop_latch_legacy_file")
    try:
        events = publication_attempts.latch_events(workspace)
    except ForarbeiderRefusedError as error:
        return _invalid(f"stop_latch_invalid:{error.detail}")
    return _of([canonical_text(e).encode() for e in events])


def _identity(workspace: Path) -> LocalChain:
    try:
        raw = workspace_identity_models.read_identity(workspace)
    except ForarbeiderRefusedError as error:
        return _invalid(error.detail)
    return _of([] if raw is None else [raw])


def _records(family: Family, workspace: Path, scope: str) -> list[bytes] | None:
    if family == "publication_attempts":
        return [canonical_text(r).encode() for r in publication_attempts.records(workspace, scope)]
    if family == "recovery_receipts":
        return [canonical_text(r).encode() for r in publication_receipts.receipts(workspace)]
    if family == "workspace_writer":
        return [raw for _, raw in workspace_writer_models.chain(workspace)]
    return None


def workspace_chain(family: Family, workspace: Path, scope: str) -> LocalChain:
    """The chain of a family the workspace holds; ``scope`` is the transaction for attempts.

    The ``workspace_identity`` family is the identity file alone: a chain of
    one record, or of none when there is no identity (AR5d-1).
    """
    if family == "workspace_identity":
        return _identity(workspace)
    if family == "stop_latch":
        return _latch(workspace)
    try:
        raws = _records(family, workspace, scope)
    except ForarbeiderRefusedError as error:
        return _invalid(f"{family}_invalid:{error.detail}")
    return _invalid("not_a_workspace_family") if raws is None else _of(raws)


def _linked(index: int, previous: str | None, sequence: int, link: str | None) -> bool:
    return sequence == index + 1 and link == previous


def ledger_chain(entries: tuple[bytes, ...], ledger_id: str) -> LocalChain:
    """The AR1b budget ledger: canonical entries, one ledger, each naming the one before.

    v1 and v2 entries (M14) alike: each is parsed by its own ``schema_version``.
    """
    previous: str | None = None
    for index, raw in enumerate(entries):
        try:
            entry = entry_from_json(raw)
        except ValueError:
            return _invalid("ledger_entry_unreadable")
        if not _canonical(entry, raw) or entry.ledger_id != ledger_id:
            return _invalid("ledger_entry_not_canonical_or_foreign")
        if not _linked(index, previous, entry.sequence, entry.previous_sha256):
            return _invalid("ledger_chain_broken")
        previous = sha256(raw).hexdigest()
    return _of(list(entries))


def control_entry(item: SignedRecord) -> bytes:
    """One control entry as anchored: the record and its detached signature, length-framed.

    A missing signature is framed as absent, never as an empty one, so removing
    it changes the entry's digest as surely as replacing it does.
    """
    signature = item.signature
    framed = [_CONTROL_ENTRY, len(item.record).to_bytes(8, "big"), item.record]
    if signature is None:
        framed.append(b"\x00")
    else:
        framed += [b"\x01", len(signature).to_bytes(8, "big"), signature]
    return b"".join(framed)


def control_chain(history: tuple[SignedRecord, ...], policy_id: str) -> LocalChain:
    """The owner's control records for ``policy_id``, each naming the one before.

    The predecessor link is the control chain's own (the digest of the record
    bytes); the anchored digest of each entry is :func:`control_entry`'s.
    """
    previous: str | None = None
    for index, item in enumerate(history):
        try:
            record = ReleaseControl.model_validate_json(item.record)
        except ValidationError:
            return _invalid("control_record_unreadable")
        if record.scope.policy_id not in (None, policy_id):
            return _invalid("control_record_foreign")
        if not _linked(index, previous, record.sequence, record.previous_control_sha256):
            return _invalid("control_chain_broken")
        previous = sha256(item.record).hexdigest()
    return _of([control_entry(item) for item in history])


def quarantine_chain(ledger: bytes) -> LocalChain:
    """The AR3 quarantine ledger: no bytes is no ledger; otherwise one canonical document."""
    if not ledger:
        return _of([])
    try:
        parsed = QuarantineLedger.model_validate_json(ledger)
    except ValidationError:
        return _invalid("quarantine_ledger_unreadable")
    return _of([ledger]) if _canonical(parsed, ledger) else _invalid("quarantine_not_canonical")


def succession_chain(entries: tuple[bytes, ...], repository: str, ledger_id: str) -> LocalChain:
    """AR5d-4: canonical successions of one ledger, each naming the one before."""
    previous: str | None = None
    for index, raw in enumerate(entries):
        try:
            entry = QuarantineSuccession.model_validate_json(raw)
        except ValidationError:
            return _invalid("quarantine_succession_unreadable")
        foreign = (entry.repository, entry.ledger_id) != (repository, ledger_id)
        if not _canonical(entry, raw) or foreign:
            return _invalid("quarantine_succession_not_canonical_or_foreign")
        if not _linked(index, previous, entry.sequence, entry.previous_succession_sha256):
            return _invalid("quarantine_succession_chain_broken")
        previous = sha256(raw).hexdigest()
    return _of(list(entries))
