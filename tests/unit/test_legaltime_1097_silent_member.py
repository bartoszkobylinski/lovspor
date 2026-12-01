"""#1097: a member that lists the act and is read for nothing keeps the act unproven (ADR-0020 D7).

``lov/2022-06-10-39`` (pinned ``lti/2022/nl-20220610-039.xml``) part II reads, in one ledd: "I
følgende lover skal «friskolelova» erstattes med «privatskolelova», … : lov 17. juli 1992 nr.
100 om barneverntjenester (barnevernloven) … lov 18. juni 2021 nr. 97 om barnevern
(barnevernsloven) …". Its header lists barnevernsloven as amended. Until #1097 the member gave
barnevernsloven no operation and no act-level problem, so §§ 13-2 and 15-8 kept "friskolelova"
after 2022-06-15 and nothing marked them.

The replacement itself is not applied: a replacement naming no section is new semantics awaiting
an owner ruling. The instruction is an act-level problem of every state from the member's
publication on, with member, refid and the digest of the sentence read. A member that lists the
act and yields no operation for it in any other shape is the same D7 hole and gets the same
treatment. The markup is synthetic; the sentence shape is the archive's.
"""

from datetime import date
from hashlib import sha256

import pytest

from lovspor.legaltime import silence, verify
from lovspor.legaltime.archive import Evidence
from lovspor.legaltime.document import Document
from lovspor.legaltime.run import build_report, events_for, state_at, unattributed_for
from lovspor.legaltime.silence import GLOBAL_REPLACEMENT, SILENT
from lovspor.legaltime.verify import PROVEN
from tests.unit.test_legaltime_893_nested_timing import _act, _doc, _header, _p, _part

ACT = "lov/2021-06-18-97"  # barnevernsloven
OTHER = "lov/2003-07-04-84"  # friskolelova, amended directly in part I
AMENDER = "lov/2022-06-10-39"
MEMBER = "lti/2022/nl-20220610-039.xml"
PUBLISHED = date(2022, 6, 10)
REPLACEMENT = (
    "I følgende lover skal «friskolelova» erstattes med «privatskolelova», «friskolelovas» med "
    "«privatskolelovas» og «friskolar» med «skolar godkjent etter privatskolelova»: lov 17. juli "
    "1992 nr. 100 om barneverntjenester (barnevernloven) lov 18. juni 2021 nr. 97 om barnevern "
    "(barnevernsloven) lov 11. juni 2021 nr. 79 om offentlige organers ansvar for bruk av tolk mv. "
    "(tolkeloven)"
)
NOT_LISTED = REPLACEMENT.replace("lov 18. juni 2021 nr. 97 om barnevern (barnevernsloven) ", "")
BASE = _act(
    ACT, "lti/2021/nl-20210618-097.xml", ("§1", "Friskolelova gjeld."), ("§2", "Annan tekst."),
    in_force="2021-07-01",
)  # fmt: skip
DIRECT = (_p("I lov 4. juli 2003 nr. 84 om frittståande skolar gjøres følgende endringer:"),)
DIRECT += (_p("§ 1-1 oppheves."),)
OWN = (_p("I lov 18. juni 2021 nr. 97 om barnevern gjøres følgende endringer:"),)
OWN += (_p("§ 2 oppheves."),)


def _ledd(text: str) -> str:
    return f'<article class="legalP">{text}</article>'


def _amender(*parts: tuple[str, ...], changes: tuple[str, ...] = (OTHER, ACT)) -> Document:
    """AMENDER with the given parts I, II, … and a closing part ``Loven trer i kraft straks.``."""
    labels = ("I", "II", "III", "IV")[: len(parts) + 1]
    closing = (_p("Loven trer i kraft straks."),)
    body = "".join(_part(n, *nodes) for n, nodes in zip(labels, (*parts, closing), strict=True))
    title = "Lov om endringer i friskolelova"
    return _doc(MEMBER, _header(AMENDER, "2022-06-15", "2022-06-10 11:50", title, changes), body)


def _evidence(amender: Document) -> Evidence:
    return Evidence(act=ACT, archives=(), baseline=BASE, amenders=(amender,), decisions=())


def _problems(amender: Document, at: date) -> tuple[str, ...]:
    evidence = _evidence(amender)
    return state_at(evidence, events_for(evidence), at).act_level_problems


