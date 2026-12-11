"""#1197 E1: a punktum rewrite whose new sentence the member prints as ``defaultP``.

lov/2024-06-25-53 part XI amends barnevernsloven (lov/2021-06-18-97). Two of its instructions,
"§ 12-11 sjette ledd fjerde punktum skal lyde:" and "§ 17-3 andre ledd andre punktum skal
lyde:", carry their new sentence as ``article.defaultP`` inside the same ``article.change``,
where lov/2026-06-12-22 part IX prints the identical sentences as ``legalP``. Read as a
paragraph, the sentence ended the payload: each instruction supplied nothing and each sentence
became an ``unsupported`` operation with no address, an act-level problem of unknown target
(ADR-0020 D7). The sentence is now the payload, but only when the instruction is one plain
``… punktum skal lyde:``, the sentence is the one paragraph of the same change article, it is
read whole, and ``data-change-part`` confirms the act, section, ledd and punktum. Every other
shape is refused as before, with a named reason, and no operation disappears.

Pinned excerpts, tags stripped, whitespace collapsed, no XML committed:
- lti/2024/nl-20240625-053.xml, sha256
  1e9ed4aa11f45b69e230ca79e8c8da4d02385cfeba4bce2994d69e658152623b, from
  lovtidend-avd1-2001-2025.tar.bz2 (sha256 1cacb4bf…a6d1): INTRO, INSTRUCTION_1211, NEW_1211,
  INSTRUCTION_173, NEW_173 and the two change addresses, all in part XI.
- lti/2026/nl-20260612-022.xml, sha256
  96e07df4b0ce3ba0c3e4abd313d521299254be722da0fde53122145bc6c4520a, from
  lovtidend-avd1-2026.tar.bz2 (sha256 1480f07f…b883): the same intro, instructions, sentences
  and addresses in part IX, the sentences as legalP.
The amended act's other sentences are synthetic.
"""

from datetime import date

import pytest

from lovspor.legaltime import default_payload, replay, run
from lovspor.legaltime.commencement import Timing
from lovspor.legaltime.document import Document, Node, parse_document
from lovspor.legaltime.instructions import Address, Operation, _clause_like, classify, interpret
from lovspor.legaltime.replay import Event, ReplayState
from lovspor.legaltime.verify import verify

ACT = "lov/2021-06-18-97"
LAW = "lov/2024-06-25-53"
INTRO = "I lov 18. juni 2021 nr. 97 om barnevern gjøres følgende endringer:"
INSTRUCTION_1211 = "§ 12-11 sjette ledd fjerde punktum skal lyde:"
NEW_1211 = (
    "Plikten til å legge fram politiattest i samsvar med første punktum gjelder også den eller "
    "de som skal ta imot enslige mindreårige i et familiebasert botilbud som nevnt i § 11-1 "
    "femte ledd."
)
WHERE_1211 = f"{ACT}/§12-11/ledd/6/setning/4"
INSTRUCTION_173 = "§ 17-3 andre ledd andre punktum skal lyde:"
NEW_173 = "Tilsynsansvaret gjelder også familiebaserte botilbud etter § 11-1 femte ledd."
WHERE_173 = f"{ACT}/§17-3/ledd/2/setning/2"
OLD_1211 = ["Første.", "Andre.", "Tredje.", "Gammel fjerde.", "Femte."]
OLD_173 = ["Tilsynet gjelder institusjoner.", "Gammel andre."]
ENACTED = Timing(status="dated", effective=date(2023, 1, 1))
DATED = Timing(status="dated", effective=date(2024, 7, 1))
UNRESOLVED = Timing(status="unresolved", reason="sunset clause outside the grammar")
AT = date(2025, 1, 1)


def _p(text: str) -> str:
    return f'<article class="defaultP">{text}</article>'


def _t(text: str) -> str:
    return f'<article class="legalP">{text}</article>'


def _change(where: str, *children: str) -> str:
    return f'<article class="change" data-change-part="{where}">{"".join(children)}</article>'


def _amendment(*children: str, intro: str = INTRO) -> str:
    body = (_p(intro) if intro else "") + "".join(children)
    return f'<article class="document-change" data-document="{ACT}">{body}</article>'


