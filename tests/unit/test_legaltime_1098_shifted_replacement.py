"""#1098: a replacement a following renumbering shifts is refused; failures mark named sections.

``§ X første ledd annet punktum skal lyde:`` followed by ``Nåværende annet og tredje punktum
blir tredje og nytt fjerde punktum.`` inserts a sentence: the old second one survives as the
third. Applied as a replacement, it would be lost. The pilot has no insertion reading for the
punktum pair, so the replacement is refused and its provision stays unresolved.

An operation the grammar cannot read has no address, but a sentence that opens with ``§ X`` or
``Kapittel N skal lyde:`` still names its target. Its failure marks that target, on top of the
act-level problem it already raised; nothing is relaxed. Synthetic markup only.
"""

from datetime import date
from pathlib import Path

from lovspor.legaltime import replay
from lovspor.legaltime.commencement import Timing
from lovspor.legaltime.document import Document, parse_document
from lovspor.legaltime.instructions import Address, Operation, interpret
from lovspor.legaltime.marking import stated_keys
from lovspor.legaltime.replay import Event, ProvisionState, ReplayState
from lovspor.legaltime.shifted import UNPROVEN

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "legaltime"
ENACTED = Timing(status="dated", effective=date(2021, 1, 1))
DATED = Timing(status="dated", effective=date(2022, 1, 1))
SHIFTED_PUNKTUM = (
    "a following renumbering shifts the replaced punktum: the instruction inserts, not replaces"
)
SHIFTED_LEDD = (
    "a following renumbering shifts the replaced ledd: the instruction inserts, not replaces"
)
INTRO = (
    '<article class="defaultP">I lov 14. juni 2019 nr. 99 om prøving gjøres følgende endringer:'
    "</article>"
)

FIRST_LEDD = "Loven gjelder prøving av fylkesmannen. Den gjelder også retting."


def _amending(*articles: str) -> Document:
    body = (
        '<html><body><header><dl><dd class="refid">lov/2021-06-01-7</dd></dl></header>'
        f'<main><section class="section"><h2>I</h2>{INTRO}{"".join(articles)}</section></main>'
        "</body></html>"
    )
    return parse_document(body.encode(), "lti/2021/x.xml")


def _instruction(text: str) -> str:
    return f'<article class="defaultP">{text}</article>'


def _text(text: str) -> str:
    return f'<article class="legalP">{text}</article>'


def _ops(*articles: str) -> tuple[Operation, ...]:
    return interpret(_amending(*articles)).operations


def _state(*articles: str, timing: Timing = DATED) -> ReplayState:
    events = [
        Event(
            sequence=i,
            law="lov/2021-06-01-7",
            member="m",
            operation=op,
            timing=timing,
            published_at=None,
        )
        for i, op in enumerate(_ops(*articles))
    ]
    baseline = parse_document((FIXTURES / "enacting.xml").read_bytes(), "lti/x/enacting.xml")
    return replay.replay(baseline, ENACTED, events, date(2023, 1, 1))


def _provision(state: ReplayState, key: str) -> ProvisionState:
    return next(p for p in state.provisions if p.key == key)


# ---------------------------------------------------------------- (a) shifted replacement


def test_the_issue_pair_reads_as_a_refused_replacement() -> None:
    ops = _ops(
        _instruction("§ 1 første ledd annet punktum skal lyde:"),
        _text("Nytt annet punktum."),
        _instruction("Nåværende annet og tredje punktum blir tredje og nytt fjerde punktum."),
    )
    assert [op.kind for op in ops] == ["replace_punktum", "renumber"]
    assert ops[0].address == Address(section="§1", ledd=1, punktum=2)
    assert ops[0].refused == SHIFTED_PUNKTUM
    assert ops[1].refused is None and ops[1].absorbed_by is None


