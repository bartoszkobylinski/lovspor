"""AR7c-11: production reads STOP and budget from durable state, not the caller (#738; §9.3, §9.5).

In production, :func:`~lovspor.forarbeider.publication_authorize.authorize`
judges the ``stop_latch`` from the workspace's own latch chain and the
``budget`` from the durable ledger. What the caller offers (the adapter's
``latched`` fact, the ``ledger`` bytes in the inputs) can add a denial, never
remove one.

Production has no independent witness yet (AR7 pending): the workspace and the
ledger it is handed are caller paths, not authority. So what they show can
only deny. A durable STOP fails ``stop_latch``; a missing, short, foreign or
contested reservation fails ``budget``; a corrupt latch chain refuses. A
reading that would pass is ``unavailable``, never passed. Production stays
denied whatever they show.

Simulation is unchanged. Everything runs against the AR4b-1 sandbox with
throwaway keys; no live GitHub.
"""

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import publication_attempts, publication_execute
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.publication_authorize import (
    AdapterFacts,
    AuthorizationContext,
    authorize,
)
from lovspor.forarbeider.publication_execute import Production, execute, next_attempt_id
from lovspor.forarbeider.publication_ledger import BudgetLedger
from tests.unit.forarbeider_execution_support import (
    APP,
    NOW,
    Rig,
    ledger_folder,
    make_rig,
)
from tests.unit.forarbeider_publication_support import git
from tests.unit.test_forarbeider_publication_ledger import (
    append_anchored,
    empty_ledger,
    operation,
    release,
)

LATCH_PENDING = "stop_latch_unanchored_production_witness_ar7_pending"
BUDGET_PENDING = "budget_ledger_unanchored_production_witness_ar7_pending"
NOT_RESERVED = "budget_not_reserved_for_this_transaction"
AR5_PENDING = {
    "ar5_control_anchor": ("control_anchor_production_witness_ar7_pending",),
    "ar5_ledger_anchor": ("ledger_anchor_production_witness_ar7_pending",),
    "ar5_quarantine_anchor": ("quarantine_anchor_production_witness_ar7_pending",),
}
_KEEP = object()
NO_FACTS = AdapterFacts()


@pytest.fixture(autouse=True)
def production_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Production reads the wall clock; pinned to the rig's instant, the owner's control
    history is not in a STOP, so only what these tests set up can deny or latch."""
    monkeypatch.setattr(publication_execute, "_utc_now", lambda: NOW)


@pytest.fixture(params=["A", "B"])
def rig(request: pytest.FixtureRequest, tmp_path: Path) -> Rig:
    return make_rig(tmp_path / "rig", request.param)


@pytest.fixture
def rig_a(tmp_path: Path) -> Rig:
    return make_rig(tmp_path / "rig", "A")


def production(
    rig: Rig, facts: AdapterFacts = NO_FACTS, workspace: Any = _KEEP, ledger: Any = _KEEP
) -> Any:
    """Production evidence for the next attempt, from what is handed to ``authorize``."""
    context = AuthorizationContext(
        rig.inputs,
        rig.root,
        rig.clone,
        lambda: None,
        NOW,
        next_attempt_id(rig.request()),
        "production",
        facts,
        None,
        rig.workspace if workspace is _KEEP else workspace,
        rig.ledger if ledger is _KEEP else ledger,
    )
    return authorize(context)


def simulation(rig: Rig, **changes: Any) -> Any:
    """Simulation evidence for path A, as the executor would make it."""
    request = rig.request(**changes)
    context = AuthorizationContext(
        request.inputs,
        rig.root,
        rig.clone,
        lambda: rig.base,
        NOW,
        next_attempt_id(request),
        "simulation",
        AdapterFacts(app=APP),
        rig.anchoring(),
        rig.workspace,
        request.ledger,
        rig.quarantine,
        rig.source_log,
    )
    return authorize(context)


def check(evidence: Any, name: str) -> tuple[str, tuple[str, ...]]:
    found = next(c for c in evidence.checks if c.name == name)
    return found.status, found.reasons


def stop(rig: Rig) -> None:
    """A durable STOP: the workspace's latch is set, as the executor sets it."""
    tid = rig.transaction.transaction_id
    publication_attempts.latch(rig.workspace, ("owner_stop",), NOW, tid)
    assert publication_attempts.latched(rig.workspace)


