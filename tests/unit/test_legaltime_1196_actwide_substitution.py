"""#1196 Stage A: a term substitution across a list of whole acts is read and always refused.

lov/2022-06-10-39 part II (member ``lti/2022/nl-20220610-039.xml``, sha256 ``a3f3103e…``) says
"I følgende lover skal «friskolelova» erstattes med «privatskolelova», … :" over a list of
eight acts, none with a section. Before this change the sentence fell into ``clauses``: no
operation, no problem, so ADR-0020 D7 never saw it. Now every listed act gets one operation of
kind ``substitute_term_act`` that the replay refuses at act level. No text is replaced.

The intro sentence and the list items are quoted from that member; the markup and headers around
them are synthetic. Anything the grammar cannot prove whole stays visible as an operation of no
act, never a clause and never a guessed act.
"""

from datetime import date, datetime

import pytest

from lovspor.legaltime import replay, retitle, run, verify
from lovspor.legaltime.commencement import Decisions, Timing, resolve_timings
from lovspor.legaltime.document import Document, parse_document
from lovspor.legaltime.instructions import Operation, interpret
from lovspor.legaltime.replay import Event, ReplayState
from tests.unit.test_legaltime_baseline import _decision
from tests.unit.test_legaltime_phase4_blanket import _load, _proven

LAW = "lov/2022-06-10-39"
MEMBER = "lti/2022/nl-20220610-039.xml"
FRISKOLELOVA = "lov/2003-07-04-84"
BV = "lov/2021-06-18-97"
INTRO = (
    "I følgende lover skal «friskolelova» erstattes med «privatskolelova», «lov 4. juli 2003 "
    "nr. 84 om frittståande skolar» med «lov 4. juli 2003 nr. 84 om private skolar med rett til "
    "statstilskot (privatskolelova)», «friskolelovas» med «privatskolelovas», «frittstående "
    "skoler» med «skoler godkjent etter privatskolelova» og «friskolar» med «skolar godkjent "
    "etter privatskolelova»:"
)
ITEMS = (
    ("lov 17. juli 1992 nr. 100 om barneverntjenester (barnevernloven)", "lov/1992-07-17-100"),
    (
        "lov 17. juli 1998 nr. 61 om grunnskolen og den vidaregåande opplæringa (opplæringslova)",
        "lov/1998-07-17-61",
    ),
    (
        "lov 26. mai 2020 nr. 52 Midlertidig lov om tilpasninger i barnehageloven, "
        "opplæringslova og friskolelova for å avhjelpe konsekvenser av utbrudd av covid-19",
        "lov/2020-05-26-52",
    ),
    ("lov 17. juni 2005 nr. 64 om barnehager (barnehageloven)", "lov/2005-06-17-64"),
    (
        "lov 12. desember 2003 nr. 108 om kompensasjon av merverdiavgift for kommuner, "
        "fylkeskommuner mv. (merverdiavgiftskompensasjonsloven)",
        "lov/2003-12-12-108",
    ),
    ("lov 18. juni 2021 nr. 97 om barnevern (barnevernsloven)", BV),
    (
        "lov 11. juni 2021 nr. 79 om offentlige organers ansvar for bruk av tolk mv. (tolkeloven)",
        "lov/2021-06-11-79",
    ),
    (
        "lov 11. juni 2021 nr. 78 om endringer i velferdstjenestelovgivningen (samarbeid, "
        "samordning og barnekoordinator)",
        "lov/2021-06-11-78",
    ),
)
HEADER_CHANGES = (
    "lov/1992-07-17-100", "lov/1998-07-17-61", FRISKOLELOVA, "lov/2003-12-12-108",
    "lov/2005-06-17-64", "lov/2020-05-26-52", "lov/2021-06-11-78", "lov/2021-06-11-79", BV,
)  # fmt: skip
CLAUSE = "Loven trer i kraft fra den tiden Kongen bestemmer."
PART_I = (
    "I lov 4. juli 2003 nr. 84 om frittståande skolar gjøres følgende endringer:",
    "§ 1-1 skal lyde:",
    "Syntetisk ledd.",
)  # synthetic body; the intro names friskolelova as part I of the member does
DECISION = _decision(
    "forskrift/2022-06-10-997",
    "Ikraftsetting av lov 10. juni 2022 nr. 39 om endringer i friskolelova (nytt navn på loven "
    "og oppheving av to godkjenningsgrunnlag)",
    "2022-06-15",
    "Loven trer i kraft 15. juni 2022.",
    "2022-06-13 11:15",
)
REFUSAL = "term substitution across listed acts: occurrences not located (#1196)"


