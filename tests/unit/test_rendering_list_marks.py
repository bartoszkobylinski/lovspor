"""The mark the law gives a list item: ``bokstav c`` has to be findable as ``c.``.

Markdown can only count 1., 2., 3. Every list was counted that way, so letter c of a
provision was published as 3., and a list that goes 1., 2., 4. as 1., 2., 3.
"""

import pytest
from lxml import etree
from markdown_it import MarkdownIt

from lovspor.rendering.list_marks import behind_mark, item_marks
from lovspor.rendering.markdown_renderer import render_markdown


def _item(mark: str | None, text: str) -> str:
    name = "" if mark is None else f' data-name="{mark}"'
    return f'<li{name}><article class="listArticle">{text}</article></li>'


def _list(*items: str, tag: str = "ol") -> str:
    return f'<{tag} class="defaultList">{"".join(items)}</{tag}>'


def _render(body: str) -> str:
    return render_markdown(f"<html><body><main>{body}</main></body></html>".encode())


def _p(text: str) -> str:
    return f'<article class="legalP">{text}</article>'


@pytest.mark.parametrize(
    ("marks", "shown"),
    [
        (("a.", "b."), ("- a. X\n- b. Y\n")),
        (("i.", "ii."), ("- i. X\n- ii. Y\n")),
        (("A:", "B:"), ("- A: X\n- B: Y\n")),
        (("(1)", "(2)"), ("- (1) X\n- (2) Y\n")),
        (("1", "2"), ("- 1 X\n- 2 Y\n")),
        ((".1", ".2"), ("- .1 X\n- .2 Y\n")),
        (("3.1", "3.2"), ("- 3.1 X\n- 3.2 Y\n")),
        (("«e.", "f."), ("- «e. X\n- f. Y\n")),
        # A number with a dot or a bracket would open a list of its own.
        (("2.", "3."), ("- 2\\. X\n- 3\\. Y\n")),
        (("1.", "3."), ("- 1\\. X\n- 3\\. Y\n")),
        (("2.", "1."), ("- 2\\. X\n- 1\\. Y\n")),
        ((" a.", "b. "), ("- a. X\n- b. Y\n")),
        (("1)", "2)"), ("- 1\\) X\n- 2\\) Y\n")),
        (("*", "**"), ("- \\* X\n- \\*\\* Y\n")),
    ],
)
@pytest.mark.parametrize("tag", ["ol", "ul"])
def test_an_item_begins_with_the_mark_of_the_law(
    marks: tuple[str, str], shown: str, tag: str
) -> None:
    first, second = marks

    assert _render(_list(_item(first, _p("X")), _item(second, _p("Y")), tag=tag)) == shown


@pytest.mark.parametrize("tag", ["ol", "ul"])
def test_a_list_numbered_from_one_is_a_numbered_list(tag: str) -> None:
    items = [_item(f"{number}.", _p(f"Punkt {number}")) for number in (1, 2, 3)]

    assert _render(_list(*items, tag=tag)) == "1. Punkt 1\n2. Punkt 2\n3. Punkt 3\n"


def test_an_inserted_letter_keeps_its_name_and_its_place() -> None:
    items = [_item(mark, _p("Tekst")) for mark in ("a.", "b.", "ba.", "c.")]

    assert _render(_list(*items)) == "- a. Tekst\n- b. Tekst\n- ba. Tekst\n- c. Tekst\n"


@pytest.mark.parametrize("mark", ["-", "\N{EN DASH}", "\N{BULLET}", None])
def test_a_dash_or_a_dot_is_the_bullet_itself(mark: str | None) -> None:
    items = [_item(mark, _p("X")), _item(mark, _p("Y"))]

    assert _render(_list(*items, tag="ul")) == "- X\n- Y\n"


def test_a_list_without_marks_is_counted_as_a_browser_counts_it() -> None:
    assert _render(_list(_item(None, _p("X")), _item(None, _p("Y")))) == "1. X\n2. Y\n"


def test_a_list_under_a_letter_belongs_to_its_item() -> None:
    inner = _list(_item("i.", _p("en")), _item("ii.", _p("to")))
    body = _list(_item("a.", _p("Innledning:") + _p(inner)), _item("b.", _p("Slutt.")))

    assert _render(body) == ("- a. Innledning:\n\n  - i. en\n  - ii. to\n- b. Slutt.\n")