REAL = _amender(DIRECT, (_ledd(REPLACEMENT),))
QUOTE = sha256(REPLACEMENT.encode("utf-8")).hexdigest()
EXPECTED = f"{AMENDER}#II:0: {GLOBAL_REPLACEMENT} ({MEMBER}; quote sha256 {QUOTE})"


def _owed(text: str, part: str, node: int, reason: str) -> str:
    digest = sha256(text.encode("utf-8")).hexdigest()
    return f"{AMENDER}#{part}:{node}: {reason} ({MEMBER}; quote sha256 {digest})"


def _global(*parts: tuple[str, ...]) -> tuple[str, ...]:
    """The global-replacement problems of an amender with OWN in part I and ``parts`` after."""
    problems = _problems(_amender(OWN, *parts), date(2022, 7, 1))
    return tuple(p for p in problems if GLOBAL_REPLACEMENT in p)


# --------------------------------------------------------------------------- the defect


def test_the_member_yields_no_operation_for_the_act() -> None:
    """The precondition of the hole: nothing in the member is read as aimed at the act."""
    evidence = _evidence(REAL)
    assert events_for(evidence) == []
    assert unattributed_for(evidence) == []


def test_a_global_replacement_naming_the_act_is_an_act_level_problem() -> None:
    assert _problems(REAL, date(2022, 7, 1)) == (EXPECTED,)
    assert _problems(REAL, date(2026, 3, 1)) == (EXPECTED,)


def test_the_problem_counts_from_the_members_publication() -> None:
    assert _problems(REAL, date(2022, 6, 9)) == ()
    assert _problems(REAL, PUBLISHED) == (EXPECTED,)


def test_the_problem_blankets_every_section_and_reaches_the_report() -> None:
    evidence = _evidence(REAL)
    state = state_at(evidence, events_for(evidence), date(2022, 7, 1))
    verification = verify.verify(state, BASE)
    assert {s.verdict for s in verification.sections}.isdisjoint(PROVEN)
    clean = verify.verify(state.model_copy(update={"act_level_problems": ()}), BASE)
    assert {s.key for s in clean.sections if s.verdict in PROVEN} == {"§1", "§2"}
    report = build_report(evidence, [date(2022, 6, 1), date(2022, 7, 1)], None, [])
    assert [s["act_level_problems"] for s in report["states"]] == [[], [EXPECTED]]


LIST = ": lov 18. juni 2021 nr. 97 om barnevern"


@pytest.mark.parametrize(
    "sentence",
    [
        REPLACEMENT,
        "I følgende lover skal «friskolelova» endres til «privatskolelova»" + LIST,
        "I følgende lover skal ordet «friskolelova» byttes ut med «privatskolelova»" + LIST,
        "I følgjande lover skal «friskolelova» endrast til «privatskolelova»" + LIST,
        "I følgjande lovar vert «friskolelova» endra til «privatskolelova»" + LIST,
        "I følgjande lovar skal «friskolelova» byttast ut med «privatskolelova»" + LIST,
        "I følgende lover skal ordene «friskole» og «friskolar» erstattes med «privatskole» og "
        "«privatskolar»" + LIST,
        "I følgende lover skal «friskolelova» erstattes av «privatskolelova»" + LIST,
        "I følgende lover endres «friskolelova» til «privatskolelova»" + LIST,
        "I følgende lover skal i alle bestemmelser «friskolelova» erstattes med «privatskolelova»"
        + LIST,
        "I følgjande lovar vert «friskolelova» erstatta med «privatskolelova»" + LIST,
        "I følgjande lovar skal «friskolelova» erstatte med «privatskolelova»" + LIST,
    ],
)
def test_close_variants_of_the_shape_are_read(sentence: str) -> None:
    amender = _amender(DIRECT, (_ledd(sentence),))
    expected = _owed(sentence, "II", 0, GLOBAL_REPLACEMENT)
    assert _problems(amender, date(2022, 7, 1)) == (expected,)


def test_the_list_may_follow_in_its_own_nodes() -> None:
    intro = "I følgende lover skal «friskolelova» erstattes med «privatskolelova»:"
    listed = (_ledd(intro), _ledd("lov 18. juni 2021 nr. 97 om barnevern"))
    assert _global(listed) == (_owed(intro, "II", 0, GLOBAL_REPLACEMENT),)


