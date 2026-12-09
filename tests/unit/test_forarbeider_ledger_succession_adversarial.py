"""M14 slice 2: forks, substitution, rollback, forged genesis and foreign limits (#738).

A forged successor here is written with the AR1b and AR5a primitives the
ledger tests use (append a file, anchor it), the way a writer that bypasses
``succeed`` would: the witness anchors whatever it is given, so only the
lineage, recomputed from the predecessor verified on its witness, can refuse it.
"""

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import publication_ledger
from lovspor.forarbeider.control_plane_anchor import anchor_pending
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_trust import LIMITS_NAMESPACE
from lovspor.forarbeider.publication_execute import execute
from lovspor.forarbeider.publication_ledger import BudgetLedger
from lovspor.forarbeider.publication_remote_recovery import recover
from lovspor.forarbeider.publication_sandbox import SimulatedCrash
from lovspor.forarbeider.publication_succession import succeed
from lovspor.forarbeider.release_contract_models import BudgetUsage
from lovspor.forarbeider.release_ledger import entry_bytes, plan_entry
from lovspor.forarbeider.release_ledger_models import (
    DayUsage,
    GenesisEntry,
    SealOperation,
    entry_from_json,
)
from lovspor.forarbeider.release_ledger_succession import genesis_of, plan_seal
from lovspor.forarbeider.release_limits import LimitsMaterial
from tests.unit.forarbeider_execution_support import NOW, Rig, make_rig
from tests.unit.forarbeider_release_control_support import limits, signed_by
from tests.unit.forarbeider_succession_support import (
    LATER,
    SUCCESSOR,
    checked_status,
    evidence_of,
    new_material,
    newcomer,
    on_successor,
    operations_of,
    record_on,
    renewed,
    status_of,
    stored,
    succeeded,
    successor_of,
)
from tests.unit.test_forarbeider_withheld_accounting import endpoint, sim

pytestmark = [
    pytest.mark.filterwarnings("ignore::DeprecationWarning"),
    pytest.mark.usefixtures("pre_mutation_recheck_passes"),
]


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return make_rig(tmp_path / "a", "A")


def refused(action: Any) -> str:
    with pytest.raises(ForarbeiderRefusedError) as raised:
        action()
    return raised.value.detail


def forge(rig: Rig, ledger: BudgetLedger, genesis: GenesisEntry, initialize: bool = True) -> None:
    """A writer bypassing ``succeed``: the genesis appended and anchored as given."""
    repository = rig.inputs.settings.repository
    if initialize:
        publication_ledger.initialize_ledger(ledger, rig.anchoring(), repository)
    publication_ledger.append_entry(ledger, entry_bytes(genesis))
    authority = publication_ledger.ledger_authority(ledger, rig.anchoring())
    assert (
        anchor_pending(publication_ledger.query(ledger, repository), authority).status == "verified"
    )


def expected(rig: Rig) -> GenesisEntry:
    found = genesis_of(stored(rig.ledger))
    assert isinstance(found, GenesisEntry), found
    return found


def halted_everywhere(rig: Rig, ledger: BudgetLedger, material: LimitsMaterial, why: str) -> None:
    """No reader trusts ``ledger``: neither a reservation nor the budget check."""
    evidence = evidence_of(rig, material)
    assert why in refused(lambda: record_on(rig, ledger, newcomer(ledger), evidence))
    request = on_successor(rig, material, ledger=ledger)
    found = publication_ledger.anchor_reasons(
        ledger, request.anchoring, rig.inputs.settings.repository
    )
    assert any(why in reason for reason in found), found


def interrupted_after_the_successor_scope(
    rig: Rig, material: LimitsMaterial, monkeypatch: Any
) -> None:
    """A succession that crashed after anchoring the empty successor, before its genesis."""
    real = publication_ledger.append_entry
    calls: list[int] = []

    def crash_second(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) == 2:
            raise SimulatedCrash
        return real(*args, **kwargs)

    with monkeypatch.context() as patched:
        patched.setattr(publication_ledger, "append_entry", crash_second)
        with pytest.raises(SimulatedCrash):
            succeeded(rig, material)
    assert operations_of(successor_of(rig)) == []
    assert status_of(rig, successor_of(rig)) == "verified"


# --- forks -----------------------------------------------------------------------------------


def test_a_second_succession_of_a_sealed_ledger_is_refused(rig: Rig) -> None:
    material = new_material(rig)
    succeeded(rig, material)

    detail = refused(lambda: succeeded(rig, material, name="synthetic-ledger-fork"))

    assert detail == "succession:ledger_sealed_for_another_successor"
    assert operations_of(successor_of(rig, "synthetic-ledger-fork")) == []


