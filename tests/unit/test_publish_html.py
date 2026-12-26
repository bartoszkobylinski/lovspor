"""The body renderer: corpus Markdown to inert, escaped HTML (ADR-0013).

The renderer handles the renderer-v8 body grammar — headings, paragraphs,
ordered/unordered lists, pipe tables, blockquotes, emphasis, links — and
nothing else. Two contracts dominate: every character of corpus text is
escaped at this boundary (raw HTML never passes through as markup), and a
link becomes an ``<a>`` only when the resolver maps its ref target to an
emitted canonical URL — everything else renders as visible text.
"""

import html as html_stdlib

import pytest

from lovspor.publish import html as html_module
from lovspor.publish.html import _inline, _plain, _table_html, render_body_html
from lovspor.publish.inventory import PublishError


def _resolve(target: str) -> str | None:
    return {
        "lov/2024-12-20-96": "/lov/abortloven/",
        "lov/2024-12-20-96/§3": "/lov/abortloven/paragraf/3/",
    }.get(target)


def render(text: str) -> str:
    return render_body_html(text.split("\n"), _resolve)


class TestBlocks:
    def test_rendering_is_byte_deterministic(self) -> None:
        source = (
            "### § 35 a. Unntak\n\n"
            "Se [abortloven § 3](lov/2024-12-20-96/§3).\n\n"
            "| Vilkår | Verdi |\n| --- | --- |\n| **type** | <ingen> |"
        )

        assert render(source).encode("utf-8") == render(source).encode("utf-8")

    def test_empty_and_blank_only_bodies_emit_no_markup(self) -> None:
        assert render("") == ""
        assert render("\n \n\t") == ""

    def test_heading_levels_map_to_html(self) -> None:
        html = render("## Kapittel 1. Alminnelige bestemmelser")
        assert html == "<h2>Kapittel 1. Alminnelige bestemmelser</h2>"

    def test_section_heading_gets_anchor_id(self) -> None:
        assert render("### § 1. Formål") == '<h3 id="paragraf-1">§ 1. Formål</h3>'

    def test_section_anchor_uses_normalised_pid(self) -> None:
        assert render("### § 35 a. Unntak") == ('<h3 id="paragraf-35a">§ 35 a. Unntak</h3>')

    def test_paragraph_joins_continuation_lines(self) -> None:
        assert render("Første linje\nandre linje") == ("<p>Første linje\nandre linje</p>")

    def test_blank_line_separates_paragraphs(self) -> None:
        assert render("En.\n\nTo.") == "<p>En.</p>\n<p>To.</p>"

    def test_ordered_list(self) -> None:
        html = render("1. første\n2. andre")
        assert html == "<ol>\n<li>første</li>\n<li>andre</li>\n</ol>"

    def test_unordered_list(self) -> None:
        html = render("- en\n- to")
        assert html == "<ul>\n<li>en</li>\n<li>to</li>\n</ul>"

    def test_blockquote(self) -> None:
        assert render("> sitat") == "<blockquote><p>sitat</p></blockquote>"

    def test_blockquote_lazy_continuation_stays_in_the_quote(self) -> None:
        assert render("> Line\n\\- endret") == ("<blockquote><p>Line\n- endret</p></blockquote>")

    def test_quoted_blank_line_ends_lazy_continuation(self) -> None:
        assert render("> Line\n>\nUtenfor.") == (
            "<blockquote><p>Line</p></blockquote>\n<p>Utenfor.</p>"
        )

    def test_blank_line_ends_the_quote(self) -> None:
        assert render("> sitat\n\nUtenfor.") == (
            "<blockquote><p>sitat</p></blockquote>\n<p>Utenfor.</p>"
        )

    def test_structural_line_ends_the_quote(self) -> None:
        assert render("> sitat\n## Kapittel 2") == (
            "<blockquote><p>sitat</p></blockquote>\n<h2>Kapittel 2</h2>"
        )

    def test_pipe_table(self) -> None:
        html = render("| A | B |\n| --- | --- |\n| en | to |")
        assert html == (
            "<table>\n<thead><tr><th>A</th><th>B</th></tr></thead>\n"
            "<tbody>\n<tr><td>en</td><td>to</td></tr>\n</tbody>\n</table>"
        )

    def test_each_structural_block_preserves_links_and_following_blocks(self) -> None:
        target = "lov/2024-12-20-96"
        source = (
            f"## [Heading]({target})\n"
            f"1. [Ordered]({target})\n"
            f"- [Unordered]({target})\n"
            f"> [Quote]({target})\n\n"
            f"| [Column]({target}) |\n| --- |\n| [Cell]({target}) |\n\n"
            "Tail"
        )

        html = render(source)

        for label in ("Heading", "Ordered", "Unordered", "Quote", "Column", "Cell"):
            assert f'<a href="/lov/abortloven/">{label}</a>' in html
        assert html.endswith("<p>Tail</p>")

    def test_structural_tokens_end_a_preceding_paragraph(self) -> None:
        assert render("Intro\n1. ordered") == "<p>Intro</p>\n<ol>\n<li>ordered</li>\n</ol>"
        assert render("Intro\n- unordered") == "<p>Intro</p>\n<ul>\n<li>unordered</li>\n</ul>"
        assert render("Intro\n| cell |") == (
            "<p>Intro</p>\n<table>\n<thead><tr><th>cell</th></tr></thead>\n"
            "<tbody>\n\n</tbody>\n</table>"
        )
        assert render("Intro\n> quote") == "<p>Intro</p>\n<blockquote><p>quote</p></blockquote>"

    def test_list_stops_before_following_paragraph(self) -> None:
        assert render("1. item\nFollowing") == ("<ol>\n<li>item</li>\n</ol>\n<p>Following</p>")

    def test_table_keeps_all_rows_and_stops_before_following_paragraph(self) -> None:
        assert render("| H |\n| --- |\n| one |\n| two |\nFollowing") == (
            "<table>\n<thead><tr><th>H</th></tr></thead>\n<tbody>\n"
            "<tr><td>one</td></tr>\n<tr><td>two</td></tr>\n</tbody>\n</table>\n"
            "<p>Following</p>"
        )

    def test_rule_only_table_has_canonical_empty_markup(self) -> None:
        assert render("| --- |") == "<table></table>"

    def test_table_rows_are_joined_with_plain_newlines(self) -> None:
        assert _table_html([["H"], ["one"], ["two"]]) == (
            "<table>\n<thead><tr><th>H</th></tr></thead>\n<tbody>\n"
            "<tr><td>one</td></tr>\n<tr><td>two</td></tr>\n</tbody>\n</table>"
        )


