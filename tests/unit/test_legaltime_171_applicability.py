"""Notebook #171: an applicability statement is not commencement (owner ruling 2026-12-01).

Rule B, made deterministic (lovspor #861, comment 7308977182, item 3): a sentence of a
commencement decision that makes a unit's application depend on a class of persons,
contracts, events or objects dates nothing and undates nothing. It is kept as a fact on the
units it names, with the digest of the sentence. The shapes are a closed list; a sentence of
any other shape is read exactly as before, so an unlisted condition still unsettles what it
could reach (ADR-0020 D6), and D6 is unchanged: no "later instrument replaces" precedence.

The positive sentences are the ones the pinned archive holds (arbeidsmiljøloven's
FOR-2005-06-17-609, naturmangfoldloven's FOR-2013-01-25-72), placed on a synthetic act.
"""

from datetime import date
from hashlib import sha256

import pytest

from lovspor.legaltime import run
from lovspor.legaltime.applicability import Applicable, applicability
from lovspor.legaltime.baseline import NAMES_NOTHING, OUTSIDE, baseline_commencement
from lovspor.legaltime.commencement import CONFLICT, Timing, resolve_timings
from lovspor.legaltime.document import Document
from lovspor.legaltime.instructions import interpret
from lovspor.legaltime.units import Unit
from tests.unit.test_legaltime_baseline import STAGED, _act, _decision
from tests.unit.test_legaltime_decisions import _law

TITLE = "Delt ikraftsetting av lov 18. juni 2021 nr. 97 om barnevern (barnevernsloven)"

CLASS_CONDITION = (
    "For arbeidstakere som på tidspunktet for lovens ordinære ikrafttreden har en særlig "
    "uavhengig stilling skal, for så vidt arbeidstakeren fortsetter i denne stillingen, lovens "
    "kapittel 15 tre i kraft 1. januar 2025."
)
NOT_APPLIED = (
    "§ 15-7 tredje ledd andre punktum får ikke anvendelse overfor midlertidig arbeidsavtale "
    "som løper på tidspunktet for lovens ordinære ikrafttreden."
)
APPLIES_FOR_CLASS = "§ 2-1 gjelder fra 1. juli 2023 for utenlandske treslag."


def _digest(sentence: str) -> str:
    return sha256(sentence.encode("utf-8")).hexdigest()


# ------------------------------------------------------------ the closed list of shapes


@pytest.mark.parametrize(
    "sentence, expected",
    [
        (
            "For arbeidstakere som på tidspunktet for lovens ordinære ikrafttreden har en særlig "
            "uavhengig stilling skal, for så vidt arbeidstakeren fortsetter i denne stillingen, "
            "lovens kapittel 10 tre i kraft 1. januar 2011.",
            Applicable(shape="class_condition", units=(Unit(chapter="kap10"),)),
        ),
        (
            "For arbeidsavtaler som er inngått før 1. juli 2024, trer § 14-9 i kraft "
            "1. januar 2026.",
            Applicable(shape="class_condition", units=(Unit(section="§14-9"),)),
        ),
        (
            "§ 14-9 femte ledd andre punktum får ikke anvendelse overfor midlertidig "
            "arbeidsavtale som løper på tidspunktet for lovens ordinære ikrafttreden.",
            Applicable(shape="not_applied", units=(Unit(section="§14-9", ledd=5, punktum=2),)),
        ),
        (
            "§ 28, § 30, § 31 og § 32 gjelder fra 1. juli 2012 for utenlandske treslag.",
            Applicable(
                shape="applies_for_class",
                units=tuple(Unit(section=f"§{n}") for n in (28, 30, 31, 32)),
            ),
        ),
        (
            "Kapittel 3 gjeld frå 1. januar 2020 for kommunane.",
            Applicable(shape="applies_for_class", units=(Unit(chapter="kap3"),)),
        ),
    ],
)
def test_each_listed_shape_is_an_applicability_statement_on_the_units_it_names(
    sentence: str, expected: Applicable
) -> None:
    assert applicability(sentence) == expected


