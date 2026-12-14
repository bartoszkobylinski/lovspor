"""AR7b-2 test support: the rig's quarantine source log, selected by a simulated engine build.

The log is a real AR7a witness log: the owner signs its bootstrap and the
witness its checkpoints with real ``ssh-keygen`` keys, and its authority is a
real bare Git repository that refuses rewinds. The engine build that selects
it is simulated by the module globals a reviewed engine change sets
(:func:`tests.unit.forarbeider_log_selection_support.install`); the autouse
``engine_build_restored`` fixture puts the shipped build back after each test.
"""

from hashlib import sha256
from pathlib import Path

from lovspor.forarbeider import witness_checkpoint
from lovspor.forarbeider.control_plane_anchor import AnchorAuthority
from lovspor.forarbeider.policy_trust import LOG_NAMESPACE, TrustRoot
from lovspor.forarbeider.publication_quarantine import WitnessedSource
from lovspor.forarbeider.publication_source import LoggedSource, log_source
from lovspor.forarbeider.publication_source_models import SOURCE_PURPOSE
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.witness_checkpoint import CheckpointStore, TrustedLog, Witnessing
from lovspor.forarbeider.witness_checkpoint_models import (
    AuthorityLocator,
    LogBootstrap,
    LogBootstrapV2,
    log_id_of,
)
from tests.unit.forarbeider_authorization_support import CHECKED_AT, Key, sign
from tests.unit.forarbeider_checkpoint_support import key_fingerprint, make_authority
from tests.unit.forarbeider_execution_support import WITNESS, KeySigner
from tests.unit.forarbeider_log_selection_support import install, registry_bytes, write_build

SOURCE_REF = "refs/heads/witness/publication-quarantine"
#: The rig's own chain (``forarbeider_execution_support.QUARANTINE_ID``): the ledger
#: its owner approves a source log for.
OWNER_LEDGER = "synthetic-quarantine"


def source_bootstrap(
    tmp: Path,
    repository: str,
    witness: Key,
    name: str = "source",
    purpose: str = SOURCE_PURPOSE,
    ledger_id: str | None = OWNER_LEDGER,
) -> LogBootstrapV2:
    """AR7b-3: an owner-approved v2 bootstrap; a quarantine source log names its ledger."""
    bare = make_authority(tmp / f"{name}-authority" / "witness.git")
    return LogBootstrapV2(
        repository=repository,
        purpose=purpose,
        quarantine_ledger_id=ledger_id if purpose == SOURCE_PURPOSE else None,
        nonce=sha256(f"{tmp}/{name}".encode()).hexdigest(),
        witness_keys=(key_fingerprint(witness),),
        authority=AuthorityLocator(remote=str(bare), ref=SOURCE_REF),
    )


def v1_source_bootstrap(tmp: Path, repository: str, witness: Key, name: str) -> LogBootstrap:
    """A historical v1 bootstrap for the source purpose: no owner-approved ledger."""
    bare = make_authority(tmp / f"{name}-authority" / "witness.git")
    return LogBootstrap(
        repository=repository,
        purpose=SOURCE_PURPOSE,
        nonce=sha256(f"{tmp}/{name}".encode()).hexdigest(),
        witness_keys=(key_fingerprint(witness),),
        authority=AuthorityLocator(remote=str(bare), ref=SOURCE_REF),
    )


def trusted(bootstrap: LogBootstrap | LogBootstrapV2, owner: Key, root: TrustRoot) -> TrustedLog:
    raw = canonical_text(bootstrap).encode()
    return TrustedLog(raw, sign(owner, raw, LOG_NAMESPACE), root)


def engine_selects(tmp: Path, root: TrustRoot, *lines: tuple[str, str, str]) -> None:
    """Run as a reviewed engine build whose registry holds ``lines`` and whose root is ``root``."""
    install(write_build(tmp, registry_bytes(*lines), root.sha256))


def make_source_log(
    tmp: Path,
    root: TrustRoot,
    keys: tuple[Key, Key],
    repository: str,
    name: str = "source",
    ledger_id: str = OWNER_LEDGER,
) -> Witnessing:
    """An owner-approved source log for ``ledger_id``, bootstrapped; the engine build selects it."""
    owner, witness = keys
    approved = source_bootstrap(tmp, repository, witness, name, ledger_id=ledger_id)
    store = tmp / f"{name}-store"
    store.mkdir(mode=0o700)
    witnessing = Witnessing(trusted(approved, owner, root), CheckpointStore(store), CHECKED_AT)
    engine_selects(tmp / f"{name}-engine", root, (repository, SOURCE_PURPOSE, log_id_of(approved)))
    outcome = witness_checkpoint.bootstrap(witnessing, KeySigner(WITNESS, witness))
    assert outcome.status == "bootstrapped"
    return witnessing


def logged(
    witnessing: Witnessing,
    witness: Key,
    source: WitnessedSource,
    held: tuple[str, AnchorAuthority],
) -> LoggedSource:
    return log_source(witnessing, KeySigner(WITNESS, witness), source, held)
