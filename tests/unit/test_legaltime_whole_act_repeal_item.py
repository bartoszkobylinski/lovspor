"""A numbered item repealing a whole act binds that act alone, proven or not at all.

``lov/2025-04-25-12`` (innkrevingsloven, pinned ``lti/2025/nl-20250425-012.xml``) § 42 lists
amendments of 72 acts, barnevernsloven among them, and two whole-act repeals:

    45. Lov 17. juni 2005 nr. 89 om endringar i lov 26. juni 1992 nr. 86 om tvangsfullbyrdelse
        og midlertidig sikring og andre lover oppheves.
    57. Lov 11. januar 2013 nr. 3 om Statens innkrevingssentral oppheves.

Read as unattributed operations, each kept every act the member lists unproven (ADR-0020 D7).
Such an item names its act in the citation that leads it, the subject of ``oppheves``, and the
member's own header must list that act (#861's chain). A citation inside the title is never
the target. The item binds only itself: what follows stays as unattributed as before. The
markup is synthetic; the sentence shapes are the archive's.
"""

import pytest

from lovspor.legaltime.document import Document
from lovspor.legaltime.instructions import Operation, interpret
from tests.unit.test_legaltime_893_nested_timing import _doc, _header, _p, _part

AMENDER = "lov/2025-04-25-12"
MEMBER = "lti/2025/nl-20250425-012.xml"
BVL = "lov/2021-06-18-97"
AMENDING = "lov/2005-06-17-89"  # itself an amending act of lov/1992-06-26-86
TVANG = "lov/1992-06-26-86"
SIIS = "lov/2013-01-11-3"
CHANGES = (TVANG, AMENDING, SIIS, BVL)
REPEAL_AMENDING = (
    "45. Lov 17. juni 2005 nr. 89 om endringar i lov 26. juni 1992 nr. 86 om tvangsfullbyrdelse"
    " og midlertidig sikring og andre lover oppheves."
)
REPEAL_SIIS = "57. Lov 11. januar 2013 nr. 3 om Statens innkrevingssentral oppheves."
OWN = "56. I lov 18. juni 2021 nr. 97 om barnevern gjøres følgende endringer:"


def _member(*nodes: str, changes: tuple[str, ...] = CHANGES) -> Document:
    title = "Lov om innkreving av statlige krav mv. (innkrevingsloven)"
    header = _header(AMENDER, "Kongen bestemmer", "2025-04-25 11:55", title, changes)
    return _doc(MEMBER, header, _part("Kapittel 9", *(_p(n) for n in nodes)))


def _ops(*nodes: str, changes: tuple[str, ...] = CHANGES) -> list[Operation]:
    return list(interpret(_member(*nodes, changes=changes)).operations)


def _only(ops: list[Operation]) -> Operation:
    assert len(ops) == 1, [op.instruction for op in ops]
    return ops[0]


@pytest.mark.parametrize(
    ("item", "act", "said"),
    [
        (REPEAL_SIIS, SIIS, "lov 11. januar 2013 nr. 3 oppheves"),
        (REPEAL_AMENDING, AMENDING, "lov 17. juni 2005 nr. 89 oppheves"),
    ],
)
def test_the_item_binds_the_act_its_leading_citation_names(item: str, act: str, said: str) -> None:
    op = _only(_ops(item))
    assert (op.act, op.instruction) == (act, said)


def test_the_repeal_reads_as_the_intro_shape_reads_it() -> None:
    """``I lov X oppheves.`` and ``N. Lov X … oppheves.`` say one thing: the same operation."""
    intro = _only(_ops("57. I lov 11. januar 2013 nr. 3 oppheves."))
    item = _only(_ops(REPEAL_SIIS))
    assert (item.act, item.kind, item.instruction) == (intro.act, intro.kind, intro.instruction)


def test_an_act_the_header_does_not_list_stays_unattributed() -> None:
    op = _only(_ops(REPEAL_SIIS, changes=(TVANG, AMENDING, BVL)))
    assert op.act is None


def test_a_citation_in_the_title_is_never_the_target() -> None:
    """The header lists the act in the title, not the one repealed: nothing binds."""
    op = _only(_ops(REPEAL_AMENDING, changes=(TVANG, SIIS, BVL)))
    assert op.act is None


@pytest.mark.parametrize(
    "item",
    [
        "57. Lov 11. januar 2013 nr. 3 om Statens innkrevingssentral oppheves fra 1. juli 2025.",
        "57. Lov 11. januar 2013 nr. 3 og lov 17. juni 2005 nr. 89 oppheves.",
        "57. Lov 11. januar 2013 nr. 3 om Statens innkrevingssentral, slik den lyder, oppheves.",
        "57. Lov 11. januar 2013 om Statens innkrevingssentral oppheves.",
        "57. Lov 11. januar 2013 nr. 3 om Statens innkrevingssentral endres.",
    ],
)
def test_any_other_shape_stays_unattributed(item: str) -> None:
    assert all(op.act is None for op in _ops(item))


def test_an_unnumbered_sentence_is_not_an_item() -> None:
    """A list item is numbered: a bare ``Lov … oppheves.`` sentence stays as it was read."""
    assert all(op.act is None for op in _ops(REPEAL_SIIS.removeprefix("57. ")))


def test_what_follows_the_item_is_not_inherited() -> None:
    """An act repealed whole has nothing left to amend: the next instruction binds nothing."""
    ops = _ops(REPEAL_SIIS, "§ 5 oppheves.")
    assert [(op.act, op.instruction) for op in ops] == [
        (SIIS, "lov 11. januar 2013 nr. 3 oppheves"),
        (None, "§ 5 oppheves."),
    ]


def test_the_next_numbered_intro_binds_its_own_act() -> None:
    ops = _ops(REPEAL_AMENDING, OWN, "§ 1-1 oppheves.", REPEAL_SIIS)
    assert [op.act for op in ops] == [AMENDING, BVL, SIIS]


def test_a_repealed_act_never_reaches_another_act() -> None:
    """Barnevernsloven is owed only its own block, never a whole-act repeal of another act."""
    ops = _ops(REPEAL_AMENDING, OWN, "§ 1-1 oppheves.", REPEAL_SIIS)
    assert [op.instruction for op in ops if op.act == BVL] == ["§ 1-1 oppheves."]
    assert all(op.act is not None for op in ops)
