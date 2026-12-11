"""#1265: an unsupported instruction that names its section or chapter marks that provision.

An instruction outside the grammar becomes ``unsupported`` with an empty address, so the replay
files it at act level only and the provision it names reads ``replayed`` with no problems
(barnevernsloven at 2026-11-06: ``§ 12-7 andre og nytt tredje ledd skal lyde:``, ``Kapittel 10
skal lyde:``, ``§ 16-3 fjerde ledd bokstav c og d skal lyde:``, ``Overskriften til kapittel 5
skal lyde:``). The act-level problem stays (ADR-0020 D7); the named provisions now also carry
the operation's problem, in addition, never instead. Marking more provisions than the sentence
means only adds problems, so every § label in the sentence and every provision of a named
chapter is marked.

Sentence shapes are those of the pinned members; markup and legal text are synthetic.
"""

from datetime import date
from pathlib import Path

import pytest

from lovspor.legaltime import replay, run
from lovspor.legaltime.baseline import Commencement, UnitTiming
from lovspor.legaltime.commencement import Timing
from lovspor.legaltime.document import Document, parse_document
from lovspor.legaltime.instructions import Operation, interpret
from lovspor.legaltime.replay import Event, ProvisionState, ReplayState
from lovspor.legaltime.units import Unit

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "legaltime"
ENACTED = Timing(status="dated", effective=date(2021, 1, 1))
DATED = Timing(status="dated", effective=date(2022, 1, 1))
UNRESOLVED = Timing(status="unresolved", reason="commencement sentence outside the grammar")
PENDING = Timing(status="pending", reason="commencement delegated to the King")
LAW = "lov/2021-06-01-7"
INTRO = "I lov 14. juni 2019 nr. 99 om prøving gjøres følgende endringer:"


def _ops(sentence: str) -> tuple[Operation, ...]:
    body = (
        f'<html><body><header><dl><dd class="refid">{LAW}</dd></dl></header><main>'
        f'<section class="section"><h2>I</h2><article class="defaultP">{INTRO}</article>'
        f'<article class="defaultP">{sentence}</article>'
        '<article class="legalP">Ny tekst.</article></section></main></body></html>'
    )
    return interpret(parse_document(body.encode(), "lti/2021/x.xml")).operations


def _baseline() -> Document:
    return parse_document((FIXTURES / "enacting.xml").read_bytes(), "lti/x/enacting.xml")


def _state(sentence: str, timing: Timing = DATED) -> ReplayState:
    ops = _ops(sentence)
    assert [op.kind for op in ops] == ["unsupported"]
    events = [
        Event(sequence=i, law=LAW, member="m", operation=op, timing=timing, published_at=None)
        for i, op in enumerate(ops)
    ]
    return replay.replay(_baseline(), ENACTED, events, date(2023, 1, 1))


def _provision(state: ReplayState, key: str) -> ProvisionState:
    return next(p for p in state.provisions if p.key == key)


def _marked(state: ReplayState) -> list[str]:
    return [p.key for p in state.provisions if any("unsupported" in x for x in p.problems)]


@pytest.mark.parametrize(
    ("sentence", "marked"),
    [
        # lov/2025-06-20-39 I:140.0: § 12-7 andre og nytt tredje ledd
        ("§ 1 første og nytt annet ledd skal lyde:", ["§1"]),
        # lov/2025-06-20-39 I:193.0: § 16-3 fjerde ledd bokstav c og d
        ("§ 2 første ledd bokstav c og d skal lyde:", ["§2"]),
        # lov/2025-06-20-39 I:106.0: Kapittel 10 skal lyde
        ("Kapittel 2 skal lyde:", ["§3", "§4"]),
        # lov/2025-12-22-115 IV:5.0: Overskriften til kapittel 5
        ("Overskriften til kapittel 1 skal lyde:", ["§1", "§2"]),
        # lov/2025-06-20-39 I:53.0: Kapittel 6 overskriften
        ("Kapittel 2 overskriften skal lyde:", ["§3", "§4"]),
    ],
    ids=["section-ledd", "section-bokstav", "chapter", "chapter-heading", "chapter-heading-after"],
)
def test_a_dated_unsupported_sentence_marks_what_it_names_and_the_act(
    sentence: str, marked: list[str]
) -> None:
    state = _state(sentence)
    assert _marked(state) == marked
    op = _ops(sentence)[0]
    assert any(problem.startswith(f"{op.id}: unsupported") for problem in state.act_level_problems)
    for key in marked:
        assert _provision(state, key).status == "unresolved"


def test_an_unresolved_unsupported_sentence_marks_its_section_and_the_act() -> None:
    sentence = "§ 1 første og nytt annet ledd skal lyde:"
    state = _state(sentence, UNRESOLVED)
    op = _ops(sentence)[0]
    assert f"{op.id}: commencement {UNRESOLVED.reason}" in _provision(state, "§1").problems
    assert any(
        problem.startswith(f"{op.id}: target unknown") for problem in state.act_level_problems
    )


def test_a_sentence_naming_nothing_stays_act_level_only() -> None:
    state = _state("Lovens tittel skal lyde:")
    assert _marked(state) == []
    assert any("unsupported" in problem for problem in state.act_level_problems)


def test_a_section_not_in_the_state_marks_nothing() -> None:
    assert _marked(_state("§ 9 første og nytt annet ledd skal lyde:")) == []


def test_the_text_is_never_changed() -> None:
    before = [p.ledd for p in _state("Lovens tittel skal lyde:").provisions]
    after = [p.ledd for p in _state("Kapittel 1 skal lyde:").provisions]
    assert before == after


def test_the_replay_version_moves() -> None:
    assert run.REPLAY_VERSION == "legaltime-replay-35"


def test_a_named_section_not_yet_in_force_keeps_the_act_level_problem() -> None:
    """The unit gate would withhold the operation and drop its act-level problem: not here."""
    later = UnitTiming(
        unit=Unit(section="§1"), timing=Timing(status="dated", effective=date(2030, 1, 1))
    )
    commencement = Commencement(default=ENACTED, units=(later,))
    sentence = "§ 1 første og nytt annet ledd skal lyde:"
    (op,) = _ops(sentence)
    event = Event(sequence=0, law=LAW, member="m", operation=op, timing=DATED, published_at=None)
    state = replay.replay(_baseline(), commencement, [event], date(2023, 1, 1))
    assert op.id not in state.withheld
    assert any(problem.startswith(f"{op.id}: unsupported") for problem in state.act_level_problems)


def test_a_provision_outside_any_chapter_is_not_in_a_named_chapter() -> None:
    loose = (
        '<article class="legalArticle" data-name="§5" id="paragraf-5">'
        '<h4 class="legalArticleHeader"><span class="legalArticleValue">§ 5</span>.</h4>'
        '<article class="legalP" id="paragraf-5-ledd-1">'
        "Løs paragraf.</article></article></main>"
    )
    enacting = (FIXTURES / "enacting.xml").read_bytes().replace(b"</main>", loose.encode(), 1)
    baseline = parse_document(enacting, "lti/x/enacting.xml")
    assert [p.chapter for p in baseline.provisions if p.key == "§5"] == [None]
    (op,) = _ops("Kapittel 1 skal lyde:")
    event = Event(sequence=0, law=LAW, member="m", operation=op, timing=DATED, published_at=None)
    state = replay.replay(baseline, ENACTED, [event], date(2023, 1, 1))
    assert _marked(state) == ["§1", "§2"]
