"""FC7 A2: publication policy v2 and its evaluator (#1257).

Synthetic pages only (the invented Prop. 901 L, ministry "Testdepartementet").
A v2 policy may accept ``official_document_authorship`` only for
``official_text``, only on the legal basis ``aandsverkloven_14_1``, and only
when it names the digest of the D10 assessment it rests on. ``default_rule``
is never evidence. v1 policies and decisions keep their exact bytes; nothing
here authorizes, signs or publishes.
"""

import hashlib
from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.policy_evaluation import (
    PolicyDecisionV2,
    decision_text,
    evaluate_policy,
    evaluate_policy_v2,
    parse_decision,
    parse_decision_v2,
    verify_decision,
    verify_decision_v2,
)
from lovspor.forarbeider.publication_policy import (
    PolicyProvenance,
    PublicationPolicyV2,
    RightsRule,
    RightsRuleV2,
    parse_policy,
    parse_policy_v2,
    policy_digest,
    policy_text,
)
from lovspor.forarbeider.span_assessment import assess_document_v2, assessment_text
from lovspor.forarbeider.span_assessment_models import Evidence, RightsClass
from tests.unit.forarbeider_version_support import evidence, pages, with_body
from tests.unit.test_forarbeider_policy_evaluation import policy as v1_policy

#: Pinned on the code before A2: v1 bytes never move.
V1_POLICY_SHA256 = "06b0510db238621c89db6d57a4ecad4ad2024c992dbdc84f2b3b8d68ad98e360"
V1_DECISION_SHA256 = "1dee7afe792d3526783e8edbc00ad47d02c857715aa3294d2579dc50bd8fe110"
ASSESSMENT = "a" * 64
AUTHORSHIP = Evidence.OFFICIAL_DOCUMENT_AUTHORSHIP


def authorship_rule(**changes: Any) -> RightsRuleV2:
    fields: dict[str, Any] = {
        "rights_class": RightsClass.OFFICIAL_TEXT,
        "accepted_evidence": (Evidence.STRUCTURE, AUTHORSHIP),
        "legal_basis": "aandsverkloven_14_1",
    }
    return RightsRuleV2.model_validate({**fields, **changes})


def policy_v2(**changes: Any) -> PublicationPolicyV2:
    fields: dict[str, Any] = {
        "policy_id": "synthetic-policy",
        "policy_version": 2,
        "document_types": ("prop-l",),
        "rights_rules": (
            authorship_rule(),
            RightsRuleV2(
                rights_class=RightsClass.STATUTE_TEXT,
                accepted_evidence=(Evidence.CHAPTER_CONTEXT, Evidence.STRUCTURE_AND_CONTEXT),
            ),
        ),
        "attachment_rules": (),
        "legal_assessment_sha256": ASSESSMENT,
        "provenance": PolicyProvenance(
            drafted_by="synthetic test", drafted_on=date(2100, 1, 1), basis=("#1257 A2",)
        ),
    }
    return PublicationPolicyV2.model_validate({**fields, **changes})


# --- the model -----------------------------------------------------------------------


def test_a_rule_accepting_authorship_needs_the_assessment_digest() -> None:
    with pytest.raises(ValidationError, match="legal_assessment_sha256"):
        policy_v2(legal_assessment_sha256=None)


def test_a_rule_accepting_authorship_needs_its_legal_basis() -> None:
    with pytest.raises(ValidationError, match="aandsverkloven_14_1"):
        authorship_rule(legal_basis=None)


def test_authorship_evidence_is_only_for_official_text() -> None:
    with pytest.raises(ValidationError, match="official_text"):
        authorship_rule(rights_class=RightsClass.STATUTE_TEXT)


def test_a_legal_basis_without_authorship_evidence_is_refused() -> None:
    with pytest.raises(ValidationError, match="legal_basis"):
        authorship_rule(accepted_evidence=(Evidence.STRUCTURE,))


@pytest.mark.parametrize(
    "bad", [Evidence.DEFAULT_RULE, Evidence.INSUFFICIENT, Evidence.CONFLICTING]
)
def test_default_rule_is_still_never_evidence(bad: Evidence) -> None:
    with pytest.raises(ValidationError):
        authorship_rule(accepted_evidence=(AUTHORSHIP, bad))


