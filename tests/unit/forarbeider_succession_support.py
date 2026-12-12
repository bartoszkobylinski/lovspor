"""M14 slice 2 test support: new owner-signed limits and a ledger's successor (#738).

Everything here goes through the supported interfaces: limits are signed by the
rig's owner key in the limits namespace and verified by ``verify_limits``; the
successor is opened only by ``publication_succession.succeed``. The forged
states the adversarial tests need are written with the AR1b and AR5a
primitives the existing ledger tests use, and say so.
"""

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

from lovspor.forarbeider import publication_ledger
from lovspor.forarbeider.control_plane_anchor import AnchorQuery, verify
from lovspor.forarbeider.control_plane_chains import ledger_chain
from lovspor.forarbeider.policy_trust import LIMITS_NAMESPACE
from lovspor.forarbeider.publication_execute import ExecutionRequest
from lovspor.forarbeider.publication_ledger import BudgetLedger
from lovspor.forarbeider.publication_succession import SuccessionOutcome, succeed
from lovspor.forarbeider.release_contract_models import BudgetUsage, LedgerEvidence, LimitsEvidence
from lovspor.forarbeider.release_ledger import LedgerRequest, verify_ledger
from lovspor.forarbeider.release_ledger_models import LedgerOperation, entry_from_json
from lovspor.forarbeider.release_limits import LimitsMaterial, LimitsRequest, verify_limits
from tests.unit.forarbeider_execution_support import NOW, Rig
from tests.unit.forarbeider_release_control_support import constraints, limits, signed_by

SUCCESSOR = "synthetic-ledger-next"
LATER = NOW + timedelta(minutes=1)
#: A release no rig transaction has: what a new spender would reserve in the successor.
NEWCOMER = "f" * 64


def new_material(rig: Rig, key: Any = None, **caps: Any) -> LimitsMaterial:
    """The owner's new signed limits (another limits id), with ``caps`` changed."""
    record = limits(
        limits_id="synthetic-limits-2",
        ledger_id=SUCCESSOR,
        sequence=2,
        constraints=constraints(**caps),
    )
    return LimitsMaterial(records=(signed_by(record, key or rig.owner, LIMITS_NAMESPACE),))


def evidence_of(rig: Rig, material: LimitsMaterial, at: datetime = LATER) -> LimitsEvidence:
    return verify_limits(LimitsRequest(rig.inputs.policy.policy, material, at), rig.root)


def successor_of(
    rig: Rig, name: str = SUCCESSOR, ledger: BudgetLedger | None = None
) -> BudgetLedger:
    held = ledger or rig.ledger
    return BudgetLedger(held.root, name, held.witness)


def renewed(rig: Rig, material: LimitsMaterial, **changes: Any) -> ExecutionRequest:
    """A request on the rig's ledger offering ``material`` as the limits."""
    return rig.request(inputs=rig.inputs._replace(limits=material), **changes)


def on_successor(rig: Rig, material: LimitsMaterial, **changes: Any) -> ExecutionRequest:
    """A request on the successor ledger under ``material``."""
    fields: dict[str, Any] = {"ledger": successor_of(rig)} | changes
    return renewed(rig, material, **fields)


def succeeded(
    rig: Rig, material: LimitsMaterial, at: datetime = LATER, name: str = SUCCESSOR
) -> SuccessionOutcome:
    return succeed(renewed(rig, material), name, at)


def stored(ledger: BudgetLedger) -> tuple[bytes, ...]:
    return publication_ledger.entries(ledger)


def operations_of(ledger: BudgetLedger) -> list[str]:
    return [entry_from_json(raw).operation for raw in stored(ledger)]


def status_of(rig: Rig, ledger: BudgetLedger) -> str:
    """The witness's verdict on ``ledger`` alone (no lineage)."""
    query = AnchorQuery(
        "budget_ledger",
        rig.inputs.settings.repository,
        ledger.ledger_id,
        ledger_chain(stored(ledger), ledger.ledger_id),
    )
    return verify(query, rig.anchoring(workspace=ledger.root)).status


def checked_status(rig: Rig, ledger: BudgetLedger) -> str:
    """What every reader of ``ledger`` acts on: the witness's verdict and the lineage."""
    authority = publication_ledger.ledger_authority(ledger, rig.anchoring())
    return publication_ledger.checked(ledger, authority, rig.inputs.settings.repository)[2]


def books(
    held: tuple[bytes, ...], evidence: LimitsEvidence, release: str, at: datetime = LATER
) -> LedgerEvidence:
    return verify_ledger(LedgerRequest(held, evidence, at.date(), release))


def newcomer(ledger: BudgetLedger, at: datetime = LATER, units: int = 1) -> LedgerOperation:
    """A reservation of another release, by another spender, on ``ledger``."""
    usage = BudgetUsage(documents=units, files=units, bytes=units, commits=1)
    return LedgerOperation(
        operation="reserve",
        ledger_id=ledger.ledger_id,
        day=at.date(),
        release_id=NEWCOMER,
        batch_id="synthetic-batch-newcomer",
        amounts=usage,
        recorded_at=at,
    )


def record_on(
    rig: Rig, ledger: BudgetLedger, operation: LedgerOperation, evidence: LimitsEvidence
) -> publication_ledger.LedgerOutcome:
    anchoring = (rig.anchoring(), rig.inputs.settings.repository)
    return publication_ledger.record(ledger, operation, evidence, anchoring)


def rig_on(rig: Rig, ledger: BudgetLedger) -> Rig:
    """The rig, its ledger replaced (the test-support helpers read ``rig.ledger``)."""
    return replace(rig, ledger=ledger)