def test_a_shifted_punktum_replacement_is_not_applied_and_marks_its_provision() -> None:
    articles = (
        _instruction("§ 1 første ledd annet punktum skal lyde:"),
        _text("Nytt annet punktum."),
        _instruction("Nåværende annet punktum blir nytt tredje punktum."),
    )
    ops = _ops(*articles)
    state = _state(*articles)
    assert ops[0].id not in state.applied
    assert (ops[0].id, SHIFTED_PUNKTUM) in state.unresolved
    section = _provision(state, "§1")
    assert section.ledd[0].text == FIRST_LEDD  # the old second sentence is not lost
    assert section.status == "unresolved"
    assert f"{ops[0].id}: {SHIFTED_PUNKTUM}" in section.problems


def test_a_ledd_replacement_the_insertion_rule_does_not_cover_is_refused() -> None:
    articles = (
        _instruction("§ 1 annet ledd skal lyde:"),
        _text("Nytt annet ledd."),
        _instruction("Nåværende annet ledd blir fjerde ledd."),
    )
    ops = _ops(*articles)
    assert ops[0].kind == "replace_ledd" and ops[0].refused == SHIFTED_LEDD
    state = _state(*articles)
    assert ops[0].id not in state.applied
    assert (
        _provision(state, "§1").ledd[1].text
        == "Annet ledd første punktum. Annet ledd annet punktum."
    )
    assert f"{ops[0].id}: {SHIFTED_LEDD}" in _provision(state, "§1").problems


def test_a_siste_punktum_replacement_followed_by_a_shift_is_refused() -> None:
    ops = _ops(
        _instruction("§ 1 første ledd siste punktum skal lyde:"),
        _text("Nytt siste."),
        _instruction("Nåværende annet punktum blir tredje punktum."),
    )
    assert ops[0].kind == "replace_punktum" and ops[0].refused == SHIFTED_PUNKTUM


def test_the_accepted_ledd_insertion_reading_is_kept() -> None:
    ops = _ops(
        _instruction("§ 1 annet ledd skal lyde:"),
        _text("Nytt annet."),
        _instruction("Nåværende annet ledd blir nytt tredje ledd."),
    )
    assert [op.kind for op in ops] == ["insert_ledd", "renumber"]
    assert ops[0].refused is None and ops[1].absorbed_by == ops[0].id


# ---------------------------------------------------------------- (a) negative controls


def test_a_replacement_without_a_renumbering_still_applies() -> None:
    articles = (_instruction("§ 1 første ledd annet punktum skal lyde:"), _text("Nytt annet."))
    ops = _ops(*articles)
    assert ops[0].refused is None
    state = _state(*articles)
    assert state.applied == (ops[0].id,)
    section = _provision(state, "§1")
    assert section.ledd[0].text == "Loven gjelder prøving av fylkesmannen. Nytt annet."
    assert section.status == "replayed" and section.problems == ()


def test_a_renumbering_of_another_provision_does_not_refuse() -> None:
    articles = (
        _instruction("§ 1 første ledd annet punktum skal lyde:"),
        _text("Nytt annet."),
        _instruction("§ 2 nåværende annet punktum blir tredje punktum."),
    )
    ops = _ops(*articles)
    assert ops[0].refused is None
    state = _state(*articles)
    assert ops[0].id in state.applied
    assert _provision(state, "§1").ledd[0].text.endswith("Nytt annet.")


def test_a_renumbering_of_later_numbers_only_does_not_refuse() -> None:
    """Proven unrelated from the text: the shift leaves the replaced position where it was.

    Moving only ledd 2 and later cannot move a sentence in ledd 1; moving only punktum 3 and
    later, or ledd 2 when ledd 3 is replaced, leaves the replaced number itself in place.
    """
    ledd_shift = _ops(
        _instruction("§ 1 første ledd annet punktum skal lyde:"),
        _text("Nytt annet."),
        _instruction("Nåværende annet ledd blir tredje ledd."),
    )
    later_only = _ops(
        _instruction("§ 1 første ledd annet punktum skal lyde:"),
        _text("Nytt annet."),
        _instruction("Nåværende tredje punktum blir fjerde punktum."),
    )
    earlier_only = _ops(
        _instruction("§ 1 tredje ledd skal lyde:"),
        _text("Nytt tredje."),
        _instruction("Nåværende annet ledd blir fjerde ledd."),
    )
    assert ledd_shift[0].refused is None
    assert later_only[0].refused is None
    assert earlier_only[0].refused is None


