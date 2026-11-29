"""AR7c-2: owner-signed GitHub protection evidence closes AR7c-1's bypass gap (#1046, #738).

The observer runs apart from the runner, reads with the one scope that shows
bypass lists, signs in its own namespace, and anchors each evidence in its
own engine-selected witness log. Everything here is real:

- ``ssh-keygen`` signatures;
- a bare Git authority;
- GitHub-shaped REST bodies.

Nothing is a constant pass.
"""

import multiprocessing
import pickle
import shutil
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import policy_trust, witness_log_registry
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.github_observation import (
    Judging,
    SignedEvidence,
    evidence_bytes,
    require_signed_verified,
    verify_signed,
)
from lovspor.forarbeider.github_observation_models import (
    SIGNED_REQUIREMENTS,
    ObservationExpectation,
    ProtectionEvidence,
    SignedProtectionVerdict,
)
from lovspor.forarbeider.github_observer import capture, sign
from lovspor.forarbeider.github_protection import verify
from lovspor.forarbeider.github_protection_facts import ruleset_path
from lovspor.forarbeider.policy_trust import LOG_NAMESPACE, OBSERVATION_NAMESPACE, parse_trust_root
from lovspor.forarbeider.publication_execution_models import AppIdentity
from lovspor.forarbeider.version_models import canonical_text
from tests.unit.forarbeider_authorization_support import new_key, signer_line
from tests.unit.forarbeider_authorization_support import sign as ssh_sign
from tests.unit.forarbeider_execution_support import KeySigner
from tests.unit.forarbeider_github_observation_support import (
    OBSERVER,
    ObserverRig,
    judging,
    make_observer,
    observation_expectation,
    observe_once,
    observer_config,
    publish_once,
    send_read,
)
from tests.unit.forarbeider_github_protection_support import (
    APP_ID,
    INTEGRITY,
    OBSERVED,
    REPO_ID,
    TAGS,
    Clock,
    expectation,
    responses,
    ruleset,
    safe_config,
)
from tests.unit.forarbeider_log_selection_support import Build, install

LATER = OBSERVED + timedelta(minutes=10)


@pytest.fixture
def engine(monkeypatch: pytest.MonkeyPatch) -> Any:
    def run_as(build: Build) -> None:
        monkeypatch.setattr(witness_log_registry, "_DIRECTORY", build.directory)
        monkeypatch.setattr(
            witness_log_registry, "ENGINE_LOG_REGISTRY_SHA256", build.registry_sha256
        )
        monkeypatch.setattr(policy_trust, "ENGINE_TRUST_ROOT_SHA256", build.trust_root_sha256)

    return run_as


@pytest.fixture
def rig(tmp_path: Path, engine: Any) -> ObserverRig:
    built = make_observer(tmp_path)
    engine(built.build)
    return built


def status(verdict: SignedProtectionVerdict, name: str) -> tuple[str, tuple[str, ...]]:
    found = next(r for r in verdict.requirements if r.name == name)
    return found.status, found.reasons


def not_passing(verdict: SignedProtectionVerdict) -> dict[str, str]:
    return {r.name: r.status for r in verdict.requirements if r.status != "pass"}


# --- the positive case, judged independently ------------------------------------------------------


def test_anchored_owner_signed_evidence_of_the_safe_configuration_verifies(
    rig: ObserverRig,
) -> None:
    evidence, signed = publish_once(rig)

    verdict = verify_signed(judging(rig, signed, evidence))

    assert not_passing(verdict) == {}
    assert verdict.status == "verified"
    assert verdict.sequence == evidence.sequence == 1
    assert tuple(r.name for r in verdict.requirements) == SIGNED_REQUIREMENTS
    assert {r.ruleset_id for r in verdict.rulesets} == {INTEGRITY, TAGS, INTEGRITY + 1}
    assert require_signed_verified(judging(rig, signed, evidence)) == verdict


def test_the_same_configuration_read_only_is_still_incomplete_under_ar7c1(rig: ObserverRig) -> None:
    evidence, _ = publish_once(rig)

    assert verify(send_read(), expectation(), evidence.ended_at + timedelta(seconds=30)).status == (
        "incomplete"
    )


