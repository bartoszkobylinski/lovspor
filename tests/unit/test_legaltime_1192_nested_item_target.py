"""#1192 B1: "I § 18-2 nr. 16 skal endringen i lov … § 5 annet ledd annet punktum lyde:".

lov/2022-06-17-45 part II amends barnevernsloven (lov/2021-06-18-97). Its sentence names
barnevernsloven § 18-2 ("Endringer i andre lover"), item 16, and inside that item the text of
the amendment it makes to lov 2005-04-29-20 § 5 annet ledd annet punktum. The operation's
target is barnevernsloven § 18-2, never lov 2005-04-29-20: one ledd of § 18-2 is replaced,
whole, and only when item 16, its one instruction and that instruction's one ledd are found
exactly once in the host's printed text. Anything else refuses on § 18-2 by name, so the
operation is never again an act-level problem of unknown target.

Pinned excerpts, from lovtidend-avd1-2001-2025.tar.bz2 of the 2026-12-01 pins (sha256
1cacb4bf…a6d1); tags stripped, whitespace collapsed, no XML committed:
- lti/2022/nl-20220617-045.xml, sha256
  787431d145fd54f707f4bf4cc66568436caf56e9ebcd88b7aaa2464f71d0eef7:
  PART_II, INSTRUCTION, NEW; PART_III_1 and PART_III_2 are its part III sentences.
- lti/2021/nl-20210618-097.xml, sha256
  179333dbc828dcd9aee09aa5633d470c9beb08e911dbbb84f98309dec3f138e1:
  § 18-2's LEAD, ITEM_15, ITEM_16, NESTED_1, PAYLOAD_1, NESTED_2, OLD and ITEM_17.
Every other text (item 15's and 17's instructions and payloads) is synthetic.
"""

from datetime import date

import pytest

from lovspor.legaltime import replay, run
from lovspor.legaltime.baseline import UnitState
from lovspor.legaltime.commencement import Timing
from lovspor.legaltime.document import Document, parse_document
from lovspor.legaltime.instructions import Address, classify, interpret
from lovspor.legaltime.replay import Event, ReplayState

HOST_ACT = "lov/2021-06-18-97"
LAW = "lov/2022-06-17-45"
PART_II = "I lov 18. juni 2021 nr. 97 om barnevern gjøres følgende endringer:"
INSTRUCTION = (
    "I § 18-2 nr. 16 skal endringen i lov 29. april 2005 nr. 20 om innkreving av "
    "underholdsbidrag mv. § 5 annet ledd annet punktum lyde:"
)
NEW = (
    "Innkrevingssentralen skal også kreve inn bidrag fastsatt etter barnevernsloven § 15-12 "
    "på grunnlag av omsorgsovertakelse."
)
OLD = NEW.replace("§ 15-12", "§ 15-13")
PART_III_1 = (
    "I lovens del I skal endringen i lov 17. juli 1992 nr. 100 om barneverntjenester "
    "§ 4-3 a første ledd lyde:"
)
PART_III_2 = (
    "I lovens del III skal endringen i lov 18. juni 2021 nr. 97 om barnevern "
    "§ 2-6 første ledd lyde:"
)
LEAD = "Fra den tid loven trer i kraft gjøres følgende endringer i andre lover:"
ITEM_15 = "15. I lov 4. juli 2003 nr. 84 om frittståande skolar gjøres følgende endringer:"
ITEM_16 = (
    "16. I lov 29. april 2005 nr. 20 om innkreving av underholdsbidrag mv. "
    "gjøres følgende endringer:"
)
NESTED_1 = "§ 1 første ledd første punktum skal lyde:"
PAYLOAD_1 = (
    "Etter reglene i loven her innkreves underholdsbidrag som påhviler noen etter barneloven, "
    "ekteskapsloven eller barnevernsloven."
)
NESTED_2 = "§ 5 annet ledd annet punktum skal lyde:"
ITEM_17 = "17. I lov 20. mai 2005 nr. 28 om straff skal § 261 første ledd lyde:"
ENACTED = Timing(status="dated", effective=date(2023, 1, 1))
DATED = Timing(status="dated", effective=date(2022, 6, 17))
AT = date(2023, 1, 1)


