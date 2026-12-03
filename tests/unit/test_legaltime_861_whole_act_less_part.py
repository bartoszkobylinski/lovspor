"""#861 (G1): a decision that commences the whole amending law except named parts.

``WHOLE`` is verbatim and complete from FOR-2024-11-29-2890 (pinned archive member
``lti/2024/sf-20241129-2890.xml``, sha256 ``d6897a8b…``; its digest is the replay's proof
digest, asserted below), the partial commencement of lov 29. november 2024 nr. 73. The part
intros and instruction addresses are in the shapes of that law (``lti/2024/nl-20241129-073.xml``,
sha256 ``4e6be5c5…``); the markup and the payload text are synthetic.

The shape is read literally (ADR-0020 D5, D6): one explicit date, then ``med unntak av`` and a
list of whole parts and nothing else. Every part the decision does not except is dated; an
excepted part is not reached, so its operations keep the clause's timing. Any other exception
(a unit, another act's units, a subject matter, a tail) leaves the decision unreadable.
"""

from datetime import date
from hashlib import sha256

import pytest

from lovspor.legaltime.baseline import PART_UNPLACED, baseline_commencement
from lovspor.legaltime.commencement import Decisions, resolve_timings
from lovspor.legaltime.document import Document, parse_document
from lovspor.legaltime.instructions import interpret
from lovspor.legaltime.scopes import (
    EXCEPTED_REST,
    UNPLACED,
    Scope,
    _partial_scopes,
    _scopes_of,
)
from tests.unit.test_legaltime_baseline import ACT, _act, _article, _decision

STRL = "lov/2005-05-20-28"
LAW = "lov/2024-11-29-73"
WHOLE = "Loven trer i kraft 1. desember 2024, med unntak av endringene under del V."
TITLE = (
    "Delt ikraftsetting av lov 29. november 2024 nr. 73 om endringer i konfliktrådsloven og "
    "straffeloven mv. (strafferettslige reaksjoner for ungdom)"
)
OWN = date(2024, 11, 29)
DAY = date(2024, 12, 1)
INTRO_STRL = "I lov 20. mai 2005 nr. 28 om straff gjøres følgende endringer:"
INTRO_STRPL = (
    "I lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker gjøres følgende endringer:"
)
PART_III = (
    INTRO_STRL,
    "§ 52 a fjerde ledd skal lyde:",
    "Syntetisk ledd.",
    "§ 52 b overskriften skal lyde:",
    "Syntetisk overskrift",
    "§ 52 b nytt andre ledd skal lyde:",
    "Syntetisk ledd.",
    "Nåværende andre ledd blir tredje ledd.",
    "§ 52 d bokstav a skal lyde:",
    "syntetisk bokstav, eller",
)
PART_V = (INTRO_STRL, "§ 60 oppheves.")  # synthetic: an excepted part amending the same act
CLAUSE = (
    "Loven gjelder fra den tiden Kongen bestemmer. "
    "Kongen kan sette i kraft de enkelte bestemmelsene til forskjellig tid."
)


def _section(label: str, *articles: str) -> str:
    body = "".join(f'<article class="legalP">{a}</article>' for a in articles)
    return f'<section class="section"><h2>{label}</h2>{body}</section>'


def _law(parts: tuple[tuple[str, tuple[str, ...]], ...] | None = None) -> Document:
    parts = parts or (
        ("I", (INTRO_STRPL, "§ 68 femte ledd andre punktum skal lyde:", "Syntetisk punktum.")),
        ("III", PART_III),
        ("V", PART_V),
        ("VI", (CLAUSE,)),
    )
    xml = (
        f'<html><body><header><dl><dd class="refid">{LAW}</dd>'
        '<dd class="dateInForce">Kongen bestemmer</dd>'
        '<dd class="dateOfPublication">2024-11-29 13:00</dd>'
        '<dd class="title">Lov om endringer i konfliktrådsloven og straffeloven mv.</dd>'
        "</dl></header><main>"
        + "".join(_section(label, *articles) for label, articles in parts)
        + "</main></body></html>"
    )
    return parse_document(xml.encode(), "lti/2024/nl-20241129-073.xml")


def _decided(body: str) -> Document:
    return _decision("forskrift/2024-11-29-2890", TITLE, "2024-12-01",
                     f"Delt ikraftsetting av loven. {body}", "2024-11-29 13:30")  # fmt: skip


def _timings(law: Document, body: str = WHOLE, titles: dict[str, str] | None = None) -> dict:
    reading = interpret(law)
    decisions = Decisions(documents=(_decided(body),), short_titles=titles or {})
    timings = resolve_timings(law, reading.clauses, reading.operations, decisions)
    return {op.id: (op, timings[op.id]) for op in reading.operations}


