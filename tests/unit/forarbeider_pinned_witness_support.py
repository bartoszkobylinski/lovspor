"""M9-3 test support: the pinned AR5 witness over a real AR7a ``anchors`` log.

The log is owner-approved and witness-signed with real ``ssh-keygen`` keys;
its authority is a real bare Git repository that refuses rewinds, kept apart
from the witness's stores so that restoring the stores never restores the pin.
The service is reached in process: the channel is the service itself.
"""

import fcntl
import json
from collections.abc import Callable, Mapping
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple

from lovspor.forarbeider import witness_checkpoint
from lovspor.forarbeider.anchor_witness_service import AnchorWitnessService, ServiceConfig
from lovspor.forarbeider.control_plane_anchor_models import (
    FAMILIES,
    ControlPlaneAnchor,
    Family,
    anchor_digest,
)
from lovspor.forarbeider.control_plane_witness import AnchorWitness
from lovspor.forarbeider.pin_authority import MoveOutcome, PinCommit
from lovspor.forarbeider.pinned_anchor_witness import PinnedAnchorWitness
from lovspor.forarbeider.policy_trust import TrustRoot
from lovspor.forarbeider.store_modes import PRIVATE, StoreModes
from lovspor.forarbeider.witness_checkpoint import CheckpointStore, Witnessing
from lovspor.forarbeider.witness_checkpoint_models import (
    ANCHORS_PURPOSE,
    AuthorityLocator,
    GitHubRefLocator,
    LedgerDesignation,
    LogBootstrapV2,
    LogBootstrapV4,
)
from tests.unit.forarbeider_authorization_support import CHECKED_AT, Key
from tests.unit.forarbeider_checkpoint_support import key_fingerprint, make_authority
from tests.unit.forarbeider_execution_support import WITNESS, KeySigner
from tests.unit.forarbeider_github_pin_stub import PIN_REPO
from tests.unit.forarbeider_source_support import trusted
from tests.unit.test_forarbeider_control_plane_anchor import REPOSITORY, World
from tests.unit.test_forarbeider_pin_authority_contract import MemoryAuthority

ANCHORS_REF = "refs/heads/witness/anchors"


class Keys(NamedTuple):
    owner: Key
    witness: Key


class Pinned(NamedTuple):
    """One production witness: the runner's view and the service behind it."""

    witness: PinnedAnchorWitness
    service: AnchorWitnessService
    witnessing: Witnessing


def anchors_log(pin: Path, keys: Keys, root: TrustRoot, repository: str) -> Witnessing:
    """An owner-approved ``anchors`` log whose authority is a bare repository under ``pin``.

    The checkpoint store is not set: :func:`pinned_witness` places it.
    """
    bare = make_authority(pin / "witness.git")
    approved = LogBootstrapV2(
        repository=repository,
        purpose=ANCHORS_PURPOSE,
        quarantine_ledger_id=None,
        nonce=sha256(str(pin).encode()).hexdigest(),
        witness_keys=(key_fingerprint(keys.witness),),
        authority=AuthorityLocator(remote=str(bare), ref=ANCHORS_REF),
    )
    placeholder = CheckpointStore(pin / "unused")
    return Witnessing(trusted(approved, keys.owner, root), placeholder, CHECKED_AT)


class _Fixed(NamedTuple):
    """A picklable authority factory: processes a test spawns receive it with the witness."""

    authority: MemoryAuthority

    def __call__(self, _: GitHubRefLocator) -> MemoryAuthority:
        return self.authority


class FileAuthority(MemoryAuthority):
    """The in-memory stub persisted in one file, so processes a test spawns share one pin."""

    def __init__(self, path: Path) -> None:
        super().__init__()
        self._path = path

    def _load(self) -> None:
        if self._path.exists():
            state = json.loads(self._path.read_text(encoding="utf-8"))
            self.head = state["head"]
            self.commits = {
                c: PinCommit(c, tuple(parents), {n: bytes.fromhex(v) for n, v in files.items()})
                for c, (parents, files) in state["commits"].items()
            }

    def _save(self) -> None:
        commits = {
            c.commit: (list(c.parents), {n: v.hex() for n, v in c.files.items()})
            for c in self.commits.values()
        }
        self._path.write_text(json.dumps({"head": self.head, "commits": commits}), encoding="utf-8")

    def tip(self) -> str | None:
        self._load()
        return super().tip()

    def lineage(self, tip: str) -> tuple[PinCommit, ...]:
        self._load()
        return super().lineage(tip)

    def advance(
        self, expected: str | None, files: Mapping[str, bytes], at: datetime
    ) -> MoveOutcome:
        with self._path.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self._load()
            outcome = super().advance(expected, files, at)
            self._save()
        return outcome


