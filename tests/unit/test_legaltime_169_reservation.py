"""#169: a reservation in the act's own commencement section (owner ruling 2026-12-01).

Rule B with three guards, rule D as the fallback (lovspor #861, item 3). The sentences
are straffeloven's: § 411 ledd 2 as lov 2009-06-19-74 writes it, ledd 1 as lov
2015-06-19-65 rewrites it, and FOR-2008-03-07-225 for kap. 16; the act is synthetic.
"""

import ast
from datetime import date
from hashlib import sha256
from pathlib import Path

import pytest

from lovspor.legaltime.baseline import (
    Commencement,
    _Fold,
    _Reserved,
    _Statement,
    baseline_commencement,
    instrument_statements,
)
from lovspor.legaltime.commencement import CONFLICT, Decisions, Proof, Timing
from lovspor.legaltime.document import Document, parse_document
from lovspor.legaltime.reservation import (
    NAMES_NO_STRUCTURE,
    RESERVED_UNPROVEN,
    Reservation,
    SectionText,
    announced,
    covers,
    reserved_unit,
)
from lovspor.legaltime.run import events_for
from lovspor.legaltime.units import Unit
from tests.unit.test_legaltime_baseline import (
    CHAPTER_16,
    _decision,
    _evidence,
    _instrument,
    _straffeloven,
)

LEDD_1 = "Ikraftsetting av straffeloven 20. mai 2005 nr. 28 fastsettes ved lov."
RESERVING = "Kapittel 16 kan settes i kraft fra den tid Kongen bestemmer."
LEDD_2 = (
    f"{RESERVING} Fra samme tid som kapittel 16 settes i kraft, gjelder første del i "
    "straffeloven 2005 for bestemmelsene i kapittel 16."
)
STEP = "lti/2015/nl-20150619-065.xml"  # the default instrument's step
CARRIER = Proof(
    refid="lov/2009-06-19-74", member="lti/2009/nl-20090619-074.xml",
    sha256="9" * 64, quote_sha256="",
)  # fmt: skip
INSERTED = {"§101": "kap16"}


def _amender(section: str = "§ 411", second: str = LEDD_2) -> Document:
    """lov 2009-06-19-74 writing § 411; its rename chain is not modelled here."""
    key = section.replace(" ", "")
    xml = (
        '<html><body><header><dl><dd class="refid">lov/2009-06-19-74</dd>'
        '<dd class="dateInForce">2009-06-19</dd><dd class="dateOfPublication">2009-06-19 15:00</dd>'
        '<dd class="title">Lov om endringer i straffeloven 20. mai 2005 nr. 28</dd>'
        '<dd class="changesToDocuments"><ul><li>lov/2005-05-20-28</li></ul></dd>'
        '</dl></header><main><section class="section"><h2>I</h2><article class="defaultP">'
        "I lov 20. mai 2005 nr. 28 om straff gjøres følgende endringer:</article>"
        f'<article class="defaultP">{section} skal lyde:</article>'
        f'<article class="futureLegalArticle" data-name="{key}">'
        f'<article class="legalP">{LEDD_1}</article><article class="legalP">{second}</article>'
        '</article></section><section class="section"><h2>II</h2><article class="legalP">'
        "Loven trer i kraft straks.</article></section></main></body></html>"
    )
    return parse_document(xml.encode(), "lti/2009/nl-20090619-074.xml")


def _text(*ledd: str, section: str = "§411", step: str = STEP) -> SectionText:
    return SectionText(section=section, step=step, ledd=ledd, carrier=CARRIER)


def _fold(
    texts: tuple[SectionText, ...] = (),
    amenders: tuple[Document, ...] = (),
    decisions: tuple[Document, ...] = (CHAPTER_16,),
) -> Commencement:
    act = _straffeloven()
    events = events_for(_evidence(act, (*amenders, _instrument()), decisions))
    context = Decisions(documents=decisions, chapter_of=INSERTED)
    return baseline_commencement(act, context, events, texts)


def _kap16(commencement: Commencement, part: str | None = "I") -> Timing:
    """Kap. 16 as the instrument naming it reaches it (``del I``), else the unit's rest."""
    entries = {e.part: e.timing for e in commencement.units if e.unit == Unit(chapter="kap16")}
    return entries[part] if part in entries else entries[None]


