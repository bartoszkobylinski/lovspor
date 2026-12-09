"""M14 slice 2: pending entries a crash leaves around a succession (#738, review of #1226).

A pending entry is unauthenticated local state: whatever wrote it, the witness
has not anchored it. Completing one must never do what writing it fresh would
be refused: a pending first entry of a successor that is not its genesis is
never anchored, a pending reservation is completed only when the shared
reservation and withheld-halt checks pass on the chain before it (a genesis's
carried state included), and a pending seal is completed at the very time and
day it was written, even after midnight, and only if that time is consistent.
"""

from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import publication_ledger
from lovspor.forarbeider.control_plane_anchor import anchor_pending
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.publication_ledger import BudgetLedger
from lovspor.forarbeider.release_contract_models import LimitsEvidence
from lovspor.forarbeider.release_ledger import entry_bytes, plan_entry
from lovspor.forarbeider.release_ledger_models import SealEntry
from tests.unit.forarbeider_execution_support import NOW, Rig, make_rig, write_entry
from tests.unit.forarbeider_succession_support import (
    LATER,
    NEWCOMER,
    checked_status,
    evidence_of,
    new_material,
    newcomer,
    on_successor,
    operations_of,
    record_on,
    rig_on,
    status_of,
    stored,
    succeeded,
    successor_of,
)
from tests.unit.test_forarbeider_ledger_succession_crashes import BOUNDARIES, RETRY, crashed
from tests.unit.test_forarbeider_withheld_accounting import account, instruction, signed, withheld

#: AR7c-6: the withheld setup needs a send; the pre-mutation recheck is the gate file's subject.
pytestmark = [
    pytest.mark.filterwarnings("ignore::DeprecationWarning"),
    pytest.mark.usefixtures("pre_mutation_recheck_passes"),
]

MIDNIGHT = datetime.combine(NOW.date() + timedelta(days=1), time(0), UTC)
BEFORE_MIDNIGHT = MIDNIGHT - timedelta(seconds=30)
AFTER_MIDNIGHT = MIDNIGHT + timedelta(seconds=30)


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return make_rig(tmp_path / "a", "A")


def refused(action: Any) -> str:
    with pytest.raises(ForarbeiderRefusedError) as raised:
        action()
    return raised.value.detail


def pending_reserve(rig: Rig, ledger: BudgetLedger, evidence: LimitsEvidence) -> bytes:
    """The canonical reservation of the newcomer, written to ``ledger`` and left unanchored."""
    planned = plan_entry(stored(ledger), newcomer(ledger), evidence)
    assert planned.entry is not None, planned.reasons
    raw = entry_bytes(planned.entry)
    write_entry(rig_on(rig, ledger), raw)
    return raw


# --- P1: a successor's first entry is its genesis, pending or not ----------------------------


def test_a_pending_first_reservation_of_the_empty_successor_is_never_anchored(rig: Rig) -> None:
    material = new_material(rig)
    crashed(rig, material, BOUNDARIES["after_the_successor_scope_before_the_genesis"])
    successor = successor_of(rig)
    new = evidence_of(rig, material)
    pending_reserve(rig, successor, new)

    detail = refused(lambda: record_on(rig, successor, newcomer(successor), new))

    assert detail == f"anchor:budget_ledger:succession_incomplete:{rig.ledger.ledger_id}"
    assert status_of(rig, successor) == "pending_anchor"
    assert checked_status(rig, successor) == f"succession_incomplete:{rig.ledger.ledger_id}"
    assert operations_of(successor) == ["reserve"]
    assert "succession_incomplete" in refused(
        lambda: publication_ledger.reserve(on_successor(rig, material), LATER)
    )


def test_an_anchored_first_entry_that_is_not_the_genesis_is_refused(rig: Rig) -> None:
    """Forged with the AR5a primitive: the witness anchored what no supported path writes."""
    material = new_material(rig)
    crashed(rig, material, BOUNDARIES["after_the_successor_scope_before_the_genesis"])
    successor = successor_of(rig)
    new = evidence_of(rig, material)
    pending_reserve(rig, successor, new)
    authority = rig.anchoring(workspace=successor.root)
    found = publication_ledger.query(successor, rig.inputs.settings.repository)
    assert anchor_pending(found, authority).status == "verified"

    later = newcomer(successor).model_copy(update={"release_id": "e" * 64})

    assert checked_status(rig, successor) == f"succession_incomplete:{rig.ledger.ledger_id}"
    assert "succession_incomplete" in refused(lambda: record_on(rig, successor, later, new))
    assert operations_of(successor) == ["reserve"]
    assert refused(lambda: succeeded(rig, material, at=RETRY)) == (
        "succession:successor_genesis_mismatch"
    )


