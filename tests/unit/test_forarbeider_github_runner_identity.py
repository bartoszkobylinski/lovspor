"""AR7c-4A: the path-A runner's identity comes from authorities that can establish it (#1071).

Signatures are real ``ssh-keygen`` signatures in a real trust root, and the
signed verdicts are anchored in a real witness log on a bare Git authority.
GitHub is a recorded-shape fixture (``forarbeider_github_runner_support``)
that applies the token rules of GitHub's REST documentation. It proves the
verifier's rules, not GitHub's behaviour.
"""

from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from lovspor.forarbeider import github_runner_identity, policy_trust, witness_log_registry
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.github_observation_models import EVIDENCE_VERSION
from lovspor.forarbeider.github_protection_models import Requirement
from lovspor.forarbeider.github_runner_identity import (
    RunnerRead,
    SignedRunnerReport,
    load_runner_approval,
    report_bytes,
    runner_challenge,
    runner_identity,
)
from lovspor.forarbeider.github_runner_identity_models import (
    AUTHORITY,
    RUNNER_BEYOND,
    installation_repositories_path,
    repository_installation_path,
    runner_reads,
)
from lovspor.forarbeider.policy_trust import OBSERVATION_NAMESPACE, RUNNER_IDENTITY_NAMESPACE
from lovspor.forarbeider.publication_execution_models import AppIdentity
from lovspor.forarbeider.version_models import canonical_text
from tests.unit.forarbeider_github_observation_support import (
    OBSERVER,
    ObserverRig,
    judged,
    make_observer,
    publish_once,
)
from tests.unit.forarbeider_github_protection_support import (
    OBSERVED,
    REPO,
    REPO_ID,
    expectation,
)
from tests.unit.forarbeider_github_runner_support import (
    APPROVED,
    RUNNER,
    RunnerGitHub,
    approval,
    report_of,
    signed_report,
)

END = OBSERVED + timedelta(seconds=10)
NOW = END + timedelta(seconds=5)


@pytest.fixture(scope="module")
def rig(tmp_path_factory: pytest.TempPathFactory) -> ObserverRig:
    return make_observer(tmp_path_factory.mktemp("runner"))


@pytest.fixture
def anchored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ObserverRig:
    """A fresh observer rig whose engine build selects its log, for full signed verdicts."""
    built = make_observer(tmp_path)
    monkeypatch.setattr(witness_log_registry, "_DIRECTORY", built.build.directory)
    monkeypatch.setattr(
        witness_log_registry, "ENGINE_LOG_REGISTRY_SHA256", built.build.registry_sha256
    )
    monkeypatch.setattr(policy_trust, "ENGINE_TRUST_ROOT_SHA256", built.build.trust_root_sha256)
    return built


def judge(rig: ObserverRig, read: RunnerRead | None, **exp: Any) -> Requirement:
    return runner_identity(expectation(**exp), rig.root, read, NOW)


def read_of(
    rig: ObserverRig,
    github: RunnerGitHub | None = None,
    key: str = "runner",
    **changes: Any,
) -> RunnerRead:
    report = report_of(github, END)
    return RunnerRead(signed_report(rig.runner_keys[key], report), approval(**changes))


def outcome(found: Requirement) -> tuple[str, str]:
    return found.status, " ".join(found.reasons)


# --- the matching runner ------------------------------------------------------------------------


def test_agreeing_runner_report_and_owner_approval_pass(rig: ObserverRig) -> None:
    assert outcome(judge(rig, read_of(rig))) == ("pass", "")


def test_a_signed_verdict_verifies_only_with_the_runner_read(anchored: ObserverRig) -> None:
    evidence, signed = publish_once(anchored)

    with_runner = judged(anchored, signed, evidence)
    without = judged(anchored, signed, evidence, runner=None)

    assert with_runner.status == "verified", [
        r for r in with_runner.requirements if r.status != "pass"
    ]
    assert without.status == "incomplete"
    assert [r.status for r in without.requirements if r.name == "runner_identity"] == ["unknown"]


