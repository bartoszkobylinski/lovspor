"""#861 item 3: a multi-act commencement list that names the act dates that act's operations.

``LIST`` and ``REST`` are verbatim and complete from FOR-2020-12-04-2592 (pinned archive member
``lti/2020/sf-20201204-2592.xml``, sha256 ``b80b94cf…``; their sha256 digests are the replay's
proof digests, asserted below), the partial commencement of
lov 4. desember 2020 nr. 135; the instructions and intros are verbatim from that law
(``lti/2020/nl-20201204-135.xml``, sha256 ``4514eddc…``). The markup around them is synthetic.

An item binds to an act only when the act's own title declares the name the item uses and
every operation of the item's part is attributed to that act (ADR-0020 D5, D6: each dated
scope dates exactly the units it names). Anything else stays unresolved.
"""

from datetime import date
from hashlib import sha256

import pytest

from lovspor.legaltime.commencement import Decisions, resolve_timings
from lovspor.legaltime.document import Document, parse_document
from lovspor.legaltime.instructions import interpret
from lovspor.legaltime.scopes import ORPHAN, Scope, _scopes_of, bind_names, short_title
from lovspor.legaltime.units import Unit
from tests.unit.test_legaltime_baseline import _decision

STRL = "lov/2005-05-20-28"
STRPL = "lov/1981-05-22-25"
LIST = (
    "Loven del I, endringene i straffeprosessloven § 84, § 94, § 96, § 157, § 188, § 196, "
    "§ 216a, § 216m, § 216o, § 251, § 409 og § 459, del II, endringene i "
    "voldsoffererstatningsloven § 1, del III, endringene i straffeloven § 27, § 67, § 332 og "
    "§ 337, og del IV, endringene i politiregisterloven § 12, trer i kraft straks."
)
REST = "Loven for øvrig trer i kraft 1. januar 2021."
NAMED = "Loven del III, endringene i straffeloven § 27 og § 67"  # synthetic, for refusals
TITLE = (
    "Delt ikraftsetting av lov 4. desember 2020 nr. 135 om endringer i straffeloven mv. "
    "(avvergingsplikt, utenomrettslig tvangsekteskap, diskrimineringsvern, skyting mot "
    "politiet mv.)"
)
PART_I = "I lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker gjøres følgende endringer:"
PART_III = "I lov 20. mai 2005 nr. 28 om straff gjøres følgende endringer:"
# Synthetic stand-ins for parts II and IV: every part the list names must hold an operation.
PART_II = "I lov 20. april 2001 nr. 13 om erstatning fra staten for personskade gjøres følgende endringer:"  # noqa: E501
PART_IV = (
    "I lov 28. mai 2010 nr. 16 om behandling av opplysninger i politiet gjøres følgende endringer:"
)
LISTED = ("§ 67 oppheves.", "§ 332 oppheves.", "§ 337 oppheves.")  # the rest of the strl item
# Synthetic readable stand-ins for every section the straffeprosessloven item lists (part I).
STRPL_LISTED = tuple(
    f"§ {s} oppheves."
    for s in ("84", "94", "96", "157", "188", "196", "216 a", "216 m", "216 o", "251", "409", "459")
)
# Part IV verbatim from nl-20201204-135: the intro names the act and the unit in one sentence,
# and the unit (a punktum inside a numbered item) is outside the instruction grammar.
REAL_PART_IV = (
    "I lov 28. mai 2010 nr. 16 om behandling av opplysninger i politiet og påtalemyndigheten "
    "skal § 12 annet ledd nr. 2 første punktum lyde:",
    "på grunn av reglene i straffeloven § 20 ikke kan dømmes til straff for en handling som "
    "kvalifiserer for registrering.",
)
OWN = {STRL: "straffeloven"}  # what the replay of straffeloven knows (run.decisions_for)
# Every amended act's own title: the engine reads a list only with all of them (review round 4).
# The replay never supplies more than one, so these tests exercise the item mechanics alone.
ALL = {
    **OWN,
    STRPL: "straffeprosessloven",
    "lov/2001-04-20-13": "voldsoffererstatningsloven",
    "lov/2010-05-28-16": "politiregisterloven",
}


def _section(label: str, *articles: str) -> str:
    body = "".join(f'<article class="legalP">{a}</article>' for a in articles)
    return f'<section class="section"><h2>{label}</h2>{body}</section>'


def _law(
    part_iii: tuple[str, ...],
    part_i: tuple[str, ...] = (PART_I, *STRPL_LISTED),
    part_iv: tuple[str, ...] = (PART_IV, "§ 12 oppheves."),
    part_ii: tuple[str, ...] = (PART_II, "§ 1 oppheves."),
) -> Document:
    xml = (
        '<html><body><header><dl><dd class="refid">lov/2020-12-04-135</dd>'
        '<dd class="dateInForce">Kongen bestemmer</dd>'
        '<dd class="dateOfPublication">2020-12-04 15:00</dd>'
        '<dd class="title">Lov om endringer i straffeloven mv.</dd></dl></header><main>'
        + _section("I", *part_i)
        + _section("II", *part_ii)
        + _section("III", *part_iii)
        + _section("IV", *part_iv)
        + _section("V", "Loven gjelder fra den tid Kongen bestemmer.")
        + "</main></body></html>"
    )
    return parse_document(xml.encode(), "lti/2020/nl-20201204-135.xml")


