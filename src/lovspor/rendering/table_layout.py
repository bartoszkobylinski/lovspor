"""Which cell of an HTML table covers which row and column.

Markdown has no spanning cell. A cell that spans columns is written in the first
of them and leaves the others blank. A cell that spans rows is written again in
every row it covers, behind a ditto mark. A blank would read as "no value", and
the text alone as a value of the row's own: a limit the source gives once for
several goods together would read as a limit for each of them.
"""

from collections.abc import Iterator, Sequence
from typing import NamedTuple

from lxml import etree

DITTO = "\N{DITTO MARK}"
"""Written before the text of a cell that stands in a row above. No source document has it."""


class Slot(NamedTuple):
    """What stands in one row and column: a cell, one from a row above, or nothing."""

    cell: etree._Element | None = None
    ditto: bool = False


BLANK = Slot()


def lay_out_table(table: etree._Element) -> list[tuple[etree._Element, list[Slot]]]:
    """Every row of ``table`` with one slot for each column of the table."""
    groups: dict[etree._Element | None, list[etree._Element]] = {}
    for row in table.iter("tr"):
        groups.setdefault(row.getparent(), []).append(row)
    placed = [pair for rows in groups.values() for pair in _lay_out_group(rows)]
    width = max((column + 1 for _, slots in placed for column in slots), default=0)
    return [(row, [slots.get(column, BLANK) for column in range(width)]) for row, slots in placed]


def _lay_out_group(
    rows: Sequence[etree._Element],
) -> Iterator[tuple[etree._Element, dict[int, Slot]]]:
    """Place the cells of one ``thead`` or ``tbody``; a span ends with its group."""
    grid: list[dict[int, Slot]] = [{} for _ in rows]
    for index, row in enumerate(rows):
        column = 0
        for cell in _cells(row):
            while column in grid[index]:
                column += 1
            below = grid[index : index + _rowspan(cell, len(rows))]
            column = _place(cell, column, below)
    return zip(rows, grid, strict=True)


def _place(cell: etree._Element, column: int, rows: Sequence[dict[int, Slot]]) -> int:
    """Put ``cell`` in ``rows`` from ``column`` on; return the column after it.

    A place that an earlier cell holds stays with it, so no text is lost."""
    after = column + _span(cell, "colspan")
    for index, slots in enumerate(rows):
        slots.setdefault(column, Slot(cell, ditto=index > 0))
        for covered in range(column + 1, after):
            slots.setdefault(covered, BLANK)
    return after


def _cells(row: etree._Element) -> list[etree._Element]:
    return [cell for cell in row if cell.tag in {"th", "td"}]


def _rowspan(cell: etree._Element, whole_group: int) -> int:
    return whole_group if cell.get("rowspan") == "0" else _span(cell, "rowspan")


def _span(cell: etree._Element, name: str) -> int:
    try:
        return max(1, int(cell.get(name, "1")))
    except ValueError:
        return 1