class TestListItems:
    """An item holds what is indented under it, and keeps the number it has in the file."""

    def test_a_list_under_an_item_is_a_list_of_its_own(self) -> None:
        assert render("1. bilen\n   1. ny\n   2. brukt\n2. båten") == (
            "<ol>\n<li>bilen\n<ol>\n<li>ny</li>\n<li>brukt</li>\n</ol></li>\n<li>båten</li>\n</ol>"
        )

    def test_a_dash_list_goes_as_deep_as_the_file(self) -> None:
        assert render("- a. en\n  - i. to\n    - ti\n- b. tre") == (
            "<ul>\n<li>a. en\n<ul>\n<li>i. to\n<ul>\n<li>ti</li>\n</ul></li>\n</ul></li>\n"
            "<li>b. tre</li>\n</ul>"
        )

    def test_the_item_after_a_nested_block_goes_on_counting(self) -> None:
        source = "1. en\n2. to\n3. tre:\n\n   Eget avsnitt.\n\n4. fire\n5. fem"

        assert render(source) == (
            "<ol>\n<li>en</li>\n<li>to</li>\n<li>tre:\n<p>Eget avsnitt.</p></li>\n"
            "<li>fire</li>\n<li>fem</li>\n</ol>"
        )

    def test_a_list_that_does_not_begin_with_one_says_so(self) -> None:
        assert render("4. fire\n5. fem") == '<ol start="4">\n<li>fire</li>\n<li>fem</li>\n</ol>'

    @pytest.mark.parametrize("gap", ["\n", "\n\n"])
    def test_a_number_out_of_turn_begins_a_new_list(self, gap: str) -> None:
        assert render(f"1. en{gap}3. tre{gap}1. ny") == (
            '<ol>\n<li>en</li>\n</ol>\n<ol start="3">\n<li>tre</li>\n</ol>\n'
            "<ol>\n<li>ny</li>\n</ol>"
        )

    def test_blank_lines_between_items_do_not_part_them(self) -> None:
        assert render("- en\n\n- to\n\nEtter.") == (
            "<ul>\n<li>en</li>\n<li>to</li>\n</ul>\n<p>Etter.</p>"
        )

    def test_a_line_break_in_an_item_stays_in_the_item(self) -> None:
        assert render("- første linje\n  andre linje\n- neste") == (
            "<ul>\n<li>første linje\nandre linje</li>\n<li>neste</li>\n</ul>"
        )

    def test_a_table_under_an_item_is_a_table(self) -> None:
        assert render(
            "1. Avgift:\n\n   | Vekt | Kroner |\n   | --- | --- |\n   | 15 | 2.000 |"
        ) == (
            "<ol>\n<li>Avgift:\n<table>\n<thead><tr><th>Vekt</th><th>Kroner</th></tr></thead>\n"
            "<tbody>\n<tr><td>15</td><td>2.000</td></tr>\n</tbody>\n</table></li>\n</ol>"
        )

    def test_an_item_may_open_with_another_list_or_a_table(self) -> None:
        assert render("7. 1. den som handler\n   2. den som yter") == (
            '<ol start="7">\n<li><ol>\n<li>den som handler</li>\n<li>den som yter</li>\n'
            "</ol></li>\n</ol>"
        )
        assert "<li><table>" in render("- | A |\n  | --- |\n  | en |")

    def test_an_empty_item_takes_nothing_from_its_neighbour(self) -> None:
        assert render("-\n- to") == "<ul>\n<li></li>\n<li>to</li>\n</ul>"

    def test_a_nested_list_in_a_quotation_keeps_its_depth(self) -> None:
        assert render("> 1. en\n>    1. to") == (
            "<blockquote><ol>\n<li>en\n<ol>\n<li>to</li>\n</ol></li>\n</ol></blockquote>"
        )

    def test_emphasis_that_begins_with_a_blank_is_no_item(self) -> None:
        assert render("* Til § 4*") == "<p><em> Til § 4</em></p>"


