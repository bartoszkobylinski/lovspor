"""ADR-0020 7c: one new provision with an unknown commencement blocks itself, not the act.

``Ny § 14-26 skal lyde:`` is the shape of lov/2026-06-19-35 I (pinned archive member
``lti/2026/nl-20260619-035.xml``), whose commencement is left to the King and has no decision in
the archive; the law, its markup and its payload here are synthetic. The insertion creates
nothing while its day is unknown, so the state does not hold § 14-26. Before 7c that made it
an act-level problem (#1243). Now the section stands in the state, unresolved and without text,
provided the insertion is one provision that nothing else reaches through it.
"""

from datetime import date

import pytest

from lovspor.legaltime.commencement import Event, Timing, baseline_timing
from lovspor.legaltime.document import Document, parse_document
from lovspor.legaltime.instructions import interpret
from lovspor.legaltime.localized import localize
from lovspor.legaltime.replay import ReplayState, replay
from tests.unit.test_legaltime_935_inherited_chapter import _future, _p
from tests.unit.test_legaltime_baseline import ACT, _act

LAW = "lov/2026-06-19-35"
AT = date(2026, 11, 6)
INTRO = "I lov 18. juni 2021 nr. 97 om barnevern gjøres følgende endringer:"
UNKNOWN = Timing(status="unresolved", reason="commencement sentence outside the grammar")


def _new(key: str) -> str:
    return f'<article class="defaultP">Ny § {key} skal lyde:</article>{_article(key)}'


def _article(key: str) -> str:
    return (
        f'<article class="futureLegalArticle" data-name="§{key}">'
        f'<h3 class="futureLegalArticleHeader"><span class="futureLegalArticleValue">§ {key}'
        '</span>. Ny</h3><article class="legalP">Syntetisk.</article></article>'
    )


def _law(*instructions: str) -> Document:
    body = "".join(instructions) or _new("14-26")
    xml = (
        f'<html><body><header><dl><dd class="refid">{LAW}</dd>'
        '<dd class="dateInForce">Kongen bestemmer</dd>'
        '<dd class="dateOfPublication">2026-06-19 12:00</dd>'
        '<dd class="title">Lov om endringer i barnevernsloven</dd>'
        f'<dd class="changesToDocuments"><ul><li>{ACT}</li></ul></dd></dl></header><main>'
        f'<section class="section"><h2>I</h2><article class="defaultP">{INTRO}</article>{body}'
        "</section></main></body></html>"
    )
    return parse_document(xml.encode(), "lti/2026/nl-20260619-035.xml")


def _events(law: Document, timing: Timing = UNKNOWN, act: str | None = ACT) -> list[Event]:
    return [
        Event(sequence=i, law=LAW, member=law.member, timing=timing, published_at=None,
              operation=op.model_copy(update={"act": act}))
        for i, op in enumerate(interpret(law).operations)
    ]  # fmt: skip


def _state(events: list[Event], at: date = AT) -> ReplayState:
    base = _act(date_in_force="2022-01-01")
    return localize(replay(base, baseline_timing(base, ()), events, at), events)


def _status(state: ReplayState) -> dict[str, str]:
    return {p.key: p.status for p in state.provisions}


def test_the_new_provision_is_unresolved_and_the_act_is_not_blanketed() -> None:
    state = _state(_events(_law()))
    assert state.act_level_problems == ()
    assert _status(state) == {"§2-1": "replayed", "§14-26": "unresolved", "§15-7": "replayed"}
    (new,) = [p for p in state.provisions if p.key == "§14-26"]
    assert new.ledd == () and new.heading == ""  # its text is never served as the state
    (problem,) = new.problems
    assert problem.endswith("target §14-26 not in the state, commencement " + UNKNOWN.reason)


def test_a_pending_insertion_is_listed_and_creates_nothing_as_before() -> None:
    state = _state(_events(_law(), Timing(status="pending")))
    assert state.act_level_problems == () and "§14-26" not in _status(state)


