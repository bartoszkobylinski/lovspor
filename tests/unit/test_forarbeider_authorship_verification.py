"""Source binding and heading precedence for schema 2 authorship."""

import pytest

from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.span_assessment import (
    assess_document_v2,
    assessment_text,
    parse_assessment_v2,
    verify_assessment_v2,
)
from lovspor.forarbeider.span_assessment_models import Evidence, RightsClass
from tests.unit.forarbeider_version_support import evidence, pages, with_body
from tests.unit.test_forarbeider_span_authorship import chapter_two


def test_v2_verification_rejects_a_changed_source_page() -> None:
    original = evidence(pages(1, 2, 3, 4))
    raw = assessment_text(assess_document_v2(original)).encode()
    changed = evidence([*pages(1, 3, 4), with_body(2, "<p>En annen tekst.</p>")])

    with pytest.raises(ForarbeiderRefusedError) as raised:
        verify_assessment_v2(raw, changed)
    assert raised.value.reason is RefusalReason.SCHEMA_INVALID


def test_v2_parser_rejects_noncanonical_bytes() -> None:
    raw = assessment_text(assess_document_v2(evidence(pages(1, 2, 3, 4)))).encode()
    with pytest.raises(ForarbeiderRefusedError) as raised:
        parse_assessment_v2(raw + b"\n")
    assert raised.value.reason is RefusalReason.SCHEMA_INVALID


def test_reported_ancestor_overrides_nested_own_heading() -> None:
    found = chapter_two(
        "<h2>2.1 Arbeidsgruppens utredning</h2>"
        "<h3>2.1.1 Departementets vurdering</h3><p>Fristen forlenges med ett år.</p>"
    )
    item = found["Fristen forlenges med ett år."]
    assert (item.rights, item.evidence) == (RightsClass.OFFICIAL_TEXT, Evidence.DEFAULT_RULE)