class TestTables:
    def test_a_break_in_a_cell_is_a_break(self) -> None:
        html = render("| Pensjonsgrunnlag<br>kroner | B |\n| --- | --- |\n| *1<br>2* | <b> |")

        assert "<th>Pensjonsgrunnlag<br>kroner</th>" in html
        assert "<td><em>1<br>2</em></td><td>&lt;b&gt;</td>" in html

    def test_a_break_is_only_one_in_a_cell(self) -> None:
        assert render("Tekst<br>mer") == "<p>Tekst&lt;br&gt;mer</p>"

    def test_a_row_of_dashes_is_a_row(self) -> None:
        html = render("| A | B |\n| --- | --- |\n| - | - |\n| --- | --- |")

        assert "<tr><td>-</td><td>-</td></tr>\n<tr><td>---</td><td>---</td></tr>" in html

    def test_a_table_without_a_heading_gets_none(self) -> None:
        assert render("|  |  |\n| --- | --- |\n| en | to |") == (
            "<table>\n<tbody>\n<tr><td>en</td><td>to</td></tr>\n</tbody>\n</table>"
        )

    def test_an_empty_row_is_a_row(self) -> None:
        html = render("| A | B |\n| --- | --- |\n|  |  |\n| en | to |")

        assert "<tr><td></td><td></td></tr>\n<tr><td>en</td><td>to</td></tr>" in html


