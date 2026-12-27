"""Tables whose cells span rows.

Markdown has no spanning cell. Ignoring ``rowspan`` moved every value of the rows
below one or more columns to the left, under another heading: the 2026 rates for
contributions to folketrygden showed 4,7 where the source says 26,3.
"""

import pytest

from lovspor.rendering.markdown_renderer import render_markdown


def _table(inner: str) -> str:
    xml = f'<html><body><main class="documentBody"><table>{inner}</table></main></body></html>'
    return render_markdown(xml.encode())


def _cells(markdown: str) -> list[list[str]]:
    rows = [line for line in markdown.splitlines() if line.startswith("|")]
    return [[cell.strip() for cell in row.strip("|").split("|")] for row in rows]


# Forskrift 19. desember 2025 nr. 2784 § 2, the header and one row.
RATES = (
    "<thead>"
    '<tr><th rowspan="4" colspan="2">Ulike typetilfeller</th>'
    '<th colspan="5">Avgiftsgrunnlag</th></tr>'
    '<tr><th colspan="3">Etter § 2 a)</th><th colspan="2">Etter § 2 b)</th></tr>'
    "<tr><th>Uten sykepenger</th><th>Tillegg for sykepenger</th>"
    "<th>Tillegg for begrenset rett</th><th>Uten yrkesskadetrygd</th>"
    "<th>Tillegg for yrkesskadetrygd</th></tr>"
    "<tr><th>1</th><th>2a</th><th>2b</th><th>3</th><th>4</th></tr>"
    "</thead><tbody>"
    "<tr><td>Ikke skattepliktig</td><td>Arbeidsgiver plikter ikke</td>"
    "<td>9,1</td><td>4,7</td><td>2,3</td><td>26,3</td><td>0,2</td></tr>"
    "</tbody>"
)


def test_a_rate_stands_under_the_category_it_has_in_the_source() -> None:
    rows = _cells(_table(RATES))

    categories, rates = rows[4], rows[5]
    assert dict(zip(categories[2:], rates[2:], strict=True)) == {
        "1": "9,1",
        "2a": "4,7",
        "2b": "2,3",
        "3": "26,3",
        "4": "0,2",
    }


def test_a_spanning_cell_is_written_again_behind_a_ditto_mark() -> None:
    """The quota applies to both rows; a blank would read as "no quota"."""
    rows = _table(
        "<thead><tr><th>Hjemmelslengde</th><th>Største lengde</th><th>Kvote</th>"
        "<th>Maksimalkvote</th></tr></thead><tbody>"
        '<tr><td rowspan="2">Under 11 m</td><td>Under 11 m</td><td rowspan="2">4,1231</td>'
        "<td>Ubegrenset</td></tr>"
        "<tr><td>På eller over 11 m</td><td></td></tr>"
        "<tr><td>11-14,99 m</td><td>Under 11 m</td><td>4,0883</td><td></td></tr></tbody>",
    )

    assert rows == (
        "| Hjemmelslengde | Største lengde | Kvote | Maksimalkvote |\n"
        "| --- | --- | --- | --- |\n"
        "| Under 11 m | Under 11 m | 4,1231 | Ubegrenset |\n"
        "| 〃 Under 11 m | På eller over 11 m | 〃 4,1231 |  |\n"
        "| 11-14,99 m | Under 11 m | 4,0883 |  |\n"
    )


def test_a_limit_for_several_foods_together_is_not_a_limit_of_each() -> None:
    """Forskrift 11. desember 2001 nr. 1451: 500 grams in all, not 500 of each."""
    rows = _cells(
        _table(
            "<thead><tr><th>Vare</th><th>Mengde</th></tr></thead><tbody>"
            '<tr><td>Smør</td><td rowspan="3">Til sammen 500 gram</td></tr>'
            "<tr><td>Margarin</td></tr><tr><td>Olje</td></tr></tbody>",
        ),
    )

    assert [row[1] for row in rows[2:]] == [
        "Til sammen 500 gram",
        "〃 Til sammen 500 gram",
        "〃 Til sammen 500 gram",
    ]