def _p(text: str) -> str:
    return f'<article class="defaultP">{text}</article>'


def _t(text: str) -> str:
    return f'<article class="legalP">{text}</article>'


HOST = (
    _t(LEAD), _p(ITEM_15), _p("§ 2-1 annet ledd skal lyde:"), _t("Femten."), _p(ITEM_16),
    _p(NESTED_1), _t(PAYLOAD_1), _p(NESTED_2), _t(OLD), _p(ITEM_17), _t("Sytten."),
)  # fmt: skip
TARGET = 4  # the host's fourth ledd is item 16's § 5 annet ledd annet punktum


def _article(key: str, heading: str, *body: str) -> str:
    head = (
        f'<h3 class="legalArticleHeader"><span class="legalArticleValue">§ {key}</span>. '
        f'<span class="legalArticleTitle">{heading}</span></h3>'
    )
    return f'<article class="legalArticle" data-name="§{key}">{head}{"".join(body)}</article>'


def _act(*host: str, twice: bool = False) -> Document:
    other = _article("15-11", "Utgifter", _t("Kommunen dekker sine utgifter."))
    hosts = _article("18-2", "Endringer i andre lover", *host) if host else ""
    body = (
        f'<html><body><header><dl><dd class="refid">{HOST_ACT}</dd>'
        '<dd class="title">Lov om barnevern (barnevernsloven)</dd></dl></header>'
        f'<main><section class="section" data-name="kap15">{other}</section>'
        f'<section class="section" data-name="kap18">{hosts * (2 if twice else 1)}</section>'
        "</main></body></html>"
    )
    return parse_document(body.encode(), "lti/2021/nl-20210618-097.xml")


def _law(*articles: str) -> Document:
    body = (
        f'<html><body><header><dl><dd class="refid">{LAW}</dd></dl></header>'
        f'<main><section class="section" data-name="kapII"><h2>II</h2>{_p(PART_II)}'
        f"{''.join(articles)}</section></main></body></html>"
    )
    return parse_document(body.encode(), "lti/2022/nl-20220617-045.xml")


AMENDMENT = (_p(INSTRUCTION), _t(NEW))


def _events(*articles: str) -> list[Event]:
    return [
        Event(sequence=i, law=LAW, member="m", operation=op, timing=DATED, published_at=None)
        for i, op in enumerate(interpret(_law(*articles)).operations)
    ]


def _state(host: tuple[str, ...] = HOST, articles: tuple[str, ...] = AMENDMENT) -> ReplayState:
    return replay.replay(_act(*host), ENACTED, _events(*articles), AT)


def _section(state: ReplayState, key: str = "§18-2") -> replay.ProvisionState:
    return next(p for p in state.provisions if p.key == key)


def _texts(state: ReplayState, key: str = "§18-2") -> list[str]:
    return [ledd.text for ledd in _section(state, key).ledd]


ENACTED_TEXTS = _texts(replay.replay(_act(*HOST), ENACTED, [], AT))
OP_ID = f"{LAW}#0:II:1.0"


# ---------------------------------------------------------------- the grammar


def test_the_pinned_sentence_names_the_host_section_and_its_item() -> None:
    (op,) = interpret(_law(*AMENDMENT)).operations
    assert classify(INSTRUCTION)[0] == "replace_nested_amendment"
    assert (op.id, op.kind, op.act) == (OP_ID, "replace_nested_amendment", HOST_ACT)
    assert op.address == Address(section="§18-2", item="16")
    assert [ledd.text for ledd in op.ledd] == [NEW]


def test_the_nested_units_never_become_the_hosts_address() -> None:
    """§ 5 annet ledd annet punktum is lov 2005-04-29-20's unit, not a ledd of § 18-2."""
    groups = classify(INSTRUCTION)[1]
    assert (groups["sec"], groups["nr"]) == ("§ 18-2", "16")
    assert groups["cited"] == "lov 29. april 2005 nr. 20 om innkreving av underholdsbidrag mv."
    assert groups["unit"] == "§ 5 annet ledd annet punktum"
    assert (groups.get("l1"), groups.get("p1"), groups.get("b")) == (None, None, None)