class TestAnchorSuppression:
    def test_duplicate_pids_render_without_any_anchor(self) -> None:
        lines = [
            "### § 1. En",
            "",
            "A.",
            "",
            "### § 1. To",
            "",
            "B.",
            "",
            "### § 2. Tre",
        ]
        html = render_body_html(lines, lambda _t: None, frozenset({"1"}))
        assert 'id="paragraf-1"' not in html
        assert html.count('id="paragraf-2"') == 1
        assert "§ 1. En" in html
        assert "§ 1. To" in html

    def test_suppression_survives_blockquote_recursion(self) -> None:
        lines = ["### § 1. Ute", "", "> ### § 1. Inne"]
        html = render_body_html(lines, lambda _t: None, frozenset({"1"}))
        assert 'id="paragraf-1"' not in html

    def test_default_is_unsuppressed(self) -> None:
        html = render_body_html(["### § 1. En"], lambda _t: None)
        assert 'id="paragraf-1"' in html


class TestInline:
    def test_resolvable_link_becomes_internal_anchor(self) -> None:
        html = render("Se [abortloven § 3](lov/2024-12-20-96/§3).")
        assert html == ('<p>Se <a href="/lov/abortloven/paragraf/3/">abortloven § 3</a>.</p>')

    def test_resolver_receives_unescaped_target(self) -> None:
        targets: list[str] = []

        def resolve(target: str) -> str:
            targets.append(target)
            return "/lov/abortloven/"

        html = render_body_html(["[A & B](lov/2024-12-20-96?x=1&y=2)"], resolve)

        assert targets == ["lov/2024-12-20-96?x=1&y=2"]
        assert html == '<p><a href="/lov/abortloven/">A &amp; B</a></p>'

    def test_unresolvable_link_renders_as_text(self) -> None:
        assert render("Jf. [direktivet](eu/32006L0123).") == ("<p>Jf. direktivet.</p>")

    def test_external_http_link_renders_as_text(self) -> None:
        assert render("Se [siden](https://example.com/x).") == "<p>Se siden.</p>"

    def test_triple_star_nests_well(self) -> None:
        assert render("***viktig***") == ("<p><strong><em>viktig</em></strong></p>")

    def test_emphasis_inside_strong_nests_well(self) -> None:
        assert render("**a *b* c**") == ("<p><strong>a <em>b</em> c</strong></p>")

    def test_emphasis_goes_on_across_a_link(self) -> None:
        assert render("*Til [abortloven § 3](lov/2024-12-20-96/§3) og [x](mangler).*") == (
            '<p><em>Til <a href="/lov/abortloven/paragraf/3/">abortloven § 3</a> og x.</em></p>'
        )

    def test_emphasis_goes_on_across_a_line_break(self) -> None:
        assert render("**Første\nandre** *tredje\nfjerde*") == (
            "<p><strong>Første\nandre</strong> <em>tredje\nfjerde</em></p>"
        )

    def test_emphasis_may_stop_inside_a_word(self) -> None:
        assert render("lakto-*N-*tetraose, *1.*Beskrivelse") == (
            "<p>lakto-<em>N-</em>tetraose, <em>1.</em>Beskrivelse</p>"
        )

    def test_a_link_text_may_hold_brackets(self) -> None:
        assert render("Se [[abortloven] § 3](lov/2024-12-20-96/§3).") == (
            '<p>Se <a href="/lov/abortloven/paragraf/3/">[abortloven] § 3</a>.</p>'
        )

    def test_a_link_in_a_link_is_one_link(self) -> None:
        assert render("[[Kapittel 5](lov/2024-12-20-96/kap5)](lov/2024-12-20-96) om") == (
            '<p><a href="/lov/abortloven/">Kapittel 5</a> om</p>'
        )

    def test_strong_and_emphasis(self) -> None:
        assert render("**sterk** og *svak*") == ("<p><strong>sterk</strong> og <em>svak</em></p>")

    def test_escaped_literals_survive_around_resolved_and_plain_links(self) -> None:
        assert _inline(r"\" [\"linked](lov/2024-12-20-96) \"", _resolve) == (
            '&quot; <a href="/lov/abortloven/">&quot;linked</a> &quot;'
        )
        assert _inline(r"[\"plain](missing)", _resolve) == "&quot;plain"

    def test_plain_text_and_escaped_literals_escape_attribute_quotes(self) -> None:
        assert _plain('a"b', []) == "a&quot;b"
        assert _plain("\x000\x00", ['"']) == "&quot;"


