"""#1331: term-substitution lists outside a proven amendment block are never silent.

lov/2002-06-21-28 (member ``lti/2002/nl-20020621-028.xml``, sha256 ``0c057a6d…``) names the act
it amends, lov/1947-06-27-9, in an intro before part I, so part I reads with no proven block;
its other instructions are operations of no act. Its substitutions gave nothing at all:
- node 9 states its list inline, after the colon: "I følgende bestemmelser skal ordet
  «Arbeidsdirektoratet» endres til «Aetat Arbeidsdirektoratet»: overskriften til kapittel I,
  § 1 (tre steder), …", read as prose outside any block;
- nodes 10-19 are five lists, two of them headed "I følgende bestemmelse …" (singular), a form
  the intro grammar did not read, so their items would have fallen to the list before them.
forskrift/2005-12-05-1826 part II (``lti/2005/sf-20051205-1826.xml``, ``2312675e…``) lists
"Tidligere § 3, § 4 tredje ledd og § 5 fjerde og femte ledd." under an intro naming two old
terms and one new one, which ``_pairs`` cannot read, so no pair, so no operation.

Now every such instruction is one ``unsupported`` operation: never applied, no text replaced,
an act-level problem wherever it may be in effect (ADR-0020 D7). Outside a proven block it is
of no act: the header's ``changesToDocuments`` alone proves no item's act, and the intro of
another part is not this part's. An inline list is one operation for its one sentence. The
renumbering passes never see these operations. Sentences are quoted from the members; the
markup around them is synthetic and keeps the members' structure, node indices and ids.
"""

from datetime import date

import pytest

from lovspor.legaltime import run
from lovspor.legaltime.commencement import Timing
from lovspor.legaltime.document import Document, parse_document
from lovspor.legaltime.instructions import Operation, interpret
from lovspor.legaltime.replay import ReplayState
from tests.unit.test_legaltime_1243_unresolved_insert_section import _event, _state
from tests.unit.test_legaltime_phase4_blanket import _proven

LAW = "lov/2002-06-21-28"
ACT = "lov/1947-06-27-9"
OTHER = "lov/2005-06-17-62"
INTRO = "I lov 27. juni 1947 nr. 9 om tiltak til å fremme sysselsetting gjøres følgende endringer:"
INLINE = (
    "I følgende bestemmelser skal ordet «Arbeidsdirektoratet» endres til «Aetat "
    "Arbeidsdirektoratet»: overskriften til kapittel I, § 1 (tre steder), § 2 femte ledd, § 14 "
    "første og tredje ledd, § 31 tredje ledd, § 32 første ledd, § 35 femte ledd, § 37 første og "
    "andre ledd og § 40 første ledd bokstav d) og annet ledd."
)
INLINE_SCOPE = INLINE[INLINE.index("overskriften") :]
LISTS = (  # (node index of the intro, intro, item, old term, new term)
    (10, "I følgende bestemmelser skal ordet «arbeidsmarkedsetaten» endres til «Aetat»:",
     "§ 2 første og andre ledd, § 11 (to steder), § 29, § 31 første og andre ledd, § 32 tredje "
     "ledd og § 35 første ledd (to steder).", "arbeidsmarkedsetaten", "Aetat"),
    (12, "I følgende bestemmelse skal ordet «arbeidsmarkedsetatens organer» endres til «Aetat»:",
     "§ 38 annet ledd.", "arbeidsmarkedsetatens organer", "Aetat"),
    (14, "I følgende bestemmelser skal ordet «arbeidsformidlingen» endres til «Aetat»:",
     "§ 10, § 12, første og femte ledd og § 14 første ledd (to steder).", "arbeidsformidlingen",
     "Aetat"),
    (16, "I følgende bestemmelse skal ordet «formidlingen» endres til «Aetat»:",
     "§ 12 tredje ledd.", "formidlingen", "Aetat"),
    (18, "I følgende bestemmelser skal ordet «arbeidskontoret» endres til «Aetat»:",
     "§ 30 første ledd og § 31 andre ledd.", "arbeidskontoret", "Aetat"),
)  # fmt: skip
CLAUSE = (
    "Loven gjelder fra den tid Kongen bestemmer. Kongen kan sette i kraft de enkelte "
    "bestemmelsene til forskjellig tid."
)
SF = "forskrift/2005-12-05-1826"
SF_INTRO = (
    "I følgende bestemmelser skal «kriminalomsorgen i frihet» og «friomsorgen» endres til "
    "«kriminalomsorgen»:"
)
SF_ITEM = "Tidligere § 3, § 4 tredje ledd og § 5 fjerde og femte ledd."