def test_a_pending_reservation_beside_a_carried_open_one_is_never_anchored(rig: Rig) -> None:
    material = new_material(rig)
    succeeded(rig, material)
    successor = successor_of(rig)
    new = evidence_of(rig, material)
    pending_reserve(rig, successor, new)

    detail = refused(lambda: record_on(rig, successor, newcomer(successor), new))

    assert detail == f"ledger:ledger_reservation_open:{rig.transaction.transaction_id}"
    assert status_of(rig, successor) == "pending_anchor"
    assert operations_of(successor) == ["genesis", "reserve"]


def test_a_pending_reservation_under_a_carried_halt_is_never_anchored(rig: Rig) -> None:
    elsewhere, _ = withheld(rig)
    assert account(rig, elsewhere, signed(rig, instruction(rig, elsewhere))).status == "consumed"
    material = new_material(rig)
    tid = rig.transaction.transaction_id
    at = LATER + timedelta(minutes=1)
    outcome = succeeded(rig, material, at=at)
    successor = successor_of(rig)
    new = evidence_of(rig, material, at)
    planned = plan_entry(stored(successor), newcomer(successor, at), new)
    assert planned.entry is not None, planned.reasons
    write_entry(rig_on(rig, successor), entry_bytes(planned.entry))

    detail = refused(lambda: record_on(rig, successor, newcomer(successor, at), new))

    assert outcome.genesis.withheld_unresolved == (tid,)
    assert detail == f"ledger:ledger_withheld_unresolved:{tid}"
    assert status_of(rig, successor) == "pending_anchor"
    assert publication_ledger.withheld_unresolved(stored(successor)[:1]) == (tid,)
    assert NEWCOMER not in publication_ledger.outstanding(stored(successor)[:1], None)


# --- P2: a pending seal is completed at its own time and day ---------------------------------


def test_a_pending_seal_written_before_midnight_completes_after_it(rig: Rig) -> None:
    material = new_material(rig)
    crashed(rig, material, BOUNDARIES["after_the_seal_before_its_anchor"], at=BEFORE_MIDNIGHT)
    pending = stored(rig.ledger)[-1]

    outcome = succeeded(rig, material, at=AFTER_MIDNIGHT)

    assert outcome.status == "succeeded"
    assert stored(rig.ledger)[-1] == pending
    assert (outcome.seal.recorded_at, outcome.seal.day) == (BEFORE_MIDNIGHT, NOW.date())
    assert (outcome.genesis.recorded_at, outcome.genesis.day) == (BEFORE_MIDNIGHT, NOW.date())
    assert status_of(rig, rig.ledger) == checked_status(rig, successor_of(rig)) == "verified"
    assert succeeded(rig, material, at=AFTER_MIDNIGHT).status == "already_succeeded"


def forged_seal(rig: Rig, **changes: Any) -> None:
    """Rewrite the pending seal's file with ``changes``, canonical but not as it was written."""
    path = rig.ledger.root / rig.ledger.ledger_id / "000002.json"
    honest = SealEntry.model_validate_json(path.read_bytes())
    path.write_bytes(entry_bytes(honest.model_copy(update=changes)))


PENDING = "succession:predecessor_pending"


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        pytest.param(
            {"day": NOW.date() + timedelta(days=1)},
            "succession:anchor:budget_ledger:local_invalid",
            id="a_day_after_its_time",
        ),
        pytest.param({"day": NOW.date() - timedelta(days=1)}, PENDING, id="a_day_before_its_time"),
        pytest.param({"recorded_at": NOW - timedelta(hours=1)}, PENDING, id="before_the_chain"),
    ],
)
def test_a_pending_seal_with_an_inconsistent_time_is_not_completed(
    rig: Rig, changes: dict[str, Any], expected: str
) -> None:
    material = new_material(rig)
    crashed(rig, material, BOUNDARIES["after_the_seal_before_its_anchor"], at=BEFORE_MIDNIGHT)
    forged_seal(rig, **changes)
    before = stored(rig.ledger)

    detail = refused(lambda: succeeded(rig, material, at=AFTER_MIDNIGHT))

    assert detail == expected
    assert stored(rig.ledger) == before
    assert status_of(rig, rig.ledger) in ("pending_anchor", "local_invalid")
    assert operations_of(successor_of(rig)) == []
