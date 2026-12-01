"""#1106: an operation attributed to a law that itself amends the act is owed to the act (D7).

``lov/2024-06-21-47`` (pinned ``lti/2024/nl-20240621-047.xml``) part V reads: "I lov 29. april
2022 nr. 26 om endringer i grenseloven, utlendingsloven og politiregisterloven (…) skal
utlendingsloven ny § 9 a i del I lyde:". The engine attributes that operation to lov
2022-04-29-26, the intermediate act that inserts utlendingsloven § 9 a. The member names
utlendingsloven only by short title, so #1100's rule did not see it, and § 9 a was replayed with
the 2022 wording with no problem raised.

Until amendments of amendments are read, an operation whose act is a law that itself amends the
act (its header lists the act, or the engine reads an operation of it for the act) keeps the act
unproven from the member's publication on. Nothing applied today stops being applied. The markup
is synthetic; the sentence shapes are the archive's.
"""

from datetime import date
from hashlib import sha256

from lovspor.legaltime.archive import Evidence
from lovspor.legaltime.document import Document
from lovspor.legaltime.run import build_report, events_for, state_at
from lovspor.legaltime.silence import AMENDMENT, CHAINED, SILENT, amending_laws
from tests.unit.test_legaltime_893_nested_timing import (
    _act,
    _doc,
    _future,
    _header,
    _ledd,
    _p,
    _part,
)

ACT = "lov/2008-05-15-35"  # utlendingsloven
INTERMEDIATE = "lov/2022-04-29-26"  # inserts utlendingsloven § 9 a
LATER = "lov/2024-06-21-47"  # changes the text the intermediate act inserts
LATER_MEMBER = "lti/2024/nl-20240621-047.xml"
UNRELATED = "lov/2018-04-20-8"  # grenseloven: an act that does not amend utlendingsloven
OWN_INTRO = "I lov 15. mai 2008 nr. 35 om utlendingers adgang til riket og deres opphold her"
CHAIN = (
    "I lov 29. april 2022 nr. 26 om endringer i grenseloven, utlendingsloven og "
    "politiregisterloven (etablering av systemer for inn- og utreise, fremreise og "
    "passasjerlisteopplysninger mv.) skal utlendingsloven ny § 9 a i del I lyde:"
)
STRAKS = (_p("Loven trer i kraft straks."),)
BASE = _act(
    ACT, "lti/2008/nl-20080515-035.xml", ("§1", "Loven gjelder."), ("§9", "Visum."),
    in_force="2010-01-01",
)  # fmt: skip
NEW_9A = _future("§9a", "ETIAS", "Forordning (EU) 2018/1240 gjelder som lov.")
AMENDED_9A = _future("§9a", "ETIAS", "Forordning (EU) 2018/1240, som endret, gjelder som lov.")


def _law(refid: str, member: str, changes: tuple[str, ...], *parts: tuple[str, ...]) -> Document:
    labels = ("I", "II", "III", "IV", "V")[: len(parts) + 1]
    body = "".join(_part(n, *nodes) for n, nodes in zip(labels, (*parts, STRAKS), strict=True))
    year, month, day = refid.split("/")[1].split("-")[:3]
    published = f"{year}-{month}-{day} 12:00"
    return _doc(
        member, _header(refid, published[:10], published, "Lov om endringer", changes), body
    )


INSERTS = (_p(f"{OWN_INTRO} gjøres følgende endringer:"), _p("Ny § 9 a skal lyde:"), NEW_9A)
INTERMEDIATE_LAW = _law(INTERMEDIATE, "lti/2022/nl-20220429-026.xml", (ACT,), INSERTS)
DIRECT = (_p(f"{OWN_INTRO} skal § 1 første ledd lyde:"), _ledd("Loven gjelder fortsatt."))
CHAINED_PART = (_p(CHAIN), AMENDED_9A)
ELSEWHERE_TEXT = "I lov 20. april 2018 nr. 8 om grensetilsyn skal § 8 lyde:"
ELSEWHERE = (_p(ELSEWHERE_TEXT), _ledd("Ny tekst."))
LATER_LISTS = (ACT, INTERMEDIATE)


def _later(*parts: tuple[str, ...], changes: tuple[str, ...] = LATER_LISTS) -> Document:
    return _law(LATER, LATER_MEMBER, changes, *parts)


def _state(*amenders: Document, at: date = date(2025, 1, 1)) -> tuple[tuple[str, ...], set[str]]:
    evidence = Evidence(act=ACT, archives=(), baseline=BASE, amenders=amenders, decisions=())
    state = state_at(evidence, events_for(evidence), at)
    return state.act_level_problems, set(state.applied)


