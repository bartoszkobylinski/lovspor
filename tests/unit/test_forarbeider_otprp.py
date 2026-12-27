"""Ot.prp., the pre-2009 Prop. L, as a third document type (#1311, owner decision 2026-12-14).

The shapes tested here were read on Ot.prp. nr. 28 (2002-2003), id171771, on
2026-12-14: its slug ``otprp-nr-28-2002-2003-``, the reference with a hyphen,
a chapter list giving ``?ch=21`` before ``?ch=20``, a content owner that is not
``DC.Creator``, and the bill chapter's lettered items. The fixtures are
synthetic pages with that markup and invented text: no source text is committed.
"""

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from lovspor.forarbeider.corpus_models import DOCUMENT_PATH
from lovspor.forarbeider.document_extract import SourcePage, extract_document
from lovspor.forarbeider.document_models import DocumentExtraction, Gap, GapCode, Span
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.identity import (
    OfficialReference,
    citation,
    parse_reference,
    parse_source_url,
)
from lovspor.forarbeider.page import read_proposition
from lovspor.forarbeider.publication_models import Catalogue, CatalogueEntry
from lovspor.forarbeider.publication_omissions import document_completeness
from lovspor.forarbeider.publication_render import render_index, render_published
from lovspor.forarbeider.span_assessment_models import DocumentAuthorship
from lovspor.forarbeider.span_authorship import document_authorship
from lovspor.forarbeider.version_release_models import PolicyReference
from lovspor.mcp_forarbeider import ForarbeiderDataset, ServedCount, count_served
from lovspor.publish.coverage import forarbeider_coverage
from tests.unit.forarbeider_mcp_fixtures import DOCUMENTS, published, write
from tests.unit.site_fixtures import commit_all, throwaway_corpus

FIXTURES = Path(__file__).parents[1] / "fixtures" / "forarbeider"
REAL = "https://www.regjeringen.no/no/dokumenter/otprp-nr-28-2002-2003-/id171771/"
BASE = "https://www.regjeringen.no/no/dokumenter/otprp-nr-901-2099-2100-/id9000005/"
L_BASE = "https://www.regjeringen.no/no/dokumenter/prop.-901-l-20992100/id9000001/"
OTPRP_28 = OfficialReference(document_type="otprp", session="2002-2003", proposition_number=28)
RETRIEVED = datetime(2100, 4, 1, 12, tzinfo=UTC)
OTPRP_FIELDS = {"document_type": "otprp", "session": "2002-2003", "proposition_number": 28}


def _page(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _refused(call: Callable[..., object], *args: object) -> ForarbeiderRefusedError:
    with pytest.raises(ForarbeiderRefusedError) as caught:
        call(*args)
    return caught.value


def _chapter_one() -> DocumentExtraction:
    return extract_document([SourcePage(_page("chapter-otprp.html"), f"{BASE}?ch=1", RETRIEVED)])


# --- identity and URL grammar -------------------------------------------------------------


@pytest.mark.parametrize(("query", "chapter"), [("", None), ("?ch=1", 1), ("?ch=21", 21)])
def test_the_real_url_shape_is_an_otprp(query: str, chapter: int | None) -> None:
    locator = parse_source_url(REAL + query)

    assert locator.reference == OTPRP_28
    assert (locator.slug, locator.document_id) == ("otprp-nr-28-2002-2003-", 171771)
    assert (locator.chapter, locator.page_url) == (chapter, REAL + query)


@pytest.mark.parametrize(
    ("slug", "reason"),
    [
        ("otprp-nr-28-2002-2003", "unsupported_document_type"),
        ("otprp-nr-28-20022003-", "unsupported_document_type"),
        ("otprp-28-2002-2003-", "unsupported_document_type"),
        ("otprp-nr-0-2002-2003-", "unsupported_document_type"),
        ("otprp-nr-28-l-2002-2003-", "unsupported_document_type"),
        ("stprp-nr-28-2002-2003-", "unsupported_document_type"),
        ("otprp-nr-28-2002-2004-", "invalid_source_url"),
    ],
)
def test_other_slugs_are_refused(slug: str, reason: str) -> None:
    url = f"https://www.regjeringen.no/no/dokumenter/{slug}/id171771/"

    assert _refused(parse_source_url, url).reason == RefusalReason(reason)


def test_the_reference_reads_with_the_hyphen_the_source_writes() -> None:
    assert parse_reference("Ot.prp. nr. 28 (2002-2003)") == OTPRP_28


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("Ot.prp. nr. 28 (2002\u20132003)", "reference_missing"),
        ("Ot.prp.nr.28 (2002-2003)", "reference_missing"),
        ("Ot.prp. nr. 0 (2002-2003)", "reference_missing"),
        ("Ot.prp. nr. 28 (2002-2003) - Om lov", "reference_missing"),
        ("St.prp. nr. 28 (2002-2003)", "reference_missing"),
        ("Ot.prp. nr. 28 (2002-2004)", "conflicting_identity"),
    ],
)
def test_other_old_references_are_refused(text: str, reason: str) -> None:
    assert _refused(parse_reference, text).reason == RefusalReason(reason)


