"""M14 slice 2: the seal and genesis entries, their replay and the witness contract (#738).

Pure functions only: the models, ``verify_ledger``/``plan_entry`` over a sealed
chain and over a chain opened by a genesis, ``plan_seal``, ``genesis_of``,
``lineage_reasons`` and the witness's view of the new entries (opaque digests).
"""

from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from lovspor.forarbeider import policy_trust, witness_log_registry
from lovspor.forarbeider.control_plane_chains import ledger_chain
from lovspor.forarbeider.policy_trust import load_trust_root
from lovspor.forarbeider.publication_ledger import BudgetLedger
from lovspor.forarbeider.release_ledger import entry_bytes, plan_entry
from lovspor.forarbeider.release_ledger_models import (
    ClosedRelease,
    GenesisEntry,
    LedgerEntry,
    SealEntry,
    SealOperation,
    entry_from_json,
)
from lovspor.forarbeider.release_ledger_succession import (
    genesis_of,
    lineage_reasons,
    plan_seal,
    withheld_releases,
)
from tests.unit.forarbeider_execution_support import NOW, Rig, make_rig
from tests.unit.forarbeider_succession_support import (
    LATER,
    NEWCOMER,
    SUCCESSOR,
    books,
    evidence_of,
    new_material,
    newcomer,
)

pytestmark = [pytest.mark.filterwarnings("ignore::DeprecationWarning")]


class Chains:
    """The rig's one-reservation ledger, sealed for a successor, and that successor's genesis."""

    def __init__(self, rig: Rig) -> None:
        self.old = evidence_of(rig, rig.inputs.limits)
        self.new = evidence_of(rig, new_material(rig, max_commits_per_day=1))
        self.reserve = rig.inputs.ledger[0]
        planned = plan_seal(rig.inputs.ledger, self.seal_operation())
        assert planned.entry is not None, planned.reasons
        self.seal = entry_bytes(planned.entry)
        self.predecessor = (self.reserve, self.seal)
        found = genesis_of(self.predecessor)
        assert isinstance(found, GenesisEntry), found
        self.genesis = found
        self.successor = (entry_bytes(found),)
        self.release = rig.transaction.transaction_id

    def seal_operation(self, **changes: Any) -> SealOperation:
        fields: dict[str, Any] = {
            "ledger_id": entry_from_json(self.reserve).ledger_id,
            "day": LATER.date(),
            "recorded_at": LATER,
            "successor_ledger_id": SUCCESSOR,
            "successor_limits_sha256": self.new.limits_sha256,
        }
        return SealOperation.model_validate(fields | changes)


@pytest.fixture(scope="module")
def chains(tmp_path_factory: pytest.TempPathFactory) -> Chains:
    """Built once; the rig's engine build is put back at once, so it leaks into no other module.

    ``make_rig`` installs its build in module globals and the per-test restore
    in ``conftest`` would hold that build as the shipped one, since a module
    fixture is set up before it; every test here works on bytes alone.
    """
    shipped = (
        witness_log_registry._DIRECTORY,
        witness_log_registry.ENGINE_LOG_REGISTRY_SHA256,
        policy_trust.ENGINE_TRUST_ROOT_SHA256,
    )
    built = Chains(make_rig(Path(tmp_path_factory.mktemp("succession")) / "a", "A"))
    witness_log_registry._DIRECTORY = shipped[0]  # type: ignore[misc]
    witness_log_registry.ENGINE_LOG_REGISTRY_SHA256 = shipped[1]
    policy_trust.ENGINE_TRUST_ROOT_SHA256 = shipped[2]
    return built


def test_the_chains_leave_the_shipped_engine_build_in_place(chains: Chains) -> None:
    assert load_trust_root().origin == "engine_pinned"


# --- the models ------------------------------------------------------------------------------


def test_the_seal_binds_the_chains_limits_and_names_one_successor(chains: Chains) -> None:
    seal = entry_from_json(chains.seal)

    assert isinstance(seal, SealEntry) and seal.schema_version == 2
    assert seal.limits_sha256 == chains.old.limits_sha256
    assert seal.successor_limits_sha256 == chains.new.limits_sha256
    assert seal.sequence == 2 and seal.previous_sha256 == sha256(chains.reserve).hexdigest()


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"successor_ledger_id": "synthetic-ledger"}, "its own successor"),
        ({"day": (LATER + timedelta(days=1)).date()}, "before its day"),
    ],
)
def test_a_seal_operation_that_names_nothing_new_is_invalid(
    chains: Chains, change: dict[str, Any], why: str
) -> None:
    with pytest.raises(ValidationError, match=why):
        chains.seal_operation(**change)


def test_a_seal_never_opens_a_ledger_nor_keeps_the_limits(chains: Chains) -> None:
    data = entry_from_json(chains.seal).model_dump(mode="json")
    with pytest.raises(ValidationError):
        SealEntry.model_validate(data | {"sequence": 1, "previous_sha256": None})
    with pytest.raises(ValidationError, match="successor's differ"):
        SealEntry.model_validate(data | {"successor_limits_sha256": data["limits_sha256"]})