@pytest.mark.parametrize(
    "sentence",
    [
        # real commencement, near the listed shapes: it must still date
        "§ 28, § 30, § 31 og § 32 trer i kraft fra 1. juli 2012.",
        "§ 28 gjelder fra 1. juli 2012.",
        "Paragrafane 1 til 10 gjeld frå 1. januar 2010.",
        "§ 10-12 sjette ledd trer i kraft 1. juli 2005.",
        "§ 10-2 første, andre og fjerde ledd trer likevel i kraft 1. januar 2006.",
        "Loven trer i kraft 1. januar 2006.",
        "For øvrig trer loven i kraft 1. januar 2006.",
        "Lovens kapittel 10 trer i kraft 1. januar 2011.",
        # conditions outside the closed list: read as before
        "Kapittel 10 gjelder bare for statlige virksomheter fra 1. januar 2011.",
        "For arbeidstakere i staten trer kapittel 10 i kraft 1. januar 2011.",
        "Når forordningen trer i kraft, gjelder § 5 for alle saker.",
        # a condition whose units are another act's: no attribution to this act
        "For oppsigelser som finner sted før lovens ikrafttreden, gjelder lov 4. februar 1977 "
        "nr. 4 om arbeidervern og arbeidsmiljø m.v. § 61 nr. 4.",
        "§ 5 får ikke anvendelse overfor saker etter lov 4. februar 1977 nr. 4.",
        "§ 5 gjelder fra 1. juli 2012 for saker etter § 6.",
        # a second, dated clause after the listed shape: it must still date (review of #1095)
        "For personer som er ansatt før 1. juli 2024, trer § 3 i kraft 1. januar 2010 og "
        "kapittel 7 trer i kraft 1. juli 2012.",
        "For personer som er ansatt før 1. juli 2024, trer § 3 i kraft 1. januar 2010, "
        "mens kapittel 7 trer i kraft straks.",
        "For personer som er ansatt, kapittel 7 trer i kraft 1. juli 2012, trer § 3 i kraft "
        "1. januar 2010.",
        "§ 5 får ikke anvendelse for saker om X, og kapittel 3 trer i kraft 1. juli 2010.",
        "§ 5 får ikke anvendelse for saker om X, og loven trer i kraft straks.",
        "§ 5 får ikke anvendelse for saker som er anlagt før 2010.",
        "§ 5 gjelder fra 1. juli 2012 for kommunene og loven trer i kraft straks.",
        "§ 5 gjelder fra 1. juli 2012 for kommunene og loven gjelder fra samme dag.",
        # a universal class is no condition: the sentence dates as before
        "§ 5 gjelder fra 1. juli 2012 for alle.",
        "§ 5 gjelder fra 1. juli 2012 for hele riket.",
        "§ 5 gjelder fra 1. juli 2012 for samtlige kommuner.",
        "§ 5 gjelder fra 1. juli 2012 for enhver.",
        # units the unit grammar cannot read
        "Kapittel IV gjelder fra 1. juli 2012 for utenlandske treslag.",
        "Bestemmelsen gjelder fra 1. juli 2012 for utenlandske treslag.",
    ],
)
def test_a_sentence_outside_the_closed_list_is_not_an_applicability_statement(
    sentence: str,
) -> None:
    assert applicability(sentence) is None


# ------------------------------------------- the act's commencement: facts, never dates


def _staged_with(sentence: str) -> Document:
    return _decision(
        "forskrift/2022-10-14-1739",
        TITLE,
        "2023-01-01",
        f"Loven trer i kraft 1. januar 2023, med unntak av § 2-6. {sentence}",
        "2022-10-14 14:20",
    )


def _later(body: str, title: str = TITLE) -> Document:
    return _decision("forskrift/2023-01-25-72", title, "2023-07-01", body, "2023-01-29 16:00")


def test_a_class_condition_dates_nothing_and_leaves_the_rest_of_the_decision_readable() -> None:
    commencement = baseline_commencement(_act(), (_staged_with(CLASS_CONDITION),), [])
    assert (commencement.default.status, commencement.default.effective) == (
        "dated",
        date(2023, 1, 1),
    )
    assert [e.unit for e in commencement.units] == [Unit(section="§2-6")]
    assert commencement.section_timing("§15-7", "kap15", ()).effective == date(2023, 1, 1)
    (fact,) = commencement.applicability
    assert (fact.unit, fact.shape) == (Unit(chapter="kap15"), "class_condition")
    assert fact.proof.refid == "forskrift/2022-10-14-1739"
    assert fact.proof.quote_sha256 == _digest(CLASS_CONDITION)