def _no_conflict(commencement: Commencement) -> bool:
    reasons = [commencement.default.reason, *(e.timing.reason for e in commencement.units)]
    return CONFLICT not in reasons


# ------------------------------------------------------------------ rule B, guards met


def test_a_proven_same_section_reservation_dates_kap16_by_its_own_instrument_alone() -> None:
    commencement = _fold((_text(LEDD_1, LEDD_2),))
    default = commencement.default
    assert (default.status, default.effective) == ("dated", date(2015, 10, 1))
    kap16 = _kap16(commencement)
    assert (kap16.status, kap16.effective, kap16.known_from, kap16.retroactive) == (
        "dated", date(2008, 3, 7), date(2008, 3, 11), True,
    )  # fmt: skip
    assert {p.refid for p in kap16.proofs} == {"forskrift/2008-03-07-225"}
    assert _no_conflict(commencement)
    rest = _kap16(commencement, None)  # sections of kap. 16 the ``del I`` qualifier misses
    assert (rest.status, rest.effective) == ("pending", None)
    assert commencement.section_timing("§101", "kap16", ("del3",)).status == "pending"


def test_the_default_still_dates_every_unit_outside_the_reserved_chapter() -> None:
    commencement = _fold((_text(LEDD_1, LEDD_2),))
    assert commencement.section_timing("§101", "kap16", ("I",)).effective == date(2008, 3, 7)
    outside = commencement.section_timing("§1", "kap1", ("del1",))
    assert (outside.status, outside.effective) == ("dated", date(2015, 10, 1))


def test_a_reserved_unit_carries_the_reserving_sentence_of_the_carrying_member() -> None:
    sentence = "Kapittel 1 kan settes i kraft fra den tid Kongen bestemmer."
    commencement = _fold((_text(LEDD_1, sentence),))
    (kap1,) = [e.timing for e in commencement.units if e.unit == Unit(chapter="kap1")]
    digest = sha256(sentence.encode()).hexdigest()
    assert kap1 == Timing(
        status="pending", proofs=(CARRIER.model_copy(update={"quote_sha256": digest}),)
    )
    assert commencement.section_timing("§1", "kap1", ("del1",)).status == "pending"


# ------------------------------------------------------------- the negative control


def test_without_the_ledd_2_sentence_the_two_instruments_still_conflict() -> None:
    commencement = _fold((_text(LEDD_1),))
    kap16 = _kap16(commencement)
    assert (kap16.status, kap16.reason, kap16.effective) == ("unresolved", CONFLICT, None)
    assert {p.refid for p in kap16.proofs} >= {"forskrift/2008-03-07-225", "lov/2015-06-19-65"}


def test_no_text_and_no_announcement_is_the_status_quo_conflict() -> None:
    kap16 = _kap16(_fold())
    assert (kap16.status, kap16.reason) == ("unresolved", CONFLICT)


# --------------------------------------------------------------- guard (i) failures


def test_a_reservation_in_another_section_does_not_narrow_the_default() -> None:
    kap16 = _kap16(_fold((_text(LEDD_1, LEDD_2, section="§412"),)))
    assert (kap16.status, kap16.reason) == ("unresolved", CONFLICT)


def test_announced_only_in_another_section_is_not_named_either() -> None:
    kap16 = _kap16(_fold(amenders=(_amender("§ 412"),)))
    assert (kap16.status, kap16.reason) == ("unresolved", CONFLICT)


def test_a_reservation_in_the_ledd_the_default_rewrites_is_not_one() -> None:
    kap16 = _kap16(_fold((_text(LEDD_2, LEDD_1),)))
    assert (kap16.status, kap16.reason) == ("unresolved", CONFLICT)


def test_text_proven_before_another_step_does_not_prove_this_one() -> None:
    kap16 = _kap16(_fold((_text(LEDD_1, LEDD_2, step="lti/2014/other.xml"),)))
    assert (kap16.status, kap16.reason) == ("unresolved", CONFLICT)


# ------------------------------------------------------------------ rule D, fallback