def _judge_in_child(build: Build, data: bytes, signature: bytes, rig_tmp: str) -> str:
    install(build)
    rig = _reload(Path(rig_tmp))
    evidence = ProtectionEvidence.model_validate_json(data)
    return verify_signed(judging(rig, SignedEvidence(data, signature), evidence)).status


def _reload(tmp: Path) -> ObserverRig:
    return pickle.loads((tmp / "rig.pickle").read_bytes())  # noqa: S301 - the test's own file


def test_a_fresh_interpreter_verifies_the_signed_bytes_alone(rig: ObserverRig) -> None:
    _, signed = publish_once(rig)
    (rig.tmp / "rig.pickle").write_bytes(pickle.dumps(rig))

    with multiprocessing.get_context("spawn").Pool(1) as pool:
        result = pool.apply(
            _judge_in_child, (rig.build, signed.data, signed.signature, str(rig.tmp))
        )

    assert result == "verified"


# --- forged, altered, wrong scope ----------------------------------------------------------------


def test_a_key_outside_the_trust_root_is_a_forged_observer(rig: ObserverRig) -> None:
    stranger = new_key(rig.tmp / "stranger", "stranger")
    evidence, signed = publish_once(rig, signer=KeySigner("test-observer", stranger))

    verdict = verify_signed(judging(rig, signed, evidence))

    assert status(verdict, "evidence_signature") == ("fail", ("signer_not_in_trust_root",))
    assert verdict.status == "unsafe"


@pytest.mark.parametrize(
    ("key", "namespace", "reason"),
    [
        ("witness", OBSERVATION_NAMESPACE, "signer_role_not_permitted"),
        ("owner", OBSERVATION_NAMESPACE, "signer_role_not_permitted"),
        ("observer", LOG_NAMESPACE, "signature_namespace_mismatch"),
    ],
)
def test_only_an_observer_key_in_the_observation_namespace_signs_evidence(
    rig: ObserverRig, key: str, namespace: str, reason: str
) -> None:
    evidence, _ = observe_once(rig)
    data = evidence_bytes(evidence)
    signed = SignedEvidence(data, ssh_sign(getattr(rig, key), data, namespace))

    assert status(verify_signed(judging(rig, signed, evidence)), "evidence_signature") == (
        "fail",
        (reason,),
    )


def test_a_bypass_list_changed_after_signing_breaks_the_signature(rig: ObserverRig) -> None:
    evidence, signed = publish_once(rig)
    altered = signed.data.replace(
        b'"bypass_actors": []',
        b'"bypass_actors": [{"actor_id": 1204871, "actor_type": "Integration", '
        b'"bypass_mode": "always"}]',
        1,
    )

    verdict = verify_signed(judging(rig, SignedEvidence(altered, signed.signature), evidence))

    assert altered != signed.data
    assert status(verdict, "evidence_signature")[0] == "fail"
    assert status(verdict, "evidence_anchor")[0] == "fail"
    assert verdict.status == "unsafe"


def test_resigned_altered_evidence_is_not_the_anchored_one(rig: ObserverRig) -> None:
    evidence, _ = publish_once(rig)
    loose = observer_config()
    ruleset(loose, INTEGRITY)["bypass_actors"] = [
        {"actor_id": APP_ID, "actor_type": "Integration", "bypass_mode": "always"}
    ]
    forged, forged_signed = observe_once(rig, config=loose, sequence=evidence.sequence)

    verdict = verify_signed(judging(rig, forged_signed, forged))

    assert status(verdict, "evidence_anchor") == (
        "fail",
        ("equivocation: sequence 1 anchors other evidence",),
    )
    assert status(verdict, "main_no_force_push")[0] == "fail"


def test_non_canonical_bytes_are_refused_even_when_signed(rig: ObserverRig) -> None:
    evidence, _ = observe_once(rig)
    data = evidence.model_dump_json().encode()
    signed = SignedEvidence(data, ssh_sign(rig.observer, data, OBSERVATION_NAMESPACE))

    assert status(verify_signed(judging(rig, signed, evidence)), "evidence_canonical")[0] == "fail"


