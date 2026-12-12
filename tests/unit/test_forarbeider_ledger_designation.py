"""M9-4: the owner-designated root budget ledger and limits selection (M9 design §8, §10).

The designation comes from the owner-signed ``anchors`` log bootstrap; a
ledger that carries it spends only on the designated lineage and only under
the designated or next limits. Keys are synthetic, ledgers and witnesses are
temporary; production stays disabled.
"""

from typing import Any

import pytest

from lovspor.forarbeider import ledger_designation, publication_ledger
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_trust import (
    ANCHOR_NAMESPACE,
    CHECKPOINT_NAMESPACE,
    LIMITS_NAMESPACE,
    LOG_NAMESPACE,
    TrustRoot,
)
from lovspor.forarbeider.publication_ledger_store import BudgetLedger, folder_of, name_of
from lovspor.forarbeider.publication_succession import succeed
from lovspor.forarbeider.release_contract_models import LimitsEvidence
from lovspor.forarbeider.release_ledger_models import GenesisEntry
from lovspor.forarbeider.release_limits import LimitsMaterial, LimitsRequest, verify_limits
from lovspor.forarbeider.witness_checkpoint_models import (
    ANCHORS_PURPOSE,
    LedgerDesignation,
    LogBootstrapV4,
    log_id_of,
    parse_bootstrap,
)
from lovspor.forarbeider.witness_log_registry import require_selected
from tests.unit.forarbeider_authorization_support import new_key, signer_line, trust_root
from tests.unit.forarbeider_execution_support import (
    LEDGER_ID,
    NOW,
    WITNESS,
    Rig,
    make_rig,
    seeded_ledger,
)
from tests.unit.forarbeider_pinned_witness_support import (
    ANCHORS_REF,
    Keys,
    designated_anchors_log,
    genesis_anchor,
    memory_anchors_log,
    pinned_witness,
)
from tests.unit.forarbeider_release_control_support import limits, signed_by
from tests.unit.forarbeider_source_support import engine_selects
from tests.unit.forarbeider_succession_support import LATER, SUCCESSOR, renewed, rig_on, stored
from tests.unit.test_forarbeider_control_plane_anchor import REPOSITORY

pytestmark = pytest.mark.usefixtures("pre_mutation_recheck_passes")


@pytest.fixture
def rig(tmp_path: Any) -> Rig:
    return make_rig(tmp_path / "a", "A")


def _material(rig: Rig, ledger_id: str, sequence: int, name: str = "root") -> LimitsMaterial:
    record = limits(limits_id=f"synthetic-limits-{name}", ledger_id=ledger_id, sequence=sequence)
    return LimitsMaterial(records=(signed_by(record, rig.owner, LIMITS_NAMESPACE),))


def _evidence(rig: Rig, material: LimitsMaterial, at: Any = NOW) -> LimitsEvidence:
    evidence = verify_limits(LimitsRequest(rig.inputs.policy.policy, material, at), rig.root)
    assert evidence.status == "verified", evidence.reasons
    return evidence


def _designate(
    ledger: BudgetLedger, root: str, evidence: LimitsEvidence, **more: Any
) -> BudgetLedger:
    assert evidence.limits_sha256 is not None and evidence.sequence is not None
    designation = LedgerDesignation(
        root_ledger_id=root,
        root_limits_sha256=evidence.limits_sha256,
        root_limits_sequence=evidence.sequence,
        **more,
    )
    return ledger._replace(designation=designation)


def _reserve(rig: Rig, ledger: BudgetLedger, material: LimitsMaterial) -> Any:
    request = rig.request(ledger=ledger, inputs=rig.inputs._replace(limits=material))
    return publication_ledger.reserve(request, NOW)


def _status(rig: Rig, ledger: BudgetLedger) -> str:
    authority = publication_ledger.ledger_authority(ledger, rig.anchoring())
    return publication_ledger.checked(ledger, authority, rig.inputs.settings.repository)[2]


def _refused(call: Any) -> str:
    with pytest.raises(ForarbeiderRefusedError) as caught:
        call()
    return caught.value.detail