def test_an_announced_reservation_without_proven_text_names_it_and_dates_nothing() -> None:
    commencement = _fold(amenders=(_amender(),))
    kap16 = _kap16(commencement)
    assert (kap16.status, kap16.effective, kap16.reason) == ("unresolved", None, RESERVED_UNPROVEN)
    assert {p.refid for p in kap16.proofs} == {
        "forskrift/2008-03-07-225", "lov/2015-06-19-65", "lov/2009-06-19-74",
    }  # fmt: skip
    reservation = next(p for p in kap16.proofs if p.refid == "lov/2009-06-19-74")
    assert reservation.quote_sha256 == sha256(RESERVING.encode()).hexdigest()
    assert commencement.section_timing("§101", "kap16", ("I",)).status == "unresolved"
    assert commencement.default.effective == date(2015, 10, 1)
    rest = _kap16(commencement, None)
    assert (rest.status, rest.effective, rest.reason) == ("unresolved", None, RESERVED_UNPROVEN)
    assert commencement.section_timing("§101", "kap16", ("del3",)).status == "unresolved"


def test_an_announced_reservation_no_instrument_names_is_never_dated_by_the_default() -> None:
    commencement = _fold(amenders=(_amender(),), decisions=())
    assert commencement.default.effective == date(2015, 10, 1)
    kap16 = _kap16(commencement)
    assert (kap16.status, kap16.effective, kap16.reason) == ("unresolved", None, RESERVED_UNPROVEN)
    assert {p.refid for p in kap16.proofs} == {"lov/2015-06-19-65", "lov/2009-06-19-74"}
    inside = commencement.section_timing("§101", "kap16", ())
    assert (inside.status, inside.effective) == ("unresolved", None)
    outside = commencement.section_timing("§1", "kap1", ("del1",))
    assert (outside.status, outside.effective) == ("dated", date(2015, 10, 1))


def test_every_announced_reservation_covering_the_unit_is_named() -> None:
    second = "§ 101 kan settes i kraft fra den tid Kongen bestemmer."
    section = _decision(
        "forskrift/2008-03-07-226",
        "Delvis ikraftsetting av lov 20. mai 2005 nr. 28 om straff (straffeloven)",
        "2008-03-07",
        "Loven § 101 trer i kraft 7. mars 2008.",
        "2008-03-11 15:35",
    )
    amender = _amender(second=f"{LEDD_2} {second}")
    commencement = _fold(amenders=(amender,), decisions=(section,))
    (own,) = [e.timing for e in commencement.units if e.unit == Unit(section="§101")]
    assert (own.status, own.effective, own.reason) == ("unresolved", None, RESERVED_UNPROVEN)
    digests = {p.quote_sha256 for p in own.proofs if p.refid == "lov/2009-06-19-74"}
    assert digests == {
        sha256(RESERVING.encode()).hexdigest(), sha256(second.encode()).hexdigest(),
    }  # fmt: skip


def test_an_unnamed_unit_reserved_twice_carries_both_reserving_sentences() -> None:
    again = "Kapittel 16 kan setjast i kraft frå den tid Kongen fastset."
    commencement = _fold(amenders=(_amender(second=f"{LEDD_2} {again}"),), decisions=())
    kap16 = _kap16(commencement, None)
    assert (kap16.status, kap16.reason) == ("unresolved", RESERVED_UNPROVEN)
    assert [p.quote_sha256 for p in kap16.proofs if p.refid == "lov/2009-06-19-74"] == [
        sha256(RESERVING.encode()).hexdigest(), sha256(again.encode()).hexdigest(),
    ]  # fmt: skip


def test_announced_text_proves_nothing_when_the_replay_proves_another_text() -> None:
    kap16 = _kap16(_fold((_text(LEDD_1),), amenders=(_amender(),)))
    assert (kap16.status, kap16.reason) == ("unresolved", RESERVED_UNPROVEN)


def test_rule_d_never_hides_a_conflict_inside_the_reserved_chapter() -> None:
    later = _decision(
        "forskrift/2009-01-01-1",
        "Delvis ikraftsetting av lov 20. mai 2005 nr. 28 om straff (straffeloven)",
        "2009-01-01",
        "Lovvedtaket del I kapittel 16 trer i kraft 1. januar 2009.",
        "2008-12-01 10:00",
    )
    kap16 = _kap16(_fold(amenders=(_amender(),), decisions=(CHAPTER_16, later)))
    assert (kap16.status, kap16.reason) == ("unresolved", CONFLICT)


# --------------------------------------------------------- guard (ii) and guard (iii)


