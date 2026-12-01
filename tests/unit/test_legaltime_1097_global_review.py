"""#1097 global word replacement, review 1 of PR #1105: every place the narrow reading must refuse.

Each case keeps the #1100 act-level problem and changes no text: a list entry the citation
grammar does not read, a list that may go on in the next node, a term outside the sections
(title, chapter heading, preamble), a compound joined by a slash or a Unicode dash, a combining
mark or a text not in NFC, a quotation in any common quote marks, and a future operation whose
timing is known only after the state's date. The markup is synthetic.
"""

from datetime import date

import pytest

from lovspor.legaltime import global_scope
from lovspor.legaltime.archive import Evidence
from lovspor.legaltime.document import Document
from lovspor.legaltime.global_terms import lists_act, read_terms
from lovspor.legaltime.replay import ReplayState
from lovspor.legaltime.run import events_for, state_at
from lovspor.legaltime.silence import GLOBAL_REPLACEMENT
from tests.unit.test_legaltime_893_nested_timing import _doc, _header, _p, _part
from tests.unit.test_legaltime_1097_global_apply import (
    ACT,
    AFTER,
    AMENDER,
    BASE,
    HEAD,
    MEMBER,
    NEW,
    OP_ID,
    OWED,
    REPLACEMENT,
    S1,
    S13_2,
    S15_8,
    _act,
    _amender,
    _applied,
    _globals,
    _ledd,
    _owes,
    _state,
    _text,
)

REAL_LIST = (
    " lov 17. juli 1992 nr. 100 om barneverntjenester (barnevernloven) lov 26. mai 2020 nr. 52 "
    "Midlertidig lov om tilpasninger i barnehageloven, opplæringslova og friskolelova for å "
    "avhjelpe konsekvenser av utbrudd av covid-19 lov 12. desember 2003 nr. 108 om kompensasjon "
    "av merverdiavgift for kommuner, fylkeskommuner mv. (merverdiavgiftskompensasjonsloven) lov "
    "18. juni 2021 nr. 97"
)


def _owed_global(state: ReplayState) -> bool:
    return any(
        p.startswith(f"{AMENDER}#II:0: {GLOBAL_REPLACEMENT}") for p in state.act_level_problems
    )


# --------------------------------------------------------------------------- 1: list entries


def test_the_archives_list_reads_every_entry() -> None:
    assert lists_act(REAL_LIST, ACT)


@pytest.mark.parametrize(
    "listing",
    [
        " lov 3. juni 2022 nr. 25, friskoleloven og lov 18. juni 2021 nr. 97",
        " friskoleloven, lov 18. juni 2021 nr. 97",
        " lov 18. juni 2021 nr. 97 og barnehageloven",
        " lov 18. juni 2021 nr. 97; tolkeloven",
    ],
)
def test_a_list_with_an_entry_the_citation_grammar_does_not_read_is_refused(listing: str) -> None:
    assert not lists_act(listing, ACT)
    amender = _amender(HEAD + ":" + listing)
    assert _globals(amender) == []
    state = _state(amender)
    assert _text(state, "§13-2") == S13_2
    assert _owed_global(state)


# --------------------------------------------------------------------------- 2: list in one node


def _two_nodes(first: str, second: str) -> Document:
    direct = _p("I lov 4. juli 2003 nr. 84 om frittståande skolar gjøres følgende endringer:")
    body = _part("I", direct, _p("§ 1-1 oppheves."))
    body += _part("II", _ledd(first), _ledd(second)) + _part(
        "III", _p("Loven trer i kraft straks.")
    )
    header = _header(
        AMENDER, "2022-06-15", "2022-06-10 11:50", "Lov om endringer i friskolelova",
        ("lov/2003-07-04-84", ACT),
    )  # fmt: skip
    return _doc(MEMBER, header, body)


def test_a_list_that_may_go_on_in_the_next_node_is_refused() -> None:
    amender = _two_nodes(
        HEAD + ": lov 18. juni 2021 nr. 97 om barnevern", "lov 11. juni 2021 nr. 79"
    )
    assert _globals(amender) == []
    state = _state(amender)
    assert _text(state, "§13-2") == S13_2
    assert _owed_global(state)


def test_a_list_closed_by_a_full_stop_is_read_before_another_node() -> None:
    amender = _two_nodes(HEAD + ": lov 18. juni 2021 nr. 97 om barnevern.", "Annan tekst.")
    assert _globals(amender) == [OP_ID]


# ------------------------------------------------------------------- 3: outside the sections


SECTIONS = (("§1", "Formål", S1), ("§13-2", "Opplysningsplikt", S13_2), ("§15-8", "S", S15_8))


