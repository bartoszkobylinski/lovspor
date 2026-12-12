"""M9-2: AR7a logs pinned on the stub GitHub pin repository (#738; M9 design §4, §10).

Each test runs the real AR7a verification and advancement (owner-signed
bootstraps, witness-signed checkpoints, observer-signed evidence, all with
real keys) against the stub of the pin repository's API, and checks one M9-2
acceptance row: exact CAS, create-once, the monotonic proof from the reader's
rules and the observer's bypass lists, the bounded bootstrap, the lineage
checks, and fail-closed reads.
"""

from datetime import timedelta
from pathlib import Path

import pytest

from lovspor.forarbeider import witness_checkpoint
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.github_pin_authority import GitHubPinAuthority, PinAccess, authorities
from lovspor.forarbeider.pin_authority import NotMonotonic
from lovspor.forarbeider.witness_checkpoint_models import GitHubRefLocator
from tests.unit.forarbeider_authorization_support import CHECKED_AT
from tests.unit.forarbeider_github_pin_stub import INTEGRITY_ID, PIN_REPO
from tests.unit.forarbeider_github_pin_support import (
    ANCHORS_REF,
    DECLARED_AT,
    PROTECTION_REF,
    PinWorld,
    make_pin_world,
)


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> PinWorld:
    return make_pin_world(tmp_path, monkeypatch)


def _authority(world: PinWorld, ref: str = ANCHORS_REF) -> GitHubPinAuthority:
    return GitHubPinAuthority(GitHubRefLocator(repository=PIN_REPO, ref=ref), world.access)


# --- create-once and exact CAS -------------------------------------------------------------------


def test_the_genesis_pin_is_created_once_with_create_ref(world: PinWorld) -> None:
    assert world.bootstrap(world.protection).status == "bootstrapped"
    created = [p for m, path, p in world.github.requests if path == "/graphql"]

    assert len(created) == 1 and "createRef" in created[0]["query"]
    assert world.bootstrap(world.protection).status == "already_applied"
    assert _authority(world, PROTECTION_REF).advance(None, {"x": b"y"}, CHECKED_AT) == "moved"


def test_every_advance_names_the_verified_pin_as_expected_head(world: PinWorld) -> None:
    world.ready()
    before = world.github.refs[ANCHORS_REF]
    assert world.advance(world.anchors, 1).status == "advanced"
    sent = [p for m, path, p in world.github.requests if path == "/graphql"][-1]

    assert "createCommitOnBranch" in sent["query"]
    assert sent["variables"]["input"]["expectedHeadOid"] == before
    assert world.current(world.anchors).status == "verified"


def test_a_stale_expected_head_is_refused_and_moves_nothing(world: PinWorld) -> None:
    world.ready()
    stale = world.github.refs[ANCHORS_REF]
    assert world.advance(world.anchors, 1).status == "advanced"
    tip = world.github.refs[ANCHORS_REF]

    assert _authority(world).advance(stale, {"checkpoint.json": b"x"}, CHECKED_AT) == "moved"
    assert world.github.refs[ANCHORS_REF] == tip


def test_a_sibling_pinned_out_of_band_diverges_the_store_and_denies_advance(
    world: PinWorld,
) -> None:
    world.ready()
    genesis = world.github.refs[ANCHORS_REF]
    tree = world.github.commits[genesis][0]
    world.github.refs[ANCHORS_REF] = world.github.commit_of(tree, (genesis,), "sibling")

    assert world.current(world.anchors).status == "pin_invalid"
    with pytest.raises(ForarbeiderRefusedError, match="checkpoint_pin_invalid"):
        world.advance(world.anchors, 1)


def test_a_deleted_pin_is_missing_and_never_recreated_by_an_advance(world: PinWorld) -> None:
    world.ready()
    del world.github.refs[ANCHORS_REF]

    assert world.current(world.anchors).status == "pin_missing"
    with pytest.raises(ForarbeiderRefusedError, match="checkpoint_pin_missing"):
        world.advance(world.anchors, 1)
    assert ANCHORS_REF not in world.github.refs


def test_a_pin_rewound_behind_a_known_checkpoint_is_refused(world: PinWorld) -> None:
    world.ready()
    genesis = world.github.refs[ANCHORS_REF]
    assert world.advance(world.anchors, 1).status == "advanced"
    known = world.store.history(world.current(world.anchors).log_id or "")[-1]
    world.github.refs[ANCHORS_REF] = genesis

    assert world.current(world.anchors, known=known).status == "pin_behind_known"