def _p(text: str) -> str:
    return f'<article class="defaultP">{text}</article>'


def _l(text: str) -> str:
    return f'<article class="legalP">{text}</article>'


EARLIER = (  # part I before the substitutions, as the member states it
    _p("§ 3 oppheves.") + _p("§ 6 skal lyde:")
    + _l("Staten skal organisere offentlig arbeidsformidling og yrkesrettleiing som omfatter "
         "hele riket.")
    + _l("Aetat skal være representert på de steder som Aetat Arbeidsdirektoratet bestemmer.")
    + _l("I Aetat skal det være tjenester for yrkesrettleiing og for attføring av yrkeshemmede "
         "arbeidssøkere.")
    + _p("§ 13 skal lyde:")
    + _l("Arbeidsgivere og arbeidstakere som ikke fyller rimelige krav i samband med "
         "formidlingen, kan bli nektet hjelp av Aetat for en kortere eller lengre tid.")
    + _l("For hvert slikt tilfelle skal det straks skje melding til Aetat Arbeidsdirektoratet "
         "om det vedtak som er truffet.")
    + _p("§ 14 annet ledd oppheves.")
)  # fmt: skip
SUBSTITUTIONS = _p(INLINE) + "".join(_p(intro) + _l(item) for _, intro, item, _, _ in LISTS)


def _section(label: str, body: str) -> str:
    return f'<section class="section" data-name="kap{label}"><h2>{label}</h2>{body}</section>'


def _document(refid: str, member: str, body: str, changes: tuple[str, ...]) -> Document:
    listed = "".join(f"<li>{c}</li>" for c in changes)
    xml = (
        f'<html><body><header><dl><dd class="refid">{refid}</dd>'
        '<dd class="dateInForce">Kongen bestemmer</dd>'
        '<dd class="dateOfPublication">2002-06-21 12:00</dd>'
        '<dd class="title">Lov om endringer</dd>'
        f'<dd class="changesToDocuments"><ul>{listed}</ul></dd></dl></header><main>{body}'
        "</main></body></html>"
    )
    return parse_document(xml.encode(), member)


def _law(part_i: str = EARLIER + SUBSTITUTIONS, changes: tuple[str, ...] = (ACT,)) -> Document:
    body = _l(INTRO) + _section("I", part_i) + _section("II", _l(CLAUSE))
    return _document(LAW, "lti/2002/nl-20020621-028.xml", body, changes)


def _forskrift(part_ii: str = _p(SF_INTRO) + _l(SF_ITEM)) -> Document:
    part_i = _l("I forskrift 28. juni 1996 nr. 618 om promilleprogram. gjøres følgene endringer:")
    part_i += _p("§ 1 skal lyde:") + _l("Reglene i denne forskriften kan anvendes.")
    body = _section("I", part_i) + _section("II", part_ii)
    body += _section("III", _l("Endringene trer i kraft 1. mars 2006."))
    return _document(SF, "lti/2005/sf-20051205-1826.xml", body, ("forskrift/1996-06-28-618",))


def _ops(document: Document) -> list[Operation]:
    return list(interpret(document).operations)


def _new(document: Document) -> list[Operation]:
    """The substitutions read: refused operations naming what the member asked to replace."""
    return [op for op in _ops(document) if op.kind == "unsupported" and op.locations]


# 1. The members: every instruction is one refused operation of no act ----------------------


def test_the_member_keeps_its_node_indices() -> None:
    nodes = _law().parts[1].nodes
    assert nodes[9].text == INLINE
    assert [(nodes[i].text, nodes[i + 1].text) for i, intro, item, _, _ in LISTS] == [
        (intro, item) for _, intro, item, _, _ in LISTS
    ]
    assert _law().parts[0].nodes[0].text == INTRO  # the act is named before part I


def _listed(
    index: int, intro: str, item: str, old: str, new: str
) -> tuple[str, str, str, str, str]:
    """A list the intro grammar reads is refused per item (the #1213 F-a path); an intro it
    does not read (the singular) is refused once, as its sentence, its item the scope."""
    if "bestemmelser" in intro:
        return (f"{LAW}#1:I:{index + 1}.0", item, old, new, item)
    return (f"{LAW}#1:I:{index}.0", intro, old, new, item)


