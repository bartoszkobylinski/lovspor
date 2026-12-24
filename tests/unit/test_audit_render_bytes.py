"""Guard the corpus-audit instrument itself.

``scripts/audit_render_bytes.py`` is the only tool that measures whether the
rendered corpus still contains the source text, and its verdict is the gate on
a corpus-wide re-render. A measuring instrument that silently stops measuring
manufactures confidence, so its metric core is pinned here: the two coverage
metrics must register damage, and the fabricated-token counter must fire on a
fused boundary and stay silent on a faithful render.

The script is not an importable package (it lives in ``scripts/`` precisely
because it imports the engine but is not part of it), so it is loaded from its
path — the same "test the artifact where it actually lives" approach as
``test_deploy_landing.py``.
"""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest
from lxml import etree

from lovspor.errors import ParseError
from lovspor.rendering.markdown_renderer import render_markdown

_SCRIPT = Path(__file__).parent.parent.parent / "scripts" / "audit_render_bytes.py"


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("audit_render_bytes", _SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


audit = _load_script()


# --------------------------------------------------------------------------
# char coverage — "is the text still there at all?"
# --------------------------------------------------------------------------


def test_char_coverage_is_total_when_the_markdown_keeps_every_character() -> None:
    xml = audit._alnum_stream("Enhver kan yte rettslig bistand mot vederlag")
    md = audit._alnum_stream("**Enhver** kan yte rettslig bistand, mot vederlag.")

    # Punctuation and emphasis are stripped on both sides, so formatting the
    # same text differently must not read as content loss.
    assert audit._char_coverage(xml, md) == 1.0


def test_char_coverage_falls_when_a_passage_is_excised() -> None:
    source = "Kongen kan gi forskrift om gjennomforing og utfylling av loven " * 4
    xml = audit._alnum_stream(source)
    half = audit._alnum_stream(source[: len(source) // 2])

    assert audit._char_coverage(xml, half) < 0.6


def test_char_coverage_of_empty_source_is_total_not_zero() -> None:
    # A document with no body text has nothing to lose; scoring it 0 would
    # flood the flag list with documents that are fine.
    assert audit._char_coverage("", "anything") == 1.0


def test_char_coverage_ignores_text_the_renderer_adds() -> None:
    xml = audit._alnum_stream("navn og adresse")
    md = audit._alnum_stream("navn og adresse — se ogsa kapittel 3 og vedlegg 1")

    # One-directional on purpose: added content cannot raise the score above
    # what the source justifies, and must not lower it either.
    assert audit._char_coverage(xml, md) == 1.0


# --------------------------------------------------------------------------
# token coverage — "are word boundaries intact?"
# --------------------------------------------------------------------------


def test_token_coverage_collapses_when_words_fuse_although_characters_survive() -> None:
    # The exact defect class found in kredittopplysningsforskriften § 2:
    # a nine-item <ol> flattened into one run-on string.
    xml_text = "Grunndata: navn folkeregistrert adresse telefonnummer"
    fused = "Grunndata:navnfolkeregistrert adressetelefonnummer"

    xml_counts = audit._words(xml_text)
    fused_counts = audit._words(fused)

    assert audit._char_coverage(audit._alnum_stream(xml_text), audit._alnum_stream(fused)) > 0.5
    assert audit._coverage(xml_counts, fused_counts) < 0.3


def test_token_coverage_is_total_for_a_faithful_render() -> None:
    xml_counts = audit._words("navn folkeregistrert adresse telefonnummer")
    md_counts = audit._words("- navn\n- folkeregistrert adresse\n- telefonnummer\n")

    assert audit._coverage(xml_counts, md_counts) == 1.0


def test_token_coverage_weights_long_words_more_than_short_ones() -> None:
    xml_counts = audit._words("saksbehandlingsregler og")
    lost_long = audit._words("og")
    lost_short = audit._words("saksbehandlingsregler")

    # Losing a 21-character legal term is not the same defect size as losing
    # a conjunction, so the metric must not treat them as one token each.
    assert audit._coverage(xml_counts, lost_long) < audit._coverage(xml_counts, lost_short)


def test_missing_words_reports_the_heaviest_deficits_first() -> None:
    xml_counts = audit._words("saksbehandlingsregler og og og")
    md_counts = audit._words("")

    sample = audit._missing_words(xml_counts, md_counts)

    assert sample[0].startswith("saksbehandlingsregler")


# --------------------------------------------------------------------------
# fabricated tokens — the counter behind the 74,622 figure
# --------------------------------------------------------------------------


def _fabricated(xml_text: str, md_body: str) -> dict[str, int]:
    """Reproduce the script's novel-token rule over two ready-made strings."""
    xml_counts = audit._words(xml_text)
    md_counts = audit._words(md_body)
    return {t: n for t, n in md_counts.items() if t not in xml_counts}


def test_a_fused_boundary_produces_a_word_absent_from_the_source() -> None:
    fabricated = _fabricated("oppfyller kravene", "oppfyllerkravene")

    assert fabricated == {"oppfyllerkravene": 1}


def test_a_faithful_render_fabricates_nothing() -> None:
    fabricated = _fabricated("oppfyller kravene", "**oppfyller** kravene\n\n")

    assert fabricated == {}


def test_synthesized_markdown_is_not_counted_as_fabricated_text() -> None:
    # Link destinations, list markers and heading marks have no counterpart in
    # any XML text node. Counting them would report every healthy document as
    # fabricating, and the real signal would drown.
    md = (
        "## Kapittel 1\n\n"
        "1. [forskriften](forskrift/2003-11-06-1318) gjelder\n"
        "- navn\n"
        "> Endret ved lov 12 mai 2000\n"
    )
    body = audit._md_body(md)

    fabricated = _fabricated(
        "Kapittel 1 forskriften gjelder navn Endret ved lov 12 mai 2000",
        body,
    )

    assert fabricated == {}


def test_md_body_strips_the_frontmatter_before_measuring() -> None:
    md = '---\nslug: "lovdata"\nrenderer_version: 3\n---\nEnhver kan yte bistand\n'

    body = audit._md_body(md)

    assert "renderer_version" not in body
    assert "Enhver kan yte bistand" in body


def test_inline_markup_inside_a_word_does_not_split_it() -> None:
    # "CO<sub>2</sub>" is one word. Splitting it made the renderer's correct
    # "CO2" look like a fabricated token — 13,499 of the 13,501 reported on
    # 2026-07-27 were this, and they hid the 140 that were real.
    root = etree.fromstring(
        '<main><article class="legalP">avgift per km<sup>2</sup> for CO<sub>2</sub>'
        '<sup class="footnotereference">1</sup>.</article></main>',
    )

    text = audit._all_text(root)

    assert "km2" in text
    assert "co2" in text.lower()
    assert "km 2" not in text


def test_a_block_boundary_still_separates_two_words() -> None:
    root = etree.fromstring(
        '<main><article class="legalP">gjelder, eller</article>'
        '<article class="legalP">dersom eieren</article></main>',
    )

    text = audit._all_text(root)

    assert "eller dersom" in text
    assert "ellerdersom" not in text


def test_a_void_block_element_separates_the_text_around_it() -> None:
    # <br/> carries no text, so a model built from the two text nodes'
    # ancestries cannot see it and would glue the cell's two lines together.
    root = etree.fromstring(
        "<main><table><tbody><tr><td>Akademia Rolnicza<br/>2. Uniwersytet</td>"
        "</tr></tbody></table></main>",
    )

    assert "Rolnicza 2. Uniwersytet" in audit._all_text(root)


def test_md_body_strips_a_nested_list_marker_sharing_its_parents_line() -> None:
    # A nested list whose first item shares the outer marker's line renders as
    # "9. 1. Landbruksdepartementet". One marker stripped leaves a stray "1".
    body = audit._md_body("9. 1. Landbruksdepartementet endres\n")

    assert body.startswith("Landbruksdepartementet")


def test_md_body_unescapes_without_mistaking_escaped_text_for_a_list_marker() -> None:
    # The renderer escapes body text that genuinely begins "1." so Markdown
    # does not read it as a list. Undoing escapes before marker-stripping
    # would delete the real legal numbering along with synthesized markers.
    body = audit._md_body("1\\. januar trer loven i kraft\n")

    assert body.startswith("1. januar")


# --------------------------------------------------------------------------
# not-in-force elision — the documented renderer drop
# --------------------------------------------------------------------------


def test_elision_drops_a_future_subtree_but_keeps_the_text_after_it() -> None:
    root = etree.fromstring(
        '<main><article class="legalP">gjeldende tekst'
        '<span class="futureLegalArticle">fremtidig tekst</span>'
        "etterfolgende tekst</article></main>",
    )

    audit._elide_not_in_force(root)
    text = audit._all_text(root)

    assert "fremtidig" not in text
    # The tail is the sibling's text, not part of the elided subtree: dropping
    # it with the subtree would understate the XML side and hide real loss.
    assert "etterfolgende tekst" in text
    assert "gjeldende tekst" in text


def test_elision_reattaches_the_tail_where_it_stood_not_at_the_front() -> None:
    # elem.getprevious() answers None once the element is detached, so taking it
    # after the removal sent every tail to parent.text — in front of the
    # siblings that preceded it. The XML side then carried the document's own
    # words out of order, which the char n-gram metric reads as loss.
    root = etree.fromstring(
        '<main><p>Aaa <i>kursiv</i> <span class="futuretitle">BORTE</span> Bbb</p></main>',
    )

    audit._elide_not_in_force(root)

    assert audit._all_text(root).split() == ["Aaa", "kursiv", "Bbb"]


def _header(inner: str, tag: str = "h3") -> etree._Element:
    return etree.fromstring(f'<main><{tag} class="legalArticleHeader">{inner}</{tag}></main>')


def test_a_heading_footnote_marker_is_elided_as_a_documented_drop() -> None:
    # _render_legal_article_header renders the two spans and nothing else.
    # Counting the marker as loss would hold the metric permanently above zero
    # for a drop the renderer documents and defends.
    root = _header(
        '<span class="legalArticleValue">§ 5</span>.'
        '<sup class="footnotereference">1</sup> '
        '<span class="legalArticleTitle">(skade som ikkje kan krevjast)</span>',
    )

    audit._elide_dropped_heading_marks(root)
    text = audit._all_text(root)

    assert "§ 5" in text
    assert "(skade som ikkje kan krevjast)" in text
    # "§ 5.1" is what emitting it verbatim would produce, and reads as a
    # citation of subsection 5.1 — the reason for the drop in the first place.
    assert "5.1" not in text


def test_eliding_the_marker_leaves_the_rest_of_the_heading_intact() -> None:
    root = _header(
        '<span class="legalArticleValue">§ 1</span>. '
        '<span class="legalArticleTitle">Lovens <i>område</i>.</span>'
        '<sup class="footnotereference">1</sup>',
    )

    audit._elide_dropped_heading_marks(root)

    assert "Lovens" in audit._all_text(root)
    assert "område" in audit._all_text(root)


def test_a_heading_without_a_value_span_keeps_everything() -> None:
    # The renderer falls back to the full inline walk there, so nothing is
    # dropped and the audit must not pretend otherwise.
    root = _header('Fritekst<sup class="footnotereference">1</sup>')

    audit._elide_dropped_heading_marks(root)

    assert "1" in audit._all_text(root)


def test_an_h2_marker_is_elided_since_renderer_8() -> None:
    # _render_h2_legal_article_header assembles the two spans and drops the
    # sibling marker, the same documented drop as h3-h6.
    root = _header(
        '<span class="legalArticleValue">§ 7</span>. '
        '<span class="legalArticleTitle">Tittel</span>'
        '<sup class="footnotereference">1</sup>',
        tag="h2",
    )

    audit._elide_dropped_heading_marks(root)

    assert not audit._all_text(root).endswith("1")
    assert "Tittel" in audit._all_text(root)


def test_an_h2_marker_inside_a_span_is_elided_but_an_h3_one_is_kept() -> None:
    # The h2 drop is wider than h3-h6's: the renderer omits an in-span marker
    # on h2, while h3-h6 keep it delimited as [^n] — so its text IS in their
    # Markdown and eliding it there would misstate what the renderer does.
    inner = (
        '<span class="legalArticleValue">§ 1</span>. '
        '<span class="legalArticleTitle">Definisjoner'
        '<sup class="footnotereference">1</sup></span>'
    )

    h2 = _header(inner, tag="h2")
    audit._elide_dropped_heading_marks(h2)
    assert "1" not in audit._all_text(h2).replace("§ 1", "")

    h3 = _header(inner, tag="h3")
    audit._elide_dropped_heading_marks(h3)
    assert "Definisjoner1" in audit._all_text(h3).replace(" ", "")


def test_an_h2_heading_without_a_value_span_keeps_its_marker() -> None:
    # No value span means the renderer falls back to the full inline walk and
    # emits the marker, on h2 exactly as on h3-h6.
    root = _header('Amtskasserere<sup class="footnotereference">1</sup>', tag="h2")

    audit._elide_dropped_heading_marks(root)

    assert "1" in audit._all_text(root)


def test_a_wrapper_holding_a_rendered_span_is_not_elided() -> None:
    root = _header(
        '<span class="futuretitle"><span class="legalArticleValue">§ 3</span></span>'
        '<span class="legalArticleTitle">Tittel</span>',
    )

    audit._elide_dropped_heading_marks(root)

    assert "§ 3" in audit._all_text(root)


def test_body_root_refuses_a_document_without_a_main_element() -> None:
    with pytest.raises(ParseError, match="no <main>"):
        audit._body_root(b"<document><header>metadata only</header></document>")


# --------------------------------------------------------------------------
# the place of a table cell
# --------------------------------------------------------------------------


def _reasons(tmp_path: Path, source: str, markdown: str) -> list[str]:
    """What the audit finds wrong with ``markdown`` as the text of ``source``."""
    return _audited(tmp_path, source, markdown).reasons


def _audited(tmp_path: Path, source: str, markdown: str) -> audit.DocResult:
    xml = (
        "<!DOCTYPE html><html><head><title>Forskrift</title></head><body>"
        '<header class="documentHeader"><h1 class="documentTitle">Forskrift om risiko</h1></header>'
        f'<main class="documentBody">{source}</main></body></html>'
    ).encode()
    record = {
        "slug": "forskrift-om-risiko",
        "source_dataset": "gjeldende-sentrale-forskrifter",
        "xml_hash": audit.hash_normalized_xml(xml),
        "last_seen": "2026-12-23T00:00:00Z",
        "markdown_path": "forskrift-om-risiko.md",
    }
    (tmp_path / "forskrift-om-risiko.md").write_text(markdown, encoding="utf-8")
    result = audit.audit_one("sf-20260101-0001", record, xml, tmp_path, 0.995, 0.999)
    assert result.vintage_match
    return result


def _grid(rows: str) -> list[list[str]]:
    main = audit._body_root(
        f"<html><body><main><table>{rows}</table></main></body></html>".encode()
    )
    [grid] = audit._source_tables(main)
    return grid


def test_a_cell_that_spans_rows_holds_its_column_in_each_of_them() -> None:
    """Two spans of unequal length, the second in the middle of its row."""
    grid = _grid(
        '<tbody><tr><td rowspan="3">a</td><td rowspan="2">b</td><td>c</td></tr>'
        "<tr><td>d</td></tr><tr><td>e</td><td>f</td></tr></tbody>"
    )

    assert grid == [[], ["a", "b", "c"], ["〃a", "〃b", "d"], ["〃a", "e", "f"]]


def test_a_span_ends_with_its_group_and_the_header_comes_first() -> None:
    grid = _grid(
        "<tbody><tr><td>1</td><td>2</td></tr></tbody>"
        '<thead><tr><th>x</th><th rowspan="9">y</th></tr><tr><th>z</th></tr></thead>'
    )

    assert grid == [["x", "y"], ["1", "2"], ["z", "〃y"]]


@pytest.mark.parametrize(("rowspan", "marked"), [("0", True), ("2", True), ("x", False)])
def test_a_wide_cell_holds_all_its_columns_in_the_rows_below(rowspan: str, marked: bool) -> None:
    grid = _grid(
        f'<tbody><tr><td rowspan="{rowspan}" colspan="2">a</td><td>b</td></tr>'
        "<tr><td>c</td></tr></tbody>"
    )

    assert grid == [[], ["a", "", "b"], ["〃a", "", "c"] if marked else ["c"]]


def test_a_cell_without_a_letter_or_figure_is_repeated_like_any_other() -> None:
    grid = _grid('<tbody><tr><td rowspan="2">-</td><td>a</td></tr><tr><td>b</td></tr></tbody>')

    assert grid == [[], ["", "a"], ["〃", "b"]]
    assert audit._shown_tables("|  |  |\n| --- | --- |\n| - | a |\n| 〃 - | b |\n") == [
        [["", ""], ["", "a"], ["〃", "b"]]
    ]


def test_the_shown_table_is_read_from_a_quote_and_from_a_list() -> None:
    shown = audit._shown_tables(
        "---\nid: x\n---\n\n1. Se:\n\n   | Nr | [§ 1](lov/x) |\n   | --- | --- |\n"
        "   | 1. januar | a \\| b<br>c |\n\n> | 〃 A[^1] |  |\n> | --- | --- |\n"
    )

    assert shown == [[["nr", "1"], ["1januar", "abc"]], [["〃a1", ""]]]


def test_the_shown_table_can_start_on_the_line_of_its_list_mark() -> None:
    """særavgiftsforskriften lists the dyes in a table of its own item."""
    shown = audit._shown_tables("2. derivater:\n\n   1. |  |\n      | --- |\n      | N- |\n")

    assert shown == [[[""], ["n"]]]


_SPANNING = (
    '<table><tbody><tr><td rowspan="2">Ikke skattepliktig</td><td>uten</td></tr>'
    "<tr><td>med</td></tr></tbody></table>"
)
_FIRST_ROW = "|  |  |\n| --- | --- |\n| Ikke skattepliktig | uten |\n"


@pytest.mark.parametrize(
    ("second_row", "reason"),
    [
        ("| 〃 Ikke skattepliktig | med |", None),
        ("| med |  |", "cells_out_of_place=2"),
        ("|  | med |", "cells_out_of_place=1"),
        ("| Ikke skattepliktig | med |", "cells_out_of_place=1"),
        ("", "cells_out_of_place=2"),
        ("\n| 〃 Ikke skattepliktig | med |", "tables 2!=1"),
    ],
    ids=["right", "moved to the left", "left blank", "not marked", "missing", "torn apart"],
)
def test_a_cell_in_another_place_is_flagged(
    tmp_path: Path, second_row: str, reason: str | None
) -> None:
    """Moved to the left is what renderer 10 published, with every word there."""
    reasons = _reasons(tmp_path, _SPANNING, _FIRST_ROW + second_row + "\n")

    assert [r for r in reasons if r.startswith(("cells", "tables"))] == ([reason] if reason else [])


def test_repeated_formatted_cell_keeps_escaped_pipe_and_does_not_hide_its_neighbor(
    tmp_path: Path,
) -> None:
    source = (
        '<table><tbody><tr><td rowspan="2"><strong>Fisk | kjøtt</strong></td>'
        "<td>først</td></tr><tr><td>deretter</td></tr></tbody></table>"
    )
    xml = f'<html><body><main class="documentBody">{source}</main></body></html>'
    markdown = render_markdown(xml.encode())

    assert "| 〃 **Fisk \\| kjøtt** | deretter |" in markdown
    assert not [
        r for r in _reasons(tmp_path, source, markdown) if r.startswith(("cells", "tables"))
    ]
    body = audit._md_body(markdown)
    assert "deretter" in body
    assert body.count("Fisk") == 1


_LETTERED = (
    '<ol><li data-name="a."><article>Innledning:<ol><li data-name="1."><p>en</p></li>'
    '<li data-name="3."><p>tre</p></li></ol></article></li>'
    '<li data-name="c."><article>Slutt.</article></li></ol>'
)


@pytest.mark.parametrize(
    ("shown", "reason"),
    [
        ("- a. Innledning:\n\n  - 1\\. en\n  - 3\\. tre\n- c. Slutt.\n", None),
        ("1. Innledning:\n\n   1. en\n   2. tre\n2. Slutt.\n", "marks_out_of_place=3"),
        ("- c. Innledning:\n\n  - 1\\. en\n  - 3\\. tre\n- a. Slutt.\n", "marks_out_of_place=2"),
        ("- a. Innledning:\n\n  - 1\\. en\n  - tre\n- c. Slutt.\n", "marks_out_of_place=1"),
        ("- a. Innledning:\n\n  - 1\\. en 3. tre\n- c. Slutt.\n", "list_items 3!=4"),
    ],
    ids=["right", "counted anew", "swapped", "left out", "run together"],
)
def test_an_item_with_another_mark_is_flagged(
    tmp_path: Path, shown: str, reason: str | None
) -> None:
    """Counted anew is what renderer 11 published, with every word of the text there."""
    reasons = _reasons(tmp_path, _LETTERED, shown)

    assert [r for r in reasons if r.startswith(("marks", "list"))] == ([reason] if reason else [])


@pytest.mark.parametrize(
    ("source", "shown", "wrong"),
    [
        # Numbers from one, and a list without marks: Markdown counts these itself.
        ('<ol><li data-name="1.">x</li><li data-name="2.">y</li></ol>', "1. x\n2. y\n", 0),
        ("<ol><li>x</li><li>y</li></ol>", "1. x\n2. y\n", 0),
        ("<ol><li>x</li><li>y</li></ol>", "1. x\n3. y\n", 1),
        # A dash in the source is the bullet; a number there would be an invented one.
        ('<ul><li data-name="-">x</li><li>y</li></ul>', "- x\n- y\n", 0),
        ('<ul><li data-name="-">x</li><li>y</li></ul>', "- x\n1. y\n", 1),
        ('<ul><li data-name="\u2013">x</li><li data-name="\u2022">y</li></ul>', "- x\n- y\n", 0),
        # Several items on one line, an item with nothing behind its mark, a quoted list.
        ("<ol><li><ul><li>x</li></ul></li></ol>", "1. - x\n", 0),
        ('<ol><li data-name="a."></li></ol>', "- a.\n", 0),
        ('<ol><li data-name="*">x</li></ol>', "> - \\* x\n", 0),
        # The mark is a word, not the beginning of one.
        ('<ol><li data-name="a">x</li></ol>', "- av x\n", 1),
        # A heading that begins with a number is no item.
        ("<h3>2. Fangst</h3><ul><li>x</li></ul>", "### 2. Fangst\n\n- x\n", 0),
    ],
)
def test_the_mark_of_every_item_is_read(source: str, shown: str, wrong: int) -> None:
    main = etree.fromstring(f"<main>{source}</main>")

    marks = audit._source_marks(main)

    assert audit._marks_out_of_place(marks, audit._shown_items(shown)) == wrong


def test_a_mark_written_as_text_costs_no_coverage(tmp_path: Path) -> None:
    source = _LETTERED * 3 + '<ol><li data-name="1.">x</li><li data-name="2.">y</li></ol>'
    shown = "- a. Innledning:\n\n  - 1\\. en\n  - 3\\. tre\n- c. Slutt.\n" * 3 + "\n1. x\n2. y\n"

    assert not [r for r in _reasons(tmp_path, source, shown) if "coverage" in r]


def test_a_mark_that_is_not_written_costs_coverage(tmp_path: Path) -> None:
    result = _audited(tmp_path, '<ol><li data-name="a.">Fisk</li></ol>', "1. Fisk\n")

    assert (result.coverage_raw, result.coverage_adjusted) == (4 / 5, 4 / 5)


# --------------------------------------------------------------------------
# invocation surface
# --------------------------------------------------------------------------


class _Args:
    def __init__(
        self,
        docs: str | None = None,
        sample: int | None = None,
        seed: int = 1729,
    ) -> None:
        self.docs = docs
        self.sample = sample
        self.seed = seed


def test_selecting_by_doc_id_drops_ids_absent_from_the_manifest() -> None:
    records = {"lov-1": {}, "lov-2": {}}

    selected = audit._select_docs(_Args(docs="lov-1,lov-404"), records)

    # A typo in the invocation must not be audited as a corpus finding.
    assert selected == ["lov-1"]


def test_sampling_is_deterministic_for_a_given_seed() -> None:
    records = {f"lov-{i}": {} for i in range(50)}

    first = audit._select_docs(_Args(sample=10), records)
    second = audit._select_docs(_Args(sample=10), records)

    assert first == second
    assert len(first) == 10


def test_sampling_more_than_the_corpus_holds_returns_the_whole_corpus() -> None:
    records = {f"lov-{i}": {} for i in range(3)}

    assert len(audit._select_docs(_Args(sample=99), records)) == 3


def test_no_mode_flag_audits_every_current_document() -> None:
    records = {"lov-2": {}, "lov-1": {}}

    assert audit._select_docs(_Args(), records) == ["lov-1", "lov-2"]


def test_corpus_path_defaults_to_the_repo_the_sync_writes_to(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOVSPOR_OUTPUT_REPO_PATH", "/srv/lovverk")

    assert audit._env_corpus_path() == Path("/srv/lovverk")


def test_corpus_path_is_none_rather_than_a_guess_when_the_environment_is_silent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("LOVSPOR_OUTPUT_REPO_PATH", raising=False)

    # Auditing the wrong clone reports drift that is really a path mistake.
    assert audit._env_corpus_path() is None


def test_archive_dir_follows_the_sync_cache_layout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOVSPOR_DATA_DIR", "/var/lovspor")

    # Mirrors sync.orchestrator: settings.data_dir / "cache" / "archives".
    assert audit._env_archive_dir() == Path("/var/lovspor/cache/archives")


def test_a_footnote_reference_is_a_word_boundary_but_a_plain_sup_is_not() -> None:
    # Renderer 5 emits "[^1]" for a footnote marker, so the marker and the word
    # it annotates are separate tokens on the Markdown side and the XML side
    # must agree. A plain <sup> carries no delimiter — "km2" is one word — so
    # the distinction is by class, not by tag.
    root = etree.fromstring(
        '<main><article class="legalP">Amtskasserere'
        '<sup class="footnotereference">1</sup> og Politimestre. '
        "Avgift per km<sup>2</sup>.</article></main>",
    )

    text = audit._all_text(root)

    assert "Amtskasserere 1" in text
    assert "Amtskasserere1" not in text
    assert "km2" in text


def _invented_words(source: str, markdown: str) -> set[str]:
    root = etree.fromstring(f"<main><p>{source}</p></main>")
    return set(audit._words(audit._md_body(markdown))) - set(audit._words(audit._all_text(root)))


@pytest.mark.parametrize(
    ("source", "joined", "apart"),
    [
        ("over 1 x 10<sup>9</sup> Bq", "over 1 x 109 Bq", "over 1 x 10^9 Bq"),
        ("form 5 x 10<sup>n</sup> og", "form 5 x 10n og", "form 5 x 10^n og"),
        ("SO<sub>4</sub><sup>2-</sup> i vann", "SO42- i vann", "SO4^{2-} i vann"),
        ("grensen er 20<sup>2</sup>", "grensen er 202", "grensen er 20[^2]"),
        ("som NaNO3<sub>3</sub> i", "som NaNO33 i", "som NaNO3_3 i"),
    ],
)
def test_a_number_joined_to_its_exponent_is_an_invented_word(
    source: str,
    joined: str,
    apart: str,
) -> None:
    # The audit compared letters and digits, so "109" for "10 to the 9" looked
    # complete to it.
    assert _invented_words(source, joined)
    assert not _invented_words(source, apart)


@pytest.mark.parametrize(
    ("source", "markdown"),
    [
        ("500 km<sup>2</sup> og", "500 km2 og"),
        ("S = v<sup>2</sup> /45", "S = v^2 /45"),
        ("R<sup>1</sup>R<sup>2</sup> N", "R^{1}R^2 N"),
        ("13<sup>th</sup> Edition", "13th Edition"),
        ("alle 12 <sup>13</sup>C-merkede", "alle 12 13C-merkede"),
        ("H<sub>2</sub>O", "H2O"),
        ("$$S = L^{2} + v^2$$", "$$S = L^{2} + v^2$$"),
    ],
)
def test_a_raise_that_changes_no_number_is_not_a_finding(source: str, markdown: str) -> None:
    assert not _invented_words(source, markdown)


def _raises(source: str, markdown: str) -> tuple[int, int]:
    """How many raises after a digit the source asks for, and how many the Markdown shows."""
    root = etree.fromstring(f"<main><p>{source}</p></main>")
    shown = audit.SHOWN_RAISE_RE.findall(audit._md_body(markdown))
    return audit._expected_raises(root, audit._all_text(root)), len(shown)


@pytest.mark.parametrize(
    ("source", "joined", "apart"),
    [
        ("risiko 10<sup>-2</sup> i året", "risiko 10-2 i året", "risiko 10^-2 i året"),
        ("10<sup>-6</sup>K<sup>-1</sup>", "10-6K-1", "10^{-6}K^-1"),
        ("(LOD/2)<sup>2</sup>", "(LOD/2)2", "(LOD/2)^2"),
        ("<i>10</i><sup>-6</sup> m", "*10*-6 m", "*10*^-6 m"),
        ("10<small><sup>-9</sup></small> s", "10-9 s", "10^-9 s"),
        ("grensen er 20<sup>2</sup>", "grensen er 202", "grensen er 20[^2]"),
        ("som NaNO3<sub>3</sub> i", "som NaNO33 i", "som NaNO3_3 i"),
        ("$$10^{2}$$ og 10<sup>-2</sup>", "$$10^{2}$$ og 10-2", "$$10^{2}$$ og 10^-2"),
        (
            '<a href="eu/x">428/2009</a><a href="y"><sup class="footnotereference">1</sup></a>',
            "[428/2009](eu/x)[1](y)",
            "[428/2009](eu/x)[[^1]](y)",
        ),
        ("10<sup class='footnotereference'>***</sup> KDE", "10*** KDE", "10[^***] KDE"),
    ],
)
def test_a_raise_lost_after_a_digit_is_counted(source: str, joined: str, apart: str) -> None:
    # "10-2" holds the same words as 10 to the -2: no comparison of words sees it.
    expected, shown = _raises(source, joined)
    assert shown < expected
    expected, shown = _raises(source, apart)
    assert shown == expected


@pytest.mark.parametrize(
    ("source", "markdown"),
    [
        ("500 km<sup>2</sup> og", "500 km2 og"),
        ("13<sup>th</sup> Edition", "13th Edition"),
        ("alle 12 <sup>13</sup>C-merkede", "alle 12 13C-merkede"),
        ("NH4<sup>+</sup> og", "NH4+ og"),
        ("(C6H9O5)<sub>2</sub>PO2H", "(C6H9O5)2PO2H"),
        ("av 2009<br/><sup>1</sup> Se", "av 2009\n1 Se"),
    ],
)
def test_a_raise_that_joins_no_number_is_not_counted(source: str, markdown: str) -> None:
    assert _raises(source, markdown) == (0, 0)


def test_a_document_that_lost_a_negative_exponent_is_flagged(tmp_path: Path) -> None:
    source = "<p>En årlig sannsynlighet på 10<sup>-2</sup> i § 5.</p>"

    lost = _reasons(tmp_path, source, "En årlig sannsynlighet på 10-2 i § 5.\n")
    kept = _reasons(tmp_path, source, "En årlig sannsynlighet på 10^-2 i § 5.\n")

    assert "raises_after_digit 0!=1" in lost
    assert not any(reason.startswith("raises_after_digit") for reason in kept)
