"""#1406 (ADR-0031 C9, accepted 2026-12-22): a commencement decision that Norsk Lovtidend marks
withdrawn with a typed ``utgått`` gazette note is refused as a whole.

Six pinned decisions carry such a note. In FOR-2016-06-17-684 and FOR-2016-06-17-705 the whole
decision ("Loven trer i kraft 1. juli 2016.") is printed inside the note, with an editorial
footnote saying the decision "kan ses bort ifra"; the others print the note before or after
their own text and name a new announcement (FOR-2019-12-20-2141, FOR-2025-06-20-1127,
FOR-2025-12-22-2838, FOR-2026-06-19-1150). No sentence of a withdrawn decision dates anything:
every operation of the law it cites is ``unresolved`` with ``decision withdrawn (utgått
notice)``, and the proof names the withdrawn member. A replacement is an ordinary decision,
read on its own; nothing is carried from the withdrawn one. The markup is synthetic; the shapes
and the notes' wording are the archive's.
"""

from datetime import date

import pytest

from lovspor.legaltime import commencement, later
from lovspor.legaltime.baseline import baseline_commencement
from lovspor.legaltime.commencement import Timing, baseline_timing, resolve_timings
from lovspor.legaltime.decision_text import WITHDRAWN, decision_nodes, withdrawal_note
from lovspor.legaltime.document import Document, parse_document
from lovspor.legaltime.instructions import interpret

LAW = "lov/2020-12-18-999"
TITLE = "Ikraftsetting av lov 18. desember 2020 nr. 999 om endringer"
OWN = "Loven trer i kraft 1. juli 2021."


def _law(
    clause: str = "Loven gjelder fra den tid Kongen bestemmer.", in_force: str = "Kongen bestemmer"
) -> Document:
    body = (
        f'<html><body><header><dl><dd class="refid">{LAW}</dd>'
        f'<dd class="dateInForce">{in_force}</dd>'
        '<dd class="dateOfPublication">2020-12-18 12:10</dd><dd class="title">Lov om endringer</dd>'
        '</dl></header><main><section class="section"><h2>I</h2><article class="defaultP">'
        "I lov 14. juni 2019 nr. 99 om prøving gjøres følgende endringer:</article>"
        '<article class="defaultP">§ 1 skal lyde:</article>'
        '<article class="futureLegalArticle" data-name="§1"><article class="legalP">A.</article>'
        '</article></section><section class="section"><h2>II</h2><article class="defaultP">'
        "I lov 10. februar 1967 om behandlingsmåten skal § 5 lyde:</article>"
        '<article class="futureLegalArticle" data-name="§5"><article class="legalP">C.</article>'
        f'</article></section><section class="section"><h2>III</h2><article class="legalP">{clause}'
        "</article></section></main></body></html>"
    )
    return parse_document(body.encode(), "lti/2020/law.xml")


def _decision(
    body: str, refid: str = "forskrift/2021-01-04-1", published: str = "", in_force: str = ""
) -> Document:
    xml = (
        f'<html><body><header><dl><dd class="refid">{refid}</dd>'
        f'<dd class="dateInForce">{in_force or "2021-07-01"}</dd>'
        f'<dd class="dateOfPublication">{published or "2021-01-04 10:00"}</dd>'
        f'<dd class="title">{TITLE}</dd></dl></header><main><h1>{TITLE}</h1>{body}</main>'
        "</body></html>"
    )
    return parse_document(xml.encode(), f"lti/2021/{refid.rsplit('/', maxsplit=1)[-1]}.xml")


def _note(text: str) -> str:
    return (
        '<article class="gazettenote" data-gazette-note-date="2021-01-05" '
        f'data-gazette-note-type="utgått"><article class="defaultP">{text}</article></article>'
    )


def _own(text: str = OWN) -> str:
    return f'<article class="legalP">{text}</article>'


