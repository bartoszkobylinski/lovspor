"""Carry out an applied term substitution across listed acts in the replay at D (#1196 Stage B).

The decision lists every replacement S⁻(A, O) proved. The state the replay holds when O's turn
comes must hold exactly those occurrences: each recorded count in each ledd and heading, the
same count in the ledd's markup, and no occurrence anywhere else. Then every one is replaced at
once; otherwise nothing is, and the operation fails at act level (per-act atomicity).
"""

from typing import Protocol

from lovspor.legaltime.actwide_scan import Pairs, pairs, replace
from lovspor.legaltime.document import Ledd
from lovspor.legaltime.instructions import Operation


class Editable(Protocol):
    heading: str
    ledd: list[Ledd]
    applied: list[str]


Edit = tuple[Editable, str, str, str]  # provision, where, new text, new xml
DIFFERS = "term substitution across listed acts: the state at D differs from S⁻ (#1196)"


def _expected(op: Operation) -> dict[tuple[str, str], tuple[int, ...]]:
    listed = len(pairs(op.instruction))
    expected: dict[tuple[str, str], list[int]] = {}
    for r in op.actwide.replacements if op.actwide is not None else ():
        expected.setdefault((r.provision, r.where), [0] * listed)[r.pair - 1] += r.count
    return {place: tuple(counts) for place, counts in expected.items()}


def _source(provision: Editable, where: str) -> tuple[str, str | None] | None:
    if where == "heading":
        return provision.heading, None
    index = int(where.split()[1]) - 1
    if not 0 <= index < len(provision.ledd):
        return None
    return provision.ledd[index].text, provision.ledd[index].xml


def _edit(provision: Editable, where: str, listed: Pairs, counts: tuple[int, ...]) -> Edit | str:
    source = _source(provision, where)
    if source is None:
        return f"{where} not in the state at D"
    text, found = replace(source[0], listed)
    xml, marked = replace(source[1], listed, markup=True) if source[1] is not None else ("", found)
    if found != counts or marked != counts:
        return f"{where}: {found} occurrences at D, {counts} located before it"
    return provision, where, text, xml


def _elsewhere(
    provisions: dict[str, Editable], places: set[tuple[str, str]], listed: Pairs
) -> str | None:
    for key, provision in provisions.items():
        texts = [("heading", provision.heading)]
        texts += [(f"ledd {k}", ledd.text) for k, ledd in enumerate(provision.ledd, 1)]
        for where, text in texts:
            if (key, where) not in places and any(replace(text, listed)[1]):
                return f"{key} {where}: an occurrence the decision did not locate"
    return None


def _plan(provisions: dict[str, Editable], op: Operation) -> list[Edit] | str:
    listed, expected = pairs(op.instruction), _expected(op)
    edits: list[Edit] = []
    for (key, where), counts in expected.items():
        provision = provisions.get(key)
        if provision is None:
            return f"{DIFFERS}: {key} not in the state at D"
        edit = _edit(provision, where, listed, counts)
        if isinstance(edit, str):
            return f"{DIFFERS}: {edit}"
        edits.append(edit)
    stray = _elsewhere(provisions, set(expected), listed)
    return f"{DIFFERS}: {stray}" if stray else edits


def carry_out(provisions: dict[str, Editable], op: Operation) -> str | None:
    """Apply every recorded replacement, or none and say why."""
    plan = _plan(provisions, op)
    if isinstance(plan, str):
        return plan
    for provision, where, text, xml in plan:
        if where == "heading":
            provision.heading = text
        else:
            provision.ledd[int(where.split()[1]) - 1] = Ledd(xml=xml, text=text)
    for provision in {id(e[0]): e[0] for e in plan}.values():
        provision.applied.append(op.id)
    return None
