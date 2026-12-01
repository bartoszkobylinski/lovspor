"""#1097, owner ruling 2026-12-01 (#861 comment 7320132326 item 1): a global word replacement.

"I følgende lover skal «friskolelova» erstattes med «privatskolelova» …: <acts>" is applied to
the act, narrowly, only when every one of these holds:

1. the list cites the act by date and number, read by the citation grammar;
2. each place replaced is an exact token of a listed term in the act's text at the operation's
   effective step (no inflected, cased or embedded form, no quoted citation, no heading);
3. the member part's commencement is proven by the existing machinery;
4. at least one place is replaced.

Every section replaced records the operation; the operation carries member, refid and the
digest of the sentence read. Anything else keeps the #1100 act-level problem, and the replay
refuses the operation as a whole. The markup is synthetic; the sentence shape is the archive's
(``lov/2022-06-10-39`` part II).
"""

from datetime import date
from hashlib import sha256

import pytest

from lovspor.legaltime import verify
from lovspor.legaltime.archive import Evidence
from lovspor.legaltime.document import Document
from lovspor.legaltime.global_terms import read_terms
from lovspor.legaltime.replay import ReplayState
from lovspor.legaltime.run import build_report, events_for, state_at
from lovspor.legaltime.silence import GLOBAL_REPLACEMENT
from lovspor.legaltime.verify import PROVEN
from tests.unit.test_legaltime_893_nested_timing import _doc, _header, _p, _part

ACT = "lov/2021-06-18-97"  # barnevernsloven
OTHER = "lov/2003-07-04-84"  # friskolelova
AMENDER = "lov/2022-06-10-39"
MEMBER = "lti/2022/nl-20220610-039.xml"
EFFECTIVE = date(2022, 6, 15)
AFTER = date(2022, 7, 1)
HEAD = (
    "I følgende lover skal «friskolelova» erstattes med «privatskolelova», «lov 4. juli 2003 nr. "
    "84 om frittståande skolar» med «lov 4. juli 2003 nr. 84 om private skolar med rett til "
    "statstilskot (privatskolelova)», «friskolelovas» med «privatskolelovas», «frittstående "
    "skoler» med «skoler godkjent etter privatskolelova» og «friskolar» med «skolar godkjent "
    "etter privatskolelova»"
)
LIST = (
    ": lov 17. juli 1992 nr. 100 om barneverntjenester (barnevernloven) lov 11. juni 2021 nr. 79 "
    "om offentlige organers ansvar for bruk av tolk mv. (tolkeloven) lov 18. juni 2021 nr. 97"
)
REPLACEMENT = HEAD + LIST
OP_ID = f"{AMENDER}#1:II:0.global"
QUOTE = sha256(REPLACEMENT.encode("utf-8")).hexdigest()
OWED = f"{AMENDER}#II:0: {GLOBAL_REPLACEMENT} ({MEMBER}; quote sha256 {QUOTE})"

S13_2 = "Også yrkesutøvere i medhold av familievernkontorloven og friskolelova plikter å gi svar."
S15_8 = "Med tjenesteyter menes skoler som får statstilskudd etter friskolelova § 6-1."
S1 = "Loven gjelder barnevern."
NEW = ("friskolelova", "privatskolelova")


def _ledd(text: str) -> str:
    return f'<article class="legalP">{text}</article>'


def _act(*sections: tuple[str, str, str]) -> Document:
    """The act with (key, heading, ledd text) per section, in force 2021-07-01."""
    body = "".join(
        f'<article class="legalArticle" data-name="{key}"><span class="legalArticleHeader">'
        f'{key.replace("§", "§ ")}. <span class="legalArticleTitle">{heading}</span></span>'
        f"{_ledd(text)}</article>"
        for key, heading, text in sections
    )
    header = _header(ACT, "2021-07-01", "2021-06-18 12:00", "Lov om barnevern", ())
    return _doc("lti/2021/nl-20210618-097.xml", header, body)


BASE = _act(
    ("§1", "Formål", S1), ("§13-2", "Opplysningsplikt", S13_2), ("§15-8", "Samarbeid", S15_8)
)  # fmt: skip


