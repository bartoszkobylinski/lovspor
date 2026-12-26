"""``publish-check`` reads a page and its Markdown and finds the first thing they do not share.

The two readers here share no code with the one that writes the pages. The site showed 1,368 of
6,129 acts otherwise than their text (nested items run together, lists counted anew, a paragraph
outside its item, values as a heading), and every gate was green: the pages agreed with one
another, and nothing compared them with the text.
"""

from pathlib import Path

import pytest

from lovspor.publish.html import render_body_html
from lovspor.publish.shown import difference, said, shown
from lovspor.rendering.markdown_renderer import render_markdown


def _page(body: str) -> str:
    """A page as the site writes it: navigation and provenance stand in ``<main>`` too."""
    return (
        "<!doctype html>\n<html><head><title>Tittel</title><style>p { }</style></head><body>"
        "<header>Meny</header><main>\n<h1>Loven</h1>\n"
        '<nav class="toc"><ul><li><a href="/lov/x/paragraf/1/">§ 1</a></li></ul></nav>\n'
        f'{body}\n<section class="provenance"><p>Kilde</p></section>\n</main>Under'
        "<footer>Bunn</footer></body></html>"
    )


def _signs(words: list[str]) -> str:
    """The signs in one line; a sign of structure stands in brackets."""
    return " ".join(f"[{word[1:]}]" if word.startswith("\0") else word for word in words)


BOTH = {
    "words": ("Se [§ 3](lov/x/§3) om *fisk*.", '<p>Se <a href="/">§ 3</a> om <em>fisk</em>.</p>'),
    "escapes": (r"1\. mai \* \[a\]\(b)", "<p>1. mai * [a](b)</p>"),
    "an escaped bracket": (r"\[a] og [b](lov/x)", "<p>[a] og b</p>"),
    "one word": ("lakto-*N-*tetraose", "<p>lakto-<em>N-</em>tetraose</p>"),
    "line break in a link": ("[loven\n§ 3](lov/x)", "<p>loven\n§ 3</p>"),
    "brackets in a link": (
        "[direktiv [85/572]](eu/x)(EØF)",
        "<p>direktiv [85/572](EØF)</p>",
    ),
    "link in a link": ("[[§ 3](lov/x/)](lov/x/)", "<p>§ 3</p>"),
    "no link": ("[en\n\n- to](b)", "<p>[en</p><ul><li>to](b)</li></ul>"),
    "headings": (
        "## Kap. 1\n\n### § 1. A\nen\n\n###### B",
        "<h2>Kap. 1</h2>\n<h3>§ 1. A</h3><p>en</p><h6>B</h6>",
    ),
    "paragraphs": ("en\nto\n\ntre", "<p>en\nto</p><p>tre</p>"),
    "counted": ("1. en\n2. to", "<ol><li>en</li><li>to</li></ol>"),
    "counted from": ("4. en\n5. to", '<ol start="4"><li>en</li><li>to</li></ol>'),
    "dashes": ("- a. en\n- b. to", "<ul><li>a. en</li><li>b. to</li></ul>"),
    "nested": (
        "1. en\n   - a. to\n\n     Mer.\n2. tre",
        "<ol><li>en<ul><li>a. to<p>Mer.</p></li></ul></li><li>tre</li></ol>",
    ),
    "nested after a blank line": ("1. en\n\n   - to", "<ol><li>en<ul><li>to</li></ul></li></ol>"),
    "same line": (
        "2. 1. en\n   2. to",
        '<ol start="2"><li><ol><li>en</li><li>to</li></ol></li></ol>',
    ),
    "nothing in it": ("-\n- to", "<ul><li></li><li>to</li></ul>"),
    "nothing in it and a paragraph behind": ("-\n\nto", "<ul><li></li></ul><p>to</p>"),
    "words too far left for the item": ("-\n to", "<ul><li></li></ul><p>to</p>"),
    "words on the next line": ("-\n  en\n\n  to", "<ul><li>en<p>to</p></li></ul>"),
    "a paragraph in an item and one behind": (
        "1. en\n\n   to\n\ntre",
        "<ol><li>en<p>to</p></li></ol><p>tre</p>",
    ),
    "table": (
        "| A | B |\n| --- | --- |\n| en<br>to | \\| |\n| - |  |",
        "<table><thead><tr><th>A</th><th>B</th></tr></thead>"
        "<tbody><tr><td>en<br>to</td><td>|</td></tr><tr><td>-</td><td></td></tr></tbody></table>",
    ),
    "a link over two lines of a cell": (
        "| A |\n| --- |\n| [en<br>to](b)<br>tre |",
        "<table><thead><tr><th>A</th></tr></thead>"
        "<tbody><tr><td>en<br>to<br>tre</td></tr></tbody></table>",
    ),
    "table without a heading": (
        "|  |  |\n| --- | --- |\n| en | to |",
        "<table><tbody><tr><td>en</td><td>to</td></tr></tbody></table>",
    ),
    "a row of dashes and one without words": (
        "| A |\n| --- |\n| --- |\n|  |",
        "<table><thead><tr><th>A</th></tr></thead>"
        "<tbody><tr><td>---</td></tr><tr><td></td></tr></tbody></table>",
    ),
    "two tables": (
        "| A |\n| --- |\n| en |\n\n| B |\n| --- |\n| to |",
        "<table><thead><tr><th>A</th></tr></thead><tbody><tr><td>en</td></tr></tbody></table>"
        "<table><thead><tr><th>B</th></tr></thead><tbody><tr><td>to</td></tr></tbody></table>",
    ),
    "table in an item": (
        "- a. en\n\n  | A |\n  | --- |\n  | to |",
        "<ul><li>a. en<table><thead><tr><th>A</th></tr></thead><tbody><tr><td>to</td></tr>"
        "</tbody></table></li></ul>",
    ),
    "items that begin with a table": (
        "1. | A |\n   | --- |\n   | 10 |\n2. | B |\n   | --- |\n   | 20 |",
        "<ol><li><table><thead><tr><th>A</th></tr></thead><tbody><tr><td>10</td></tr></tbody>"
        "</table></li><li><table><thead><tr><th>B</th></tr></thead><tbody><tr><td>20</td></tr>"
        "</tbody></table></li></ol>",
    ),
    "an item that begins with a table and goes on": (
        "1. | A |\n   | --- |\n\n   en",
        "<ol><li><table><thead><tr><th>A</th></tr></thead></table><p>en</p></li></ol>",
    ),
    "a table after the table of an item": (
        "1. | A |\n   | --- |\n| B |\n| --- |",
        "<ol><li><table><thead><tr><th>A</th></tr></thead></table></li></ol>"
        "<table><thead><tr><th>B</th></tr></thead></table>",
    ),
    "the table of an item after a table": (
        "| A |\n| --- |\n1. | B |\n   | --- |",
        "<table><thead><tr><th>A</th></tr></thead></table>"
        "<ol><li><table><thead><tr><th>B</th></tr></thead></table></li></ol>",
    ),
    "a table right below an item": (
        "1. en\n| A |\n| --- |",
        "<ol><li>en</li></ol><table><thead><tr><th>A</th></tr></thead></table>",
    ),
    "a table without its rule": (
        "| A |\n| en |",
        "<table><thead><tr><th>A</th></tr></thead><tbody><tr><td>en</td></tr></tbody></table>",
    ),
    "quotation": (
        "> 1. en\n>    - to",
        "<blockquote><ol><li>en<ul><li>to</li></ul></li></ol></blockquote>",
    ),
    "quotation that goes on without its mark": (
        "> Endret ved lov\n1 mai.\n\nMer.",
        "<blockquote><p>Endret ved lov\n1 mai.</p></blockquote><p>Mer.</p>",
    ),
    "quotation of two paragraphs": (
        "> en\n>\n> to\n\ntre",
        "<blockquote><p>en</p><p>to</p></blockquote><p>tre</p>",
    ),
    "an item that begins with a quotation": (
        "1. > Endret.",
        "<ol><li><blockquote><p>Endret.</p></blockquote></li></ol>",
    ),
    "quotation in an item": (
        "1. en\n\n   > Endret.\n2. to",
        "<ol><li>en<blockquote><p>Endret.</p></blockquote></li><li>to</li></ol>",
    ),
}


