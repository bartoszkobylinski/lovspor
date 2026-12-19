"""#1196 Stage B: a substitution across listed acts, applied only on proof (ADR-0020 Addendum 1).

The instruction is lov/2022-06-10-39 part II, in force 2022-06-15 (FOR-2022-06-10-997, known
2022-06-13), as the Stage A tests build it. The listed act here is barnevernsloven with a
synthetic baseline in force 2021-07-01, so that every rule is observable at 2023-01-01. Other
amenders are synthetic; their shapes are the archive's.

Applied: every listed form in S⁻(A, O) is replaced at once, case-sensitive, as whole words.
Refused: atomically for the act, reported on the provisions concerned only when the raw XML
reconciles completely; otherwise at act level. Withheld or unresolved only when no refusal
ground exists.
"""

from datetime import date

import pytest

from lovspor.legaltime import run
from lovspor.legaltime.archive import Evidence
from lovspor.legaltime.document import Document
from lovspor.legaltime.replay import ReplayState
from tests.unit.test_legaltime_893_nested_timing import _doc, _future, _header, _p, _part
from tests.unit.test_legaltime_1196_actwide_substitution import BV, DECISION, _member
from tests.unit.test_legaltime_baseline import _decision

BASE_MEMBER = "lti/2021/nl-20210618-097.xml"
TITLE = "Lov om barnevern (barnevernsloven)"
FRONT = (
    '<article class="defaultP">Følgende lover endres:<ul class="defaultList"><li data-name="1">'
    '<article class="listArticle"><article class="legalP">Lov 4. juli 2003 nr. 84 om'
    " frittståande skolar (friskolelova).</article></article></li></ul></article>"
)
NESTED = (
    '<article class="defaultP">15. I lov 4. juli 2003 nr. 84 om frittståande skolar gjøres'
    " følgende endringer:</article>"
)
AFTER = date(2023, 1, 1)
BEFORE = date(2022, 6, 14)
OWN = "I lov 18. juni 2021 nr. 97 om barnevern gjøres følgende endringer:"


def _art(key: str, *ledd: str, inner: str = "", heading: str = "") -> str:
    label = key.replace("§", "§ ")
    title = f'<span class="legalArticleTitle">{heading}</span>' if heading else ""
    body = "".join(f'<article class="legalP">{t}</article>' for t in ledd)
    return (
        f'<article class="legalArticle" data-name="{key}"><span class="legalArticleHeader">'
        f'<span class="legalArticleValue">{label}.</span>{title}</span>{body}{inner}</article>'
    )


PLAIN = (
    _art("§1", "Elevar i skular etter friskolelova."),
    _art("§2", "Anna."),
    _art("§3", "Meir."),
)


def _baseline(*articles: str, title: str = TITLE, front: str = FRONT, tail: str = "") -> Document:
    head = _header(BV, "2021-07-01", "2021-06-18 12:50", title, ("lov/2003-07-04-84",))
    section = f'<section class="section"><h2>Kapittel 1</h2>{"".join(articles)}</section>'
    return _doc(BASE_MEMBER, head, f"<h1>{title}</h1>{front}{section}{tail}")


def _amender(n: int, in_force: str, published: str, *nodes: str) -> Document:
    refid = f"lov/2022-01-01-{n}"
    head = _header(refid, in_force, published, f"Lov om endringar {n}", (BV,))
    return _doc(f"lti/2022/nl-20220101-{n:03d}.xml", head, _part("I", *nodes))


def _replacing(n: int, in_force: str, published: str, text: str, key: str = "§2") -> Document:
    label = key.replace("§", "§ ")
    nodes = (_p(OWN), _p(f"{label} skal lyde:"), _future(key, "", text))
    return _amender(n, in_force, published, *nodes)


def _evidence(baseline: Document, *amenders: Document) -> Evidence:
    return Evidence(
        act=BV, archives=(), baseline=baseline, amenders=(_member(), *amenders),
        decisions=(DECISION,),
    )  # fmt: skip


def _state(evidence: Evidence, at: date = AFTER) -> ReplayState:
    return run.state_at(evidence, run.events_for(evidence), at)


def _op_id(evidence: Evidence) -> str:
    ids = [
        e.operation.id
        for e in run.events_for(evidence)
        if e.operation.kind == "substitute_term_act"
    ]
    assert len(ids) == 1
    return ids[0]


def _by_key(state: ReplayState) -> dict[str, object]:
    return {p.key: p for p in state.provisions}