# --- endpoint selection -------------------------------------------------------------------------


def test_each_runner_read_uses_the_token_type_github_documents() -> None:
    assert runner_reads(RUNNER, REPO) == (
        ("/app", "jwt"),
        (f"/app/installations/{RUNNER.installation_id}", "jwt"),
        (f"/repos/{REPO}/installation", "jwt"),
        ("/installation/repositories?per_page=100", "installation"),
    )
    assert not any(path.startswith("/user/") for path, _ in runner_reads(RUNNER, REPO))


def test_an_installation_token_on_a_jwt_only_endpoint_is_refused(rig: ObserverRig) -> None:
    github = RunnerGitHub()
    report = report_of(github, END)
    wrong = dict(report.tokens) | {repository_installation_path(REPO): "installation"}
    status, body = github.read(repository_installation_path(REPO), "installation")
    responses = tuple(
        r.model_copy(update={"status": status, "body": body})
        if r.path == repository_installation_path(REPO)
        else r
        for r in report.responses
    )
    misread = report.model_copy(update={"tokens": wrong, "responses": responses})
    signed = signed_report(rig.runner_keys["runner"], misread)

    found = judge(rig, RunnerRead(signed, approval()))

    assert status == 401
    assert found.status == "unknown"
    assert "not exactly" in found.reasons[0]


def test_a_jwt_on_the_installation_token_endpoint_is_unread(rig: ObserverRig) -> None:
    github = RunnerGitHub()
    status, _ = github.read(installation_repositories_path(), "jwt")
    github.overrides[installation_repositories_path()] = (status, {"message": "refused"})

    found = judge(rig, read_of(rig, github))

    assert status == 401
    assert outcome(found)[0] == "unknown"
    assert "could not read" in found.reasons[0]


def test_a_user_token_endpoint_is_never_runner_evidence(rig: ObserverRig) -> None:
    github = RunnerGitHub()
    user = f"/user/installations/{RUNNER.installation_id}/repositories?per_page=100"
    status, body = github.read(user, "installation")
    report = report_of(github, END)
    planted = report.responses[-1].model_copy(update={"path": user, "status": 200, "body": {}})
    added = (*report.responses, planted)
    claimed = report.model_copy(
        update={"responses": added, "tokens": dict(report.tokens) | {user: "installation"}}
    )

    found = judge(rig, RunnerRead(signed_report(rig.runner_keys["runner"], claimed), approval()))

    assert (status, body["message"]) == (403, "Resource not accessible by integration")
    assert found.status == "unknown"
    assert "user-access-token endpoints are never runner evidence" in found.reasons[0]


# --- actor identity -----------------------------------------------------------------------------


def test_the_observers_installation_is_never_taken_for_the_runners(rig: ObserverRig) -> None:
    """The observer's JWT on the runner pages shows the observer's own installation."""
    as_observer = RunnerGitHub(caller=OBSERVER)

    found = judge(rig, read_of(rig, as_observer))

    assert found.status in {"fail", "unknown"}
    assert found.status != "pass"


def test_an_observer_key_cannot_sign_a_runner_report(rig: ObserverRig) -> None:
    report = report_of(None, END)
    by_observer = signed_report(rig.observer, report, OBSERVATION_NAMESPACE)
    in_runner_space = signed_report(rig.observer, report, RUNNER_IDENTITY_NAMESPACE)

    assert outcome(judge(rig, RunnerRead(by_observer, approval())))[1].startswith(
        "runner report signature: signature_namespace_mismatch"
    )
    assert (
        "signer_role_not_permitted"
        in outcome(judge(rig, RunnerRead(in_runner_space, approval())))[1]
    )


def test_a_substituted_runner_app_fails(rig: ObserverRig) -> None:
    other = AppIdentity(app_id=RUNNER.app_id + 1, slug="lovspor-other", installation_id=5)

    found = judge(rig, read_of(rig, RunnerGitHub(caller=other)))

    # Another App's JWT cannot read the pinned installation: nothing to compare, never a pass.
    assert found.status == "unknown"
    assert f"/app/installations/{RUNNER.installation_id}" in found.reasons[0]