def _in_part(found: dict, part: str) -> list:
    return [(op, timing) for op, timing in found.values() if op.part == part]


def test_the_sentence_reads_one_whole_scope_less_the_part() -> None:
    (scope,) = _scopes_of(WHOLE, OWN) or []
    assert (scope.whole, scope.excluded_parts, scope.excluded, scope.when) == (
        True, ("V",), (), DAY,
    )  # fmt: skip
    assert scope.quote == WHOLE


def test_every_operation_of_a_part_not_excepted_is_dated() -> None:
    found = _timings(_law())
    part_iii = _in_part(found, "III")
    assert len(part_iii) == 5  # 52 a, 52 b heading, 52 b new ledd, its renumber, 52 d
    assert any(op.kind == "renumber" or "Nåværende" in op.instruction for op, _ in part_iii)
    for op, timing in [*part_iii, *_in_part(found, "I")]:
        assert (timing.status, timing.effective) == ("dated", DAY), op.instruction
        assert timing.proofs[-1].refid == "forskrift/2024-11-29-2890"
        assert timing.proofs[-1].quote_sha256 == sha256(WHOLE.encode()).hexdigest()
    assert {op.act for op, _ in part_iii} == {STRL}


def test_an_operation_of_the_excepted_part_keeps_the_clause_s_timing() -> None:
    ((op, timing),) = _in_part(_timings(_law()), "V")
    assert op.act == STRL
    assert (timing.status, timing.effective) == ("pending", None)
    assert [p.refid for p in timing.proofs] == [LAW]


def test_the_sentence_is_the_pinned_member_s_own() -> None:
    assert sha256(WHOLE.encode()).hexdigest() == (
        "481da8c03765947f95d4632631d593e6d4f24f90c9feb688b57b3907a3833cb9"
    )


@pytest.mark.parametrize(
    ("sentence", "parts"),
    [
        ("Loven trer i kraft 1. desember 2024, med unntak av del V.", ("V",)),
        ("Loven trer i kraft 1. desember 2024 med unntak av romertall V.", ("V",)),
        (
            "Lova trer i kraft 1. januar 2025, med unntak av endringane under del II og III.",
            ("II", "III"),
        ),
        (
            "Loven trer i kraft 1. desember 2024, med unntak av endringene i del II, IV og V.",
            ("II", "IV", "V"),
        ),
    ],
)
def test_explicit_part_lists_read(sentence: str, parts: tuple[str, ...]) -> None:
    (scope,) = _scopes_of(sentence, OWN) or []
    assert (scope.whole, scope.excluded_parts) == (True, parts)


@pytest.mark.parametrize(
    "sentence",
    [
        # a tail after the date or after the parts is never dropped
        "Loven trer i kraft 1. desember 2024 for saker som kommer inn etter dette, "
        "med unntak av endringene under del V.",
        "Loven trer i kraft 1. desember 2024, med unntak av endringene under del V, "
        "som trer i kraft 1. januar 2025.",
        "Loven trer i kraft 1. desember 2024, med unntak av endringene under del V og "
        "endringen i § 5.",
        "Loven trer i kraft 1. desember 2024 og 1. januar 2025, med unntak av del V.",
        # an exception by subject matter, by unit, or by another act's units
        "Loven trer i kraft 1. desember 2024, med unntak av lovendringene om utlegg.",
        "Loven trer i kraft 1. desember 2024, med unntak av endringene under del V nr. 3.",
        "Loven trer i kraft 1. desember 2024, med unntak av del V § 3.",
        "Loven trer i kraft 1. desember 2024, med unntak av endringen i barneloven § 56 andre "
        "ledd andre punktum.",
        "Loven trer i kraft 1. desember 2024, med unntak av endringene i straffeloven under del V.",
        # no explicit date, a range, or an unknown numeral or opening
        "Loven trer i kraft straks, med unntak av endringene under del V.",
        "Loven trer i kraft fra 1. desember 2024, med unntak av del V.",
        "Loven trer i kraft 1. desember 2024, med unntak av del V til VII.",
        "Loven trer i kraft 1. desember 2024, med unntak av del v.",
        "Loven trer i kraft 1. desember 2024, med unntak av del 5.",
        "Loven trer likevel i kraft 1. desember 2024, med unntak av del V.",
        "Endringsloven trer i kraft 1. desember 2024, med unntak av del V.",
        "Loven trer i kraft 1. desember 2024, unntatt del V.",
        # the same part twice
        "Loven trer i kraft 1. desember 2024, med unntak av del V, V.",
        "Loven trer i kraft 1. desember 2024, med unntak av del V og V.",
    ],
)
def test_sentences_outside_the_shape_are_refused(sentence: str) -> None:
    assert _scopes_of(sentence, OWN) is None