def _text(state: ReplayState, key: str) -> str:
    return " ".join(ledd.text for ledd in next(p for p in state.provisions if p.key == key).ledd)


def _problems(state: ReplayState, key: str) -> tuple[str, ...]:
    return next(p for p in state.provisions if p.key == key).problems


def _act_level(state: ReplayState, op: str) -> list[str]:
    return [p for p in state.act_level_problems if p.startswith(op)]


# --- applied -------------------------------------------------------------------------------


def test_every_listed_form_is_replaced_from_the_effective_date() -> None:
    evidence = _evidence(_baseline(*PLAIN))
    op = _op_id(evidence)
    state = _state(evidence)
    assert _text(state, "§1") == "Elevar i skular etter privatskolelova."
    assert op in state.applied and op in next(p for p in state.provisions if p.key == "§1").applied
    assert _act_level(state, op) == [] and _problems(state, "§1") == ()
    before = _state(evidence, BEFORE)
    assert _text(before, "§1") == "Elevar i skular etter friskolelova." and op in before.future


def test_all_five_pairs_are_replaced_at_once() -> None:
    text = (
        "Etter lov 4. juli 2003 nr. 84 om frittståande skolar og friskolelovas § 2 kan friskolar"
        " og frittstående skoler søkje."
    )
    evidence = _evidence(
        _baseline(_art("§1", text, heading="Om friskolelova"), _art("§2", "Anna."))
    )
    state = _state(evidence)
    assert _text(state, "§1") == (
        "Etter lov 4. juli 2003 nr. 84 om private skolar med rett til statstilskot"
        " (privatskolelova) og privatskolelovas § 2 kan skolar godkjent etter privatskolelova"
        " og skoler godkjent etter privatskolelova søkje."
    )
    assert next(p for p in state.provisions if p.key == "§1").heading == "Om privatskolelova"


def test_no_occurrence_applies_as_a_no_op_with_a_complete_reconciliation() -> None:
    evidence = _evidence(_baseline(_art("§1", "Anna."), _art("§2", "Meir.")))
    op = _op_id(evidence)
    state = _state(evidence)
    assert op in state.applied and _act_level(state, op) == []


def test_the_provenance_names_every_replacement() -> None:
    evidence = _evidence(_baseline(*PLAIN))
    report = run.build_report(evidence, [AFTER], None, [])
    (record,) = report["states"][0]["actwide"]
    assert record["outcome"] == "apply" and record["level"] == "provision"
    assert record["operation"] == _op_id(evidence)
    assert record["member"] == "lti/2022/nl-20220610-039.xml" and len(record["member_sha256"]) == 64
    assert record["decisions"] == [[DECISION.member, DECISION.sha256]]
    assert record["replacements"] == [
        {"provision": "§1", "where": "ledd 1", "pair": 1, "form": "friskolelova", "count": 1}
    ]


def test_a_later_operation_applies_to_the_text_the_substitution_left_and_is_never_substituted() -> (
    None
):
    later = _replacing(2, "2022-07-01", "2022-06-20 12:00", "Elevar etter friskolelova.", "§3")
    evidence = _evidence(_baseline(*PLAIN), later)
    state = _state(evidence)
    assert _text(state, "§1") == "Elevar i skular etter privatskolelova."
    assert _text(state, "§3") == "Elevar etter friskolelova."


# --- refused at provision level (complete reconciliation) ------------------------------------


@pytest.mark.parametrize(
    "ground",
    [
        _art("§2", "Etter Friskolelova."),  # another capital
        _art("§2", "Etter friskolelovens § 2."),  # an inflection
        _art("§2", "Ordet «friskolelova» tyder dette."),  # a quotation
        _art("§2", "Etter <i>friskole</i>lova."),  # split by markup
        _art("§2", "Endringar i andre lover:", inner=NESTED),  # a nested amendment
    ],
)
def test_a_provision_level_ground_refuses_the_act_and_names_the_provisions(ground: str) -> None:
    evidence = _evidence(_baseline(PLAIN[0], ground, PLAIN[2]))
    op = _op_id(evidence)
    state = _state(evidence)
    assert _act_level(state, op) == []
    assert _text(state, "§1") == "Elevar i skular etter friskolelova."  # atomic: nothing replaced
    assert any(p.startswith(op) for p in _problems(state, "§1"))
    assert any(p.startswith(op) for p in _problems(state, "§2"))
    assert _problems(state, "§3") == ()
    assert op not in state.applied