def test_a_merge_in_the_pins_lineage_is_invalid(world: PinWorld) -> None:
    world.ready()
    genesis = world.github.refs[ANCHORS_REF]
    tree = world.github.commits[genesis][0]
    world.github.refs[ANCHORS_REF] = world.github.commit_of(tree, (genesis, genesis), "merge")
    verdict = world.current(world.anchors)

    assert (verdict.status, verdict.reasons) == ("pin_invalid", ("pin_lineage_merge",))


def test_a_lineage_answered_short_by_the_api_is_invalid(world: PinWorld) -> None:
    world.ready()
    assert world.advance(world.anchors, 1).status == "advanced"
    tip = world.github.refs[ANCHORS_REF]
    tree, _ = world.github.commits[tip]
    world.github.override[f"/repos/{PIN_REPO}/git/commits/{tip}"] = (
        200,
        {"sha": tip, "tree": {"sha": tree}, "parents": []},
    )
    verdict = world.current(world.anchors)

    assert (verdict.status, verdict.reasons) == ("pin_invalid", ("pin_lineage_inconsistent",))


def test_a_blob_whose_bytes_are_not_its_id_is_unavailable(world: PinWorld) -> None:
    world.ready()
    tip = world.github.refs[ANCHORS_REF]
    blob = next(iter(world.github.trees[world.github.commits[tip][0]].values()))
    world.github.blobs[blob] = b"something else"

    assert world.current(world.anchors).status == "authority_unavailable"


def test_an_unreachable_pin_repository_is_unavailable_and_moves_nothing(world: PinWorld) -> None:
    world.ready()
    world.github.reachable = False

    assert world.current(world.anchors).status == "authority_unavailable"
    with pytest.raises(ForarbeiderRefusedError, match="checkpoint_authority_unavailable"):
        world.advance(world.anchors, 1)


def test_a_reader_without_the_witness_writer_cannot_move_the_pin(world: PinWorld) -> None:
    world.ready()
    world.writes = False

    assert world.current(world.anchors).status == "verified"
    with pytest.raises(ForarbeiderRefusedError, match="checkpoint_authority_unavailable"):
        world.advance(world.anchors, 1)


# --- which authority -----------------------------------------------------------------------------


def test_access_for_another_repository_leaves_the_log_unsupported(world: PinWorld) -> None:
    world.ready()
    other = PinAccess(*world.access._replace(repository="bartoszkobylinski/other-pins"))

    assert world.current(world.anchors, github=authorities(other)).status == (
        "authority_unsupported"
    )


def test_without_github_access_a_github_log_stays_unsupported(world: PinWorld) -> None:
    world.ready()

    assert world.current(world.anchors, github=None).status == "authority_unsupported"


def test_a_github_pin_has_no_location_on_this_host(world: PinWorld) -> None:
    assert _authority(world).location is None


# --- the monotonic proof -------------------------------------------------------------------------


def test_the_reader_alone_without_observer_evidence_is_not_monotonic(world: PinWorld) -> None:
    world.ready()
    world.evidence.clear()
    verdict = world.current(world.anchors)

    assert verdict.status == "authority_not_monotonic"
    assert verdict.reasons == ("protection_evidence_missing_at_sequence_1",)


def test_a_ruleset_the_reader_no_longer_sees_active_is_not_monotonic(world: PinWorld) -> None:
    world.ready()
    world.github.rulesets[0]["enforcement"] = "evaluate"
    verdict = world.current(world.anchors)

    assert verdict.status == "authority_not_monotonic"
    assert verdict.reasons == ("reader_sees_ruleset_witness-integrity_inactive",)


def test_a_rule_removed_since_the_observation_is_not_monotonic(world: PinWorld) -> None:
    world.ready()
    world.github.rulesets[0]["rules"] = [{"type": "deletion"}]
    verdict = world.current(world.anchors)

    assert verdict.status == "authority_not_monotonic"
    assert verdict.reasons[0].startswith("reader_sees_rules_missing_on_the_ref")


def test_a_recreated_ruleset_with_another_id_is_not_the_observed_one(world: PinWorld) -> None:
    world.ready()
    world.github.rulesets[0]["id"] = INTEGRITY_ID + 1000
    verdict = world.current(world.anchors)

    assert verdict.reasons == ("reader_sees_other_rulesets_than_the_observer",)