def _framed(
    title: str = "Lov om barnevern", chapter: str = "Kapittel 1", preamble: str = ""
) -> Document:
    """BASE's three sections in one chapter, with a title, a chapter heading and a preamble."""
    articles = "".join(
        f'<article class="legalArticle" data-name="{key}"><span class="legalArticleHeader">'
        f'{key.replace("§", "§ ")}. <span class="legalArticleTitle">{heading}</span></span>'
        f"{_ledd(text)}</article>"
        for key, heading, text in SECTIONS
    )
    body = (_p(preamble) if preamble else "") + _part(chapter, articles)
    header = _header(ACT, "2021-07-01", "2021-06-18 12:00", title, ())
    return _doc("lti/2021/nl-20210618-097.xml", header, body)


def test_the_framed_act_without_the_term_outside_is_replaced() -> None:
    state = _state(_amender(REPLACEMENT), baseline=_framed())
    assert _text(state, "§13-2") == S13_2.replace(*NEW)
    assert state.act_level_problems == ()


@pytest.mark.parametrize(
    "framing",
    [
        {"title": "Lov om barnevern og forholdet til friskolelova"},
        {"chapter": "Kapittel 1. Skolar etter friskolelova"},
        {"preamble": "Loven gjeld saman med friskolelova."},
    ],
)
def test_a_term_outside_the_sections_refuses(framing: dict[str, str]) -> None:
    state = _state(_amender(REPLACEMENT), baseline=_framed(**framing))
    _owes(state)
    assert _text(state, "§13-2") == S13_2


def test_the_announcements_list_of_amended_acts_is_not_the_acts_text() -> None:
    """The enacting member opens with "Endringer i følgende lover: … (friskolelova)."."""
    listed = (
        "Endringer i følgende lover: Lov 4. juli 2003 nr. 84 om frittståande skolar (friskolelova)."
    )
    state = _state(_amender(REPLACEMENT), baseline=_framed(preamble=listed))
    assert _text(state, "§13-2") == S13_2.replace(*NEW)
    assert state.act_level_problems == ()


def _with_amendments(instruction: str) -> Document:
    """BASE plus § 18-2, which amends other acts; ``instruction`` sits inside it, unread as ledd."""
    article = (
        '<article class="legalArticle" data-name="§18-2"><span class="legalArticleHeader">§ 18-2. '
        '<span class="legalArticleTitle">Endringer i andre lover</span></span>'
        + _ledd("Fra den tid loven trer i kraft gjøres følgende endringer i andre lover:")
        + _p(instruction)
        + "</article>"
    )
    articles = "".join(
        f'<article class="legalArticle" data-name="{key}"><span class="legalArticleHeader">'
        f'{key.replace("§", "§ ")}. <span class="legalArticleTitle">{heading}</span></span>'
        f"{_ledd(text)}</article>"
        for key, heading, text in (
            ("§13-2", "Opplysningsplikt", S13_2),
            ("§15-8", "Samarbeid", S15_8),
        )
    )
    header = _header(ACT, "2021-07-01", "2021-06-18 12:00", "Lov om barnevern", ())
    return _doc("lti/2021/nl-20210618-097.xml", header, articles + article)


def test_an_instruction_amending_another_act_inside_the_act_is_not_its_text() -> None:
    """barnevernsloven § 18-2 nr. 15: "I lov 4. juli 2003 nr. 84 om frittståande skolar …"."""
    baseline = _with_amendments(
        "15. I lov 4. juli 2003 nr. 84 om frittståande skolar gjøres følgende endringer:"
    )
    state = _state(_amender(REPLACEMENT), baseline=baseline)
    assert _text(state, "§13-2") == S13_2.replace(*NEW)
    assert state.act_level_problems == ()


def test_a_paragraph_with_the_term_inside_an_ordinary_section_refuses() -> None:
    article = (
        '<article class="legalArticle" data-name="§2"><span class="legalArticleHeader">§ 2. '
        '<span class="legalArticleTitle">Plikt</span></span>'
        + _ledd("Første ledd.")
        + _p("Gjeld òg etter friskolelova.")
        + "</article>"
    )
    plain = _act(("§13-2", "Opplysningsplikt", S13_2))
    header = _header(ACT, "2021-07-01", "2021-06-18 12:00", "Lov om barnevern", ())
    baseline = _doc(plain.member, header, article + _section_xml(plain))
    state = _state(_amender(REPLACEMENT), baseline=baseline)
    _owes(state)


def _section_xml(document: Document) -> str:
    return "".join(
        f'<article class="legalArticle" data-name="{p.key}"><span class="legalArticleHeader">'
        f'{p.label}. <span class="legalArticleTitle">{p.heading}</span></span>'
        f"{''.join(_ledd(ledd.text) for ledd in p.ledd)}</article>"
        for p in document.provisions
    )


# --------------------------------------------------------------------------- 4: compound joins