def _root(rig: Rig, name: str = "root") -> tuple[BudgetLedger, LimitsMaterial]:
    """An empty, anchored root ledger designated with limits naming it at sequence 1."""
    empty = seeded_ledger(rig, name)
    material = _material(rig, empty.ledger_id, 1)
    return _designate(empty, empty.ledger_id, _evidence(rig, material)), material


# --- the root -------------------------------------------------------------------------------------


def test_an_empty_designated_root_is_valid_and_its_first_entry_binds_the_root_limits(
    rig: Rig,
) -> None:
    root, material = _root(rig)
    assert _status(rig, root) == "verified"

    outcome = _reserve(rig, root, material)

    assert outcome.status == "appended"
    assert outcome.entry.limits_sha256 == root.designation.root_limits_sha256  # type: ignore[union-attr]


def test_another_validly_signed_sequence_one_limits_record_is_refused(rig: Rig) -> None:
    root, _ = _root(rig)
    other = _material(rig, root.ledger_id, 1, name="other")

    detail = _refused(lambda: _reserve(rig, root, other))

    assert detail == "ledger:root_limits_not_designated"
    assert stored(root) == ()


def test_root_limits_naming_another_ledger_are_refused(rig: Rig) -> None:
    empty = seeded_ledger(rig, "root")
    elsewhere = _material(rig, "synthetic-ledger-elsewhere", 1)
    root = _designate(empty, empty.ledger_id, _evidence(rig, elsewhere))

    assert _refused(lambda: _reserve(rig, root, elsewhere)) == "ledger:root_limits_not_designated"


def test_a_runner_selected_fresh_ledger_is_not_designated(rig: Rig) -> None:
    root, material = _root(rig)
    fresh = seeded_ledger(rig, "fresh")._replace(designation=root.designation)

    detail = _refused(lambda: _reserve(rig, fresh, material))

    assert _status(rig, fresh) == "ledger_not_designated"
    assert detail == "anchor:budget_ledger:ledger_not_designated"
    assert stored(fresh) == ()


def test_a_root_that_opens_with_a_genesis_is_not_a_first_root(rig: Rig) -> None:
    designated = _designate(rig.ledger, LEDGER_ID, _evidence(rig, rig.inputs.limits))
    succeed(
        renewed(rig_on(rig, designated), _material(rig, SUCCESSOR, 2, "next")), SUCCESSOR, LATER
    )
    successor = BudgetLedger(rig.ledger.root, SUCCESSOR, rig.ledger.witness)
    evidence = _evidence(rig, _material(rig, SUCCESSOR, 2, "next"), LATER)

    misdesignated = successor._replace(
        designation=LedgerDesignation(
            root_ledger_id=SUCCESSOR,
            root_limits_sha256=evidence.limits_sha256 or "",
            root_limits_sequence=1,
        )
    )

    assert ledger_designation.status(misdesignated) == "ledger_not_designated"


def test_an_undesignated_ledger_is_judged_by_m14_alone(rig: Rig) -> None:
    fresh = seeded_ledger(rig, "fresh")

    assert ledger_designation.status(fresh) is None
    assert _status(rig, fresh) == "verified"


# --- succession and presentation -----------------------------------------------------------------


@pytest.fixture
def designated(rig: Rig) -> Rig:
    """The rig on its own ledger, designated as the root under the rig's limits."""
    return rig_on(rig, _designate(rig.ledger, LEDGER_ID, _evidence(rig, rig.inputs.limits)))


@pytest.mark.parametrize("sequence", [1, 3], ids=["equal", "skipping"])
def test_a_succession_to_limits_that_are_not_next_is_refused(
    designated: Rig, sequence: int
) -> None:
    material = _material(designated, SUCCESSOR, sequence, "next")

    detail = _refused(lambda: succeed(renewed(designated, material), SUCCESSOR, LATER))

    assert detail == "succession:succession_limits_not_next"


def test_a_succession_to_limits_naming_another_ledger_is_refused(designated: Rig) -> None:
    material = _material(designated, "synthetic-ledger-other", 2, "next")

    detail = _refused(lambda: succeed(renewed(designated, material), SUCCESSOR, LATER))

    assert detail == "succession:succession_ledger_not_designated"


