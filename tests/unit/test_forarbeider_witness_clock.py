"""M9-3: a long-running witness judges every operation at its own time, never at start-up.

The service and the runner's view are built once and live long. Each
submission, recovery and read takes the time once from its clock, so a
witness key that expires after start-up stops the service and the reader from
then on, and one operation never mixes two instants. Keys are synthetic; the
witness key is valid only until :data:`EXPIRY`.
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from lovspor.forarbeider.control_plane_anchor_models import anchor_digest
from lovspor.forarbeider.control_plane_witness import (
    OfflineAnchorWitness,
    WitnessRefusedError,
    key_of,
)
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_trust import (
    ANCHOR_NAMESPACE,
    CHECKPOINT_NAMESPACE,
    LOG_NAMESPACE,
    TrustRoot,
)
from lovspor.forarbeider.witness_checkpoint import current
from tests.unit.forarbeider_authorization_support import (
    CHECKED_AT,
    new_key,
    signer_line,
    trust_root,
)
from tests.unit.forarbeider_execution_support import WITNESS, KeySigner
from tests.unit.forarbeider_pinned_witness_support import (
    Keys,
    Pinned,
    Setup,
    genesis_anchor,
    memory_anchors_log,
    pinned_witness,
)
from tests.unit.test_forarbeider_control_plane_anchor import REPOSITORY

pytestmark = pytest.mark.usefixtures("pre_mutation_recheck_passes")

SCOPE = "9" * 64
EXPIRY = datetime(2026, 12, 1, tzinfo=UTC)
LATER = datetime(2026, 12, 2, tzinfo=UTC)


class Clock:
    """A clock the test moves; it counts how often an operation asks it."""

    def __init__(self) -> None:
        self.at = CHECKED_AT
        self.asked = 0

    def __call__(self) -> datetime:
        self.asked += 1
        return self.at


@pytest.fixture(scope="module")
def expiring_keys(tmp_path_factory: pytest.TempPathFactory) -> tuple[Keys, TrustRoot]:
    tmp = tmp_path_factory.mktemp("keys")
    owner, witness = new_key(tmp, "owner"), new_key(tmp, "witness")
    namespaces = f"{ANCHOR_NAMESPACE},{CHECKPOINT_NAMESPACE}"
    lines = [
        signer_line(WITNESS, witness, namespaces, ("20260101000000Z", "20261201000000Z")),
        signer_line("test-owner", owner, LOG_NAMESPACE),
    ]
    return Keys(owner, witness), trust_root(tmp / "root", lines)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def pinned(tmp_path: Path, expiring_keys: tuple[Keys, TrustRoot], clock: Clock) -> Pinned:
    keys, root = expiring_keys
    log = memory_anchors_log(keys, root, REPOSITORY)
    return pinned_witness(tmp_path / "store", log, keys.witness, Setup(clock=clock))


def test_a_submission_after_the_witness_key_expired_is_refused(
    pinned: Pinned, clock: Clock
) -> None:
    pinned.service.submit(genesis_anchor("stop_latch", SCOPE))
    clock.at = LATER
    later = genesis_anchor("budget_ledger", SCOPE)

    with pytest.raises(ForarbeiderRefusedError):
        pinned.service.submit(later)

    assert not list(pinned.witness.location.glob("budget_ledger"))


def test_a_read_after_the_witness_key_expired_is_refused(pinned: Pinned, clock: Clock) -> None:
    anchor = genesis_anchor("control_history", SCOPE)
    pinned.service.submit(anchor)
    assert len(pinned.witness.history(key_of(anchor))) == 1
    clock.at = LATER

    with pytest.raises(WitnessRefusedError) as caught:
        pinned.witness.history(key_of(anchor))

    assert caught.value.status == "store_unavailable"


def test_recovery_after_the_witness_key_expired_pins_nothing(
    pinned: Pinned, clock: Clock, expiring_keys: tuple[Keys, TrustRoot]
) -> None:
    anchor = genesis_anchor("workspace_identity", SCOPE)
    store = OfflineAnchorWitness(
        pinned.witness.location, KeySigner(WITNESS, expiring_keys[0].witness)
    )
    store.submit(anchor)  # W1: stored, never pinned
    clock.at = LATER

    with pytest.raises(ForarbeiderRefusedError):
        pinned.service.recover()

    pinned_log = pinned.witnessing._replace(at=CHECKED_AT)
    assert [c.entry_sha256 for c in current(pinned_log).chain[1:]] == []
    clock.at = CHECKED_AT
    assert pinned.service.recover() == 1
    assert [c.entry_sha256 for c in current(pinned_log).chain[1:]] == [anchor_digest(anchor)]


def test_each_operation_reads_its_clock_once(pinned: Pinned, clock: Clock) -> None:
    anchor = genesis_anchor("quarantine_ledger", SCOPE)

    for operation in (
        lambda: pinned.service.submit(anchor),
        lambda: pinned.service.submit(anchor),
        pinned.service.recover,
        lambda: pinned.witness.history(key_of(anchor)),
    ):
        before = clock.asked
        operation()
        assert clock.asked == before + 1
