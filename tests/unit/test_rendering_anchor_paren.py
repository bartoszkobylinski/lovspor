"""A closing paren Lovdata put inside a parenthesised link moves after it (#1282).

The source writes ``(<a href="lov/1997-02-28-19/§8-7">§ 8-7)</a>``: the paren
opened before the anchor is closed inside it. Rendered verbatim that is
``([§ 8-7)](…)``, a link whose text is not the reference. A ``)`` that closes
something opened inside the link text — ``bokstav b)`` — stays where it is.
"""

import pytest

from lovspor.rendering.markdown_renderer import render_markdown


def _render(article: bytes) -> str:
    return render_markdown(
        b'<!DOCTYPE html><html lang="nb"><body><main><article class="legalP">'
        + article
        + b"</article></main></body></html>",
    )


def test_paren_closed_inside_the_link_moves_after_it() -> None:
    md = _render(
        b'legeerkl\xc3\xa6ring (<a href="lov/1997-02-28-19/\xc2\xa78-7">\xc2\xa7 8-7)</a>, og'
    )
    assert md == "legeerklæring ([§ 8-7](lov/1997-02-28-19/§8-7)), og\n"


def test_trailing_space_before_the_moved_paren_is_dropped() -> None:
    md = _render(b'regler (<a href="forskrift/1975-12-01-5">SOLAS-74 )</a> gjelder')
    assert md == "regler ([SOLAS-74](forskrift/1975-12-01-5)) gjelder\n"


@pytest.mark.parametrize(
    ("article", "expected"),
    [
        pytest.param(
            b'som nevnt i (<a href="eu/32016r0429">artikkel 9 nr. 1 bokstav b)</a>',
            "som nevnt i ([artikkel 9 nr. 1 bokstav b)](eu/32016r0429)\n",
            id="enumerator-after-paren",
        ),
        pytest.param(
            b'se <a href="eu/32016r0429">artikkel 9 bokstav b)</a> her',
            "se [artikkel 9 bokstav b)](eu/32016r0429) her\n",
            id="enumerator-no-paren",
        ),
        pytest.param(
            b'(<a href="lov/1">lov (endret)</a>)',
            "([lov (endret)](lov/1))\n",
            id="balanced-inside",
        ),
        pytest.param(
            b'se <a href="lov/1">\xc2\xa7 2)</a> her',
            "se [§ 2)](lov/1) her\n",
            id="no-opening-paren-before",
        ),
        pytest.param(
            b"(<a>\xc2\xa7 8-7)</a>, og",
            "(§ 8-7), og\n",
            id="no-href",
        ),
    ],
)
def test_other_parens_stay_where_the_source_put_them(article: bytes, expected: str) -> None:
    assert _render(article) == expected


def test_nested_inline_anchor_is_fixed_too() -> None:
    assert _render(b'<span>se (<a href="lov/1">CAT)</a></span>') == "se ([CAT](lov/1))\n"


def test_table_cell_anchor_is_fixed_too() -> None:
    md = render_markdown(
        b'<!DOCTYPE html><html lang="nb"><body><main><table><tr>'
        b'<td>se (<a href="lov/1">CAT)</a></td></tr></table></main></body></html>',
    )
    assert md == "|  |\n| --- |\n| se ([CAT](lov/1)) |\n"


def test_stray_paren_after_balanced_link_text_preserves_url_and_is_deterministic() -> None:
    article = b'se (<a href="lov/a%20b (1)">lov (endret))</a> videre'
    expected = "se ([lov (endret)](lov/a%20b%20%281%29)) videre\n"
    assert _render(article) == expected
    assert _render(article) == expected