def test_the_genesis_carries_the_original_v1_reservation_bytes(chains: Chains) -> None:
    carried = chains.genesis.reservations

    assert [entry_bytes(entry) for entry in carried] == [chains.reserve]
    assert carried[0].schema_version == 1 and carried[0].ledger_id != SUCCESSOR
    assert chains.genesis.predecessor_head_sha256 == sha256(chains.seal).hexdigest()
    assert chains.genesis.limits_sha256 == chains.new.limits_sha256


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"closed": "overlap"}, "either open or closed"),
        ({"withheld_unresolved": ("e" * 64,)}, "consumed one"),
        ({"usage": "duplicate"}, "once each"),
        ({"predecessor_ledger_id": SUCCESSOR}, "its own predecessor"),
        ({"limits_sha256": "same"}, "other limits"),
        ({"reservations": "a commit"}, "only reservations"),
    ],
)
def test_an_inconsistent_genesis_is_invalid(
    chains: Chains, change: dict[str, Any], why: str
) -> None:
    data = chains.genesis.model_dump(mode="json")
    key, value = next(iter(change.items()))
    reserved = data["reservations"][0]
    special = {
        "overlap": [{"release_id": reserved["release_id"], "state": "settled"}],
        "duplicate": [_day(), _day()],
        "same": data["predecessor_limits_sha256"],
        "a commit": [reserved | {"operation": "commit"}],
    }
    with pytest.raises(ValidationError, match=why):
        GenesisEntry.model_validate(data | {key: special.get(value, value)})  # type: ignore[call-overload]


def _day() -> dict[str, Any]:
    zero = {"documents": 0, "files": 0, "bytes": 0, "commits": 0}
    return {"day": NOW.date().isoformat(), "committed": zero, "consumed": zero}


@pytest.mark.parametrize("field", ["reservations", "closed", "usage", "withheld_unresolved"])
@pytest.mark.parametrize("order", ["duplicate", "descending"])
def test_genesis_rejects_duplicate_or_unsorted_carry(
    chains: Chains, field: str, order: str
) -> None:
    data = chains.genesis.model_dump(mode="json")
    low, high = "1" * 64, "2" * 64
    reservation = data["reservations"][0]
    values: dict[str, list[Any]] = {
        "reservations": [reservation | {"release_id": low}, reservation | {"release_id": high}],
        "closed": [
            {"release_id": low, "state": "consumed"},
            {"release_id": high, "state": "consumed"},
        ],
        "usage": [_day(), _day() | {"day": (NOW.date() + timedelta(days=1)).isoformat()}],
        "withheld_unresolved": [low, high],
    }
    if field == "withheld_unresolved":
        data["closed"] = values["closed"]
    if field == "closed":
        data["reservations"] = []
    pair = values[field]
    data[field] = [pair[0], pair[0]] if order == "duplicate" else list(reversed(pair))

    with pytest.raises(ValidationError, match="sorted and once each"):
        GenesisEntry.model_validate(data)


def test_an_unknown_v2_operation_is_malformed_not_misread() -> None:
    with pytest.raises(ValueError):
        entry_from_json(b'{"schema_version":2,"operation":"reset"}')


def test_a_v1_entry_cannot_carry_a_seal(chains: Chains) -> None:
    data = entry_from_json(chains.reserve).model_dump(mode="json")
    with pytest.raises(ValidationError):
        LedgerEntry.model_validate(data | {"operation": "seal"})


# --- replay ----------------------------------------------------------------------------------


def test_a_sealed_chain_is_never_verified_evidence_nor_plans_anything(chains: Chains) -> None:
    found = books(chains.predecessor, chains.old, chains.release)
    planned = plan_entry(chains.predecessor, newcomer_on(chains, "synthetic-ledger"), chains.old)

    assert found.status == "invalid" and found.reasons == ("ledger_sealed",)
    assert planned.outcome == "refused" and "ledger_sealed" in planned.reasons


def newcomer_on(chains: Chains, ledger_id: str) -> Any:
    return newcomer(BudgetLedger(Path("unused"), ledger_id))


def test_an_entry_after_a_seal_is_refused_on_replay(chains: Chains) -> None:
    sealed = entry_from_json(chains.seal)
    reservation = entry_from_json(chains.reserve)
    after = reservation.model_copy(
        update={
            "sequence": 3,
            "previous_sha256": sha256(chains.seal).hexdigest(),
            "release_id": NEWCOMER,
            "recorded_at": sealed.recorded_at,
        }
    )
    found = books((*chains.predecessor, entry_bytes(after)), chains.old, chains.release)

    assert "ledger_entry_after_seal" in found.reasons