@pytest.mark.parametrize("key", ["foreign", "unbound"])
def test_a_key_not_bound_to_the_runner_app_proves_nothing(rig: ObserverRig, key: str) -> None:
    found = judge(rig, read_of(rig, key=key))

    assert outcome(found) == (
        "unknown",
        "runner report signed by a key not bound to the runner App",
    )


def test_a_report_naming_another_runner_fails(rig: ObserverRig) -> None:
    other = AppIdentity(app_id=RUNNER.app_id, slug=RUNNER.slug, installation_id=9)
    report = report_of(RunnerGitHub(), END, runner=other)

    found = judge(rig, RunnerRead(signed_report(rig.runner_keys["runner"], report), approval()))

    assert outcome(found) == ("fail", "the runner report names another runner than the pin")


def test_a_tampered_report_is_not_evidence(rig: ObserverRig) -> None:
    signed = signed_report(rig.runner_keys["runner"], report_of(None, END))
    tampered = signed._replace(data=signed.data.replace(b'"selected"', b'"all"', 1))

    assert judge(rig, RunnerRead(tampered, approval())).status == "unknown"


# --- installation id, scope, permissions, suspension --------------------------------------------


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("id", RUNNER.installation_id + 1),
        ("app_id", RUNNER.app_id + 1),
        ("app_slug", "someone-else"),
        ("permissions", {"contents": "write", "metadata": "read", "administration": "write"}),
        ("permissions", {"contents": "write", "metadata": "read", "workflows": "write"}),
        ("repository_selection", "all"),
        ("suspended_at", "2026-11-29T11:00:00Z"),
        ("account", {"login": "someone", "type": "Organization"}),
    ],
)
def test_a_runner_installation_other_than_the_approved_one_fails(
    rig: ObserverRig, field: str, value: object
) -> None:
    github = RunnerGitHub()
    github.installation[field] = value

    assert judge(rig, read_of(rig, github)).status == "fail"


def test_a_replaced_installation_on_the_repository_fails(rig: ObserverRig) -> None:
    github = RunnerGitHub()
    github.overrides[repository_installation_path(REPO)] = (
        200,
        {"id": RUNNER.installation_id + 1, "app_id": RUNNER.app_id},
    )

    found = judge(rig, read_of(rig, github))

    assert found.status == "fail"
    assert any("repository_installation" in reason for reason in found.reasons)


def test_a_widened_repository_scope_fails(rig: ObserverRig) -> None:
    github = RunnerGitHub()
    github.repositories.append({"id": 1, "full_name": "bartoszkobylinski/lovverk"})

    found = judge(rig, read_of(rig, github))

    assert found.status == "fail"
    assert any(reason.startswith("repositories is (2,") for reason in found.reasons)


def test_a_widened_app_registration_or_report_grant_fails(rig: ObserverRig) -> None:
    registered = RunnerGitHub(
        app_permissions={"contents": "write", "metadata": "read", "administration": "write"}
    )
    granted = RunnerGitHub()
    granted.grant["permissions"] = {"contents": "write", "metadata": "read"}

    assert judge(rig, read_of(rig, registered)).status == "fail"
    assert any("report_grant" in r for r in judge(rig, read_of(rig, granted)).reasons)


def test_the_runner_is_never_approved_with_administration_write() -> None:
    with pytest.raises(ValidationError, match="exactly contents: write"):
        approval(permissions={"contents": "write", "metadata": "read", "administration": "write"})
    with pytest.raises(ValidationError, match="exactly the publication repository"):
        approval(repository_ids=(REPO_ID, 1))


# --- independent authority ----------------------------------------------------------------------


