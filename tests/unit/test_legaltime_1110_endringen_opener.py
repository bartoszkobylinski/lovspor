"""#1110: an instruction sentence opening "Endringen i lov …" is owed to the act (D7).

The archive has sentences opening "Endringen i lov 19. juni 1997 nr. 79 …" and "Endringene i lov 9.
juni 1978 nr. 50 …". When such a sentence states an instruction verb (``lyde``, ``oppheves``, …)
in a member that lists the act, the engine yields no operation for it, and until #1110 #1100's
unread-node rule did not see it either: its opener was not instruction-shaped. The member was then
treated as having nothing more to apply for the act (fail-open).

The opener ``Endring… i|av lov(a|en|ene|ane)`` is now instruction-shaped, so such a node is owed by
#1100's unread path: with #1100's AMENDMENT reason when it reads "endringen i lov", UNREAD
otherwise. Only this "… i lov" family is accepted (owner ruling 2026-12-02): an opener naming an
act by short title, a part or a section stays as it was, and a sentence with no instruction verb
is not owed. #1097's silent-member problem and #1106's chained problems are kept beside the new
debts, never replaced by them. Nothing applied stops being applied. The markup is synthetic; the
sentence shapes are the archive's.
"""

from datetime import date

import pytest

from lovspor.legaltime.archive import Evidence
from lovspor.legaltime.run import build_report
from lovspor.legaltime.silence import AMENDMENT, CHAINED, SILENT, UNREAD
from tests.unit.test_legaltime_893_nested_timing import _p
from tests.unit.test_legaltime_1106_amending_law import (
    ACT,
    AMENDED_9A,
    BASE,
    CHAIN,
    DIRECT,
    INTERMEDIATE_LAW,
    LATER,
    LATER_MEMBER,
    _later,
    _owed,
    _state,
)

ENDRINGEN = "Endringen i lov 29. april 2022 nr. 26 del I om ny § 9 a i utlendingsloven skal lyde:"
SILENT_PROBLEM = f"{LATER}: {SILENT} ({LATER_MEMBER})"


def _problems(*parts: tuple[str, ...]) -> tuple[str, ...]:
    return _state(INTERMEDIATE_LAW, _later(*parts))[0]


def test_an_endringen_i_lov_instruction_is_owed_as_an_amendment_of_an_amendment() -> None:
    assert _problems(DIRECT, (_p(ENDRINGEN), AMENDED_9A)) == (_owed(ENDRINGEN, "II", 0),)


@pytest.mark.parametrize(
    "text",
    [
        "Endringene i lov 29. april 2022 nr. 26 del I skal lyde:",
        "Endringa i lova 29. april 2022 nr. 26 del I skal lyda:",
        "Endringane i lov 29. april 2022 nr. 26 del I vert oppheva.",
        "Endring av loven § 9 a oppheves.",
        "Endringer i lovene nevnt i del I oppheves.",
        "2. Endringen i lov om utlendingers adgang til riket § 9 a oppheves.",
    ],
)
def test_the_other_forms_of_the_opener_are_owed_as_unread(text: str) -> None:
    reason = AMENDMENT if text.startswith("2. Endringen i lov") else UNREAD
    assert _problems(DIRECT, (_p(text),)) == (_owed(text, "II", 0, reason),)


@pytest.mark.parametrize(
    "text",
    [
        "Endringen i lov 30. juni 2000 nr. 57 § 11-8 trer i kraft fra den tid Kongen bestemmer.",
        "Endringene i lov 9. juni 1978 nr. 50 får bare anvendelse på senere tilfeller.",
    ],
)
def test_an_opener_stating_no_instruction_verb_is_not_owed(text: str) -> None:
    assert _problems(DIRECT, (_p(text),)) == ()


@pytest.mark.parametrize(
    "text",
    [
        "Endringene i utlendingsloven § 9 a skal lyde:",
        "Endringer i lover nevnt i del I oppheves.",
        "Endringen i del I skal lyde:",
        "Endringer i § 9 a oppheves.",
        "Endringer i følgende lover: lov 15. mai 2008 nr. 35 blir endret.",
        "Den endringen i lov 29. april 2022 nr. 26 skal lyde:",
    ],
)
def test_openers_outside_the_lov_family_stay_as_they_were(text: str) -> None:
    """Short titles, parts, sections, "lover", a header list, a mid-sentence "endringen"."""
    assert _problems(DIRECT, (_p(text),)) == ()


def test_a_member_owing_only_the_opener_keeps_its_silent_member_problem() -> None:
    """#1097's SILENT is kept: the new debt is added beside it, never in its place."""
    assert _problems((_p(ENDRINGEN), AMENDED_9A)) == (SILENT_PROBLEM, _owed(ENDRINGEN, "I", 0))


def test_nothing_applied_stops_being_applied() -> None:
    _, applied = _state(INTERMEDIATE_LAW, _later(DIRECT, (_p(ENDRINGEN), AMENDED_9A)))
    assert applied == _state(INTERMEDIATE_LAW, _later(DIRECT))[1]


def test_report_dates_each_opener_debt_from_publication() -> None:
    later = _later(DIRECT, (_p(ENDRINGEN),), (_p(ENDRINGEN),))
    evidence = Evidence(
        act=ACT, archives=(), baseline=BASE, amenders=(INTERMEDIATE_LAW, later), decisions=()
    )
    report = build_report(evidence, [date(2024, 6, 21), date(2024, 6, 20)], None, [])

    assert [state["at"] for state in report["states"]] == ["2024-06-20", "2024-06-21"]
    assert [state["act_level_problems"] for state in report["states"]] == [
        [],
        [_owed(ENDRINGEN, "II", 0), _owed(ENDRINGEN, "III", 0)],
    ]


def test_a_chained_source_hiding_an_opener_after_its_payload_is_owed_once() -> None:
    """The same AMENDMENT problem is not stated twice for one node."""
    hidden = f"{CHAIN} Forordningen gjelder. Endringen i lov 2. mai 2023 nr. 5 skal lyde: Ny."
    assert _problems(DIRECT, (_p(hidden), AMENDED_9A)) == (_owed(hidden, "II", 0),)


def test_a_chained_source_hiding_an_opener_keeps_its_chained_problem() -> None:
    """#1106's CHAINED problem for the source stays when the node becomes unread too."""
    hidden = (
        "I lov 29. april 2022 nr. 26 skal utlendingsloven § 9 a lyde: Forordningen gjelder. "
        "Endringene i lov 2. mai 2023 nr. 5 oppheves."
    )
    problems = _problems(DIRECT, (_p(hidden),))
    assert problems == (_owed(hidden, "II", 0, UNREAD), _owed(hidden, "II", 0, CHAINED))