def _decided(body: str = f"{LIST} {REST}") -> Document:
    return _decision("forskrift/2020-12-04-2592", TITLE, "2020-12-04, 2021-01-01", body,
                     "2020-12-04 15:30")  # fmt: skip


def _timings(law: Document, body: str = f"{LIST} {REST}", titles: dict[str, str] = ALL) -> dict:
    reading = interpret(law)
    decisions = Decisions(documents=(_decided(body),), short_titles=titles)
    timings = resolve_timings(law, reading.clauses, reading.operations, decisions)
    return {
        op.address.section or op.instruction: (op.act, timings[op.id]) for op in reading.operations
    }


def test_the_list_reads_one_scope_per_item_each_naming_its_act() -> None:
    scopes = _scopes_of(LIST, date(2020, 12, 4))
    assert scopes is not None
    assert [(s.part, s.act_name, s.act, s.when) for s in scopes] == [
        ("I", "straffeprosessloven", None, date(2020, 12, 4)),
        ("II", "voldsoffererstatningsloven", None, date(2020, 12, 4)),
        ("III", "straffeloven", None, date(2020, 12, 4)),
        ("IV", "politiregisterloven", None, date(2020, 12, 4)),
    ]
    assert scopes[2].units == tuple(Unit(section=k) for k in ("§27", "§67", "§332", "§337"))
    assert scopes[0].units[6] == Unit(section="§216a")


def test_a_named_section_is_dated_by_the_item_and_the_rest_by_the_remainder() -> None:
    found = _timings(_law((PART_III, "§ 27 oppheves.", "§ 77 oppheves.", *LISTED)))
    act, named = found["§27"]
    assert (act, named.status, named.effective) == (STRL, "dated", date(2020, 12, 4))
    assert named.proofs[-1].quote_sha256 == sha256(LIST.encode()).hexdigest()
    assert named.proofs[-1].refid == "forskrift/2020-12-04-2592"
    _, rest = found["§77"]
    assert (rest.status, rest.effective) == ("dated", date(2021, 1, 1))
    assert rest.proofs[-1].quote_sha256 == sha256(REST.encode()).hexdigest()


def test_without_the_act_s_own_short_title_the_item_stays_unbound() -> None:
    """Review round 4: an item no title verifies unreads the decision, not only its part."""
    found = _timings(_law((PART_III, "§ 27 oppheves.", "§ 77 oppheves.", *LISTED)), titles={})
    for key in ("§27", "§77"):
        assert (found[key][1].status, found[key][1].reason) == ("unresolved", ORPHAN)


def test_a_list_that_names_a_different_act_for_the_part_dates_nothing() -> None:
    other = LIST.replace("endringene i straffeloven § 27", "endringene i straffeprosessloven § 27")
    # review round 4: the same unread decision, whatever titles the replay holds
    for titles in (ALL, OWN, {STRPL: "straffeprosessloven"}, {}):
        found = _timings(_law((PART_III, "§ 27 oppheves.", *LISTED)), f"{other} {REST}", titles)
        assert {(t.status, t.reason) for _, t in found.values()} == {("unresolved", ORPHAN)}


def test_a_part_amending_two_acts_leaves_the_name_ambiguous() -> None:
    two = (PART_III, "§ 27 oppheves.", PART_I, "§ 96 oppheves.")
    found = _timings(_law(two))
    assert found["§27"][0] == STRL
    # review round 2: the known act's item cannot bind, so the whole decision is unread
    assert (found["§27"][1].status, found["§27"][1].reason) == ("unresolved", ORPHAN)
    assert found["§96"][1].reason == ORPHAN


def test_an_item_that_names_no_act_is_outside_the_grammar() -> None:
    unnamed = LIST.replace("endringene i straffeloven § 27", "endringene § 27")
    assert _scopes_of(unnamed, date(2020, 12, 4)) is None
    found = _timings(_law((PART_III, "§ 27 oppheves.")), body=f"{unnamed} {REST}")
    assert found["§27"][1].reason == "partial decision outside the grammar"


def test_an_operation_without_a_section_is_not_placed_by_a_named_item() -> None:
    """``§ 91 første ledd tredje punktum og nytt annet ledd skal lyde:`` (op III:8.0) is
    ``unsupported`` with no section; a named item cannot say whether it reaches it."""
    (op,) = [o for o in interpret(_law((PART_III, "§ 27 oppheves."))).operations if o.part == "III"]
    unaddressed = op.model_copy(update={"kind": "unsupported", "address": op.address.model_copy(
        update={"section": None})})  # fmt: skip
    scope = Scope(part="III", units=(Unit(section="§27"),), act_name="straffeloven", act=STRL,
                  when=date(2020, 12, 4), quote=LIST)  # fmt: skip
    assert scope.reach(op) == "covers"
    assert scope.reach(unaddressed) == "unknown"
    assert scope.model_copy(update={"act": None}).reach(op) == "unknown"
    assert scope.model_copy(update={"part": "II"}).reach(op) == "disjoint"


