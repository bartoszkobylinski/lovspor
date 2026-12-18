"""ADR-0020 7b: an unresolved commencement proven to come later than D does not block D.

``LATER`` and ``LATEST`` are verbatim in shape from FOR-2025-12-19-2711 (pinned archive member
``lti/2025/sf-20251219-2711.xml``), the partial commencement of lov 20. juni 2025 nr. 39; the
law, its markup and its payload are synthetic. A new section is inserted in part I, which the
decision dates 1 January 2026 except "nytt kapittel 9 A", dated 1 January 2027. Whether the new
section stands in chapter 9 A is not read, so its date is one of the two and the operation stays
unresolved. Both dates are later than 2023, so it cannot be in effect then.

The rule holds only when every instrument citing the law is read and dates nothing on or before
its own publication; otherwise the refusal stands.
"""

from datetime import date

import pytest

from lovspor.legaltime.commencement import (
    Decisions,
    Event,
    Timing,
    baseline_timing,
    resolve_timings,
)
from lovspor.legaltime.document import Document, parse_document
from lovspor.legaltime.instructions import interpret
from lovspor.legaltime.later import floor, floored
from lovspor.legaltime.replay import replay
from lovspor.legaltime.scopes import UNPLACED
from tests.unit.test_legaltime_baseline import ACT, _act, _decision

LAW = "lov/2025-06-20-39"
TITLE = "Delt ikraftsetting av lov 20. juni 2025 nr. 39 om endringer i barnevernsloven mv."
LATER = (
    "Følgende trer i kraft 1. januar 2026: Endringsloven del I (barnevernsloven) med unntak av "
    "nytt kapittel 9 A."
)
LATEST = (
    "Følgende trer i kraft 1. januar 2027: Endringsloven del I (barnevernsloven) nytt kapittel 9 A."
)
UNDATED = "Følgende trer i kraft når Kongen bestemmer: Endringsloven del I nytt kapittel 9 A."
CONFUSED = "Loven trer i kraft 1. mars 2026, men 2. mars 2026."
FLOOR = date(2026, 1, 1)
CLAUSE = "Loven gjelder fra den tid Kongen bestemmer."
INTRO = "I lov 18. juni 2021 nr. 97 om barnevern gjøres følgende endringer:"
NEW = (
    '<article class="futureLegalArticle" data-name="§5-12"><h3 class="futureLegalArticleHeader">'
    '<span class="futureLegalArticleValue">§ 5-12</span>. Ny</h3>'
    '<article class="legalP">Syntetisk.</article></article>'
)


def _law(clause: str = CLAUSE, header: str = "Kongen bestemmer") -> Document:
    part_i = (
        f'<article class="defaultP">{INTRO}</article>'
        f'<article class="defaultP">Ny § 5-12 skal lyde:</article>{NEW}'
        '<article class="defaultP">§ 15-7 tredje ledd skal lyde:</article>'
        '<article class="legalP">Syntetisk tre.</article>'
    )
    xml = (
        f'<html><body><header><dl><dd class="refid">{LAW}</dd>'
        f'<dd class="dateInForce">{header}</dd>'
        '<dd class="dateOfPublication">2025-06-20 15:00</dd>'
        '<dd class="title">Lov om endringer i barnevernsloven mv.</dd>'
        f'<dd class="changesToDocuments"><ul><li>{ACT}</li></ul></dd></dl></header><main>'
        f'<section class="section"><h2>I</h2>{part_i}</section>'
        f'<section class="section"><h2>II</h2><article class="legalP">{clause}</article></section>'
        "</main></body></html>"
    )
    return parse_document(xml.encode(), "lti/2025/nl-20250620-039.xml")


def _split(body: str = f"{LATER} {LATEST}", published: str = "2025-12-19 14:00") -> Document:
    return _decision("forskrift/2025-12-19-2711", TITLE, "2026-01-01, 2027-01-01", body, published)


def _timings(law: Document, *decisions: Document) -> dict[str, Timing]:
    reading = interpret(law)
    context = Decisions(documents=decisions or (_split(),))
    timings = resolve_timings(law, reading.clauses, reading.operations, context)
    return floored(law, (reading.clauses, reading.operations), context, timings)


def _new(timings: dict[str, Timing]) -> Timing:
    (timing,) = [t for op_id, t in timings.items() if op_id.endswith(":1.0")]
    return timing


