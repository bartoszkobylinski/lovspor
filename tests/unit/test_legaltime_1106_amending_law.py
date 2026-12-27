"""#1106: an operation attributed to a law that itself amends the act is owed to the act (D7).

``lov/2024-06-21-47`` (pinned ``lti/2024/nl-20240621-047.xml``) part V reads: "I lov 29. april
2022 nr. 26 om endringer i grenseloven, utlendingsloven og politiregisterloven (…) skal
utlendingsloven ny § 9 a i del I lyde:". The engine attributes that operation to lov
2022-04-29-26, the intermediate act that inserts utlendingsloven § 9 a. The member names
utlendingsloven only by short title, so #1097's rule did not see it, and § 9 a was replayed with
the 2022 wording with no problem raised.

Until amendments of amendments are read, an operation whose act is a law that itself amends the
act (its header lists the act, or the engine reads an operation of it for the act) keeps the act
unproven from the member's publication on, when its source is worded as an amendment of an
amendment, or addresses the act (citation or short title), or that law is a pure amending act
whose title names the act. An ordinary act that once amended the act in passing (grenseloven)
keeps its own-text amendments to itself. Nothing applied today stops being applied. The markup
is synthetic; the sentence shapes are the archive's.
"""

from datetime import date
from hashlib import sha256

from lovspor.legaltime.archive import Evidence
from lovspor.legaltime.document import Document
from lovspor.legaltime.run import build_report, events_for, state_at
from lovspor.legaltime.silence import AMENDMENT, CHAINED, SILENT
from lovspor.legaltime.silence_chain import amending_laws, chain
from tests.unit.test_legaltime_893_nested_timing import (
    _act,
    _doc,
    _future,
    _header,
    _ledd,
    _p,
    _part,
)

ACT = "lov/2008-05-15-35"  # utlendingsloven
INTERMEDIATE = "lov/2022-04-29-26"  # inserts utlendingsloven § 9 a
LATER = "lov/2024-06-21-47"  # changes the text the intermediate act inserts
LATER_MEMBER = "lti/2024/nl-20240621-047.xml"
UNRELATED = "lov/2018-04-20-8"  # grenseloven: an act that does not amend utlendingsloven
OWN_INTRO = "I lov 15. mai 2008 nr. 35 om utlendingers adgang til riket og deres opphold her"
CHAIN = (
    "I lov 29. april 2022 nr. 26 om endringer i grenseloven, utlendingsloven og "
    "politiregisterloven (etablering av systemer for inn- og utreise, fremreise og "
    "passasjerlisteopplysninger mv.) skal utlendingsloven ny § 9 a i del I lyde:"
)
STRAKS = (_p("Loven trer i kraft straks."),)
TITLE = "Lov om utlendingers adgang til riket og deres opphold her (utlendingsloven)"
_ENACTED = _act(
    ACT, "lti/2008/nl-20080515-035.xml", ("§1", "Loven gjelder."), ("§9", "Visum."),
    in_force="2010-01-01",
)  # fmt: skip
BASE = _ENACTED.model_copy(update={"header": _ENACTED.header.model_copy(update={"title": TITLE})})
NEW_9A = _future("§9a", "ETIAS", "Forordning (EU) 2018/1240 gjelder som lov.")
AMENDED_9A = _future("§9a", "ETIAS", "Forordning (EU) 2018/1240, som endret, gjelder som lov.")


def _law(
    refid: str, member: str, changes: tuple[str, ...], *parts: tuple[str, ...], title: str = ""
) -> Document:
    labels = ("I", "II", "III", "IV", "V")[: len(parts) + 1]
    body = "".join(_part(n, *nodes) for n, nodes in zip(labels, (*parts, STRAKS), strict=True))
    year, month, day = refid.split("/")[1].split("-")[:3]
    published = f"{year}-{month}-{day} 12:00"
    return _doc(
        member,
        _header(refid, published[:10], published, title or "Lov om endringer", changes),
        body,
    )