def test_malformed_evidence_is_unsafe_and_judges_nothing_as_passed(rig: ObserverRig) -> None:
    evidence, _ = observe_once(rig)
    signed = SignedEvidence(
        b'{"status": "verified"}', ssh_sign(rig.observer, b"x", OBSERVATION_NAMESPACE)
    )

    verdict = verify_signed(judging(rig, signed, evidence))

    assert verdict.status == "unsafe"
    assert "pass" not in {r.status for r in verdict.requirements}


@pytest.mark.parametrize(
    ("field", "value"),
    [("repository_id", REPO_ID + 1), ("repository", "bartoszkobylinski/lovverk")],
)
def test_evidence_about_another_repository_is_refused(
    rig: ObserverRig, field: str, value: Any
) -> None:
    evidence, _ = observe_once(rig)
    other = evidence.model_copy(update={field: value})
    data = evidence_bytes(other)
    signed = SignedEvidence(data, ssh_sign(rig.observer, data, OBSERVATION_NAMESPACE))

    verdict = verify_signed(judging(rig, signed, other))

    assert status(verdict, "evidence_scope") == ("fail", (f"{field} is not the reviewed one",))
    assert verdict.status == "unsafe"


def test_raw_responses_from_another_repository_fail_identity(rig: ObserverRig) -> None:
    config = observer_config()
    config["repo"]["id"] = REPO_ID + 7
    evidence, signed = publish_once(rig, config=config)

    assert status(verify_signed(judging(rig, signed, evidence)), "repository_identity")[0] == "fail"


def test_ruleset_identities_that_disagree_with_the_raw_responses_are_refused(
    rig: ObserverRig,
) -> None:
    evidence, _ = observe_once(rig)
    renamed = tuple(
        r.model_copy(update={"include": ("refs/tags/*",)}) if r.ruleset_id == TAGS else r
        for r in evidence.rulesets
    )
    other = evidence.model_copy(update={"rulesets": renamed})
    data = evidence_bytes(other)
    signed = SignedEvidence(data, ssh_sign(rig.observer, data, OBSERVATION_NAMESPACE))

    assert status(verify_signed(judging(rig, signed, other)), "evidence_scope") == (
        "fail",
        ("rulesets is not the reviewed one",),
    )


def test_an_observer_app_other_than_the_reviewed_one_is_refused(rig: ObserverRig) -> None:
    evidence, signed = publish_once(rig)
    other = ObservationExpectation(
        protection=expectation(reader_app_id=OBSERVER.app_id + 1),
        observer=AppIdentity(
            app_id=OBSERVER.app_id + 1, slug=OBSERVER.slug, installation_id=OBSERVER.installation_id
        ),
    )

    assert (
        status(verify_signed(judging(rig, signed, evidence, expectation=other)), "evidence_scope")[
            0
        ]
        == "fail"
    )


def test_the_observer_can_never_be_the_runner() -> None:
    with pytest.raises(ValueError, match="never the runner|observer is the reader"):
        ObservationExpectation(
            protection=expectation(reader_app_id=APP_ID + 1),
            observer=AppIdentity(app_id=APP_ID, slug="x", installation_id=1),
        )


# --- replay, rollback, equivocation --------------------------------------------------------------


def test_a_replayed_older_snapshot_is_superseded(rig: ObserverRig) -> None:
    first, first_signed = publish_once(rig)
    second, _ = publish_once(rig, end=OBSERVED + timedelta(seconds=60))

    verdict = verify_signed(judging(rig, first_signed, first))

    assert (first.sequence, second.sequence) == (1, 2)
    assert status(verdict, "evidence_anchor") == (
        "fail",
        ("superseded: the anchor is at sequence 2",),
    )
    assert verdict.status == "unsafe"


