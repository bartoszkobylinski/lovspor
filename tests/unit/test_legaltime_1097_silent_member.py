"""#1097: a member that lists the act and is read for nothing keeps the act unproven (ADR-0020 D7).

``lov/2022-06-10-39`` (pinned ``lti/2022/nl-20220610-039.xml``) part II reads "I følgende lover
skal «friskolelova» erstattes med «privatskolelova», …:" over a list of acts that includes
barnevernsloven. #1196 Stage A now reads it as one refused operation per listed act, or one of no
act when the list cannot be proven; #1097 is the hole behind it. A member whose header lists the
act may state instructions the reader does not turn into any operation, and until #1097 those were
dropped: no operation, no act-level problem, a clean-looking state.

Every instruction-shaped node of such a member that no operation came from, and that is not
payload, is an act-level problem of every state from the member's publication on, with member,
refid and the digest of the text read. A member that yields nothing for the act and nothing of
no act, and owes nothing node by node, is owed whole. The markup is synthetic; the sentence
shapes are the archive's.
"""

from datetime import date
from hashlib import sha256

import pytest

from lovspor.legaltime import silence, silence_names, verify
from lovspor.legaltime.archive import Evidence
from lovspor.legaltime.document import Document
from lovspor.legaltime.run import (
    build_report,
    events_for,
    silences_for,
    state_at,
    unattributed_for,
)
from lovspor.legaltime.silence import SILENT
from lovspor.legaltime.verify import PROVEN
from tests.unit.test_legaltime_893_nested_timing import _act, _doc, _header, _p, _part
from tests.unit.test_legaltime_1196_actwide_substitution import _member

ACT = "lov/2021-06-18-97"  # barnevernsloven
OTHER = "lov/2003-07-04-84"  # friskolelova, amended directly in part I
AMENDER = "lov/2022-06-10-39"
MEMBER = "lti/2022/nl-20220610-039.xml"
PUBLISHED = date(2022, 6, 10)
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


def _owed(text: str, part: str, node: int, reason: str) -> str:
    digest = sha256(text.encode("utf-8")).hexdigest()
    return f"{AMENDER}#{part}:{node}: {reason} ({MEMBER}; quote sha256 {digest})"


# --------------------------------------------------------------------------- #1196's shape


def test_a_term_substitution_with_an_unread_list_keeps_only_its_own_problem() -> None:
    """Without a provable list #1196 states one operation of no act; #859 owns it, once."""
    text = (
        "I følgende lover skal «friskolelova» erstattes med «privatskolelova»: lov 18. juni 2021 "
        "nr. 97 om barnevern (barnevernsloven)"
    )
    amender = _amender(DIRECT, (_ledd(text),))
    assert events_for(_evidence(amender)) == []
    assert [e.operation.kind for e in unattributed_for(_evidence(amender))] == [
        "substitute_term_act"
    ]
    assert _problems(amender, date(2022, 7, 1)) == (
        f"{AMENDER}#1:II:0.0: unattributed operation, act unknown ({MEMBER})",
    )


def test_a_term_substitution_listing_the_act_is_its_operation_not_a_silence() -> None:
    """The archive's shape: the act's own refused operation, nothing owed beside it."""
    member = _member()
    evidence = Evidence(act=ACT, archives=(), baseline=BASE, amenders=(member,), decisions=())
    problems = state_at(evidence, events_for(evidence), date(2022, 7, 1)).act_level_problems
    assert [e.operation.kind for e in events_for(evidence)] == ["substitute_term_act"]
    assert silence.silences(ACT, (member,), events_for(evidence)) == []
    assert not [p for p in problems if silence.UNREAD in p or SILENT in p]


def test_the_problem_holds_before_the_members_publication_too() -> None:
    """#1403 (Clarification 1): the publication is provenance; a law may act retroactively."""
    amender = _amender(DIRECT)
    assert _problems(amender, date(2022, 6, 9)) == (f"{AMENDER}: {SILENT} ({MEMBER})",)
    assert _problems(amender, PUBLISHED) == (f"{AMENDER}: {SILENT} ({MEMBER})",)


@pytest.mark.parametrize("unread", [False, True])
def test_unknown_publication_makes_silence_known_from_the_start(unread: bool) -> None:
    text = "§ 1 skal endres slik at «a» blir «b»."
    amender = _amender((*OWN, _ledd(text))) if unread else _amender(DIRECT)
    amender = amender.model_copy(
        update={"header": amender.header.model_copy(update={"published_at": None})}
    )
    expected = _owed(text, "I", 2, silence.UNREAD) if unread else f"{AMENDER}: {SILENT} ({MEMBER})"
    evidence = _evidence(amender)
    early = date(2021, 7, 1)
    assert state_at(evidence, events_for(evidence), early).act_level_problems == (expected,)
    report = build_report(evidence, [early], None, [])
    assert report["states"][0]["act_level_problems"] == [expected]


