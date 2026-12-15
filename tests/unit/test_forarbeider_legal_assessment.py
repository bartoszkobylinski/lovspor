"""M11 / #1257 A3: the signed D10 legal assessment, verified fail-closed (#1260 §3.4).

Synthetic policies, evidence and throwaway SSH keys only: no production key
and no change to the shipped trust root. Every verdict also checks that
nothing is authorized or eligible, a verified assessment included.
"""

import json
from datetime import UTC, date, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from lovspor.forarbeider.legal_assessment import (
    ALWAYS_BLOCKING_V2,
    AuthorizationRequestV2,
    _coverage,
    assessment_digest,
    authorization_gate_v2,
    check_legal_assessment,
    verify_authorization_v2,
)
from lovspor.forarbeider.legal_assessment_models import (
    AutomatedPublicationApprovalV2,
    LegalAssessment,
    PolicyAuthorizationV2,
)
from lovspor.forarbeider.policy_authorization import ALWAYS_BLOCKING, SignedRecord
from lovspor.forarbeider.policy_evaluation import AttachmentDecision, evaluate_policy_v2
from lovspor.forarbeider.policy_trust import TrustRoot, load_trust_root
from lovspor.forarbeider.publication_policy import (
    PolicyProvenance,
    PublicationPolicyV2,
    RightsRuleV2,
    policy_text,
)
from lovspor.forarbeider.release_contract_models import LEGAL_QUESTIONS
from lovspor.forarbeider.span_assessment import assess_document_v2, assessment_text
from lovspor.forarbeider.span_assessment_models import Evidence, RightsClass
from tests.unit.forarbeider_authorization_support import (
    BOT_NAMESPACES,
    CHECKED_AT,
    OWNER_NAMESPACES,
    SIGNED_AT,
    VALID_FROM,
    VALID_UNTIL,
    Key,
    approval,
    new_key,
    raw,
    revocation,
    scope,
    sign,
    signed,
    signer_line,
    trust_root,
)
from tests.unit.forarbeider_policy_support import PolicyDesk
from tests.unit.forarbeider_release_support import private, said_digest
from tests.unit.forarbeider_version_support import evidence, pages

SOURCE = evidence(pages(1, 2, 3, 4))
AUTHORSHIP = Evidence.OFFICIAL_DOCUMENT_AUTHORSHIP


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Key]:
    directory = tmp_path_factory.mktemp("throwaway-keys")
    return {name: new_key(directory, name) for name in ("owner", "bot", "stranger")}


@pytest.fixture(scope="module")
def root(keys: dict[str, Key], tmp_path_factory: pytest.TempPathFactory) -> TrustRoot:
    lines = [
        signer_line("test-owner", keys["owner"], OWNER_NAMESPACES),
        signer_line("test-bot", keys["bot"], BOT_NAMESPACES),
    ]
    return trust_root(tmp_path_factory.mktemp("root"), lines)


# --- builders ---------------------------------------------------------------------------


def covered(source: Any = SOURCE) -> list[dict[str, str]]:
    pairs = {(e.rights.value, e.evidence.value) for e in assess_document_v2(source).entries}
    return [{"rights_class": r, "evidence": e} for r, e in sorted(pairs)]


def assessment(**changes: Any) -> LegalAssessment:
    assessed = assess_document_v2(SOURCE)
    version = {
        "document_id": assessed.document_id,
        "version_id": assessed.version_id,
        "assessment_sha256": assessment_digest(assessment_text(assessed).encode()),
    }
    fields: dict[str, Any] = {
        "assessment_id": "synthetic-assessment-1",
        "assessment_text_sha256": "e" * 64,
        "decided_on": date(2026, 11, 14),
        "scope": {
            "kind": "documents",
            "document_types": ["prop-l"],
            "covers": covered(),
            "documents": [version],
        },
        "answers": [{"question": q, "answer": "answered"} for q in LEGAL_QUESTIONS],
        "signed_at": SIGNED_AT,
        "valid_from": VALID_FROM,
        "valid_until": VALID_UNTIL,
    }
    return LegalAssessment.model_validate({**fields, **changes})