INKURIE = (
    '<footer class="footnotes"><article class="footnote" data-name="1">'
    '<span class="footnoteLabel">1</span> Ikrafttredelsesvedtaket ble fastsatt ved en inkurie og '
    "kan ses bort ifra. Ikrafttredelse er straks, jf. loven del III. Lovtidend-redaksjonens anm."
    "</article></footer>"
)
WHOLE_IN_NOTE = (  # 0684, 0705: the decision itself, its footnote included, is the note's body
    '<article class="gazettenote" data-gazette-note-date="2016-06-20" '
    'data-gazette-note-type="utgått"><article class="legalP">Ikraftsetting av Stortingets vedtak '
    f'til lov om endringer. {OWN}<sup class="footnotereference">1</sup></article>{INKURIE}'
    "</article>"
)
NULLITY = _note(  # 1920: the note follows the decision's text and an editorial footnote
    "Ved en inkurie ble tilrådingsposten til resolusjonen forstått å gjelde lov 18. desember "
    "2020 nr. 999 i stedet for lov 18. desember 2020 nr. 998. Herværende kunngjøring må derfor "
    "anses som en nullitet. Se ikrafttredelsesvedtak 4. januar 2021 nr. 2. "
    "Lovtidend-redaksjonens anmerkning."
)
SHAPES = {
    "FOR-2016-06-17-684": WHOLE_IN_NOTE,
    "FOR-2016-06-17-705": WHOLE_IN_NOTE,
    "FOR-2019-12-20-1920": _own() + NULLITY,
    "FOR-2025-05-26-1115": _note(
        "Vedtaket ble kunngjort med feil dato i metadatafeltet og utgår derfor. "
        "Se ny kunngjøring ved ikrafttredelsesvedtak 4. januar 2021 nr. 2."
    )
    + _own(),
    "FOR-2025-12-22-2816": _note(
        "Vedtaket utgår på grunn av feil dato i tittelen. "
        "Se ny kunngjøring ved ikrafttredelsesvedtak 4. januar 2021 nr. 2."
    )
    + _own(),
    "FOR-2026-06-19-1143": _note(
        "Forskriften utgår pga. feil henvisning i tittelen. "
        "Se ny kunngjøring ved forskrift 4. januar 2021 nr. 2."
    )
    + _own(),
}
REPLACEMENT = "forskrift/2021-01-04-2"


def _timings(law: Document, *decisions: Document) -> list[Timing]:
    reading = interpret(law)
    timings = resolve_timings(law, reading.clauses, reading.operations, decisions)
    return [timings[op.id] for op in reading.operations]


def _refused(timing: Timing, decision: Document) -> bool:
    proof = timing.proofs[-1]
    return (
        timing.status == "unresolved"
        and timing.effective is None
        and timing.reason == WITHDRAWN
        and (proof.refid, proof.member, proof.sha256)
        == (decision.header.refid, decision.member, decision.sha256)
    )


def test_the_same_decision_without_its_note_dates_the_law() -> None:
    """The control: what a withdrawn decision would date if it were read."""
    timings = _timings(_law(), _decision(_own()))
    assert timings and all(t.status == "dated" and t.effective == date(2021, 7, 1) for t in timings)


@pytest.mark.parametrize("name", sorted(SHAPES))
def test_each_pinned_withdrawn_shape_dates_nothing(name: str) -> None:
    """RED on main: every one of these dated the law on 1 July 2021 from a withdrawn decision."""
    decision = _decision(SHAPES[name])
    assert withdrawal_note(decision) is not None
    timings = _timings(_law(), decision)
    assert timings and all(_refused(t, decision) for t in timings), name


def test_a_withdrawal_note_holding_the_commencement_sentence_dates_nothing() -> None:
    decision = _decision(WHOLE_IN_NOTE)
    note = withdrawal_note(decision)
    assert note is not None and OWN in note  # the sentence is there, and is not read
    assert all(_refused(t, decision) for t in _timings(_law(), decision))


def test_a_withdrawal_note_in_a_rettelser_section_still_withdraws_the_decision() -> None:
    """C0 leaves a Rettelser section out of the text; the withdrawal is found all the same."""
    body = _own() + f'<section class="section"><h2>Rettelser</h2>{NULLITY}</section>'
    decision = _decision(body)
    assert not any(n.note_type for n in decision_nodes(decision))
    assert all(_refused(t, decision) for t in _timings(_law(), decision))


def test_a_withdrawal_note_inside_the_footnotes_still_withdraws_the_decision() -> None:
    """The parser keeps a footer whole, so the note is found in the member as printed."""
    footer = f'<footer class="footnotes">{NULLITY}</footer>'
    decision = _decision(_own() + footer)
    assert not any(n.note_type for part in decision.parts for n in part.nodes)
    assert withdrawal_note(decision) is not None
    assert all(_refused(t, decision) for t in _timings(_law(), decision))


def test_missing_replacement_leaves_the_law_unresolved_not_pending() -> None:
    decision = _decision(SHAPES["FOR-2025-05-26-1115"])
    assert all(_refused(t, decision) for t in _timings(_law(), decision))


def test_a_law_that_dates_itself_is_not_dated_once_its_decision_is_withdrawn() -> None:
    """Fail closed: a withdrawn decision is refused, never merely dropped."""
    law = _law("Loven trer i kraft straks.", "2020-12-18")
    assert all(t.status == "dated" for t in _timings(law))
    decision = _decision(SHAPES["FOR-2016-06-17-705"])
    assert all(_refused(t, decision) for t in _timings(law, decision))


def test_a_replacement_read_alone_dates_the_law_from_its_own_text() -> None:
    replacement = _decision(_own(), REPLACEMENT, "2021-01-05 10:00")
    timings = _timings(_law(), replacement)
    assert all(t.status == "dated" and t.effective == date(2021, 7, 1) for t in timings)
    assert all([p.refid for p in t.proofs] == [REPLACEMENT] for t in timings)


