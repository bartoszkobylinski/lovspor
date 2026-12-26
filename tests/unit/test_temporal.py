"""Unit tests for serving-side not-in-force classification (ADR-0009 T0).

Fixture note lines are verbatim from the lovverk corpus at ``24ce112aa``
(burettslagslova, cotif-loven, bilansvarslova, opplæringslova, advokatloven)
— the measured shapes the ADR names, not invented ones.
"""

from datetime import UTC, date, datetime, tzinfo
from pathlib import Path

import pytest
from pydantic import ValidationError

from lovspor import temporal
from lovspor.rendering.markdown_renderer import NOT_IN_FORCE_CLASSES, render_markdown
from lovspor.temporal import (
    AmendmentEvent,
    CommencementKind,
    InForceStatus,
    MarkerClass,
    NeverInForceMarker,
    Provenance,
    TemporalDerivationError,
    TemporalNotice,
    TemporalProblemKind,
    append_notice,
    build_notice,
    count_source_amendment_notes,
    derive_temporal_layer,
    derive_temporal_layer_from_source,
    evaluation_date_today,
    extract_events,
    extract_never_in_force,
    in_force_at,
    render_notice,
)

EVAL = date(2026, 8, 14)

# lover/burettslagslova-brl.md:815 — nynorsk periphrastic future + delegated
# commencement. The notebook prototype missed this form entirely.
PERIPHRASTIC_PENDING = (
    "> **Vert endra** ved lov [19 juni 2026 nr. 48](lov/2026-06-19-48) "
    "(i kraft frå den tid Kongen bestemmer).\n"
)

# lover/cotif-loven.md:41 — ADR-0009 fixture: the relative marker carries two
# years that belong to a referenced instrument and MUST NOT resolve to a date.
COTIF_RELATIVE = (
    "> Endret ved [lov 19 juni 2009 nr. 107](lov/2009-06-19-107) "
    "(ikr. 3 sep 2010 iflg. [res. 3 sep 2010 nr. 1239](forskrift/2010-09-03-1239)). "
    "**Endres** ved lov [20 juni 2023 nr. 81](lov/2023-06-20-81) "
    "(i kraft samtidig som endringene av 30. september 2015 og 26. september 2018 "
    "i Overenskomst om internasjonal jernbanetrafikk iflg. "
    "[res. 20 juni 2023 nr. 957](forskrift/2023-06-20-957)).\n"
)

# lover/bilansvarslova-bal.md:214 — head verb uses ``med`` for ``ved``, four
# past events with arrived dates, then one announced pending event. Kind and
# announced-ness resolve from the nearest preceding verb, never the head verb.
MIXED_MED_NOTE = (
    "> Endra med lover [27 nov 1992 nr. 113](lov/1992-11-27-113) (ikr. 1 jan 1994), "
    "[21 juni 2002 nr. 41](lov/2002-06-21-41) (ikr. 1 jan 2003), "
    "[8 juni 2007 nr. 19](lov/2007-06-08-19) (ikr. 11 juni 2007), "
    "[26 mai 2020 nr. 46](lov/2020-05-26-46) (ikr. 1 jan 2021 iflg. "
    "[res. 26 mai 2020 nr. 1054](forskrift/2020-05-26-1054)). "
    "**Vert endra** ved lov [20 juni 2025 nr. 80](lov/2025-06-20-80) "
    "(i kraft frå den tid Kongen bestemmer).\n"
)

# lover/opplæringslova.md:101 — announced amendment with an explicit future
# commencement date, after past events including the same act twice with two
# scoped dates (partial commencement; must not collapse).
DATED_FUTURE_NOTE = (
    "> Endra ved lover [25 juni 2024 nr. 53](lov/2024-06-25-53) "
    "(i kraft 1 juli 2024 iflg. [res. 25 juni 2024 nr. 1212](forskrift/2024-06-25-1212)), "
    "[25 juni 2024 nr. 53](lov/2024-06-25-53) (i kraft 1 juli 2026), "
    "[12 juni 2026 nr. 22](lov/2026-06-12-22) (i kraft 1 juli 2026 iflg. "
    "[res. 12 juni 2026 nr. 1076](forskrift/2026-06-12-1076)). "
    "**Vert endra** ved lov [12 juni 2026 nr. 22](lov/2026-06-12-22) "
    "(i kraft 1 juli 2028).\n"
)

PAST_DATED_NOTE = "> Endret ved lov [21 juni 2002 nr. 41](lov/2002-06-21-41) (ikr. 1 jan 2003).\n"

ABSENT_MARKER_NOTE = "> Endret ved lov [17 juni 2005 nr. 62](lov/2005-06-17-62).\n"

FUTURE_DATED_PAST_TENSE_NOTE = (
    "> Endret ved lov [12 juni 2026 nr. 22](lov/2026-06-12-22) (i kraft 15 august 2026).\n"
)

# lover/advokatloven.md:383 — footnote body line for a provision never brought
# into force.
NEVER_IN_FORCE_DOC = (
    "### § 12. Organisering av advokatvirksomhet\n"
    "\n"
    "Advokatvirksomhet kan organiseres.1\n"
    "\n"
    "1 Tredje ledd er ikke satt i kraft (i kraft fra den tid Kongen bestemmer).\n"
)


# lover/skatteloven-sktl.md, § 6-83: the note quotes the section it repeals, a list whose
# items the law marks (1) and (2).
REPEALED_LIST_NOTE = (
    "> Opphevet ved [lov 9 des 2011 nr. 52](lov/2011-12-09-52) (f o m inntektsåret 2012). "
    "Paragrafen lød før oppheving:\n"
    ">\n> - (1) Skattyter gis særfradrag.\n> - (2) Kostnader gir bare rett til særfradrag.\n"
)

# Same shape, but the law marks the items with a letter rather than a digit.
REPEALED_LETTERED_LIST_NOTE = (
    "> Opphevet ved [lov 9 des 2011 nr. 52](lov/2011-12-09-52) (f o m inntektsåret 2012). "
    "Paragrafen lød før oppheving:\n"
    ">\n> - (a) Skattyter gis særfradrag.\n> - (b) Kostnader gir bare rett til særfradrag.\n"
)


def _doc(note: str, heading: str = "### § 1. Formål") -> str:
    return f"{heading}\n\nLovtekst.\n\n{note}"