def test_a_rolled_back_store_after_restart_never_verifies_the_old_evidence(
    rig: ObserverRig,
) -> None:
    first, first_signed = publish_once(rig)
    saved = rig.tmp / "store-after-1"
    shutil.copytree(rig.anchor.store.location, saved)
    publish_once(rig, end=OBSERVED + timedelta(seconds=60))
    shutil.rmtree(rig.anchor.store.location)
    shutil.copytree(saved, rig.anchor.store.location)

    verdict = verify_signed(judging(rig, first_signed, first))

    assert status(verdict, "evidence_anchor")[0] == "unknown"
    assert "anchor not current" in status(verdict, "evidence_anchor")[1][0]
    assert verdict.status != "verified"


def test_two_evidences_under_one_sequence_are_equivocation(rig: ObserverRig) -> None:
    announced, _ = publish_once(rig)
    rival, rival_signed = observe_once(
        rig, end=OBSERVED + timedelta(seconds=5), sequence=announced.sequence
    )

    verdict = verify_signed(judging(rig, rival_signed, rival))

    assert status(verdict, "evidence_anchor") == (
        "fail",
        ("equivocation: sequence 1 anchors other evidence",),
    )


def test_signed_but_never_announced_evidence_is_not_anchored(rig: ObserverRig) -> None:
    evidence, signed = observe_once(rig)

    verdict = verify_signed(judging(rig, signed, evidence))

    assert status(verdict, "evidence_anchor") == (
        "unknown",
        ("not anchored yet: the anchor is at sequence 0",),
    )
    assert verdict.status == "incomplete"


def test_without_a_selected_observer_log_there_is_no_anchor(rig: ObserverRig) -> None:
    evidence, signed = publish_once(rig)

    verdict = verify_signed(judging(rig, signed, evidence, anchor=None))

    assert status(verdict, "evidence_anchor") == (
        "unknown",
        ("no durable anchor: no observer log is selected",),
    )
    assert verdict.status == "incomplete"


def test_an_anchor_the_engine_does_not_select_is_not_an_anchor(
    rig: ObserverRig, engine: Any
) -> None:
    evidence, signed = publish_once(rig)
    engine(Build(rig.tmp / "nowhere", "0" * 64, rig.root.sha256))

    assert status(verify_signed(judging(rig, signed, evidence)), "evidence_anchor")[0] == "unknown"


def test_an_observer_log_for_another_repository_is_not_this_anchor(
    tmp_path: Path, engine: Any
) -> None:
    other = make_observer(tmp_path, repository="bartoszkobylinski/lovverk")
    engine(other.build)
    evidence, signed = publish_once(other)

    assert status(verify_signed(judging(other, signed, evidence)), "evidence_anchor") == (
        "fail",
        ("the anchor log is not this repository's observer log",),
    )


# --- freshness, completeness, privilege ----------------------------------------------------------


def test_expired_evidence_is_refused(rig: ObserverRig) -> None:
    evidence, signed = publish_once(rig)
    late = evidence.ended_at + timedelta(seconds=121)

    verdict = verify_signed(judging(rig, signed, evidence, now=late, anchor=rig.at(late)))

    assert status(verdict, "evidence_window")[0] == "fail"
    assert verdict.status == "unsafe"


def test_a_missing_ruleset_page_is_never_verified(rig: ObserverRig) -> None:
    config = observer_config()
    template = ruleset(config, TAGS)
    config["rulesets"] += [
        {**template, "id": 7_000_000 + i, "enforcement": "disabled"} for i in range(97)
    ]
    evidence, signed = publish_once(rig, config=config)

    verdict = verify_signed(judging(rig, signed, evidence))

    assert status(verdict, "observation_complete")[0] == "unknown"
    assert verdict.status == "incomplete"


def test_an_unreadable_ruleset_detail_is_never_verified(rig: ObserverRig) -> None:
    config = observer_config()
    config["status"][ruleset_path(expectation(), TAGS)] = 404
    evidence, signed = publish_once(rig, config=config)

    assert verify_signed(judging(rig, signed, evidence)).status != "verified"