def test_a_punktum_renumbering_after_a_ledd_replacement_is_refused() -> None:
    """The punktum shift names no ledd: it cannot be proven to miss the replaced ledd."""
    ops = _ops(
        _instruction("§ 1 annet ledd skal lyde:"),
        _text("Nytt annet ledd."),
        _instruction("Nåværende annet punktum blir nytt tredje punktum."),
    )
    assert ops[0].kind == "replace_ledd" and ops[0].refused == UNPROVEN


def test_a_ledd_renumbering_that_moves_the_replaced_sentence_s_ledd_is_refused() -> None:
    ops = _ops(
        _instruction("§ 1 annet ledd annet punktum skal lyde:"),
        _text("Nytt annet."),
        _instruction("Nåværende annet ledd blir nytt tredje ledd."),
    )
    assert ops[0].kind == "replace_punktum" and ops[0].refused == UNPROVEN


def test_nye_refuses_but_is_not_newly_absorbed() -> None:
    """``nye`` refuses like ``nytt``; absorbing it would remove a problem, so it is not done."""
    ops = _ops(
        _instruction("§ 1 første ledd annet punktum skal lyde:"),
        _text("Nytt annet."),
        _instruction("Nåværende annet og tredje punktum blir nye tredje og fjerde punktum."),
    )
    assert ops[0].refused == SHIFTED_PUNKTUM
    ledd = _ops(
        _instruction("§ 1 annet ledd skal lyde:"),
        _text("Nytt annet ledd."),
        _instruction("Noverande annet ledd blir nye fjerde ledd."),
    )
    assert ledd[0].refused == SHIFTED_LEDD
    inserted = _ops(
        _instruction("§ 1 nytt annet ledd skal lyde:"),
        _text("Nytt."),
        _instruction("Nåværende annet ledd blir nye tredje ledd."),
    )
    assert inserted[1].absorbed_by is None  # unresolved, as on main


def test_an_intervening_operation_does_not_hide_the_shift() -> None:
    named = _ops(
        _instruction("§ 1 første ledd annet punktum skal lyde:"),
        _text("Nytt annet."),
        _instruction("§ 4 oppheves."),
        _instruction("§ 1 nåværende annet punktum blir nytt tredje punktum."),
    )
    assert [op.kind for op in named] == ["replace_punktum", "repeal_section", "renumber"]
    assert named[0].refused == SHIFTED_PUNKTUM
    same_section = _ops(
        _instruction("§ 1 første ledd annet punktum skal lyde:"),
        _text("Nytt annet."),
        _instruction("§ 1 annet ledd oppheves."),
        _instruction("Nåværende annet punktum blir nytt tredje punktum."),
    )
    assert same_section[0].refused == SHIFTED_PUNKTUM


def test_a_sectionless_shift_after_another_provision_refuses_when_unsure() -> None:
    ops = _ops(
        _instruction("§ 1 første ledd annet punktum skal lyde:"),
        _text("Nytt annet."),
        _instruction("§ 4 oppheves."),
        _instruction("Nåværende annet punktum blir nytt tredje punktum."),
    )
    assert ops[0].refused == SHIFTED_PUNKTUM


def test_a_named_shift_of_another_provision_after_an_intervening_op_does_not_refuse() -> None:
    ops = _ops(
        _instruction("§ 1 første ledd annet punktum skal lyde:"),
        _text("Nytt annet."),
        _instruction("§ 4 oppheves."),
        _instruction("§ 3 nåværende annet punktum blir nytt tredje punktum."),
    )
    assert ops[0].refused is None