def durable(rig: Rig) -> dict[str, bytes]:
    """The ledger, the latch chain and the receipts, byte for byte."""
    roots = (rig.ledger.root, rig.workspace / publication_attempts.LATCH_FOLDER)
    found = {str(p): p.read_bytes() for r in roots for p in sorted(r.rglob("*")) if p.is_file()}
    receipts = rig.workspace / "receipts"
    if receipts.exists():
        found |= {str(p): p.read_bytes() for p in sorted(receipts.rglob("*")) if p.is_file()}
    return found


def remote(rig: Rig) -> str:
    """What the disposable remote holds; production has no adapter that could change it."""
    return git(rig.bare, "rev-parse", "main")


def offered(rig: Rig, ledger: tuple[bytes, ...]) -> Rig:
    return dataclasses.replace(rig, inputs=rig.inputs._replace(ledger=ledger))


# --- STOP: the durable latch, never the caller's word --------------------------------------------


def test_a_durable_stop_denies_production_whatever_the_caller_reports(rig: Rig) -> None:
    stop(rig)
    events = publication_attempts.latch_events(rig.workspace)
    before, head = durable(rig), remote(rig)

    outcome = execute(rig.request(), Production())

    assert outcome.status == "denied"
    assert outcome.evidence is not None
    assert check(outcome.evidence, "stop_latch") == ("failed", ("stop_latch_set",))
    assert "stop_latch" in outcome.evidence.denied_by
    assert publication_attempts.latch_events(rig.workspace) == events  # no RESUME
    assert publication_attempts.latched(rig.workspace)
    assert durable(rig) == before
    assert remote(rig) == head


def test_authorize_in_production_reads_the_durable_latch_over_the_facts(rig_a: Rig) -> None:
    stop(rig_a)

    evidence = production(rig_a, AdapterFacts(latched=False))

    assert check(evidence, "stop_latch") == ("failed", ("stop_latch_set",))
    assert evidence.decision == "denied"


def test_a_caller_claiming_stop_still_denies(rig_a: Rig) -> None:
    evidence = production(rig_a, AdapterFacts(latched=True))

    assert check(evidence, "stop_latch") == ("failed", ("stop_latch_set",))
    assert not publication_attempts.latched(rig_a.workspace)


def test_an_unset_latch_on_an_unanchored_workspace_is_unavailable(rig: Rig) -> None:
    outcome = execute(rig.request(), Production())

    assert outcome.evidence is not None
    assert check(outcome.evidence, "stop_latch") == ("unavailable", (LATCH_PENDING,))
    assert "stop_latch" in outcome.evidence.denied_by


def test_no_workspace_is_unavailable_never_passed(rig_a: Rig) -> None:
    evidence = production(rig_a, workspace=None)

    assert check(evidence, "stop_latch") == ("unavailable", ("stop_latch_workspace_missing",))
    assert evidence.decision == "denied"


def test_a_broken_latch_chain_refuses_production_and_writes_nothing(rig: Rig) -> None:
    stop(rig)
    (event,) = sorted((rig.workspace / publication_attempts.LATCH_FOLDER).iterdir())
    event.write_bytes(event.read_bytes() + b" ")  # no longer its canonical bytes
    before, head = durable(rig), remote(rig)
    records = publication_attempts.records(rig.workspace, rig.transaction.transaction_id)

    with pytest.raises(ForarbeiderRefusedError) as raised:
        execute(rig.request(), Production())

    assert raised.value.detail == "stop_latch"
    assert durable(rig) == before
    assert publication_attempts.records(rig.workspace, rig.transaction.transaction_id) == records
    assert remote(rig) == head


# --- budget: the durable ledger, never the offered bytes -----------------------------------------


def test_a_valid_durable_reservation_is_unavailable_in_production(rig: Rig) -> None:
    before = durable(rig)

    outcome = execute(rig.request(), Production())

    assert outcome.evidence is not None
    assert check(outcome.evidence, "budget") == ("unavailable", (BUDGET_PENDING,))
    assert outcome.evidence.budget_state == "reserved"
    assert durable(rig) == before


def test_an_offered_reservation_the_durable_ledger_lacks_fails(rig_a: Rig) -> None:
    """The offered bytes hold this transaction's reservation; the durable ledger is empty."""
    outcome = execute(rig_a.request(ledger=empty_ledger(rig_a)), Production())

    assert outcome.evidence is not None
    status, reasons = check(outcome.evidence, "budget")
    assert status == "failed" and NOT_RESERVED in reasons