def test_a_v1_policy_can_never_accept_authorship_evidence() -> None:
    rules = (RightsRule(rights_class=RightsClass.OFFICIAL_TEXT, accepted_evidence=(AUTHORSHIP,)),)
    with pytest.raises(ValidationError, match="official_document_authorship"):
        v1_policy(rights_rules=rules)


def test_a_policy_without_authorship_may_omit_the_assessment() -> None:
    rule = RightsRuleV2(
        rights_class=RightsClass.OFFICIAL_TEXT, accepted_evidence=(Evidence.STRUCTURE,)
    )
    assert (
        policy_v2(rights_rules=(rule,), legal_assessment_sha256=None).legal_assessment_sha256
        is None
    )


# --- v1 compatibility ----------------------------------------------------------------


def test_v1_policy_and_decision_bytes_are_unchanged() -> None:
    v1 = v1_policy()
    assert policy_digest(v1) == V1_POLICY_SHA256
    raw = decision_text(evaluate_policy(evidence(pages(1, 2, 3, 4)), v1)).encode()
    assert hashlib.sha256(raw).hexdigest() == V1_DECISION_SHA256


def test_each_policy_schema_has_its_own_parser() -> None:
    v1, v2 = policy_text(v1_policy()).encode(), policy_text(policy_v2()).encode()
    assert parse_policy(v1) == v1_policy()
    assert parse_policy_v2(v2) == policy_v2()
    for parse, other in ((parse_policy, v2), (parse_policy_v2, v1)):
        with pytest.raises(ForarbeiderRefusedError) as raised:
            parse(other)
        assert raised.value.reason is RefusalReason.SCHEMA_INVALID


# --- the evaluator -------------------------------------------------------------------


def test_authorship_spans_are_allowed_by_the_rule_and_bound_to_the_assessment() -> None:
    source = evidence([*pages(1, 3, 4), with_body(2, "<p>Departementet foreslår endringer.</p>")])
    decision = evaluate_policy_v2(source, policy_v2())
    assert isinstance(decision, PolicyDecisionV2)
    assert (decision.evaluator_version, decision.legal_assessment_sha256) == (
        "policy-eval/2",
        ASSESSMENT,
    )
    assessed = assessment_text(assess_document_v2(source)).encode()
    assert decision.assessment_sha256 == hashlib.sha256(assessed).hexdigest()
    matched = [
        e for e in decision.entries if "rule_matched:official_document_authorship" in e.reasons
    ]
    assert matched and all(e.decision == "allow" for e in matched)
    assert decision.document.eligible is False
    assert decision.document.authorization == "pending_no_verifiable_mechanism"


def test_attribution_away_from_the_ministry_stays_unresolved() -> None:
    body = "<p>Videre mener Finansdepartementet at fristen er kort.</p>"
    decision = evaluate_policy_v2(evidence([*pages(1, 3, 4), with_body(2, body)]), policy_v2())
    assert any("default_rule_not_evidence" in e.reasons for e in decision.entries)
    assert decision.document.rules_satisfied is False


def test_a_privacy_hit_still_blocks_an_authored_span() -> None:
    body = "<p>Departementet foreslår at oppdiktet@example.invalid får varsel.</p>"
    decision = evaluate_policy_v2(evidence([*pages(1, 3, 4), with_body(2, body)]), policy_v2())
    assert decision.document.rules_satisfied is False
    assert any(e.decision == "unresolved" and e.rule == "privacy" for e in decision.entries)


def test_a_v2_decision_round_trips_and_verifies() -> None:
    source = evidence(pages(1, 2, 3, 4))
    raw = decision_text(evaluate_policy_v2(source, policy_v2())).encode()
    assert parse_decision_v2(raw).schema_version == 2
    assert verify_decision_v2(raw, source, policy_v2()).evaluator_version == "policy-eval/2"
    with pytest.raises(ForarbeiderRefusedError):
        parse_decision(raw)


def test_the_decision_names_no_downstream_digest() -> None:
    """§3.7: the decision is upstream of approvals and releases; it never names them."""
    fields = set(PolicyDecisionV2.model_fields)
    assert not fields & {"policy_approval_sha256", "approval_sha256", "release_sha256"}


