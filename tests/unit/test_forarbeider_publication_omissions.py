"""#1311, #1373: an omission is a marker and a metadata record, never a refusal.

The owner decision of 2026-12-15 (D10 conditions C11 and C12.2): a structure the
extractor cannot shape is omitted with "[innhold ikke gjengitt — se kilden]", a
span FC7 does not allow with a rights marker; neither marker nor metadata holds
the omitted text. A privacy hit, a page not fetched and every other blocker
still refuse. Prop. 901 L is invented (``forarbeider_version_support``); the
Innst. L are real Storting XML from ``tests/fixtures/stortinget``.
"""

import json
import re
from typing import Any

import pytest
from pydantic import ValidationError

from lovspor.forarbeider.document_models import DocumentExtraction, Gap, Span
from lovspor.forarbeider.errors import RefusalReason
from lovspor.forarbeider.publication_omissions import (
    MARKERS,
    Completeness,
    Omission,
    OmissionReason,
    document_completeness,
)
from lovspor.forarbeider.publication_render import (
    PUBLISHED_RENDERER,
    RENDERER,
    published_body,
    render_published,
    render_version,
)
from lovspor.forarbeider.simple_publish import StagedDocument, check_publishable, render
from lovspor.forarbeider.version_completeness import fetch_reasons
from lovspor.forarbeider.version_manifest import build_version_manifest, innstilling_extraction
from lovspor.forarbeider.version_models import Effect, Reason, SourceCompleteness, SourceState
from lovspor.forarbeider.version_release_models import PolicyReference
from tests.unit.forarbeider_version_support import pages, with_body
from tests.unit.test_forarbeider_innst_l_fc6 import OFFICIAL_PDF, given, raw_of, sha
from tests.unit.test_forarbeider_innst_l_publish import checked as published_innst
from tests.unit.test_forarbeider_simple_publish import (
    RECORD,
    binding,
    clean_evidence,
    fake,
    refused_with,
    staged,
)

TABLE_TEXT = "Oppdiktet tabellinnhold her"
TABLE = f"<p>Departementet viser.</p><table><tr><td>{TABLE_TEXT}</td></tr></table>"
QUOTED = "Oppdiktet sitat."
QUOTATION = f"<p>Høringsinstansen Oppdiktet AS uttaler:</p><blockquote><p>{QUOTED}</p></blockquote>"
CHAPTER_2 = "https://www.regjeringen.no/no/dokumenter/prop.-901-l-20992100/id9000001/?ch=2"
POLICY = PolicyReference(policy_id="p", policy_version=1, policy_sha256="f" * 64)
INNST = ("inns-202425-142l", "inns-201617-004l")
MARKER_LINE = re.compile(
    r"\[\\\[innhold (ikke gjengitt|utelatt) — se kilden\\\]\]"
    r"\(<https://www\.regjeringen\.no/no/dokumenter/prop\.-901-l-20992100/id9000001/\?ch=\d>\)"
)


def with_chapter_2(body: str) -> Any:
    return clean_evidence([*pages(1, 3, 4), with_body(2, body)])


def published(body: str) -> str:
    source = with_chapter_2(body)
    return render(check_publishable(staged(source), RECORD, fake(binding(source)))).decode()


def front(text: str) -> dict[str, Any]:
    block = text.split("---\n")[1]
    pairs = (line.partition(": ") for line in block.strip().split("\n"))
    return {key: json.loads(value) for key, _, value in pairs}


def marker(reason: OmissionReason, url: str = CHAPTER_2) -> str:
    escaped = MARKERS[reason].replace("[", "\\[").replace("]", "\\]")
    return f"[{escaped}](<{url}>)"


def body_of(text: str) -> str:
    return text.split("---\n", 2)[2]


# --- Prop. L: a table is an extraction omission --------------------------------------