INSERTS = (_p(f"{OWN_INTRO} gjøres følgende endringer:"), _p("Ny § 9 a skal lyde:"), NEW_9A)
INTERMEDIATE_LAW = _law(INTERMEDIATE, "lti/2022/nl-20220429-026.xml", (ACT,), INSERTS)
DIRECT = (_p(f"{OWN_INTRO} skal § 1 første ledd lyde:"), _ledd("Loven gjelder fortsatt."))
CHAINED_PART = (_p(CHAIN), AMENDED_9A)
ELSEWHERE_TEXT = "I lov 20. april 2018 nr. 8 om grensetilsyn skal § 8 lyde:"
ELSEWHERE = (_p(ELSEWHERE_TEXT), _ledd("Ny tekst."))
LATER_LISTS = (ACT, INTERMEDIATE)


def _later(*parts: tuple[str, ...], changes: tuple[str, ...] = LATER_LISTS) -> Document:
    return _law(LATER, LATER_MEMBER, changes, *parts)


def _state(*amenders: Document, at: date = date(2025, 1, 1)) -> tuple[tuple[str, ...], set[str]]:
    evidence = Evidence(act=ACT, archives=(), baseline=BASE, amenders=amenders, decisions=())
    state = state_at(evidence, events_for(evidence), at)
    return state.act_level_problems, set(state.applied)


def _owed(text: str, part: str, node: int, reason: str = AMENDMENT) -> str:
    digest = sha256(text.encode("utf-8")).hexdigest()
    return f"{LATER}#{part}:{node}: {reason} ({LATER_MEMBER}; quote sha256 {digest})"


# --------------------------------------------------------------------------- the chain (§ 9 a)


def test_the_later_act_changing_an_insertion_of_the_intermediate_act_owes_the_act() -> None:
    problems, _ = _state(INTERMEDIATE_LAW, _later(DIRECT, CHAINED_PART))
    assert problems == (_owed(CHAIN, "II", 0),)


def test_the_problem_holds_before_the_later_members_publication_too() -> None:
    """#1403 (Clarification 1): the publication is provenance; a law may act retroactively."""
    later = _later(DIRECT, CHAINED_PART)
    assert _state(INTERMEDIATE_LAW, later, at=date(2024, 6, 20))[0] == (_owed(CHAIN, "II", 0),)
    assert _state(INTERMEDIATE_LAW, later, at=date(2024, 6, 21))[0] == (_owed(CHAIN, "II", 0),)


def test_report_preserves_each_chained_source_across_publication_boundary() -> None:
    later = _later(DIRECT, CHAINED_PART, CHAINED_PART)
    evidence = Evidence(
        act=ACT, archives=(), baseline=BASE, amenders=(INTERMEDIATE_LAW, later), decisions=()
    )
    report = build_report(evidence, [date(2024, 6, 21), date(2024, 6, 20)], None, [])

    assert [state["at"] for state in report["states"]] == ["2024-06-20", "2024-06-21"]
    assert [state["act_level_problems"] for state in report["states"]] == [
        [_owed(CHAIN, "II", 0), _owed(CHAIN, "III", 0)],
        [_owed(CHAIN, "II", 0), _owed(CHAIN, "III", 0)],
    ]  # #1403: the publication bounds nothing


def test_nothing_applied_today_stops_being_applied() -> None:
    """The intermediate act's § 9 a and the later act's own § 1 stay applied; only owed more."""
    _, applied = _state(INTERMEDIATE_LAW, _later(DIRECT, CHAINED_PART))
    _, before = _state(INTERMEDIATE_LAW, _later(DIRECT))
    assert applied == before
    assert any(op.startswith(f"{INTERMEDIATE}#") for op in applied)
    assert any(op.startswith(f"{LATER}#") for op in applied)


def test_a_member_whose_only_part_amends_the_amendment_keeps_its_silence_and_is_owed() -> None:
    """#1097's silent-member problem is kept; the chained source is owed beside it."""
    problems, _ = _state(INTERMEDIATE_LAW, _later(CHAINED_PART))
    assert problems == (f"{LATER}: {SILENT} ({LATER_MEMBER})", _owed(CHAIN, "I", 0))


PASSING_TITLE = "Lov om grensetilsyn og grensekontroll av personer (grenseloven)"