def policy_v2(digest: str) -> PublicationPolicyV2:
    return PublicationPolicyV2(
        policy_id="synthetic-policy",
        policy_version=2,
        document_types=("prop-l",),
        rights_rules=(
            RightsRuleV2(
                rights_class=RightsClass.OFFICIAL_TEXT,
                accepted_evidence=(Evidence.STRUCTURE, AUTHORSHIP),
                legal_basis="aandsverkloven_14_1",
            ),
            RightsRuleV2(
                rights_class=RightsClass.STATUTE_TEXT,
                accepted_evidence=(Evidence.CHAPTER_CONTEXT,),
            ),
        ),
        attachment_rules=(),
        legal_assessment_sha256=digest,
        provenance=PolicyProvenance(
            drafted_by="synthetic test", drafted_on=date(2100, 1, 1), basis=("#1257 A3",)
        ),
    )


def automated_v2(chosen: PublicationPolicyV2, approval_raw: bytes, digest: str, **changes: Any):  # type: ignore[no-untyped-def]
    fields = {
        "approval_id": "synthetic-automation-1",
        "scope": scope(chosen),  # type: ignore[arg-type]
        "policy_approval_sha256": assessment_digest(approval_raw),
        "max_documents_per_batch": 10,
        "legal_assessment_sha256": digest,
        "signed_at": SIGNED_AT,
        "valid_from": VALID_FROM,
        "valid_until": VALID_UNTIL,
    }
    return AutomatedPublicationApprovalV2.model_validate({**fields, **changes})


def request(
    owner: Key,
    legal: SignedRecord | None,
    policy_digest_override: str | None = None,
    **changes: Any,
) -> AuthorizationRequestV2:
    """The owner's three schema 2 records, bound to ``legal``'s exact bytes."""
    digest = assessment_digest(legal.record) if legal else "f" * 64
    chosen = policy_v2(policy_digest_override or digest)
    approved = signed(approval(chosen), owner)  # type: ignore[arg-type]
    fields: dict[str, Any] = {
        "policy": policy_text(chosen).encode(),
        "checked_at": CHECKED_AT,
        "policy_approval": approved,
        "automated_publication": signed(automated_v2(chosen, approved.record, digest), owner),
        "legal_assessment": legal,
    }
    return AuthorizationRequestV2(**{**fields, **changes})


def verify(offered: AuthorizationRequestV2, chosen_root: TrustRoot) -> PolicyAuthorizationV2:
    verdict = verify_authorization_v2(offered, chosen_root)
    assert (verdict.authorized, verdict.release_eligible) == (False, False)
    assert set(ALWAYS_BLOCKING_V2) <= set(verdict.blockers)
    assert "d10_legal_assessment_not_verifiable" not in verdict.blockers
    return verdict


def legal_blockers(verdict: PolicyAuthorizationV2) -> set[str]:
    return {b for b in verdict.blockers if b.startswith("legal_assessment")}


# --- verified, never authorized ---------------------------------------------------------


def test_a_signed_assessment_verifies_but_never_authorizes(
    keys: dict[str, Key], root: TrustRoot
) -> None:
    legal = signed(assessment(), keys["owner"])
    verdict = verify(request(keys["owner"], legal), root)

    assert verdict.status == "signatures_verified"
    assert verdict.legal_assessment.status == "verified"
    assert verdict.legal_assessment.record_id == "synthetic-assessment-1"
    assert verdict.legal_assessment_sha256 == assessment_digest(legal.record)
    assert legal_blockers(verdict) == set()
    assert verdict.governance.d10_legal_assessment == "signed_record_required"
    assert "trust_root_not_engine_pinned" in verdict.blockers


def test_schema_1_keeps_its_constant_d10_blocker() -> None:
    assert "d10_legal_assessment_not_verifiable" in ALWAYS_BLOCKING
    assert "d10_legal_assessment_not_verifiable" not in ALWAYS_BLOCKING_V2


# --- missing and invalid ------------------------------------------------------------------