def test_a_proven_reserved_chapter_the_act_cannot_place_names_no_structure() -> None:
    sentence = "Kapittel 99 kan settes i kraft fra den tid Kongen bestemmer."
    commencement = _fold((_text(LEDD_1, LEDD_2, sentence),))
    (unplaced,) = [e.timing for e in commencement.units if e.unit == Unit(chapter="kap99")]
    assert (unplaced.status, unplaced.reason, unplaced.effective) == (
        "unresolved", NAMES_NO_STRUCTURE, None,
    )  # fmt: skip
    assert _kap16(commencement).effective == date(2008, 3, 7)


def test_a_named_unit_inside_an_unplaceable_reservation_names_no_structure() -> None:
    fold = _Fold(_straffeloven(), {})
    statement = Proof(refid="lov/2015-06-19-65", member=STEP, sha256="1" * 64, quote_sha256="")
    fold.reserved = _Reserved((), [])
    fold.reserved.statement = statement
    fold.reserved.proven = [Reservation(unit=Unit(chapter="kap99"), section="§411", ledd=2,
                                        proof=CARRIER)]  # fmt: skip
    fold.default = Timing(status="dated", effective=date(2015, 10, 1), proofs=(statement,))
    fold.units[(Unit(chapter="kap99"), None)] = Timing(status="dated", effective=date(2008, 3, 7))
    (entry,) = fold.result().units
    assert (entry.timing.status, entry.timing.reason) == ("unresolved", NAMES_NO_STRUCTURE)


def test_a_proven_reserved_chapter_no_instrument_names_stays_pending() -> None:
    commencement = _fold((_text(LEDD_1, LEDD_2),), decisions=())
    kap16 = _kap16(commencement)
    assert (kap16.status, kap16.effective) == ("pending", None)
    assert commencement.section_timing("§101", "kap16", ()).status == "pending"
    assert commencement.default.effective == date(2015, 10, 1)


def test_inside_a_proven_reservation_two_naming_instruments_still_conflict() -> None:
    later = _decision(
        "forskrift/2016-01-01-1",
        "Delvis ikraftsetting av lov 20. mai 2005 nr. 28 om straff (straffeloven)",
        "2016-01-01",
        "Lovvedtaket del I kapittel 16 trer i kraft 1. januar 2016.",
        "2015-12-01 10:00",
    )
    kap16 = _kap16(_fold((_text(LEDD_1, LEDD_2),), decisions=(CHAPTER_16, later)))
    assert (kap16.status, kap16.reason) == ("unresolved", CONFLICT)
    assert {p.refid for p in kap16.proofs} >= {"forskrift/2008-03-07-225", "forskrift/2016-01-01-1"}


def test_a_naming_instrument_after_the_default_dates_the_reserved_chapter_alone() -> None:
    after = _decision(
        "forskrift/2016-01-01-1",
        "Delvis ikraftsetting av lov 20. mai 2005 nr. 28 om straff (straffeloven)",
        "2016-01-01",
        "Lovvedtaket del I kapittel 16 trer i kraft 1. januar 2016.",
        "2015-12-01 10:00",
    )
    kap16 = _kap16(_fold((_text(LEDD_1, LEDD_2),), decisions=(after,)))
    assert (kap16.status, kap16.effective) == ("dated", date(2016, 1, 1))
    assert {p.refid for p in kap16.proofs} == {"forskrift/2016-01-01-1"}


# ------------------------------------------------------------- no precedence (not C)


def test_a_default_another_instrument_also_dates_keeps_d6_whole() -> None:
    full = _decision(
        "forskrift/2015-07-01-1",
        "Ikraftsetting av lov 20. mai 2005 nr. 28 om straff (straffeloven)",
        "2015-10-01",
        "Loven trer i kraft 1. oktober 2015.",
        "2015-07-01 10:00",
    )
    commencement = _fold((_text(LEDD_1, LEDD_2),), decisions=(CHAPTER_16, full))
    assert commencement.default.effective == date(2015, 10, 1)
    kap16 = _kap16(commencement)
    assert (kap16.status, kap16.reason) == ("unresolved", CONFLICT)


# --------------------------------------------------------------------- the grammar