def _list(*items: str) -> str:
    entries = "".join(
        f'<li data-li-identifier="-" data-name="-"><article class="listArticle">'
        f'<article class="legalP">{item}</article></article></li>'
        for item in items
    )
    return f'<ul class="defaultList">{entries}</ul>'


def _section(label: str, *articles: str) -> str:
    return f'<section class="section"><h2>{label}</h2>{"".join(articles)}</section>'


def _ledd(text: str) -> str:
    return f'<article class="legalP">{text}</article>'


def _law(part_ii: str, changes: tuple[str, ...] = HEADER_CHANGES) -> Document:
    listed = "".join(f"<li>{refid}</li>" for refid in changes)
    xml = (
        f'<html><body><header><dl><dd class="refid">{LAW}</dd>'
        '<dd class="dateInForce">Kongen bestemmer</dd>'
        '<dd class="dateOfPublication">2022-06-10 11:50</dd>'
        '<dd class="title">Lov om endringer i friskolelova</dd>'
        f'<dd class="changesToDocuments"><ul>{listed}</ul></dd></dl></header><main>'
        + _section("I", *(_ledd(text) for text in PART_I))
        + _section("II", part_ii)
        + _section("III", _ledd(CLAUSE))
        + "</main></body></html>"
    )
    return parse_document(xml.encode(), MEMBER)


def _member(intro: str = INTRO, items: tuple[str, ...] = tuple(i for i, _ in ITEMS)) -> Document:
    return _law(f'<article class="legalP">{intro}{_list(*items)}</article>')


def _actwide(document: Document) -> list[Operation]:
    return [op for op in interpret(document).operations if op.kind == "substitute_term_act"]


# 1. The proven shape: one refused operation per listed act ----------------------------------


def test_every_listed_act_gets_one_operation_in_list_order() -> None:
    ops = _actwide(_member())
    assert [(op.id, op.act) for op in ops] == [
        (f"{LAW}#1:II:0.0-{k}", refid) for k, (_, refid) in enumerate(ITEMS, 1)
    ]
    for op in ops:
        assert (op.instruction, op.part, op.term_old, op.term_new, op.locations) == (
            INTRO, "II", None, None, "",
        )  # fmt: skip
        assert op.address.model_dump(exclude_defaults=True) == {}


def test_the_intro_is_no_longer_a_clause_and_the_commencement_clause_still_is() -> None:
    clauses = interpret(_member()).clauses
    assert INTRO not in " ".join(clauses)
    assert CLAUSE in clauses


def test_an_act_cited_inside_the_quoted_terms_gets_no_operation() -> None:
    assert FRISKOLELOVA in HEADER_CHANGES  # the header lists it, the list does not
    assert FRISKOLELOVA not in {op.act for op in _actwide(_member())}


def test_a_title_naming_other_acts_resolves_by_its_citation_alone() -> None:
    covid = ITEMS[2][0]
    assert [op.act for op in _actwide(_member(items=(covid,)))] == ["lov/2020-05-26-52"]


def test_part_i_operations_are_unchanged() -> None:
    ops = interpret(_member()).operations
    assert [(op.id, op.kind, op.act) for op in ops if op.part == "I"] == [
        (f"{LAW}#0:I:1.0", "replace_section", FRISKOLELOVA),
    ]


def test_the_nynorsk_lead_reads_the_same_way() -> None:
    intro = "I følgjande lover skal «friskolar» endrast til «private skolar»:"
    ops = _actwide(_member(intro=intro, items=(ITEMS[5][0],)))
    assert [(op.act, op.instruction) for op in ops] == [(BV, intro)]