@pytest.mark.parametrize(
    "sentence",
    [
        PART_III_1,
        PART_III_2,
        INSTRUCTION.replace(" nr. 16", ""),
        INSTRUCTION.replace("nr. 16", "bokstav a"),
        INSTRUCTION.replace("nr. 16", "nr. 16 og 17"),
        INSTRUCTION.replace("endringen", "endringene"),
        INSTRUCTION.replace(" om innkreving av underholdsbidrag mv.", ""),
        INSTRUCTION.replace("lyde:", "skal lyde:"),
        INSTRUCTION.replace("lov 29. april", "forskrift 29. april"),
        INSTRUCTION.replace("§ 5 annet ledd annet punktum", "§ 5 annet ledd bokstav b"),
        INSTRUCTION.replace("§ 5 annet", "kapittel 5 annet"),
        INSTRUCTION[2:],
        "Nb. " + INSTRUCTION,
        INSTRUCTION + " Mer.",
    ],
    ids=[
        "part-iii-del-i", "part-iii-del-iii", "no-item", "bokstav", "two-items", "plural",
        "no-title", "skal-lyde", "forskrift", "nested-bokstav", "nested-chapter", "no-I",
        "prefix", "suffix",
    ],
)  # fmt: skip
def test_every_other_shape_stays_outside_the_grammar(sentence: str) -> None:
    assert classify(sentence) == ("unsupported", {})


def test_a_sentence_outside_the_grammar_is_still_an_act_level_problem() -> None:
    """D7 unchanged: the near miss names no target, so every section stays behind it."""
    state = _state(articles=(_p(INSTRUCTION.replace(" nr. 16", "")), _t(NEW)))
    (problem,) = state.act_level_problems
    assert problem.startswith(f"{OP_ID}: unsupported instruction: ")
    assert _texts(state) == ENACTED_TEXTS


# ---------------------------------------------------------------- the replay


def test_item_16s_ledd_is_replaced_and_nothing_else() -> None:
    state = _state()
    expected = list(ENACTED_TEXTS)
    expected[TARGET - 1] = NEW
    assert ENACTED_TEXTS[TARGET - 1] == OLD
    assert _texts(state) == expected
    assert (state.act_level_problems, state.unresolved, state.applied) == ((), (), (OP_ID,))
    host = _section(state)
    assert (host.status, host.problems, host.applied) == ("replayed", (), (OP_ID,))
    assert _section(state, "§15-11").applied == ()


def test_a_change_after_the_target_leaves_its_number_proven() -> None:
    later = (_p("§ 18-2 femte ledd skal lyde:"), _t("Endret."))
    state = _state(articles=(*later, *AMENDMENT))
    assert _texts(state)[TARGET - 1 :] == [NEW, "Endret."]
    assert state.act_level_problems == ()


def _refused(state: ReplayState, reason: str) -> None:
    """Refused on § 18-2 by name, atomically: no ledd moves and D7 is not reached."""
    host = _section(state)
    assert state.act_level_problems == ()
    assert state.applied == ()
    assert host.status == "unresolved"
    assert host.problems == (f"{OP_ID}: {reason}",)


_I16 = "§18-2 nr. 16: "
_OTHER_ACT = (
    _I16 + "item 16 does not open the amendments of lov 29. april 2005 nr. 20 om innkreving "
    "av underholdsbidrag mv."
)
_INLINE_16 = ITEM_16.replace("gjøres følgende endringer:", "skal § 5 lyde:")


def _splice(start: int, stop: int, *new: str) -> tuple[str, ...]:
    return (*HOST[:start], *new, *HOST[stop:])


