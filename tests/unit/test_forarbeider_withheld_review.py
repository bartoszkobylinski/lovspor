"""M14 slice 1 review fixes: an unanchored ``consume`` proves nothing, and a consumed
withheld publication keeps every workspace of its ledger halted (#738).

P1-1. A ``pending_anchor`` consume is local bytes: anyone who can write the
ledger folder can put one there, with any ``recorded_at``. Completing it must
re-prove the whole account (the instruction as of now, the receipt, the signed
reservation and the anchored head before it) and must never verify the
instruction at the pending entry's own time.

P1-2. The latch is workspace-scoped, but the ledger is shared. A consume closes
the withheld reservation, which had also halted every other workspace of the
ledger; architecture §9.3a keeps every subsequent release halted until a
separate owner decision resolves the unknown authorization.
"""

from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import publication_ledger
from lovspor.forarbeider.control_plane_anchor import workspace_scope
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.publication_execute import execute
from lovspor.forarbeider.publication_sandbox import SimulatedCrash
from lovspor.forarbeider.publication_withheld import account_withheld
from lovspor.forarbeider.publication_withheld_models import WithheldAccounting
from lovspor.forarbeider.release_ledger import entry_bytes, plan_entry
from lovspor.forarbeider.release_ledger_models import ConsumeOperation
from lovspor.forarbeider.release_limits import LimitsRequest, verify_limits
from tests.unit.forarbeider_execution_support import (
    NOW,
    Rig,
    identified_workspace,
    ledger_bytes,
    make_rig,
)
from tests.unit.test_forarbeider_publication_ledger import reasons_of
from tests.unit.test_forarbeider_withheld_accounting import (
    LATER,
    account,
    endpoint,
    instruction,
    ledger_status,
    operations,
    refused,
    signed,
    sim,
    withheld,
)

pytestmark = [
    pytest.mark.filterwarnings("ignore::DeprecationWarning"),
    pytest.mark.usefixtures("pre_mutation_recheck_passes"),
]

EXPIRED = NOW + timedelta(hours=2)


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return make_rig(tmp_path / "a", "A")


def fabricate(rig: Rig, offered: SignedRecord, recorded_at: datetime) -> None:
    """Write a canonical, linked ``consume`` for ``offered`` without any proof, unanchored."""
    order = WithheldAccounting.model_validate_json(offered.record)
    limits = verify_limits(
        LimitsRequest(rig.inputs.policy.policy, rig.inputs.limits, NOW), rig.root
    )
    operation = ConsumeOperation(
        ledger_id=rig.ledger.ledger_id,
        day=NOW.date(),
        release_id=rig.transaction.transaction_id,
        batch_id=rig.transaction.content.batch_id,
        amounts=publication_ledger.usage_of(rig.transaction),
        recorded_at=recorded_at,
        commit=order.commit,
        receipt_sha256=order.receipt_sha256,
        receipt_classification=order.receipt_classification,
        instruction_sha256=sha256(offered.record).hexdigest(),
    )
    planned = plan_entry(ledger_bytes(rig), operation, limits)
    assert planned.entry is not None, planned.reasons
    publication_ledger.append_entry(rig.ledger, entry_bytes(planned.entry))
    assert ledger_status(rig) == "pending_anchor"


def still_pending(rig: Rig) -> None:
    assert operations(rig) == ["reserve", "consume"]
    assert ledger_status(rig) == "pending_anchor"


# --- P1-1: an unanchored consume is not proof ----------------------------------------------------


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"receipt_sha256": "e" * 64}, "receipt_not_in_anchored_chain"),
        ({"commit": "c" * 40}, "instruction_commit_mismatch"),
        ({"reservation_sha256": "a" * 64}, "instruction_reservation_mismatch"),
        ({"ledger_head_sha256": "f" * 64}, "instruction_stale:ledger_head"),
    ],
)
def test_a_fabricated_pending_consume_does_not_skip_the_proof(
    rig: Rig, change: dict[str, Any], code: str
) -> None:
    elsewhere, _ = withheld(rig)
    offered = signed(rig, instruction(rig, elsewhere, **change))
    fabricate(rig, offered, LATER)

    assert code in refused(lambda: account(rig, elsewhere, offered))
    still_pending(rig)


def test_a_fabricated_pending_consume_without_a_receipt_is_refused(rig: Rig) -> None:
    elsewhere, _ = withheld(rig)
    bare = identified_workspace(rig, "bare")
    scope = workspace_scope(bare, rig.inputs.settings.repository, rig.anchoring(workspace=bare))
    offered = signed(rig, instruction(rig, elsewhere, workspace_scope=scope))
    fabricate(rig, offered, LATER)

    assert "receipt_not_in_anchored_chain" in refused(lambda: account(rig, bare, offered))
    still_pending(rig)


