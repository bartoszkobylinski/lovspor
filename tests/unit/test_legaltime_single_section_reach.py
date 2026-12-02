"""Owner ruling 2026-12-01 (#861): one unsupported instruction naming exactly one section.

Recorded at https://github.com/bartoszkobylinski/lovspor/issues/861#issuecomment-7304526367,
item 2. An ``unsupported`` operation, attributed to its act by the existing proof path, whose
instruction names exactly one section of that act and cannot change the act's structure reaches
only that section: the section is ``unresolved`` in every state the operation could affect,
instead of an act-level problem. Everything else keeps ADR-0020 Decision 7's act-level blanket;
the general per-operation reach sets (lovspor-notebook #173) stay gated.

The motivating operation is barnevernsloven ``lov/2022-06-17-45#2:II:22.0`` in member
``lti/2022/nl-20220617-045.xml`` (sha256
``787431d145fd54f707f4bf4cc66568436caf56e9ebcd88b7aaa2464f71d0eef7``) of the 2001-2025 archive
pinned 2026-12-01 (``1cacb4bf…``), verbatim: "I § 18-2 nr. 16 skal endringen i lov 29. april
2005 nr. 20 om innkreving av underholdsbidrag mv. § 5 annet ledd annet punktum lyde:".
"""

from datetime import date, datetime
from pathlib import Path

import pytest

from lovspor.legaltime import replay, verify
from lovspor.legaltime.commencement import Timing
from lovspor.legaltime.document import Document, parse_document
from lovspor.legaltime.instructions import Address, Operation
from lovspor.legaltime.reach import single_section
from lovspor.legaltime.replay import Event, ReplayState
from lovspor.legaltime.verify import PROVEN

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "legaltime"
ACT = "lov/2019-06-14-99"
BARNEVERNSLOVEN = "lov/2021-06-18-97"
ENACTED = Timing(status="dated", effective=date(2021, 1, 1))
AT = date(2023, 1, 1)
DATED = Timing(status="dated", effective=date(2022, 1, 1), known_from=date(2022, 1, 1))
UNRESOLVED = Timing(
    status="unresolved", reason="commencement sentence outside the grammar",
    known_from=date(2022, 6, 1),
)  # fmt: skip
VERBATIM = (
    "I § 18-2 nr. 16 skal endringen i lov 29. april 2005 nr. 20 om innkreving av "
    "underholdsbidrag mv. § 5 annet ledd annet punktum lyde:"
)
ON_SECTION_2 = VERBATIM.replace("§ 18-2", "§ 2")


def _load(name: str) -> Document:
    return parse_document((FIXTURES / name).read_bytes(), f"lti/x/{name}")


def _op(instruction: str, act: str | None = ACT) -> Operation:
    return Operation(
        id="x#I:0.0", kind="unsupported", act=act, address=Address(), instruction=instruction,
        part="I",
    )  # fmt: skip


def _event(op: Operation, timing: Timing = DATED) -> Event:
    return Event(
        sequence=0, law="lov/2022-01-01-1", member="lti/2022/nl-20220101-001.xml", operation=op,
        timing=timing, published_at=datetime(2022, 1, 1, 12, 0),
    )  # fmt: skip


def _state(*events: Event, at: date = AT) -> ReplayState:
    return replay.replay(_load("enacting.xml"), ENACTED, list(events), at)


def _proven(state: ReplayState) -> set[str]:
    verification = verify.verify(state, _load("consolidated.xml"))
    return {s.key for s in verification.sections if s.verdict in PROVEN}


def _section(state: ReplayState, key: str) -> replay.ProvisionState:
    return next(p for p in state.provisions if p.key == key)


# --- the instruction: which section, if any, it reaches --------------------------------------


def test_the_verbatim_barnevernsloven_intro_reaches_section_18_2_only() -> None:
    assert single_section(_op(VERBATIM, act=BARNEVERNSLOVEN)) == "§18-2"