def test_a_single_pair_with_a_term_word_is_read() -> None:
    intro = "I følgende lover skal uttrykket «friskolelova» erstattes med «privatskolelova»:"
    assert [op.act for op in _actwide(_member(intro=intro, items=(ITEMS[5][0],)))] == [BV]


# 2. Fail-closed: anything not proven whole stays visible, of no act --------------------------


@pytest.mark.parametrize(
    "intro",
    [
        "I følgende lover skal «friskolelova» erstattes med «privatskolelova», «friskolelovas»:",
        "I følgende lover skal «friskolelova» erstattes med «privatskolelova» «x» med «y»:",
        "I følgende lover skal «friskolelova» erstattes med «privatskolelova»",
        "I følgende lover skal «friskolelova» erstattes med privatskolelova:",
        "I følgende lover skal «friskolelova» erstattes med «privatskolelova» i § 3:",
    ],
)
def test_pairs_the_grammar_cannot_account_for_give_one_operation_of_no_act(intro: str) -> None:
    document = _member(intro=intro)
    ops = _actwide(document)
    assert [(op.id, op.act) for op in ops] == [(f"{LAW}#1:II:0.0", None)]
    assert ops[0].instruction == document.parts[1].nodes[0].text
    assert not any(intro[:30] in clause for clause in interpret(document).clauses)


def test_no_list_gives_one_operation_of_no_act() -> None:
    document = _law(_ledd(INTRO))
    assert [(op.id, op.act) for op in _actwide(document)] == [(f"{LAW}#1:II:0.0", None)]
    assert INTRO not in interpret(document).clauses


def test_an_empty_list_gives_one_operation_of_no_act() -> None:
    document = _law(f'<article class="legalP">{INTRO}<ul class="defaultList"></ul></article>')
    assert [op.act for op in _actwide(document)] == [None]


def test_text_after_the_list_gives_one_operation_of_no_act() -> None:
    document = _law(f'<article class="legalP">{INTRO}{_list(ITEMS[5][0])} og andre.</article>')
    assert [op.act for op in _actwide(document)] == [None]


def test_an_entry_that_is_not_one_list_article_gives_one_operation_of_no_act() -> None:
    entry = f'<ul class="defaultList"><li>{ITEMS[5][0]}</li></ul>'
    document = _law(f'<article class="legalP">{INTRO}{entry}</article>')
    assert [op.act for op in _actwide(document)] == [None]


@pytest.mark.parametrize(
    "item",
    [
        "lov om barnevern (barnevernsloven)",  # no citation
        "lov 18. juni 2021 nr. 97 om barnevern og lov 17. juni 2005 nr. 64 om barnehager",  # two
        "lov 18. juni 2021 nr. 97 om barnevern § 13-2",  # a section: not this shape
        "lov 18. juni 2021 nr. 98 om barnevern (barnevernsloven)",  # not in the header
        "lov 31. juni 2021 nr. 97 om barnevern (barnevernsloven)",  # an impossible date
        "lov 18. juni 2021 om barnevern (barnevernsloven)",  # date only, numbered act that day
    ],
)
def test_an_unproven_item_is_an_operation_of_no_act_and_the_others_keep_theirs(item: str) -> None:
    items = (ITEMS[3][0], item, ITEMS[6][0])
    assert [(op.id[-2:], op.act) for op in _actwide(_member(items=items))] == [
        ("-1", "lov/2005-06-17-64"), ("-2", None), ("-3", "lov/2021-06-11-79"),
    ]  # fmt: skip


def test_a_date_only_item_the_header_proves_names_its_act() -> None:
    changes = (*HEADER_CHANGES, "lov/1930-02-21")
    document = _law(
        f'<article class="legalP">{INTRO}{_list("lov 21. februar 1930 om skifte")}</article>',
        changes,
    )
    assert [op.act for op in _actwide(document)] == ["lov/1930-02-21"]


def test_a_quoted_citation_in_an_item_does_not_count() -> None:
    item = "lov 18. juni 2021 nr. 97 om barnevern «lov 17. juni 2005 nr. 64»"
    assert [op.act for op in _actwide(_member(items=(item,)))] == [BV]


