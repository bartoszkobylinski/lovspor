"""#1405: a competing case is any sak whose henvisning names the Innst. O. or the Besl. O.

The research reading (`innst_o_candidates`) takes the Innst. O. only as a whole
comma-separated item, so `jf. Innst. O. nr. 10 ...` or an Innst. O. after a
bracket with no comma was never proposed, never captured, and the act looked
unique. The release reading (`competing_candidates`) finds it anywhere.
"""

import pytest

from lovspor.stortinget_besl_o import (
    BESL_O_COMPETITOR_PARSER_VERSION,
    BESL_O_DISCOVERY_PARSER_VERSION,
    competing_candidates,
    innst_o_candidates,
)
from lovspor.stortinget_case_source import LawDecision
from lovspor.stortinget_discovery import SakHint

# The two real shapes of the issue (LOV-2002-05-03-13 and LOV-2005-12-21-131).
NO_COMMA = (
    LawDecision("2001-2002", 20),
    LawDecision("2001-2002", 31),
    "Lov om utenrikstjenesten, Ot.prp. nr. 13 (2001-2002) Innst. O. nr. 20 (2001-2002), "
    "beslutning. O. nr. 31 (2001-2002)",
)
JF = (
    LawDecision("2005-2006", 10),
    LawDecision("2005-2006", 25),
    "Lov om endringar, jf. Innst. O. nr. 10 (2005-2006) og Ot. prp. nr. 113 (2004-2005)",
)


def test_the_release_reading_is_a_new_parser_version() -> None:
    assert BESL_O_DISCOVERY_PARSER_VERSION == "besl-o-discovery-4"
    assert BESL_O_COMPETITOR_PARSER_VERSION == "besl-o-discovery-5"


@pytest.mark.parametrize("shape", [NO_COMMA, JF], ids=["no-comma", "jf"])
def test_the_real_shapes_the_research_reading_missed_are_competitors(
    shape: tuple[LawDecision, LawDecision, str],
) -> None:
    innst, decision, henvisning = shape
    hints = [SakHint(22932, henvisning)]
    assert innst_o_candidates(hints, innst) == ()
    assert competing_candidates(hints, [innst], decision) == (22932,)


def test_a_sak_naming_only_the_besl_o_is_a_competitor() -> None:
    innst, decision = LawDecision("2008-2009", 33), LawDecision("2008-2009", 46)
    for henvisning in ("beslutning. O. nr. 46 (2008-2009)", "Besl. O. nr. 46 (2008\u20132009)"):
        assert competing_candidates([SakHint(41295, henvisning)], [innst], decision) == (41295,)


def test_a_header_without_an_innst_o_still_finds_the_besl_o() -> None:
    decision = LawDecision("2008-2009", 46)
    hints = [SakHint(41295, "Innst. O. nr. 28 (2008-2009), beslutning. O. nr. 46 (2008-2009)")]
    assert competing_candidates(hints, [], decision) == (41295,)


INNST, DECISION = LawDecision("2001-2002", 30), LawDecision("2001-2002", 45)


@pytest.mark.parametrize(
    "henvisning",
    [
        "Innst. O. nr. 300 (2001-2002)",
        "Innst. O. nr. 3 (2001-2002)",
        "Innst. O. nr. 130 (2001-2002)",
        "Innst. O. nr. 30 (2002-2003)",
        "Innst. S. nr. 30 (2001-2002)",
        "Innst. O. nr. 30",
        "beslutning. O. nr. 450 (2001-2002)",
        "beslutning. O. nr. 45 (2000-2001)",
        "Lovvedtak nr. 45 (2001-2002)",
        "Ot.prp. nr. 30 (2001-2002)",
    ],
)
def test_another_number_session_or_document_is_not_a_competitor(henvisning: str) -> None:
    assert competing_candidates([SakHint(1, henvisning)], [INNST], DECISION) == ()


def test_the_release_reading_keeps_every_research_candidate() -> None:
    hints = [
        SakHint(1, "Ot.prp. nr. 35 (2001-2002), Innst. O. nr. 30 (2001-2002)"),
        SakHint(2, "Innst.O.nr.30 (2001\u20132002)"),
        SakHint(3, "Tillegg til Innst. O. nr. 30 (2001-2002)"),
        SakHint(4, "Innst. O. nr. 31 (2001-2002)"),
    ]
    research = innst_o_candidates(hints, INNST)
    assert research == (1, 2)
    assert set(research) <= set(competing_candidates(hints, [INNST], DECISION))
    assert competing_candidates(hints, [INNST], DECISION) == (1, 2, 3)