def test_no_assessment_is_missing_evidence(keys: dict[str, Key], root: TrustRoot) -> None:
    verdict = verify(request(keys["owner"], None), root)
    assert verdict.status == "missing_evidence"
    assert legal_blockers(verdict) == {"legal_assessment_missing"}


def test_an_unsigned_assessment_is_missing(keys: dict[str, Key], root: TrustRoot) -> None:
    legal = SignedRecord(raw(assessment()), None)
    verdict = verify(request(keys["owner"], legal), root)
    assert legal_blockers(verdict) == {"legal_assessment_missing"}


@pytest.mark.parametrize("signer", ["bot", "stranger"])
def test_only_a_trust_root_owner_key_can_sign_it(
    keys: dict[str, Key], root: TrustRoot, signer: str
) -> None:
    legal = signed(assessment(), keys[signer])
    verdict = verify(request(keys["owner"], legal), root)
    assert verdict.status == "invalid"
    assert legal_blockers(verdict) == {"legal_assessment_invalid"}


def test_the_shipped_trust_root_refuses_a_key_it_does_not_list(keys: dict[str, Key]) -> None:
    legal = signed(assessment(), keys["owner"])
    verdict = verify(request(keys["owner"], legal), load_trust_root())
    assert "legal_assessment_invalid" in verdict.blockers


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"valid_until": datetime(2026, 11, 14, 11, 0, tzinfo=UTC)}, "assessment_expired"),
        ({"valid_from": datetime(2026, 11, 14, 13, 0, tzinfo=UTC)}, "assessment_not_yet_valid"),
    ],
)
def test_an_assessment_outside_its_window_is_invalid(
    keys: dict[str, Key], root: TrustRoot, changes: dict[str, Any], reason: str
) -> None:
    legal = signed(assessment(**changes), keys["owner"])
    verdict = verify(request(keys["owner"], legal), root)
    assert reason in verdict.legal_assessment.reasons
    assert legal_blockers(verdict) == {"legal_assessment_invalid"}


def test_a_revoked_assessment_is_invalid(keys: dict[str, Key], root: TrustRoot) -> None:
    legal = signed(assessment(), keys["owner"])
    withdrawn = signed(revocation("synthetic-assessment-1"), keys["owner"])
    verdict = verify(request(keys["owner"], legal, revocations=(withdrawn,)), root)
    assert "assessment_revoked" in verdict.legal_assessment.reasons
    assert legal_blockers(verdict) == {"legal_assessment_invalid"}


@pytest.mark.parametrize(
    ("at", "status", "reasons"),
    [
        (SIGNED_AT, "verified", ("signature_verified",)),
        (VALID_UNTIL, "invalid", ("assessment_expired",)),
    ],
)
def test_assessment_window_endpoints(
    keys: dict[str, Key], root: TrustRoot, at: datetime, status: str, reasons: tuple[str, ...]
) -> None:
    legal = signed(assessment(valid_from=SIGNED_AT), keys["owner"])
    check = check_legal_assessment(legal, root, at)
    assert check.status == status
    assert check.reasons == reasons


def test_bytes_changed_after_signing_are_invalid(keys: dict[str, Key], root: TrustRoot) -> None:
    good = signed(assessment(), keys["owner"])
    changed = raw(assessment(assessment_text_sha256="d" * 64))
    verdict = verify(request(keys["owner"], SignedRecord(changed, good.signature)), root)
    assert legal_blockers(verdict) == {"legal_assessment_invalid"}


def test_noncanonical_bytes_are_invalid(keys: dict[str, Key], root: TrustRoot) -> None:
    loose = raw(assessment()).replace(b"\n", b"\r\n")
    legal = SignedRecord(loose, sign(keys["owner"], loose))
    verdict = verify(request(keys["owner"], legal), root)
    assert verdict.legal_assessment.reasons == ("record_noncanonical",)


def test_an_assessment_never_verifies_as_another_record(
    keys: dict[str, Key], root: TrustRoot
) -> None:
    legal = signed(assessment(), keys["owner"])
    verdict = verify(request(keys["owner"], legal, policy_approval=legal), root)
    assert verdict.policy_approval.reasons == ("record_malformed",)