def test_a_fabricated_pending_consume_over_a_rolled_back_receipt_chain_is_refused(
    rig: Rig,
) -> None:
    elsewhere, _ = withheld(rig)
    offered = signed(rig, instruction(rig, elsewhere))
    fabricate(rig, offered, LATER)
    for item in (elsewhere / "receipts").rglob("*.json"):
        item.unlink()

    assert "anchor:recovery_receipts" in refused(lambda: account(rig, elsewhere, offered))
    still_pending(rig)


def test_a_fabricated_historical_time_does_not_revive_an_expired_instruction(rig: Rig) -> None:
    elsewhere, _ = withheld(rig)
    offered = signed(rig, instruction(rig, elsewhere))
    fabricate(rig, offered, LATER)

    detail = refused(lambda: account_withheld(rig.request(workspace=elsewhere), offered, EXPIRED))

    assert "instruction:expired" in detail
    still_pending(rig)


def test_a_pending_time_outside_the_instruction_is_refused(rig: Rig) -> None:
    elsewhere, _ = withheld(rig)
    offered = signed(rig, instruction(rig, elsewhere, signed_at=NOW + timedelta(seconds=30)))
    fabricate(rig, offered, NOW)

    assert "pending_consume_time_unproved" in refused(lambda: account(rig, elsewhere, offered))
    still_pending(rig)


def test_a_genuine_crash_is_still_completed_by_the_same_instruction(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    elsewhere, _ = withheld(rig)
    offered = signed(rig, instruction(rig, elsewhere))

    def crash(*_: Any, **__: Any) -> Any:
        raise SimulatedCrash

    with monkeypatch.context() as patched:
        patched.setattr(publication_ledger, "anchor_pending", crash)
        with pytest.raises(SimulatedCrash):
            account(rig, elsewhere, offered)

    done = account_withheld(rig.request(workspace=elsewhere), offered, LATER + timedelta(minutes=5))

    assert done.status == "consumed"
    assert done.entry.recorded_at == LATER
    assert ledger_status(rig) == "verified"


def test_an_anchored_consume_stays_already_consumed_after_expiry(rig: Rig) -> None:
    elsewhere, _ = withheld(rig)
    offered = signed(rig, instruction(rig, elsewhere))
    assert account(rig, elsewhere, offered).status == "consumed"
    before = ledger_bytes(rig)

    again = account_withheld(rig.request(workspace=elsewhere), offered, EXPIRED)

    assert again.status == "already_consumed"
    assert ledger_bytes(rig) == before


# --- P1-2: accounting never lets another workspace of the ledger proceed -------------------------


@pytest.fixture
def shared(rig: Rig, tmp_path: Path) -> Rig:
    """Another workspace, transaction and workspace witness, on ``rig``'s ledger and keys."""
    return make_rig(tmp_path / "workspace-b", "A", share=rig)


def test_a_consumed_withheld_publication_halts_another_workspace(rig: Rig, shared: Rig) -> None:
    elsewhere, _ = withheld(rig)
    assert account(rig, elsewhere, signed(rig, instruction(rig, elsewhere))).status == "consumed"
    pending = rig.transaction.transaction_id
    other = endpoint(shared)

    with pytest.raises(ForarbeiderRefusedError) as raised:
        publication_ledger.reserve(shared.request(), LATER)
    outcome = execute(shared.request(), sim(other, LATER))

    assert f"ledger_withheld_unresolved:{pending}" in raised.value.detail
    assert outcome.status == "denied"
    assert other.calls == []
    assert operations(rig) == ["reserve", "consume"]


def test_the_halt_reads_the_ledger_not_a_workspace_latch(rig: Rig, shared: Rig) -> None:
    elsewhere, _ = withheld(rig)
    assert account(rig, elsewhere, signed(rig, instruction(rig, elsewhere))).status == "consumed"

    reasons = publication_ledger.reservation_reasons(shared.request(), LATER)

    assert f"ledger_withheld_unresolved:{rig.transaction.transaction_id}" in reasons
    assert publication_ledger.withheld_unresolved(ledger_bytes(rig)) == (
        rig.transaction.transaction_id,
    )


def test_another_workspace_attempting_its_whole_publication_is_denied_end_to_end(
    rig: Rig, shared: Rig
) -> None:
    """A: unknown authorization, accounted by the owner. B: reserve, then publish, as usual."""
    elsewhere, _ = withheld(rig)
    assert account(rig, elsewhere, signed(rig, instruction(rig, elsewhere))).status == "consumed"
    halted = f"ledger_withheld_unresolved:{rig.transaction.transaction_id}"
    other = endpoint(shared)

    try:
        reserved = publication_ledger.reserve(shared.request(), LATER).status
    except ForarbeiderRefusedError as error:
        reserved = error.detail
    outcome = execute(shared.request(), sim(other, LATER))

    assert halted in reserved
    assert outcome.status == "denied"
    assert halted in reasons_of(outcome, "budget")
    assert other.calls == []
    assert operations(rig) == ["reserve", "consume"]