def test_forged_offered_bytes_are_not_read_at_all(rig_a: Rig) -> None:
    """Nothing offered, or garbage offered: the durable reservation is what the budget reads."""
    for forged in [(), (b"{}",)]:
        evidence = production(offered(rig_a, forged))

        assert check(evidence, "budget") == ("unavailable", (BUDGET_PENDING,))


def test_no_durable_ledger_fails_production(rig_a: Rig) -> None:
    outcome = execute(rig_a.request(ledger=None), Production())

    assert outcome.evidence is not None
    status, reasons = check(outcome.evidence, "budget")
    assert status == "failed"
    assert set(reasons) == {"ledger:durable_ledger_missing", NOT_RESERVED}


def test_a_corrupt_durable_ledger_fails_production(rig_a: Rig) -> None:
    (ledger_folder(rig_a) / "stray.json").write_bytes(b"{}")

    outcome = execute(rig_a.request(), Production())

    assert outcome.evidence is not None
    status, reasons = check(outcome.evidence, "budget")
    assert status == "failed" and "ledger:unreadable" in reasons


def test_an_unanchored_ledger_is_never_zero_usage(rig_a: Rig) -> None:
    nowhere = BudgetLedger(rig_a.tmp / "nowhere", "synthetic-ledger-nowhere")

    evidence = production(rig_a, ledger=nowhere)

    status, reasons = check(evidence, "budget")
    assert status == "failed" and NOT_RESERVED in reasons


def test_a_ledger_reserving_another_transaction_fails(rig_a: Rig) -> None:
    other = empty_ledger(rig_a)
    foreign = release(9)
    append_anchored(
        dataclasses.replace(rig_a, ledger=other), operation(foreign, ledger_id=other.ledger_id)
    )

    evidence = production(rig_a, ledger=other)

    status, reasons = check(evidence, "budget")
    assert status == "failed"
    assert NOT_RESERVED in reasons and f"ledger_settlement_pending:{foreign}" in reasons


def test_another_open_reservation_blocks_production_spending(rig_a: Rig) -> None:
    other = release(7)
    append_anchored(rig_a, operation(other))

    evidence = production(rig_a)

    status, reasons = check(evidence, "budget")
    assert status == "failed" and f"ledger_settlement_pending:{other}" in reasons


# --- production stays denied; AR5 unchanged ------------------------------------------------------


def test_valid_durable_state_leaves_production_denied_and_ar5_pending(rig: Rig) -> None:
    before, head = durable(rig), remote(rig)

    outcome = execute(rig.request(), Production())

    assert outcome.status == "denied"
    evidence = outcome.evidence
    assert evidence is not None and evidence.decision == "denied"
    for name, reasons in AR5_PENDING.items():
        assert check(evidence, name) == ("unavailable", reasons)
        assert name in evidence.denied_by
    assert {"stop_latch", "budget"} <= set(evidence.denied_by)
    assert not any(c.status == "passed" for c in evidence.checks if c.name in AR5_PENDING)
    assert durable(rig) == before
    assert remote(rig) == head
    states = publication_attempts.records(rig.workspace, rig.transaction.transaction_id)
    assert [r.state for r in states] == ["denied"]


# --- simulation unchanged -------------------------------------------------------------------------


def test_simulation_still_passes_stop_and_budget_from_durable_state(rig_a: Rig) -> None:
    evidence = simulation(rig_a)

    assert evidence.decision == "simulation_only", evidence.denied_by
    assert check(evidence, "stop_latch") == ("passed", ())
    assert check(evidence, "budget") == ("passed", ())


def test_simulation_still_denies_a_durable_stop(rig_a: Rig) -> None:
    stop(rig_a)

    evidence = simulation(rig_a)

    assert check(evidence, "stop_latch") == ("failed", ("stop_latch_set",))


def test_simulation_still_ignores_offered_bytes_beside_a_durable_ledger(rig_a: Rig) -> None:
    evidence = simulation(offered(rig_a, ()))

    assert check(evidence, "budget") == ("passed", ())


def test_simulation_without_a_durable_ledger_is_unchanged(rig_a: Rig) -> None:
    """AR5c's contract: the offered bytes, and the ledger anchor denies."""
    evidence = simulation(rig_a, ledger=None)

    assert check(evidence, "budget") == ("passed", ())
    assert check(evidence, "ar5_ledger_anchor") == ("failed", ("ledger_store_missing",))
    assert evidence.decision == "denied"