def test_the_list_may_follow_in_the_next_part() -> None:
    intro = "I følgende lover skal «friskolelova» erstattes med «privatskolelova»:"
    listed = (_ledd("lov 18. juni 2021 nr. 97 om barnevern"),)
    assert _global((_ledd(intro),), listed) == (_owed(intro, "II", 0, GLOBAL_REPLACEMENT),)


def test_a_quoted_list_item_is_a_listed_act() -> None:
    sentence = "I følgende lover skal «friskolelova» erstattes med «privatskolelova»: "
    sentence += "«lov 18. juni 2021 nr. 97 om barnevern»"
    assert _global((_ledd(sentence),)) == (_owed(sentence, "II", 0, GLOBAL_REPLACEMENT),)


@pytest.mark.parametrize(
    "sentence",
    [
        "I følgende lover skal «friskolelova» erstattes med «privatskolelova».",  # no list
        "I følgende lover skal «friskolelova» erstattes med «privatskolelova: lov 11. juni 2021 "
        "nr. 79",  # unbalanced quotes
        "I følgende lover skal «friskolelova» erstattes med «privatskolelova»: lov 11. juni 2021 "
        "nr. 79 lov av 18. juni 2021 om barnevern",  # an entry the citation grammar cannot read
    ],
)
def test_a_list_that_cannot_be_read_fails_closed(sentence: str) -> None:
    assert _global((_ledd(sentence),)) == (_owed(sentence, "II", 0, GLOBAL_REPLACEMENT),)


def test_a_replacement_beside_an_operation_for_the_act_is_still_reported() -> None:
    """The member is read for § 2, yet the replacement still reaches the act unread."""
    amender = _amender(OWN, (_ledd(REPLACEMENT),))
    assert [e.operation.kind for e in events_for(_evidence(amender))] == ["repeal_section"]
    assert _problems(amender, date(2022, 7, 1)) == (EXPECTED,)


# --------------------------------------------------------------------------- the general hole


def test_a_member_listing_the_act_with_no_operation_for_it_is_an_act_level_problem() -> None:
    amender = _amender(DIRECT)
    assert _problems(amender, date(2022, 7, 1)) == (f"{AMENDER}: {SILENT} ({MEMBER})",)
    assert _problems(amender, date(2022, 6, 9)) == ()


UNREAD_INTRO = "I lov 18. juni 2021 nr. 97 om barnevern § 1 gjøres følgende endring:"


def test_an_unread_sentence_beside_a_read_one_is_owed() -> None:
    """Partial silence: § 2 is read, the second block naming the act yields nothing."""
    amender = _amender(OWN, (_p(UNREAD_INTRO), _ledd("Første punktum skal lyde: Ny.")))
    assert [e.operation.kind for e in events_for(_evidence(amender))] == ["repeal_section"]
    expected = _owed(UNREAD_INTRO, "II", 0, silence.UNREAD)
    assert _problems(amender, date(2022, 7, 1)) == (expected,)


def test_an_unread_instruction_inside_a_read_block_is_owed() -> None:
    """A ledd instruction the reader drops as loose text, before the block's read sentence."""
    unread = "§ 1 skal endres slik at «a» blir «b»."
    amender = _amender((OWN[0], _ledd(unread), OWN[1]))
    assert [e.operation.id for e in events_for(_evidence(amender))] == [f"{AMENDER}#0:I:2.0"]
    assert _problems(amender, date(2022, 7, 1)) == (_owed(unread, "I", 1, silence.UNREAD),)


def test_an_instruction_read_as_unsupported_is_not_owed_again() -> None:
    """An unsupported operation is read: replay reports it; this rule adds nothing."""
    unsupported = "§ 1 skal endres slik at «a» blir «b»."
    amender = _amender((*OWN, _p(unsupported)))
    kinds = [e.operation.kind for e in events_for(_evidence(amender))]
    assert kinds == ["repeal_section", "unsupported"]
    problems = _problems(amender, date(2022, 7, 1))
    assert not [p for p in problems if silence.UNREAD in p or SILENT in p]