def _law(*body: str, label: str = "XI") -> Document:
    xml = (
        f'<html><body><header><dl><dd class="refid">{LAW}</dd>'
        f'<dd class="changesToDocuments"><ul><li>{ACT}</li></ul></dd></dl></header>'
        f'<main><section class="section" data-name="kap{label}"><h2>{label}</h2>'
        f"{''.join(body)}</section></main></body></html>"
    )
    return parse_document(xml.encode(), "lti/2024/nl-20240625-053.xml")


PRINTED = (  # part XI as lov/2024-06-25-53 prints it
    _change(WHERE_1211, _p(INSTRUCTION_1211), _p(NEW_1211)),
    _change(WHERE_173, _p(INSTRUCTION_173), _p(NEW_173)),
)
LEGAL_P = (  # part IX as lov/2026-06-12-22 prints it
    _change(WHERE_1211, _p(INSTRUCTION_1211), _t(NEW_1211)),
    _change(WHERE_173, _p(INSTRUCTION_173), _t(NEW_173)),
)


def _ops(*children: str, intro: str = INTRO) -> list[Operation]:
    return list(interpret(_law(_amendment(*children, intro=intro))).operations)


def _payload(op: Operation) -> list[str]:
    return [ledd.text for ledd in op.ledd]


def _refused(ops: list[Operation], instruction: str, *texts: str) -> None:
    """The pre-#1197 reading: the instruction supplies nothing, each sentence is its own op."""
    (named,) = [op for op in ops if op.instruction == instruction]
    assert named.kind == "replace_punktum" and named.ledd == ()
    for text in texts:
        (loose,) = [op for op in ops if op.instruction == text]
        assert (loose.kind, loose.address, loose.ledd) == ("unsupported", Address(), ())


# --- the pinned shape -------------------------------------------------------------------------


def test_the_printed_defaultp_sentences_are_the_payload_of_their_instructions() -> None:
    ops = _ops(*PRINTED)
    assert [(op.kind, op.act, op.address, _payload(op)) for op in ops] == [
        ("replace_punktum", ACT, Address(section="§12-11", ledd=6, punktum=4), [NEW_1211]),
        ("replace_punktum", ACT, Address(section="§17-3", ledd=2, punktum=2), [NEW_173]),
    ]
    assert [op.change_part for op in ops] == [(WHERE_1211,), (WHERE_173,)]


def test_no_unsupported_operation_without_an_address_is_left() -> None:
    assert [op for op in _ops(*PRINTED) if op.kind == "unsupported"] == []


def test_defaultp_and_legalp_printings_read_to_the_same_operations() -> None:
    printed, legal = _ops(*PRINTED), _ops(*LEGAL_P)
    assert len(printed) == len(legal) == 2
    for a, b in zip(printed, legal, strict=True):
        assert a.model_dump(exclude={"id"}) == b.model_dump(exclude={"id"})


def test_the_legalp_printing_is_read_as_before() -> None:
    ops = _ops(*LEGAL_P)
    assert [(op.kind, _payload(op)) for op in ops] == [
        ("replace_punktum", [NEW_1211]),
        ("replace_punktum", [NEW_173]),
    ]


# --- the replay -------------------------------------------------------------------------------


def _article(key: str, *ledd: list[str]) -> str:
    head = (
        f'<h3 class="legalArticleHeader"><span class="legalArticleValue">§ {key}</span>. '
        f'<span class="legalArticleTitle">Tittel {key}</span></h3>'
    )
    body = "".join(_t(" ".join(sentences)) for sentences in ledd)
    return f'<article class="legalArticle" data-name="§{key}">{head}{body}</article>'


def _act(ledd_1211: list[str] = OLD_1211, ledd_173: list[str] = OLD_173) -> Document:
    filler = [f"Ledd {n}." for n in range(1, 6)]
    articles = _article("12-11", *([[s] for s in filler]), ledd_1211) + _article(
        "17-3", ["Første ledd."], ledd_173
    )
    xml = (
        f'<html><body><header><dl><dd class="refid">{ACT}</dd>'
        '<dd class="title">Lov om barnevern (barnevernsloven)</dd></dl></header>'
        f'<main><section class="section" data-name="kap12">{articles}</section></main>'
        "</body></html>"
    )
    return parse_document(xml.encode(), "lti/2021/nl-20210618-097.xml")