def test_evaluation_date_uses_norwegian_calendar_day(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """UTC and Norway have different dates around midnight in winter."""

    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> datetime:
            assert getattr(tz, "key", None) == "Europe/Oslo"
            instant = cls(2026, 1, 1, 23, 30, tzinfo=UTC)
            return instant.astimezone(tz)

    monkeypatch.setattr(temporal, "datetime", FixedDatetime)

    assert evaluation_date_today() == date(2026, 1, 2)


class TestExtractEvents:
    def test_periphrastic_future_is_announced_pending(self) -> None:
        events = extract_events(_doc(PERIPHRASTIC_PENDING))
        assert len(events) == 1
        event = events[0]
        assert event.announced is True
        assert event.kind == "amended"
        assert event.marker_class is MarkerClass.PENDING_INDETERMINATE
        assert event.valid_from is None
        assert event.amending_act == "19 juni 2026 nr. 48"

    def test_relative_marker_never_resolves_to_a_date(self) -> None:
        events = extract_events(_doc(COTIF_RELATIVE))
        assert len(events) == 2
        past, announced = events
        assert past.announced is False
        assert past.marker_class is MarkerClass.EXPLICIT_DATE
        assert past.valid_from == date(2010, 9, 3)
        assert announced.announced is True
        assert announced.marker_class is MarkerClass.RELATIVE
        assert announced.valid_from is None

    def test_mixed_med_note_attributes_by_nearest_verb(self) -> None:
        events = extract_events(_doc(MIXED_MED_NOTE))
        assert len(events) == 5
        assert [e.announced for e in events] == [False, False, False, False, True]
        assert events[0].valid_from == date(1994, 1, 1)
        assert events[4].marker_class is MarkerClass.PENDING_INDETERMINATE

    def test_partial_commencement_keeps_separate_events(self) -> None:
        events = extract_events(_doc(DATED_FUTURE_NOTE))
        same_act = [e for e in events if e.amending_act == "25 juni 2024 nr. 53"]
        assert {e.valid_from for e in same_act} == {date(2024, 7, 1), date(2026, 7, 1)}

    def test_continued_note_keeps_all_events_and_starting_source_line(self) -> None:
        markdown = (
            "### § 3. Virkeområde\n\nLovtekst.\n\n"
            "> Endret ved lov [1 januar 2020 nr. 1](lov/2020-01-01-1) "
            "(ikr. 2 januar 2020),\n"
            "> [3 februar 2021 nr. 2](lov/2021-02-03-2) "
            "(i kraft 4 mars 2021).\n"
        )

        events = extract_events(markdown)

        assert [event.amending_act for event in events] == [
            "1 januar 2020 nr. 1",
            "3 februar 2021 nr. 2",
        ]
        assert [event.valid_from for event in events] == [
            date(2020, 1, 2),
            date(2021, 3, 4),
        ]
        assert {event.source_line for event in events} == {5}

    def test_note_after_continuation_is_not_skipped(self) -> None:
        markdown = (
            "### § 3. Virkeområde\n\n"
            "> Endret ved lov [1 januar 2020 nr. 1](lov/2020-01-01-1)\n"
            "> (ikr. 2 januar 2020).\n"
            "Mellomtekst.\n"
            "> Endret ved lov [3 februar 2021 nr. 2](lov/2021-02-03-2) "
            "(ikr. 4 mars 2021).\n"
        )

        assert [event.amending_act for event in extract_events(markdown)] == [
            "1 januar 2020 nr. 1",
            "3 februar 2021 nr. 2",
        ]

    def test_announced_with_future_date(self) -> None:
        events = extract_events(_doc(DATED_FUTURE_NOTE))
        assert events[-1].announced is True
        assert events[-1].marker_class is MarkerClass.EXPLICIT_DATE
        assert events[-1].valid_from == date(2028, 7, 1)

    def test_absent_marker_is_absent_not_guessed(self) -> None:
        events = extract_events(_doc(ABSENT_MARKER_NOTE))
        assert len(events) == 1
        assert events[0].marker_class is MarkerClass.ABSENT
        assert events[0].valid_from is None

    def test_unrecognised_marker_yields_no_date(self) -> None:
        note = (
            "> Endres ved lov [1 jan 2027 nr. 1](lov/2027-01-01-1) "
            "(i kraft når departementet bestemmer).\n"
        )
        events = extract_events(_doc(note))
        assert events[0].marker_class is MarkerClass.UNRECOGNISED
        assert events[0].valid_from is None

    def test_non_commencement_parenthetical_does_not_supply_a_date(self) -> None:
        note = (
            "> Endret ved lov [1 jan 2027 nr. 1](lov/2027-01-01-1) "
            "(se også forskrift 2 februar 2028 nr. 3).\n"
        )
        events = extract_events(_doc(note))
        assert len(events) == 1
        assert events[0].marker_class is MarkerClass.NOT_A_COMMENCEMENT_MARKER
        assert events[0].valid_from is None

    def test_the_mark_of_a_list_item_is_no_marker(self) -> None:
        layer = derive_temporal_layer(_doc(REPEALED_LIST_NOTE))

        assert [event.raw_marker for event in layer.events] == ["(f o m inntektsåret 2012)"]
        assert not [
            problem.raw_value for problem in layer.problems if problem.raw_value in ("(1)", "(2)")
        ]

    def test_the_mark_of_a_lettered_list_item_is_no_marker(self) -> None:
        layer = derive_temporal_layer(_doc(REPEALED_LETTERED_LIST_NOTE))

        assert [event.raw_marker for event in layer.events] == ["(f o m inntektsåret 2012)"]
        assert not [
            problem.raw_value for problem in layer.problems if problem.raw_value in ("(a)", "(b)")
        ]

    def test_a_marker_behind_a_dash_is_read(self) -> None:
        note = "> Endret ved lov [1 jan 2026 nr. 1](lov/2026-01-01-1) - (ikr. 1 feb 2026).\n"

        assert extract_events(_doc(note))[0].valid_from == date(2026, 2, 1)

    def test_supporting_link_is_not_an_amending_act(self) -> None:
        note = (
            "> Endres ved lov [1 januar 2027 nr. 1](lov/2027-01-01-1) "
            "(i kraft 1 februar 2027), se "
            "[Prop. 1 L](https://www.regjeringen.no/no/dokumenter/prop.-1-l/id1/).\n"
        )

        events = extract_events(_doc(note))

        assert [event.amending_act for event in events] == ["1 januar 2027 nr. 1"]

    def test_prefixed_commencement_marker_is_pending_indeterminate(self) -> None:
        note = (
            "> Oppheves ved lov [19 juni 2009 nr. 100](lov/2009-06-19-100) "
            "(nr. 9 oppheves, ikr. fra den tid Kongen bestemmer).\n"
        )

        events = extract_events(_doc(note))

        assert len(events) == 1
        assert events[0].marker_class is MarkerClass.PENDING_INDETERMINATE
        assert events[0].valid_from is None

    def test_invalid_calendar_date_fails_loudly(self) -> None:
        # CPython's ValueError wording changed in 3.14 ("day is out of range
        # for month" -> "day 31 must be in range 1..28 for month 2 in year
        # 2027"); match the stable substring, not one interpreter's phrasing.
        note = "> Endres ved lov [1 jan 2027 nr. 1](lov/2027-01-01-1) (i kraft 31 februar 2027).\n"
        with pytest.raises(ValueError, match=r"(?i)day.*range"):
            extract_events(_doc(note))

    def test_ordinary_prose_is_not_parsed_as_an_amendment_note(self) -> None:
        markdown = (
            "### § 1. Formål\n\n"
            "Loven endres ved lov 1 januar 2027 nr. 1, men dette er vanlig brødtekst.\n"
        )
        assert extract_events(markdown) == []

    def test_provision_attribution_tracks_headings(self) -> None:
        markdown = (
            "### § 1. Formål\n\nTekst.\n\n### § 2. Virkeområde\n\nTekst.\n\n" + PERIPHRASTIC_PENDING
        )
        events = extract_events(markdown)
        assert events[0].provision == "§ 2"

    def test_scope_prefixed_note(self) -> None:
        note = (
            "> Kapitlet tilføyd ved lov [17 juni 2005 nr. 62](lov/2005-06-17-62) "
            "(ikr. 1 jan 2006).\n"
        )
        events = extract_events(_doc(note))
        assert events[0].kind == "inserted"
        assert events[0].scope == "chapter"


class TestInForceAt:
    def test_dated_past_is_in_force(self) -> None:
        event = _event(MarkerClass.EXPLICIT_DATE, valid_from=date(2003, 1, 1))
        assert in_force_at(event, EVAL) is InForceStatus.IN_FORCE

    def test_dated_future_is_not_in_force(self) -> None:
        event = _event(MarkerClass.EXPLICIT_DATE, valid_from=date(2028, 7, 1))
        assert in_force_at(event, EVAL) is InForceStatus.NOT_IN_FORCE

    def test_commencement_day_itself_is_in_force(self) -> None:
        event = _event(MarkerClass.EXPLICIT_DATE, valid_from=EVAL)
        assert in_force_at(event, EVAL) is InForceStatus.IN_FORCE

    def test_pending_is_not_in_force(self) -> None:
        event = _event(MarkerClass.PENDING_INDETERMINATE)
        assert in_force_at(event, EVAL) is InForceStatus.NOT_IN_FORCE

    @pytest.mark.parametrize(
        "marker_class",
        [
            MarkerClass.RELATIVE,
            MarkerClass.UNRECOGNISED,
            MarkerClass.NOT_A_COMMENCEMENT_MARKER,
            MarkerClass.ABSENT,
        ],
    )
    def test_epistemic_classes_are_indeterminate(self, marker_class: MarkerClass) -> None:
        assert in_force_at(_event(marker_class), EVAL) is InForceStatus.INDETERMINATE

    def test_total_over_every_marker_class(self) -> None:
        for marker_class in MarkerClass:
            valid_from = EVAL if marker_class is MarkerClass.EXPLICIT_DATE else None
            status = in_force_at(_event(marker_class, valid_from=valid_from), EVAL)
            assert isinstance(status, InForceStatus)


class TestAmendmentEventValidation:
    def test_explicit_date_requires_valid_from(self) -> None:
        with pytest.raises(ValidationError, match="valid_from is set exactly"):
            _event(MarkerClass.EXPLICIT_DATE)

    def test_non_dated_marker_rejects_valid_from(self) -> None:
        with pytest.raises(ValidationError, match="valid_from is set exactly"):
            _event(MarkerClass.UNRECOGNISED, valid_from=EVAL)

    def test_canonical_kind_must_match_structural_marker_class(self) -> None:
        event = _event(MarkerClass.ABSENT)
        data = event.model_dump()
        data["commencement_kind"] = CommencementKind.DATED

        with pytest.raises(ValidationError, match="commencement_kind must match"):
            AmendmentEvent.model_validate(data)

    def test_provenance_must_match_structural_marker_class(self) -> None:
        event = _event(MarkerClass.ABSENT)
        data = event.model_dump()
        data["provenance"] = Provenance.SOURCE_EXPLICIT

        with pytest.raises(ValidationError, match="provenance must match"):
            AmendmentEvent.model_validate(data)


class TestTemporalLayer:
    def test_linked_event_carries_canonical_fact_and_provenance(self) -> None:
        layer = derive_temporal_layer(
            _doc(
                "> Endret ved lov [21 juni 2019 nr. 24](lov/2019-06-21-24) "
                "(ikr. 1 jan 2020 iflg. "
                "[res. 21 juni 2019 nr. 806](forskrift/2019-06-21-806)).\n"
            ),
            document_ref="lov/2000-01-01-1",
            expected_note_count=1,
        )

        assert layer.document_ref == "lov/2000-01-01-1"
        assert layer.notes_seen == 1
        assert layer.problems == []
        assert len(layer.events) == 1
        event = layer.events[0]
        assert event.amending_act_ref == "lov/2019-06-21-24"
        assert event.commencement_instrument == "forskrift/2019-06-21-806"
        assert event.commencement_kind is CommencementKind.DATED
        assert event.provenance is Provenance.SOURCE_EXPLICIT

    def test_absent_marker_is_canonical_unknown_with_derived_provenance(self) -> None:
        event = derive_temporal_layer(_doc(ABSENT_MARKER_NOTE)).events[0]

        assert event.commencement_kind is CommencementKind.UNKNOWN
        assert event.provenance is Provenance.DETERMINISTICALLY_DERIVED

    def test_relative_marker_is_ambiguous_not_dated(self) -> None:
        announced = derive_temporal_layer(_doc(COTIF_RELATIVE)).events[-1]

        assert announced.commencement_kind is CommencementKind.AMBIGUOUS
        assert announced.provenance is Provenance.SOURCE_EXPLICIT
        assert announced.valid_from is None

    def test_note_count_mismatch_fails_closed(self) -> None:
        with pytest.raises(TemporalDerivationError, match="note count mismatch"):
            derive_temporal_layer(_doc(PAST_DATED_NOTE), expected_note_count=2)

    def test_unparsed_change_note_is_counted_and_preserved_as_problem(self) -> None:
        markdown = "### § 4\n\n> Opphevet. Paragrafen lød før oppheving:\n>\n> Tidligere ordlyd.\n"

        layer = derive_temporal_layer(markdown)

        assert layer.notes_seen == 1
        assert layer.events == []
        assert [problem.kind for problem in layer.problems] == [
            TemporalProblemKind.UNRECOGNISED_NOTE,
            TemporalProblemKind.NO_AMENDING_ACT,
        ]
        assert [problem.model_dump(mode="json") for problem in layer.problems] == [
            {
                "kind": "unrecognised_note",
                "provision": "§ 4",
                "source_line": 3,
                "raw_value": "Opphevet. Paragrafen lød før oppheving:  Tidligere ordlyd.",
            },
            {
                "kind": "no_amending_act",
                "provision": "§ 4",
                "source_line": 3,
                "raw_value": "Opphevet. Paragrafen lød før oppheving:  Tidligere ordlyd.",
            },
        ]

    def test_unrecognised_linked_note_never_disappears_silently(self) -> None:
        markdown = "### § 4\n\n> Amended by [Protocol No. 14](lov/2005-06-10-49).\n"

        layer = derive_temporal_layer(markdown)

        assert layer.events == []
        assert [problem.kind for problem in layer.problems] == [
            TemporalProblemKind.UNRECOGNISED_NOTE
        ]
        assert "Protocol No. 14" in (layer.problems[0].raw_value or "")

    def test_source_note_count_uses_changes_to_parent_class_token(self) -> None:
        xml = b"""\
<html><body>
  <article class="legalArticle changesToParent">First</article>
  <article class="changesToParent">Second</article>
  <article class="changesToDocuments">Not a parent note</article>
</body></html>
"""

        assert count_source_amendment_notes(xml) == 2

    @pytest.mark.parametrize(
        "elided_class", ["futureLegalArticle", "futuretitle", "futureLegalArticleHeader"]
    )
    def test_source_note_count_skips_notes_inside_elided_future_markup(
        self, elided_class: str
    ) -> None:
        """A changesToParent inside not-yet-in-force markup annotates the
        PARENT act's proposed text, which the renderer deliberately elides
        before the walk — so the independent count must live in the same
        universe the corpus publishes, or every endringslov carrying one
        fails the reconciliation gate (issue #235: 7 acts, 9 such notes,
        the first production gate failure)."""
        xml = (
            b"<html><body><main>"
            b'<article class="' + elided_class.encode() + b'" id="kapittel-1-fp-1">'
            b'<article class="legalP">Proposed text for the parent act.</article>'
            b'<article class="changesToParent">Endret ved lov inside.</article>'
            b"</article>"
            b'<article class="changesToParent">Endret ved lov outside.</article>'
            b"</main></body></html>"
        )

        assert count_source_amendment_notes(xml) == 1

    def test_source_note_count_universe_is_the_renderers_elision_set(self) -> None:
        """One definition, imported — a class added to the renderer's
        elision set must narrow the count with no second edit (the
        shared-definition lesson of PR #230's refspec parser)."""
        assert temporal._ELIDED_SOURCE_CLASSES is NOT_IN_FORCE_CLASSES

    def test_source_note_count_skips_note_that_is_itself_future_markup(self) -> None:
        xml = b"""\
<html><body>
  <article class="changesToParent futureLegalArticle">Future note</article>
  <article class="changesToParent">Published note</article>
</body></html>
"""

        assert count_source_amendment_notes(xml) == 1

    def test_source_note_count_skips_note_below_nested_future_wrapper(self) -> None:
        xml = b"""\
<html><body>
  <section class="section futuretitle highlighted">
    <div class="wrapper">
      <article class="legalArticle changesToParent selected">Future note</article>
    </div>
  </section>
  <article class="legalArticle changesToParent selected">Published note</article>
</body></html>
"""

        assert count_source_amendment_notes(xml) == 1

    def test_gate_in_miniature_future_note_reconciles_against_own_render(self) -> None:
        """The issue #235 shape end to end: source XML whose only extra
        note is future-markup must reconcile strictly against its own
        render — the exact question the sync gate asks per document."""
        xml = (
            "<html><body><main>"
            '<section class="section" id="kapittel-1">'
            '<article class="legalArticle" id="kapittel-1-paragraf-1">'
            '<h2 class="legalArticleHeader">§ 1. Endringer</h2>'
            '<article class="legalP">I lov gjøres endringer.</article>'
            "</article>"
            '<article class="futureLegalArticle" id="kapittel-1-fp-1">'
            '<article class="legalP">Foreslått tekst.</article>'
            '<article class="changesToParent">Endret ved '
            '<a href="lov/2015-04-10-17">lov 10 apr 2015 nr. 17</a> (ikr. 1 jan 2016).'
            "</article></article>"
            "</section></main></body></html>"
        ).encode()

        markdown = render_markdown(xml)

        layer = derive_temporal_layer_from_source(xml, markdown, strict=True)

        assert layer.notes_seen == 0

    def test_source_reconciliation_keeps_published_note_beside_future_note(self) -> None:
        xml = (
            b"<html><body><main>\n"
            b'  <article class="legalArticle">\n'
            b'    <h2 class="legalArticleHeader">&#167; 1. Endringer</h2>\n'
            b'    <article class="changesToParent">Endret ved lov '
            b'<a href="lov/2020-01-01-1">1 januar 2020 nr. 1</a> '
            b"(ikr. 2 januar 2020).</article>\n"
            b"  </article>\n"
            b'  <article class="futureLegalArticle">\n'
            b'    <article class="changesToParent">Endret ved lov '
            b'<a href="lov/2027-01-01-2">1 januar 2027 nr. 2</a>.</article>\n'
            b"  </article>\n"
            b"</main></body></html>\n"
        )

        markdown = render_markdown(xml)
        layer = derive_temporal_layer_from_source(xml, markdown)

        assert count_source_amendment_notes(xml) == 1
        assert layer.notes_seen == 1
        assert [event.amending_act_ref for event in layer.events] == ["lov/2020-01-01-1"]

    def test_temporal_parser_version_marks_note_universe_change(self) -> None:
        assert temporal.TEMPORAL_PARSER_VERSION == 2

    def test_source_note_count_rejects_malformed_xml(self) -> None:
        with pytest.raises(TemporalDerivationError, match="malformed XML"):
            count_source_amendment_notes(b"<html><article></html>")

    @pytest.mark.parametrize("xml", [b"", b"<html>\xff</html>"])
    def test_source_note_count_rejects_empty_or_malformed_utf8(self, xml: bytes) -> None:
        with pytest.raises(TemporalDerivationError, match="malformed XML"):
            count_source_amendment_notes(xml)

    def test_source_note_count_does_not_expand_external_entities(self, tmp_path: Path) -> None:
        payload = tmp_path / "injected.xml"
        payload.write_text(
            '<article class="changesToParent">injected note</article>',
            encoding="utf-8",
        )
        xml = (
            f'<!DOCTYPE html [<!ENTITY injected SYSTEM "{payload.as_uri()}">]>'
            "<html><body>&injected;</body></html>"
        ).encode()

        assert count_source_amendment_notes(xml) == 0

    def test_source_note_count_rejects_entity_expansion_bomb(self) -> None:
        xml = b"""\
<!DOCTYPE html [
  <!ENTITY a "1234567890">
  <!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">
  <!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;">
  <!ENTITY d "&c;&c;&c;&c;&c;&c;&c;&c;&c;&c;">
  <!ENTITY e "&d;&d;&d;&d;&d;&d;&d;&d;&d;&d;">
  <!ENTITY f "&e;&e;&e;&e;&e;&e;&e;&e;&e;&e;">
]>
<html><article class="changesToParent">&f;</article></html>
"""

        with pytest.raises(TemporalDerivationError, match="malformed XML"):
            count_source_amendment_notes(xml)

    def test_source_reconciled_derivation_uses_independent_xml_count(self) -> None:
        xml = b'<html><article class="changesToParent">note</article></html>'

        layer = derive_temporal_layer_from_source(
            xml,
            _doc(PAST_DATED_NOTE),
            document_ref="lov/2020-01-01-1",
        )

        assert layer.document_ref == "lov/2020-01-01-1"
        assert layer.notes_seen == 1
        assert len(layer.events) == 1

    def test_source_reconciled_derivation_fails_on_note_count_mismatch(self) -> None:
        xml = b"<html/>"

        with pytest.raises(TemporalDerivationError, match="note count mismatch"):
            derive_temporal_layer_from_source(xml, _doc(PAST_DATED_NOTE))

    def test_source_reconciled_derivation_forwards_non_strict_mode(self) -> None:
        xml = b'<html><article class="changesToParent">note</article></html>'
        note = (
            "> Endres ved lov [1 jan 2027 nr. 1](lov/2027-01-01-1) "
            "(i kraft når departementet bestemmer).\n"
        )

        layer = derive_temporal_layer_from_source(xml, _doc(note), strict=False)

        assert layer.events[0].commencement_kind is CommencementKind.AMBIGUOUS
        assert layer.problems[0].kind is TemporalProblemKind.UNRECOGNISED_MARKER

    def test_source_reconciled_derivation_is_strict_by_default(self) -> None:
        xml = b'<html><article class="changesToParent">note</article></html>'
        note = (
            "> Endres ved lov [1 jan 2027 nr. 1](lov/2027-01-01-1) "
            "(i kraft når departementet bestemmer).\n"
        )

        with pytest.raises(TemporalDerivationError, match="unrecognised_marker"):
            derive_temporal_layer_from_source(xml, _doc(note))

    def test_impossible_explicit_commencement_date_is_a_derivation_error(self) -> None:
        note = "> Endret ved lov [1 jan 2020 nr. 1](lov/2020-01-01-1) (i kraft 31 februar 2020).\n"

        with pytest.raises(
            TemporalDerivationError,
            match=r"invalid commencement date at line 5: .*day.*range",
        ) as error:
            derive_temporal_layer(_doc(note))

        assert isinstance(error.value.__cause__, ValueError)

    def test_source_xml_to_rendered_layer_reconciles_end_to_end(self) -> None:
        xml = (
            b'<!DOCTYPE html><html lang="nb"><body><main>'
            b'<article class="legalArticle">'
            b'<h3 class="legalArticleHeader"><span class="legalArticleValue">'
            b"&#167; 1</span></h3>"
            b'<article class="changesToParent">Endret ved lov '
            b'<a href="lov/2020-01-01-1">1 januar 2020 nr. 1</a> '
            b"(ikr. 2 januar 2020).</article>"
            b"</article></main></body></html>"
        )

        layer = derive_temporal_layer_from_source(xml, render_markdown(xml))

        assert layer.notes_seen == 1
        assert layer.events[0].provision == "§ 1"
        assert layer.events[0].amending_act_ref == "lov/2020-01-01-1"
        assert layer.events[0].valid_from == date(2020, 1, 2)

    def test_unrecognised_marker_fails_in_strict_mode(self) -> None:
        note = (
            "> Endres ved lov [1 jan 2027 nr. 1](lov/2027-01-01-1) "
            "(i kraft når departementet bestemmer).\n"
        )

        with pytest.raises(TemporalDerivationError, match="unrecognised_marker"):
            derive_temporal_layer(_doc(note))

    def test_non_strict_mode_preserves_unrecognised_event_and_problem(self) -> None:
        note = (
            "> Endres ved lov [1 jan 2027 nr. 1](lov/2027-01-01-1) "
            "(i kraft når departementet bestemmer).\n"
        )

        layer = derive_temporal_layer(_doc(note), strict=False)

        assert len(layer.events) == 1
        assert layer.events[0].commencement_kind is CommencementKind.AMBIGUOUS
        assert [problem.model_dump(mode="json") for problem in layer.problems] == [
            {
                "kind": "unrecognised_marker",
                "provision": "§ 1",
                "source_line": 5,
                "raw_value": "(i kraft når departementet bestemmer)",
            }
        ]

    def test_mixed_kind_note_is_reported_but_resolved_per_act(self) -> None:
        note = (
            "> Tilføyd ved lov [1 jan 2020 nr. 1](lov/2020-01-01-1). "
            "**Oppheves** ved lov [2 feb 2027 nr. 2](lov/2027-02-02-2) "
            "(i kraft fra den tid Kongen bestemmer).\n"
        )

        layer = derive_temporal_layer(_doc(note))

        assert [event.kind for event in layer.events] == ["inserted", "repealed"]
        assert [problem.model_dump(mode="json") for problem in layer.problems] == [
            {
                "kind": "mixed_kind_note",
                "provision": "§ 1",
                "source_line": 5,
                "raw_value": note.removeprefix("> ").strip(),
            }
        ]

    def test_unlinked_act_is_preserved_and_reported(self) -> None:
        note = "> Endret ved lover 9 juni 2007 nr. 42 (ikr. 1 nov 2007).\n"

        layer = derive_temporal_layer(_doc(note))

        assert layer.events[0].amending_act_ref is None
        assert [problem.model_dump(mode="json") for problem in layer.problems] == [
            {
                "kind": "unlinked_act_reference",
                "provision": "§ 1",
                "source_line": 5,
                "raw_value": "9 juni 2007 nr. 42",
            }
        ]

    def test_marker_before_act_is_preserved_as_audit_problem(self) -> None:
        note = "> Endret ved (ikr. 2 jan 2020) lov [1 jan 2020 nr. 1](lov/2020-01-01-1).\n"

        layer = derive_temporal_layer(_doc(note))

        assert len(layer.events) == 1
        assert layer.events[0].commencement_kind is CommencementKind.UNKNOWN
        marker_problem = next(
            problem
            for problem in layer.problems
            if problem.kind is TemporalProblemKind.MARKER_BEFORE_ACT
        )
        assert marker_problem.model_dump(mode="json") == {
            "kind": "marker_before_act",
            "provision": "§ 1",
            "source_line": 5,
            "raw_value": note.removeprefix("> ").strip(),
        }

    def test_non_commencement_marker_problem_preserves_source_fields(self) -> None:
        note = (
            "> Endret ved lov [1 jan 2027 nr. 1](lov/2027-01-01-1) "
            "(se også forskrift 2 februar 2028 nr. 3).\n"
        )

        layer = derive_temporal_layer(_doc(note))

        assert [problem.model_dump(mode="json") for problem in layer.problems] == [
            {
                "kind": "non_commencement_marker",
                "provision": "§ 1",
                "source_line": 5,
                "raw_value": "(se også forskrift 2 februar 2028 nr. 3)",
            }
        ]

    def test_duplicate_event_is_kept_and_reported(self) -> None:
        markdown = _doc(PAST_DATED_NOTE) + "\n" + PAST_DATED_NOTE

        layer = derive_temporal_layer(markdown)

        assert len(layer.events) == 2
        assert [problem.model_dump(mode="json") for problem in layer.problems] == [
            {
                "kind": "duplicate_event",
                "provision": "§ 1",
                "source_line": 7,
                "raw_value": "lov/2002-06-21-41",
            }
        ]

    def test_distinct_unlinked_acts_are_not_reported_as_duplicates(self) -> None:
        markdown = _doc(
            "> Endret ved lov 1 januar 2020 nr. 1 (ikr. 3 mars 2020).\n"
            "\n"
            "> Endret ved lov 2 februar 2020 nr. 2 (ikr. 3 mars 2020).\n"
        )

        layer = derive_temporal_layer(markdown)

        assert [event.amending_act for event in layer.events] == [
            "1 januar 2020 nr. 1",
            "2 februar 2020 nr. 2",
        ]
        assert [problem.kind for problem in layer.problems] == [
            TemporalProblemKind.UNLINKED_ACT_REFERENCE,
            TemporalProblemKind.UNLINKED_ACT_REFERENCE,
        ]

    @pytest.mark.parametrize(
        ("head", "scope"),
        [
            ("Føyd til", "provision"),
            ("Overskrifta endra", "heading"),
            ("Kapitteloverskrift endret", "chapter_heading"),
            ("Avsnitt tilføyd", "paragraph"),
            ("Kapittelet **endres** i sin helhet", "chapter"),
        ],
    )
    def test_observed_scope_and_nynorsk_note_heads_are_parsed(
        self,
        head: str,
        scope: str,
    ) -> None:
        note = f"> {head} ved lov [1 jan 2020 nr. 1](lov/2020-01-01-1) (ikr. 2 jan 2020).\n"

        layer = derive_temporal_layer(_doc(note))

        assert len(layer.events) == 1
        assert layer.events[0].scope == scope
        assert TemporalProblemKind.UNRECOGNISED_NOTE not in {
            problem.kind for problem in layer.problems
        }

    def test_same_input_has_byte_identical_json(self) -> None:
        first = derive_temporal_layer(_doc(DATED_FUTURE_NOTE), strict=False)
        second = derive_temporal_layer(_doc(DATED_FUTURE_NOTE), strict=False)

        assert first.schema_version == 1
        assert first.model_dump_json() == second.model_dump_json()


class TestNeverInForce:
    def test_body_marker_detected_and_attributed(self) -> None:
        markers = extract_never_in_force(NEVER_IN_FORCE_DOC)
        assert len(markers) == 1
        assert markers[0].provision == "§ 12"
        assert "ikke satt i kraft" in markers[0].text

    def test_note_lines_are_not_double_counted(self) -> None:
        markdown = "### § 1\n\n> Tredje ledd er ikke satt i kraft.\n"

        assert extract_never_in_force(markdown) == []

    def test_note_before_body_marker_does_not_stop_scan(self) -> None:
        markdown = (
            "### § 1\n\n"
            "> Tredje ledd er ikke satt i kraft.\n"
            "Brødtekst.\n"
            "Fjerde ledd er ikke satt i kraft.\n"
        )

        markers = extract_never_in_force(markdown)

        assert [(marker.text, marker.source_line) for marker in markers] == [
            ("Fjerde ledd er ikke satt i kraft.", 5)
        ]

    def test_nynorsk_marker_is_detected_case_insensitively(self) -> None:
        markdown = "### § 7. Ikraftsetjing\n\nAndre ledd er IKKJE SETT I KRAFT.\n"

        markers = extract_never_in_force(markdown)

        assert [(marker.provision, marker.source_line) for marker in markers] == [("§ 7", 3)]


class TestBuildNotice:
    def test_no_events_means_no_notice(self) -> None:
        assert build_notice(_doc(PAST_DATED_NOTE), EVAL) is None

    def test_epistemic_unknown_gets_no_notice(self) -> None:
        # Amended ADR-0009 §3b: unknown is an epistemic state, not a finding
        # of not-in-force — no banner.
        assert build_notice(_doc(ABSENT_MARKER_NOTE), EVAL) is None

    def test_announced_event_with_unknown_commencement_still_gets_notice(self) -> None:
        note = (
            "> Endres ved lov [1 januar 2027 nr. 1](lov/2027-01-01-1) "
            "(i kraft når vilkårene er oppfylt).\n"
        )

        notice = build_notice(_doc(note), EVAL)

        assert notice is not None
        assert len(notice.events) == 1
        assert notice.events[0].announced is True
        assert notice.events[0].marker_class is MarkerClass.UNRECOGNISED

    def test_future_date_triggers_notice_without_announced_verb(self) -> None:
        notice = build_notice(_doc(FUTURE_DATED_PAST_TENSE_NOTE), EVAL)
        assert notice is not None
        assert len(notice.events) == 1
        assert notice.events[0].announced is False
        assert notice.events[0].valid_from == date(2026, 8, 15)

    def test_future_dated_event_stops_triggering_on_commencement_day(self) -> None:
        assert (
            build_notice(
                _doc(FUTURE_DATED_PAST_TENSE_NOTE),
                date(2026, 8, 15),
            )
            is None
        )

    def test_announced_event_remains_visible_after_its_commencement_date(self) -> None:
        notice = build_notice(_doc(DATED_FUTURE_NOTE), date(2028, 7, 1))

        assert notice is not None
        assert len(notice.events) == 1
        assert notice.events[0].announced is True
        assert notice.events[0].valid_from == date(2028, 7, 1)
        assert "consolidated text above may not yet reflect it" in render_notice(notice)

    def test_non_commencement_date_is_epistemic_and_gets_no_notice(self) -> None:
        note = (
            "> Endret ved lov [1 jan 2027 nr. 1](lov/2027-01-01-1) "
            "(se også forskrift 2 februar 2028 nr. 3).\n"
        )
        assert build_notice(_doc(note), EVAL) is None

    def test_announced_event_triggers_notice(self) -> None:
        notice = build_notice(_doc(PERIPHRASTIC_PENDING), EVAL)
        assert notice is not None
        assert notice.evaluation_date == EVAL
        assert len(notice.events) == 1

    def test_notice_filters_in_force_events(self) -> None:
        notice = build_notice(_doc(MIXED_MED_NOTE), EVAL)
        assert notice is not None
        assert len(notice.events) == 1
        assert notice.events[0].announced is True

    def test_never_in_force_triggers_notice(self) -> None:
        notice = build_notice(NEVER_IN_FORCE_DOC, EVAL)
        assert notice is not None
        assert notice.events == []
        assert len(notice.never_in_force) == 1

    def test_default_provision_labels_headingless_body(self) -> None:
        notice = build_notice(PERIPHRASTIC_PENDING, EVAL, default_provision="§ 4-2")
        assert notice is not None
        assert notice.events[0].provision == "§ 4-2"

    def test_default_provision_labels_headingless_never_in_force_marker(self) -> None:
        notice = build_notice(
            "Tredje ledd er ikke satt i kraft.\n",
            EVAL,
            default_provision="§ 4-2",
        )

        assert notice is not None
        assert notice.never_in_force[0].provision == "§ 4-2"

    def test_default_provision_does_not_replace_explicit_heading(self) -> None:
        notice = build_notice(_doc(PERIPHRASTIC_PENDING), EVAL, default_provision="§ 4-2")

        assert notice is not None
        assert notice.events[0].provision == "§ 1"

    def test_missing_default_keeps_document_level_provision(self) -> None:
        notice = build_notice(PERIPHRASTIC_PENDING, EVAL)

        assert notice is not None
        assert notice.events[0].provision == "(document)"


class TestRendering:
    def test_render_is_deterministic(self) -> None:
        first = _render(_doc(DATED_FUTURE_NOTE))
        second = _render(_doc(DATED_FUTURE_NOTE))
        assert first == second

    def test_render_carries_evaluation_date_and_verbatim_marker(self) -> None:
        rendered = _render(_doc(DATED_FUTURE_NOTE))
        assert "2026-08-14" in rendered
        assert "i kraft 1 juli 2028" in rendered

    def test_append_notice_without_events_is_byte_identical(self) -> None:
        markdown = _doc(PAST_DATED_NOTE)
        assert append_notice(markdown, EVAL) == markdown

    def test_append_notice_keeps_document_prefix(self) -> None:
        markdown = _doc(PERIPHRASTIC_PENDING)
        appended = append_notice(markdown, EVAL)
        assert appended.startswith(markdown)
        assert "Kongen bestemmer" in appended[len(markdown) :]

    def test_render_notice_exact_contract_for_every_status(self) -> None:
        notice = TemporalNotice(
            evaluation_date=EVAL,
            events=[
                _event(
                    MarkerClass.EXPLICIT_DATE,
                    valid_from=date(2028, 1, 1),
                    raw_marker="(i kraft 1 jan 2028)",
                ),
                _event(
                    MarkerClass.EXPLICIT_DATE,
                    valid_from=date(2020, 1, 1),
                    announced=True,
                    raw_marker="(ikr. [1 jan 2020](forskrift/2020-01-01-1))",
                ),
                _event(MarkerClass.PENDING_INDETERMINATE, announced=True),
                _event(MarkerClass.RELATIVE, announced=True),
                _event(MarkerClass.UNRECOGNISED, announced=True),
                _event(MarkerClass.ABSENT, announced=True),
            ],
            never_in_force=[
                NeverInForceMarker(
                    provision="§ 2",
                    text="Tredje ledd er ikke satt i kraft.",
                    source_line=9,
                )
            ],
        )

        assert render_notice(notice) == (
            "---\n\n"
            "**Temporal notice — law not in force (evaluated 2026-08-14).**\n"
            "The source marks the following as announced amendments or provisions not in force; "
            "announced text is not part of the consolidated law above. The evaluation date is an "
            "explicit input of this notice (ADR-0009 T0).\n\n"
            "- § 1: amended by 1 jan 2020 nr. 1 (i kraft 1 jan 2028) — not in force at "
            "2026-08-14\n"
            "- § 1: announced amended by 1 jan 2020 nr. 1 (ikr. 1 jan 2020) — commencement "
            "date has arrived at 2026-08-14; the consolidated text above may not yet reflect it\n"
            "- § 1: announced amended by 1 jan 2020 nr. 1 — no commencement date exists "
            "(pending_indeterminate)\n"
            "- § 1: announced amended by 1 jan 2020 nr. 1 — commencement relative to another "
            "instrument; no date derived\n"
            "- § 1: announced amended by 1 jan 2020 nr. 1 — commencement marker not recognised; "
            "no date derived\n"
            "- § 1: announced amended by 1 jan 2020 nr. 1 — commencement not stated\n"
            "- § 2: never brought into force — «Tredje ledd er ikke satt i kraft.»"
        )

    def test_append_notice_strips_only_trailing_document_whitespace(self) -> None:
        markdown = "\n" + _doc(PERIPHRASTIC_PENDING) + " \n\n"

        appended = append_notice(markdown, EVAL)

        assert appended == f"{markdown.rstrip()}\n\n{_render(markdown)}\n"


class TestParserHelpers:
    def test_track_provision_recognises_sections_chapters_and_plain_text(self) -> None:
        assert temporal._track_provision("### § 4-2. Virkeområde", "old") == "§ 4-2"
        assert temporal._track_provision("## Kapittel 3. Regler", "old") == "Kapittel 3. Regler"
        assert temporal._track_provision("Vanlig tekst", "old") == "old"

    def test_collect_notes_returns_exact_blocks_and_source_lines(self) -> None:
        lines = [
            "## Kapittel 1. Innledning",
            "### § 1. Formål",
            "Tekst",
            "> Endret ved lov [1 jan 2020 nr. 1](lov/2020-01-01-1)",
            "> (ikr. 2 jan 2020).",
            "Ettertekst",
            "> Ikke en endringsnote.",
        ]

        assert temporal._collect_notes(lines) == [
            (
                4,
                "§ 1",
                "Endret ved lov [1 jan 2020 nr. 1](lov/2020-01-01-1) (ikr. 2 jan 2020).",
            ),
            (7, "§ 1", "Ikke en endringsnote."),
        ]

    def test_note_block_stops_at_blank_quote_and_at_end(self) -> None:
        assert temporal._note_block(["> first", "> second", ">", "> ignored"], 0) == (
            4,
            "first second  ignored",
        )
        assert temporal._note_block(["> first", "> second"], 0) == (2, "first second")
        assert temporal._note_block(["> first", ">", "stop"], 0) == (2, "first ")

    def test_marker_and_verb_helpers_return_exact_structures(self) -> None:
        assert temporal._classify_marker("(se 1 jan 2028)") == (
            MarkerClass.NOT_A_COMMENCEMENT_MARKER,
            None,
        )
        assert temporal._classify_marker("(i kraft når vilkårene oppfylles)") == (
            MarkerClass.UNRECOGNISED,
            None,
        )
        assert temporal._classify_marker("(ikr. [2 jan 2020](forskrift/uten-dato))") == (
            MarkerClass.EXPLICIT_DATE,
            date(2020, 1, 2),
        )
        note = (
            "Endret ved lov [1 jan 2020 nr. 1](lov/2020-01-01-1) "
            "(i kraft 2 jan 2020). **Oppheves** ved lov "
            "[3 feb 2027 nr. 2](lov/2027-02-03-2)."
        )
        verbs = temporal._verbs_in(note)
        assert verbs == [(0, "amended", False), (74, "repealed", True)]
        assert temporal._verb_for(73, verbs) == ("amended", False)
        assert temporal._verb_for(74, verbs) == ("repealed", True)

    def test_verb_inside_marker_does_not_hide_later_governing_verb(self) -> None:
        note = (
            "Endret ved lov [1 jan 2020 nr. 1](lov/2020-01-01-1) "
            "(ikr. når ordlyden 'endret ved' tas i bruk). "
            "**Oppheves** ved lov [3 feb 2027 nr. 2](lov/2027-02-03-2)."
        )

        assert temporal._verbs_in(note) == [
            (0, "amended", False),
            (97, "repealed", True),
        ]

    def test_link_parenthesis_helpers_preserve_positions(self) -> None:
        text = "a [law](lov/2020-01-01-1) (outer (inner)) z"
        masked, links = temporal._mask_links(text)

        assert links == [(2, "law", "lov/2020-01-01-1")]
        assert len(masked) == len(text)
        assert masked[:2] == "a "
        assert masked[25:] == " (outer (inner)) z"
        assert temporal._top_level_spans(masked) == [(26, 41)]
        assert temporal._inside(26, [(26, 41)]) is True
        assert temporal._inside(40, [(26, 41)]) is True
        assert temporal._inside(25, [(26, 41)]) is False
        assert temporal._inside(41, [(26, 41)]) is False

    def test_act_pairing_excludes_marker_links_and_supporting_links(self) -> None:
        note = (
            "Endret ved lov [1 jan 2020 nr. 1](lov/2020-01-01-1) "
            "(ikr. 2 jan 2020 iflg. [res. 2 jan](forskrift/2020-01-02-2)), "
            "3 feb 2021 nr. 2 (ikr. 4 mars 2021), se "
            "[Prop. 1 L](https://example.test/prop)."
        )

        acts, spans = temporal._find_acts(note)

        assert acts == [
            (15, "1 jan 2020 nr. 1", "lov/2020-01-01-1"),
            (114, "3 feb 2021 nr. 2", None),
        ]
        assert spans == [(52, 112), (131, 149)]
        assert temporal._acts_and_markers(note) == [
            (
                15,
                "1 jan 2020 nr. 1",
                "lov/2020-01-01-1",
                "(ikr. 2 jan 2020 iflg. [res. 2 jan](forskrift/2020-01-02-2))",
            ),
            (114, "3 feb 2021 nr. 2", None, "(ikr. 4 mars 2021)"),
        ]

    def test_unmarked_act_does_not_drop_later_marked_act(self) -> None:
        note = (
            "Endret ved lover [1 jan 2020 nr. 1](lov/2020-01-01-1), "
            "[3 feb 2021 nr. 2](lov/2021-02-03-2) (ikr. 4 mars 2021)."
        )

        assert temporal._acts_and_markers(note) == [
            (17, "1 jan 2020 nr. 1", "lov/2020-01-01-1", None),
            (55, "3 feb 2021 nr. 2", "lov/2021-02-03-2", "(ikr. 4 mars 2021)"),
        ]


def _event(
    marker_class: MarkerClass,
    valid_from: date | None = None,
    *,
    announced: bool = False,
    raw_marker: str | None = None,
) -> AmendmentEvent:
    kind = {
        MarkerClass.EXPLICIT_DATE: CommencementKind.DATED,
        MarkerClass.PENDING_INDETERMINATE: CommencementKind.PENDING_INDETERMINATE,
        MarkerClass.RELATIVE: CommencementKind.AMBIGUOUS,
        MarkerClass.UNRECOGNISED: CommencementKind.AMBIGUOUS,
        MarkerClass.NOT_A_COMMENCEMENT_MARKER: CommencementKind.UNKNOWN,
        MarkerClass.ABSENT: CommencementKind.UNKNOWN,
    }[marker_class]
    provenance = (
        Provenance.DETERMINISTICALLY_DERIVED
        if marker_class in {MarkerClass.NOT_A_COMMENCEMENT_MARKER, MarkerClass.ABSENT}
        else Provenance.SOURCE_EXPLICIT
    )
    return AmendmentEvent(
        provision="§ 1",
        scope="provision",
        kind="amended",
        announced=announced,
        amending_act="1 jan 2020 nr. 1",
        amending_act_ref="lov/2020-01-01-1",
        marker_class=marker_class,
        commencement_kind=kind,
        commencement_instrument=None,
        provenance=provenance,
        valid_from=valid_from,
        raw_marker=raw_marker,
        source_note="Endret ved lov 1 jan 2020 nr. 1.",
        source_line=1,
    )


def _render(markdown: str) -> str:
    notice = build_notice(markdown, EVAL)
    assert notice is not None
    assert isinstance(notice, TemporalNotice)
    return render_notice(notice)
