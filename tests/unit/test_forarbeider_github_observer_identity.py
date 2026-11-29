"""AR7c-2 review: the observation's signing key must be bound to the declared observer App.

Three things are separate:

- the **observer role**: any key the trust root lists for the observation
  namespace;
- the **approved observer**: the reviewed App identity in the expectation;
- the **authorized signing key**: a key whose reviewed trust-root principal
  names that App, ``observer-app-<app id>`` or ``observer-app-<app id>.<label>``.

A key with the right namespace must not stand for every observer App. All
signatures are real ``ssh-keygen`` signatures, the anchor is a real selected
witness log on a bare Git authority, and nothing is mocked.
"""

import multiprocessing
import pickle
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import policy_trust, witness_log_registry
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.github_observation import (
    SignedEvidence,
    evidence_bytes,
    require_signed_verified,
    verify_signed,
)
from lovspor.forarbeider.github_observation_models import SIGNED_BEYOND, ProtectionEvidence
from lovspor.forarbeider.policy_trust import LOG_NAMESPACE
from tests.unit.forarbeider_authorization_support import sign as ssh_sign
from tests.unit.forarbeider_execution_support import KeySigner
from tests.unit.forarbeider_github_observation_support import (
    OBSERVER,
    OTHER_OBSERVER,
    ObserverRig,
    judging,
    make_observer,
    observation_expectation,
    observe_once,
    publish_once,
    send_read,
)
from tests.unit.forarbeider_github_protection_support import OBSERVED
from tests.unit.forarbeider_log_selection_support import Build, install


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


def signature_of(verdict: Any) -> tuple[str, tuple[str, ...]]:
    found = next(r for r in verdict.requirements if r.name == "evidence_signature")
    return found.status, found.reasons


def signed_by(rig: ObserverRig, key: str) -> KeySigner:
    return KeySigner(key, getattr(rig, key))


# --- the review finding ---------------------------------------------------------------------------


def test_correct_observer_with_its_own_key_verifies(rig: ObserverRig) -> None:
    evidence, signed = publish_once(rig)

    assert verify_signed(judging(rig, signed, evidence)).status == "verified"


def test_observer_b_signed_with_observer_a_key_is_refused(rig: ObserverRig) -> None:
    """B's evidence, B's App, B's anchor slot, but A's genuine observation key."""
    evidence, signed = publish_once(rig, signer=signed_by(rig, "other"))

    verdict = verify_signed(judging(rig, signed, evidence))

    assert evidence.observer == OBSERVER
    assert signature_of(verdict) == (
        "fail",
        (f"signing key bound to observer-app-{OTHER_OBSERVER.app_id}, not {OBSERVER.app_id}",),
    )
    assert verdict.status == "unsafe"
    with pytest.raises(ForarbeiderRefusedError, match="github_signed_protection_unsafe"):
        require_signed_verified(judging(rig, signed, evidence))


def test_two_approved_observers_each_sign_only_their_own_evidence(rig: ObserverRig) -> None:
    other = observation_expectation(OTHER_OBSERVER)
    own, own_signed = publish_once(rig, app=OTHER_OBSERVER, signer=signed_by(rig, "other"))
    stolen, stolen_signed = publish_once(
        rig, end=OBSERVED + timedelta(seconds=60), app=OTHER_OBSERVER, signer=rig.signer
    )

    assert own.observer == stolen.observer == OTHER_OBSERVER
    own_verdict = verify_signed(judging(rig, own_signed, own, expectation=other, anchor=None))
    stolen_verdict = verify_signed(judging(rig, stolen_signed, stolen, expectation=other))
    assert signature_of(own_verdict) == ("pass", ())
    assert signature_of(stolen_verdict)[0] == "fail"
    assert stolen_verdict.status == "unsafe"


def test_the_binding_is_to_the_expected_observer_not_the_declared_one(rig: ObserverRig) -> None:
    """A's own evidence, A's own key, judged for observer B: the signature is not B's."""
    evidence, signed = observe_once(rig, app=OTHER_OBSERVER, signer=signed_by(rig, "other"))

    verdict = verify_signed(judging(rig, signed, evidence))

    assert signature_of(verdict) == (
        "fail",
        (f"signing key bound to observer-app-{OTHER_OBSERVER.app_id}, not {OBSERVER.app_id}",),
    )