def _state(timing: Timing, *children: str) -> ReplayState:
    events = [
        Event(sequence=i, law=LAW, member="m", operation=op, timing=timing, published_at=None)
        for i, op in enumerate(_ops(*children))
    ]
    return replay.replay(_act(), ENACTED, events, AT)


def _ledd(state: ReplayState, key: str, index: int) -> str:
    provision = next(p for p in state.provisions if p.key == key)
    return provision.ledd[index - 1].text


def test_a_dated_rewrite_replaces_exactly_the_named_sentence() -> None:
    state = _state(DATED, *PRINTED)
    assert state.act_level_problems == () and state.unresolved == ()
    expected_1211 = [*OLD_1211[:3], NEW_1211, OLD_1211[4]]
    assert _ledd(state, "§12-11", 6) == " ".join(expected_1211)
    assert _ledd(state, "§17-3", 2) == " ".join([OLD_173[0], NEW_173])


def test_a_dated_rewrite_replays_like_the_legalp_printing() -> None:
    printed, legal = _state(DATED, *PRINTED), _state(DATED, *LEGAL_P)
    assert printed.provisions == legal.provisions


def test_unresolved_timing_is_a_problem_of_the_named_provisions_not_of_the_act() -> None:
    state = _state(UNRESOLVED, *PRINTED)
    assert state.act_level_problems == ()
    for key in ("§12-11", "§17-3"):
        provision = next(p for p in state.provisions if p.key == key)
        assert [p.split(": ", 1)[1] for p in provision.problems] == [
            f"commencement {UNRESOLVED.reason}"
        ]


def test_a_refused_payload_stays_an_act_level_problem_with_unresolved_timing() -> None:
    state = _state(UNRESOLVED, _change(WHERE_1211, _p(INSTRUCTION_1211), _p(NEW_1211), _p("X.")))
    assert len(state.act_level_problems) == 2  # both paragraphs: target unknown, never dropped
    assert all("target unknown" in problem for problem in state.act_level_problems)


# --- read completeness (#1207) ----------------------------------------------------------------


def test_an_inline_span_the_reader_holds_is_read() -> None:
    marked = NEW_173.replace("Tilsynsansvaret", '<span class="emphasis">Tilsynsansvaret</span>')
    (op,) = _ops(_change(WHERE_173, _p(INSTRUCTION_173), _p(marked)))
    assert _payload(op) == [NEW_173]


def test_a_payload_holding_text_the_reader_drops_is_refused() -> None:
    noted = NEW_173 + '<span class="footnoteLabel">1</span>'
    ops = _ops(_change(WHERE_173, _p(INSTRUCTION_173), _p(noted)))
    _refused(ops, INSTRUCTION_173, NEW_173)


def test_a_payload_holding_a_list_is_refused() -> None:
    listed = "Tilsynsansvaret gjelder også<ul><li>familiebaserte botilbud.</li></ul>"
    ops = _ops(_change(WHERE_173, _p(INSTRUCTION_173), _p(listed)))
    assert [op.kind for op in ops] == ["replace_punktum", "unsupported"]
    assert ops[0].ledd == ()


def test_a_refused_payload_is_never_proven_against_an_oracle_that_agrees() -> None:
    noted = NEW_173 + '<span class="footnoteLabel">1</span>'
    state = _state(DATED, _change(WHERE_173, _p(INSTRUCTION_173), _p(noted)))
    oracle = _act(ledd_173=[OLD_173[0], NEW_173])
    verdicts = {s.key: s.verdict for s in verify(state, oracle).sections}
    assert verdicts["§17-3"] == "unresolved"


# --- refusals: the shape is not the pinned one --------------------------------------------------