class TestRendererEscapes:
    @pytest.mark.parametrize(
        ("line", "expected"),
        [
            (r"\# ordlyd", "<p># ordlyd</p>"),
            (r"\- ordlyd", "<p>- ordlyd</p>"),
            (r"\> ordlyd", "<p>&gt; ordlyd</p>"),
            (r"\| ordlyd", "<p>| ordlyd</p>"),
            (r"1\. ordlyd", "<p>1. ordlyd</p>"),
        ],
    )
    def test_escaped_leading_tokens_stay_literal_paragraphs(
        self,
        line: str,
        expected: str,
    ) -> None:
        assert render(line) == expected

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            (r"Vanlig \*tekst\*.", "<p>Vanlig *tekst*.</p>"),
            (
                r"Kall \`verdien\` og \\stien.",
                "<p>Kall `verdien` og \\stien.</p>",
            ),
            (r"stoff]\(2,2,3)", "<p>stoff](2,2,3)</p>"),
            (r"\[ikke lenke](lov/2024-12-20-96)", "<p>[ikke lenke](lov/2024-12-20-96)</p>"),
        ],
    )
    def test_escapes_removed_without_creating_markup(
        self,
        text: str,
        expected: str,
    ) -> None:
        assert render(text) == expected

    def test_escaped_pipe_in_a_table_cell_is_content(self) -> None:
        html = render("| a \\| b | c |\n| --- | --- |\n| x | y |")
        assert "<th>a | b</th>" in html
        assert "<th>c</th>" in html
        assert "<td>x</td><td>y</td>" in html

    def test_escaped_char_is_still_html_escaped(self) -> None:
        assert render(r"\>") == "<p>&gt;</p>"