def test_a_runner_self_report_alone_never_passes(rig: ObserverRig) -> None:
    signed = signed_report(rig.runner_keys["runner"], report_of(None, END))

    found = judge(rig, RunnerRead(signed, None, "runner_approval_absent"))

    assert outcome(found) == (
        "unknown",
        "no owner approval of the runner installation: runner_approval_absent",
    )


def test_no_runner_read_or_no_report_is_unknown(rig: ObserverRig) -> None:
    assert judge(rig, None).status == "unknown"
    assert outcome(judge(rig, RunnerRead(None, approval()))) == ("unknown", "no runner report")


def test_a_stale_owner_approval_is_unknown(rig: ObserverRig) -> None:
    expired = approval(approved_at=APPROVED - timedelta(days=40), valid_until=APPROVED)

    found = judge(
        rig,
        read_of(
            rig, valid_until=APPROVED - timedelta(days=1), approved_at=APPROVED - timedelta(days=40)
        ),
    )

    assert found.status == "unknown"
    assert "not current" in found.reasons[0]
    assert runner_identity(expectation(), rig.root, RunnerRead(None, expired), NOW).status == (
        "unknown"
    )


def test_an_approval_longer_than_ninety_days_cannot_be_built() -> None:
    with pytest.raises(ValidationError, match="MAX_APPROVAL_DAYS"):
        approval(valid_until=APPROVED + timedelta(days=91))


def test_a_report_older_than_the_approval_or_than_its_window_is_unknown(rig: ObserverRig) -> None:
    after = approval(approved_at=END + timedelta(seconds=1), valid_until=END + timedelta(days=1))
    signed = signed_report(rig.runner_keys["runner"], report_of(None, END))

    predates = runner_identity(
        expectation(), rig.root, RunnerRead(signed, after), NOW + timedelta(seconds=2)
    )
    late = runner_identity(
        expectation(), rig.root, RunnerRead(signed, approval()), END + timedelta(minutes=3)
    )

    assert "predates the owner approval" in predates.reasons[0]
    assert late.status == "unknown"


def test_an_approval_for_another_runner_or_repository_fails(rig: ObserverRig) -> None:
    other = AppIdentity(app_id=RUNNER.app_id + 1, slug="other", installation_id=1)

    assert judge(rig, read_of(rig, runner=other)).status == "fail"
    assert (
        judge(rig, read_of(rig, repository_id=REPO_ID + 1, repository_ids=(REPO_ID + 1,))).status
        == "fail"
    )


def test_a_report_about_another_repository_fails(rig: ObserverRig) -> None:
    report = report_of(None, END).model_copy(update={"repository_id": REPO_ID + 1})

    found = judge(rig, RunnerRead(signed_report(rig.runner_keys["runner"], report), approval()))

    assert outcome(found) == ("fail", "the runner report is about another repository")


def test_path_b_has_no_github_authority_for_its_publisher(rig: ObserverRig) -> None:
    found = judge(rig, read_of(rig), path="B", runner=None)

    assert outcome(found) == (
        "unknown",
        "path B: the publishing principal is not a GitHub App; no GitHub authority names it",
    )


def test_every_identity_field_names_its_authorities() -> None:
    assert set(AUTHORITY) == {
        "runner_app_id_and_slug",
        "installation_id",
        "installation_repository_scope",
        "installation_permissions",
        "installation_not_suspended",
        "repository_numeric_id",
        "path_a_publishing_identity",
    }
    runner_side = {k for k, v in AUTHORITY.items() if "B_runner_reported" in v}
    assert all(
        "C_owner_approved" in AUTHORITY[k] for k in runner_side - {"installation_not_suspended"}
    )


# --- the owner approval is the engine's, never a caller's ---------------------------------------


def write_approval(
    tmp: Path, monkeypatch: pytest.MonkeyPatch, data: bytes, pin: str | None
) -> None:
    (tmp / github_runner_identity.APPROVAL_FILE).write_bytes(data)
    monkeypatch.setattr(github_runner_identity, "_DIRECTORY", tmp)
    monkeypatch.setattr(github_runner_identity, "ENGINE_RUNNER_APPROVAL_SHA256", pin)


