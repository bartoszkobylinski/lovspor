"""`lagting-agenda-1`: the Lagting agenda's head reference to a Besl. O. (ADR-0032 D-A2, O-A2).

Synthetic bodies in the real shapes; no Stortinget body is committed (O-B2).
"""

from pathlib import Path

import pytest

from lovspor import lagting_agenda as lagting_agenda_module
from lovspor.errors import ParseError
from lovspor.lagting_agenda import (
    Ref,
    head_reference,
    innst_o_references,
    lagting_agenda,
    lagting_meetings,
)
from tests.unit.crosswalk_lagting_support import dagsorden, item, moter


def test_only_the_lagting_s_meetings_are_listed() -> None:
    body = moter("2001-2002", (3, "lagting"), (1, "storting"), (2, "odelsting"), (4, "lagting"))
    assert lagting_meetings(body, "2001-2002") == (3, 4)


def test_a_listing_of_another_session_is_refused() -> None:
    with pytest.raises(ParseError, match="not the listing of session 2002-2003"):
        lagting_meetings(moter("2001-2002", (3, "lagting")), "2002-2003")


@pytest.mark.parametrize(
    ("henvisning", "head"),
    [
        ("(Besl. O. nr. 45 (2001-2002), jf. Innst. O. nr. 30 (2001-2002))", Ref("2001-2002", 45)),
        ("Besl.O.nr.45 (2001\u20132002)", Ref("2001-2002", 45)),
        ("(Besl. L. nr. 1 (2000-2001), jf. Besl. O. nr. 81 (2000-2001))", None),
        ("jf. Besl. O. nr. 45 (2001-2002)", None),
        ("(Innst. O. nr. 30 (2001-2002), Besl. O. nr. 45 (2001-2002))", None),
        ("(Besl. O. nr. 45 (2001-2003))", None),
        ("(Besl. O. nr. 45)", None),
        ("", None),
    ],
)
def test_only_the_opening_reference_heads_an_item(henvisning: str, head: Ref | None) -> None:
    assert head_reference(henvisning) == head


def test_every_innst_o_an_item_names_is_read() -> None:
    text = (
        "(Besl. O. nr. 45 (2001-2002), jf. Innst. O. nr. 30 (2001-2002) "
        "og Innst. O. nr. 31 (2001-2002))"
    )
    assert innst_o_references(text) == (Ref("2001-2002", 30), Ref("2001-2002", 31))


def test_an_agenda_keeps_only_besl_items_that_head_a_besl_o() -> None:
    body = dagsorden(
        7,
        ("REFERAT", "", -1),
        item(45, "2001-2002", 30, 23063),
        ("Innst.", "(Besl. O. nr. 46 (2001-2002))", 23064),
        ("Besl.", "(Besl. L. nr. 1 (2001-2002), jf. Besl. O. nr. 47 (2001-2002))", 23065),
    )
    (found,) = lagting_agenda(body, 7).items
    assert (found.number, found.decision, found.sak_id) == (2, Ref("2001-2002", 45), 23063)
    assert found.innst_o == (Ref("2001-2002", 30),)


def test_an_agenda_of_another_meeting_or_another_ting_is_refused() -> None:
    with pytest.raises(ParseError, match="not the agenda of Lagting meeting 8"):
        lagting_agenda(dagsorden(7, item(45, "2001-2002", 30, 1)), 8)
    with pytest.raises(ParseError, match="not the agenda of Lagting meeting 7"):
        lagting_agenda(dagsorden(7, item(45, "2001-2002", 30, 1), ting="odelsting"), 7)


@pytest.mark.parametrize("body", [b"<not-xml", b"<other xmlns='http://data.stortinget.no'/>"])
def test_a_body_that_is_not_the_shape_is_refused(body: bytes) -> None:
    with pytest.raises(ParseError):
        lagting_meetings(body, "2001-2002")
    with pytest.raises(ParseError):
        lagting_agenda(body, 1)


def test_the_parser_shares_no_code_with_the_besl_o_readers() -> None:
    source = Path(lagting_agenda_module.__file__).read_text(encoding="utf-8")
    for other in ("stortinget_besl_o", "legislative_chain", "stortinget_discovery", "crosswalk"):
        assert f"lovspor.{other}" not in source
