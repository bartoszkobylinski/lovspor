"""M9-2: renewing the pin repository's protection observation without a circle (#738; §4, §10).

Carried from the M9-0 review: a renewed observation is judged against the
previous pinned observation and the reader's rules, never against evidence
that only the renewed observation itself would supply. So:

- the protection log can only be advanced while the previous observation is
  still valid (AR7a's advance requires a verified, monotonic pin);
- a renewal pinned out of band, after the previous one expired, proves
  nothing, however correct its own bypass lists are;
- a renewal that shows another protection than the previous one is refused
  by the observer and proves nothing if pinned anyway;
- after the first observation the declaration is never consulted again, so
  renewals keep the proof alive past ``bootstrap_valid_until``.
"""

from datetime import timedelta
from pathlib import Path

import pytest

from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.github_observation import evidence_sha256
from lovspor.forarbeider.github_pin_git import git_hash, tree_hash
from lovspor.forarbeider.policy_trust import CHECKPOINT_NAMESPACE
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.witness_checkpoint import TrustedLog, log_id_of
from lovspor.forarbeider.witness_checkpoint_models import (
    PIN_FILE,
    SignedCheckpoint,
    checkpoint_bytes,
    parse_bootstrap,
    successor,
)
from tests.unit.forarbeider_authorization_support import sign as ssh_sign
from tests.unit.forarbeider_github_pin_support import (
    ANCHORS_REF,
    DECLARED_AT,
    PROTECTION_REF,
    PinWorld,
    make_pin_world,
)

HOUR = timedelta(hours=1)


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> PinWorld:
    made = make_pin_world(tmp_path, monkeypatch)
    made.ready()
    return made


def _out_of_band(world: PinWorld, log: TrustedLog, ref: str, digest: str) -> None:
    """Whoever holds the witness key and App appends a signed checkpoint, past every check."""
    log_id = log_id_of(parse_bootstrap(log.bootstrap))
    head = SignedCheckpoint.model_validate_json(world.store.history(log_id)[-1]).checkpoint
    following = successor(head, digest)
    signature = ssh_sign(world.keys["witness"], checkpoint_bytes(following), CHECKPOINT_NAMESPACE)
    body = SignedCheckpoint(checkpoint=following, signature=signature.decode())
    raw = canonical_text(body).encode()
    assert world.store.write(log_id, following.sequence, raw)
    blob = git_hash("blob", raw)
    world.github.blobs[blob] = raw
    tree = tree_hash({PIN_FILE: blob})
    world.github.trees[tree] = {PIN_FILE: blob}
    world.github.refs[ref] = world.github.commit_of(tree, (world.github.refs[ref],), "rogue")


def test_renewals_keep_the_proof_alive_past_the_declarations_validity(world: PinWorld) -> None:
    for sequence in range(2, 6):
        world.clock.now += 20 * HOUR
        assert world.observe(sequence) == sequence

    assert world.clock.now > DECLARED_AT + timedelta(days=3)
    assert world.current(world.protection).status == "verified"
    assert world.advance(world.anchors, 1).status == "advanced"
    assert world.current(world.anchors).status == "verified"


def test_the_newest_renewal_proves_after_the_one_before_it_expired(world: PinWorld) -> None:
    world.clock.now += 20 * HOUR
    assert world.observe(2) == 2
    world.clock.now += 10 * HOUR

    assert world.current(world.anchors).status == "verified"


def test_a_lapsed_observation_cannot_be_renewed_through_the_witness(world: PinWorld) -> None:
    world.clock.now += 25 * HOUR
    late = world.signed(world.capture(2))
    before = world.github.refs[PROTECTION_REF]

    with pytest.raises(ForarbeiderRefusedError, match="read_after_the_previous_one_expired"):
        world.observe(2)
    with pytest.raises(ForarbeiderRefusedError, match="checkpoint_authority_not_monotonic"):
        world.pin_unchecked(late)
    assert world.github.refs[PROTECTION_REF] == before


def test_a_correct_renewal_pinned_out_of_band_after_a_lapse_proves_nothing(
    world: PinWorld,
) -> None:
    world.clock.now += 25 * HOUR
    renewal = world.signed(world.capture(2))
    _out_of_band(world, world.protection, PROTECTION_REF, evidence_sha256(renewal.data))
    verdict = world.current(world.anchors)

    assert verdict.status == "authority_not_monotonic"
    assert verdict.reasons == ("observation_read_after_the_previous_one_expired",)


def test_a_renewal_that_shows_another_protection_is_refused(world: PinWorld) -> None:
    world.clock.now += 2 * HOUR
    world.github.rulesets[1]["bypass_actors"].append(
        {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}
    )
    before = world.github.refs[PROTECTION_REF]

    with pytest.raises(ForarbeiderRefusedError, match="protection_changed_since_the_previous"):
        world.observe(2)
    assert world.github.refs[PROTECTION_REF] == before


def test_a_changed_protection_pinned_anyway_proves_nothing(world: PinWorld) -> None:
    world.clock.now += 2 * HOUR
    world.github.rulesets[0]["bypass_actors"] = [
        {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}
    ]
    world.pin_unchecked(world.signed(world.capture(2)))
    verdict = world.current(world.anchors)

    assert verdict.status == "authority_not_monotonic"
    assert verdict.reasons == ("protection_changed_since_the_previous_observation",)


def test_a_writer_bypass_widened_in_a_renewal_proves_nothing(world: PinWorld) -> None:
    world.clock.now += 2 * HOUR
    world.github.rulesets[1]["bypass_actors"] = [
        {"actor_id": 999, "actor_type": "Integration", "bypass_mode": "always"}
    ]
    world.pin_unchecked(world.signed(world.capture(2)))

    assert world.current(world.anchors).reasons == (
        "protection_changed_since_the_previous_observation",
    )
    assert world.current(world.protection).status == "authority_not_monotonic"


def test_a_renewal_cannot_be_read_before_the_previous_observation(world: PinWorld) -> None:
    world.clock.now -= timedelta(minutes=30)
    with pytest.raises(ForarbeiderRefusedError, match="observation_not_after_the_previous_one"):
        world.observe(2)


def test_another_log_advances_only_on_the_latest_valid_observation(world: PinWorld) -> None:
    world.clock.now += 23 * HOUR
    assert world.advance(world.anchors, 1).status == "advanced"
    world.clock.now += 2 * HOUR
    before = world.github.refs[ANCHORS_REF]

    with pytest.raises(ForarbeiderRefusedError, match="checkpoint_authority_not_monotonic"):
        world.advance(world.anchors, 2)
    assert world.github.refs[ANCHORS_REF] == before