def test_text_after_the_colon_is_not_the_grammar() -> None:
    intro = "I følgende lover skal «friskolelova» erstattes med «privatskolelova»: se under"
    assert [op.act for op in _actwide(_member(intro=intro))] == [None]


def test_an_entry_whose_child_is_not_a_list_article_gives_one_operation_of_no_act() -> None:
    entry = f'<ul class="defaultList"><li><article class="legalP">{ITEMS[5][0]}</article></li></ul>'
    document = _law(f'<article class="legalP">{INTRO}{entry}</article>')
    assert [op.act for op in _actwide(document)] == [None]


def test_an_intro_inside_the_list_never_binds_what_follows() -> None:
    item = (
        "lov 17. juni 2005 nr. 64. I lov 17. juni 2005 nr. 64 om barnehager gjøres følgende "
        "endringer:"
    )
    shape = f'<article class="legalP">{INTRO}{_list(item)}</article>'
    ops = interpret(_law(shape + '<article class="defaultP">§ 1 oppheves.</article>')).operations
    assert [(op.kind, op.act) for op in ops if op.part == "II"] == [
        ("substitute_term_act", None), ("repeal_section", None),
    ]  # fmt: skip


BV_INTRO = "I lov 18. juni 2021 nr. 97 om barnevern gjøres følgende endringer:"


@pytest.mark.parametrize("before", ["§ 1 skal lyde:", "§ 1 oppheves."])
@pytest.mark.parametrize("css", ["legalP", "defaultP"])
def test_the_shape_after_another_instruction_is_never_its_payload(before: str, css: str) -> None:
    shape = f'<article class="{css}">{INTRO}{_list(ITEMS[5][0])}</article>'
    article = f'<article class="legalArticle">{_ledd(BV_INTRO)}{_ledd(before)}{shape}</article>'
    ops = [op for op in interpret(_law(article)).operations if op.part == "II"]
    assert [op.kind for op in ops] == [ops[0].kind, "substitute_term_act"]
    assert ops[0].act == BV
    assert all(INTRO not in ledd.text for ledd in ops[0].ledd)


def test_the_shape_closes_the_block_before_it() -> None:
    shape = f'<article class="legalP">{INTRO}{_list(ITEMS[5][0])}</article>'
    body = _ledd(BV_INTRO) + _ledd("§ 1 oppheves.") + shape + _ledd("§ 5 oppheves.")
    article = f'<article class="legalArticle">{body}</article>'
    ops = [op for op in interpret(_law(article)).operations if op.part == "II"]
    assert [(op.kind, op.act) for op in ops] == [
        ("repeal_section", BV), ("substitute_term_act", BV), ("repeal_section", None),
    ]  # fmt: skip


def test_a_paragraph_node_of_the_shape_is_never_dropped() -> None:
    document = _law(f'<article class="defaultP">{INTRO}{_list(ITEMS[5][0])}</article>')
    # a paragraph carries no ledd markup to read the list from: one operation of no act
    assert [(op.id, op.act) for op in _actwide(document)] == [(f"{LAW}#1:II:0.0", None)]
    assert INTRO not in " ".join(interpret(document).clauses)


# 3. No widening: other shapes keep today's path ----------------------------------------------


@pytest.mark.parametrize("css", ["legalP", "defaultP"])
def test_a_located_substitution_the_old_grammar_reads_is_not_taken(css: str) -> None:
    intro = f'<article class="{css}">I følgende lover skal ordet «a» endres til «b»:</article>'
    document = _law(intro + _ledd("lov 18. juni 2021 nr. 97 om barnevern § 13-2"))
    ops = interpret(document).operations
    assert [(op.kind, op.act, op.locations) for op in ops if op.part == "II"] == [
        ("substitute_term", BV, "§ 13-2"),
    ]


@pytest.mark.parametrize(
    "intro",
    [
        "I følgende bestemmelser skal «friskolelova» erstattes med «privatskolelova»:",
        "1. I følgjande lover skal omgrepet «skogoppsyn» endrast til «skogbruksstyresmakt»:",
        "I følgende lover skal friskolelova erstattes med privatskolelova:",
    ],
)
def test_other_leads_are_not_this_shape(intro: str) -> None:
    assert _actwide(_member(intro=intro)) == []