def test_a_paragraph_outside_the_change_article_is_refused() -> None:
    ops = _ops(_change(WHERE_173, _p(INSTRUCTION_173)), _p(NEW_173))
    _refused(ops, INSTRUCTION_173, NEW_173)


def test_a_paragraph_in_a_second_change_article_with_the_same_address_is_refused() -> None:
    ops = _ops(_change(WHERE_173, _p(INSTRUCTION_173)), _change(WHERE_173, _p(NEW_173)))
    _refused(ops, INSTRUCTION_173, NEW_173)


def test_two_paragraphs_for_one_punktum_are_refused() -> None:
    second = "Det gjelder også omsorgssentre."
    ops = _ops(_change(WHERE_173, _p(INSTRUCTION_173), _p(NEW_173), _p(second)))
    _refused(ops, INSTRUCTION_173, NEW_173, second)


def test_two_sentences_in_one_paragraph_for_one_punktum_are_refused() -> None:
    second = "Det gjelder også omsorgssentre."
    ops = _ops(_change(WHERE_173, _p(INSTRUCTION_173), _p(f"{NEW_173} {second}")))
    _refused(ops, INSTRUCTION_173, NEW_173, second)  # each sentence its own op, as before


def test_a_defaultp_followed_by_a_legalp_is_refused() -> None:
    ops = _ops(_change(WHERE_173, _p(INSTRUCTION_173), _p(NEW_173), _t("Ekstra ledd.")))
    (named,) = [op for op in ops if op.instruction == INSTRUCTION_173]
    assert named.ledd == ()
    (loose,) = [op for op in ops if op.instruction == NEW_173]
    assert loose.kind == "unsupported" and loose.address == Address()


def test_a_defaultp_that_is_the_next_instruction_is_not_a_payload() -> None:
    ops = _ops(_change(WHERE_1211, _p(INSTRUCTION_1211), _p(INSTRUCTION_173)))
    assert [(op.kind, op.address.section, op.ledd) for op in ops] == [
        ("replace_punktum", "§12-11", ()),
        ("replace_punktum", "§17-3", ()),
    ]


@pytest.mark.parametrize(
    "paragraph",
    [
        "§ 12-12 oppheves.",
        "I lov 17. juli 1992 nr. 100 om barneverntjenester gjøres følgende endringer:",
        "Følgende endringer gjøres i § 12-12:",
        "I lov 17. juli 1992 nr. 100 om barneverntjenester oppheves § 12.",  # an intro, no colon
    ],
)
def test_a_paragraph_that_instructs_or_opens_a_block_is_refused(paragraph: str) -> None:
    ops = _ops(_change(WHERE_1211, _p(INSTRUCTION_1211), _p(paragraph)))
    (named,) = [op for op in ops if op.instruction == INSTRUCTION_1211]
    assert named.ledd == ()
    assert all(NEW_1211 not in _payload(op) for op in ops)


def test_an_instruction_and_paragraph_without_a_change_article_are_refused() -> None:
    ops = _ops(_p(INSTRUCTION_173), _p(NEW_173))
    _refused(ops, INSTRUCTION_173, NEW_173)


@pytest.mark.parametrize(
    "where",
    [
        f"{ACT}/§17-4/ledd/2/setning/2",  # another section
        f"{ACT}/§17-3/ledd/1/setning/2",  # another ledd
        f"{ACT}/§17-3/ledd/2/setning/3",  # another punktum
        f"{ACT}/§17-3/ledd/2",  # the ledd, not the punktum
        f"{ACT}/§17-3",  # the section only
        f"{WHERE_173} {ACT}/§17-3/ledd/2/setning/3",  # two addresses
        "lov/2021-06-18-98/§17-3/ledd/2/setning/2",  # another act
        "",  # no address at all
    ],
)
def test_a_change_address_that_does_not_confirm_the_instruction_is_refused(where: str) -> None:
    ops = _ops(_change(where, _p(INSTRUCTION_173), _p(NEW_173)))
    assert all(op.ledd == () for op in ops)
    assert NEW_173 in [op.instruction for op in ops]