@pytest.mark.parametrize(
    ("sentence", "unit"),
    [
        (RESERVING, Unit(chapter="kap16")),
        ("Kapittel 9 A kan settes i kraft fra den tid Kongen bestemmer.", Unit(chapter="kap9a")),
        ("§ 12 kan setjast i kraft frå den tid Kongen fastset.", Unit(section="§12")),
        ("§ 2-6 kan settes i kraft fra den tid Kongen bestemmer.", Unit(section="§2-6")),
        ("§ 12 a kan settes i kraft fra den tid Kongen bestemmer.", Unit(section="§12a")),
        ("§ 2-6 kan settes i kraft fra den tid Kongen bestemmer", None),
        ("Kapittel 16b kan settes i kraft fra den tid Kongen bestemmer.", None),
        ("Kapittel 16 x kan settes i kraft fra den tid Kongen bestemmer.", None),
        ("§ 12 B kan settes i kraft fra den tid Kongen bestemmer.", None),
        ("§12 kan settes i kraft fra den tid Kongen bestemmer.", None),
        ("Kapittel16 kan settes i kraft fra den tid Kongen bestemmer.", None),
        ("kapittel 16 kan settes i kraft fra den tid kongen bestemmer.", None),
        ("KAPITTEL 16 KAN SETTES I KRAFT FRA DEN TID KONGEN BESTEMMER.", None),
        ("Kongen kan sette kapittel 16 i kraft.", None),
        ("Loven trer i kraft fra den tid Kongen bestemmer.", None),
        ("Del I kan settes i kraft fra den tid Kongen bestemmer.", None),
        ("Kapittel 16 kan settes i kraft fra den tid departementet bestemmer.", None),
        (f"{RESERVING} Og mer.", None),
    ],
)
def test_the_reservation_grammar_reads_one_unit_or_nothing(
    sentence: str, unit: Unit | None
) -> None:
    assert reserved_unit(sentence) == unit


# ------------------------------------------------------------------ the unit pieces


@pytest.mark.parametrize(
    ("reserved", "unit", "inside"),
    [
        (Unit(section="§5"), Unit(section="§5"), True),
        (Unit(section="§5"), Unit(section="§5", ledd=2), True),
        (Unit(section="§5"), Unit(section="§6"), False),
        (Unit(section="§5"), Unit(chapter="kap16"), False),
        (Unit(chapter="kap16"), Unit(chapter="kap16"), True),
        (Unit(chapter="kap16"), Unit(chapter="kap1"), False),
        (Unit(chapter="kap16"), Unit(section="§101"), True),
        (Unit(chapter="kap16"), Unit(section="§1"), False),
        (Unit(chapter="kap16"), Unit(), False),
    ],
)
def test_a_reserved_unit_covers_its_own_label_and_the_sections_placed_in_it(
    reserved: Unit, unit: Unit, inside: bool
) -> None:
    assert covers(reserved, unit, {"§101": "kap16", "§1": "kap1"}) is inside


def test_an_announcement_whose_own_member_is_not_proven_names_nothing() -> None:
    act = _straffeloven()
    (event, *_) = events_for(_evidence(act, (_amender(),), ()))
    assert [r.unit for r in announced([event], act.header.refid)] == [Unit(chapter="kap16")]
    unproven = event.model_copy(update={"timing": event.timing.model_copy(update={"proofs": ()})})
    assert announced([unproven], act.header.refid) == []
    assert announced([event], "lov/2000-01-01-1") == []


def test_a_reserved_section_is_dated_apart_when_the_act_holds_it() -> None:
    sentence = "§ 101 kan settes i kraft fra den tid Kongen bestemmer."
    section = _decision(
        "forskrift/2008-03-07-226",
        "Delvis ikraftsetting av lov 20. mai 2005 nr. 28 om straff (straffeloven)",
        "2008-03-07",
        "Loven § 101 trer i kraft 7. mars 2008.",
        "2008-03-11 15:35",
    )
    commencement = _fold((_text(LEDD_1, sentence),), decisions=(section,))
    timing = commencement.section_timing("§101", None, ())
    assert (timing.status, timing.effective) == ("dated", date(2008, 3, 7))
    assert _no_conflict(commencement)


def _reading(section: str | None, ledd: int | None) -> _Reserved:
    statement = Proof(refid="lov/2015-06-19-65", member=STEP, sha256="1" * 64, quote_sha256="")
    reserved = _Reserved((_text(LEDD_1, LEDD_2),), [])
    reserved.read(
        _Statement(when=None, known_from=None, published_at=None, proof=statement,
                   section=section, ledd=ledd)
    )  # fmt: skip
    return reserved