def test_the_next_limits_open_a_designated_successor_that_inherits_usage_and_halts(
    designated: Rig,
) -> None:
    material = _material(designated, SUCCESSOR, 2, "next")

    outcome = succeed(renewed(designated, material), SUCCESSOR, LATER)

    successor = designated.ledger._replace(ledger_id=SUCCESSOR)
    found = ledger_designation.designated(successor)
    assert outcome.status == "succeeded"
    assert isinstance(found, ledger_designation.Designated)
    assert (found.lineage, found.sequence) == ((SUCCESSOR, LEDGER_ID), 2)
    genesis = outcome.genesis
    assert isinstance(genesis, GenesisEntry)
    assert genesis.reservations or genesis.usage
    assert genesis.withheld_unresolved == tuple(
        publication_ledger.withheld_unresolved(stored(designated.ledger))
    )


def test_older_or_other_limits_are_not_current_after_a_succession(designated: Rig) -> None:
    material = _material(designated, SUCCESSOR, 2, "next")
    succeed(renewed(designated, material), SUCCESSOR, LATER)
    successor = designated.ledger._replace(ledger_id=SUCCESSOR)
    old = _evidence(designated, designated.inputs.limits)
    rival = _evidence(designated, _material(designated, SUCCESSOR, 2, "rival"), LATER)
    new = _evidence(designated, material, LATER)

    assert ledger_designation.limits_reasons(successor, old) == ("limits_not_current",)
    assert ledger_designation.limits_reasons(successor, rival) == ("limits_not_current",)
    assert ledger_designation.limits_reasons(successor, new) == ()


# --- replacement and unrelated scopes ------------------------------------------------------------


def test_a_replacement_log_continues_the_lineage_it_replaces(designated: Rig) -> None:
    material = _material(designated, SUCCESSOR, 2, "next")
    succeed(renewed(designated, material), SUCCESSOR, LATER)
    evidence = _evidence(designated, material, LATER)
    successor = BudgetLedger(designated.ledger.root, SUCCESSOR, designated.ledger.witness)

    replacement = _designate(successor, SUCCESSOR, evidence, replaces_ledger_id=LEDGER_ID)

    assert ledger_designation.status(replacement) is None
    found = ledger_designation.designated(replacement)
    assert isinstance(found, ledger_designation.Designated)
    assert found.sequence == 2


def test_a_replacement_that_starts_empty_is_refused(rig: Rig) -> None:
    fresh = seeded_ledger(rig, "fresh")
    material = _material(rig, fresh.ledger_id, 2)
    replacement = _designate(
        fresh, fresh.ledger_id, _evidence(rig, material), replaces_ledger_id=LEDGER_ID
    )

    assert ledger_designation.status(replacement) == "ledger_replacement_not_inherited"
    assert _refused(lambda: _reserve(rig, replacement, material)).endswith(
        "ledger_replacement_not_inherited"
    )


def test_an_unrelated_budget_ledger_scope_is_ignored_with_an_alert(designated: Rig) -> None:
    junk = seeded_ledger(designated, "junk")

    alerts = ledger_designation.unrelated(designated.ledger, [LEDGER_ID, junk.ledger_id])

    assert alerts == (f"ledger_scope_unrelated:{junk.ledger_id}",)
    assert _status(designated, designated.ledger) == "verified"


def test_a_designation_without_a_first_log_start_is_rejected() -> None:
    with pytest.raises(ValueError, match="replacement"):
        LedgerDesignation(
            root_ledger_id="synthetic-root", root_limits_sha256="a" * 64, root_limits_sequence=2
        )
    with pytest.raises(ValueError, match="another ledger"):
        LedgerDesignation(
            root_ledger_id="synthetic-root",
            root_limits_sha256="a" * 64,
            root_limits_sequence=2,
            replaces_ledger_id="synthetic-root",
        )


# --- the designation's source: the owner's v4 anchors log, selected by the registry -------------


DESIGNATION = LedgerDesignation(
    root_ledger_id=LEDGER_ID, root_limits_sha256="a" * 64, root_limits_sequence=1
)