@pytest.mark.parametrize(
    "text",
    [
        "Etter friskolelova/privatskolelova gjeld dette.",
        "Etter friskolelova\u2013endringa gjeld dette.",  # en dash
        "Etter friskolelova\u2014endringa gjeld dette.",  # em dash
        "Etter skule\u2010friskolelova gjeld dette.",  # Unicode hyphen
        "Etter skule\u2011friskolelova gjeld dette.",  # non-breaking hyphen
        "Etter friskolelova\u2212endringa gjeld dette.",  # minus sign
    ],
)
def test_a_compound_joined_by_a_slash_or_a_dash_refuses(text: str) -> None:
    state = _state(
        _amender(REPLACEMENT), baseline=_act(("§13-2", "Plikt", S13_2), ("§15-8", "S", text))
    )
    _owes(state)
    assert _text(state, "§15-8") == text


# --------------------------------------------------------------------------- 5: Unicode forms


def test_a_combining_mark_after_the_term_refuses() -> None:
    text = "Etter friskolelova̲ gjeld dette."  # combining low line: NFC keeps it apart
    state = _state(
        _amender(REPLACEMENT), baseline=_act(("§13-2", "Plikt", S13_2), ("§15-8", "S", text))
    )
    _owes(state)


def test_a_text_not_in_nfc_where_a_term_occurs_refuses() -> None:
    decomposed = "Gjeld frittsta\u030aende skoler og friskolelova."  # å as a + ring
    state = _state(
        _amender(REPLACEMENT), baseline=_act(("§13-2", "Plikt", S13_2), ("§15-8", "S", decomposed))
    )
    _owes(state)
    assert _text(state, "§15-8") == decomposed


def test_terms_are_read_in_nfc() -> None:
    head = "I følgende lover skal «frittsta\u030aende skoler» erstattes med «private skolar»"
    assert read_terms(head) == (("frittstående skoler", "private skolar"),)


# --------------------------------------------------------------------------- 6: quotation marks


@pytest.mark.parametrize(
    "text",
    [
        'Lova som heiter "friskolelova" gjeld.',
        "Lova som heiter \u201cfriskolelova\u201d gjeld.",
        "Lova som heiter \u2018friskolelova\u2019 gjeld.",
        "Lova som heiter \u201efriskolelova\u201c gjeld.",
    ],
)
def test_a_term_inside_any_quotation_marks_refuses(text: str) -> None:
    state = _state(
        _amender(REPLACEMENT), baseline=_act(("§13-2", "Plikt", S13_2), ("§15-8", "S", text))
    )
    _owes(state)
    assert _text(state, "§15-8") == text


# --------------------------------------------------------------------------- 7, 10: known_from


DECISION = "lti/2022/sf-20220801-0100.xml"


def _decided() -> Evidence:
    """The member awaits a decision; one published 2022-08-01 dates it 2022-09-01."""
    amender = _amender(
        REPLACEMENT,
        closing="Loven gjelder fra den tid Kongen bestemmer.",
        in_force="Kongen bestemmer",
    )
    title = "Ikraftsetting av lov 10. juni 2022 nr. 39 om endringer i friskolelova"
    header = _header(
        "forskrift/2022-08-01-100", "2022-09-01", "2022-08-01 12:00", title, (AMENDER,)
    )
    decision = _doc(DECISION, header, _p("Loven trer i kraft 1. september 2022."))
    return Evidence(act=ACT, archives=(), baseline=BASE, amenders=(amender,), decisions=(decision,))


def _decided_state(at: date) -> ReplayState:
    evidence = _decided()
    return state_at(evidence, events_for(evidence), at)


def test_the_decision_dates_the_operation_and_is_known_from_its_publication() -> None:
    (event,) = [e for e in events_for(_decided()) if e.operation.kind == "replace_globally"]
    assert (event.timing.status, event.timing.effective) == ("dated", date(2022, 9, 1))
    assert event.timing.known_from == date(2022, 8, 1)


def test_a_future_operation_not_yet_known_keeps_the_problem() -> None:
    """At 2022-07-01 the date is in the future, but nothing published by then states it."""
    state = _decided_state(AFTER)
    assert OP_ID in state.future
    assert OWED in state.act_level_problems


def test_a_future_operation_known_by_the_date_clears_the_problem() -> None:
    state = _decided_state(date(2022, 8, 15))
    assert OP_ID in state.future
    assert OWED not in state.act_level_problems


def test_once_applied_the_decided_operation_clears_the_problem() -> None:
    state = _decided_state(date(2022, 9, 1))
    assert _applied(state)["§13-2"] == (OP_ID,)
    assert OWED not in state.act_level_problems


# --------------------------------------------------------------------------- the global scope


def test_the_outside_text_of_a_plain_act_is_its_title_only() -> None:
    assert global_scope.outside_text(BASE) == ("Lov om barnevern",)
    assert S1  # BASE's sections are inside, never outside