def test_a_rotated_key_of_the_same_observer_verifies(rig: ObserverRig) -> None:
    publish_once(rig)
    evidence, signed = publish_once(
        rig, end=OBSERVED + timedelta(seconds=60), signer=signed_by(rig, "rotated")
    )

    assert verify_signed(judging(rig, signed, evidence)).status == "verified"


@pytest.mark.parametrize("key", ["unbound", "lookalike"])
def test_a_key_whose_principal_names_no_observer_app_is_refused(rig: ObserverRig, key: str) -> None:
    evidence, signed = publish_once(rig, signer=signed_by(rig, key))

    verdict = verify_signed(judging(rig, signed, evidence))

    assert signature_of(verdict) == ("fail", ("signing key is bound to no observer App",))
    assert verdict.status == "unsafe"


@pytest.mark.parametrize(
    ("revoked", "windows", "reason"),
    [
        (("observer",), None, "signer_key_revoked"),
        ((), {"observer": ("20260101000000Z", "20261129000000Z")}, "signer_key_outside_validity"),
    ],
)
def test_a_revoked_or_expired_bound_key_signs_nothing(
    tmp_path: Path, engine: Any, revoked: tuple[str, ...], windows: Any, reason: str
) -> None:
    built = make_observer(tmp_path, revoked=revoked, windows=windows)
    engine(built.build)
    evidence, signed = publish_once(built)

    assert signature_of(verify_signed(judging(built, signed, evidence))) == ("fail", (reason,))


def test_the_bound_key_under_another_namespace_is_refused(rig: ObserverRig) -> None:
    evidence, _ = observe_once(rig)
    data = evidence_bytes(evidence)
    signed = SignedEvidence(data, ssh_sign(rig.observer, data, LOG_NAMESPACE))

    assert signature_of(verify_signed(judging(rig, signed, evidence))) == (
        "fail",
        ("signature_namespace_mismatch",),
    )


def test_the_right_app_with_another_installation_is_refused(rig: ObserverRig) -> None:
    evidence, _ = observe_once(rig)
    moved = OBSERVER.model_copy(update={"installation_id": OBSERVER.installation_id + 1})
    other = evidence.model_copy(update={"observer": moved})
    data = evidence_bytes(other)
    signed = SignedEvidence(
        data, ssh_sign(rig.observer, data, "lovspor-forarbeider-protection-observation")
    )

    verdict = verify_signed(judging(rig, signed, other))

    assert signature_of(verdict) == ("pass", ())
    assert next(r for r in verdict.requirements if r.name == "evidence_scope").status == "fail"
    assert verdict.status == "unsafe"


# --- restart ----------------------------------------------------------------------------------


def _judge_in_child(build: Build, data: bytes, signature: bytes, tmp: str) -> str:
    install(build)
    rig = pickle.loads((Path(tmp) / "rig.pickle").read_bytes())  # noqa: S301 - the test's own file
    evidence = ProtectionEvidence.model_validate_json(data)
    return verify_signed(judging(rig, SignedEvidence(data, signature), evidence)).status


def test_a_fresh_interpreter_with_the_genuine_anchor_still_refuses_the_substitution(
    rig: ObserverRig,
) -> None:
    good, good_signed = publish_once(rig)
    bad, bad_signed = publish_once(
        rig, end=OBSERVED + timedelta(seconds=60), signer=signed_by(rig, "other")
    )
    (rig.tmp / "rig.pickle").write_bytes(pickle.dumps(rig))

    with multiprocessing.get_context("spawn").Pool(1) as pool:
        bad_status = pool.apply(
            _judge_in_child, (rig.build, bad_signed.data, bad_signed.signature, str(rig.tmp))
        )

    assert (good.sequence, bad.sequence) == (1, 2)
    assert bad_status == "unsafe"
    assert good_signed.data != bad_signed.data


# --- send recheck provenance ---------------------------------------------------------------------


def test_a_send_observation_has_no_provenance_and_says_so(rig: ObserverRig) -> None:
    """A caller can hand in any consistent read-only observation; the verdict names that gap."""
    evidence, signed = publish_once(rig)
    fabricated = send_read(end=evidence.ended_at + timedelta(seconds=25))

    verdict = verify_signed(judging(rig, signed, evidence, send=fabricated))

    assert next(r for r in verdict.requirements if r.name == "send_recheck").status == "pass"
    assert "send_recheck_observation_has_no_provenance_until_authorization_integration" in (
        SIGNED_BEYOND
    )
    assert verdict.beyond_github_api == SIGNED_BEYOND