def test_the_shipped_engine_has_no_runner_approval() -> None:
    assert github_runner_identity.ENGINE_RUNNER_APPROVAL_SHA256 is None
    with pytest.raises(ForarbeiderRefusedError, match="runner_approval_absent"):
        load_runner_approval()


def test_only_the_pinned_canonical_approval_loads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = canonical_text(approval()).encode()
    write_approval(tmp_path, monkeypatch, data, sha256(data).hexdigest())
    assert load_runner_approval() == approval()

    write_approval(tmp_path, monkeypatch, data, "0" * 64)
    with pytest.raises(ForarbeiderRefusedError, match="runner_approval_not_engine_pinned"):
        load_runner_approval()

    loose = data.replace(b'"User"', b' "User"', 1)
    write_approval(tmp_path, monkeypatch, loose, sha256(loose).hexdigest())
    with pytest.raises(ForarbeiderRefusedError, match="not canonical"):
        load_runner_approval()


# --- versioning ---------------------------------------------------------------------------------


def test_retired_evidence_version_1_is_refused_by_name(anchored: ObserverRig) -> None:
    evidence, signed = publish_once(anchored)
    old = signed._replace(
        data=signed.data.replace(EVIDENCE_VERSION.encode(), b"github-protection-evidence/1")
    )

    verdict = judged(anchored, old, evidence)

    assert EVIDENCE_VERSION == "github-protection-evidence/2"
    assert verdict.status == "incomplete"
    assert all("retired (#1071)" in r.reasons[0] for r in verdict.requirements)


def test_every_signed_verdict_names_what_the_runner_authorities_cannot_prove(
    anchored: ObserverRig,
) -> None:
    evidence, signed = publish_once(anchored)

    verdict = judged(anchored, signed, evidence)

    assert verdict.status == "verified"
    assert set(RUNNER_BEYOND) <= set(verdict.beyond_github_api)
    assert "no_rest_endpoint_shows_another_apps_installation_on_a_personal_account" in RUNNER_BEYOND


# --- AR7c-5: a report answers one attempt's challenge -----------------------------------------


def test_a_report_answering_the_attempt_challenge_passes(rig: ObserverRig) -> None:
    challenge = runner_challenge("a" * 64, "b" * 64)
    report = report_of(None, END, nonce=challenge)
    read = RunnerRead(signed_report(rig.runner_keys["runner"], report), approval())

    assert judge(rig, read._replace(challenge=challenge)).status == "pass"


def test_a_genuine_report_for_another_attempt_is_unknown(rig: ObserverRig) -> None:
    """The RED: a fresh, signed, matching report made for attempt A, offered for attempt B."""
    made_for = runner_challenge("a" * 64, "b" * 64)
    report = report_of(None, END, nonce=made_for)
    read = RunnerRead(signed_report(rig.runner_keys["runner"], report), approval())

    found = judge(rig, read._replace(challenge=runner_challenge("c" * 64, "b" * 64)))

    assert outcome(found) == (
        "unknown",
        "the runner report does not answer this attempt's challenge",
    )


def test_the_challenge_is_checked_only_after_the_signature(rig: ObserverRig) -> None:
    """An unsigned report is refused for its signature, never judged by its nonce."""
    challenge = runner_challenge("a" * 64, "b" * 64)
    report = report_of(None, END, nonce=challenge)
    unsigned = RunnerRead(SignedRunnerReport(report_bytes(report), b""), approval(), "", challenge)

    assert outcome(judge(rig, unsigned))[1].startswith("runner report signature")


def test_the_challenge_is_domain_separated_and_ordered() -> None:
    assert runner_challenge("a" * 64, "b" * 64) != runner_challenge("b" * 64, "a" * 64)
    assert runner_challenge("a" * 64, "b" * 64) == runner_challenge("a" * 64, "b" * 64)
    assert len(runner_challenge("a", "b")) == 64