# --- answers and bindings -----------------------------------------------------------------


def test_an_unresolved_answer_blocks_by_name(keys: dict[str, Key], root: TrustRoot) -> None:
    answers = [
        {"question": q, "answer": "unresolved" if q == "rights_section_24" else "answered"}
        for q in LEGAL_QUESTIONS
    ]
    legal = signed(assessment(answers=answers), keys["owner"])
    verdict = verify(request(keys["owner"], legal), root)
    assert verdict.unresolved_questions == ("rights_section_24",)
    assert legal_blockers(verdict) == {"legal_assessment_unresolved:rights_section_24"}


def test_a_policy_naming_another_assessment_is_a_mismatch(
    keys: dict[str, Key], root: TrustRoot
) -> None:
    legal = signed(assessment(), keys["owner"])
    verdict = verify(request(keys["owner"], legal, policy_digest_override="c" * 64), root)
    assert "legal_assessment_policy_mismatch" in legal_blockers(verdict)


def test_an_approval_naming_another_assessment_is_a_mismatch(
    keys: dict[str, Key], root: TrustRoot
) -> None:
    legal = signed(assessment(), keys["owner"])
    offered = request(keys["owner"], legal)
    chosen = policy_v2(assessment_digest(legal.record))
    assert offered.policy_approval is not None
    other = automated_v2(chosen, offered.policy_approval.record, "b" * 64)
    verdict = verify(
        request(keys["owner"], legal, automated_publication=signed(other, keys["owner"])), root
    )
    assert legal_blockers(verdict) == {"legal_assessment_reference_mismatch"}


# --- the record's shape -------------------------------------------------------------------


def test_the_record_binds_upstream_only() -> None:
    """#1260 §3.7: no policy, decision, approval or release digest, and none can be added."""
    fields = set(LegalAssessment.model_fields)
    assert not {f for f in fields if any(w in f for w in ("policy", "approval", "release"))}
    with pytest.raises(ValidationError):
        assessment(policy_sha256="a" * 64)


@pytest.mark.parametrize(
    "answers",
    [
        [{"question": q, "answer": "answered"} for q in LEGAL_QUESTIONS[:-1]],
        [{"question": q, "answer": "answered"} for q in reversed(LEGAL_QUESTIONS)],
        [{"question": q, "answer": "settled"} for q in LEGAL_QUESTIONS],
    ],
)
def test_every_question_is_answered_once_in_order(answers: list[dict[str, str]]) -> None:
    with pytest.raises(ValidationError):
        assessment(answers=answers)


@pytest.mark.parametrize(
    "scope_changes",
    [
        {"kind": "documents", "documents": []},
        {"kind": "family"},
        {"covers": []},
    ],
)
def test_the_scope_names_exactly_what_it_covers(scope_changes: dict[str, Any]) -> None:
    base = assessment().scope.model_dump(mode="json")
    with pytest.raises(ValidationError):
        assessment(scope={**base, **scope_changes})


@pytest.mark.parametrize("field", ["documents", "covers"])
def test_scope_rejects_duplicate_entries(field: str) -> None:
    base = assessment().scope.model_dump(mode="json")
    with pytest.raises(ValidationError):
        assessment(scope={**base, field: [*base[field], base[field][0]]})


# --- coverage at the gate -----------------------------------------------------------------


def gate(keys: dict[str, Key], root: TrustRoot, record: LegalAssessment) -> tuple[str, ...]:
    legal = signed(record, keys["owner"])
    result = authorization_gate_v2(SOURCE, request(keys["owner"], legal), root)
    assert (result.release_eligible, result.published) == (False, False)
    return result.coverage_blockers


def test_the_assessed_version_is_covered(keys: dict[str, Key], root: TrustRoot) -> None:
    assert gate(keys, root, assessment()) == ()


def test_another_version_is_out_of_scope(keys: dict[str, Key], root: TrustRoot) -> None:
    base = assessment().scope.model_dump(mode="json")
    document = {**base["documents"][0], "version_id": "0" * 64}
    record = assessment(scope={**base, "documents": [document]})
    assert gate(keys, root, record) == ("legal_assessment_out_of_scope",)