def test_a_note_the_model_drops_is_pinned_to_its_provision() -> None:
    note = '<article class="changesToParent">Endra ved lov om friskolar.</article>'
    evidence = _evidence(_baseline(PLAIN[0], _art("§2", "Anna.", inner=note), PLAIN[2]))
    state = _state(evidence)
    assert any(p.startswith(_op_id(evidence)) for p in _problems(state, "§2"))


# --- refused at act level ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("baseline", "why"),
    [
        (lambda: _baseline(*PLAIN, title="Lov om friskolar og barnevern"), "title"),
        (lambda: _baseline(_art("§1", "Anna.", inner=NESTED), _art("§2", "Meir.")), "rule 8"),
        (
            lambda: _baseline(*PLAIN, front='<article class="defaultP">Om friskolelova.</article>'),
            "outside",
        ),
        (lambda: _baseline(*PLAIN).model_copy(update={"raw": b""}), "raw XML"),
        (
            lambda: _baseline(
                *PLAIN, tail='<section class="section"><h2>Kapittel 2 Friskolar</h2></section>'
            ),
            "heading",
        ),
        (
            lambda: _baseline(
                *PLAIN,
                _art("§9", "Lova gjeld til 1. januar 2030.", "Lova blir oppheva 1. januar 2030."),
            ),
            "rule 7",
        ),
    ],
)
def test_an_act_level_ground_keeps_the_blanket(baseline, why: str) -> None:  # type: ignore[no-untyped-def]
    evidence = _evidence(baseline())
    op = _op_id(evidence)
    state = _state(evidence)
    problems = _act_level(state, op)
    assert problems and why in problems[0]
    assert _text(state, "§1") in ("Elevar i skular etter friskolelova.", "Anna.")
    assert op not in state.applied


def test_an_earlier_operation_of_unresolved_timing_may_precede_it() -> None:
    unresolved = _amender(2, "Etter avtale", "2022-05-01 12:00", _p(OWN), _p("§ 3 oppheves."))
    evidence = _evidence(_baseline(*PLAIN), unresolved)
    problems = _act_level(_state(evidence), _op_id(evidence))
    assert problems and "may precede" in problems[0]


def test_an_earlier_refused_operation_is_an_act_level_ground() -> None:
    refused = _amender(2, "2022-05-01", "2022-04-20 12:00", _p(OWN), _p("§ 77 oppheves."))
    evidence = _evidence(_baseline(*PLAIN), refused)
    problems = _act_level(_state(evidence), _op_id(evidence))
    assert problems and "not applied" in problems[0]


def test_an_operation_of_no_act_ordered_with_it_is_an_act_level_ground() -> None:
    loose = _amender(2, "2022-06-15", "2022-06-10 11:50", _p("§ 3 oppheves."))
    evidence = _evidence(_baseline(*PLAIN), loose)
    assert _act_level(_state(evidence), _op_id(evidence))


def test_unknown_timing_of_the_substitution_never_applies_it() -> None:
    evidence = _evidence(_baseline(*PLAIN)).model_copy(update={"decisions": ()})
    op = _op_id(evidence)
    state = _state(evidence)
    assert op not in state.applied and _text(state, "§1") == "Elevar i skular etter friskolelova."
    assert _act_level(state, op) or op in state.pending


def test_a_pair_list_with_no_accepted_scan_is_never_applied() -> None:
    intro = "I følgende lover skal «friskolelova» erstattes med «privatskolelova»:"
    evidence = Evidence(
        act=BV, archives=(), baseline=_baseline(*PLAIN),
        amenders=(_member(intro=intro),), decisions=(DECISION,),
    )  # fmt: skip
    op = _op_id(evidence)
    state = _state(evidence)
    assert _act_level(state, op) and op not in state.applied


# --- rule 3a: order, simultaneous, retroactive, known in advance -------------------------------


def test_a_simultaneous_operation_with_a_form_refuses_it_on_that_provision() -> None:
    same = _replacing(2, "2022-06-15", "2022-06-10 11:50", "Elevar etter friskolelova.")
    evidence = _evidence(_baseline(*PLAIN), same)
    op = _op_id(evidence)
    state = _state(evidence)
    assert _act_level(state, op) == [] and op not in state.applied
    assert any(p.startswith(op) for p in _problems(state, "§2"))


def test_a_simultaneous_operation_without_a_form_does_not_stop_it() -> None:
    same = _replacing(2, "2022-06-15", "2022-06-10 11:50", "Anna tekst.")
    evidence = _evidence(_baseline(*PLAIN), same)
    assert _op_id(evidence) in _state(evidence).applied


