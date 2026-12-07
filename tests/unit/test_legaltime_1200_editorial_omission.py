"""#1200: an elided oracle proves nothing about the replay text it does not show.

Lovdata prints three en dashes where its consolidation leaves announced text out, and
omits a closing "Endringer i andre lover" list without any marker. The verifier used to
read such an oracle as a prefix of the replay, so barnevernsloven § 18-2 (one shown ledd
ending in the marker, 56 replayed ledd) was `editorial_omission`, a PROVEN class, while
55 of its ledd were never compared. A section is `editorial_omission` only when every
replayed ledd is compared; an elided tail of replay ledd leaves it `unresolved`.
"""

from datetime import date

import pytest

from lovspor.legaltime import run
from lovspor.legaltime.document import Ledd, Provision
from lovspor.legaltime.replay import ProvisionState, ReplayState
from lovspor.legaltime.verify import PROVEN, SectionVerdict, Verification, verify
from tests.unit.test_legaltime_baseline import ACT, _act

MARK = "\u2013 \u2013 \u2013"
INTRO = "Fra den tid loven trer i kraft gjøres følgende endringer i andre lover:"
ITEMS = tuple(f"{n}. Lov nr. {n} endres slik: § {n} skal lyde: Ny tekst {n}." for n in range(1, 56))


def _ledd(texts: tuple[str, ...]) -> tuple[Ledd, ...]:
    return tuple(Ledd(xml=text, text=text) for text in texts)


def _verify(
    shown: tuple[str, ...], mine: tuple[str, ...], heading: str = "", problems: tuple[str, ...] = ()
) -> Verification:
    oracle = Provision(key="§1", label="§1", heading=heading, ledd=_ledd(shown))
    state = ReplayState(
        act=ACT, at=date(2023, 1, 1), status="replayed",
        provisions=(ProvisionState(key="§1", label="§1", heading=heading, ledd=_ledd(mine)),),
        applied=(), future=(), pending=(), unresolved=(), act_level_problems=problems,
    )  # fmt: skip
    return verify(state, _act().model_copy(update={"provisions": (oracle,)}))


def _section(shown: tuple[str, ...], mine: tuple[str, ...], heading: str = "") -> SectionVerdict:
    return _verify(shown, mine, heading).sections[0]


def test_barnevernsloven_18_2_shape_is_not_proven() -> None:
    """One shown ledd ending in the marker, 55 replayed ledd after it that nothing reads."""
    result = _verify((f"{INTRO} {MARK}",), (INTRO, *ITEMS), heading="Endringer i andre lover")
    (section,) = result.sections
    assert section.verdict == "unresolved"
    assert section.verdict not in PROVEN
    assert section.detail == "oracle elides replay ledd 2 to 56: not compared"
    assert result.counts == {"unresolved": 1}
    assert result.ledd_counts == {"oracle_ledd": 1, "ledd_unresolved": 1}


def test_unmarked_amendment_list_heading_with_a_replay_tail_is_not_proven() -> None:
    section = _section((INTRO,), (INTRO, *ITEMS[:3]), heading="Endringer i andre lover")
    assert (section.verdict, section.detail) == (
        "unresolved", "oracle elides replay ledd 2 to 4: not compared",
    )  # fmt: skip


@pytest.mark.parametrize("hidden", ["Endret tekst.", "Opprinnelig tekst.", ""])
def test_a_ledd_behind_the_marker_is_unread_whatever_it_says(hidden: str) -> None:
    """The verdict cannot depend on text the oracle never shows, so it cannot be proof."""
    section = _section(("Første ledd. " + MARK,), ("Første ledd.", hidden))
    assert section.verdict == "unresolved"
    assert section.detail == "oracle elides replay ledd 2 to 2: not compared"


def test_list_items_as_ledd_under_the_elision_are_unread() -> None:
    section = _section((f"{INTRO} {MARK}",), (INTRO, "a) en", "b) to", "Fortsettelse."))
    assert section.verdict == "unresolved"
    assert section.detail == "oracle elides replay ledd 2 to 4: not compared"


def test_list_items_inside_the_shown_ledd_are_compared_and_differ() -> None:
    section = _section((f"{INTRO} {MARK}",), (f"{INTRO} a) en b) to",))
    assert (section.verdict, section.detail) == ("text_differs", "ledd 1 differ")


@pytest.mark.parametrize(
    "shown",
    [
        (f"{MARK} En.", "To."),
        (f"En. {MARK} To.", "Tre."),
        (f"En. {MARK}", "To."),
        (f"En. {MARK}", f"To. {MARK}"),
        (f"En. {MARK} {MARK}", "To."),
        (f"En. {MARK} ", f" {MARK} To."),
    ],
    ids=["start", "middle", "end", "two-ledd", "two-in-one", "padded"],
)
def test_marker_over_text_the_replay_lacks_too_stays_editorial(shown: tuple[str, ...]) -> None:
    """Every replayed ledd is compared: the shown text, marker removed, is the whole replay."""
    mine = tuple(" ".join(text.replace(MARK, "").split()) for text in shown)
    section = _section(shown, mine)
    assert (section.verdict, section.detail) == ("editorial_omission", "")
    assert section.verdict in PROVEN


