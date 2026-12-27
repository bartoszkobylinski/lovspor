"""#1196 Stage B: the independent review's findings, each as a failing case first.

B1-B4 and S1-S6 of the review of 758e60f9. Each was reproduced on that commit: the substitution
was applied, or reported at a level, the Addendum does not allow.
"""

from lovspor.legaltime import run
from tests.unit.test_legaltime_893_nested_timing import _future, _p
from tests.unit.test_legaltime_1196_stage_b_decide import (
    AFTER,
    NESTED,
    OWN,
    PLAIN,
    _act_level,
    _amender,
    _art,
    _baseline,
    _evidence,
    _later_unit,
    _op_id,
    _problems,
    _replacing,
    _state,
    _text,
)

SECTION_SCOPED = "Ordet «friskolelova» skal endres til «skulelova» i § 1."


def _refused_on(key: str, *amenders: object, articles: tuple[str, ...] = PLAIN) -> None:
    evidence = _evidence(_baseline(*articles), *amenders)  # type: ignore[arg-type]
    op = _op_id(evidence)
    state = _state(evidence)
    assert op not in state.applied
    assert any(p.startswith(op) for p in _problems(state, key)) or _act_level(state, op)


def test_b1_a_simultaneous_section_scoped_substitution_reaches_its_listed_sections() -> None:
    """Sorted after O in the replay (a later sequence), so only rule 3a can stop O."""
    filler = [node for _ in range(8) for node in (_p("§ 2 skal lyde:"), _future("§2", "", "Anna."))]
    same = _amender(2, "2022-06-15", "2022-06-10 11:50", _p(OWN), *filler, _p(SECTION_SCOPED))
    _refused_on("§1", same)


def test_b2_a_retroactive_section_scoped_substitution_is_a_ground() -> None:
    retro = _amender(2, "2022-06-01", "2022-06-20 12:00", _p(OWN), _p(SECTION_SCOPED))
    _refused_on("§1", retro, articles=(*PLAIN, _art("§4", "Om friskolelova.")))


def test_b3_a_simultaneous_operation_of_unknown_target_is_act_level() -> None:
    loose = _p("Kapittel 9 skal oppheves i sin heilskap og meir.")
    same = _amender(2, "2022-06-15", "2022-06-10 11:50", _p(OWN), loose)
    evidence = _evidence(_baseline(*PLAIN), same)
    op = _op_id(evidence)
    state = _state(evidence)
    assert op not in state.applied and _act_level(state, op)


def test_b4_payload_ledd_after_a_nested_instruction_are_never_substituted() -> None:
    host = _art(
        "§5",
        "Fra den tid loven trer i kraft gjøres følgende endringer i andre lover:",
        inner=(
            '<article class="defaultP">1. I lov 8. april 1981 nr. 7 om barn og foreldre gjøres'
            " følgende endringer:</article>"
            '<article class="defaultP">§ 55 første ledd tredje punktum skal lyde:</article>'
            '<article class="legalP">Elevar i skular etter friskolelova skal høyrast.</article>'
        ),
    )
    _refused_on("§5", articles=(*PLAIN, host))


def test_s1_an_occurrence_inside_a_quotation_holding_a_quotation_is_a_ground() -> None:
    quoted = _art("§1", "Ordet «a «b» etter friskolelova» gjeld.")
    _refused_on("§1", articles=(quoted, _art("§2", "Anna.")))


def test_s1_a_quotation_open_across_ledd_is_a_ground() -> None:
    quoted = _art("§1", "Ordet «a etter friskolelova", "og meir» gjeld.")
    _refused_on("§1", articles=(quoted, _art("§2", "Anna.")))


def test_s2_rule_8_is_read_on_the_state_before_the_operation() -> None:
    intro = "Fra den tid loven trer i kraft gjøres følgende endringer i andre lover:"
    host = _art("§5", intro, inner=NESTED)
    earlier = _replacing(2, "2022-06-01", "2022-05-20 12:00", "Anna tekst.", "§1")
    evidence = _evidence(_baseline(*PLAIN, host), earlier)
    problems = _act_level(_state(evidence), _op_id(evidence))
    assert problems and "rule 8" in problems[0]


def test_s2_a_payload_an_amendment_brings_in_is_nested_too() -> None:
    text = "I lov 8. april 1981 nr. 7 gjøres følgende endringer: elevar etter friskolelova."
    earlier = _replacing(2, "2022-06-01", "2022-05-20 12:00", text, "§2")
    _refused_on("§2", earlier)


def test_s4_a_member_whose_operation_is_withheld_is_reconciled_too() -> None:
    note = '<article class="changesToParent">friskolelova</article>'
    earlier = _replacing(2, "2022-06-01", "2022-05-20 12:00", f"Anna.{note}")
    evidence = _later_unit("Loven § 2 trer i kraft 1. juli 2024.", earlier, text="Anna.")
    op = _op_id(evidence)
    state = _state(evidence)
    assert op not in state.applied and op not in state.withheld
    assert _act_level(state, op)


def test_s5_a_self_repealing_sentence_anywhere_is_rule_7() -> None:
    sunset = _art("§9", "Denne lova gjeld mellombels. Loven her oppheves 1. januar 2030.")
    evidence = _evidence(_baseline(*PLAIN, sunset))
    problems = _act_level(_state(evidence), _op_id(evidence))
    assert problems and "rule 7" in problems[0]


def test_s6_the_report_says_what_the_replay_did() -> None:
    evidence = _evidence(_baseline(*PLAIN))
    (applied,) = run.build_report(evidence, [AFTER], None, [])["states"][0]["actwide"]
    assert applied["replayed"] == "applied"
    held = _later_unit("Loven § 2 trer i kraft 1. juli 2024.")
    (withheld,) = run.build_report(held, [AFTER], None, [])["states"][0]["actwide"]
    assert withheld["replayed"] == "withheld" and withheld["replacements"] == []
    assert _text(_state(held), "§1") == "Elevar i skular etter friskolelova."


# --- second round (review of 0bccd579) ---------------------------------------------------------


def test_r1_a_host_is_known_by_any_amendment_intro_not_a_phrase_list() -> None:
    host = _art(
        "§5",
        "I lov 8. april 1981 nr. 7 om barn og foreldre vert det gjort følgjande endringar:",
        "§ 55 tredje punktum skal no lyde:",
        "Elevar i skular etter friskolelova skal høyrast.",
    )
    _refused_on("§5", articles=(*PLAIN, host))


def test_r2_a_permanent_act_saying_where_it_applies_is_not_temporary() -> None:
    evidence = _evidence(_baseline(*PLAIN, _art("§9", "Loven gjelder til sjøs og på land.")))
    assert _op_id(evidence) in _state(evidence).applied