def test_an_empty_cell_that_spans_rows_stays_empty() -> None:
    rows = _cells(
        _table('<tbody><tr><td rowspan="2"></td><td>b</td></tr><tr><td>c</td></tr></tbody>'),
    )

    assert rows[2:] == [["", "b"], ["", "c"]]


def test_a_cell_that_spans_rows_and_columns_keeps_its_block() -> None:
    rows = _cells(
        _table(
            '<tbody><tr><td rowspan="2" colspan="2">A</td><td>b</td></tr>'
            "<tr><td>c</td></tr></tbody>",
        ),
    )

    assert rows[2:] == [["A", "", "b"], ["〃 A", "", "c"]]


def test_a_later_cell_spans_past_an_earlier_one_that_still_covers_its_row() -> None:
    """Cells are placed left to right in the columns that are still free."""
    rows = _cells(
        _table(
            '<tbody><tr><td>a</td><td rowspan="3">B</td><td>c</td></tr>'
            '<tr><td rowspan="2">D</td><td>e</td></tr>'
            "<tr><td>f</td></tr></tbody>",
        ),
    )

    assert rows[2:] == [["a", "B", "c"], ["D", "〃 B", "e"], ["〃 D", "〃 B", "f"]]


def test_a_row_without_cells_of_its_own_shows_what_covers_it() -> None:
    rows = _cells(
        _table('<tbody><tr><td rowspan="2">a</td><td rowspan="2">b</td></tr><tr></tr></tbody>'),
    )

    assert rows[2:] == [["a", "b"], ["〃 a", "〃 b"]]


@pytest.mark.parametrize("rowspan", ["3", "0"])
def test_a_span_ends_with_its_group_of_rows(rowspan: str) -> None:
    """HTML clips a span at the end of its row group; 0 means "to that end"."""
    rows = _cells(
        _table(
            f'<tbody><tr><td rowspan="{rowspan}">a</td><td>b</td></tr>'
            "<tr><td>c</td></tr></tbody>"
            "<tbody><tr><td>d</td><td>e</td></tr></tbody>",
        ),
    )

    assert rows[2:] == [["a", "b"], ["〃 a", "c"], ["d", "e"]]


@pytest.mark.parametrize("rowspan", ["", "x", "-2", "1"])
def test_a_rowspan_that_is_no_span_covers_its_own_row_only(rowspan: str) -> None:
    rows = _cells(
        _table(
            f'<tbody><tr><td rowspan="{rowspan}">a</td><td>b</td></tr>'
            "<tr><td>c</td><td>d</td></tr></tbody>",
        ),
    )

    assert rows[2:] == [["a", "b"], ["c", "d"]]


def test_a_table_is_as_wide_as_its_widest_row() -> None:
    rows = _cells(_table("<tbody><tr><td>a</td></tr><tr><td>b</td><td>c</td></tr></tbody>"))

    assert rows == [["", ""], ["---", "---"], ["a", ""], ["b", "c"]]


def test_a_table_inside_a_cell_does_not_end_the_spans_around_it() -> None:
    """No source document has one today. Its rows follow those of the outer table."""
    inner = "<table><tbody><tr><td>x</td></tr></tbody></table>"
    rows = _cells(
        _table(
            f'<tbody><tr><td rowspan="2">Fisk</td><td>{inner}</td><td>2</td></tr>'
            "<tr><td>y</td><td>3</td></tr></tbody>",
        ),
    )

    assert rows[3] == ["〃 Fisk", "y", "3"]


def test_no_text_is_lost_where_two_spans_claim_the_same_place() -> None:
    """An error in the source's table, of which today's documents have none."""
    rows = _cells(
        _table(
            '<tbody><tr><td>a</td><td rowspan="2">B</td></tr>'
            '<tr><td colspan="2">wide</td></tr></tbody>',
        ),
    )

    assert rows[2:] == [["a", "B"], ["wide", "〃 B"]]


def test_a_table_with_spans_renders_the_same_every_time() -> None:
    assert _table(RATES) == _table(RATES)