def test_an_own_text_amendment_of_an_act_that_once_amended_the_act_is_not_owed() -> None:
    """Grenseloven lists utlendingsloven; a later change to grenseloven § 8 is grenseloven's."""
    passing = _law(UNRELATED, "lti/2018/nl-20180420-008.xml", (ACT,), INSERTS, title=PASSING_TITLE)
    problems, _ = _state(passing, _later(DIRECT, ELSEWHERE, changes=(ACT, UNRELATED)))
    assert problems == ()


NAMING = "I lov 20. april 2018 nr. 8 om grensetilsyn skal § 8 om utlendingsloven lyde:"


def test_a_node_naming_the_act_by_short_title_is_owed() -> None:
    passing = _law(UNRELATED, "lti/2018/nl-20180420-008.xml", (ACT,), INSERTS, title=PASSING_TITLE)
    later = _later(DIRECT, (_p(NAMING), _ledd("Ny tekst.")), changes=(ACT, UNRELATED))
    assert _state(passing, later)[0] == (_owed(NAMING, "II", 0, CHAINED),)


INLINE = "I lov 20. april 2018 nr. 8 om grensetilsyn skal § 8 lyde: Utlendingsloven gjelder."


def test_a_payload_naming_the_act_does_not_tie_an_own_text_amendment_to_it() -> None:
    """Only the address counts: grenseloven § 8 may quote utlendingsloven and stay its own."""
    passing = _law(UNRELATED, "lti/2018/nl-20180420-008.xml", (ACT,), INSERTS, title=PASSING_TITLE)
    later = _later(DIRECT, (_p(INLINE),), changes=(ACT, UNRELATED))
    assert _state(passing, later)[0] == ()


PURE_TITLE = "Lov om endringer i grenseloven, utlendingsloven og politiregisterloven (ETIAS)"
REPEAL = "I lov 29. april 2022 nr. 26 skal § 3 lyde:"


def test_any_operation_on_a_pure_amending_act_naming_the_act_is_owed() -> None:
    """Its text is its instructions: nothing in it is not an amendment."""
    pure = _law(INTERMEDIATE, "lti/2022/nl-20220429-026.xml", (ACT,), INSERTS, title=PURE_TITLE)
    later = _later(DIRECT, (_p(REPEAL), _ledd("Ny tekst.")))
    assert _state(pure, later)[0] == (_owed(REPEAL, "II", 0, CHAINED),)


def test_a_pure_amending_act_not_naming_the_act_in_its_title_is_not_pure() -> None:
    titled = "Lov om endringer i grenseloven (ETIAS)"
    other = _law(INTERMEDIATE, "lti/2022/nl-20220429-026.xml", (ACT,), INSERTS, title=titled)
    assert _state(other, _later(DIRECT, (_p(REPEAL), _ledd("Ny tekst."))))[0] == ()


OTHER_CHANGE = (
    "I lov 29. april 2022 nr. 26 om endringer i grenseloven skal endringen i lov 20. april "
    "2018 nr. 8 om grensetilsyn § 8 lyde:"
)


def test_an_amendment_of_an_amendment_of_another_cited_act_is_not_owed() -> None:
    """Barnevernsloven shape: lov 2022-06-17-45 III changes an amendment of the 1992 act."""
    titled = "Lov om endringer i grenseloven (ETIAS)"
    other = _law(INTERMEDIATE, "lti/2022/nl-20220429-026.xml", (ACT,), INSERTS, title=titled)
    later = _later(DIRECT, (_p(OTHER_CHANGE), _ledd("Ny tekst.")))
    assert _state(other, later)[0] == ()


WORDED = "I lov 29. april 2022 nr. 26 om endringer i grenseloven skal endringen i del I lyde:"


def test_the_wording_alone_ties_an_amendment_of_an_amendment_to_the_act() -> None:
    """No short title, no citation of the act, an ordinary title: the wording is enough."""
    titled = "Lov om endringer i grenseloven (ETIAS)"
    other = _law(INTERMEDIATE, "lti/2022/nl-20220429-026.xml", (ACT,), INSERTS, title=titled)
    later = _later(DIRECT, (_p(WORDED), _ledd("Ny tekst.")))
    assert _state(other, later)[0] == (_owed(WORDED, "II", 0),)