@pytest.mark.parametrize(
    ("permissions", "reason"),
    [
        ({"administration": "read", "metadata": "read"}, "observer scope"),
        ({"metadata": "read"}, "observer scope"),
        ({"administration": "write", "metadata": "read", "contents": "write"}, "observer scope"),
    ],
)
def test_an_observer_with_the_wrong_privileges_is_refused(
    rig: ObserverRig, permissions: dict[str, str], reason: str
) -> None:
    config = observer_config()
    config["grant"]["permissions"] = permissions
    if permissions.get("administration") != "write":
        for r in config["rulesets"]:
            r.pop("bypass_actors")
    evidence, signed = publish_once(rig, config=config)

    verdict = verify_signed(judging(rig, signed, evidence))

    assert status(verdict, "observer_privilege")[0] == "fail"
    assert reason in status(verdict, "observer_privilege")[1][0]
    assert verdict.status == "unsafe"


def test_a_stated_scope_the_recorded_grant_contradicts_is_refused(rig: ObserverRig) -> None:
    evidence, _ = observe_once(rig)
    lying = evidence.model_copy(
        update={"credential_scope": {"administration": "write", "metadata": "read"}}
    )
    responses = tuple(
        r.model_copy(
            update={
                "body": {
                    **r.body,
                    "permissions": {
                        "administration": "write",
                        "metadata": "read",
                        "contents": "write",
                    },
                }
            }
        )
        if r.path == "reader_grant"
        else r
        for r in evidence.observation.responses
    )
    lying = lying.model_copy(
        update={"observation": evidence.observation.model_copy(update={"responses": responses})}
    )
    data = evidence_bytes(lying)
    signed = SignedEvidence(data, ssh_sign(rig.observer, data, OBSERVATION_NAMESPACE))

    assert (
        "the recorded grant does not match the stated scope"
        in status(verify_signed(judging(rig, signed, lying)), "observer_privilege")[1]
    )


@pytest.mark.parametrize(
    "actor",
    [
        {"actor_id": 9, "actor_type": "Bot", "bypass_mode": "always"},
        {"actor_type": "Integration", "bypass_mode": "always"},
        {"actor_id": None, "actor_type": "User", "bypass_mode": "always"},
    ],
)
def test_an_unknown_bypass_identity_is_refused(rig: ObserverRig, actor: dict[str, Any]) -> None:
    config = observer_config()
    ruleset(config, TAGS)["bypass_actors"] = [actor]
    evidence, signed = publish_once(rig, config=config)

    verdict = verify_signed(judging(rig, signed, evidence))

    assert status(verdict, "observer_privilege")[0] == "fail"
    assert status(verdict, "tag_no_update")[0] == "unknown"


def test_evidence_never_holds_a_token() -> None:
    config = observer_config()
    config["installation"]["access_token"] = "_".join(
        ("ghs", "x" * 36)
    )  # synthetic, built at run time
    table = responses(config)

    with pytest.raises(ValueError, match="never holds a secret"):
        capture(
            observation_expectation(),
            (lambda p: table.get(p, (404, {})), config["grant"]),
            Clock(OBSERVED),
            (1, "a" * 64),
        )


def test_the_recorded_grant_drops_the_token(rig: ObserverRig) -> None:
    evidence, signed = observe_once(rig)

    assert b"ghs_" not in signed.data
    grant = next(r for r in evidence.observation.responses if r.path == "reader_grant")
    assert "token" not in grant.body


# --- capture to send ----------------------------------------------------------------------------


def test_rules_changed_between_capture_and_send_are_refused(rig: ObserverRig) -> None:
    evidence, signed = publish_once(rig)
    changed = safe_config()
    ruleset(changed, TAGS)["enforcement"] = "disabled"
    ruleset(changed, TAGS)["updated_at"] = (evidence.ended_at + timedelta(seconds=10)).isoformat()

    verdict = verify_signed(
        judging(
            rig,
            signed,
            evidence,
            send=send_read(changed, evidence.ended_at + timedelta(seconds=20)),
        )
    )

    assert status(verdict, "send_recheck") == (
        "unknown",
        ("rules changed between capture and send",),
    )
    assert verdict.status == "incomplete"