TABLE = "<table><tr><td>E 432</td><td>5</td></tr></table>"


@pytest.mark.parametrize(
    ("content", "shown"),
    [
        (_p(_list(_item("i.", _p("en")))), "- a.\n\n  - i. en\n"),
        (_p(_list(_item("1.", _p("en")))), "- a.\n\n  1. en\n"),
        # A list whose first item has no words.
        (_p(_list(_item("-", ""), _item("-", _p("to")))), "- a.\n\n  -\n  - to\n"),
        (_p(_list(_item("1.", ""), _item("2.", _p("to")))), "- a.\n\n  1.\n  2. to\n"),
        (_p(TABLE), "- a.\n\n  |  |  |\n  | --- | --- |\n  | E 432 | 5 |\n"),
        ('<article class="changesToParent">Endret.</article>', "- a.\n\n  > Endret.\n"),
        ("<h5>Overskrift</h5>" + _p("Tekst."), "- a.\n\n  ### Overskrift\n\n  Tekst.\n"),
        ("", "- a.\n"),
        # Text that only looks like the start of a block goes on behind the mark.
        (_p("- 5 °C"), "- a. \\- 5 °C\n"),
        (_p("&gt; 5 år"), "- a. \\> 5 år\n"),
        (_p("1. januar"), "- a. 1\\. januar\n"),
    ],
)
def test_a_block_that_opens_an_item_keeps_a_line_of_its_own(content: str, shown: str) -> None:
    assert (
        _render(_list(_item("a.", content), _item("b.", _p("Slutt.")))) == f"{shown}- b. Slutt.\n"
    )


def _li(mark: str | None) -> etree._Element:
    return etree.fromstring("<li/>" if mark is None else f'<li data-name="{mark}"/>')


def test_item_marks_counts_a_single_item_from_one() -> None:
    assert item_marks([_li("1.")], ordered=True) == [("1.", "")]


def test_item_marks_bullets_a_single_item_with_another_mark() -> None:
    assert item_marks([_li("a.")], ordered=True) == [("-", "a.")]


def test_item_marks_defaults_an_unordered_item_without_a_mark_to_a_bullet() -> None:
    assert item_marks([_li(None)], ordered=False) == [("-", "")]


def test_item_marks_defaults_an_ordered_item_without_a_mark_to_its_count() -> None:
    assert item_marks([_li(None), _li(None)], ordered=True) == [("1.", ""), ("2.", "")]


def test_item_marks_bullets_every_item_once_the_count_breaks() -> None:
    """The exact shape this module exists to fix: 1., 2., 4. was published as 1., 2., 3."""
    marks = item_marks([_li("1."), _li("2."), _li("4.")], ordered=True)

    assert marks == [("-", "1."), ("-", "2."), ("-", "4.")]


def test_behind_mark_returns_the_body_unchanged_without_a_mark() -> None:
    assert behind_mark("", "X") == "X"


def test_behind_mark_joins_a_mark_and_an_inline_body_with_a_space() -> None:
    assert behind_mark("a.", "X") == "a. X"


@pytest.mark.parametrize("body", ["- X", "1. X", "# X", "> X", "| X"])
def test_behind_mark_separates_a_mark_from_a_block_body_with_a_blank_line(body: str) -> None:
    assert behind_mark("a.", body) == f"a.\n\n{body}"


def test_behind_mark_escapes_a_mark_that_needs_it() -> None:
    assert behind_mark("*", "X") == "\\* X"


def test_a_reader_of_markdown_sees_the_marks_of_the_law() -> None:
    """The nested list, the numbers with a gap and the note mark, in a standard reader."""
    inner = _list(_item("1.", _p("en")), _item("3.", _p("tre")))
    body = _list(_item("a.", _p("Følgende:") + _p(inner)), _item("c.", _p("Slutt.")))

    tokens = MarkdownIt().parse(_render(body))

    assert [token.content for token in tokens if token.type == "inline"] == [
        "a. Følgende:",
        "1\\. en",
        "3\\. tre",
        "c. Slutt.",
    ]
    assert [token.tag for token in tokens if token.type.endswith("list_open")] == ["ul", "ul"]
    levels = [token.level for token in tokens if token.type == "list_item_open"]
    assert levels == [1, 3, 3, 1]