def _events(law: Document, timings: dict[str, Timing]) -> list[Event]:
    return [
        Event(sequence=i, law=LAW, member=law.member, operation=op, timing=timings[op.id],
              published_at=law.header.published_at)
        for i, op in enumerate(interpret(law).operations)
    ]  # fmt: skip


def _at(at: date, timings: dict[str, Timing] | None = None) -> tuple[tuple[str, ...], ...]:
    law = _law()
    base = _act(date_in_force="2022-01-01")
    state = replay(base, baseline_timing(base, ()), _events(law, timings or _timings(law)), at)
    unresolved = tuple(op for op, _ in state.unresolved)
    return state.future, unresolved, state.act_level_problems


def test_the_insertion_is_unresolved_with_every_date_it_may_take_later() -> None:
    timing = _new(_timings(_law()))
    assert (timing.status, timing.reason, timing.not_before) == ("unresolved", UNPLACED, FLOOR)


def test_before_the_earliest_date_it_is_future_and_blocks_nothing() -> None:
    future, unresolved, problems = _at(date(2023, 1, 1))
    assert len(future) == 2  # the insertion, and § 15-7 dated 2026-01-01
    assert unresolved == problems == ()


@pytest.mark.parametrize("at", [FLOOR, date(2026, 6, 30), date(2027, 1, 1)])
def test_from_the_earliest_date_on_it_is_unresolved_as_before(at: date) -> None:
    _, unresolved, problems = _at(at)
    assert len(unresolved) == 1
    assert len(problems) == 1 and "§5-12 not in the state" in problems[0]


def test_the_timing_without_a_floor_blocks_every_date() -> None:
    timings = {k: t.model_copy(update={"not_before": None}) for k, t in _timings(_law()).items()}
    _, unresolved, problems = _at(date(2023, 1, 1), timings)
    assert len(unresolved) == 1 and len(problems) == 1


def test_an_earlier_date_in_the_law_s_own_clause_is_the_floor() -> None:
    law = _law("Loven trer i kraft straks.", header="2025-06-20")
    assert _new(_timings(law)).not_before == date(2025, 6, 20)


@pytest.mark.parametrize(
    ("body", "published"),
    [
        (f"{LATER} {LATEST}", "2026-02-01 12:00"),  # a date before the decision's own publication
        (f"{LATER} {UNDATED}", "2025-12-19 14:00"),  # one scope's date is not read
    ],
)
def test_a_retroactive_or_unread_date_leaves_no_floor(body: str, published: str) -> None:
    assert _new(_timings(_law(), _split(body, published))).not_before is None


def test_an_unreadable_instrument_among_those_citing_the_law_leaves_no_floor() -> None:
    other = _decision("forskrift/2026-03-01-1", TITLE, "2026-03-01", CONFUSED, "2026-02-20 12:00")
    assert _new(_timings(_law(), _split(), other)).not_before is None


def test_only_the_placement_refusal_gets_a_floor() -> None:
    timings = _timings(_law())
    assert [t.not_before for k, t in timings.items() if not k.endswith(":1.0")] == [None]


def test_a_conditional_citing_decision_prevents_a_floor() -> None:
    law = _law()
    reading = interpret(law)
    conditional = _decision(
        "forskrift/2025-12-20-2",
        TITLE,
        "Når personvernforordningen trer i kraft",
        "Loven trer i kraft når personvernforordningen trer i kraft.",
        "2025-12-20 12:00",
    )
    assert (
        floor(law, (reading.clauses, reading.operations), Decisions(documents=(_split(),))) == FLOOR
    )
    assert (
        floor(
            law, (reading.clauses, reading.operations), Decisions(documents=(_split(), conditional))
        )
        is None
    )


def test_a_citing_decision_without_publication_date_prevents_a_floor() -> None:
    law = _law()
    reading = interpret(law)
    decision = _split(published="")
    assert decision.header.published_at is None
    assert (
        floor(law, (reading.clauses, reading.operations), Decisions(documents=(decision,))) is None
    )


def test_a_decision_published_on_its_earliest_stated_day_can_prove_the_floor() -> None:
    assert _new(_timings(_law(), _split(published="2026-01-01 12:00"))).not_before == FLOOR


def test_an_unrelated_unreadable_decision_does_not_prevent_the_floor() -> None:
    unrelated = _decision(
        "forskrift/2026-03-01-1",
        "Ikraftsetting av lov 1. januar 2020 nr. 1",
        "2026-03-01",
        CONFUSED,
        "2026-02-20 12:00",
    )
    assert _new(_timings(_law(), _split(), unrelated)).not_before == FLOOR