def test_a_pure_act_changing_an_amendment_of_another_act_is_owed_as_chained() -> None:
    """Straffeloven shape (lov 2013-04-05-12 I nr. 56): owed, but not as the act's amendment."""
    pure = _law(INTERMEDIATE, "lti/2022/nl-20220429-026.xml", (ACT,), INSERTS, title=PURE_TITLE)
    later = _later(DIRECT, (_p(OTHER_CHANGE), _ledd("Ny tekst.")))
    assert _state(pure, later)[0] == (_owed(OTHER_CHANGE, "II", 0, CHAINED),)


def test_the_intermediate_act_amends_the_act_by_its_header() -> None:
    """Evidence the engine has without the intermediate act's own operations: its header."""
    listed = _law(INTERMEDIATE, "lti/2022/nl-20220429-026.xml", (ACT,), (_p("Annet."),))
    assert INTERMEDIATE in amending_laws(ACT, (listed,), [])


def test_the_intermediate_act_amends_the_act_by_its_operations_read_for_it() -> None:
    """A header that does not list the act: the operations read for it still say so."""
    unlisted = _law(INTERMEDIATE, "lti/2022/nl-20220429-026.xml", (UNRELATED,), INSERTS)
    later = _later(DIRECT, CHAINED_PART, changes=(ACT,))
    assert _state(unlisted, later)[0] == (_owed(CHAIN, "II", 0),)


# --------------------------------------------------------------------------- negatives


def test_an_operation_attributed_to_an_act_that_does_not_amend_the_act_owes_nothing() -> None:
    problems, _ = _state(INTERMEDIATE_LAW, _later(DIRECT, ELSEWHERE, changes=(ACT, UNRELATED)))
    assert problems == ()


def test_an_amending_law_of_another_act_only_owes_nothing() -> None:
    """The intermediate act is not evidence for the act: not an amender, no operation for it."""
    problems, _ = _state(_later(DIRECT, CHAINED_PART, changes=(ACT,)))
    assert problems == ()
    later = _later(DIRECT, CHAINED_PART, changes=(ACT,))
    evidence = Evidence(act=ACT, archives=(), baseline=BASE, amenders=(later,), decisions=())
    assert amending_laws(ACT, (later,), events_for(evidence)) == frozenset({LATER})


def test_an_ordinary_direct_amendment_is_unaffected() -> None:
    problems, applied = _state(INTERMEDIATE_LAW, _later(DIRECT))
    assert problems == ()
    assert f"{LATER}#0:I:0.0" in applied


# --------------------------------------------------------------------------- review of #1107

ETIAS = "Lov om endringer i grenseloven (ETIAS)"  # pure, but its title does not name the act
ETIAS_LAW = _law(INTERMEDIATE, "lti/2022/nl-20220429-026.xml", (ACT,), INSERTS, title=ETIAS)
PASSING = _law(UNRELATED, "lti/2018/nl-20180420-008.xml", (ACT,), INSERTS, title=PASSING_TITLE)
WORDED_INTRO = "I lov 29. april 2022 nr. 26 om endringer i grenseloven gjøres følgende endringer:"
SUB_NODE = "I del I skal ny § 9 a lyde:"


def test_an_intro_worded_as_amending_an_amendment_governs_its_sub_nodes() -> None:
    """The wording sits on the intro; the source (``I del I skal …``) carries none of it."""
    later = _later(DIRECT, (_p(WORDED_INTRO), _p(SUB_NODE), AMENDED_9A))
    assert _state(ETIAS_LAW, later)[0] == (_owed(SUB_NODE, "II", 1),)


NAMING_INTRO = (
    "I lov 20. april 2018 nr. 8 om grensetilsyn gjøres følgende endringer om utlendingsloven:"
)
OWN_SUB = "§ 8 skal lyde:"


def test_an_intro_naming_the_act_by_short_title_governs_its_sub_nodes() -> None:
    later = _later(
        DIRECT, (_p(NAMING_INTRO), _p(OWN_SUB), _ledd("Ny tekst.")), changes=(ACT, UNRELATED)
    )
    intro, sub = _owed(NAMING_INTRO, "II", 0, CHAINED), _owed(OWN_SUB, "II", 1, CHAINED)
    assert _state(PASSING, later)[0] == (intro, sub)  # the intro was owed already