@pytest.mark.parametrize(("markdown", "body"), BOTH.values(), ids=BOTH)
def test_a_page_and_its_markdown_are_read_alike(markdown: str, body: str) -> None:
    assert shown(_page(body)) == said(f"# Loven\n\n{markdown}")


@pytest.mark.parametrize(("markdown", "body"), BOTH.values(), ids=BOTH)
def test_the_reader_of_the_site_writes_such_a_page(markdown: str, body: str) -> None:
    written = render_body_html(markdown.split("\n"), lambda _target: "/lov/x/")

    assert difference(f"# Loven\n\n{markdown}", _page(written)) is None
    assert shown(_page(written)) == shown(_page(body))


def test_the_signs_of_a_text() -> None:
    markdown = "### § 1. A\n\n1. en\n   - to\n\n| A |\n| --- |\n| <br>tre |"

    assert _signs(said(markdown)) == (
        "[h3] § 1. A [li:0:1.] en [li:1:-] to [table:0] [tr] [th] A [tr] [td] [br] tre"
    )


def test_the_place_of_a_text() -> None:
    markdown = "> 1. en\n>\n>    to\n\n- tre\n\n  > fire"

    assert _signs(said(markdown)) == (
        "[blockquote:0] [li:>0:1.] en [p:>1] to [li:0:-] tre [blockquote:1] [p:>1] fire"
    )