def test_a_not_applied_statement_is_a_fact_on_its_punktum_and_never_a_unit_dated_apart() -> None:
    commencement = baseline_commencement(_act(), (_staged_with(NOT_APPLIED),), [])
    assert commencement.default.effective == date(2023, 1, 1)
    assert not commencement.finer_than_ledd("§15-7")
    (fact,) = commencement.applicability
    assert fact.unit == Unit(section="§15-7", ledd=3, punktum=2)
    assert (fact.shape, fact.proof.quote_sha256) == ("not_applied", _digest(NOT_APPLIED))


def test_an_applicability_only_decision_leaves_the_unit_pending_with_the_fact() -> None:
    commencement = baseline_commencement(_act(), (_later(APPLIES_FOR_CLASS),), [])
    assert commencement.default.status == "pending"
    assert commencement.units == ()
    assert commencement.section_timing("§2-1", "kap2", ()).status == "pending"
    (fact,) = commencement.applicability
    assert (fact.unit, fact.shape) == (Unit(section="§2-1"), "applies_for_class")


def test_an_applicability_only_decision_under_a_full_title_never_dates_the_act_by_its_header() -> (
    None
):
    full = "Ikraftsetting av lov 18. juni 2021 nr. 97 om barnevern (barnevernsloven)"
    commencement = baseline_commencement(_act(), (_later(APPLIES_FOR_CLASS, full),), [])
    assert commencement.default.status == "pending"
    assert commencement.default.effective is None
    assert len(commencement.applicability) == 1


def test_an_applicability_statement_after_a_dated_default_neither_conflicts_nor_dates() -> None:
    commencement = baseline_commencement(_act(), (STAGED, _later(APPLIES_FOR_CLASS)), [])
    assert commencement.default.effective == date(2023, 1, 1)
    assert commencement.section_timing("§2-1", "kap2", ()).effective == date(2023, 1, 1)
    assert all(e.timing.reason != CONFLICT for e in commencement.units)


def test_d6_unchanged_a_later_applicability_statement_replaces_no_earlier_date() -> None:
    """The nml ladder: a section dated 2012, restated for a class in 2013, its chapter in 2016."""
    first = _decision(
        "forskrift/2012-06-22-588", TITLE, "2012-07-01",
        "§ 2-1 trer i kraft fra 1. juli 2012.", "2012-06-25 15:00",
    )  # fmt: skip
    restated = _decision(
        "forskrift/2013-01-25-72", TITLE, "2012-07-01",
        "§ 2-1 gjelder fra 1. juli 2012 for utenlandske treslag.", "2013-01-29 16:00",
    )  # fmt: skip
    chapter = _decision(
        "forskrift/2015-12-18-1583", TITLE, "2016-01-01",
        "Loven kapittel 2 trer i kraft 1. januar 2016.", "2015-12-18 15:50",
    )  # fmt: skip
    commencement = baseline_commencement(_act(), (first, restated, chapter), [])
    section = next(e.timing for e in commencement.units if e.unit == Unit(section="§2-1"))
    assert (section.status, section.reason) == ("unresolved", CONFLICT)
    assert {p.refid for p in section.proofs} >= {
        "forskrift/2012-06-22-588",
        "forskrift/2015-12-18-1583",
    }
    assert "forskrift/2013-01-25-72" not in {p.refid for p in section.proofs}
    assert [f.proof.refid for f in commencement.applicability] == ["forskrift/2013-01-25-72"]


