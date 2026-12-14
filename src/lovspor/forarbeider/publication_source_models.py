"""AR7b-2: the records that bind a publication to its authoritative quarantine source (#1037).

- :class:`SourceEntry` is one entry of the engine-selected witness log for a
  repository and the purpose :data:`SOURCE_PURPOSE`. Entry 0 opens the log for
  one quarantine chain (repository and ledger id): the one the log's
  owner-signed v2 bootstrap names (AR7b-3, #1056), never one a witness picks.
  Entry ``k`` names the
  SHA-256 of the chain's ``k``-th succession record, exactly as stored. The
  log's ``entry_sha256`` is the digest of the entry's canonical bytes.
- :class:`PublicationSourceBinding` is what an authorization and the final
  check before a send rest on: the selected log and its checkpoint, the exact
  quarantine evidence the checkpoint includes, and the transaction, policy and
  plan it is used for. Its digest is sealed in the authorization evidence.

**The inclusion proof.** A checkpoint's ``root_sha256`` chains every entry from
the log's genesis (:func:`~lovspor.forarbeider.witness_checkpoint_models.chained_root`).
:func:`root_over` recomputes it from the entries a chain's records imply. The
chain is the log's exactly when the root and the sequence both match: every
record, in order, and nothing else. A signature, a ledger id or an equal
quarantine set never proves it.
"""

from hashlib import sha256
from typing import Final, Literal, Self

from pydantic import Field, model_validator

from lovspor.forarbeider.version_models import Digest, Frozen, NonBlank, canonical_text
from lovspor.forarbeider.version_release_models import PolicyReference
from lovspor.forarbeider.witness_checkpoint_models import (
    QUARANTINE_PURPOSE,
    chained_root,
    genesis_root,
)

#: The purpose the engine's registry selects a repository's quarantine source log for.
SOURCE_PURPOSE: Final = QUARANTINE_PURPOSE
BINDING_VERSION: Final = "publication-source-binding/1"


class SourceEntry(Frozen):
    """One entry of a quarantine source log: the opening, or one succession record."""

    schema_version: Literal[1] = 1
    record_type: Literal["forarbeider_publication_source_entry"] = (
        "forarbeider_publication_source_entry"
    )
    repository: NonBlank
    quarantine_ledger_id: NonBlank
    index: int = Field(ge=0)
    #: The SHA-256 of the ``index``-th succession record's stored bytes; none for the opening.
    record_sha256: Digest | None

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if (self.index == 0) != (self.record_sha256 is None):
            raise ValueError("only the opening entry names no record")
        return self


class PublicationSourceBinding(Frozen):
    """One publication's authoritative quarantine source, at one selected checkpoint."""

    schema_version: Literal[1] = 1
    record_type: Literal["forarbeider_publication_source_binding"] = (
        "forarbeider_publication_source_binding"
    )
    binding_version: Literal["publication-source-binding/1"] = BINDING_VERSION
    repository: NonBlank
    purpose: Literal["publication_quarantine"] = SOURCE_PURPOSE
    log_id: Digest
    registry_sha256: Digest
    trust_root_sha256: Digest
    checkpoint_sequence: int = Field(ge=1)
    checkpoint_root_sha256: Digest
    checkpoint_sha256: Digest
    quarantine_ledger_id: NonBlank
    #: How many succession records the chain holds; the checkpoint logs exactly these.
    quarantine_sequence: int = Field(ge=0)
    #: The newest record's digest; none for a chain with no record.
    quarantine_head_sha256: Digest | None
    quarantine_ledger_sha256: Digest
    #: The digest of the quarantine set the head implies (the sealed assessment's).
    quarantine_set_sha256: Digest
    transaction_id: Digest | None
    plan_id: Digest | None
    policy: PolicyReference | None

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if self.checkpoint_sequence != self.quarantine_sequence + 1:
            raise ValueError("the checkpoint logs the opening and every record, nothing else")
        if (self.quarantine_sequence == 0) != (self.quarantine_head_sha256 is None):
            raise ValueError("a head is named exactly when the chain holds a record")
        return self


def entry_sha256(entry: SourceEntry) -> str:
    return sha256(canonical_text(entry).encode()).hexdigest()


def binding_sha256(binding: PublicationSourceBinding) -> str:
    return sha256(canonical_text(binding).encode()).hexdigest()


def source_entries(repository: str, ledger_id: str, records: tuple[bytes, ...]) -> tuple[str, ...]:
    """The log entries a chain's stored records imply, opening first."""
    opening = SourceEntry(
        repository=repository, quarantine_ledger_id=ledger_id, index=0, record_sha256=None
    )
    found = [entry_sha256(opening)]
    for index, raw in enumerate(records, start=1):
        entry = SourceEntry(
            repository=repository,
            quarantine_ledger_id=ledger_id,
            index=index,
            record_sha256=sha256(raw).hexdigest(),
        )
        found.append(entry_sha256(entry))
    return tuple(found)


def root_over(log_id: str, entries: tuple[str, ...]) -> str:
    """The root a checkpoint of ``log_id`` has after exactly ``entries``, from genesis."""
    root = genesis_root(log_id)
    for entry in entries:
        root = chained_root(root, entry)
    return root