@pytest.mark.parametrize(
    ("op_id", "expected"),
    [
        ("lov/2022-06-10-39#1:II:0.0", (1, 0)),
        ("lov/2022-06-10-39#0::12.3", (0, 12)),
        ("lov/2022-06-10-39#3:Kapittel 5 Avsluttende:7.0-2", (3, 7)),
        ("lov/2022-06-10-39#2:III:4.1", (2, 4)),
        ("x#I:0.0", None),
    ],
)
def test_an_operation_id_names_its_part_and_node(
    op_id: str, expected: tuple[int, int] | None
) -> None:
    assert silence.position(op_id) == expected


# --------------------------------------------------------------------------- negative controls


def test_a_list_that_does_not_name_the_act_raises_no_problem() -> None:
    assert _global((_ledd(NOT_LISTED),)) == ()
    assert _problems(_amender(OWN, (_ledd(NOT_LISTED),)), date(2022, 7, 1)) == ()


def test_a_citation_inside_a_quoted_term_is_not_a_listed_act() -> None:
    """The archive's own list quotes «lov 4. juli 2003 nr. 84 om frittståande skolar» as a term."""
    quoted = NOT_LISTED.replace(
        "«friskolelovas» med",
        "«lov 18. juni 2021 nr. 97 om barnevern» med «x», «friskolelovas» med",
    )
    assert _problems(_amender(OWN, (_ledd(quoted),)), date(2022, 7, 1)) == ()


def test_an_ordinary_supported_amendment_is_unaffected() -> None:
    evidence = _evidence(_amender(OWN))
    state = state_at(evidence, events_for(evidence), date(2022, 7, 1))
    assert state.act_level_problems == ()
    assert state.applied == (f"{AMENDER}#0:I:1.0",)


def test_a_payload_after_a_read_instruction_is_not_owed() -> None:
    replace = (_p("I lov 18. juni 2021 nr. 97 om barnevern gjøres følgende endringer:"),)
    replace += (_p("§ 2 første ledd skal lyde:"), _ledd("Nye regler blir gjeldende."))
    assert _problems(_amender(replace), date(2022, 7, 1)) == ()


@pytest.mark.parametrize(
    "text",
    [
        "Endringer i følgende lover: Lov 18. juni 2021 nr. 97 om barnevern.",
        "Endring i følgende lov: Lov 18. juni 2021 nr. 97 om barnevern (barnevernsloven).",
        "Endring i følgjande annan lov: Lov 18. juni 2021 nr. 97 om barnevern.",
    ],
)
def test_the_header_list_of_amended_acts_is_not_an_instruction(text: str) -> None:
    assert _problems(_amender((_p(text), *OWN)), date(2022, 7, 1)) == ()


def test_the_act_cited_in_another_acts_inline_payload_is_not_owed() -> None:
    """``… skal § 3 lyde: krav … etter § 72 i lov 18. juni 2021 nr. 97 …`` amends the other act."""
    other = _p(
        "I lov 4. juli 2003 nr. 84 om frittståande skolar skal § 1-1 lyde: Tilsyn etter "
        "lov 18. juni 2021 nr. 97 om barnevern gjeld."
    )
    assert _problems(_amender((*OWN, other)), date(2022, 7, 1)) == ()


def test_prose_citing_the_act_is_not_an_instruction() -> None:
    prose = _ledd("Bestemmelsene i lov 18. juni 2021 nr. 97 om barnevern gjelder tilsvarende.")
    assert _problems(_amender(OWN, (prose,)), date(2022, 7, 1)) == ()


def test_an_instruction_sentence_inside_a_ledd_is_owed() -> None:
    """The tolloven shape: prose, then "I lov … skal § 2 lyde:" in the same ledd, unread."""
    text = "Kystvakten kan føre kontroll. I lov 18. juni 2021 nr. 97 om barnevern skal § 1 lyde:"
    amender = _amender(OWN, (_ledd(text),))
    assert _problems(amender, date(2022, 7, 1)) == (_owed(text, "II", 0, silence.UNREAD),)


def test_a_substitution_the_grammar_reads_is_left_to_it() -> None:
    """``… endres til «Y»:`` with sections per act is the supported substitution, not this rule."""
    intro = "I følgende lover skal «friskolelova» endres til «privatskolelova»:"
    items = (_ledd("lov 18. juni 2021 nr. 97 om barnevern § 1"),)
    amender = _amender((_p(intro), *items))
    kinds = [e.operation.kind for e in events_for(_evidence(amender))]
    assert kinds == ["substitute_term"]
    assert _problems(amender, date(2022, 7, 1)) == ()