def test_a_prop_with_a_table_publishes_with_the_extraction_marker() -> None:
    text = published(TABLE)
    assert f"\n\nDepartementet viser.\n\n{marker('extraction')}\n" in text
    assert TABLE_TEXT not in text


def test_the_table_is_recorded_by_place_reason_and_size_never_by_text() -> None:
    completeness = front(published(TABLE))["completeness"]
    table = completeness["omissions"][0]
    assert table == {
        "part": "regjeringen-9000001-ch2",
        "location": "regjeringen-9000001-ch2/kap2-1/2",
        "reason": "extraction",
        "characters": len(TABLE_TEXT),
    }
    assert TABLE_TEXT not in json.dumps(completeness)


def test_a_privacy_hit_in_a_table_still_refuses_the_document() -> None:
    source = with_chapter_2("<table><tr><td>Skriv til oppdiktet@example.invalid</td></tr></table>")
    with refused_with(RefusalReason.NOT_PUBLISHABLE) as raised:
        check_publishable(staged(source), RECORD, fake(binding(source)))
    assert raised.value.detail == "privacy"


def test_a_missing_chapter_page_still_refuses_the_document() -> None:
    source = clean_evidence([*pages(1, 3), with_body(2, TABLE)])
    with refused_with(RefusalReason.NOT_PUBLISHABLE) as raised:
        check_publishable(staged(source), RECORD, fake(binding(source)))
    assert raised.value.detail == "source_state:source_incomplete"


# --- Prop. L: a span FC7 does not allow is a rights omission --------------------------


def test_a_span_fc7_does_not_allow_is_omitted_with_the_rights_marker() -> None:
    text = published(QUOTATION)
    assert f"\n\nHøringsinstansen Oppdiktet AS uttaler:\n\n{marker('rights')}\n" in text
    assert QUOTED not in text
    rights = [o for o in front(text)["completeness"]["omissions"] if o["reason"] == "rights"]
    assert {"location": "regjeringen-9000001-ch2/kap2-1/2", "characters": len(QUOTED)}.items() <= (
        rights[0].items()
    )


def test_an_annex_part_is_one_rights_marker_and_one_record() -> None:
    text = published(TABLE)
    annex = "https://www.regjeringen.no/no/dokumenter/prop.-901-l-20992100/id9000001/?ch=4"
    assert text.endswith(f"Source: <{annex}>\n\n{marker('rights', annex)}\n")
    record = front(text)["completeness"]["omissions"][-1]
    assert (record["part"], record["location"], record["reason"]) == (
        "regjeringen-9000001-ch4",
        "part",
        "rights",
    )


def test_no_marker_line_holds_anything_but_the_marker_and_its_link() -> None:
    text = body_of(published(TABLE + QUOTATION))
    lines = [line for line in text.split("\n") if "se kilden" in line]
    assert len(lines) == 3
    assert all(MARKER_LINE.fullmatch(line) for line in lines)
    assert TABLE_TEXT not in text
    assert QUOTED not in text


# --- the omitted share ---------------------------------------------------------------


def test_the_share_counts_omitted_over_all_main_text_characters() -> None:
    source = with_chapter_2(TABLE)
    completeness = check_publishable(staged(source), RECORD, fake(binding(source))).completeness
    omitted = sum(item.characters for item in completeness.omissions)
    assert completeness.omitted_characters == omitted
    assert completeness.omitted_count == len(completeness.omissions) == 2
    assert completeness.omitted_share == round(omitted / completeness.main_text_characters, 4)


def test_nothing_allowed_omits_everything_and_warns() -> None:
    source = with_chapter_2(TABLE)
    extraction = check_publishable(staged(source), RECORD, fake(binding(source))).extraction
    completeness = document_completeness(extraction, frozenset())
    assert completeness.omitted_characters == completeness.main_text_characters
    assert (completeness.omitted_share, completeness.coverage_warning) == (1.0, True)