def test_no_send_recheck_is_never_verified(rig: ObserverRig) -> None:
    evidence, signed = publish_once(rig)

    assert (
        status(verify_signed(judging(rig, signed, evidence, send=None)), "send_recheck")[0]
        == "unknown"
    )


def test_a_send_read_older_than_the_capture_does_not_count(rig: ObserverRig) -> None:
    evidence, signed = publish_once(rig)
    early = send_read(end=evidence.started_at - timedelta(seconds=5))

    assert (
        status(verify_signed(judging(rig, signed, evidence, send=early)), "send_recheck")[0]
        == "unknown"
    )


# --- rotation and revocation ---------------------------------------------------------------------


def test_a_rotated_observer_key_signs_the_next_evidence(rig: ObserverRig) -> None:
    publish_once(rig)
    evidence, signed = publish_once(
        rig,
        end=OBSERVED + timedelta(seconds=60),
        signer=KeySigner("observer-app-rotated", rig.rotated),
    )

    assert verify_signed(judging(rig, signed, evidence)).status == "verified"


def test_a_revoked_observer_key_signs_nothing(rig: ObserverRig, engine: Any) -> None:
    revoked = parse_trust_root(
        (rig.tmp / "root" / "policy-signers").read_bytes(), f"{rig.observer.public}\n".encode()
    )
    rig.root = revoked
    rig.anchor = rig.anchor._replace(log=rig.anchor.log._replace(root=revoked))
    engine(Build(rig.build.directory, rig.build.registry_sha256, revoked.sha256))
    evidence, signed = publish_once(rig)

    verdict = verify_signed(judging(rig, signed, evidence))

    assert status(verdict, "evidence_signature") == ("fail", ("signer_key_revoked",))
    assert verdict.status == "unsafe"


def test_an_unpinned_trust_root_is_not_an_anchor_for_signatures(
    rig: ObserverRig, engine: Any
) -> None:
    evidence, signed = publish_once(rig)
    engine(Build(rig.build.directory, rig.build.registry_sha256, "0" * 64))

    assert status(verify_signed(judging(rig, signed, evidence)), "evidence_signature") == (
        "unknown",
        ("trust root not engine-pinned",),
    )


# --- no supplied verdict -------------------------------------------------------------------------


def test_a_signed_verdict_claiming_more_than_its_requirements_cannot_be_built(
    rig: ObserverRig,
) -> None:
    evidence, signed = observe_once(rig)
    honest = verify_signed(judging(rig, signed, evidence))

    with pytest.raises(ValueError, match="follows from the requirements"):
        SignedProtectionVerdict.model_validate({**honest.model_dump(), "status": "verified"})
    with pytest.raises(ForarbeiderRefusedError, match="github_signed_protection_incomplete"):
        require_signed_verified(judging(rig, signed, evidence))


def test_judging_carries_no_result_field() -> None:
    assert set(Judging._fields) == {"signed", "root", "expectation", "anchor", "send", "now"}
    assert "verdict" not in canonical_text(observation_expectation())


def test_the_signed_payload_is_exactly_what_the_observer_signs(rig: ObserverRig) -> None:
    evidence, signed = observe_once(rig)

    assert signed == sign(evidence, rig.signer)._replace(signature=signed.signature)
    assert signed.data == evidence_bytes(evidence)


def test_an_observer_key_is_a_role_of_its_own(tmp_path: Path) -> None:
    key = new_key(tmp_path, "both")
    for namespaces in (
        f"{LOG_NAMESPACE},{OBSERVATION_NAMESPACE}",
        f"{OBSERVATION_NAMESPACE},lovspor-forarbeider-checkpoint",
    ):
        line = signer_line("both", key, namespaces)
        with pytest.raises(ForarbeiderRefusedError, match="exactly one role"):
            parse_trust_root(f"{line}\n".encode(), b"")
    alone = parse_trust_root(f"{signer_line('obs', key, OBSERVATION_NAMESPACE)}\n".encode(), b"")
    assert alone.entries[0].role == "protection_observer"