def _amender(
    text: str, closing: str = "Loven trer i kraft straks.", in_force: str = ""
) -> Document:
    """Part I amends friskolelova itself, part II holds ``text``, part III the commencement."""
    direct = _p("I lov 4. juli 2003 nr. 84 om frittståande skolar gjøres følgende endringer:")
    body = _part("I", direct, _p("§ 1-1 oppheves.")) + _part("II", _ledd(text))
    body += _part("III", _p(closing))
    header = _header(
        AMENDER, in_force or "2022-06-15", "2022-06-10 11:50", "Lov om endringer i friskolelova",
        (OTHER, ACT),
    )  # fmt: skip
    return _doc(MEMBER, header, body)


def _evidence(amender: Document, baseline: Document = BASE) -> Evidence:
    return Evidence(act=ACT, archives=(), baseline=baseline, amenders=(amender,), decisions=())


def _state(amender: Document, at: date = AFTER, baseline: Document = BASE) -> ReplayState:
    evidence = _evidence(amender, baseline)
    return state_at(evidence, events_for(evidence), at)


def _text(state: ReplayState, key: str) -> str:
    return next(p for p in state.provisions if p.key == key).ledd[0].text


def _applied(state: ReplayState) -> dict[str, tuple[str, ...]]:
    return {p.key: p.applied for p in state.provisions}


def _globals(amender: Document) -> list[str]:
    events = events_for(_evidence(amender))
    return [e.operation.id for e in events if e.operation.kind == "replace_globally"]


def _refused(text: str, *sections: tuple[str, str, str]) -> ReplayState:
    """The state after REPLACEMENT on an act with ``sections`` and a § 15-8 reading ``text``."""
    baseline = _act(*sections, ("§15-8", "Samarbeid", text))
    return _state(_amender(REPLACEMENT), baseline=baseline)


# --------------------------------------------------------------------------- applied


def test_the_replacement_is_read_as_one_operation_for_the_act() -> None:
    events = [e for e in events_for(_evidence(_amender(REPLACEMENT))) if e.law == AMENDER]
    (event,) = [e for e in events if e.operation.kind == "replace_globally"]
    assert (event.operation.id, event.member, event.operation.act) == (OP_ID, MEMBER, ACT)
    assert event.operation.quote_sha256 == QUOTE
    assert event.operation.terms[0] == NEW
    assert len(event.operation.terms) == 5
    assert (event.timing.status, event.timing.effective) == ("dated", EFFECTIVE)


def test_every_section_holding_the_term_is_replaced_dated_and_attributed() -> None:
    state = _state(_amender(REPLACEMENT))
    assert _text(state, "§13-2") == S13_2.replace(*NEW)
    assert _text(state, "§15-8") == S15_8.replace(*NEW)
    assert _text(state, "§1") == S1
    assert _applied(state) == {"§1": (), "§13-2": (OP_ID,), "§15-8": (OP_ID,)}
    assert OP_ID in state.applied
    assert state.act_level_problems == ()
    xml = next(p for p in state.provisions if p.key == "§13-2").ledd[0].xml
    assert "privatskolelova" in xml and "friskolelova" not in xml


def test_before_the_effective_date_the_text_is_unchanged_and_proven() -> None:
    state = _state(_amender(REPLACEMENT), date(2022, 6, 12))  # published, not yet effective
    assert _text(state, "§13-2") == S13_2
    assert state.future == (OP_ID,)
    assert state.act_level_problems == ()


def test_the_replaced_state_verifies_against_an_oracle_with_the_new_term() -> None:
    oracle = _act(
        ("§1", "Formål", S1),
        ("§13-2", "Opplysningsplikt", S13_2.replace(*NEW)),
        ("§15-8", "Samarbeid", S15_8.replace(*NEW)),
    )
    verification = verify.verify(_state(_amender(REPLACEMENT)), oracle)
    proven = {s.key for s in verification.sections if s.verdict in PROVEN}
    assert proven == {"§1", "§13-2", "§15-8"}