@pytest.fixture
def owner_keys(tmp_path: Any) -> tuple[Keys, TrustRoot]:
    owner, witness = new_key(tmp_path / "k", "owner"), new_key(tmp_path / "k", "witness")
    lines = [
        signer_line(WITNESS, witness, f"{ANCHOR_NAMESPACE},{CHECKPOINT_NAMESPACE}"),
        signer_line("test-owner", owner, LOG_NAMESPACE),
    ]
    return Keys(owner, witness), trust_root(tmp_path / "root", lines)


def test_the_registry_selects_the_designation_the_owner_signed(
    tmp_path: Any, owner_keys: tuple[Keys, TrustRoot]
) -> None:
    keys, root = owner_keys
    log = designated_anchors_log(keys, root, REPOSITORY, DESIGNATION)
    pinned = pinned_witness(tmp_path / "store", log, keys.witness)
    approved = parse_bootstrap(log.log.bootstrap)
    engine_selects(tmp_path / "engine", root, (REPOSITORY, ANCHORS_PURPOSE, log_id_of(approved)))

    selected = require_selected(pinned.witnessing)

    assert isinstance(approved, LogBootstrapV4)
    assert (selected.purpose, selected.designation) == (ANCHORS_PURPOSE, DESIGNATION)
    assert selected.quarantine_ledger_id is None


def test_only_an_anchors_log_carries_a_designation() -> None:
    fields = {
        "repository": REPOSITORY,
        "nonce": "b" * 64,
        "witness_keys": ("SHA256:" + "c" * 43,),
        "authority": {"kind": "github_ref", "repository": "owner/pins", "ref": ANCHORS_REF},
        "designation": DESIGNATION.model_dump(),
    }
    LogBootstrapV4.model_validate(fields)

    with pytest.raises(ValueError, match="control_plane_anchors"):
        LogBootstrapV4.model_validate(fields | {"purpose": "publication_quarantine"})
    with pytest.raises(ValueError, match="designation"):
        LogBootstrapV4.model_validate({k: v for k, v in fields.items() if k != "designation"})


def test_unrelated_budget_scopes_come_from_the_pinned_log(
    tmp_path: Any, owner_keys: tuple[Keys, TrustRoot], designated: Rig
) -> None:
    keys, root = owner_keys
    pinned = pinned_witness(
        tmp_path / "store", memory_anchors_log(keys, root, REPOSITORY), keys.witness
    )
    for scope in (LEDGER_ID, "synthetic-ledger-junk"):
        pinned.service.submit(genesis_anchor("budget_ledger", scope))

    scopes = pinned.witness.scopes("budget_ledger")

    assert scopes == (LEDGER_ID, "synthetic-ledger-junk")
    assert ledger_designation.unrelated(designated.ledger, scopes) == (
        "ledger_scope_unrelated:synthetic-ledger-junk",
    )


# --- added after the independent review ----------------------------------------------------------


def test_current_limits_at_another_sequence_are_not_current(designated: Rig) -> None:
    """A chain whose limits sit at a depth their record does not name (a forged genesis) is
    refused: the presented record's sequence must be the one the lineage's depth implies."""
    material = _material(designated, SUCCESSOR, 2, "next")
    succeed(renewed(designated, material), SUCCESSOR, LATER)
    successor = designated.ledger._replace(ledger_id=SUCCESSOR)
    shifted = _evidence(designated, material, LATER).model_copy(update={"sequence": 3})

    assert ledger_designation.limits_reasons(successor, shifted) == ("limits_not_current",)


def test_an_unreadable_first_entry_refuses_instead_of_raising(rig: Rig) -> None:
    root, _ = _root(rig)
    broken = seeded_ledger(rig, "broken")._replace(designation=root.designation)
    folder_of(broken).mkdir(parents=True, exist_ok=True)
    (folder_of(broken) / name_of(1)).write_bytes(b'{"not": "an entry"}\n')

    assert ledger_designation.status(broken) in (
        "ledger_lineage_unreadable",
        "ledger_not_designated",
    )


def test_an_off_lineage_ledger_never_reports_the_root_as_unrelated(rig: Rig) -> None:
    root, _ = _root(rig)
    fresh = seeded_ledger(rig, "fresh")._replace(designation=root.designation)

    alerts = ledger_designation.unrelated(fresh, [root.ledger_id, fresh.ledger_id])

    assert alerts == (f"ledger_scope_unrelated:{fresh.ledger_id}",)