# 4. Timing: the part takes the law's own decision, as part I does ----------------------------


def test_part_ii_operations_take_the_decision_part_i_takes() -> None:
    law = _member()
    reading = interpret(law)
    timings = resolve_timings(
        law, reading.clauses, reading.operations, Decisions(documents=(DECISION,))
    )
    part_i = timings[f"{LAW}#0:I:1.0"]
    assert (part_i.status, part_i.effective) == ("dated", date(2022, 6, 15))
    for op in _actwide(law):
        assert timings[op.id] == part_i


# 5. Replay: always refused at act level, never applied ---------------------------------------

ACT = "lov/2019-06-14-99"  # the blanket fixtures' act, in force from 2021-01-01
ENACTED = Timing(status="dated", effective=date(2021, 1, 1))
DATED = Timing(status="dated", effective=date(2022, 6, 15), known_from=date(2022, 6, 13))
OP_ID = f"{LAW}#1:II:0.0-6"


def _event(act: str | None = ACT) -> Event:
    op = Operation(
        id=OP_ID, kind="substitute_term_act", act=act, address={}, instruction=INTRO, part="II",
    )  # type: ignore[arg-type]  # fmt: skip
    return Event(
        sequence=0, law=LAW, member=MEMBER, operation=op, timing=DATED,
        published_at=datetime(2022, 6, 10, 11, 50),
    )  # fmt: skip


def _state(at: date, baseline: Timing = ENACTED, act: str | None = ACT) -> ReplayState:
    return replay.replay(_load("enacting.xml"), baseline, [_event(act)], at)


def test_from_its_date_the_operation_is_an_act_level_problem_and_nothing_is_applied() -> None:
    clean = replay.replay(_load("enacting.xml"), ENACTED, [], date(2023, 1, 1))
    state = _state(date(2023, 1, 1))
    assert state.act_level_problems == (f"{OP_ID}: {REFUSAL}",)
    assert state.unresolved == ((OP_ID, REFUSAL),)
    assert state.applied == ()
    assert [p.ledd for p in state.provisions] == [p.ledd for p in clean.provisions]
    assert _proven(state) == set()


def test_before_its_date_it_is_future_and_proves_nothing_away() -> None:
    state = _state(date(2022, 6, 14))
    assert state.future == (OP_ID,)
    assert state.act_level_problems == ()
    assert _proven(state)


def test_an_act_not_yet_in_force_withholds_it_then_refuses_it_from_commencement() -> None:
    later = Timing(status="dated", effective=date(2023, 1, 1))
    assert _state(date(2022, 7, 1), baseline=later).withheld == (OP_ID,)
    assert _state(date(2022, 7, 1), baseline=later).act_level_problems == ()
    assert _state(date(2023, 1, 1), baseline=later).act_level_problems == (f"{OP_ID}: {REFUSAL}",)


def test_every_section_is_unresolved_under_the_blanket() -> None:
    state = _state(date(2023, 1, 1))
    verdicts = {s.verdict for s in verify.verify(state, _load("consolidated.xml")).sections}
    assert verdicts == {"unresolved"}


def test_an_operation_of_no_act_is_an_unattributed_problem() -> None:
    state = _state(date(2023, 1, 1), act=None)
    assert state.act_level_problems == (f"{OP_ID}: unattributed operation, act unknown ({MEMBER})",)


# 6. Neighbours that read operation ids keep working ------------------------------------------


def test_node_index_is_read_from_the_suffixed_id() -> None:
    found = retitle._by_node(tuple(_actwide(_member())))
    assert list(found) == [("1:II", 0)]
    assert len(found[("1:II", 0)]) == len(ITEMS)


def test_retitled_acts_are_unchanged() -> None:
    assert retitle.retitled_acts(_member()) == retitle.retitled_acts(_law(_ledd("Syntetisk.")))


def test_the_replay_version_moves_with_the_new_operation_kind() -> None:
    assert run.REPLAY_VERSION == "legaltime-replay-38"