@pytest.mark.parametrize(
    ("instruction", "key"),
    [
        ("§ 2 første ledd bokstav c og d skal lyde:", "§2"),  # items, not sections
        ("§ 2 nr. 11, 12 og nytt nr. 13 lyde:", "§2"),  # items, not sections
        ("§ 2 tredje ledd nr. 2 skal falle bort.", "§2"),  # a sub-unit falls away
        ("§ 4-2 endres slik:", "§4-2"),  # friskolelova #0:I:21.0, a header
        ("I § 15-11 gjøres følgende endringer:", "§15-11"),  # arbeidsmiljøloven, a header
    ],
)
def test_sub_units_and_headers_stay_within_their_section(instruction: str, key: str) -> None:
    assert single_section(_op(instruction)) == key


def test_a_plain_single_section_intro_reaches_that_section() -> None:
    assert single_section(_op("I § 2 tredje ledd skal ordet «x» erstattes med «y»:")) == "§2"


@pytest.mark.parametrize(
    "instruction",
    [
        "I § 2 og § 3 skal endringen i lov 29. april 2005 nr. 20 § 5 lyde:",  # two sections
        "I §§ 2 og 3 skal endringen i lov 29. april 2005 nr. 20 § 5 lyde:",  # two sections
        "I § 2 og 3 skal endringen lyde:",  # two sections, one §
        "§§ 2 til 4 skal lyde:",  # range
        "I § 2 til § 4 skal endringen lyde:",  # range
        "Ny § 2 a og endringen i § 2 nr. 3 skal lyde:",  # creates a section
        "I § 2 skal nytt kapittel 3 lyde:",  # creates a chapter
        "§ 2 blir § 3 og skal lyde:",  # renumbers
        "§ 2 blir ny § 2 a:",  # renumbers
        "Nåværende § 2 nr. 3 skal lyde:",  # renumbering cue
        "§ 2 flyttes til kapittel 2:",  # moves
        "§ 2 oppheves og erstattes slik:",  # repeals the whole section
        "I kapittel 1 skal § 2 nr. 3 lyde:",  # names a chapter
        "Overskriften til kapittel 1 og § 2 skal lyde:",  # a chapter heading
        "I annen del skal § 2 nr. 3 lyde:",  # names a part
        "I § 2 og i loven for øvrig skal ordet lyde:",  # the whole act
        "I § 2 skal henvisningen til lov 14. juni 2019 nr. 99 § 3 lyde:",  # its own act again
        "I § 2 skal endringen i lov 29. april 2005 nr. 20 § 5 og § 6 lyde:",  # tail lists several
        "Endringen i lov 29. april 2005 nr. 20 § 5 skal lyde:",  # names no section of this act
        "Endringen i § 2 skal lyde:",  # the section is not the head of the intro
        "I § 2-A1 tredje ledd første punktum skal lyde:",  # an annex key, not § 2
        "§ 2 fjerde ledd nåverande sjette punktum blir sjuande punktum.",  # renumbering cue
        "§ 2.",  # a payload fragment (a heading's label), not an instruction
        "§ 2 blir omnummerert.",  # renumbers
        "§ 2 skal falle bort.",  # repeals the whole section
        "§ 2 faller bort.",  # repeals the whole section
        "§ 2-1 \u2013 2-3 skal lyde:",  # en-dash range
        "§ 2-1 - 2-3 skal lyde:",  # hyphen range
        "§ 2\u20133 skal lyde:",  # en-dash range without spaces
        "§ 2 a og b skal lyde:",  # two lettered sections
        "§ 2, 3 skal lyde:",  # comma-separated sections
        "§ 4-2 andre ledd blir § 6A-4 første ledd.",  # friskolelova #0:I:22.0, child of a header
        "Siste punktum blir § 6A-5.",  # friskolelova #0:I:26.0, child of a header
    ],
)
def test_an_instruction_outside_the_rule_reaches_no_single_section(instruction: str) -> None:
    assert single_section(_op(instruction)) is None


def test_an_unattributed_operation_reaches_no_single_section() -> None:
    assert single_section(_op(ON_SECTION_2, act=None)) is None


def test_a_supported_operation_is_not_read_by_the_rule() -> None:
    op = _op(ON_SECTION_2).model_copy(update={"kind": "replace_section"})
    assert single_section(op) is None


# --- the replay: the section, not the act ----------------------------------------------------


def test_the_baseline_proves_section_2_so_the_reach_is_observable() -> None:
    assert "§2" in _proven(_state())