# --- review: schema guards and tamper paths ---------------------------------------


def test_each_evaluator_refuses_a_policy_of_the_other_schema() -> None:
    source = evidence(pages(1, 2, 3, 4))
    for run in (
        lambda: evaluate_policy(source, policy_v2()),
        lambda: evaluate_policy_v2(source, v1_policy()),
    ):  # type: ignore[arg-type]
        with pytest.raises(ForarbeiderRefusedError) as raised:
            run()
        assert raised.value.reason is RefusalReason.SCHEMA_INVALID


@pytest.mark.parametrize("field", ["legal_assessment_sha256", "policy_sha256"])
def test_a_tampered_v2_decision_is_not_verified(field: str) -> None:
    source = evidence(pages(1, 2, 3, 4))
    decision = evaluate_policy_v2(source, policy_v2())
    raw = decision_text(decision).encode()
    tampered = raw.replace(getattr(decision, field).encode(), b"c" * 64)
    assert tampered != raw
    with pytest.raises(ForarbeiderRefusedError):
        verify_decision_v2(tampered, source, policy_v2())


def test_a_decision_is_not_verified_under_another_assessment_binding() -> None:
    source = evidence(pages(1, 2, 3, 4))
    raw = decision_text(evaluate_policy_v2(source, policy_v2())).encode()
    with pytest.raises(ForarbeiderRefusedError):
        verify_decision_v2(raw, source, policy_v2(legal_assessment_sha256="d" * 64))


def test_each_decision_schema_refuses_the_other() -> None:
    source = evidence(pages(1, 2, 3, 4))
    v1_raw = decision_text(evaluate_policy(source, v1_policy())).encode()
    v2_raw = decision_text(evaluate_policy_v2(source, policy_v2())).encode()
    for check in (
        lambda: parse_decision_v2(v1_raw),
        lambda: verify_decision(v2_raw, source, v1_policy()),
    ):
        with pytest.raises(ForarbeiderRefusedError) as raised:
            check()
        assert raised.value.reason is RefusalReason.SCHEMA_INVALID


@pytest.mark.parametrize("record", ["policy", "decision"])
@pytest.mark.parametrize("variant", ["crlf", "missing_newline", "invalid_utf8"])
def test_v2_parsers_refuse_noncanonical_bytes(record: str, variant: str) -> None:
    source = evidence(pages(1, 2, 3, 4))
    raw = (
        policy_text(policy_v2())
        if record == "policy"
        else decision_text(evaluate_policy_v2(source, policy_v2()))
    ).encode()
    variants = {
        "crlf": raw.replace(b"\n", b"\r\n"),
        "missing_newline": raw.rstrip(b"\n"),
        "invalid_utf8": b"\xff" + raw,
    }
    parser = parse_policy_v2 if record == "policy" else parse_decision_v2
    with pytest.raises(ForarbeiderRefusedError) as raised:
        parser(variants[variant])
    assert raised.value.reason is RefusalReason.SCHEMA_INVALID


def test_v2_decision_does_not_verify_against_changed_source() -> None:
    source = evidence(pages(1, 2, 3, 4))
    raw = decision_text(evaluate_policy_v2(source, policy_v2())).encode()
    changed = evidence([*pages(1, 3, 4), with_body(2, "<p>Endret.</p>")])
    with pytest.raises(ForarbeiderRefusedError) as raised:
        verify_decision_v2(raw, changed, policy_v2())
    assert raised.value.reason is RefusalReason.SCHEMA_INVALID


@pytest.mark.parametrize("field", ["eligible", "published"])
def test_v2_decision_refuses_a_claim_of_publication_or_eligibility(field: str) -> None:
    source = evidence(pages(1, 2, 3, 4))
    raw = decision_text(evaluate_policy_v2(source, policy_v2())).encode()
    forged = raw.replace(f'"{field}": false'.encode(), f'"{field}": true'.encode())
    assert forged != raw
    with pytest.raises(ForarbeiderRefusedError) as raised:
        parse_decision_v2(forged)
    assert raised.value.reason is RefusalReason.SCHEMA_INVALID