def test_an_expired_observation_proves_nothing(world: PinWorld) -> None:
    world.ready()
    world.clock.now += timedelta(days=1, seconds=1)
    verdict = world.current(world.anchors)

    assert verdict.status == "authority_not_monotonic"
    assert verdict.reasons == ("protection_evidence_expired_or_not_yet_read",)


def test_evidence_signed_by_an_unbound_key_proves_nothing(world: PinWorld) -> None:
    assert world.bootstrap(world.protection).status == "bootstrapped"
    rogue = world.signed(world.capture(1), key="stranger")
    world.pin_unchecked(rogue)
    verdict = world.current(world.anchors)

    assert verdict.status == "authority_not_monotonic"
    assert verdict.reasons == ("evidence_signer_not_the_observer_at_sequence_1",)


def test_the_monotonic_proof_is_never_a_bare_false_for_a_github_pin(world: PinWorld) -> None:
    world.ready()
    world.evidence.clear()

    assert isinstance(_authority(world).monotonic(), NotMonotonic)


# --- the bounded bootstrap -----------------------------------------------------------------------


def test_a_declaration_only_log_gates_nothing(world: PinWorld) -> None:
    assert world.bootstrap(world.protection).status == "bootstrapped"

    assert world.current(world.anchors).status == "authority_bootstrapping"
    with pytest.raises(ForarbeiderRefusedError, match="checkpoint_authority_bootstrapping"):
        world.bootstrap(world.anchors)
    with pytest.raises(ForarbeiderRefusedError, match="checkpoint_authority_bootstrapping"):
        witness_checkpoint.require_current(world.witnessing(world.anchors))


def test_the_protection_log_itself_records_its_first_observation(world: PinWorld) -> None:
    assert world.bootstrap(world.protection).status == "bootstrapped"

    assert world.current(world.protection).status == "verified"
    assert world.observe(1) == 1
    assert world.current(world.protection).pinned is not None


def test_an_expired_declaration_without_an_observation_is_expired_for_good(
    world: PinWorld,
) -> None:
    assert world.bootstrap(world.protection).status == "bootstrapped"
    world.clock.now = DECLARED_AT + timedelta(days=3, seconds=1)

    assert world.current(world.protection).status == "bootstrap_expired"
    assert world.current(world.anchors).status == "bootstrap_expired"
    before = world.github.refs[PROTECTION_REF]
    with pytest.raises(ForarbeiderRefusedError, match="first_observation_after_the_declaration"):
        world.observe(1)
    assert world.github.refs[PROTECTION_REF] == before


def test_a_first_observation_that_differs_from_the_declaration_is_refused(
    world: PinWorld,
) -> None:
    assert world.bootstrap(world.protection).status == "bootstrapped"
    world.github.rulesets[1]["bypass_actors"].append(
        {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}
    )
    before = world.github.refs[PROTECTION_REF]

    with pytest.raises(ForarbeiderRefusedError, match="first_observation_differs_from_declaration"):
        world.observe(1)
    assert world.github.refs[PROTECTION_REF] == before


def test_a_differing_first_observation_pinned_by_a_rogue_writer_proves_nothing(
    world: PinWorld,
) -> None:
    assert world.bootstrap(world.protection).status == "bootstrapped"
    world.github.rulesets[0]["bypass_actors"] = [
        {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}
    ]
    world.pin_unchecked(world.signed(world.capture(1)))
    verdict = world.current(world.anchors)

    assert verdict.status == "authority_not_monotonic"
    assert verdict.reasons == (
        "first_observation_differs_from_declaration: integrity_bypass_not_empty",
    )


def test_an_observation_read_in_time_cannot_be_pinned_after_the_declaration_expired(
    world: PinWorld,
) -> None:
    assert world.bootstrap(world.protection).status == "bootstrapped"
    in_time = world.signed(world.capture(1))
    world.clock.now = DECLARED_AT + timedelta(days=3, seconds=1)
    before = world.github.refs[PROTECTION_REF]

    with pytest.raises(ForarbeiderRefusedError, match="checkpoint_bootstrap_expired"):
        world.pin_unchecked(in_time)
    assert world.github.refs[PROTECTION_REF] == before