def test_a_seal_binding_other_limits_than_the_chain_is_refused(chains: Chains) -> None:
    other = entry_from_json(chains.seal).model_copy(update={"limits_sha256": "3" * 64})

    planned = plan_seal(chains.predecessor[:1], chains.seal_operation())
    found = books((chains.reserve, entry_bytes(other)), chains.old, chains.release)

    assert planned.entry is not None and entry_bytes(planned.entry) == chains.seal
    assert "ledger_limits_inconsistent" in found.reasons


@pytest.mark.parametrize(
    ("entries", "change", "why"),
    [
        ("none", {}, "ledger_empty"),
        ("sealed", {}, "ledger_sealed"),
        (
            "one",
            {"recorded_at": NOW - timedelta(hours=1), "day": (NOW - timedelta(hours=1)).date()},
            "ledger_time_reordered",
        ),
        ("one", {"ledger_id": "synthetic-ledger-other"}, "ledger_id_mismatch"),
        ("one", {"successor_limits_sha256": "old"}, "succession_limits_unchanged"),
    ],
)
def test_plan_seal_refuses_what_is_not_a_succession(
    chains: Chains, entries: str, change: dict[str, Any], why: str
) -> None:
    held = {"none": (), "one": chains.predecessor[:1], "sealed": chains.predecessor}[entries]
    if change.get("successor_limits_sha256") == "old":
        change = {"successor_limits_sha256": chains.old.limits_sha256}

    planned = plan_seal(held, chains.seal_operation(**change))

    assert planned.outcome == "refused" and why in planned.reasons


def test_the_successor_counts_the_carried_reservation_against_new_limits(chains: Chains) -> None:
    found = books(chains.successor, chains.new, chains.release)
    planned = plan_entry(chains.successor, newcomer_on(chains, SUCCESSOR), chains.new)

    assert found.status == "verified", found.reasons
    assert found.release_state == "reserved"
    assert found.reserved == chains.genesis.reservations[0].amounts
    assert planned.outcome == "refused" and "budget_commits_exceeded" in planned.reasons


def test_the_successor_refuses_the_predecessors_limits(chains: Chains) -> None:
    found = books(chains.successor, chains.old, chains.release)

    assert found.status == "invalid" and "ledger_limits_mismatch" in found.reasons


def test_a_genesis_anywhere_but_first_is_refused(chains: Chains) -> None:
    second = chains.genesis.model_dump(mode="json")
    raw = entry_bytes(GenesisEntry.model_validate(second))
    found = books((*chains.successor, raw), chains.new, chains.release)

    assert {"ledger_genesis_not_first", "ledger_sequence_gap"} <= set(found.reasons)


def test_a_carried_closed_release_and_halt_survive_replay(chains: Chains) -> None:
    consumed = ClosedRelease(release_id=NEWCOMER, state="consumed")
    genesis = chains.genesis.model_copy(
        update={"closed": (consumed,), "withheld_unresolved": (NEWCOMER,)}
    )
    held = (entry_bytes(GenesisEntry.model_validate(genesis.model_dump())),)

    planned = plan_entry(held, newcomer_on(chains, SUCCESSOR), chains.new)

    assert planned.outcome == "refused"
    assert "ledger_reservation_after_consumption" in planned.reasons
    assert withheld_releases([entry_from_json(held[0])]) == (NEWCOMER,)


# --- lineage, as pure recomputation -----------------------------------------------------------


def test_lineage_holds_only_for_the_recomputed_genesis(chains: Chains) -> None:
    tampered = chains.genesis.model_copy(update={"reservations": ()})

    assert lineage_reasons(chains.predecessor, chains.successor[0], SUCCESSOR) == ()
    assert lineage_reasons(chains.predecessor, chains.successor[0], "synthetic-ledger-fork") == (
        "ledger_lineage_fork",
    )
    assert lineage_reasons(chains.predecessor, entry_bytes(tampered), SUCCESSOR) == (
        "ledger_lineage_genesis_mismatch",
    )
    assert lineage_reasons(chains.predecessor[:1], chains.successor[0], SUCCESSOR) == (
        "ledger_lineage_predecessor:ledger_not_sealed",
    )


def test_genesis_of_is_deterministic(chains: Chains) -> None:
    assert genesis_of(chains.predecessor) == chains.genesis
    assert entry_bytes(chains.genesis) == chains.successor[0]


# --- the witness-facing contract (M9) ---------------------------------------------------------


def test_the_witness_sees_seal_and_genesis_as_opaque_digests(chains: Chains) -> None:
    predecessor = ledger_chain(chains.predecessor, entry_from_json(chains.reserve).ledger_id)
    successor = ledger_chain(chains.successor, SUCCESSOR)

    assert predecessor.reasons == () and successor.reasons == ()
    assert predecessor.digests == tuple(sha256(raw).hexdigest() for raw in chains.predecessor)
    assert successor.digests == (sha256(chains.successor[0]).hexdigest(),)
    assert ledger_chain(chains.successor, "synthetic-ledger").reasons == (
        "ledger_entry_not_canonical_or_foreign",
    )