def test_a_replacement_does_not_lift_the_refusal_of_the_withdrawn_decision() -> None:
    """No link is drawn between the two: the withdrawn decision stays refused (ADR-0031 C9)."""
    replacement = _decision(_own(), REPLACEMENT, "2021-01-05 10:00")
    for published in ("2021-01-04 10:00", "2021-01-06 10:00"):  # before and after it
        withdrawn = _decision(SHAPES["FOR-2025-05-26-1115"], published=published)
        timings = _timings(_law(), withdrawn, replacement)
        assert all(_refused(t, withdrawn) or t.reason == WITHDRAWN for t in timings)
        assert all(t.status == "unresolved" and t.reason == WITHDRAWN for t in timings)


def test_conflicting_replacements_are_never_dated() -> None:
    withdrawn = _decision(SHAPES["FOR-2025-12-22-2816"])
    first = _decision(_own(), REPLACEMENT, "2021-01-05 10:00")
    second = _decision(_own("Loven trer i kraft 1. oktober 2021."), "forskrift/2021-01-04-3")
    for decisions in ((withdrawn, first, second), (first, second)):
        assert all(t.status == "unresolved" for t in _timings(_law(), *decisions))


def test_an_earlier_reading_is_refused_too_once_a_withdrawn_decision_is_in_evidence() -> None:
    """Whole-decision refusal: the operation it would have dated is never left dated by it."""
    earlier = _decision(_own(), "forskrift/2021-01-02-1", "2021-01-02 10:00")
    withdrawn = _decision(SHAPES["FOR-2026-06-19-1143"], published="2021-01-04 10:00")
    assert all(_refused(t, withdrawn) for t in _timings(_law(), earlier, withdrawn))


def test_a_rettelse_note_is_not_a_withdrawal() -> None:
    rettelse = (
        '<article class="gazettenote" data-gazette-note-type="rettelse">'
        '<article class="defaultP">Loven trer i kraft 1. oktober 2021.</article></article>'
    )
    decision = _decision(_own() + rettelse)
    assert withdrawal_note(decision) is None
    timings = _timings(_law(), decision)
    assert all(t.status == "dated" and t.effective == date(2021, 7, 1) for t in timings)


def test_the_withdrawn_member_and_its_note_stay_in_the_parsed_document() -> None:
    """Provenance: the member keeps its identity and digest, and the note its printed type."""
    decision = _decision(SHAPES["FOR-2025-05-26-1115"])
    assert [n.note_type for part in decision.parts for n in part.nodes if n.note_type] == ["utgått"]
    assert commencement.is_decision_for(decision, LAW)  # still collected, as the law's decision
    (timing,) = {t.proofs[-1] for t in _timings(_law(), decision)}
    assert timing.quote_sha256 and timing.sha256 == decision.sha256


def test_the_act_itself_is_not_dated_by_a_withdrawn_decision() -> None:
    decision = _decision(SHAPES["FOR-2016-06-17-684"])
    timing = baseline_timing(_law(), (decision,))
    assert _refused(timing, decision)


def test_no_floor_is_read_from_a_withdrawn_decision() -> None:
    law = _law()
    reading = interpret(law)
    assert later.floor(law, (reading.clauses, reading.operations), (_decision(_own()),))
    decision = _decision(SHAPES["FOR-2019-12-20-1920"])
    assert later.floor(law, (reading.clauses, reading.operations), (decision,)) is None


def test_the_act_baseline_per_unit_is_not_dated_by_a_withdrawn_decision() -> None:
    decision = _decision(SHAPES["FOR-2025-12-22-2816"])
    assert baseline_commencement(_law(), (_decision(_own()),), []).default.status == "dated"
    assert _refused(baseline_commencement(_law(), (decision,), []).default, decision)


def test_a_withdrawn_decision_waiting_on_an_event_is_refused_not_pending() -> None:
    waiting = "Fra den tid Kongen bestemmer trer i kraft"
    decision = _decision(_note("Vedtaket utgår.") + _own(f"{waiting}."), in_force=waiting)
    assert all(_refused(t, decision) for t in _timings(_law(), decision))


def test_only_a_gazette_note_typed_utgatt_withdraws_a_decision() -> None:
    """The type alone, on an element that is not a gazette note, withdraws nothing."""
    stray = '<footer class="footnotes"><article class="footnote" data-gazette-note-type="utgått">'
    decision = _decision(_own() + stray + "Utgått.</article></footer>")
    assert withdrawal_note(decision) is None
    assert all(t.status == "dated" for t in _timings(_law(), decision))


def test_a_withdrawal_type_printed_as_a_character_reference_is_found() -> None:
    footer = f'<footer class="footnotes">{NULLITY.replace("utgått", "utg&#229;tt")}</footer>'
    decision = _decision(_own() + footer)
    assert withdrawal_note(decision) is not None
    assert all(_refused(t, decision) for t in _timings(_law(), decision))


def test_an_empty_withdrawal_notice_still_refuses_the_decision() -> None:
    decision = _decision(_own() + _note(""))
    assert withdrawal_note(decision) is not None
    timings = _timings(_law(), decision)
    assert timings and all(_refused(t, decision) for t in timings)