def test_the_report_carries_the_terms_and_the_quote_digest() -> None:
    report = build_report(_evidence(_amender(REPLACEMENT)), [AFTER], None, [])
    (record,) = [e for e in report["events"] if e["operation"]["kind"] == "replace_globally"]
    assert record["member"] == MEMBER and record["law"] == AMENDER
    assert record["operation"]["quote_sha256"] == QUOTE
    assert record["operation"]["terms"][0] == list(NEW)
    assert report["states"][0]["act_level_problems"] == []


def test_a_listed_inflected_form_is_its_own_term() -> None:
    """«friskolelovas» is listed, so it is replaced as its own token, not seen as an inflection."""
    state = _refused("Etter friskolelovas regler og friskolelova.")
    assert _text(state, "§15-8") == "Etter privatskolelovas regler og privatskolelova."
    assert state.act_level_problems == ()


@pytest.mark.parametrize(
    "head",
    [
        "I følgende lover skal «friskolelova» endres til «privatskolelova»",
        "I følgende lover skal ordet «friskolelova» byttes ut med «privatskolelova»",
        "I følgende lover skal «friskolelova» erstattes av «privatskolelova»",
        "I følgende lover endres «friskolelova» til «privatskolelova»",
        "I følgjande lovar vert «friskolelova» endra til «privatskolelova»",
        "I følgjande lovar skal «friskolelova» byttast ut med «privatskolelova»",
        "I følgjande lover skal «friskolelova» endrast til «privatskolelova»",
        "I følgende lover skal i alle bestemmelser «friskolelova» erstattes med «privatskolelova»",
    ],
)
def test_close_variants_of_the_shape_are_applied(head: str) -> None:
    state = _state(_amender(head + LIST))
    assert _text(state, "§13-2") == S13_2.replace(*NEW)
    assert state.act_level_problems == ()


def test_several_terms_before_one_verb_pair_in_order() -> None:
    head = "I følgende lover skal ordene «familievernkontorloven» og «friskolelova» erstattes med "
    head += "«familievernloven» og «privatskolelova»"
    state = _state(_amender(head + LIST))
    expected = S13_2.replace(*NEW).replace("familievernkontorloven", "familievernloven")
    assert _text(state, "§13-2") == expected
    assert state.act_level_problems == ()


# --------------------------------------------------------------------------- refused


def _owes(state: ReplayState) -> None:
    """Refused: no section records the operation, the #1100 problem stays."""
    assert OWED in state.act_level_problems
    assert OP_ID not in state.applied
    assert all(OP_ID not in applied for applied in _applied(state).values())


def test_an_unlisted_inflected_form_refuses_the_whole_replacement() -> None:
    """Only «friskolelova» is listed; its genitive «friskolelovas» is ambiguous, nothing changes."""
    sentence = "I følgende lover skal «friskolelova» erstattes med «privatskolelova»" + LIST
    baseline = _act(("§13-2", "Plikt", S13_2), ("§15-8", "Samarbeid", "Etter friskolelovas § 6-1."))
    state = _state(_amender(sentence), baseline=baseline)
    digest = sha256(sentence.encode("utf-8")).hexdigest()
    assert f"{AMENDER}#II:0: {GLOBAL_REPLACEMENT} ({MEMBER}; quote sha256 {digest})" in (
        state.act_level_problems
    )
    assert state.applied == ()
    assert _text(state, "§13-2") == S13_2  # atomic: the clean section is not replaced either
    assert _applied(state) == {"§13-2": (), "§15-8": ()}
    problems = next(p for p in state.provisions if p.key == "§13-2").problems
    assert problems == (
        f"{OP_ID}: §15-8: «friskolelova» occurs in a form other than the exact term",
    )


@pytest.mark.parametrize(
    "text",
    [
        "Etter tilskotsfriskolelova gjeld dette.",  # inside a longer word
        "Etter friskolelova-endringa gjeld dette.",  # hyphenated compound
        "Friskolelova gjeld.",  # another case
        "Lova som heiter «friskolelova» gjeld.",  # inside a quotation
    ],
)
def test_a_form_other_than_the_exact_token_refuses(text: str) -> None:
    state = _refused(text, ("§13-2", "Plikt", S13_2))
    _owes(state)
    assert _text(state, "§15-8") == text
    assert _text(state, "§13-2") == S13_2


