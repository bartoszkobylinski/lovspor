"""M14 slice 2: a budget ledger's succession under new owner-signed limits (#738).

The rig's ledger holds one open reservation. New limits the owner signs seal it
and open a successor whose genesis carries its books over exactly. These tests
read both ledgers only through the supported interfaces and the witness.
"""

from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import publication_ledger
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_trust import POLICY_NAMESPACE
from lovspor.forarbeider.publication_cancel import cancel_reservation
from lovspor.forarbeider.publication_execute import execute
from lovspor.forarbeider.publication_remote_recovery import recover
from lovspor.forarbeider.publication_succession import succeed
from lovspor.forarbeider.release_ledger import entry_bytes, plan_entry
from lovspor.forarbeider.release_ledger_models import GenesisEntry, SealEntry, entry_from_json
from lovspor.forarbeider.release_limits import LimitsMaterial
from tests.unit.forarbeider_authorization_support import revocation
from tests.unit.forarbeider_execution_support import NOW, Rig, batch_usage, make_rig
from tests.unit.forarbeider_release_control_support import signed_by
from tests.unit.forarbeider_succession_support import (
    LATER,
    SUCCESSOR,
    books,
    checked_status,
    evidence_of,
    new_material,
    newcomer,
    on_successor,
    operations_of,
    record_on,
    status_of,
    stored,
    succeeded,
    successor_of,
)
from tests.unit.test_forarbeider_publication_stop_resume import check, stopped
from tests.unit.test_forarbeider_reservation_cancellation import environment_of
from tests.unit.test_forarbeider_reservation_cancellation import instruction as cancellation
from tests.unit.test_forarbeider_withheld_accounting import (
    account,
    endpoint,
    instruction,
    signed,
    sim,
    withheld,
)

#: AR7c-6: these tests need a send; the pre-mutation recheck is the gate file's subject.
pytestmark = [
    pytest.mark.filterwarnings("ignore::DeprecationWarning"),
    pytest.mark.usefixtures("pre_mutation_recheck_passes"),
]


def refused(action: Any) -> str:
    with pytest.raises(ForarbeiderRefusedError) as raised:
        action()
    return raised.value.detail


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return make_rig(tmp_path / "a", "A")


def test_succession_seals_the_predecessor_and_opens_the_successor(rig: Rig) -> None:
    material = new_material(rig, max_commits_per_day=2)
    reservation = stored(rig.ledger)[0]
    old = evidence_of(rig, rig.inputs.limits)

    outcome = succeeded(rig, material)

    successor = successor_of(rig)
    assert outcome.status == "succeeded"
    assert operations_of(rig.ledger) == ["reserve", "seal"]
    assert operations_of(successor) == ["genesis"]
    assert status_of(rig, rig.ledger) == status_of(rig, successor) == "verified"
    assert checked_status(rig, successor) == "verified"
    seal, genesis = outcome.seal, outcome.genesis
    assert isinstance(entry_from_json(stored(rig.ledger)[-1]), SealEntry)
    assert seal.limits_sha256 == old.limits_sha256
    assert seal.successor_limits_sha256 == evidence_of(rig, material).limits_sha256
    assert seal.successor_ledger_id == SUCCESSOR
    assert isinstance(genesis, GenesisEntry) and entry_bytes(genesis) == stored(successor)[0]
    assert genesis.predecessor_head_sha256 == sha256(stored(rig.ledger)[-1]).hexdigest()
    assert genesis.predecessor_limits_sha256 == old.limits_sha256
    assert [entry_bytes(r) for r in genesis.reservations] == [reservation]
    assert genesis.reservations[0].amounts == batch_usage(rig.transaction)
    assert genesis.recorded_at == seal.recorded_at
    assert publication_ledger.outstanding(stored(successor), None) == (
        rig.transaction.transaction_id,
    )
    assert genesis.recorded_at > NOW


def test_a_retry_of_a_completed_succession_writes_nothing(rig: Rig) -> None:
    material = new_material(rig)
    first = succeeded(rig, material)
    before = (stored(rig.ledger), stored(successor_of(rig)))

    again = succeeded(rig, material, at=LATER + timedelta(hours=1))

    assert again.status == "already_succeeded"
    assert (again.seal, again.genesis) == (first.seal, first.genesis)
    assert (stored(rig.ledger), stored(successor_of(rig))) == before


# --- a sealed predecessor never spends -----------------------------------------------------------


def test_a_sealed_predecessor_never_authorizes_spending(rig: Rig) -> None:
    github = endpoint(rig)
    succeeded(rig, new_material(rig))
    old = evidence_of(rig, rig.inputs.limits)

    found = books(stored(rig.ledger), old, rig.transaction.transaction_id)
    reserved = refused(lambda: publication_ledger.reserve(rig.request(), LATER))
    outcome = execute(rig.request(), sim(github, LATER))

    assert found.status == "invalid" and "ledger_sealed" in found.reasons
    assert "ledger_sealed" in reserved
    assert outcome.status == "denied"
    assert github.calls == []
    assert operations_of(rig.ledger) == ["reserve", "seal"]