def test_every_substitution_of_the_act_is_one_refused_operation_of_no_act() -> None:
    expected = [(f"{LAW}#1:I:9.0", INLINE, "Arbeidsdirektoratet", "Aetat Arbeidsdirektoratet",
                 INLINE_SCOPE)]  # fmt: skip
    expected += [_listed(i, intro, item, old, new) for i, intro, item, old, new in LISTS]
    ops = _new(_law())
    assert [(o.id, o.instruction, o.term_old, o.term_new, o.locations) for o in ops] == expected
    for op in ops:
        assert (op.kind, op.act, op.part, op.refusal) == ("unsupported", None, "I", None)
        assert op.address.model_dump(exclude_defaults=True) == {}


def test_the_operations_before_the_substitutions_are_unchanged() -> None:
    before = [op for op in _ops(_law()) if not (op.kind == "unsupported" and op.locations)]
    assert before == _ops(_law(EARLIER))
    assert [(op.kind, op.act) for op in before] == [
        ("repeal_section", None), ("replace_section", None), ("replace_section", None),
        ("repeal_ledd", None),
    ]  # fmt: skip


def test_the_clause_stays_a_clause_and_no_intro_becomes_one() -> None:
    assert interpret(_law()).clauses == (CLAUSE,)


def test_an_intro_the_pairs_cannot_read_still_refuses_its_item() -> None:
    ops = _new(_forskrift())
    assert [(o.id, o.kind, o.act, o.term_old, o.term_new, o.instruction) for o in ops] == [
        (f"{SF}#1:II:1.0", "unsupported", None, None, None, SF_ITEM),
    ]


@pytest.mark.parametrize(
    "intro",
    [
        "I følgende bestemmelse skal «a» og «b» endres til henholdsvis «c» og «d»: § 1.",
        "I følgende bestemmelse skal «a» og «b» endres til «c»: § 1.",
    ],
)
def test_a_sentence_naming_no_single_pair_is_one_operation_naming_no_terms(intro: str) -> None:
    """Two pairs, or pairs the grammar cannot match, are never split or half named."""
    ops = _new(_law(_p(intro)))
    assert [(o.id, o.term_old, o.term_new, o.locations) for o in ops] == [
        (f"{LAW}#1:I:0.0", None, None, "§ 1."),
    ]


def test_ids_are_unique_and_each_substitution_is_read_once() -> None:
    ids = [op.id for op in _ops(_law())]
    assert len(ids) == len(set(ids)) == 4 + 1 + len(LISTS)


# 2. Attribution: no act without proof, never across parts, never the amending act ----------


def test_the_header_alone_proves_no_act() -> None:
    assert {op.act for op in _new(_law(changes=(ACT,)))} == {None}


def test_an_intro_in_another_part_is_not_inherited() -> None:
    """Part I reads with no block whatever the intro before it says, as its siblings do."""
    assert {op.act for op in _ops(_law())} == {None}


def test_the_amending_act_is_never_the_target() -> None:
    assert LAW not in {op.act for op in _ops(_law())}


def test_a_singular_intro_in_a_proven_block_is_read_as_on_main() -> None:
    """Inside a block the sentence is already an operation of the block's act, its item the
    payload: nothing is added and nothing is taken away."""
    part = _l(INTRO) + _p(LISTS[1][1]) + _l(LISTS[1][2])
    ops = _ops(_law(part))
    assert [(o.id, o.kind, o.act, o.term_old, o.locations) for o in ops] == [
        (f"{LAW}#1:I:1.0", "unsupported", ACT, None, ""),
    ]


def test_a_plural_list_in_a_proven_block_keeps_the_f_a_reading() -> None:
    part = _l(INTRO) + _p(LISTS[0][1]) + _l(LISTS[0][2])
    assert [(o.id, o.act) for o in _new(_law(part))] == [(f"{LAW}#1:I:2.0", None)]


def test_an_inline_list_in_a_proven_block_is_read_as_on_main() -> None:
    ops = _ops(_law(_l(INTRO) + _p(INLINE)))
    assert [(o.id, o.kind, o.act, o.term_old) for o in ops] == [
        (f"{LAW}#1:I:1.0", "unsupported", ACT, None),
    ]