_HOST_CASES = {
    "item-missing": (_splice(4, 5), _I16 + "item 16 in 0 places"),
    "item-twice": (_splice(9, 9, _p(ITEM_16)), _I16 + "item 16 in 2 places"),
    "item-gap": (
        _splice(9, 10, _p(ITEM_17.replace("17.", "18."))),
        _I16 + "item 16 is followed by item 18",
    ),
    "item-other-act": (_splice(4, 5, _p(ITEM_16.replace("nr. 20", "nr. 21"))), _OTHER_ACT),
    "item-inline": (_splice(4, 5, _p(_INLINE_16)), _OTHER_ACT),
    "instruction-missing": (
        _splice(7, 8, _p("§ 5 tredje ledd skal lyde:")),
        _I16 + f"«{NESTED_2}» in 0 places in the item",
    ),
    "instruction-twice": (
        _splice(9, 9, _p(NESTED_2), _t("Annen.")),
        _I16 + f"«{NESTED_2}» in 2 places in the item",
    ),
    "instruction-in-item-17": (
        (*HOST[:7], *HOST[9:], _p(NESTED_2), _t(OLD)),
        _I16 + f"«{NESTED_2}» in 0 places in the item",
    ),
    "payload-two-ledd": (
        _splice(9, 9, _t("Ekstra.")),
        _I16 + f"«{NESTED_2}» carries 2 ledd, not one",
    ),
    "payload-none": (_splice(8, 9), _I16 + f"«{NESTED_2}» carries 0 ledd, not one"),
    "payload-at-host-end": (
        (*HOST[:4], *HOST[9:], *HOST[4:8]),
        _I16 + f"«{NESTED_2}» carries 0 ledd, not one",
    ),
}


@pytest.mark.parametrize("host, reason", _HOST_CASES.values(), ids=_HOST_CASES.keys())
def test_a_missing_duplicate_or_ambiguous_target_refuses(
    host: tuple[str, ...], reason: str
) -> None:
    state = _state(host=host)
    _refused(state, f"nested target: {reason}")
    assert _texts(state) == _texts(replay.replay(_act(*host), ENACTED, [], AT))


def test_the_last_item_runs_to_the_hosts_end() -> None:
    state = _state(host=HOST[:9])
    assert _texts(state)[TARGET - 1] == NEW
    assert state.act_level_problems == ()


def test_a_numbered_payload_is_not_an_item() -> None:
    """Only an instruction paragraph opens an item; a ledd that starts with a number never does."""
    state = _state(host=_splice(6, 7, _t("2. Synthetic payload that opens with a number.")))
    assert _texts(state)[TARGET - 1] == NEW
    assert state.act_level_problems == ()


def test_only_an_instruction_paragraph_names_the_nested_unit() -> None:
    """A ledd that reads like the instruction is payload, never a second instruction."""
    state = _state(host=_splice(6, 7, _t(NESTED_2)))
    assert _texts(state)[TARGET - 1] == NEW
    assert _texts(state)[TARGET - 2] == NESTED_2


def test_an_instruction_whose_payload_is_a_whole_section_refuses() -> None:
    """``§ 5 … skal lyde:`` and then a printed provision carries no ledd: never the one before."""
    section = (
        '<article class="futureLegalArticle" data-name="§5"><span class="legalArticleValue">'
        f"§ 5</span>{_t('Hele paragrafen.')}</article>"
    )
    state = _state(host=_splice(8, 9, section))
    _refused(state, f"nested target: §18-2 nr. 16: «{NESTED_2}» carries 0 ledd, not one")
    assert _texts(state) == _texts(replay.replay(_act(*_splice(8, 9, section)), ENACTED, [], AT))


def test_a_longer_instruction_sharing_the_unit_is_not_the_target() -> None:
    """Only "<unit> skal lyde:" exactly: a wider instruction in item 16 names another target."""
    longer = "§ 5 annet ledd annet punktum og tredje punktum skal lyde:"
    state = _state(host=_splice(7, 8, _p(longer)))
    _refused(state, f"nested target: §18-2 nr. 16: «{NESTED_2}» in 0 places in the item")
    assert _texts(state) == ENACTED_TEXTS