@pytest.mark.parametrize(
    "sentence",
    [
        LIST.replace("trer i kraft straks", "trer i kraft senere"),  # no date
        LIST.replace(", del II,", " del II,"),  # items not separated
        LIST.replace("§ 337, og del IV", "§ 337 første ledd, og del IV"),  # a ledd is not a section
        "Loven del III, endringene i straffeloven § 27 trer i kraft straks.",  # no comma, verb
        # review of 07de73fd: a tail after the date is never dropped
        f"{NAMED}, trer i kraft 1. mars 2021, med unntak av § 27 annet ledd.",
        f"{NAMED}, trer i kraft 1. mars 2021, unntatt § 27 annet ledd.",
        f"{NAMED}, trer i kraft 1. mars 2021 og 1. juli 2021.",
        f"{NAMED}, trer i kraft straks og 1. juli 2021.",
        f"{NAMED}, trer i kraft 1. mars 2021 for saker som kommer inn etter dette.",
        f"{NAMED}, trer likevel i kraft 1. mars 2021.",
    ],
)
def test_lists_outside_the_shape_are_refused(sentence: str) -> None:
    assert _scopes_of(sentence, date(2020, 12, 4)) is None


def test_the_list_sentence_is_the_pinned_member_s_own() -> None:
    """LIST is the member's full sentence, not an expansion: its digest is the proof's."""
    assert sha256(LIST.encode()).hexdigest() == (
        "dbf8796280542dee2ea0847f7f8c073efff6eae0664546444ee2a71437e3a291"
    )
    assert sha256(REST.encode()).hexdigest() == (
        "dc660b0b44b2565b8431998589e081dcf5840895ca04f52548ab1837237f73b9"
    )


def test_a_single_item_list_reads() -> None:
    sentence = "Loven del III, endringene i straffeloven § 27, trer i kraft 1. mars 2021."
    (scope,) = _scopes_of(sentence, None) or []
    assert (scope.part, scope.act_name, scope.units, scope.when) == (
        "III", "straffeloven", (Unit(section="§27"),), date(2021, 3, 1),
    )  # fmt: skip


def test_existing_shapes_are_unchanged() -> None:
    (delt,) = _scopes_of("Loven del IV trer i kraft 1. juli 2020.", None) or []
    assert (delt.part, delt.act_name, delt.units) == ("IV", None, ())
    (rest,) = _scopes_of(REST, None) or []
    assert (rest.remainder, rest.act_name) == (True, None)
    # the list's opening words, then an act cited by date: still the ``Delt`` sentence, read
    cited = "Loven del I, endringene i lov 6. juni 2014 nr. 19 § 2, trer i kraft 1. juli 2020."
    (part,) = _scopes_of(cited, None) or []
    assert (part.part, part.section, part.act_name, part.when) == (
        "I", "§2", None, date(2020, 7, 1),
    )  # fmt: skip


@pytest.mark.parametrize(
    ("title", "name"),
    [
        ("Lov om straff (straffeloven).", "straffeloven"),
        ("Lov om barnevern (barnevernsloven)", "barnevernsloven"),
        ("Lov om frittståande skolar (friskolelova).", "friskolelova"),
        ("Lov om endringer i straffeloven mv.", None),
        ("Lov om valg (valgloven) mv.", None),  # the parenthesis must close the title
        ("Lov om noe (to ord)", None),  # a short title is one word
    ],
)
def test_short_title_reads_the_title_s_closing_parenthesis(title: str, name: str | None) -> None:
    assert short_title(title) == name


def test_binding_needs_the_declared_name_and_a_single_act_in_the_part() -> None:
    law = _law((PART_III, "§ 27 oppheves."))
    operations = interpret(law).operations
    scope = Scope(part="III", units=(Unit(section="§27"),), act_name="straffeloven",
                  when=date(2020, 12, 4), quote=LIST)  # fmt: skip
    assert bind_names([scope], operations, ALL)[0].act == STRL
    # review round 3: the part amends an act its own title calls otherwise: the decision unreads
    assert bind_names([scope], operations, {**ALL, STRL: "straffelova"}) == []
    # review round 4: any amended act without a known title, and the decision unreads
    assert bind_names([scope], operations, OWN) == []
    assert bind_names([scope], operations, {}) == []
    # #1086: an item naming the act in a part with no operation unreads the decision
    assert bind_names([scope.model_copy(update={"part": "II"})], operations, ALL) == []
    plain = Scope(part="III", when=date(2020, 12, 4), quote=LIST)
    assert bind_names([plain], operations, OWN) == [plain]
    assert {op.act for op in operations if op.part == "I"} == {STRPL}