@pytest.mark.parametrize(
    ("document_type", "number", "expected"),
    [
        ("otprp", 28, "Ot.prp. nr. 28 (2002-2003)"),
        ("prop-l", 9, "Prop. 9 L (2002\u20132003)"),
        ("prop-ls", 54, "Prop. 54 LS (2002\u20132003)"),
        ("nou", 1, "Prop. 1 nou (2002\u20132003)"),
    ],
)
def test_citation(document_type: str, number: int, expected: str) -> None:
    assert citation(document_type, "2002-2003", number) == expected


# --- the chapter page ---------------------------------------------------------------------


def test_the_chapter_page_reads_in_its_paging_order() -> None:
    facts = read_proposition(_page("chapter-otprp.html"), f"{BASE}?ch=1")

    assert facts.locator.reference.document_type == "otprp"
    assert facts.title == "Om lov om en oppdiktet ordning (testloven)"
    assert [(item.chapter_number, item.title) for item in facts.chapters] == [
        (1, "1 Proposisjonens hovedinnhold"),
        (2, "Tilråding"),
        (3, "Forslag til lov om en oppdiktet ordning (testloven)"),
    ]


def test_two_ministries_on_an_otprp_state_none() -> None:
    assert read_proposition(_page("chapter-otprp.html"), f"{BASE}?ch=1").ministry is None


def test_one_ministry_on_an_otprp_is_stated() -> None:
    page = _page("chapter-otprp.html").replace(
        "Etterfølgerdepartementet".encode(), b"Testdepartementet"
    )

    assert read_proposition(page, f"{BASE}?ch=1").ministry == "Testdepartementet"


def test_the_last_chapter_is_the_highest_number_not_the_last_listed() -> None:
    facts = read_proposition(_page("chapter-otprp-bill.html"), f"{BASE}?ch=3")

    assert facts.locator.chapter == 3


def test_an_otprp_list_with_a_missing_number_is_still_refused() -> None:
    page = _page("chapter-otprp.html").replace(b'?ch=2">Tilr', b'?ch=4">Tilr')

    refusal = _refused(read_proposition, page, f"{BASE}?ch=1")
    assert (refusal.reason, refusal.detail) == (RefusalReason.CHAPTER_SEQUENCE, "3")


def _prop_l_with(old: bytes, new: bytes) -> bytes:
    page = _page("chapter-l.html")
    assert old in page
    return page.replace(old, new)


def test_a_prop_l_keeps_refusing_two_ministries() -> None:
    page = _prop_l_with(b'<a href="/no/dep/test/id1/">Testdepartementet', b'<a href="/x/">Annet')

    refusal = _refused(read_proposition, page, f"{L_BASE}?ch=2")
    assert (refusal.reason, refusal.detail) == (RefusalReason.CONFLICTING_IDENTITY, "ministry")


def test_a_prop_l_keeps_refusing_a_list_out_of_order() -> None:
    first = (
        b'<li><a href="/no/dokumenter/prop.-901-l-20992100/id9000001/?ch=1">1 Innledning</a></li>'
    )
    page = _prop_l_with(first + b"\n", b"").replace(
        b"</a></li>\n    <li>Vedlegg", b"</a></li>\n" + first + b"\n    <li>Vedlegg"
    )

    refusal = _refused(read_proposition, page, f"{L_BASE}?ch=2")
    assert refusal.reason == RefusalReason.CHAPTER_SEQUENCE


# --- extraction ---------------------------------------------------------------------------


def test_an_ordinary_chapter_extracts_into_spans_only() -> None:
    extraction = _chapter_one()

    first = extraction.parts[0]
    assert (extraction.document_type, extraction.session, extraction.proposition_number) == (
        "otprp",
        "2099-2100",
        901,
    )
    assert all(isinstance(entry, Span) for entry in first.entries)
    assert [entry.text for entry in first.entries][:2] == [
        "1 Proposisjonens hovedinnhold",
        "Departementet legger fram et oppdiktet forslag til en strukturell test.",
    ]


def test_the_bill_chapters_lettered_items_are_gaps_never_text() -> None:
    extraction = extract_document(
        [SourcePage(_page("chapter-otprp-bill.html"), f"{BASE}?ch=3", RETRIEVED)]
    )

    gaps = [entry for entry in extraction.parts[0].entries if isinstance(entry, Gap)]
    spans = [entry.text for entry in extraction.parts[0].entries if isinstance(entry, Span)]
    assert {gap.code for gap in gaps if gap.scope == "span"} == {GapCode.UNSUPPORTED_STRUCTURE}
    assert GapCode.MALFORMED_MARKUP in {gap.code for gap in gaps if gap.scope == "part"}
    assert not any(text.startswith(("a)", "b)")) for text in spans)