def test_a_different_fc5_reading_is_an_evidence_mismatch(
    keys: dict[str, Key], root: TrustRoot
) -> None:
    base = assessment().scope.model_dump(mode="json")
    document = {**base["documents"][0], "assessment_sha256": "0" * 64}
    record = assessment(scope={**base, "documents": [document]})
    assert gate(keys, root, record) == ("legal_assessment_evidence_mismatch",)


def test_document_scope_can_omit_the_optional_fc5_digest(
    keys: dict[str, Key], root: TrustRoot
) -> None:
    base = assessment().scope.model_dump(mode="json")
    document = {**base["documents"][0], "assessment_sha256": None}
    record = assessment(scope={**base, "documents": [document]})
    assert gate(keys, root, record) == ()


def test_an_uncovered_class_blocks_by_name(keys: dict[str, Key], root: TrustRoot) -> None:
    base = assessment().scope.model_dump(mode="json")
    dropped, *kept = base["covers"]
    record = assessment(scope={**base, "covers": kept})
    expected = f"legal_assessment_class_not_covered:{dropped['rights_class']}/{dropped['evidence']}"
    assert expected in gate(keys, root, record)


def test_another_family_is_not_covered(keys: dict[str, Key], root: TrustRoot) -> None:
    base = assessment().scope.model_dump(mode="json")
    record = assessment(scope={**base, "document_types": ["prop-ls"]})
    assert "legal_assessment_family_not_covered" in gate(keys, root, record)


def test_a_family_scope_covers_without_a_per_document_record(
    keys: dict[str, Key], root: TrustRoot
) -> None:
    base = assessment().scope.model_dump(mode="json")
    record = assessment(scope={**base, "kind": "family", "documents": []})
    assert gate(keys, root, record) == ()


def test_an_unverified_assessment_covers_nothing(keys: dict[str, Key], root: TrustRoot) -> None:
    legal = signed(assessment(), keys["stranger"])
    result = authorization_gate_v2(SOURCE, request(keys["owner"], legal), root)
    assert result.coverage_blockers == ("legal_assessment_not_verified",)
    assert evaluate_policy_v2(SOURCE, policy_v2(assessment_digest(legal.record)))


# --- the owner's commands -----------------------------------------------------------------


def _request_file(directory: Path, **changes: Any) -> Path:
    fields = assessment().model_dump(mode="json")
    del fields["assessment_text_sha256"]
    for name in ("schema_version", "record_type", "domain"):
        del fields[name]
    return private(
        directory / "private" / "request.json", json.dumps({**fields, **changes}).encode()
    )


def _prepare(desk: PolicyDesk, request_path: Path, text: bytes) -> Any:
    text_path = private(desk.root / "private" / "assessment.md", text)
    args = ["legal-assessment-prepare", "--request", str(request_path), "--text", str(text_path)]
    return desk.invoke(args)


def test_prepare_stores_the_unsigned_record_bound_to_the_text(tmp_path: Path) -> None:
    desk = PolicyDesk(tmp_path / "desk")
    result = _prepare(desk, _request_file(tmp_path), b"# D10\nsigned words\n")
    assert result.exit_code == 0, result.output
    digest = said_digest(result.output, "legal_assessment")
    stored = desk.workspace / "legal_assessments" / f"{digest}.json"
    record = LegalAssessment.model_validate_json(stored.read_bytes())
    assert record.assessment_text_sha256 == sha256(b"# D10\nsigned words\n").hexdigest()
    assert "ssh-keygen -Y sign" in result.output and "lovspor-forarbeider-policy" in result.output
    assert not stored.with_name(f"{digest}.json.sig").exists()