def test_a_statement_rewriting_one_ledd_reads_the_other_ledd_of_its_section() -> None:
    assert [r.unit for r in _reading("§411", 1).proven] == [Unit(chapter="kap16")]
    assert _reading("§411", 2).proven == []  # the reserving ledd itself is rewritten
    assert _reading("§412", 1).proven == []
    assert _reading(None, None).proven == []
    assert _reading("§411", None).proven == []


@pytest.mark.parametrize(
    ("instruction", "section_and_ledd"),
    [
        ("§ 411 første ledd lyde:", ("§411", 1)),
        ("§ 411 første og annet ledd lyde:", (None, None)),
    ],
)
def test_only_a_single_ledd_replacement_names_the_section_a_reservation_shares(
    instruction: str, section_and_ledd: tuple[str | None, int | None]
) -> None:
    act = _straffeloven()
    events = events_for(_evidence(act, (_rewriting(instruction),), ()))
    (statement,) = instrument_statements(act.header.refid, events)
    assert (statement.section, statement.ledd) == section_and_ledd


def test_a_statement_rewriting_a_ledd_range_never_reaches_past_a_reservation() -> None:
    act = _straffeloven()
    instrument = _rewriting("§ 411 første og annet ledd lyde:")
    events = events_for(_evidence(act, (instrument,), (CHAPTER_16,)))
    context = Decisions(documents=(CHAPTER_16,), chapter_of=INSERTED)
    commencement = baseline_commencement(act, context, events, (_text(LEDD_1, LEDD_2),))
    assert commencement.default.effective == date(2015, 10, 1)
    assert (_kap16(commencement).status, _kap16(commencement).reason) == ("unresolved", CONFLICT)


def _rewriting(instruction: str) -> Document:
    """lov 2015-06-19-65 § 1 with another instruction over the same default sentence."""
    xml = (
        '<html><body><header><dl><dd class="refid">lov/2015-06-19-65</dd>'
        '<dd class="dateInForce">2015-06-19</dd><dd class="dateOfPublication">2015-06-19 15:20</dd>'
        '<dd class="title">Lov om ikraftsetting av straffeloven 2005</dd>'
        '<dd class="changesToDocuments"><ul><li>lov/2005-05-20-28</li></ul></dd>'
        "</dl></header><main>"
        '<article class="legalArticle" data-name="§1"><h3 class="legalArticleHeader">'
        '<span class="legalArticleValue">§ 1</span></h3>'
        f'<article class="legalP">I lov 20. mai 2005 nr. 28 om straff skal {instruction}</article>'
        '<article class="legalP">Loven trer i kraft 1. oktober 2015.</article>'
        '<article class="legalP">Kapittel 16 trer i kraft samtidig.</article></article>'
        '<article class="legalArticle" data-name="§8"><h3 class="legalArticleHeader">'
        '<span class="legalArticleValue">§ 8</span></h3>'
        '<article class="legalP">Loven her trer i kraft straks.</article></article>'
        "</main></body></html>"
    )
    return parse_document(xml.encode(), "lti/2015/nl-20150619-065.xml")


# ------------------------------------------------ guard (i) has no producer in the engine

SRC = Path(__file__).resolve().parents[2] / "src" / "lovspor"


def _calls(name: str) -> list[tuple[Path, ast.Call]]:
    found = []
    for path in sorted(SRC.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            callee = getattr(node, "func", None)
            label = getattr(callee, "id", None) or getattr(callee, "attr", None)
            if isinstance(node, ast.Call) and label == name:
                found.append((path, node))
    return found


def test_nothing_in_the_engine_builds_proven_section_text() -> None:
    """Guard (i) has no producer yet: wiring one is a reviewed change that edits this test."""
    assert _calls("SectionText") == []
    assert [n for _, n in _calls("model_construct") if "SectionText" in ast.unparse(n)] == []


def test_every_engine_commencement_passes_no_section_text() -> None:
    calls = _calls("baseline_commencement")
    assert {path.name for path, _ in calls} == {"run.py", "hosts.py"}
    for _, call in calls:
        assert len(call.args) <= 3
        texts = [k.value for k in call.keywords if k.arg == "texts"]
        assert all(isinstance(v, ast.Tuple) and not v.elts for v in texts)
