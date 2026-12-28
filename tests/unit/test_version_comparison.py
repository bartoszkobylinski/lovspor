"""Two versions of an act differ in the law, in the header, or only in how it is rendered.

``diff_law_versions`` lists ``§`` sections. A table or an annex that stands directly
under a chapter heading is in no section, so a change there went unmentioned. And when
a new renderer laid an unchanged source out anew, every section that looked different
was listed as changed law. The additive object ``comparison`` says which of these a
difference is and reports the text outside the sections.

Each corpus is a real git repository holding one act. The text is invented; a real act
named in a docstring is the one whose shape the test repeats.
"""

import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from lovspor.mcp import CorpusReader, _parse_sections
from lovspor.rendering.document import LegalDocumentFrontMatter
from lovspor.rendering.frontmatter import serialize_frontmatter
from lovspor.rendering.markdown_renderer import render_markdown
from lovspor.version_comparison import Version, _outside_sections
from tests.unit.test_dated_identity import _git, _lose

ACT = "nl-20250202-002"
TITLE = "Lov om prøver (prøveloven)"
NOTHING = {"sections_added": 0, "sections_removed": 0, "sections_changed": 0}
NO_LINES = {"lines_removed": 0, "lines_added": 0, "unified_diff": "", "truncated": False}
FIXTURES = Path(__file__).parents[1] / "fixtures"

SAME = "The two versions do not differ."
ONLY_RENDERED = (
    "The source document is the same: only its rendering in the corpus changed, not the law."
)
LEFT_OUT = "Either version may show text that the other left out."
ONLY_HEADER = "The text is the same; only the header fields in metadata_changes differ."
NOT_SHOWN = (
    "The source document changed, but in nothing the corpus shows: "
    "the text and the header fields are the same."
)
ARRANGED = (
    "The text differs only in its arrangement: where a section stands, "
    "the level of a heading, or blank lines."
)
CHANGED = "The source document changed."
NOT_RECORDED = "The text differs; whether the source document does is not recorded."
MAYBE_RENDERED = (
    "The two versions were not both written by one known renderer, so listed differences, "
    "added and removed sections included, may come from the rendering and not from the law."
)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    corpus = tmp_path / "corpus"
    (corpus / "lover").mkdir(parents=True)
    _git(corpus, "init", "-b", "main")
    return corpus


def _markdown(body: str, day: str, source: str, header: dict[str, object]) -> str:
    fields = {
        "id": ACT,
        "slug": "prøveloven",
        "type": "lov",
        "ref_id": "lov/2025-02-02-2",
        "title": TITLE,
        "short_title": "Prøveloven",
        "language": "nb",
        "ministry": ["Finansdepartementet"],
        "date_in_force": None,
        "last_change_in_force": None,
        "last_updated": None,
        "xml_hash": source,
        "source_provider": "Lovdata",
        "source_dataset": "gjeldende-lover",
        "source_license": "NLOD 2.0",
        "retrieved_at": datetime.fromisoformat(f"{day}T04:00:00+00:00"),
        "status": "current",
        **header,
    }
    front = serialize_frontmatter(LegalDocumentFrontMatter.model_validate(fields))
    return f"{front}\n# {fields['title']}\n\n{body}\n"