def test_an_unfetched_chapter_is_a_document_gap() -> None:
    extraction = _chapter_one()

    assert [(gap.code, gap.detail) for gap in extraction.gaps] == [
        (GapCode.NOT_FETCHED, "ch2"),
        (GapCode.NOT_FETCHED, "ch3"),
    ]


# --- rendering, D10 scope and authorship --------------------------------------------------


def _front(payload: bytes) -> dict[str, object]:
    block = payload.decode().split("---\n")[1]
    return {
        key: json.loads(value)
        for key, value in (line.split(": ", 1) for line in block.strip().split("\n"))
    }


def test_the_front_matter_states_the_otprp_identity() -> None:
    extraction = _chapter_one()
    policy = PolicyReference(policy_id="synthetic-policy", policy_version=2, policy_sha256="a" * 64)

    completeness = document_completeness(extraction, frozenset()).model_dump(mode="json")
    front = _front(render_published(extraction, "b" * 64, policy, {"completeness": completeness}))

    assert {key: front[key] for key in ("document_type", "session", "proposition_number")} == {
        "document_type": "otprp",
        "session": "2099-2100",
        "proposition_number": 901,
    }
    assert front["source_url"] == BASE


def test_an_otprp_can_carry_document_authorship() -> None:
    assert DocumentAuthorship(family="otprp", ministry="Testdepartementet").family == "otprp"


@pytest.mark.parametrize("agree", [True, False])
def test_otprp_authorship_requires_both_ministry_sources_to_agree(agree: bool) -> None:
    payload = _page("chapter-otprp.html")
    if agree:
        payload = payload.replace("Etterfølgerdepartementet".encode(), b"Testdepartementet")
    page = SourcePage(payload, f"{BASE}?ch=1", RETRIEVED)
    extraction = extract_document([page])

    authorship = document_authorship(extraction, [page])

    assert authorship == (
        DocumentAuthorship(family="otprp", ministry="Testdepartementet") if agree else None
    )


def test_publication_index_renders_the_otprp_reference_deterministically() -> None:
    entry = CatalogueEntry(
        document_id="regjeringen-171771",
        version_id="a" * 64,
        document_type="otprp",
        session="2002-2003",
        proposition_number=28,
        title="En oppdiktet lov",
        source_url=REAL,
        path="documents/regjeringen-171771.md",
        sha256="b" * 64,
        size_bytes=1,
        batch_id="batch-" + "c" * 56,
    )
    catalogue = Catalogue(documents=(entry,))

    rendered = render_index(catalogue)

    assert rendered == render_index(catalogue)
    assert (
        b"[Ot.prp. nr. 28 (2002-2003) En oppdiktet lov](documents/regjeringen-171771.md)"
        in rendered
    )


def test_the_corpus_path_of_an_otprp_is_in_scope() -> None:
    assert DOCUMENT_PATH.fullmatch("forarbeider/2002-2003/otprp/171771.md")
    assert not DOCUMENT_PATH.fullmatch("forarbeider/2002-2003/stprp/171771.md")


# --- the MCP reader and the coverage count ------------------------------------------------


def test_the_reader_lists_and_serves_an_otprp(tmp_path: Path) -> None:
    write(
        tmp_path, "regjeringen-171771", published(document_id="regjeringen-171771", **OTPRP_FIELDS)
    )
    dataset = ForarbeiderDataset(tmp_path)

    listed = dataset.list_forarbeider()
    served = dataset.get_forarbeider("regjeringen-171771")

    assert listed["unreadable"] == []
    assert [row["document_type"] for row in listed["documents"]] == ["otprp"]
    assert (served["document_type"], served["session"], served["proposition_number"]) == (
        "otprp",
        "2002-2003",
        28,
    )


def test_the_count_serves_an_otprp_beside_a_prop_l(tmp_path: Path) -> None:
    write(tmp_path, "regjeringen-1", published(document_id="regjeringen-1"))
    write(tmp_path, "regjeringen-2", published(document_id="regjeringen-2", **OTPRP_FIELDS))
    folder = sorted((tmp_path / DOCUMENTS).iterdir())

    count = count_served((path.name, path.read_bytes()) for path in folder)

    types = {"prop-l": 1, "prop-ls": 0, "otprp": 1, "innst-l": 0}
    assert count == ServedCount(served=2, unreadable=0, by_document_type=types)


def test_the_committed_coverage_counts_an_otprp(tmp_path: Path) -> None:
    corpus, _ = throwaway_corpus(tmp_path / "lovverk")
    write(corpus, "regjeringen-171771", published(document_id="regjeringen-171771", **OTPRP_FIELDS))

    sha = commit_all(corpus, "forarbeider")

    types = {"prop-l": 0, "prop-ls": 0, "otprp": 1, "innst-l": 0}
    assert forarbeider_coverage(corpus, sha) == {
        "published": 1,
        "unreadable": 0,
        "by_document_type": types,
    }