def test_prepare_takes_a_family_scope_of_the_three_law_proposal_types(tmp_path: Path) -> None:
    """#1311, owner decision 2026-12-14: Prop. L, Prop. LS and Ot.prp. in one family D10."""
    desk = PolicyDesk(tmp_path / "desk")
    types = ["prop-l", "prop-ls", "otprp"]
    base = assessment().scope.model_dump(mode="json")
    scope = {**base, "kind": "family", "documents": [], "document_types": types}
    result = _prepare(desk, _request_file(tmp_path, scope=scope), b"# D10\n")
    assert result.exit_code == 0, result.output
    digest = said_digest(result.output, "legal_assessment")
    stored = desk.workspace / "legal_assessments" / f"{digest}.json"
    assert LegalAssessment.model_validate_json(stored.read_bytes()).scope.document_types == tuple(
        types
    )


@pytest.mark.parametrize(("changes", "text"), [({"policy_sha256": "a" * 64}, b"x"), ({}, b"")])
def test_prepare_refuses_extra_fields_and_an_empty_text(
    tmp_path: Path, changes: dict[str, Any], text: bytes
) -> None:
    desk = PolicyDesk(tmp_path / "desk")
    result = _prepare(desk, _request_file(tmp_path, **changes), text)
    assert result.exit_code != 0
    assert not list((desk.workspace / "legal_assessments").glob("*.json"))


def test_verify_against_the_shipped_root_refuses_every_signature(
    keys: dict[str, Key], tmp_path: Path
) -> None:
    desk = PolicyDesk(tmp_path / "desk")
    digest = said_digest(
        _prepare(desk, _request_file(tmp_path), b"text").output, "legal_assessment"
    )
    stored = desk.workspace / "legal_assessments" / f"{digest}.json"
    private(stored.with_name(f"{digest}.json.sig"), sign(keys["owner"], stored.read_bytes()))
    args = ["legal-assessment-verify", "--record", digest, "--at", "2026-11-14T12:00:00+00:00"]
    result = desk.invoke(args)
    assert f"legal_assessment {digest}: invalid" in result.output
    assert "not an authorization" in result.output


def test_a_signed_record_verifies_against_a_root_that_lists_the_owner(
    keys: dict[str, Key], root: TrustRoot
) -> None:
    legal = signed(assessment(), keys["owner"])
    assert check_legal_assessment(legal, root, CHECKED_AT).status == "verified"


def test_verify_takes_only_a_digest(tmp_path: Path) -> None:
    """An absolute path is no digest: it never reads a record outside the workspace."""
    desk = PolicyDesk(tmp_path / "desk")
    outside = private(tmp_path / "outside" / "evil.json", raw(assessment()))
    record = str(outside.with_suffix(""))
    args = ["legal-assessment-verify", "--record", record, "--at", "2026-11-14T12:00:00+00:00"]
    result = desk.invoke(args)
    assert result.exit_code != 0
    assert "release_invalid" in result.output


def test_verify_names_open_questions_and_unchecked_revocations(
    keys: dict[str, Key], tmp_path: Path
) -> None:
    desk = PolicyDesk(tmp_path / "desk")
    answers = [
        {"question": q, "answer": "unresolved" if q == "privacy" else "answered"}
        for q in LEGAL_QUESTIONS
    ]
    prepared = _prepare(desk, _request_file(tmp_path, answers=answers), b"text")
    digest = said_digest(prepared.output, "legal_assessment")
    args = ["legal-assessment-verify", "--record", digest, "--at", "2026-11-14T12:00:00+00:00"]
    output = desk.invoke(args).output
    assert "unresolved privacy" in output and "revocations not checked here" in output


def test_an_allowed_attachment_is_never_covered() -> None:
    record = assessment()
    chosen = policy_v2("a" * 64)
    decision = evaluate_policy_v2(SOURCE, chosen)
    attached = AttachmentDecision(
        url="https://www.regjeringen.no/vedlegg.pdf",
        kind="pdf",
        raw_sha256=None,
        decision="allow",
        rule="attachment:pdf",
        reasons=("synthetic",),
    )
    with_attachment = decision.model_copy(update={"attachments": (attached,)})
    found = _coverage(SOURCE, chosen, with_attachment, record)
    assert "legal_assessment_attachment_not_covered:pdf" in found