def test_an_earlier_operation_with_a_proven_order_is_part_of_the_state_before_it() -> None:
    earlier = _replacing(2, "2022-06-01", "2022-05-20 12:00", "Elevar etter friskolelova.")
    evidence = _evidence(_baseline(*PLAIN), earlier)
    state = _state(evidence)
    assert _text(state, "§2") == "Elevar etter privatskolelova."


def test_a_retroactive_earlier_operation_with_a_form_refuses_it_on_that_provision() -> None:
    retro = _replacing(2, "2022-06-01", "2022-06-20 12:00", "Elevar etter friskolelova.")
    evidence = _evidence(_baseline(*PLAIN), retro)
    op = _op_id(evidence)
    state = _state(evidence)
    assert _act_level(state, op) == [] and op not in state.applied
    assert any(p.startswith(op) for p in _problems(state, "§2"))


def test_a_later_operation_known_in_advance_with_a_form_refuses_it_on_that_provision() -> None:
    ahead = _replacing(2, "2022-07-01", "2022-06-01 12:00", "Elevar etter friskolelova.")
    evidence = _evidence(_baseline(*PLAIN), ahead)
    op = _op_id(evidence)
    state = _state(evidence)
    assert op not in state.applied
    assert any(p.startswith(op) for p in _problems(state, "§2"))
    assert any(p.startswith(op) for p in _problems(state, "§1"))


def test_a_later_operation_known_in_advance_after_d_is_not_yet_a_ground() -> None:
    ahead = _replacing(2, "2024-07-01", "2022-06-01 12:00", "Elevar etter friskolelova.")
    evidence = _evidence(_baseline(*PLAIN), ahead)
    assert _op_id(evidence) in _state(evidence).applied


# --- rule 3.5: a located unit not in force at D (ADR-0024 R3) -----------------------------------


def _staged(sentence: str) -> Document:
    return _decision(
        "forskrift/2021-06-25-1111",
        "Delt ikraftsetting av lov 18. juni 2021 nr. 97 om barnevern (barnevernsloven)",
        "2021-07-01, 2024-07-01",
        f"Loven trer i kraft 1. juli 2021, med unntak av § 2. {sentence}",
        "2021-06-25 12:00",
    )


def _later_unit(sentence: str, *amenders: Document, text: str = "Etter friskolelova.") -> Evidence:
    head = _header(BV, "Kongen bestemmer", "2021-06-18 12:50", TITLE, ("lov/2003-07-04-84",))
    articles = (PLAIN[0], _art("§2", text), PLAIN[2])
    section = f'<section class="section"><h2>Kapittel 1</h2>{"".join(articles)}</section>'
    baseline = _doc(BASE_MEMBER, head, f"<h1>{TITLE}</h1>{FRONT}{section}")
    return Evidence(
        act=BV, archives=(), baseline=baseline, amenders=(_member(), *amenders),
        decisions=(DECISION, _staged(sentence)),
    )  # fmt: skip


@pytest.mark.parametrize("sentence", ["Loven § 2 trer i kraft 1. juli 2024.", ""])
def test_an_occurrence_in_a_unit_not_in_force_withholds_it(sentence: str) -> None:
    evidence = _later_unit(sentence)
    op = _op_id(evidence)
    state = _state(evidence)
    assert op in state.withheld and op not in state.applied and _act_level(state, op) == []
    assert _text(state, "§1") == "Elevar i skular etter friskolelova."
    assert any(p.startswith(op) and "withheld" in p for p in _problems(state, "§1"))
    assert not any(p.startswith(op) for p in _problems(state, "§3"))


def test_a_refusal_ground_takes_precedence_over_withheld() -> None:
    evidence = _later_unit("Loven § 2 trer i kraft 1. juli 2024.", text="Etter Friskolelova.")
    op = _op_id(evidence)
    state = _state(evidence)
    assert op not in state.withheld and op not in state.applied
    assert any(p.startswith(op) and "unlisted" in p for p in _problems(state, "§1"))


def test_an_earlier_operation_withheld_by_its_unit_withholds_it() -> None:
    earlier = _replacing(2, "2022-06-01", "2022-05-20 12:00", "Elevar etter friskolelova.")
    evidence = _later_unit("Loven § 2 trer i kraft 1. juli 2024.", earlier, text="Anna.")
    op = _op_id(evidence)
    state = _state(evidence)
    assert op in state.withheld and op not in state.applied