def test_a_sentence_under_no_bound_act_is_refused() -> None:
    ops = _ops(_change(WHERE_173, _p(INSTRUCTION_173), _p(NEW_173)), intro="")
    assert all(op.ledd == () for op in ops)


@pytest.mark.parametrize(
    "instruction",
    [
        "§ 17-3 andre ledd andre punktum skal lyde slik:",
        "§ 17-3 andre ledd andre punktum lyde:",
        "§ 17-3 andre ledd nytt andre punktum skal lyde:",
        "§ 17-3 andre ledd andre og tredje punktum skal lyde:",
        "§ 17-3 andre og tredje ledd andre punktum skal lyde:",
        "§ 17-3 (2) andre punktum skal lyde:",
        "§ 17-3 andre ledd siste punktum skal lyde:",
        "§ 17-3 andre punktum skal lyde:",
        "§ 17-3 andre ledd skal lyde:",
        "§ 17-3 overskriften skal lyde:",
        "§ 17-3 andre ledd andre punktum oppheves.",
    ],
)
def test_an_instruction_other_than_one_punktum_skal_lyde_is_refused(instruction: str) -> None:
    ops = _ops(_change(WHERE_173, _p(instruction), _p(NEW_173)))
    assert all(op.ledd == () for op in ops)
    assert NEW_173 in [op.instruction for op in ops]


def test_each_node_carries_the_change_article_it_sits_in() -> None:
    inner = _change(WHERE_173, _p(INSTRUCTION_173), _p(NEW_173))
    outer = _change(WHERE_1211, _p(INSTRUCTION_1211), inner, _p(NEW_1211))
    nodes = _law(_amendment(outer)).parts[0].nodes
    stamps = {n.text: n.change for n in nodes}
    assert stamps[INTRO] is None
    assert stamps[INSTRUCTION_1211] == stamps[NEW_1211] != stamps[INSTRUCTION_173]
    assert stamps[INSTRUCTION_173] == stamps[NEW_173]
    assert str(stamps[NEW_173]).startswith(f"{stamps[NEW_1211]}/")  # nested: its own article


def test_a_nested_change_article_breaks_the_run_after_an_instruction() -> None:
    inner = _change(WHERE_173, _p(INSTRUCTION_173), _p(NEW_173))
    ops = _ops(_change(WHERE_1211, _p(INSTRUCTION_1211), inner, _p(NEW_1211)))
    assert [(op.instruction, _payload(op)) for op in ops] == [
        (INSTRUCTION_1211, []),
        (INSTRUCTION_173, [NEW_173]),
        (NEW_1211, []),
    ]


def test_a_nested_change_after_a_payload_does_not_join_the_outer_run() -> None:
    inner = _change(WHERE_173, _p(INSTRUCTION_173), _p(NEW_173))
    ops = _ops(_change(WHERE_1211, _p(INSTRUCTION_1211), _p(NEW_1211), inner))
    assert [(op.instruction, op.address, _payload(op)) for op in ops] == [
        (INSTRUCTION_1211, Address(section="§12-11", ledd=6, punktum=4), [NEW_1211]),
        (INSTRUCTION_173, Address(section="§17-3", ledd=2, punktum=2), [NEW_173]),
    ]


BLANKS = [
    "",
    "   ",
    "\u00a0",  # a no-break space
    "\u2013",  # a lone dash
    "12",  # a number alone
    "3.",  # a list number
    "I",  # a roman numeral
    "a)",  # a list letter
    "III",  # a roman numeral of several letters
    "aa)",  # a doubled list letter
    "(2)",  # a numbered-ledd mark
    "12 a",  # a section number and its letter: one letter is no word
]
CLAUSE = "Endringen trer i kraft 1. juli 2024."


@pytest.mark.parametrize("blank", BLANKS)
def test_a_paragraph_without_a_word_is_no_payload(blank: str) -> None:
    ops = _ops(_change(WHERE_173, _p(INSTRUCTION_173), _p(blank)))
    (named,) = [op for op in ops if op.instruction == INSTRUCTION_173]
    assert named.ledd == ()  # a missing payload refuses; it never deletes the sentence