@pytest.mark.parametrize(
    ("markdown", "body", "reason"),
    [
        ("Ti dager.", "<p>To dager.</p>", "shows 'To dager.' where the text says 'Ti dager.'"),
        ("En to.", "<p>En</p>", "shows '' where the text says 'to.'"),
        ("En.", "<p>En. To.</p>", "shows 'To.' where the text says ''"),
        # What the site did: nested items as words, lists counted anew, a paragraph and a table
        # outside their item, and values as a heading.
        (
            "1. en\n   - to",
            "<ol><li>en</li></ol><p>- to</p>",
            "shows '[p:0] - to' where the text says '[li:1:-] to'",
        ),
        (
            "1. en\n3. tre",
            "<ol><li>en</li><li>tre</li></ol>",
            "shows '[li:0:2.] tre' where the text says '[li:0:3.] tre'",
        ),
        (
            "- en\n  - to",
            "<ul><li>en</li><li>to</li></ul>",
            "shows '[li:0:-] to' where the text says '[li:1:-] to'",
        ),
        (
            "1. en\n2. to\n\n   Mer.",
            "<ol><li>en</li><li>to</li></ol><p>Mer.</p>",
            "shows '[p:0] Mer.' where the text says '[p:1] Mer.'",
        ),
        (
            "1. en\n\n   | A |\n   | --- |",
            "<ol><li>en</li></ol><table><thead><tr><th>A</th></tr></thead></table>",
            "shows '[table:0] [tr] [th] A' where the text says '[table:1] [tr] [th] A'",
        ),
        (
            "|  |\n| --- |\n| en |",
            "<table><thead><tr><th>en</th></tr></thead></table>",
            "shows '[th] en' where the text says '[td] en'",
        ),
        (
            "> Endret.",
            "<p>Endret.</p>",
            "shows '[p:0] Endret.' where the text says '[blockquote:0] [p:>0] Endret.'",
        ),
        (
            "> en\n\nto",
            "<blockquote><p>en</p><p>to</p></blockquote>",
            "shows '[p:>0] to' where the text says '[p:0] to'",
        ),
        (
            "en\n\nto",
            "<p>en to</p>",
            "shows 'to' where the text says '[p:0] to'",
        ),
        (
            "| A |\n| --- |\n| - |",
            "<table><thead><tr><th>A</th></tr></thead></table>",
            "shows '' where the text says '[tr] [td] -'",
        ),
        (
            "| A |\n| --- |\n| en<br>to |",
            "<table><thead><tr><th>A</th></tr></thead>"
            "<tbody><tr><td>en to</td></tr></tbody></table>",
            "shows 'to' where the text says '[br] to'",
        ),
        ("*A* b", "<p>*A* b</p>", "shows '*A* b' where the text says 'A b'"),
        ("[a](b)", "<p>[a](b)</p>", "shows '[a](b)' where the text says 'a'"),
        ("## A", "<h3>A</h3>", "shows '[h3] A' where the text says '[h2] A'"),
    ],
)
def test_the_first_difference_is_named(markdown: str, body: str, reason: str) -> None:
    assert difference(f"# Loven\n\n{markdown}", _page(body)) == reason


def test_only_the_beginning_of_a_long_difference_is_named() -> None:
    text = " ".join(f"ord{n}" for n in range(500))

    said_instead = difference(f"# Loven\n\n{text}", _page(f"<p>{text.replace('ord3 ', 'x ')}</p>"))

    assert said_instead == (
        "shows 'x ord4 ord5 ord6 ord7 ord8' where the text says 'ord3 ord4 ord5 ord6 ord7 ord8'"
    )


def test_a_difference_at_the_end_of_a_long_text_is_found() -> None:
    text = " ".join(f"ord{n}" for n in range(500))

    said_instead = difference(f"# Loven\n\n{text}", _page(f"<p>{text.replace('ord499', 'x')}</p>"))

    assert said_instead == "shows 'x' where the text says 'ord499'"


@pytest.mark.parametrize(
    ("markdown", "signs"),
    [
        ("1. en\n     - to\n        - tre", "[li:0:1.] en [li:1:-] to [li:2:-] tre"),
        (" - en\n   to", "[li:0:-] en to"),
        ("> en\n > to", "[blockquote:0] [p:>0] en to"),
    ],
)
def test_wider_margins_than_the_renderer_leaves_are_read_as_markdown(
    markdown: str, signs: str
) -> None:
    """The site's reader takes only the renderer's own; the check must not share that."""
    assert _signs(said(markdown)) == signs


def test_an_item_outside_a_list_is_read_as_a_browser_shows_it() -> None:
    assert difference("- en", "<html><body><main><li>en</li></main></body></html>") is None


@pytest.mark.parametrize("page", ["", " \n", "<!-- -->", "<html></html>", "<main></main>"])
def test_a_page_without_a_text_shows_nothing(page: str) -> None:
    assert difference("# Loven", page) == "shows '' where the text says '[h1] Loven'"


@pytest.mark.parametrize("name", ["law", "forskrift-2s", "forskrift-4s-list"])
def test_a_rendered_act_is_shown_as_it_is_written(name: str) -> None:
    xml = (Path(__file__).parent.parent / f"fixtures/synthetic-flat-{name}.xml").read_bytes()
    markdown = render_markdown(xml)

    page = render_body_html(markdown.split("\n"), lambda _target: None)

    assert difference(markdown, f"<html><body><main>{page}</main></body></html>") is None