@pytest.mark.parametrize(("omitted", "warning"), [(30, False), (31, True)])
def test_the_warning_is_set_above_thirty_percent_only(omitted: int, warning: bool) -> None:
    item = Omission(part="p", location="e", reason="rights", characters=omitted)
    fields = {
        "omissions": (item,),
        "omitted_count": 1,
        "omitted_characters": omitted,
        "main_text_characters": 100,
        "omitted_share": omitted / 100,
    }
    assert Completeness(**fields, coverage_warning=warning).coverage_warning is warning
    with pytest.raises(ValidationError):
        Completeness(**fields, coverage_warning=not warning)


def test_counts_that_do_not_follow_from_the_omissions_are_refused() -> None:
    with pytest.raises(ValidationError, match="do not follow"):
        Completeness(
            omissions=(),
            omitted_count=1,
            omitted_characters=0,
            main_text_characters=0,
            omitted_share=0.0,
            coverage_warning=False,
        )


# --- the renderer ---------------------------------------------------------------------


def _checked_table() -> Any:
    source = with_chapter_2(TABLE)
    return check_publishable(staged(source), RECORD, fake(binding(source)))


def test_the_published_renderer_is_versioned_apart_from_the_release_renderer() -> None:
    checked = _checked_table()
    assert (
        front(render(checked).decode())["renderer"] == PUBLISHED_RENDERER == "publication-render/2"
    )
    plain = clean_evidence()
    extraction = check_publishable(staged(plain), RECORD, fake(binding(plain))).extraction
    assert f'renderer: "{RENDERER}"' in render_version(extraction, "a" * 64, POLICY).decode()


def test_the_renderer_refuses_without_completeness() -> None:
    with refused_with(RefusalReason.RENDER_UNSAFE):
        render_published(_checked_table().extraction, "a" * 64, POLICY, {})


def test_the_renderer_refuses_a_gap_completeness_does_not_omit() -> None:
    checked = _checked_table()
    kept = tuple(o for o in checked.completeness.omissions if o.reason == "rights")
    with refused_with(RefusalReason.RENDER_UNSAFE):
        published_body(checked.extraction, _rebuilt(kept, checked.completeness))


def test_the_renderer_refuses_an_annex_completeness_does_not_omit() -> None:
    checked = _checked_table()
    kept = tuple(o for o in checked.completeness.omissions if o.location != "part")
    with refused_with(RefusalReason.RENDER_UNSAFE):
        published_body(checked.extraction, _rebuilt(kept, checked.completeness))


def test_consecutive_omissions_of_one_reason_share_one_marker() -> None:
    text = published(TABLE + "<table><tr><td>Andre tabell</td></tr></table>")
    assert text.count(marker("extraction")) == 1
    assert len(front(text)["completeness"]["omissions"]) == 3


def test_adjacent_omissions_with_different_reasons_keep_both_markers() -> None:
    text = body_of(published(QUOTATION + f"<table><tr><td>{TABLE_TEXT}</td></tr></table>"))
    assert f"{marker('rights')}\n\n{marker('extraction')}" in text
    assert QUOTED not in text
    assert TABLE_TEXT not in text


def test_publication_with_omissions_is_byte_deterministic() -> None:
    checked = _checked_table()
    assert render(checked) == render(checked)


def _rebuilt(omissions: tuple[Omission, ...], like: Completeness) -> Completeness:
    omitted = sum(item.characters for item in omissions)
    main = like.main_text_characters
    return Completeness(
        omissions=omissions,
        omitted_count=len(omissions),
        omitted_characters=omitted,
        main_text_characters=main,
        omitted_share=round(omitted / main, 4),
        coverage_warning=omitted * 100 > 30 * main,
    )


# --- the fetch reading of the source axis ---------------------------------------------


def _source(*reasons: Reason) -> SourceCompleteness:
    return SourceCompleteness.model_construct(state=SourceState.SOURCE_INCOMPLETE, reasons=reasons)