def test_nothing_is_recorded_after_a_seal_even_under_the_old_limits(rig: Rig) -> None:
    succeeded(rig, new_material(rig))
    old = evidence_of(rig, rig.inputs.limits)

    durable = refused(lambda: record_on(rig, rig.ledger, newcomer(rig.ledger), old))
    planned = plan_entry(stored(rig.ledger), newcomer(rig.ledger), old)

    assert durable.startswith("ledger:")
    assert planned.outcome == "refused" and "ledger_sealed" in planned.reasons
    assert operations_of(rig.ledger) == ["reserve", "seal"]


# --- the successor carries the books exactly -----------------------------------------------------


def test_an_open_reservation_keeps_its_identity_and_accounting_in_the_successor(
    rig: Rig,
) -> None:
    material = new_material(rig)
    original = stored(rig.ledger)[0]
    succeeded(rig, material)
    successor = successor_of(rig)
    tid = rig.transaction.transaction_id

    found = books(stored(successor), evidence_of(rig, material), tid)
    retried = publication_ledger.reserve(on_successor(rig, material), LATER)
    other = refused(
        lambda: record_on(rig, successor, newcomer(successor), evidence_of(rig, material))
    )

    assert found.status == "verified", found.reasons
    assert found.release_state == "reserved"
    assert found.release_reserved == batch_usage(rig.transaction)
    assert found.reserved == batch_usage(rig.transaction)
    assert retried.status == "already_applied"
    assert entry_bytes(retried.entry) == original
    assert f"ledger_reservation_open:{tid}" in other
    assert operations_of(successor) == ["genesis"]


def test_lower_replacement_limits_never_free_carried_usage(rig: Rig) -> None:
    github = endpoint(rig)
    assert execute(rig.request(), sim(github)).status == "published"
    settled = recover(rig.request(), sim(github, LATER))
    assert settled.settlement is not None and settled.settlement.status == "settled"
    material = new_material(rig, max_commits_per_day=1)
    evidence = evidence_of(rig, material)
    usage = batch_usage(rig.transaction)
    succeeded(rig, material)
    successor = successor_of(rig)
    fresh = successor_of(rig, "synthetic-ledger-fresh")
    publication_ledger.initialize_ledger(fresh, rig.anchoring(), rig.inputs.settings.repository)

    found = books(stored(successor), evidence, rig.transaction.transaction_id)
    detail = refused(lambda: record_on(rig, successor, newcomer(successor), evidence))
    elsewhere = record_on(rig, fresh, newcomer(fresh), evidence)

    assert found.status == "verified", found.reasons
    assert found.committed == usage and found.release_state == "settled"
    assert "budget_commits_exceeded" in detail
    assert (
        elsewhere.status == "appended"
    )  # the same spend on an empty ledger: only the carry refuses
    assert operations_of(successor) == ["genesis"]


def test_a_closed_release_is_never_reopened_in_the_successor(rig: Rig) -> None:
    github = endpoint(rig)
    assert execute(rig.request(), sim(github)).status == "published"
    assert recover(rig.request(), sim(github, LATER)).settlement.status == "settled"  # type: ignore[union-attr]
    material = new_material(rig)
    outcome = succeeded(rig, material)
    tid = rig.transaction.transaction_id

    detail = refused(lambda: publication_ledger.reserve(on_successor(rig, material), LATER))

    assert [(c.release_id, c.state) for c in outcome.genesis.closed] == [(tid, "settled")]
    assert outcome.genesis.reservations == ()
    assert "ledger_reservation_after_commit" in detail


def test_an_unresolved_withheld_release_keeps_the_successor_halted(rig: Rig) -> None:
    elsewhere, _ = withheld(rig)
    assert account(rig, elsewhere, signed(rig, instruction(rig, elsewhere))).status == "consumed"
    material = new_material(rig)
    tid = rig.transaction.transaction_id

    outcome = succeeded(rig, material, at=LATER + timedelta(minutes=1))
    successor = successor_of(rig)
    found = books(stored(successor), evidence_of(rig, material), tid)
    detail = refused(
        lambda: record_on(rig, successor, newcomer(successor), evidence_of(rig, material))
    )

    assert outcome.genesis.withheld_unresolved == (tid,)
    assert publication_ledger.withheld_unresolved(stored(successor)) == (tid,)
    assert found.release_state == "consumed" and found.consumed == batch_usage(rig.transaction)
    assert f"ledger_withheld_unresolved:{tid}" in detail
    assert f"ledger_withheld_unresolved:{tid}" in publication_ledger.reservation_reasons(
        on_successor(rig, material), LATER
    )