@pytest.mark.parametrize(
    "sentence",
    [
        "Kapittel 15 gjelder bare for statlige virksomheter fra 1. januar 2025.",
        "For arbeidstakere i staten trer kapittel 15 i kraft 1. januar 2025.",
        "For personer som er ansatt før 1. juli 2024, trer § 2-1 i kraft 1. januar 2010 og "
        "kapittel 15 trer i kraft 1. juli 2012.",
        "§ 2-1 får ikke anvendelse for saker om X, og kapittel 15 trer i kraft 1. juli 2010.",
    ],
)
def test_an_unlisted_condition_still_unsettles_every_unit_it_could_reach(sentence: str) -> None:
    commencement = baseline_commencement(_act(), (_staged_with(sentence),), [])
    assert (commencement.default.status, commencement.default.reason) == ("unresolved", OUTSIDE)
    assert commencement.applicability == ()


def test_a_fact_in_an_unreadable_decision_is_kept_and_the_decision_still_unsettles() -> None:
    decision = _staged_with(f"{CLASS_CONDITION} § 15-7 sjette ledd trer i kraft 1. juli 2005.")
    commencement = baseline_commencement(_act(), (decision,), [])
    assert (commencement.default.status, commencement.default.reason) == ("unresolved", OUTSIDE)
    assert [f.unit for f in commencement.applicability] == [Unit(chapter="kap15")]


def test_a_universal_class_still_dates_the_units_it_names() -> None:
    commencement = baseline_commencement(
        _act(), (_later("§ 2-1 gjelder fra 1. juli 2023 for alle."),), []
    )
    section = next(e.timing for e in commencement.units if e.unit == Unit(section="§2-1"))
    assert (section.status, section.effective) == ("dated", date(2023, 7, 1))
    assert commencement.applicability == ()


def test_an_applicability_only_decision_is_not_one_that_names_nothing() -> None:
    later = _later("§ 99-9 gjelder fra 1. juli 2023 for utenlandske treslag.")
    commencement = baseline_commencement(_act(), (later,), [])
    assert commencement.default.reason != NAMES_NOTHING
    assert commencement.default.status == "pending"


# ------------------------------------------------- an amending law's operations (D5c)


def _amending(body: str, refid: str, published: str) -> Document:
    return _decision(
        refid, "Delt ikrafttredelse av lov 18. desember 2020 nr. 999 om endringer",
        "2021-07-01", body, published,
    )  # fmt: skip


def _timings(*decisions: Document) -> dict[str, Timing]:
    law = _law()
    reading = interpret(law)
    return resolve_timings(law, reading.clauses, reading.operations, decisions)


def test_an_applicability_only_decision_dates_no_operation_of_an_amending_law() -> None:
    timings = _timings(
        _amending("§ 1 gjelder fra 1. juli 2021 for utenlandske treslag.",
                  "forskrift/2021-01-01-1", "2021-01-02 10:00"),
    )  # fmt: skip
    assert timings
    assert {t.status for t in timings.values()} == {"pending"}


def test_a_later_applicability_only_decision_narrows_an_earlier_dated_operation_d6() -> None:
    timings = _timings(
        _amending("Endringsloven del I trer i kraft 1. juli 2021.",
                  "forskrift/2021-01-01-1", "2021-01-02 10:00"),
        _amending("§ 1 gjelder fra 1. juli 2021 for utenlandske treslag.",
                  "forskrift/2021-02-01-2", "2021-02-02 10:00"),
    )  # fmt: skip
    reached = [t for t in timings.values() if t.status != "pending"]
    assert reached
    assert {t.reason for t in reached} == {"narrowed by a later partial decision"}


# ----------------------------------------------------------------------- the report


def test_the_report_lists_each_fact_with_its_unit_shape_and_proof() -> None:
    commencement = baseline_commencement(_act(), (_staged_with(CLASS_CONDITION),), [])
    record = run._commencement_record(commencement)
    assert record["applicability"] == [
        {
            "unit": "kap15",
            "shape": "class_condition",
            "proof": {
                "refid": "forskrift/2022-10-14-1739",
                "member": "lti/x/2022-10-14-1739.xml",
                "sha256": commencement.applicability[0].proof.sha256,
                "quote_sha256": _digest(CLASS_CONDITION),
            },
        }
    ]


def test_the_report_carries_an_empty_list_when_no_fact_was_read() -> None:
    commencement = baseline_commencement(_act(), (STAGED,), [])
    assert run._commencement_record(commencement)["applicability"] == []