@pytest.mark.parametrize(
    "second",
    [
        '<article class="defaultP">§ 14-26 andre ledd oppheves.</article>',  # a second target
        '<article class="defaultP">§ 14-26 blir § 14-27.</article>',  # a renumbering
        _new("14-26"),  # the same section inserted twice
    ],
)
def test_another_operation_reaching_the_new_provision_keeps_the_blanket(second: str) -> None:
    state = _state(_events(_law(_new("14-26"), second)))
    assert any("§14-26 not in the state" in p for p in state.act_level_problems)
    assert "§14-26" not in _status(state)


def test_an_operation_of_unnamed_target_in_effect_keeps_the_blanket() -> None:
    unread = '<article class="defaultP">Kapittel 14 skal få en ny ordning.</article>'
    events = _events(_law(_new("14-26"), unread))
    assert [bool(e.operation.address.section) for e in events] == [True, False]
    assert any("§14-26 not in the state" in p for p in _state(events).act_level_problems)


def test_an_operation_of_unnamed_target_dated_after_d_does_not() -> None:
    unread = '<article class="defaultP">Kapittel 14 skal få en ny ordning.</article>'
    later = Timing(status="dated", effective=date(2027, 1, 1))
    first, second = _events(_law(_new("14-26"), unread))
    state = _state([first, second.model_copy(update={"timing": later})])
    assert state.act_level_problems == () and _status(state)["§14-26"] == "unresolved"


@pytest.mark.parametrize(
    ("effective", "localized"),
    [(date(2026, 11, 5), False), (AT, False), (date(2026, 11, 7), True)],
)
def test_another_target_counts_through_its_effective_day(effective: date, localized: bool) -> None:
    second_instruction = '<article class="defaultP">§ 14-26 andre ledd oppheves.</article>'
    first, second = _events(_law(_new("14-26"), second_instruction))
    second = second.model_copy(update={"timing": Timing(status="dated", effective=effective)})
    state = _state([first, second])
    assert ("§14-26" in _status(state)) is localized
    assert any("target §14-26 not in the state" in p for p in state.act_level_problems) is (
        not localized
    )


@pytest.mark.parametrize("field", ["destination", "locations"])
def test_another_operation_reaching_the_label_indirectly_keeps_the_blanket(field: str) -> None:
    other = '<article class="defaultP">§ 15-7 andre ledd oppheves.</article>'
    first, second = _events(_law(_new("14-26"), other))
    value = "§14-26" if field == "destination" else "§ 15-7, § 14-26 andre ledd"
    second = second.model_copy(
        update={"operation": second.operation.model_copy(update={field: value})}
    )
    state = _state([first, second])
    assert "§14-26" not in _status(state)
    assert any("target §14-26 not in the state" in p for p in state.act_level_problems)


def test_two_new_provisions_each_stand_apart() -> None:
    state = _state(_events(_law(_new("14-26"), _new("14-27"))))
    assert state.act_level_problems == ()
    assert _status(state)["§14-26"] == _status(state)["§14-27"] == "unresolved"


def test_an_insertion_from_a_new_chapter_keeps_the_blanket() -> None:
    events = _events(
        _law(_p("Nytt kapittel 14 A skal lyde:"), _future("§14A-1"), _future("§14A-2"))
    )
    assert [e.operation.stated is not None for e in events] == [True, True]
    assert len(_state(events).act_level_problems) == 2


def test_an_operation_of_unknown_act_keeps_the_blanket() -> None:
    state = _state(_events(_law(), act=None))
    assert len(state.act_level_problems) == 1


def test_a_refused_insertion_keeps_the_blanket() -> None:
    events = [
        e.model_copy(update={"operation": e.operation.model_copy(update={"refusal": "read wrong"})})
        for e in _events(_law())
    ]
    assert len(_state(events).act_level_problems) >= 1


def test_a_state_before_the_act_is_in_force_is_unchanged() -> None:
    state = _state(_events(_law()), date(2021, 1, 1))
    assert state.status == "not_yet_in_force" and state.provisions == ()