def test_a_stalled_block_renderer_raises_instead_of_hanging(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The progress guard: a block renderer returning a non-advancing
    index is a hang in production, so it must raise. Pins the guard that
    turns would-be infinite-loop defects into loud failures."""

    monkeypatch.setattr(
        html_module,
        "_render_block",
        lambda lines, index, resolve, suppressed: ("<p>x</p>", index),
    )
    with pytest.raises(PublishError, match="stalled"):
        render_body_html(["tekst"], lambda _t: None)


def test_assumption_html_escape_quotes_by_default() -> None:
    """Pins the stdlib default the equivalents register argues from:
    ``html.escape`` quotes attribute characters unless told otherwise, so
    dropping an explicit ``quote=True`` selects identical behaviour. If a
    Python release ever changes the default, this goes red instead of the
    register silently waiving a real quoting regression."""
    assert html_stdlib.escape("\"'<>&") == html_stdlib.escape(
        "\"'<>&",
        quote=True,
    )
    assert html_stdlib.escape('"') == "&quot;"


class TestSafety:
    def test_raw_html_is_escaped_not_executed(self) -> None:
        html = render('<script>alert("x")</script>')
        assert "<script>" not in html
        assert "&lt;script&gt;" in html

    def test_event_handler_text_stays_text(self) -> None:
        html = render("En <img src=x onerror=alert(1)> to")
        assert "<img" not in html
        assert "&lt;img src=x onerror=alert(1)&gt;" in html

    @pytest.mark.parametrize(
        ("source", "escaped_text"),
        [
            ("## <img src=x onerror=alert(1)>", "&lt;img src=x onerror=alert(1)&gt;"),
            ("- <script>alert(1)</script>", "&lt;script&gt;alert(1)&lt;/script&gt;"),
            ("> <svg onload=alert(1)>", "&lt;svg onload=alert(1)&gt;"),
        ],
    )
    def test_raw_html_is_escaped_in_every_structural_block(
        self,
        source: str,
        escaped_text: str,
    ) -> None:
        html = render(source)

        assert escaped_text in html
        assert "<img" not in html
        assert "<script" not in html
        assert "<svg" not in html

    def test_unsafe_scheme_link_renders_as_text_even_if_resolver_lies(self) -> None:
        html = render_body_html(
            ["[klikk](lov/2024-12-20-96)"],
            lambda _t: "javascript:alert(1)",
        )
        assert "<a" not in html
        assert "klikk" in html

    @pytest.mark.parametrize(
        "resolved",
        [
            "/lov/nl-2/",
            "/forskrift/forskrift-om-sassen-bünsow-land-nasjonalpark/",
            "/forskrift/forskrift-2026/paragraf/20-7ca/",
        ],
    )
    def test_each_canonical_href_shape_is_admitted(self, resolved: str) -> None:
        html = render_body_html(
            ["[klikk](lov/2024-12-20-96)"],
            lambda _target: resolved,
        )

        assert html == f'<p><a href="{resolved}">klikk</a></p>'

    @pytest.mark.parametrize("resolved", ["", "lov/abortloven/", "./lov/abortloven/"])
    def test_non_root_relative_href_renders_as_text(self, resolved: str) -> None:
        html = render_body_html(
            ["[klikk](lov/2024-12-20-96)"],
            lambda _target: resolved,
        )

        assert html == "<p>klikk</p>"

    def test_protocol_relative_href_renders_as_text_even_if_resolver_lies(
        self,
    ) -> None:
        html = render_body_html(
            ["[klikk](lov/2024-12-20-96)"],
            lambda _t: "//evil.example/x",
        )
        assert "<a" not in html
        assert "klikk" in html

    def test_backslash_relative_href_refused(self) -> None:
        html = render_body_html(
            ["[klikk](lov/2024-12-20-96)"],
            lambda _t: "/\\evil.example/x",
        )
        assert "<a" not in html

    @pytest.mark.parametrize(
        "path",
        [
            "/lov/../admin/",
            "/lov/./abortloven/",
            "/../x/",
            "/lov/abortloven/..",
            "/lov/..\\admin/",
            "/lov/.\\abortloven/",
            "/lov/abortloven",
            "/docs/",
            "/lov/abortloven/?q=1",
            "/lov/abortloven/paragraf/3",
            "/lov/-abortloven/",
            "/lov/abortloven-/",
            "/lov/abort--loven/",
            "/lov/abortloven/paragraf/-3/",
            "/lov/%2e%2e/admin/",
            "/lov/abortloven%2f..%2fadmin/",
        ],
    )
    def test_noncanonical_href_is_refused(self, path: str) -> None:
        html = render_body_html(
            ["[klikk](lov/2024-12-20-96)"],
            lambda _t, p=path: p,
        )
        assert "<a" not in html
        assert "klikk" in html

    def test_link_text_is_escaped(self) -> None:
        html = render("[<b>fet</b>](lov/2024-12-20-96)")
        assert "<b>" not in html
        assert "&lt;b&gt;fet&lt;/b&gt;" in html

    def test_attribute_breaking_href_is_refused_outright(self) -> None:
        # Under the canonical-href whitelist a quote-carrying path is not
        # merely escaped — it is not a link at all, which is strictly
        # stronger than the attribute-escaping this test originally pinned.
        html = render_body_html(
            ["[klikk](lov/2024-12-20-96)"],
            lambda _target: '/lov/x/" onmouseover="alert(1)',
        )

        assert "<a" not in html
        assert html == "<p>klikk</p>"

    def test_escaping_applies_inside_table_cells(self) -> None:
        html = render("| A |\n| --- |\n| <i>x</i> |")
        assert "<i>" not in html
        assert "&lt;i&gt;x&lt;/i&gt;" in html