# 3. Lists end where they end; nothing else is read as an item ------------------------------


def test_each_list_keeps_its_own_terms() -> None:
    terms = [(o.term_old, o.term_new) for o in _new(_law())[1:]]
    assert terms == [(old, new) for _, _, _, old, new in LISTS]


def test_an_intro_outside_the_grammar_ends_the_list_before_it() -> None:
    unread = "I følgende bestemmelser skal uttrykkene «a» og «b» endres til «c»:"  # plural word
    part = _p(LISTS[0][1]) + _l(LISTS[0][2]) + _p(unread) + _l("§ 9 første ledd.")
    assert [o.instruction for o in _new(_law(part))] == [LISTS[0][2]]


def test_an_ordinary_payload_is_not_a_list() -> None:
    part = _p("§ 6 skal lyde:") + _l("Etter § 2 første ledd gjelder dette.")
    assert _new(_law(part)) == []


def test_a_list_of_acts_outside_a_block_is_read_as_on_main() -> None:
    items = _l("lov 17. juni 2005 nr. 62 om arbeidsmiljø") + _l("§ 2 første ledd.")
    ops = _ops(_law(_p(LISTS[0][1]) + items, changes=(ACT, OTHER)))
    assert [(o.kind, o.act, o.instruction) for o in ops] == [
        ("substitute_term", OTHER, "§ 2 første ledd."),
    ]


@pytest.mark.parametrize(
    "scope",
    [  # quoted from lti/2003/nl-20030905-091.xml II:2 and lti/2009/sf-20090515-0516.xml I:0
        "lov 23. mai 1980 nr. 11 om stiftelser m.m. § 27 nr. 2 lov 21. juni 1985 nr. 80 om prokura",
        "forskrift 13. oktober 1989 nr. 1044 om forbud mot nye tobakks- og nikotinprodukter § 5.",
    ],
)
def test_an_inline_or_payload_list_of_acts_is_read_as_on_main(scope: str) -> None:
    """A scope citing an act is a list of acts (#1213 F-b): nothing is added here."""
    intro = "I følgende bestemmelser skal «firmaloven» endres til «foretaksnavneloven»:"
    assert _ops(_law(_p(f"{intro} {scope}"))) == []  # as on main
    singular = intro.replace("bestemmelser", "bestemmelse")
    ops = _ops(_law(_p(singular) + _l(scope)))
    assert [(o.id, o.kind, o.act, o.locations) for o in ops] == [
        (f"{LAW}#1:I:0.0", "unsupported", None, ""),
    ]  # as on main: the citation leaves the block unbound, its sentence one operation


def test_an_item_naming_no_section_gives_nothing() -> None:
    assert _new(_law(_p(LISTS[0][1]) + _l("overskriften til kapittel II."))) == []


def test_an_inline_intro_with_nothing_after_the_colon_is_a_list_intro() -> None:
    assert _new(_law(_p(LISTS[0][1]))) == []


# 3b. Review of 873751a4: whole instructions, no stolen terms, no act lists, sections only ---


def test_an_unreadable_pair_in_a_proven_block_is_read_as_on_main() -> None:
    intro = "I følgende bestemmelser skal «a» og «b» endres til «c»:"
    assert _new(_law(_l(INTRO) + _p(intro) + _l("§ 3 første ledd."))) == []


def test_an_inline_list_of_several_sentences_is_one_instruction() -> None:
    text = "I følgende bestemmelse skal «a» endres til «b»: § 1. § 2 tredje ledd."
    ops = _new(_law(_p(text)))
    assert [(o.id, o.instruction, o.locations) for o in ops] == [
        (f"{LAW}#1:I:0.0", text, "§ 1. § 2 tredje ledd."),
    ]


def test_a_payload_of_several_nodes_is_one_instruction_and_stops_at_the_next() -> None:
    intro = "I følgende bestemmelse skal «a» endres til «b»:"
    part = _p(intro) + _l("§ 1 første ledd.") + _l("§ 2 annet ledd.")
    part += _p("§ 3 oppheves.")
    ops = _ops(_law(part))
    assert [(o.kind, o.act, o.instruction, o.locations) for o in ops] == [
        ("unsupported", None, intro, "§ 1 første ledd. § 2 annet ledd."),
        ("repeal_section", None, "§ 3 oppheves.", ""),
    ]