@pytest.mark.parametrize(
    "shown",
    [(f"{MARK} En.",), (f"En. {MARK} To.",), (f"En. {MARK}",), (f"En. {MARK}", f"To. {MARK}")],
    ids=["start", "middle", "end", "two-ledd"],
)
def test_marker_anywhere_with_an_unread_replay_tail_is_not_proven(shown: tuple[str, ...]) -> None:
    mine = tuple(" ".join(text.replace(MARK, "").split()) for text in shown)
    section = _section(shown, (*mine, "Skjult."))
    assert section.verdict == "unresolved"
    assert (
        section.detail
        == f"oracle elides replay ledd {len(shown) + 1} to {len(shown) + 1}: not compared"
    )


def test_a_whole_ledd_marker_compares_an_empty_ledd_and_differs() -> None:
    section = _section(("En.", MARK), ("En.", "To.", "Tre."))
    assert section.verdict == "text_differs"


@pytest.mark.parametrize(
    "variant",
    [
        "\u2013  \u2013  \u2013",
        "\u2013\u00a0\u2013\u00a0\u2013",
        "- - -",
        "\u2014 \u2014 \u2014",
        "\u2013\u2013\u2013",
    ],
    ids=["double-space", "nbsp", "hyphens", "em-dashes", "unspaced"],
)
def test_a_marker_variant_is_not_the_marker(variant: str) -> None:
    """Only Lovdata's exact marker elides; anything else is compared as text and differs."""
    assert _section((f"En. {variant}",), ("En.",)).verdict == "text_differs"
    assert _section((f"En. {variant}",), ("En.", "To.")).verdict == "text_differs"


def test_no_marker_and_no_amendment_heading_is_a_plain_difference() -> None:
    section = _section(("En.",), ("En.", "To."))
    assert (section.verdict, section.detail) == ("text_differs", "ledd count 2 vs 1")


@pytest.mark.parametrize(
    "shown,heading",
    [
        ((f"En annen innledning: {MARK}",), "Endringer i andre lover"),
        (("Annen.",), "Endringer i andre lover"),
    ],
    ids=["marker", "heading"],
)
def test_a_shown_text_that_disagrees_is_a_difference_not_an_elision(
    shown: tuple[str, ...], heading: str
) -> None:
    """Elision never masks a disagreement in what the oracle does show."""
    section = _section(shown, (INTRO, *ITEMS[:2]), heading=heading)
    assert section.verdict == "text_differs"


def test_a_differing_heading_is_a_difference_even_when_elided() -> None:
    oracle = Provision(
        key="§1", label="§1", heading="Endringer i andre lover", ledd=_ledd((f"{INTRO} {MARK}",))
    )
    mine = ProvisionState(key="§1", label="§1", heading="Annet", ledd=_ledd((INTRO, ITEMS[0])))
    state = ReplayState(
        act=ACT, at=date(2023, 1, 1), status="replayed", provisions=(mine,),
        applied=(), future=(), pending=(), unresolved=(), act_level_problems=(),
    )  # fmt: skip
    result = verify(state, _act().model_copy(update={"provisions": (oracle,)}))
    assert result.sections[0].verdict == "text_differs"


def test_an_elided_section_under_the_blanket_counts_unresolved_before_and_after() -> None:
    result = _verify((f"{INTRO} {MARK}",), (INTRO, ITEMS[0]), problems=("unknown target",))
    assert result.counts_before_blanket == {"unresolved": 1}
    assert result.counts == {"unresolved": 1}
    assert "unknown target" in result.sections[0].detail


def test_a_replay_unresolved_provision_keeps_its_own_difference_detail() -> None:
    """The elision detail is for an elided tail only, never for a provision the replay refused."""
    oracle = Provision(key="§1", label="§1", heading="", ledd=_ledd((f"En. {MARK}",)))
    mine = ProvisionState(
        key="§1", label="§1", heading="", ledd=_ledd(("En.", "To.")), status="unresolved"
    )
    state = ReplayState(
        act=ACT, at=date(2023, 1, 1), status="replayed", provisions=(mine,),
        applied=(), future=(), pending=(), unresolved=(), act_level_problems=(),
    )  # fmt: skip
    (section,) = verify(state, _act().model_copy(update={"provisions": (oracle,)})).sections
    assert (section.verdict, section.detail) == ("unresolved", "ledd count 2 vs 1")


def test_the_replay_version_is_bumped_for_the_stricter_verdict() -> None:
    assert run.REPLAY_VERSION == "legaltime-replay-19"