def test_the_problem_blankets_every_section_and_reaches_the_report() -> None:
    evidence = _evidence(_amender(DIRECT))
    state = state_at(evidence, events_for(evidence), date(2022, 7, 1))
    verification = verify.verify(state, BASE)
    assert {s.verdict for s in verification.sections}.isdisjoint(PROVEN)
    clean = verify.verify(state.model_copy(update={"act_level_problems": ()}), BASE)
    assert {s.key for s in clean.sections if s.verdict in PROVEN} == {"§1", "§2"}
    report = build_report(evidence, [date(2022, 6, 1), date(2022, 7, 1)], None, [])
    silent = f"{AMENDER}: {SILENT} ({MEMBER})"
    assert [s["act_level_problems"] for s in report["states"]] == [[silent], [silent]]


# --------------------------------------------------------------------------- the general hole


def test_a_member_listing_the_act_with_no_operation_for_it_is_an_act_level_problem() -> None:
    amender = _amender(DIRECT)
    assert _problems(amender, date(2022, 7, 1)) == (f"{AMENDER}: {SILENT} ({MEMBER})",)
    assert _problems(amender, date(2022, 6, 9)) == (f"{AMENDER}: {SILENT} ({MEMBER})",)  # #1403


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


def test_a_citation_inside_a_quoted_term_does_not_name_the_act() -> None:
    """An intro for another act quoting a citation of the act is read by that act's operation."""
    intro = (
        "I lov 4. juli 2003 nr. 84 om frittståande skolar skal «lov 18. juni 2021 nr. 97» "
        "erstattes med «barnevernsloven» i følgende bestemmelser:"
    )
    amender = _amender(OWN, (_p(intro), _p("§ 1-1 oppheves.")))
    assert not [p for p in _problems(amender, date(2022, 7, 1)) if silence.UNREAD in p]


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


# --------------------------------------------------------------------------- review 2 (#1100)


def test_a_node_citing_another_act_does_not_hide_an_unread_instruction_after_it() -> None:
    """Repro: a read repeal, a ledd citing another act, then an instruction left unread."""
    unread = "§ 4 skal endres slik at «a» blir «b»."
    nodes = (
        *OWN,
        _ledd("Ny § 3 gjelder etter lov 4. juli 2003 nr. 84."),
        _ledd(unread),
    )
    amender = _amender(nodes)
    assert [e.operation.kind for e in events_for(_evidence(amender))] == ["repeal_section"]
    assert _problems(amender, date(2022, 7, 1)) == (_owed(unread, "I", 3, silence.UNREAD),)


def test_the_reviewers_literal_repro_states_the_paragraph() -> None:
    """With "§ 4 skal lyde:" as a paragraph the reader states it; nothing is owed for it."""
    nodes = (*OWN, _ledd("Ny § 3 gjelder etter lov 4. juli 2003 nr. 84."), _p("§ 4 skal lyde:"))
    amender = _amender(nodes)
    ops = [e.operation.id for e in events_for(_evidence(amender))]
    assert ops == [f"{AMENDER}#0:I:1.0", f"{AMENDER}#0:I:3.0"]
    assert not [p for p in _problems(amender, date(2022, 7, 1)) if silence.UNREAD in p]


def test_a_ledd_instruction_after_a_read_repeal_is_owed() -> None:
    """A repeal takes no payload, so the ledd the reader swallowed after it is no payload."""
    unread = "§ 5 skal endres slik at «a» blir «b»."
    amender = _amender((*OWN, _ledd(unread)))
    assert _problems(amender, date(2022, 7, 1)) == (_owed(unread, "I", 2, silence.UNREAD),)


def test_a_ledd_inside_a_lyde_payload_is_payload() -> None:
    nodes = (OWN[0], _p("§ 2 skal lyde:"), _ledd("§ 5 i denne lova blir gjeldande."))
    assert _problems(_amender(nodes), date(2022, 7, 1)) == ()


def test_an_instruction_after_an_inline_payload_is_owed() -> None:
    text = "§ 2 skal lyde: Ny tekst. § 1 oppheves."
    amender = _amender((OWN[0], _p(text)))
    assert [e.operation.kind for e in events_for(_evidence(amender))] == ["replace_section"]
    assert _problems(amender, date(2022, 7, 1)) == (_owed(text, "I", 1, silence.UNREAD),)


def test_an_unattributed_operation_keeps_its_own_problem_only() -> None:
    """#859 owns an operation of unknown act; it is not reported a second time."""
    amender = _amender((_p("§ 9 oppheves."),))
    assert [e.operation.act for e in unattributed_for(_evidence(amender))] == [None]
    assert _problems(amender, date(2022, 7, 1)) == (
        f"{AMENDER}#0:I:0.0: unattributed operation, act unknown ({MEMBER})",
    )