def test_a_term_in_a_heading_refuses() -> None:
    baseline = _act(("§1", "Forholdet til friskolelova", S1), ("§13-2", "Plikt", S13_2))
    state = _state(_amender(REPLACEMENT), baseline=baseline)
    _owes(state)
    assert _text(state, "§13-2") == S13_2


def test_overlapping_terms_refuse() -> None:
    head = "I følgende lover skal «frittstående skoler» erstattes med «private skoler» og "
    head += "«skoler» med «skolar»"
    baseline = _act(("§1", "Formål", "Gjeld frittstående skoler."))
    state = _state(_amender(head + LIST), baseline=baseline)
    assert _text(state, "§1") == "Gjeld frittstående skoler."
    assert f"{AMENDER}#II:0: {GLOBAL_REPLACEMENT}" in " ".join(state.act_level_problems)
    assert state.applied == ()


def test_a_term_absent_from_the_act_is_an_act_level_problem() -> None:
    state = _state(_amender(REPLACEMENT), baseline=_act(("§1", "Formål", S1)))
    assert OWED in state.act_level_problems
    assert any(p.startswith(f"{OP_ID}: ") for p in state.act_level_problems)
    assert state.applied == ()


def test_an_act_not_in_the_list_gets_no_operation_and_no_problem() -> None:
    amender = _amender(HEAD + LIST.replace(" lov 18. juni 2021 nr. 97", ""))
    assert _globals(amender) == []
    state = _state(amender)
    assert _text(state, "§13-2") == S13_2
    assert not [p for p in state.act_level_problems if GLOBAL_REPLACEMENT in p]


@pytest.mark.parametrize(
    "listed",
    [
        ": barnevernloven, tolkeloven og barnevernsloven",  # short titles only
        ": lov 11. juni 2021 nr. 79 (tolkeloven) og lov 18. juni 2021 om barnevern",  # no number
    ],
)
def test_a_list_not_citing_the_act_by_date_and_number_is_not_applied(listed: str) -> None:
    amender = _amender(HEAD + listed)
    assert _globals(amender) == []
    state = _state(amender)
    assert _text(state, "§13-2") == S13_2
    assert f"{AMENDER}#II:0: {GLOBAL_REPLACEMENT}" in " ".join(state.act_level_problems)


def test_an_unproven_commencement_keeps_the_problem() -> None:
    amender = _amender(
        REPLACEMENT,
        closing="Loven gjelder fra den tid Kongen bestemmer.",
        in_force="Kongen bestemmer",
    )
    state = _state(amender)
    assert _text(state, "§13-2") == S13_2
    assert OWED in state.act_level_problems
    assert OWED in _state(amender, date(2022, 6, 12)).act_level_problems  # pending, not future


@pytest.mark.parametrize(
    "head",
    [
        "I følgende lover skal «friskolelova», «friskolar» erstattes med «privatskolelova»",
        "I følgende lover skal i § 3 «friskolelova» erstattes med «privatskolelova»",
        "I følgende lover skal «friskolelova» og «friskolelova» erstattes med «a» og «b»",
        "I følgende lover skal «friskolelova» erstattes med «privatskolelova» i § 3",
    ],
)
def test_a_term_list_outside_the_grammar_is_not_read(head: str) -> None:
    assert read_terms(head) is None


def test_the_archives_term_list_reads_as_five_pairs() -> None:
    assert read_terms(HEAD) == (
        NEW,
        (
            "lov 4. juli 2003 nr. 84 om frittståande skolar",
            "lov 4. juli 2003 nr. 84 om private skolar med rett til statstilskot (privatskolelova)",
        ),
        ("friskolelovas", "privatskolelovas"),
        ("frittstående skoler", "skoler godkjent etter privatskolelova"),
        ("friskolar", "skolar godkjent etter privatskolelova"),
    )