ORDINARY_INTRO = "I lov 20. april 2018 nr. 8 om grensetilsyn gjøres følgende endringer:"


def test_an_ordinary_intro_of_an_act_that_once_amended_the_act_owes_nothing() -> None:
    later = _later(
        DIRECT, (_p(ORDINARY_INTRO), _p(OWN_SUB), _ledd("Ny tekst.")), changes=(ACT, UNRELATED)
    )
    assert _state(PASSING, later)[0] == ()


def test_only_the_nearest_intro_governs_a_sub_node() -> None:
    """The block naming the act ends where the next intro opens."""
    naming = (_p(NAMING_INTRO), _p(OWN_SUB), _ledd("Ny tekst."))
    plain = (_p(ORDINARY_INTRO), _p("§ 9 skal lyde:"), _ledd("Ny tekst."))
    later = _later(DIRECT, (*naming, *plain), changes=(ACT, UNRELATED))
    intro, sub = _owed(NAMING_INTRO, "II", 0, CHAINED), _owed(OWN_SUB, "II", 1, CHAINED)
    assert _state(PASSING, later)[0] == (intro, sub)


QUOTED = (
    "I lov 20. april 2018 nr. 8 om grensetilsyn § 8 skal «utlendingsloven» erstattes med "
    "«utlendingslova»."
)


def test_a_quoted_short_title_is_a_word_not_the_act() -> None:
    later = _later(DIRECT, (_p(QUOTED),), changes=(ACT, UNRELATED))
    assert _state(PASSING, later)[0] == ()


GENITIVE = "I lov 29. april 2022 nr. 26 del I skal utlendingslovens § 9 a lyde:"


def test_the_short_title_in_the_genitive_names_the_act() -> None:
    later = _later(DIRECT, (_p(GENITIVE), AMENDED_9A))
    assert _state(ETIAS_LAW, later)[0] == (_owed(GENITIVE, "II", 0, CHAINED),)


def test_a_short_title_with_another_year_is_another_act() -> None:
    """Straffeloven 1902 is not straffeloven (2005); straffeprosessloven is neither."""
    act = chain("lov/2005-05-20-28", "Lov om straff (straffeloven)", (), [])
    assert act.names_act("I lov 20. mai 2005 nr. 28 om straff (straffeloven) § 1 skal lyde:")
    assert act.names_act("I straffeloven 2005 skal § 1 lyde:")
    assert act.names_act("I straffeloven § 1 skal ordet oppheves.")
    assert not act.names_act("I straffeloven 1902 skal § 1 lyde:")
    assert not act.names_act("I straffeloven (1902) skal § 1 lyde:")
    assert not act.names_act("I straffeprosessloven skal § 1 lyde:")


NYNORSK = "I lov 20. april 2018 nr. 8 om grensetilsyn skal § 8 lyda: Utlendingsloven gjeld."


def test_a_nynorsk_payload_naming_the_act_does_not_tie_an_own_text_amendment_to_it() -> None:
    later = _later(DIRECT, (_p(NYNORSK),), changes=(ACT, UNRELATED))
    assert _state(PASSING, later)[0] == ()


NYNORSK_CHAIN = (
    "I lov 29. april 2022 nr. 26 om endringar i grenseloven skal endringa i del I lyda: "
    "Forordninga gjeld, jf. lov 20. april 2018 nr. 8 om grensetilsyn."
)


def test_a_nynorsk_payload_citing_another_act_does_not_hide_the_amendment_wording() -> None:
    later = _later(DIRECT, (_p(NYNORSK_CHAIN),))
    assert _state(ETIAS_LAW, later)[0] == (_owed(NYNORSK_CHAIN, "II", 0),)


PAYLOAD_WORDED = "I lov 29. april 2022 nr. 26 skal § 3 lyde: Endringen i lov om X gjelder."


def test_amendment_wording_in_the_payload_only_is_not_the_address() -> None:
    later = _later(DIRECT, (_p(PAYLOAD_WORDED),))
    assert _state(ETIAS_LAW, later)[0] == ()