@pytest.mark.parametrize("blank", BLANKS)
def test_a_blank_paragraph_stays_an_act_level_problem(blank: str) -> None:
    """Refused, the paragraph is its own unsupported op again: an act-level problem blocks proof.

    The payload-less rewrite itself still edits the sentence (#1212); the problem is what keeps
    that edit from ever being proven.
    """
    state = _state(DATED, _change(WHERE_173, _p(INSTRUCTION_173), _p(blank)))
    assert len(state.act_level_problems) == 1
    assert "unsupported instruction" in state.act_level_problems[0]


@pytest.mark.parametrize("blank", BLANKS)
def test_a_blank_paragraph_is_refused_by_name(blank: str) -> None:
    assert _reason(_change(WHERE_173, _p(INSTRUCTION_173), _p(blank))) == "empty payload"


def test_a_commencement_clause_in_the_change_article_stays_a_clause() -> None:
    law = _law(_amendment(_change(WHERE_173, _p(INSTRUCTION_173), _p(CLAUSE))))
    reading = interpret(law)
    assert CLAUSE in reading.clauses
    (named,) = [op for op in reading.operations if op.instruction == INSTRUCTION_173]
    assert named.ledd == ()


def test_a_commencement_clause_is_refused_by_name() -> None:
    reason = _reason(_change(WHERE_173, _p(INSTRUCTION_173), _p(CLAUSE)))
    assert reason == "the paragraph is a commencement clause"


# --- the reasons the module names --------------------------------------------------------------


def _reason(*children: str, intro: str = INTRO, act: str | None = ACT) -> str | None:
    nodes: list[Node] = list(_law(_amendment(*children, intro=intro)).parts[0].nodes)
    start = 1 + next(i for i, n in enumerate(nodes) if n.text.endswith(":") and "§" in n.text)
    return default_payload.refusal(nodes, start, act, (classify, _clause_like))


@pytest.mark.parametrize(
    ("children", "act", "reason"),
    [
        ((_change(WHERE_173, _p(INSTRUCTION_173), _p(NEW_173)),), ACT, None),
        ((_change(WHERE_173, _p(INSTRUCTION_173), _t(NEW_173)),), ACT, "no paragraph follows"),
        ((_change(WHERE_173, _p(INSTRUCTION_173)), _p(NEW_173)), ACT, "no paragraph follows"),
        ((_p(INSTRUCTION_173), _p(NEW_173)), ACT, "no change article"),
        (
            (_change(WHERE_173, _p(INSTRUCTION_173), _p(NEW_173), _p("Mer.")),),
            ACT,
            "not one paragraph",
        ),
        (
            (_change(WHERE_173, _p(INSTRUCTION_173), _p(NEW_173), _t("Mer.")),),
            ACT,
            "not one paragraph",
        ),
        (
            (_change(WHERE_173, _p(INSTRUCTION_173), _p(f"{NEW_173} Mer.")),),
            ACT,
            "not one sentence",
        ),
        (
            (_change(WHERE_173, _p(INSTRUCTION_173), _p("§ 12-12 oppheves.")),),
            ACT,
            "the paragraph instructs",
        ),
        (
            (
                _change(
                    WHERE_173,
                    _p(INSTRUCTION_173),
                    _p(NEW_173 + '<span class="footnoteLabel">1</span>'),
                ),
            ),
            ACT,
            "read incomplete",
        ),
        (
            (_change(f"{ACT}/§17-3/ledd/2/setning/3", _p(INSTRUCTION_173), _p(NEW_173)),),
            ACT,
            "address not confirmed",
        ),
        ((_change(WHERE_173, _p(INSTRUCTION_173), _p(NEW_173)),), None, "address not confirmed"),
        (
            (_change(WHERE_173, _p("§ 17-3 andre ledd skal lyde:"), _p(NEW_173)),),
            ACT,
            "not one punktum rewrite",
        ),
    ],
)
def test_each_refusal_is_named(children: tuple[str, ...], act: str | None, reason: str) -> None:
    assert _reason(*children, act=act) == reason


def test_the_replay_version_moves_with_the_reading() -> None:
    assert run.REPLAY_VERSION == "legaltime-replay-35"