def _owed(text: str, part: str, node: int, reason: str = AMENDMENT) -> str:
    digest = sha256(text.encode("utf-8")).hexdigest()
    return f"{LATER}#{part}:{node}: {reason} ({LATER_MEMBER}; quote sha256 {digest})"


# --------------------------------------------------------------------------- the chain (§ 9 a)


def test_the_later_act_changing_an_insertion_of_the_intermediate_act_owes_the_act() -> None:
    problems, _ = _state(INTERMEDIATE_LAW, _later(DIRECT, CHAINED_PART))
    assert problems == (_owed(CHAIN, "II", 0),)


def test_the_problem_counts_from_the_later_members_publication() -> None:
    later = _later(DIRECT, CHAINED_PART)
    assert _state(INTERMEDIATE_LAW, later, at=date(2024, 6, 20))[0] == ()
    assert _state(INTERMEDIATE_LAW, later, at=date(2024, 6, 21))[0] == (_owed(CHAIN, "II", 0),)


def test_report_preserves_each_chained_source_across_publication_boundary() -> None:
    later = _later(DIRECT, CHAINED_PART, CHAINED_PART)
    evidence = Evidence(
        act=ACT, archives=(), baseline=BASE, amenders=(INTERMEDIATE_LAW, later), decisions=()
    )
    report = build_report(evidence, [date(2024, 6, 21), date(2024, 6, 20)], None, [])

    assert [state["at"] for state in report["states"]] == ["2024-06-20", "2024-06-21"]
    assert [state["act_level_problems"] for state in report["states"]] == [
        [],
        [_owed(CHAIN, "II", 0), _owed(CHAIN, "III", 0)],
    ]


def test_nothing_applied_today_stops_being_applied() -> None:
    """The intermediate act's § 9 a and the later act's own § 1 stay applied; only owed more."""
    _, applied = _state(INTERMEDIATE_LAW, _later(DIRECT, CHAINED_PART))
    _, before = _state(INTERMEDIATE_LAW, _later(DIRECT))
    assert applied == before
    assert any(op.startswith(f"{INTERMEDIATE}#") for op in applied)
    assert any(op.startswith(f"{LATER}#") for op in applied)


def test_a_member_whose_only_part_amends_the_amendment_keeps_its_silence_and_is_owed() -> None:
    """#1097's silent-member problem is kept; the chained source is owed beside it."""
    problems, _ = _state(INTERMEDIATE_LAW, _later(CHAINED_PART))
    assert problems == (f"{LATER}: {SILENT} ({LATER_MEMBER})", _owed(CHAIN, "I", 0))


def test_a_law_that_amended_the_act_in_passing_is_owed_with_its_own_reason() -> None:
    """Grenseloven lists utlendingsloven: the engine cannot tell which of its texts is changed."""
    passing = _law(UNRELATED, "lti/2018/nl-20180420-008.xml", (ACT,), INSERTS)
    problems, _ = _state(passing, _later(DIRECT, ELSEWHERE, changes=(ACT, UNRELATED)))
    assert problems == (_owed(ELSEWHERE_TEXT, "II", 0, CHAINED),)


def test_the_intermediate_act_amends_the_act_by_its_header() -> None:
    """Evidence the engine has without the intermediate act's own operations: its header."""
    listed = _law(INTERMEDIATE, "lti/2022/nl-20220429-026.xml", (ACT,), (_p("Annet."),))
    assert INTERMEDIATE in amending_laws(ACT, (listed,), [])


def test_the_intermediate_act_amends_the_act_by_its_operations_read_for_it() -> None:
    """A header that does not list the act: the operations read for it still say so."""
    unlisted = _law(INTERMEDIATE, "lti/2022/nl-20220429-026.xml", (UNRELATED,), INSERTS)
    later = _later(DIRECT, CHAINED_PART, changes=(ACT,))
    assert _state(unlisted, later)[0] == (_owed(CHAIN, "II", 0),)


# --------------------------------------------------------------------------- negatives


def test_an_operation_attributed_to_an_act_that_does_not_amend_the_act_owes_nothing() -> None:
    problems, _ = _state(INTERMEDIATE_LAW, _later(DIRECT, ELSEWHERE, changes=(ACT, UNRELATED)))
    assert problems == ()


def test_an_amending_law_of_another_act_only_owes_nothing() -> None:
    """The intermediate act is not evidence for the act: not an amender, no operation for it."""
    problems, _ = _state(_later(DIRECT, CHAINED_PART, changes=(ACT,)))
    assert problems == ()
    assert INTERMEDIATE not in amending_laws(ACT, (), [])


def test_an_ordinary_direct_amendment_is_unaffected() -> None:
    problems, applied = _state(INTERMEDIATE_LAW, _later(DIRECT))
    assert problems == ()
    assert f"{LATER}#0:I:0.0" in applied
