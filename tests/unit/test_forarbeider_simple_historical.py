"""#1311: the historical label of a forarbeid whose amended act was later repealed.

Synthetic only: the invented Prop. 901 L, an invented act and an invented
supporting source. The D10 binding is a stand-in, as in
``test_forarbeider_simple_publish.py``.
"""

import hashlib
from datetime import date
from typing import Any

import pytest

from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.publication_render import HISTORICAL_LABEL, render_published
from lovspor.forarbeider.simple_historical import (
    HistoricalMarking,
    historical_fields,
    marking_text,
    parse_marking,
)
from lovspor.forarbeider.simple_publish import check_publishable, render
from lovspor.forarbeider.version_manifest import build_version_manifest
from lovspor.forarbeider.version_release_models import PolicyReference
from tests.unit.test_forarbeider_simple_publish import (
    DOCUMENT,
    RECORD,
    TEXT,
    binding,
    clean_evidence,
    fake,
    staged,
)

SOURCE = clean_evidence()
SUPPORT = (
    "### § 9. Ikrafttredelse\n\nFra samme tid oppheves"
    " [lov 1. januar 1999 nr. 9](lov/1999-01-01-9).\n\n"
    "Fra 15. september 2025 for øvrige bestemmelser.\n"
).encode()
LABEL = (
    "> Historisk dokument: Forarbeid til endringer i en lov som senere er opphevet"
    " (LOV-1999-01-01-9, opphevet 15.09.2025)."
)


def marking(**changes: Any) -> HistoricalMarking:
    fields: dict[str, Any] = {
        "document_id": DOCUMENT,
        "version_id": build_version_manifest(SOURCE).version_id,
        "repealed_act": "LOV-1999-01-01-9",
        "repealed_on": date(2025, 9, 15),
        "supporting_source": {
            "ref": "lovverk@0000000:lover/invented.md",
            "sha256": hashlib.sha256(SUPPORT).hexdigest(),
        },
        "d10_condition": {
            "assessment_text_sha256": TEXT,
            "section": "Commencement status",
            "item": "Status",
        },
    }
    return HistoricalMarking.model_validate({**fields, **changes})


def with_marking(given: HistoricalMarking, support: bytes = SUPPORT) -> Any:
    return staged(SOURCE)._replace(historical=(marking_text(given).encode(), support))


def refused(reason: RefusalReason, detail: str, given: Any) -> None:
    with pytest.raises(ForarbeiderRefusedError, match=reason.value) as raised:
        check_publishable(given, RECORD, fake(binding(SOURCE)))
    assert raised.value.detail == detail


def test_a_consistent_marking_renders_its_label_and_fields() -> None:
    text = render(check_publishable(with_marking(marking()), RECORD, fake(binding(SOURCE))))
    front, body = text.decode().split("---\n")[1:]
    assert 'historical_repealed_act: "LOV-1999-01-01-9"' in front
    assert 'historical_repealed_on: "2025-09-15"' in front
    assert f'historical_source_sha256: "{hashlib.sha256(SUPPORT).hexdigest()}"' in front
    assert 'historical_source: "lovverk@0000000:lover/invented.md"' in front
    assert 'historical_d10_condition: "Commencement status: Status"' in front
    assert "normative: false" in front
    assert f"\n{LABEL}\n\n# " in body


def test_marked_publication_is_byte_deterministic() -> None:
    given = with_marking(marking())
    first = render(check_publishable(given, RECORD, fake(binding(SOURCE))))
    second = render(check_publishable(given, RECORD, fake(binding(SOURCE))))
    assert first == second
    assert LABEL.encode() in first


def test_the_label_follows_the_rights_notice_and_leaves_the_banner_as_it_was() -> None:
    plain = render(check_publishable(staged(SOURCE), RECORD, fake(binding(SOURCE)))).decode()
    marked = render(check_publishable(with_marking(marking()), RECORD, fake(binding(SOURCE))))
    banner = plain.split("---\n")[2].split("\n# ")[0]
    assert marked.decode().split("---\n")[2].startswith(banner + "\n" + LABEL + "\n\n")
    assert "Historisk" not in plain


def test_the_label_is_the_template_filled_from_the_fields() -> None:
    assert "> " + HISTORICAL_LABEL.format(act="LOV-1999-01-01-9", on="15.09.2025") == LABEL


def test_a_source_with_another_digest_is_refused() -> None:
    refused(
        RefusalReason.NOT_PUBLISHABLE, "historical_source_digest", with_marking(marking(), b"x")
    )


def test_a_source_that_does_not_name_the_act_or_the_date_is_refused() -> None:
    for other in (
        SUPPORT.replace(b"1999-01-01-9", b"1999-01-01-8"),
        SUPPORT.replace(b"15.", b"16."),
    ):
        given = with_marking(marking(supporting_source=_source(other)), other)
        refused(RefusalReason.NOT_PUBLISHABLE, "historical_source_content", given)


def test_a_marking_citing_another_d10_text_is_refused() -> None:
    condition = {"assessment_text_sha256": "f" * 64, "section": "s", "item": "i"}
    given = with_marking(marking(d10_condition=condition))
    refused(RefusalReason.D10_MISMATCH, "historical_d10_condition", given)


def test_a_marking_for_another_version_is_refused() -> None:
    for changes in ({"version_id": "d" * 64}, {"document_id": "regjeringen-1"}):
        given = with_marking(marking(**changes))
        refused(RefusalReason.NOT_PUBLISHABLE, "historical_document", given)


def test_a_marking_that_is_not_canonical_or_not_a_marking_is_refused() -> None:
    raw = marking_text(marking()).encode()
    for bad in (raw.replace(b"  ", b"   "), b"{}", raw.replace(b"LOV-1999", b"LOV-99")):
        with pytest.raises(ForarbeiderRefusedError, match="schema_invalid"):
            parse_marking(bad)


def test_a_marking_with_an_unsafe_character_is_refused() -> None:
    with pytest.raises(ValueError, match="unsafe"):
        marking(supporting_source={"ref": "a" + chr(0x202E) + "b", "sha256": "a" * 64})


def test_the_fields_name_what_the_label_rests_on() -> None:
    assert historical_fields(marking())["historical_repealed_on"] == "2025-09-15"


def test_the_renderer_refuses_a_label_it_cannot_fill_safely() -> None:
    checked = check_publishable(staged(SOURCE), RECORD, fake(binding(SOURCE)))
    policy = PolicyReference(policy_id="p", policy_version=1, policy_sha256="f" * 64)
    for fields in (
        {"historical_repealed_act": "LOV-1\n# x", "historical_repealed_on": "2025-09-15"},
        {"historical_repealed_act": "LOV-1999-01-01-9", "historical_repealed_on": "15.09.2025"},
        {"historical_repealed_act": "LOV-1999-01-01-9"},
    ):
        with pytest.raises(ForarbeiderRefusedError, match="render_unsafe"):
            render_published(checked.extraction, "a" * 64, policy, fields)


def _source(raw: bytes) -> dict[str, str]:
    return {"ref": "lovverk@0000000:lover/invented.md", "sha256": hashlib.sha256(raw).hexdigest()}