def _version(
    repo: Path,
    day: str,
    body: str,
    *,
    source: str = "source A",
    renderer: int | None = 5,
    without: str = "",
    listed: bool = True,
    **header: object,
) -> None:
    """Commit the act as the corpus holds it from ``day`` on.

    ``without`` names a header field the file lacks, ``listed=False`` leaves the act out
    of the manifest; the rest are header values.
    """
    lines = _markdown(body, day, source, header).split("\n")
    kept = [line for line in lines if not (without and line.startswith(f"{without}:"))]
    (repo / "lover" / "prøveloven.md").write_text("\n".join(kept), encoding="utf-8")
    record = {
        "doc_type": "lov",
        "xml_hash": source,
        "markdown_path": "lover/prøveloven.md",
        "source_dataset": "gjeldende-lover",
        "last_seen": f"{day}T04:00:00Z",
        "status": "current",
        "slug": "prøveloven",
        "title": TITLE,
        **({} if renderer is None else {"renderer_version": renderer}),
    }
    documents = {ACT: record} if listed else {}
    payload = {"version": 1, "generated_at": f"{day}T04:00:00Z", "documents": documents}
    (repo / "manifest.json").write_text(json.dumps(payload), encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", f"sync {day}", day=day)


def _diff(repo: Path, date_a: str = "2026-05-03", date_b: str = "2026-05-12") -> dict[str, Any]:
    return CorpusReader(repo).diff_law_versions("prøveloven", date_a, date_b)


def _changed(text: dict[str, Any]) -> list[str]:
    """The removed and added lines of a unified diff, without its two header lines."""
    return [line for line in text["unified_diff"].split("\n")[2:] if line[0] in "+-"]


# ---------- the law changed where no section holds the text ----------


def test_a_changed_table_row_under_a_chapter_heading_is_reported(repo: Path) -> None:
    """``forskrift-om-legemiddelgrossister``, 2026-09-21 to 2026-09-22: one number in
    the table of its annex, 6 to 8, and the answer was 0/0/0."""
    table = (
        "### § 1. Formål\n\nTekst.\n\n## Vedlegg 1. Lagerkrav\n\n"
        "| Kode | Navn | Antall |\n| --- | --- | --- |\n| A10A | Insulin | {} |"
    )
    _version(repo, "2026-05-01", table.format(6))
    _version(repo, "2026-05-10", table.format(8), source="source B")

    diff = _diff(repo)

    assert diff["summary"] == NOTHING
    assert diff["sections"] == []
    outside = diff["comparison"]["text_outside_sections"]
    assert diff["comparison"]["kind"] == "source_changed"
    assert (outside["lines_removed"], outside["lines_added"]) == (1, 1)
    assert _changed(outside) == ["-| A10A | Insulin | 6 |", "+| A10A | Insulin | 8 |"]
    assert " ## Vedlegg 1. Lagerkrav" in outside["unified_diff"].split("\n")
    assert outside["truncated"] is False


def test_a_new_line_in_an_annex_is_reported_beside_a_changed_section(repo: Path) -> None:
    """174 neighbouring versions in lovverk changed both. The answer listed the
    sections and kept silent about the rest, which reads as if that were all."""
    body = "## Kapittel 1. Regler\n\n### § 1. Frist\n\n{}\n\n## Vedlegg 8. Land\n\nAlbania\n\n{}"
    _version(repo, "2026-05-01", body.format("Fristen er tre uker.", "Georgia"))
    _version(
        repo,
        "2026-05-10",
        body.format("Fristen er fire uker.", "Georgia[^1]\n\n[^1]: Gjelder ikke tjenestepass."),
        source="source B",
    )

    diff = _diff(repo)

    outside = diff["comparison"]["text_outside_sections"]
    assert [entry["section_id"] for entry in diff["sections"]] == ["1"]
    assert (outside["lines_removed"], outside["lines_added"]) == (1, 2)
    assert _changed(outside) == [
        "-Georgia",
        "+Georgia[^1]",
        "+[^1]: Gjelder ikke tjenestepass.",
    ]


def test_a_section_that_became_chapter_text_is_found_there(repo: Path) -> None:
    """The section list alone would say that the rule was deleted."""
    _version(repo, "2026-05-01", "### § 1. Formål\n\nTekst.\n\n### § 2. Gebyr\n\nGebyret er 100.")
    _version(
        repo,
        "2026-05-10",
        "### § 1. Formål\n\nTekst.\n\n## Gebyr\n\nGebyret er 100.",
        source="source B",
    )

    diff = _diff(repo)

    assert diff["summary"] == {**NOTHING, "sections_removed": 1}
    outside = diff["comparison"]["text_outside_sections"]
    assert (outside["lines_removed"], outside["lines_added"]) == (0, 2)
    assert _changed(outside) == ["+## Gebyr", "+Gebyret er 100."]


def test_a_long_table_diff_is_cut_and_says_so(repo: Path) -> None:
    """The counts stay complete, and the cut never leaves half a row."""
    rows = [f"| {n} | Ett virkestoff med et langt navn nummer {n} |" for n in range(2000)]
    table = "## Vedlegg 1. Stoffer\n\n" + "\n".join(rows)
    _version(repo, "2026-05-01", table)
    _version(repo, "2026-05-10", table.replace("Ett", "Et"), source="source B")

    outside = _diff(repo)["comparison"]["text_outside_sections"]

    assert (outside["lines_removed"], outside["lines_added"]) == (2000, 2000)
    assert outside["truncated"] is True
    assert 19_000 < len(outside["unified_diff"]) <= 20_000
    assert {line[1:] for line in _changed(outside)} <= set(rows)


@pytest.mark.parametrize(("spare", "cut"), [(0, False), (-1, True)])
def test_a_diff_that_fits_is_whole(
    repo: Path, monkeypatch: pytest.MonkeyPatch, spare: int, cut: bool
) -> None:
    _version(repo, "2026-05-01", "## Vedlegg 1\n\nGammel tekst.")
    _version(repo, "2026-05-10", "## Vedlegg 1\n\nNy tekst.", source="source B")
    whole = _diff(repo)["comparison"]["text_outside_sections"]["unified_diff"]
    monkeypatch.setattr("lovspor.version_comparison.MAX_DIFF_CHARS", len(whole) + spare)

    outside = _diff(repo)["comparison"]["text_outside_sections"]

    assert outside["truncated"] is cut
    assert outside["unified_diff"] == ("\n".join(whole.split("\n")[:-1]) if cut else whole)
    assert whole.endswith("+Ny tekst.")


# ---------- the header changed ----------


def test_a_start_date_that_was_set_is_reported(repo: Path) -> None:
    """``endringslov-til-politiloven``, 2026-11-16 to 2026-11-17: the act got its date
    of entry into force, in the header and in a footnote, and the answer was 0/0/0."""
    body = "## I\n\nI loven gjøres følgende endringer:\n\n## II\n\nLoven gjelder {}."
    note = "Kongen bestemmer.\n\n1 Fra 1. januar 2027 iflg. res. 13 nov 2026 nr. 2356"
    _version(repo, "2026-05-01", body.format("fra den tiden Kongen bestemmer"))
    _version(
        repo,
        "2026-05-10",
        body.format(f"fra den tiden[^1] {note}"),
        source="source B",
        date_in_force="2027-01-01",
    )

    diff = _diff(repo)

    assert diff["summary"] == NOTHING
    assert diff["comparison"]["kind"] == "source_changed"
    assert diff["comparison"]["metadata_changes"] == {
        "date_in_force": {"before": None, "after": "2027-01-01"}
    }
    assert diff["comparison"]["text_outside_sections"]["lines_added"] == 2


def test_a_change_in_the_header_alone_is_metadata(repo: Path) -> None:
    """``viltressursloven``, 2026-10-09 to 2026-10-10: a second ministry."""
    body = "## § 1. Formål\n\nTekst."
    both = ["Finansdepartementet", "Klimadepartementet"]
    _version(repo, "2026-05-01", body)
    _version(repo, "2026-05-10", body, source="source B", ministry=both)

    comparison = _diff(repo)["comparison"]

    assert comparison["kind"] == "metadata_only"
    assert comparison["metadata_changes"] == {
        "ministry": {"before": ["Finansdepartementet"], "after": both}
    }
    assert comparison["text_outside_sections"] == NO_LINES
    assert comparison["rendering_differences"] is None


def test_header_changes_are_told_beside_a_change_of_the_text(repo: Path) -> None:
    _version(repo, "2026-05-01", "## § 1. Formål\n\nGammel.")
    _version(
        repo,
        "2026-05-10",
        "## § 1. Formål\n\nNy.",
        source="source B",
        title='Lov om "prøver"',
        last_change_in_force="2026-05-09",
    )

    comparison = _diff(repo)["comparison"]

    assert comparison["kind"] == "source_changed"
    assert comparison["metadata_changes"] == {
        "title": {"before": TITLE, "after": 'Lov om "prøver"'},
        "last_change_in_force": {"before": None, "after": "2026-05-09"},
    }
    assert _changed(comparison["text_outside_sections"]) == [f"-# {TITLE}", '+# Lov om "prøver"']


# ---------- the source is the same ----------


def test_a_new_rendering_of_an_unchanged_source_is_no_change_of_the_law(repo: Path) -> None:
    """``straffeloven-strl``, 2026-07-15 to 2026-08-15: 157 of 432 sections were listed
    as changed while the source document stayed the same."""
    old = "### § 1. Formål\n\na) første\n\n### § 2. Straff\n\nBot.\n\n### § 3. Frist\n\n1) ett"
    _version(repo, "2026-05-01", old)
    _version(repo, "2026-05-10", old.replace("a)", "- a)").replace("1)", "- 1)"), renderer=8)

    diff = _diff(repo)

    assert diff["summary"] == NOTHING
    assert diff["sections"] == []
    assert diff["comparison"] == {
        "kind": "rendering_only",
        "explanation": f"{ONLY_RENDERED} {LEFT_OUT}",
        "source_hash_a": "source A",
        "source_hash_b": "source A",
        "renderer_version_a": 5,
        "renderer_version_b": 8,
        "renderer_changed": True,
        "doc_id_a": ACT,
        "doc_id_b": ACT,
        "metadata_changes": {},
        "text_outside_sections": NO_LINES,
        "rendering_differences": 2,
    }


def test_text_outside_sections_that_only_looks_different_is_counted_and_not_shown(
    repo: Path,
) -> None:
    _version(repo, "2026-05-01", "## Vedlegg 1\n\nAlbania Georgia")
    _version(repo, "2026-05-10", "## Vedlegg 1\n\n| Albania |\n| --- |\n| Georgia |", renderer=8)

    comparison = _diff(repo)["comparison"]

    assert comparison["kind"] == "rendering_only"
    assert comparison["rendering_differences"] == 0
    assert comparison["text_outside_sections"] == {
        "lines_removed": 1,
        "lines_added": 3,
        "unified_diff": "",
        "truncated": True,
    }


@pytest.mark.parametrize("field", ["eu_basis", "short_title", "language"])
def test_a_header_field_a_later_renderer_added_says_nothing_new_when_it_is_empty(
    repo: Path, field: str
) -> None:
    """``eu_basis`` came into the header after the first states: 3,900 neighbouring
    versions in lovverk differ in nothing but that empty field."""
    body = "## § 1. Formål\n\nTekst."
    empty = {"eu_basis": [], "short_title": None, "language": ""}
    _version(repo, "2026-05-01", body, without=field, **empty)
    _version(repo, "2026-05-10", body, renderer=8, **empty)

    comparison = _diff(repo)["comparison"]

    assert comparison["kind"] == "identical"
    assert comparison["metadata_changes"] == {}


@pytest.mark.parametrize(
    ("field", "value", "before"),
    [("eu_basis", ["32016R0679"], None), ("slug", "prøvelova", "prøveloven")],
)
def test_a_header_that_differs_over_the_same_source_is_rendering(
    repo: Path, field: str, value: object, before: object
) -> None:
    """The source said the same on both days; the corpus wrote it down otherwise."""
    body = "## § 1. Formål\n\nTekst."
    _version(repo, "2026-05-01", body)
    _version(repo, "2026-05-10", body, **{field: value})

    comparison = _diff(repo)["comparison"]

    assert comparison["kind"] == "rendering_only"
    assert comparison["metadata_changes"] == {field: {"before": before, "after": value}}
    assert comparison["rendering_differences"] == 0


def test_blank_lines_alone_are_nothing_to_count(repo: Path) -> None:
    body = "## Kapittel 1\n\nInnledning.\n\n### § 1. Formål\n\nTekst.\n{}\n### § 2. Frist\n\nTekst."
    _version(repo, "2026-05-01", body.format(""))
    _version(repo, "2026-05-10", body.format("\n\n"), renderer=8)

    comparison = _diff(repo)["comparison"]

    assert comparison["kind"] == "rendering_only"
    assert comparison["rendering_differences"] == 0
    assert comparison["text_outside_sections"] == NO_LINES


# ---------- nothing to show ----------


def test_the_same_day_twice_is_identical(repo: Path) -> None:
    _version(repo, "2026-05-01", "## § 1. Formål\n\nTekst.")

    diff = _diff(repo, "2026-05-03", "2026-05-03")

    assert diff["resolved_commit_a"] == diff["resolved_commit_b"]
    assert diff["comparison"]["kind"] == "identical"
    assert diff["comparison"]["renderer_changed"] is False
    assert diff["comparison"]["rendering_differences"] is None


def test_an_act_that_was_only_fetched_again_is_identical(repo: Path) -> None:
    _version(repo, "2026-05-01", "## § 1. Formål\n\nTekst.")
    _version(repo, "2026-05-10", "## § 1. Formål\n\nTekst.")

    diff = _diff(repo)

    assert diff["resolved_commit_a"] != diff["resolved_commit_b"]
    assert diff["comparison"]["kind"] == "identical"
    assert diff["comparison"]["metadata_changes"] == {}


def test_a_source_change_the_file_does_not_show_is_not_called_identical(repo: Path) -> None:
    """634 neighbouring versions in lovverk differ in the hash of the source alone."""
    _version(repo, "2026-05-01", "## § 1. Formål\n\nTekst.")
    _version(repo, "2026-05-10", "## § 1. Formål\n\nTekst.", source="source B")

    diff = _diff(repo)

    assert diff["summary"] == NOTHING
    comparison = diff["comparison"]
    assert comparison["kind"] == "source_changed"
    assert (comparison["source_hash_a"], comparison["source_hash_b"]) == ("source A", "source B")
    assert comparison["metadata_changes"] == {}
    assert comparison["text_outside_sections"] == NO_LINES


# ---------- the answer explains itself: a caller sees it without the documentation ----------

TWO = "## § 1. Formål\n\nTekst.\n\n## § 2. Unntak\n\nAnnen tekst."
TURNED = "## § 2. Unntak\n\nAnnen tekst.\n\n## § 1. Formål\n\nTekst."
UNSURE = f"{CHANGED} {MAYBE_RENDERED}"


@pytest.mark.parametrize(
    ("body", "later", "explanation"),
    [
        (TWO, {}, SAME),
        (
            TWO.replace("Tekst", "**Tekst**"),
            {"renderer": 8},
            f"{ONLY_RENDERED} {LEFT_OUT}",
        ),
        (TWO, {"renderer": 8, "eu_basis": ["32016R0679"]}, ONLY_RENDERED),
        (
            TWO,
            {"source": "source B", "date_in_force": "2026-05-10"},
            f"{CHANGED} {ONLY_HEADER}",
        ),
        (TWO, {"without": "xml_hash", "date_in_force": "2026-05-10"}, ONLY_HEADER),
        (TWO, {"source": "source B"}, NOT_SHOWN),
        (TURNED, {"source": "source B"}, ARRANGED),
        (TURNED, {"source": "source B", "date_in_force": "2026-05-10"}, CHANGED),
        (TWO.replace("## § 2", "### § 2"), {"source": "source B"}, ARRANGED),
        (TWO.replace("\n\nAnnen", "\n\n\nAnnen"), {"source": "source B"}, ARRANGED),
        (TWO.replace("Annen", "Ny"), {"source": "source B"}, CHANGED),
        (TWO.replace("Annen", "Ny"), {"source": "source B", "renderer": 8}, UNSURE),
        (TWO.replace("Annen", "Ny"), {"source": "source B", "renderer": None}, UNSURE),
        (f"Innledning.\n\n{TWO}", {"source": "source B"}, CHANGED),
        (TWO.replace("Annen", "Ny"), {"without": "xml_hash"}, NOT_RECORDED),
        (TURNED, {"without": "xml_hash"}, ARRANGED),
    ],
    ids=[
        "identical",
        "rendering",
        "rendering of the header alone",
        "header",
        "header, no hash",
        "source alone",
        "order",
        "order and header",
        "heading level",
        "blank line",
        "section",
        "section, renderer too",
        "section, renderer unknown",
        "outside sections",
        "no hash",
        "order, no hash",
    ],
)
def test_the_comparison_says_in_words_what_it_found(
    repo: Path, body: str, later: dict[str, Any], explanation: str
) -> None:
    """683 of 2,653 changes of the source between neighbouring versions in lovverk list nothing."""
    _version(repo, "2026-05-01", TWO)
    _version(repo, "2026-05-10", body, **later)

    diff = _diff(repo)

    assert diff["comparison"]["explanation"] == explanation
    listed = diff["sections"] or diff["comparison"]["metadata_changes"]
    if explanation in (NOT_SHOWN, ARRANGED):
        assert not listed
        assert diff["comparison"]["text_outside_sections"] == NO_LINES


# ---------- what is not known is not claimed ----------


@pytest.mark.parametrize(
    ("before", "after", "changed"),
    [(5, 8, True), (5, 5, False), (None, 8, None), (5, None, None), (None, None, None)],
)
def test_a_source_change_says_whether_the_renderer_changed_too(
    repo: Path, before: int | None, after: int | None, changed: bool | None
) -> None:
    """Then the section list may hold both, and nothing can tell them apart."""
    _version(repo, "2026-05-01", "## § 1. Formål\n\nGammel.", renderer=before)
    _version(repo, "2026-05-10", "## § 1. Formål\n\nNy.", renderer=after, source="source B")

    diff = _diff(repo)

    assert [entry["section_id"] for entry in diff["sections"]] == ["1"]
    comparison = diff["comparison"]
    assert comparison["kind"] == "source_changed"
    assert comparison["renderer_changed"] is changed
    assert (comparison["renderer_version_a"], comparison["renderer_version_b"]) == (before, after)
    assert comparison["rendering_differences"] is None


@pytest.mark.parametrize("later", [{}, {"source": "source B"}])
def test_text_that_is_gone_is_told_like_text_that_came(repo: Path, later: dict[str, Any]) -> None:
    """Only removed lines, outside every section."""
    _version(repo, "2026-05-01", f"Innledning.\n\n{TWO}")
    _version(repo, "2026-05-10", TWO, **later)

    comparison = _diff(repo)["comparison"]

    assert comparison["text_outside_sections"]["lines_removed"] == 1
    assert comparison["explanation"] == (CHANGED if later else f"{ONLY_RENDERED} {LEFT_OUT}")


def test_a_manifest_that_is_none_leaves_the_renderer_open(repo: Path) -> None:
    """The two texts were found without it."""
    _version(repo, "2026-05-01", "## § 1. Formål\n\nGammel.")
    (repo / "manifest.json").write_text("{not json", encoding="utf-8")
    _git(repo, "commit", "-am", "damage", day="2026-05-02")
    _version(repo, "2026-05-10", "## § 1. Formål\n\nNy.", source="source B")

    comparison = _diff(repo)["comparison"]

    assert (comparison["renderer_version_a"], comparison["renderer_version_b"]) == (None, 5)
    assert comparison["explanation"] == UNSURE


def test_a_renderer_the_corpus_cannot_name_is_not_known(repo: Path) -> None:
    """Both texts are found without the manifests, so the answer stands."""
    _version(repo, "2026-05-01", "## § 1. Formål\n\nGammel.")
    _version(repo, "2026-05-10", "## § 1. Formål\n\nNy.", source="source B", listed=False)
    _lose(repo, "HEAD~1", "manifest.json")
    _version(repo, "2026-05-20", "## § 1. Formål\n\nNyest.", source="source C", renderer=8)

    lost = _diff(repo, "2026-05-03", "2026-05-22")["comparison"]
    unlisted = _diff(repo, "2026-05-12", "2026-05-22")["comparison"]

    for comparison in (lost, unlisted):
        assert comparison["kind"] == "source_changed"
        assert (comparison["renderer_version_a"], comparison["renderer_version_b"]) == (None, 8)
        assert comparison["renderer_changed"] is None


@pytest.mark.parametrize("missing_in", ["2026-05-01", "2026-05-10", "both"])
def test_without_a_source_hash_a_difference_is_never_called_rendering(
    repo: Path, missing_in: str
) -> None:
    for day, text in (("2026-05-01", "Gammel."), ("2026-05-10", "Ny.")):
        without = "xml_hash" if missing_in in (day, "both") else ""
        _version(repo, day, f"## § 1. Formål\n\n{text}", without=without)

    diff = _diff(repo)

    assert diff["comparison"]["kind"] == "source_changed"
    assert diff["summary"] == {**NOTHING, "sections_changed": 1}


def test_without_a_source_hash_the_same_file_is_identical(repo: Path) -> None:
    _version(repo, "2026-05-01", "## § 1. Formål\n\nTekst.", without="xml_hash")
    _version(repo, "2026-05-10", "## § 1. Formål\n\nTekst.")

    comparison = _diff(repo)["comparison"]

    assert comparison["kind"] == "identical"
    assert (comparison["source_hash_a"], comparison["source_hash_b"]) == (None, "source A")


def test_a_header_value_that_is_no_text_names_nothing() -> None:
    version = Version('---\nid: 5\nxml_hash:\n  - "a"\n---\n', None)

    assert version.named("id") is None
    assert version.named("xml_hash") is None


def test_a_file_that_carries_no_id_says_so(repo: Path) -> None:
    _version(repo, "2026-05-01", "## § 1. Formål\n\nTekst.", without="id")
    _version(repo, "2026-05-10", "## § 1. Formål\n\nTekst.")

    comparison = _diff(repo)["comparison"]

    assert (comparison["doc_id_a"], comparison["doc_id_b"]) == (None, ACT)


# ---------- every line is somewhere ----------

EVERY_HEADING = """# Lov om prøver

Innledning før første overskrift.

## Kapittel 1. Regler

Tekst rett under kapitlet.

### § 1-1. Formål

Tekst i § 1-1.

  * innrykket punkt

### Merknad

Tekst i merknaden.

### —

Tekst under en overskrift uten bokstaver.

#### § 1-2 Uten punktum

Tekst i § 1-2.

## (tom)

Tekst under en tom overskrift.

## § 2. Flat paragraf

Tekst i § 2.
#ikke en overskrift

###### Dypest

Tekst.

## Vedlegg 1

| A | B |""".replace("(tom)", "")


@pytest.mark.parametrize(
    "text",
    [
        EVERY_HEADING,
        *(render_markdown(path.read_bytes()) for path in sorted(FIXTURES.glob("synthetic-*.xml"))),
    ],
)
def test_every_line_is_in_a_section_or_outside_of_them(text: str) -> None:
    """The two readers of the headings agree, so no line falls between them."""
    sections = _parse_sections(text)
    outside = _outside_sections(text)
    lines = Counter(line.strip() for line in text.split("\n") if line.strip())
    held = Counter(
        line.strip() for part in sections for line in part["body"].split("\n") if line.strip()
    )

    left = lines - held - Counter(line.strip() for line in outside)

    assert left.total() == len(sections)
    assert all(line.startswith("##") for line in left)


def test_the_lines_outside_are_the_ones_no_section_holds() -> None:
    assert _outside_sections(EVERY_HEADING) == [
        "# Lov om prøver",
        "Innledning før første overskrift.",
        "## Kapittel 1. Regler",
        "Tekst rett under kapitlet.",
        "### —",
        "Tekst under en overskrift uten bokstaver.",
        "## ",
        "Tekst under en tom overskrift.",
        "## Vedlegg 1",
        "| A | B |",
    ]


# ---------- an ordinary change of a section reads as before ----------


def test_an_ordinary_section_change_keeps_its_summary_and_sections(repo: Path) -> None:
    body = "## Kapittel 1. Regler\n\n### § 1. Frist\n\n{}\n\n### § 2. Formål\n\nTekst."
    _version(repo, "2026-05-01", body.format("Fristen er tre uker."))
    _version(repo, "2026-05-10", body.format("Fristen er fire uker."), source="source B")

    diff = _diff(repo)

    assert diff["summary"] == {**NOTHING, "sections_changed": 1}
    assert diff["sections"] == [
        {
            "section_id": "1",
            "occurrence": 1,
            "heading": "§ 1. Frist",
            "change_type": "changed",
            "unified_diff": (
                "--- before\n+++ after\n@@ -1,2 +1,2 @@\n § 1. Frist\n"
                "-Fristen er tre uker.\n+Fristen er fire uker."
            ),
        }
    ]


def test_an_ordinary_section_change_has_nothing_outside_the_sections(repo: Path) -> None:
    _version(repo, "2026-05-01", "## Kapittel 1\n\n### § 1. Frist\n\nTre uker.")
    _version(repo, "2026-05-10", "## Kapittel 1\n\n### § 1. Frist\n\nFire uker.", source="source B")

    comparison = _diff(repo)["comparison"]

    assert comparison["kind"] == "source_changed"
    assert comparison["text_outside_sections"] == NO_LINES
    assert comparison["metadata_changes"] == {}