def test_an_intro_set_as_a_ledd_after_a_list_takes_none_of_its_terms() -> None:
    intro = "I følgende bestemmelse skal «x» endres til «y»: § 5."
    part = _p(LISTS[0][1]) + _l(LISTS[0][2]) + _l(intro) + _l("§ 6.")
    ops = _new(_law(part))
    assert [(o.instruction, o.term_old) for o in ops] == [(LISTS[0][2], LISTS[0][3])]


@pytest.mark.parametrize(
    "scope",
    [
        "arbeidsmiljøloven § 2.", "loven § 3.", "forskrift om arbeidsmarkedstiltak § 2.",
        "lov 2000-01-01-1 § 2.", "lov 1.januar 2000 § 2.", "Forskrift av 1. mai 2000 § 2.",
        "folketrygdlova § 4.",
    ],
)  # fmt: skip
def test_any_scope_naming_an_act_is_left_to_f_b(scope: str) -> None:
    intro = "I følgende bestemmelse skal «a» endres til «b»:"
    assert _new(_law(_p(f"{intro} {scope}"))) == []
    assert _new(_law(_p(intro) + _l(scope))) == []


def test_a_scope_naming_no_section_is_left_to_1335() -> None:
    intro = "I følgende bestemmelse skal «a» endres til «b»:"
    assert _new(_law(_p(f"{intro} overskriften til kapittel II."))) == []
    assert _ops(_law(_p(intro))) == []


def test_a_later_instruction_in_the_same_paragraph_is_kept() -> None:
    """Review of 3a4a3b19 (H1): read whole, the paragraph swallowed `§ 3 oppheves.`."""
    text = "I følgende bestemmelse skal ordet «a» endres til «b»: § 1. § 3 oppheves."
    ops = _ops(_law(_p(text)))
    assert [(o.id, o.kind, o.act, o.locations) for o in ops] == [
        (f"{LAW}#1:I:0.0", "unsupported", None, "§ 1."),
        (f"{LAW}#1:I:0.1", "repeal_section", None, ""),
    ]


def test_multi_sentence_scope_before_a_later_instruction_is_preserved() -> None:
    """Proposed by the Codex round on 99c2d58d (run 49438036509), which this head failed."""
    text = (
        "I følgende bestemmelse skal ordet «a» endres til «b»: § 1. § 2 tredje ledd. § 3 oppheves."
    )
    ops = _ops(_law(_p(text)))
    assert [(o.kind, o.locations) for o in ops] == [
        ("unsupported", "§ 1. § 2 tredje ledd."),
        ("repeal_section", ""),
    ]


def test_a_substitution_after_another_sentence_is_read_too() -> None:
    text = "§ 3 oppheves. I følgende bestemmelse skal ordet «a» endres til «b»: § 1."
    ops = _ops(_law(_p(text)))
    assert [(o.id, o.kind, o.term_old, o.locations) for o in ops] == [
        (f"{LAW}#1:I:0.0", "repeal_section", None, ""),
        (f"{LAW}#1:I:0.1", "unsupported", "a", "§ 1."),
    ]


# 3c. #1348: a head citing an act is not re-read cut; two intros are two instructions ------


def test_a_head_citing_an_act_is_not_read_again_cut_short() -> None:
    """#1348 M1: the head names an act (F-b): no operation with a scope cut to `§ 1 første
    ledd.`; the paragraph reads as on main, a later instruction of its own kept."""
    text = (
        "I følgende bestemmelse skal «a» endres til «b»: § 1 første ledd. "
        "Lov 1. mai 2000 nr. 2 § 3."
    )
    assert _new(_law(_p(text))) == []
    kept = _ops(_law(_p(f"{text} § 9 oppheves.")))
    assert [(o.id, o.kind) for o in kept] == [(f"{LAW}#1:I:0.2", "repeal_section")]