def memory_anchors_log(
    keys: Keys, root: TrustRoot, repository: str, shared: Path | None = None
) -> Witnessing:
    """An owner-approved ``anchors`` log on a synthetic stub authority (no Git, exact CAS).

    The stub keeps the M14 suites fast; with ``shared`` it lives in that file,
    for suites that spawn processes. The rollback tests keep the bare repository.
    """
    authority = MemoryAuthority() if shared is None else FileAuthority(shared)
    approved = LogBootstrapV2(
        repository=repository,
        purpose=ANCHORS_PURPOSE,
        quarantine_ledger_id=None,
        nonce=sha256(repr(id(authority)).encode()).hexdigest(),
        witness_keys=(key_fingerprint(keys.witness),),
        authority=GitHubRefLocator(repository=PIN_REPO, ref=ANCHORS_REF),
    )
    placeholder = CheckpointStore(Path("/nonexistent-placeholder"))
    log = trusted(approved, keys.owner, root)
    return Witnessing(log, placeholder, CHECKED_AT, github=_Fixed(authority))


def designated_anchors_log(
    keys: Keys, root: TrustRoot, repository: str, designation: LedgerDesignation
) -> Witnessing:
    """M9-4: a v4 ``anchors`` log designating the root budget ledger, on the in-memory stub."""
    authority = MemoryAuthority()
    approved = LogBootstrapV4(
        repository=repository,
        nonce=sha256(repr(id(authority)).encode()).hexdigest(),
        witness_keys=(key_fingerprint(keys.witness),),
        authority=GitHubRefLocator(repository=PIN_REPO, ref=ANCHORS_REF),
        designation=designation,
    )
    placeholder = CheckpointStore(Path("/nonexistent-placeholder"))
    log = trusted(approved, keys.owner, root)  # type: ignore[arg-type]
    return Witnessing(log, placeholder, CHECKED_AT, github=_Fixed(authority))


class FixedClock(NamedTuple):
    """A clock that always reads one instant (picklable, for spawned processes)."""

    at: datetime

    def __call__(self) -> datetime:
        return self.at


class Setup(NamedTuple):
    """How a test's witness writes and tells time (``clock=None``: the log's own instant)."""

    modes: StoreModes = PRIVATE
    clock: Callable[[], datetime] | None = None


def pinned_witness(
    store: Path,
    log: Witnessing,
    witness: Key,
    setup: Setup = Setup(),  # noqa: B008 (immutable)
) -> Pinned:
    """A witness whose anchors and checkpoints live under ``store``, on the pin of ``log``.

    The log is bootstrapped once; a second witness over copied stores shares the pin.
    """
    for folder in (store / "anchors", store / "checkpoints"):
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    modes, clock = setup.modes, setup.clock or FixedClock(log.at)
    witnessing = log._replace(store=CheckpointStore(store / "checkpoints", modes))
    signer = KeySigner(WITNESS, witness)
    if witness_checkpoint.current(witnessing).status == "pin_missing":
        witness_checkpoint.bootstrap(witnessing, signer)
    config = ServiceConfig(store / "anchors", witnessing, witness.path, modes, clock)
    service = AnchorWitnessService(config, signer)
    runner = PinnedAnchorWitness(store / "anchors", witnessing, service, clock)
    return Pinned(runner, service, witnessing)


class PinnedWorld(World):
    """The AR5 test world with the production witness: anchors pinned in an AR7a log.

    The stores live under ``world.store`` (restored with it in the rollback
    tests); the pin lives under ``world.tmp / "pin"`` and is never restored.
    """

    def witness_at(self, store: Path) -> AnchorWitness:
        return self.pinned_at(store).witness

    def pinned_at(self, store: Path) -> Pinned:
        """The pinned witness over the stores at ``store``, on this world's one pin."""
        if not hasattr(self, "log"):
            self.log = self.new_log()
        return pinned_witness(store, self.log, self.witness_key)

    def new_log(self) -> Witnessing:
        keys = Keys(self.owner, self.witness_key)
        return anchors_log(self.tmp / "pin", keys, self.root, REPOSITORY)

    def __init__(self, tmp: Path) -> None:
        super().__init__(tmp)
        self.anchors = self.store / "anchors"
        self.genesis = frozenset(self.anchors.rglob("*.json"))


class MemoryPinnedWorld(PinnedWorld):
    """:class:`PinnedWorld` on the synthetic in-memory authority."""

    def new_log(self) -> Witnessing:
        return memory_anchors_log(Keys(self.owner, self.witness_key), self.root, REPOSITORY)

    def authority_of_log(self) -> MemoryAuthority:
        """The world's in-memory pin authority (to make it unreachable)."""
        found = self.log.github(GitHubRefLocator(repository=PIN_REPO, ref=ANCHORS_REF))
        assert isinstance(found, MemoryAuthority)
        return found


def genesis_anchor(
    family: Family, scope: str, previous: ControlPlaneAnchor | None = None
) -> ControlPlaneAnchor:
    """An anchor with no records: the first of ``family`` and ``scope``, or the next one."""
    schema, kind = FAMILIES[family]
    return ControlPlaneAnchor(
        record_type="forarbeider_control_plane_anchor",
        anchor_version="control-plane-anchor/1",
        family=family,
        family_schema=schema,
        repository=REPOSITORY,
        scope_kind=kind,
        scope=scope,
        head_sha256=None,
        record_count=0,
        last_sequence=0,
        anchor_sequence=1 if previous is None else previous.anchor_sequence + 1,
        previous_anchor_sha256=None if previous is None else anchor_digest(previous),
    )