def test_a_two_punktum_replacement_is_refused_when_its_last_number_moves() -> None:
    ops = _ops(
        _instruction("§ 1 første ledd første og annet punktum skal lyde:"),
        _text("Ny første. Ny annen."),
        _instruction("Nåværende annet punktum blir tredje punktum."),
    )
    assert ops[0].address.punktum_end == 2 and ops[0].refused == SHIFTED_PUNKTUM


# ---------------------------------------------------------------- (b) named targets are marked


def test_an_unsupported_instruction_opening_with_a_section_marks_it() -> None:
    articles = (_instruction("§ 3 andre og nytt tredje ledd skal lyde:"), _text("Ny."))
    ops = _ops(*articles)
    assert ops[0].kind == "unsupported"
    state = _state(*articles)
    section = _provision(state, "§3")
    assert section.status == "unresolved"
    assert section.problems == (f"{ops[0].id}: unsupported instruction: {ops[0].instruction}",)
    assert state.act_level_problems == section.problems  # the act-level problem stays
    assert _provision(state, "§1").problems == ()


def test_a_whole_chapter_instruction_marks_every_section_of_the_chapter() -> None:
    articles = (_instruction("Kapittel 2 skal lyde:"), _text("Ny."))
    ops = _ops(*articles)
    assert ops[0].kind == "unsupported"
    state = _state(*articles)
    assert _provision(state, "§3").status == "unresolved"
    assert _provision(state, "§4").status == "unresolved"
    assert _provision(state, "§1").status == "replayed"
    assert len(state.act_level_problems) == 1


def test_a_chapter_heading_instruction_marks_no_section_text() -> None:
    articles = (_instruction("Overskriften til kapittel 2 skal lyde:"), _text("Ny."))
    state = _state(*articles)
    assert _provision(state, "§3").problems == ()
    assert len(state.act_level_problems) == 1


def test_an_unresolved_commencement_marks_the_named_section_too() -> None:
    unread = Timing(status="unresolved", reason="exception outside the grammar")
    articles = (_instruction("§ 3 andre og nytt tredje ledd skal lyde:"), _text("Ny."))
    state = _state(*articles, timing=unread)
    assert _provision(state, "§3").problems == (
        f"{_ops(*articles)[0].id}: commencement exception outside the grammar",
    )
    assert len(state.act_level_problems) == 1


def test_only_a_sentence_that_opens_with_its_target_names_it() -> None:
    chapters = {"§1": "kap1", "§3": "kap2", "§4": "kap2"}

    def unread(sentence: str) -> Operation:
        return Operation(id="x", kind="unsupported", act=None, address=Address(),
                         instruction=sentence, part="I")  # fmt: skip

    assert stated_keys(unread("I § 3 nr. 16 skal endringen lyde:"), chapters) == ["§3"]
    assert stated_keys(unread("Tilsynet gjelder også etter § 1 femte ledd."), chapters) == []
    assert stated_keys(unread("Kapittel 2 skal lyde:"), chapters) == ["§3", "§4"]
    ranged = {"§15-1": "k", "§15-2": "k", "§15-3": "k", "§15-3a": "k", "§15-8": "k", "§15-9": "k"}
    expected = ["§15-2", "§15-3", "§15-3a", "§15-8"]
    assert stated_keys(unread("§§ 15-2 til 15-8 oppheves."), ranged) == expected
    listed = {"§11": None, "§101": None, "§102": None, "§194": None, "§195": None}
    sentence = "I §§ 11, 101 og 194 erstattes «a» med «b»."
    assert stated_keys(unread(sentence), listed) == ["§11", "§101", "§194"]
    assert stated_keys(unread("Kapittel 2 overskriften skal lyde:"), chapters) == []
    addressed = unread("§ 1 skal lyde:").model_copy(update={"address": Address(section="§3")})
    assert stated_keys(addressed, chapters) == []  # its address already names its target