def test_two_intros_in_one_paragraph_are_two_instructions() -> None:
    """#1348 M2: each intro ends the one before; a third instruction after them is kept."""
    text = (
        "I følgende bestemmelse skal «a» endres til «b»: § 1. "
        "I følgende bestemmelse skal «c» endres til «d»: § 2. § 9 oppheves."
    )
    ops = _ops(_law(_p(text)))
    assert [(o.id, o.kind, o.term_old, o.term_new, o.locations) for o in ops] == [
        (f"{LAW}#1:I:0.0", "unsupported", "a", "b", "§ 1."),
        (f"{LAW}#1:I:0.1", "unsupported", "c", "d", "§ 2."),
        (f"{LAW}#1:I:0.2", "repeal_section", None, None, ""),
    ]
    assert len({o.id for o in ops}) == len(ops)


def test_a_commencement_clause_after_an_inline_list_stays_a_clause() -> None:
    """Found by the hand mutants of the #1348 fix: the head must end at a clause, too."""
    clause = "Loven trer i kraft straks."
    intro = "I følgende bestemmelse skal «a» endres til «b»:"
    reading = interpret(_law(_p(f"{intro} § 1. {clause}")))
    assert [o.locations for o in reading.operations] == ["§ 1."]
    assert clause in reading.clauses


def test_a_second_intro_after_a_multi_sentence_scope_starts_its_own() -> None:
    text = (
        "I følgende bestemmelse skal «a» endres til «b»: § 1. § 2 tredje ledd. "
        "I følgende bestemmelse skal «c» endres til «d»: § 4."
    )
    ops = _new(_law(_p(text)))
    assert [(o.term_old, o.locations) for o in ops] == [
        ("a", "§ 1. § 2 tredje ledd."),
        ("c", "§ 4."),
    ]


# 4. A refused substitution is nobody's neighbour ------------------------------------------

REPLACED = _p("§ 19 andre punktum skal lyde:") + _l("Ny tekst.")
RENUMBERED = _l("§ 19 nåværende andre punktum blir nytt tredje punktum.")


@pytest.mark.parametrize("between", [_p(INLINE), _p(LISTS[0][1]) + _l(LISTS[0][2])])
def test_a_substitution_between_a_punktum_and_its_renumbering_changes_nothing(
    between: str,
) -> None:
    def proof(middle: str) -> list[tuple[str, str | None, tuple[int, int] | None]]:
        ops = _ops(_law(REPLACED + middle + RENUMBERED))
        return [(o.kind, o.refusal, o.renumbered) for o in ops if not o.locations]

    assert proof("")[0][0] == "insert_punktum"
    assert proof(between) == proof("")


# 5. The replay: refused, never applied, never lifting another problem ----------------------

BLANKET = "lov/2019-06-14-99"  # the blanket fixtures' act; an act-less op reaches it as one


def _text(state: ReplayState) -> dict[str, tuple[str, ...]]:
    return {p.key: tuple(ledd.text for ledd in p.ledd) for p in state.provisions}


@pytest.mark.parametrize("index", [0, 1, 6])
def test_an_unattributed_substitution_in_force_blanks_the_act_and_replaces_nothing(
    index: int,
) -> None:
    op = (*_new(_law()), *_new(_forskrift()))[index]
    state = _state(_event(op, Timing(status="dated", effective=date(2022, 1, 1))))
    assert state.act_level_problems == (
        f"{op.id}: unattributed operation, act unknown (lti/2022/nl-20220101-001.xml)",
    )
    assert state.applied == () and _text(state) == _text(_state())
    assert _proven(_state()) and _proven(state) == set()


def test_an_unresolved_one_counts_at_every_d_and_a_pending_one_waits() -> None:
    op = _new(_law())[0]
    unresolved = Timing(status="unresolved", reason="r", known_from=date(2025, 1, 1))
    state = _state(_event(op, unresolved), at=date(2023, 1, 1))  # before known_from: D9
    assert state.act_level_problems == (
        f"{op.id}: unattributed operation, act unknown (lti/2022/nl-20220101-001.xml); "
        "commencement r",
    )
    assert _state(_event(op, Timing(status="pending", reason="p"))).act_level_problems == ()


def test_an_attributed_copy_would_be_refused_too() -> None:
    op = _new(_law())[1].model_copy(update={"act": BLANKET})
    state = _state(_event(op, Timing(status="dated", effective=date(2022, 1, 1))))
    assert state.act_level_problems == (f"{op.id}: unsupported instruction: {op.instruction[:80]}",)
    assert _text(state) == _text(_state())


def test_the_replay_version_names_this_change() -> None:
    assert run.REPLAY_VERSION == "legaltime-replay-42"