HIDDEN = (
    "I lov 29. april 2022 nr. 26 om endringer i grenseloven skal endringen i del I lyde: "
    "Ny tekst. I § 2 skal annet ledd oppheves."
)


def test_a_source_owed_by_both_rules_is_owed_once() -> None:
    """#1097 owes it (an instruction after its payload); the chain does not owe it again."""
    problems, _ = _state(ETIAS_LAW, _later(DIRECT, (_p(HIDDEN),)))
    assert problems == (_owed(HIDDEN, "II", 0),)


def test_a_temporary_amending_act_naming_the_act_is_pure() -> None:
    titled = "Midlertidig lov om endringer i utlendingsloven (tilstrømning)"
    pure = _law(INTERMEDIATE, "lti/2022/nl-20220429-026.xml", (ACT,), INSERTS, title=titled)
    later = _later(DIRECT, (_p(REPEAL), _ledd("Ny tekst.")))
    assert _state(pure, later)[0] == (_owed(REPEAL, "II", 0, CHAINED),)


SKATT = "4. I lov 27. mai 2016 nr. 14 om skatteforvaltning skal § 7-2 lyde:"
ACT_ITEM = f"3. {OWN_INTRO} skal § 1 første ledd lyde:"


def test_an_instruction_citing_its_own_act_is_not_governed_by_an_earlier_item() -> None:
    """Integreringsloven shape (lov 2020-11-06-127 kap. 9): item 3 changes the act, item 4 a
    law that once amended it; item 3 is no intro of item 4."""
    skatt = _law("lov/2016-05-27-14", "lti/2016/nl-20160527-014.xml", (ACT,), INSERTS)
    later = _later(
        (_p(ACT_ITEM), _ledd("Loven gjelder fortsatt."), _p(SKATT), _ledd("Ny tekst.")),
        changes=(ACT, "lov/2016-05-27-14"),
    )
    assert _state(skatt, later)[0] == ()


SOM_FOLGJER = (
    "I lov 20. april 2018 nr. 8 om grensetilsyn skal § 8 lyda som følgjer: Utlendingsloven gjeld."
)


def test_a_payload_opened_as_som_folgjer_is_not_the_address() -> None:
    later = _later(DIRECT, (_p(SOM_FOLGJER),), changes=(ACT, UNRELATED))
    assert _state(PASSING, later)[0] == ()


def test_a_title_that_is_an_endringslov_naming_the_act_is_pure() -> None:
    titled = "Endringslov til utlendingsloven (tilstrømning)"
    pure = _law(INTERMEDIATE, "lti/2022/nl-20220429-026.xml", (ACT,), INSERTS, title=titled)
    later = _later(DIRECT, (_p(REPEAL), _ledd("Ny tekst.")))
    assert _state(pure, later)[0] == (_owed(REPEAL, "II", 0, CHAINED),)


def test_a_title_merely_containing_endringslov_in_a_word_is_not_pure() -> None:
    titled = "Lov om endringslovgivningens virkning for utlendingsloven"
    other = _law(INTERMEDIATE, "lti/2022/nl-20220429-026.xml", (ACT,), INSERTS, title=titled)
    assert _state(other, _later(DIRECT, (_p(REPEAL), _ledd("Ny tekst."))))[0] == ()


def test_a_node_citing_the_act_in_its_address_is_owed() -> None:
    text = "I lov 20. april 2018 nr. 8 om grensetilsyn skal § 8 om lov 15. mai 2008 nr. 35 lyde:"
    ties = chain(ACT, TITLE, (PASSING,), [])
    assert ties.owes(text, {UNRELATED})


def test_an_intro_does_not_govern_a_source_in_a_later_part() -> None:
    later = _later(
        DIRECT,
        (_p(NAMING_INTRO), _p(OWN_SUB), _ledd("Ny tekst.")),
        (_p(ORDINARY_INTRO), _p("§ 9 skal lyde:"), _ledd("Ny tekst.")),
        changes=(ACT, UNRELATED),
    )
    assert _state(PASSING, later)[0] == (
        _owed(NAMING_INTRO, "II", 0, CHAINED),
        _owed(OWN_SUB, "II", 1, CHAINED),
    )