def test_an_unattributed_operation_does_not_read_its_intro() -> None:
    """An intro whose block yields only operations of unknown act is still owed (review item 4)."""
    intro = "I lov 18. juni 2021 om barnevern gjøres følgende endringer:"  # #872: date only
    amender = _amender((*OWN, _p(intro), _p("§ 9 oppheves.")))
    assert [e.operation.act for e in unattributed_for(_evidence(amender))] == [None]
    assert _problems(amender, date(2022, 7, 1)) == (
        f"{AMENDER}#0:I:3.0: unattributed operation, act unknown ({MEMBER})",
        _owed(intro, "I", 2, silence.UNREAD),
    )


@pytest.mark.parametrize(
    "text",
    [
        "§ 1 andre ledd skal lyda: tekst",
        "§ 1 vert oppheva.",
        "I § 1 innsettes et nytt annet punktum.",
        "I § 1 tilføyes et nytt ledd.",
        "I § 1 skal innsetjast eit nytt punktum.",
        "I § 1 skal tilføyast eit nytt ledd.",
    ],
)
def test_nynorsk_and_insertion_verbs_make_an_instruction(text: str) -> None:
    assert silence_names.instruction(text)


@pytest.mark.parametrize(
    "text",
    [
        "I del III om endringer i lov 18. juni 2021 nr. 97 om barnevern oppheves endringen i § 1.",
        "I lovens del III skal endringen i lov 18. juni 2021 nr. 97 om barnevern § 2 lyde:",
    ],
)
def test_an_amendment_of_an_amendment_says_so(text: str) -> None:
    amender = _amender(OWN, (_p(text),))
    assert _problems(amender, date(2022, 7, 1)) == (_owed(text, "II", 0, silence.AMENDMENT),)


def test_a_source_naming_the_act_whose_operation_went_elsewhere_is_owed() -> None:
    """ "I lov <other> … skal endringen i lov <act> § 2 lyde:" is read for the other act only."""
    text = (
        "I lov 4. juli 2003 nr. 84 om frittståande skolar skal endringen i lov 18. juni 2021 "
        "nr. 97 om barnevern § 2 lyde:"
    )
    amender = _amender(OWN, (_p(text), _ledd("Ny tekst.")))
    assert {e.operation.act for e in events_for(_evidence(amender))} == {ACT}
    assert _problems(amender, date(2022, 7, 1)) == (_owed(text, "II", 0, silence.AMENDMENT),)


def test_an_intro_naming_the_act_is_not_read_by_another_acts_operation() -> None:
    intro = "I lov 18. juni 2021 nr. 97 om barnevern § 1 nr. 3 gjøres følgende endring:"
    other = (_p("I lov 4. juli 2003 nr. 84 om frittståande skolar skal § 1-1 lyde:"),)
    amender = _amender(OWN, (_p(intro), *other, _ledd("Ny tekst.")))
    assert _owed(intro, "II", 0, silence.UNREAD) in _problems(amender, date(2022, 7, 1))


def test_the_publication_is_still_recorded_as_provenance() -> None:
    """#1403: no bound, but ``known_from`` keeps the day the member was published."""
    evidence = _evidence(_amender(DIRECT))
    owed = silences_for(evidence, events_for(evidence))
    assert [s.known_from for s in owed] == [PUBLISHED]


def test_dated_unread_instruction_blocks_proof_before_publication() -> None:
    text = "§ 1 skal endres slik at «a» blir «b»."
    evidence = _evidence(_amender((*OWN, _ledd(text))))
    events = events_for(evidence)
    early = date(2021, 7, 1)
    owed = silences_for(evidence, events)
    expected = _owed(text, "I", 2, silence.UNREAD)

    assert [(s.problem, s.known_from) for s in owed] == [(expected, PUBLISHED)]
    state = state_at(evidence, events, early)
    assert state.act_level_problems == (expected,)
    assert {s.verdict for s in verify.verify(state, BASE).sections}.isdisjoint(PROVEN)
    assert build_report(evidence, [early], None, [])["states"][0]["act_level_problems"] == [
        expected
    ]


def test_blanket_keeps_existing_and_all_owed_problems_regardless_of_date() -> None:
    evidence = _evidence(_amender(DIRECT))
    state = state_at(evidence, events_for(evidence), date(2022, 6, 9)).model_copy(
        update={"act_level_problems": ("existing",)}
    )
    owed = [
        silence.Silence(problem="future", known_from=PUBLISHED),
        silence.Silence(problem="unknown", known_from=None),
        silence.Silence(problem="past", known_from=date(2021, 1, 1)),
    ]

    result = silence.blanket(state, owed)
    assert result.act_level_problems == ("existing", "future", "unknown", "past")
    assert state.act_level_problems == ("existing",)
    assert silence.blanket(state, []).act_level_problems == ("existing",)