def test_a_refused_sentence_leaves_every_operation_unresolved() -> None:
    tail = WHOLE.replace("del V.", "del V, som trer i kraft 1. januar 2025.")
    for op, timing in _timings(_law(), tail).values():
        assert (timing.status, timing.reason) == (
            "unresolved", "partial decision outside the grammar",
        ), op.instruction  # fmt: skip


def test_excepting_a_part_the_law_does_not_have_dates_nothing() -> None:
    absent = WHOLE.replace("del V.", "del IX.")
    for _, timing in _timings(_law(), absent).values():
        assert (timing.status, timing.reason) == (
            "unresolved", "partial decision names no part or section of the law",
        )  # fmt: skip


@pytest.mark.parametrize(
    ("other", "reason"),
    [
        (
            "Loven del III trer i kraft 1. desember 2024.",
            "partial decision names no part or section of the law",
        ),
        (WHOLE, "partial decision outside the grammar"),  # review round 2: two whole sentences
    ],
)
def test_an_absent_excepted_part_is_not_rescued_by_another_scope(other: str, reason: str) -> None:
    """Another sentence naming a real part never lets the whole-law date pass an absent part."""
    body = f"{WHOLE.replace('del V.', 'del IX.')} {other}"
    for op, timing in _timings(_law(), body).values():
        assert (timing.status, timing.reason) == ("unresolved", reason), op.instruction


@pytest.mark.parametrize("label", ["IVA", "IV A", "VI A", "V.", "V A"])
def test_a_label_that_only_begins_with_a_numeral_is_unplaced(label: str) -> None:
    (op,) = [o for o in interpret(_law()).operations if o.part == "V"]
    scope = Scope(whole=True, excluded_parts=("V",), when=DAY, quote=WHOLE)
    assert scope.reach(op.model_copy(update={"part": label})) == "unknown"


def test_a_lower_case_part_label_is_read_as_its_numeral() -> None:
    (op,) = [o for o in interpret(_law()).operations if o.part == "V"]
    scope = Scope(whole=True, excluded_parts=("V",), when=DAY, quote=WHOLE)
    assert scope.reach(op.model_copy(update={"part": "v"})) == "excluded"
    assert scope.reach(op.model_copy(update={"part": "iii"})) == "covers"


def test_an_operation_outside_any_part_cannot_be_placed() -> None:
    (op,) = [o for o in interpret(_law()).operations if o.part == "V"]
    scope = Scope(whole=True, excluded_parts=("V",), when=DAY, quote=WHOLE)
    assert scope.reach(op) == "excluded"
    assert scope.reach(op.model_copy(update={"part": "III"})) == "covers"
    assert scope.reach(op.model_copy(update={"part": ""})) == "unknown"
    assert scope.reach(op.model_copy(update={"part": "Kapittel 2."})) == "unknown"
    assert Scope(whole=True, when=DAY, quote=WHOLE).reach(op.model_copy(update={"part": ""})) == (
        "covers"
    )


def test_a_lead_part_operation_is_unplaced_by_the_decision() -> None:
    lead = (("", (INTRO_STRL, "§ 61 oppheves.")), ("III", PART_III), ("V", PART_V))
    found = _timings(_law(lead))
    (_, timing), *_ = [(op, t) for op, t in found.values() if op.part == ""]
    assert (timing.status, timing.reason) == ("unresolved", UNPLACED)


def test_excluded_parts_belong_to_a_whole_scope_only() -> None:
    with pytest.raises(ValueError, match="whole act"):
        Scope(part="III", excluded_parts=("V",), when=DAY, quote=WHOLE)


@pytest.mark.parametrize("label", ["V", "IX"])
def test_the_act_s_own_commencement_is_not_placed_by_a_part_exception(label: str) -> None:
    """For an enacted act, whose part ``del V`` names is unstated: the fold refuses it."""
    body = '<section class="section"><h2>V</h2>' + _article("§1", "A.") + "</section>"
    decision = _decision(
        "forskrift/2022-10-14-1739",
        "Delt ikraftsetting av lov 18. juni 2021 nr. 97 om barnevern (barnevernsloven)",
        "2023-01-01",
        f"Loven trer i kraft 1. januar 2023, med unntak av del {label}.",
        "2022-10-14 14:20",
    )
    commencement = baseline_commencement(_act(ACT, body=body), (decision,), [])
    assert (commencement.default.status, commencement.default.reason) == (
        "unresolved", PART_UNPLACED,
    )  # fmt: skip


