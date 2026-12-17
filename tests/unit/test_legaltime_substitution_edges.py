"""Scope handling for substitutions outside a proven amendment block (#1331)."""

from lovspor.legaltime.substitution import outside

INTRO = "I følgende bestemmelse skal ordet «gammel» endres til «ny»:"


def test_outside_preserves_all_payload_entries_in_order() -> None:
    assert outside(INTRO, ("§ 1 første ledd.", "§ 2 annet ledd.")) == (
        ("gammel", "ny"),
        "§ 1 første ledd. § 2 annet ledd.",
    )


def test_outside_rejects_act_citation_in_later_payload_entry() -> None:
    assert (
        outside(
            INTRO,
            ("§ 1 første ledd.", "forskrift 13. oktober 1989 nr. 1044 § 5."),
        )
        is None
    )


def test_outside_uses_inline_scope_instead_of_payload() -> None:
    assert outside(f"{INTRO} § 1.", ("§ 2.",)) == (("gammel", "ny"), "§ 1.")


def test_outside_does_not_name_half_of_a_pair_when_new_terms_are_plural() -> None:
    intro = "I følgende bestemmelse skal «a» endres til henholdsvis «b» og «c»: § 1."
    assert outside(intro, ()) == ((None, None), "§ 1.")


def test_outside_does_not_choose_one_of_two_complete_pairs() -> None:
    intro = "I følgende bestemmelse skal «a» og «b» endres til henholdsvis «c» og «d»: § 1."
    assert outside(intro, ()) == ((None, None), "§ 1.")


def test_outside_requires_a_section_even_when_payload_is_present() -> None:
    assert outside(INTRO, ("overskriften til kapittel II.",)) is None


def test_outside_rejects_act_citation_in_inline_scope_even_with_section_payload() -> None:
    assert outside(f"{INTRO} arbeidsmiljøloven § 1.", ("§ 2.",)) is None