def test_a_dated_single_section_instruction_unsettles_only_its_section() -> None:
    state = _state(_event(_op(ON_SECTION_2)))
    assert state.act_level_problems == ()
    assert _section(state, "§2").status == "unresolved"
    assert _section(state, "§2").problems == (
        f"x#I:0.0: unsupported instruction: {ON_SECTION_2[:80]}",
    )
    assert state.unresolved == (("x#I:0.0", f"unsupported instruction: {ON_SECTION_2[:80]}"),)
    proven = _proven(state)
    assert "§2" not in proven
    assert proven == _proven(_state()) - {"§2"}


def test_an_undated_single_section_instruction_unsettles_its_section_in_every_state() -> None:
    event = _event(_op(ON_SECTION_2), UNRESOLVED)
    for at in (date(2021, 1, 1), date(2022, 5, 31), AT):
        state = _state(event, at=at)
        assert state.act_level_problems == ()
        assert _section(state, "§2").problems == (
            "x#I:0.0: commencement commencement sentence outside the grammar",
        )
        assert "§2" not in _proven(state)


def test_a_future_single_section_instruction_is_listed_and_settles_nothing() -> None:
    later = Timing(status="dated", effective=date(2024, 1, 1), known_from=date(2022, 1, 1))
    state = _state(_event(_op(ON_SECTION_2), later))
    assert state.future == ("x#I:0.0",)
    assert _proven(state) == _proven(_state())


@pytest.mark.parametrize("timing", [DATED, UNRESOLVED])
def test_a_section_not_in_the_act_keeps_the_act_level_blanket(timing: Timing) -> None:
    state = _state(_event(_op(ON_SECTION_2.replace("§ 2", "§ 9")), timing))
    assert len(state.act_level_problems) == 1
    assert state.act_level_problems[0].startswith("x#I:0.0: ")
    assert _proven(state) == set()


@pytest.mark.parametrize(
    "instruction",
    [
        "I § 2 og § 3 skal endringen i lov 29. april 2005 nr. 20 § 5 lyde:",
        "§§ 2 til 3 skal lyde:",
        "Ny § 2 a og endringen i § 2 nr. 3 skal lyde:",
        "§ 2 blir § 3 og skal lyde:",
        "I kapittel 1 skal § 2 nr. 3 lyde:",
    ],
)
@pytest.mark.parametrize("timing", [DATED, UNRESOLVED])
def test_a_refused_instruction_keeps_the_act_level_blanket(
    instruction: str, timing: Timing
) -> None:
    state = _state(_event(_op(instruction), timing))
    assert len(state.act_level_problems) == 1
    assert _proven(state) == set()


def test_an_unattributed_single_section_instruction_stays_an_act_level_problem() -> None:
    state = _state(_event(_op(ON_SECTION_2, act=None)))
    assert state.act_level_problems == (
        "x#I:0.0: unattributed operation, act unknown (lti/2022/nl-20220101-001.xml)",
    )
    assert _section(state, "§2").problems == ()
    assert _proven(state) == set()


def test_pending_single_section_instruction_is_recorded_only_on_its_section() -> None:
    pending = Timing(status="pending", reason="delegated commencement")
    state = _state(_event(_op(ON_SECTION_2), pending))
    assert state.pending == ("x#I:0.0",)
    assert state.act_level_problems == ()
    assert _section(state, "§2").pending == ("x#I:0.0",)
    assert _section(state, "§2").problems == ()
    assert _proven(state) == _proven(_state())


@pytest.mark.parametrize(
    ("at", "has_act_problem"),
    [(date(2022, 5, 31), False), (date(2022, 6, 1), True)],
)
def test_unresolved_absent_section_becomes_an_act_problem_when_known(
    at: date, has_act_problem: bool
) -> None:
    state = _state(_event(_op(ON_SECTION_2.replace("§ 2", "§ 9")), UNRESOLVED), at=at)
    assert bool(state.act_level_problems) is has_act_problem
    assert state.unresolved == (("x#I:0.0", "commencement sentence outside the grammar"),)
    if has_act_problem:
        assert state.act_level_problems == (
            "x#I:0.0: target unknown, commencement commencement sentence outside the grammar",
        )
        assert _proven(state) == set()
    else:
        assert _proven(state) == _proven(_state(at=at))