# Review round 2 (2026-12-03): a remainder or a second whole sentence beside a part exception.
@pytest.mark.parametrize(
    "rest",
    [
        "Loven for øvrig trer i kraft 1. januar 2025.",
        "De andre bestemmelsene i loven trer i kraft 1. januar 2025.",
    ],
)
def test_a_remainder_beside_a_part_exception_never_dates_the_excepted_part(rest: str) -> None:
    """Whether "for øvrig" means the excepted part V or nothing at all, the decision does not
    say (ADR-0020 D6: an ambiguous attribution stays unresolved). The other parts keep the date."""
    found = _timings(_law(), body=f"{WHOLE} {rest}")
    ((_, excepted),) = _in_part(found, "V")
    assert (excepted.status, excepted.effective, excepted.reason) == (
        "unresolved", None, EXCEPTED_REST,
    )  # fmt: skip
    for _, timing in [*_in_part(found, "I"), *_in_part(found, "III")]:
        assert (timing.status, timing.effective) == ("dated", DAY)


def test_a_remainder_beside_a_unit_exception_never_dates_the_excepted_unit() -> None:
    """#1123's whole-law sentence excepting a unit is the same shape: "for øvrig" is unstated."""
    whole = "Loven trer i kraft 1. desember 2024, med unntak av § 60."
    found = _timings(_law(), body=f"{whole} Loven for øvrig trer i kraft 1. januar 2025.")
    ((_, excepted),) = _in_part(found, "V")
    assert (excepted.status, excepted.reason) == ("unresolved", EXCEPTED_REST)


def test_two_whole_law_sentences_refuse_the_decision() -> None:
    second = "Loven trer i kraft 1. januar 2025, med unntak av del III."
    assert _scopes_of(second, OWN) is not None  # each sentence alone is read
    assert _partial_scopes([WHOLE, second], OWN) is None
    found = _timings(_law(), body=f"{WHOLE} {second}")
    assert {(t.status, t.reason) for _, t in found.values()} == {
        ("unresolved", "partial decision outside the grammar")
    }


def test_excepting_one_real_and_one_absent_part_dates_nothing() -> None:
    found = _timings(_law(), body=WHOLE.replace("del V.", "del V og IX."))
    assert {(t.status, t.effective) for _, t in found.values()} == {("unresolved", None)}


# Review round 5 (2026-12-03): a second date for a part the whole-law sentence dates conflicts.
SINGLE = (
    ("II", (INTRO_STRL, "§ 27 oppheves.", "§ 28 oppheves.")),
    ("V", PART_V),
    ("VI", (CLAUSE,)),
)
JAN = "Loven trer i kraft 1. januar 2021, med unntak av endringene under del V."
SECOND_FOR_27 = [
    "Loven del II, endringene i straffeloven § 27, trer i kraft 1. mars 2021.",
    "Følgende endringer trer i kraft 1. mars 2021: Loven del II § 27.",
    "Loven del II, endringene i lov 20. mai 2005 nr. 28 om straff § 27, trer i kraft 1. mars 2021.",
]


def _by_section(body: str) -> dict[str | None, tuple[str, date | None, str]]:
    found = _timings(_law(SINGLE), body=body, titles={STRL: "straffeloven"})
    return {op.address.section: (t.status, t.effective, t.reason) for op, t in found.values()}


@pytest.mark.parametrize("second", SECOND_FOR_27)
def test_a_specific_date_beside_the_whole_law_less_a_part_conflicts(second: str) -> None:
    """The whole-law sentence dates § 27 (part II is not excepted); another sentence gives it
    another date. Neither is the more specific evidence: the operation stays unresolved."""
    found = _by_section(f"{JAN} {second}")
    assert found["§27"] == ("unresolved", None, "conflicting commencement decisions")
    assert found["§28"] == ("dated", date(2021, 1, 1), "")


def test_a_specific_scope_agreeing_with_the_whole_law_less_a_part_dates() -> None:
    same = SECOND_FOR_27[0].replace("1. mars 2021", "1. januar 2021")
    assert _by_section(f"{JAN} {same}")["§27"] == ("dated", date(2021, 1, 1), "")


def test_a_scope_inside_the_excepted_part_dates_it() -> None:
    found = _by_section(f"{JAN} Loven del V trer i kraft 1. mars 2021.")
    assert found["§60"] == ("dated", date(2021, 3, 1), "")
    assert found["§27"] == ("dated", date(2021, 1, 1), "")