def test_a_withheld_reservation_carried_over_is_consumed_in_the_successor(rig: Rig) -> None:
    elsewhere, _ = withheld(rig)
    material = new_material(rig)
    original = stored(rig.ledger)[0]
    succeeded(rig, material)
    successor = successor_of(rig)
    head = sha256(stored(successor)[-1]).hexdigest()
    order = instruction(rig, elsewhere, ledger_id=SUCCESSOR, ledger_head_sha256=head)
    assert order.reservation_sha256 == sha256(original).hexdigest()

    outcome = account(
        rig,
        elsewhere,
        signed(rig, order),
        ledger=successor,
        inputs=rig.inputs._replace(limits=material),
    )

    assert outcome.status == "consumed"
    assert outcome.entry.ledger_id == SUCCESSOR
    assert operations_of(successor) == ["genesis", "consume"]
    assert operations_of(rig.ledger) == ["reserve", "seal"]
    assert publication_ledger.withheld_unresolved(stored(successor)) == (
        rig.transaction.transaction_id,
    )
    assert checked_status(rig, successor) == "verified"


def test_a_published_reservation_carried_over_settles_in_the_successor(rig: Rig) -> None:
    github = endpoint(rig)
    assert execute(rig.request(), sim(github)).status == "published"
    material = new_material(rig)
    succeeded(rig, material)
    successor = successor_of(rig)

    outcome = recover(on_successor(rig, material), sim(github, LATER))

    assert outcome.settlement is not None and outcome.settlement.status == "settled"
    assert operations_of(successor) == ["genesis", "commit"]
    found = books(stored(successor), evidence_of(rig, material), rig.transaction.transaction_id)
    assert found.release_state == "settled" and found.committed == batch_usage(rig.transaction)


def test_an_abandoned_reservation_carried_over_is_cancelled_in_the_successor(rig: Rig) -> None:
    material = new_material(rig)
    before = cancellation(rig)
    succeeded(rig, material)
    successor = successor_of(rig)
    order = before.model_copy(
        update={
            "ledger_id": SUCCESSOR,
            "ledger_head_sha256": sha256(stored(successor)[-1]).hexdigest(),
        }
    )
    environment = environment_of(rig, LATER + timedelta(minutes=1))

    outcome = cancel_reservation(on_successor(rig, material), signed(rig, order), environment)

    assert outcome.status == "cancelled"
    assert operations_of(successor) == ["genesis", "cancel"]
    assert publication_ledger.outstanding(stored(successor), None) == ()


def test_a_stop_recorded_before_the_succession_binds_the_successor(rig: Rig) -> None:
    github = endpoint(rig)
    _, _, stopped_request = stopped(rig)
    material = new_material(rig)
    succeeded(rig, material)

    outcome = execute(
        stopped_request._replace(
            ledger=successor_of(rig), inputs=stopped_request.inputs._replace(limits=material)
        ),
        sim(github, LATER),
    )

    assert outcome.status == "denied"
    assert check(outcome, "stop_control")
    assert github.calls == []


def test_two_successions_carry_the_books_through_both(rig: Rig) -> None:
    github = endpoint(rig)
    assert execute(rig.request(), sim(github)).status == "published"
    first = new_material(rig)
    succeeded(rig, first)
    middle = successor_of(rig)
    second = new_material(rig, max_files_per_day=150)
    then = LATER + timedelta(minutes=2)

    outcome = succeed(on_successor(rig, second), "synthetic-ledger-third", then)

    third = successor_of(rig, "synthetic-ledger-third")
    assert outcome.status == "succeeded"
    assert operations_of(middle) == ["genesis", "seal"]
    assert entry_bytes(outcome.genesis.reservations[0]) == stored(rig.ledger)[0]
    assert checked_status(rig, third) == "verified"
    settled = recover(
        rig.request(ledger=third, inputs=rig.inputs._replace(limits=second)), sim(github, then)
    )
    assert settled.settlement is not None and settled.settlement.status == "settled"
    assert operations_of(third) == ["genesis", "commit"]


def test_revoked_limits_with_a_withheld_reservation_resolve_by_succession_then_consume(
    rig: Rig,
) -> None:
    """The old limits are revoked: nothing closes on the old ledger; the successor accounts it."""
    elsewhere, _ = withheld(rig)
    withdrawn = signed_by(revocation("synthetic-limits-1"), rig.owner, POLICY_NAMESPACE)
    revoked_old = LimitsMaterial(records=rig.inputs.limits.records, revocations=(withdrawn,))
    renewed_material = new_material(rig)
    material = LimitsMaterial(records=renewed_material.records, revocations=(withdrawn,))
    assert "limits_revoked" in evidence_of(rig, revoked_old).reasons
    old_order = signed(rig, instruction(rig, elsewhere))

    on_old = refused(
        lambda: account(rig, elsewhere, old_order, inputs=rig.inputs._replace(limits=revoked_old))
    )
    succeeded(rig, material)
    successor = successor_of(rig)
    head = sha256(stored(successor)[-1]).hexdigest()
    order = instruction(rig, elsewhere, ledger_id=SUCCESSOR, ledger_head_sha256=head)
    outcome = account(
        rig,
        elsewhere,
        signed(rig, order),
        ledger=successor,
        inputs=rig.inputs._replace(limits=material),
    )

    assert "limits_unverified" in on_old
    assert operations_of(rig.ledger) == ["reserve", "seal"]
    assert outcome.status == "consumed"
    assert operations_of(successor) == ["genesis", "consume"]