def test_a_forged_second_successor_is_a_fork(rig: Rig) -> None:
    material = new_material(rig)
    succeeded(rig, material)
    fork = successor_of(rig, "synthetic-ledger-fork")
    forge(rig, fork, expected(rig).model_copy(update={"ledger_id": fork.ledger_id}))

    assert status_of(rig, fork) == "verified"  # the witness anchored it
    assert checked_status(rig, fork) == "ledger_lineage_fork"
    halted_everywhere(rig, fork, material, "ledger_lineage_fork")


# --- an inconsistent genesis -----------------------------------------------------------------


@pytest.mark.parametrize(
    "tamper",
    [
        {"reservations": ()},
        {"predecessor_head_sha256": "0" * 64},
        {"predecessor_limits_sha256": "1" * 64},
        {"predecessor_ledger_id": "synthetic-ledger-other"},
        {"recorded_at": LATER + timedelta(hours=1)},
        {
            "usage": (
                DayUsage(
                    day=NOW.date(),
                    committed=BudgetUsage(documents=0, files=0, bytes=0, commits=0),
                    consumed=BudgetUsage(documents=0, files=0, bytes=0, commits=0),
                ),
            )
        },
    ],
)
def test_a_genesis_that_is_not_the_recomputed_one_is_refused(
    rig: Rig, tamper: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    material = new_material(rig)
    interrupted_after_the_successor_scope(rig, material, monkeypatch)
    successor = successor_of(rig)
    forge(rig, successor, expected(rig).model_copy(update=tamper), initialize=False)

    assert status_of(rig, successor) == "verified"
    assert checked_status(rig, successor).startswith("ledger_lineage_")
    halted_everywhere(rig, successor, material, "ledger_lineage_")
    assert "successor_genesis_mismatch" in refused(lambda: succeeded(rig, material))


def test_a_genesis_dropping_settled_usage_and_closed_releases_is_refused(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    github = endpoint(rig)
    assert execute(rig.request(), sim(github)).status == "published"
    assert recover(rig.request(), sim(github, LATER)).settlement.status == "settled"  # type: ignore[union-attr]
    material = new_material(rig, max_commits_per_day=1)
    interrupted_after_the_successor_scope(rig, material, monkeypatch)
    successor = successor_of(rig)
    honest = expected(rig)
    assert honest.usage and honest.closed
    forge(rig, successor, honest.model_copy(update={"usage": (), "closed": ()}), initialize=False)

    assert checked_status(rig, successor) == "ledger_lineage_genesis_mismatch"
    halted_everywhere(rig, successor, material, "ledger_lineage_genesis_mismatch")


def test_an_unsealed_predecessor_names_no_successor(rig: Rig) -> None:
    material = new_material(rig)
    successor = successor_of(rig)
    sealed_elsewhere = genesis_of(stored(rig.ledger))
    assert sealed_elsewhere == ("ledger_not_sealed",)
    forged = GenesisEntry(
        ledger_id=SUCCESSOR,
        day=LATER.date(),
        recorded_at=LATER,
        limits_sha256=evidence_of(rig, material).limits_sha256 or "",
        predecessor_ledger_id=rig.ledger.ledger_id,
        predecessor_head_sha256="2" * 64,
        predecessor_limits_sha256=evidence_of(rig, rig.inputs.limits).limits_sha256 or "",
        reservations=(),
        usage=(),
        closed=(),
        withheld_unresolved=(),
    )
    forge(rig, successor, forged)

    assert checked_status(rig, successor) == "ledger_lineage_predecessor:ledger_not_sealed"
    halted_everywhere(rig, successor, material, "ledger_lineage_predecessor")


# --- the predecessor rolled back or substituted ----------------------------------------------


def test_a_rolled_back_predecessor_refuses_its_successor(rig: Rig) -> None:
    material = new_material(rig)
    succeeded(rig, material)
    seal_file = sorted((rig.ledger.root / rig.ledger.ledger_id).glob("*.json"))[-1]
    seal_file.unlink()

    assert status_of(rig, rig.ledger) == "local_rolled_back"
    assert checked_status(rig, successor_of(rig)) == "ledger_lineage_predecessor:local_rolled_back"
    halted_everywhere(
        rig, successor_of(rig), material, "ledger_lineage_predecessor:local_rolled_back"
    )


def test_a_substituted_predecessor_refuses_its_successor(rig: Rig) -> None:
    """Another canonical, linked, sealed chain in its place: the witness holds another head."""
    material = new_material(rig)
    succeeded(rig, material)
    old = evidence_of(rig, rig.inputs.limits)
    original = entry_from_json(stored(rig.ledger)[0])
    smaller = original.amounts.model_copy(update={"bytes": original.amounts.bytes - 1})
    reserve = plan_entry((), original.model_copy(update={"amounts": smaller}), old).entry
    assert reserve is not None
    seal = entry_from_json(stored(rig.ledger)[1])
    resealed = plan_seal(
        (entry_bytes(reserve),),
        SealOperation.model_validate(seal.model_dump(include=set(SealOperation.model_fields))),
    ).entry
    assert resealed is not None
    folder = rig.ledger.root / rig.ledger.ledger_id
    (folder / "000001.json").write_bytes(entry_bytes(reserve))
    (folder / "000002.json").write_bytes(entry_bytes(resealed))

    assert status_of(rig, rig.ledger) == "diverged"
    assert checked_status(rig, successor_of(rig)) == "ledger_lineage_predecessor:diverged"
    halted_everywhere(rig, successor_of(rig), material, "ledger_lineage_predecessor:diverged")


def test_a_predecessor_removed_altogether_refuses_its_successor(rig: Rig) -> None:
    material = new_material(rig)
    succeeded(rig, material)
    for item in (rig.ledger.root / rig.ledger.ledger_id).glob("*.json"):
        item.unlink()

    assert checked_status(rig, successor_of(rig)) == "ledger_lineage_predecessor:local_rolled_back"


def test_a_rolled_back_successor_genesis_is_refused(rig: Rig) -> None:
    material = new_material(rig)
    succeeded(rig, material)
    (rig.ledger.root / SUCCESSOR / "000001.json").unlink()

    assert checked_status(rig, successor_of(rig)) == "local_rolled_back"
    assert "succession:successor_local_rolled_back" in refused(lambda: succeeded(rig, material))


# --- the authority: the new limits -----------------------------------------------------------


@pytest.mark.parametrize("signer", ["bot", "stranger"])
def test_limits_not_signed_by_the_owner_are_refused(rig: Rig, signer: str) -> None:
    material = new_material(rig, key=getattr(rig, signer))
    before = stored(rig.ledger)

    detail = refused(lambda: succeeded(rig, material))

    assert detail.startswith("succession:limits_unverified")
    assert stored(rig.ledger) == before
    assert operations_of(successor_of(rig)) == []


def test_expired_new_limits_are_refused(rig: Rig) -> None:
    record = limits(limits_id="synthetic-limits-2", valid_until=NOW + timedelta(seconds=30))
    material = LimitsMaterial(records=(signed_by(record, rig.owner, LIMITS_NAMESPACE),))

    detail = refused(lambda: succeeded(rig, material, at=NOW + timedelta(minutes=5)))

    assert detail.startswith("succession:limits_unverified")
    assert operations_of(rig.ledger) == ["reserve"]


def test_the_same_limits_are_not_a_succession(rig: Rig) -> None:
    detail = refused(lambda: succeeded(rig, rig.inputs.limits))

    assert detail == "succession:ledger:succession_limits_unchanged"
    assert operations_of(rig.ledger) == ["reserve"]


def test_a_successor_already_in_use_is_never_sealed_into(rig: Rig) -> None:
    material = new_material(rig)
    successor = successor_of(rig)
    publication_ledger.initialize_ledger(successor, rig.anchoring(), rig.inputs.settings.repository)
    record_on(rig, successor, newcomer(successor), evidence_of(rig, material))

    detail = refused(lambda: succeeded(rig, material))

    assert detail == "succession:successor_not_fresh:verified"
    assert operations_of(rig.ledger) == ["reserve"]


@pytest.mark.parametrize("name", ["synthetic-ledger", "Not-An-Id", "ab"])
def test_an_invalid_successor_id_is_refused(rig: Rig, name: str) -> None:
    assert refused(lambda: succeeded(rig, new_material(rig), name=name)) == (
        "succession:successor_id_invalid"
    )
    assert operations_of(rig.ledger) == ["reserve"]


def test_a_successor_read_on_another_witness_has_no_lineage(rig: Rig, tmp_path: Path) -> None:
    material = new_material(rig)
    succeeded(rig, material)
    other = make_rig(tmp_path / "other", "A")
    moved = BudgetLedger(rig.ledger.root, SUCCESSOR, other.witness)
    authority = publication_ledger.ledger_authority(moved, rig.anchoring())

    status = publication_ledger.checked(moved, authority, rig.inputs.settings.repository)[2]

    assert status != "verified"


def test_succession_needs_the_ledger_and_its_witness(rig: Rig) -> None:
    material = new_material(rig)

    assert refused(lambda: succeed(renewed(rig, material, ledger=None), SUCCESSOR, LATER)) == (
        "ledger_store_missing"
    )
    assert refused(lambda: succeed(renewed(rig, material, anchoring=None), SUCCESSOR, LATER)) == (
        "anchor_authority_missing"
    )