@pytest.mark.parametrize("code", ["table", "unsupported_structure", "malformed_markup"])
def test_an_extraction_gap_inside_a_part_is_no_fetch_reason(code: str) -> None:
    reason = Reason(code=code, effect=Effect.INCOMPLETE, part_id="p", entry_id="e")
    assert fetch_reasons(_source(reason)) == ()


@pytest.mark.parametrize(
    "reason",
    [
        Reason(code="table", effect=Effect.INCOMPLETE, entry_id="e"),
        Reason(code="missing_region", effect=Effect.INCOMPLETE, part_id="p", entry_id="e"),
        Reason(code="not_fetched", effect=Effect.INCOMPLETE, part_id="p", entry_id="e"),
        Reason(code="chapter_missing", effect=Effect.INCOMPLETE, detail="ch4"),
        Reason(code="coverage_not_exact", effect=Effect.INCOMPLETE, part_id="p"),
    ],
)
def test_every_other_source_reason_still_refuses(reason: Reason) -> None:
    assert fetch_reasons(_source(reason)) == (reason,)


# --- Innst. L: the signature table and the vedlegg no longer block --------------------


def innst_staged(publication_id: str, pdf_url: str | None = None) -> StagedDocument:
    evidence = given(publication_id, pdf_url)
    manifest = raw_of(build_version_manifest(evidence))
    payload = evidence.body.payload
    return StagedDocument(manifest, b"{}", b"{}", {sha(payload): payload})


@pytest.mark.parametrize(
    ("publication_id", "pdf_url"), [(INNST[0], OFFICIAL_PDF), (INNST[0], None), (INNST[1], None)]
)
def test_an_innst_passes_the_source_check_and_goes_on_to_fc7(
    publication_id: str, pdf_url: str | None
) -> None:
    """Until #1373 PR 7a both were refused here as ``family_pending:innst-l``; now FC7
    reads them: 142 L is publishable, 4 L (2016-2017) is refused only for privacy."""
    source = given(publication_id, pdf_url)
    manifest = build_version_manifest(source)
    assert manifest.source.state is SourceState.SOURCE_INCOMPLETE
    assert [reason.code for reason in manifest.source.reasons] == ["table"]
    assert fetch_reasons(manifest.source) == ()
    if publication_id == INNST[1]:
        with refused_with(RefusalReason.NOT_PUBLISHABLE) as raised:
            published_innst(source)
        assert raised.value.detail == "privacy"
    else:
        assert published_innst(source).manifest == manifest


def test_an_innst_without_its_body_is_still_refused() -> None:
    staged_innst = innst_staged(INNST[0])
    with refused_with(RefusalReason.INPUT_UNREADABLE):
        check_publishable(
            staged_innst._replace(sources={}), RECORD, fake(binding(clean_evidence()))
        )


def _all_spans(extraction: DocumentExtraction) -> frozenset[str]:
    return frozenset(e.id for p in extraction.parts for e in p.entries if isinstance(e, Span))


@pytest.mark.parametrize("publication_id", INNST)
def test_the_innst_signature_table_is_an_extraction_omission_without_its_text(
    publication_id: str,
) -> None:
    extraction = innstilling_extraction(given(publication_id))
    # A stand-in for FC7's decision: every span is taken as allowed here.
    completeness = document_completeness(extraction, _all_spans(extraction))
    gaps = [e for p in extraction.parts for e in p.entries if isinstance(e, Gap)]
    table = next(gap for gap in gaps if gap.locator == "Sign[1]/Signtab[1]/Tbl[1]")
    (omission,) = [o for o in completeness.omissions if o.location == table.id]
    assert (omission.reason, omission.characters) == ("extraction", len(table.text or ""))
    assert table.text is not None
    assert table.text not in completeness.model_dump_json()
    assert all(o.location != gap.id for gap in extraction.gaps for o in completeness.omissions)