def test_an_earlier_change_of_markup_only_before_the_target_refuses() -> None:
    """The ledd up to the target must be the enacted ones in markup too, not only in text."""
    marked = '<span class="x">Femten.</span>'
    state = _state(articles=(_p("§ 18-2 annet ledd skal lyde:"), _t(marked), *AMENDMENT))
    reason = "nested target: §18-2's ledd up to the target are not the enacted ones"
    assert _section(state).problems == (f"{LAW}#0:II:3.0: {reason}",)
    assert _texts(state) == ENACTED_TEXTS
    assert _section(state).ledd[1].xml == marked
    assert state.act_level_problems == ()


def test_a_host_section_printed_twice_refuses() -> None:
    state = replay.replay(_act(*HOST, twice=True), ENACTED, _events(*AMENDMENT), AT)
    _refused(state, "nested target: §18-2 in 2 places in the enacted text")


def test_an_earlier_change_before_the_target_refuses() -> None:
    earlier = (_p("§ 18-2 første ledd skal lyde:"), _t("Endret."))
    state = _state(articles=(*earlier, *AMENDMENT))
    host = _section(state)
    reason = "nested target: §18-2's ledd up to the target are not the enacted ones"
    assert host.problems == (f"{LAW}#0:II:3.0: {reason}",)
    assert _texts(state) == ["Endret.", *ENACTED_TEXTS[1:]]
    assert state.act_level_problems == ()


def test_an_earlier_insertion_before_the_target_refuses_without_overwriting() -> None:
    earlier = (_p("§ 18-2 nytt annet ledd skal lyde:"), _t("Innsatt."))
    state = _state(articles=(*earlier, *AMENDMENT))
    reason = "nested target: §18-2's ledd up to the target are not the enacted ones"
    assert _section(state).problems == (f"{LAW}#0:II:3.0: {reason}",)
    assert _texts(state) == [ENACTED_TEXTS[0], "Innsatt.", *ENACTED_TEXTS[1:]]
    assert state.applied == (f"{LAW}#0:II:1.0",)
    assert state.act_level_problems == ()


def test_a_repealed_host_refuses() -> None:
    state = _state(articles=(_p("§ 18-2 oppheves."), *AMENDMENT))
    host = _section(state)
    reason = "target provision missing or repealed, or the payload is not one ledd"
    assert host.problems == (f"{LAW}#0:II:2.0: {reason}",)
    assert state.act_level_problems == ()


def test_a_payload_of_two_ledd_refuses() -> None:
    state = _state(articles=(*AMENDMENT, _t("Ekstra.")))
    _refused(state, "target provision missing or repealed, or the payload is not one ledd")
    assert _texts(state) == ENACTED_TEXTS


def test_a_host_absent_from_the_act_is_an_act_level_problem() -> None:
    """Named but not in the state: the replay's rule for every named operation, unchanged."""
    state = _state(host=())
    reason = "target provision missing or repealed, or the payload is not one ledd"
    assert state.act_level_problems == (f"{OP_ID}: {reason}",)
    assert state.applied == ()


def test_a_host_with_ledd_dated_apart_refuses() -> None:
    working = replay._Working(_act(*HOST))
    host = working.map["§18-2"]
    host.unit = UnitState(in_force="in_force", effective=None, flagged=(9,), problems=())
    (op,) = interpret(_law(*AMENDMENT)).operations
    assert working.apply_replace_nested_amendment(op) == "host provision has ledd dated apart"
    assert [ledd.text for ledd in host.ledd] == ENACTED_TEXTS


def test_an_operation_whose_sentence_no_longer_parses_refuses() -> None:
    working = replay._Working(_act(*HOST))
    (op,) = interpret(_law(*AMENDMENT)).operations
    changed = op.model_copy(update={"instruction": INSTRUCTION.replace(" nr. 16", "")})
    reason = "nested target: nested amendment sentence outside the grammar"
    assert working.apply_replace_nested_amendment(changed) == reason
    assert [ledd.text for ledd in working.map["§18-2"].ledd] == ENACTED_TEXTS


def test_the_replay_version_is_bumped_for_the_new_operation() -> None:
    assert run.REPLAY_VERSION == "legaltime-replay-27"
