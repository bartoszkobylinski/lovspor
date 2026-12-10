"""#1200: an oracle that elides text proves nothing about the replay.

Lovdata prints three en dashes where its consolidation leaves announced text out, and
omits a closing "Endringer i andre lover" list without any marker. The verifier used to
read such an oracle as a prefix of the replay and call the section `editorial_omission`,
a PROVEN class. Barnevernsloven § 18-2 (one shown ledd ending in the marker, 56 replayed
ledd) was proven with 55 ledd never compared, and where the replay held no more than the
oracle showed, the reader had dropped the very amendment list the oracle elides
(`document-change` and sibling `defaultP` articles are not ledd). Either way the elided
text is compared by nobody. Such a section is never proven: its shown text is compared,
a disagreement is `text_differs`, and agreement is `unresolved` with the elision named.
"""

import typing
from datetime import date

import pytest

from lovspor.legaltime import run
from lovspor.legaltime.document import Ledd, Provision
from lovspor.legaltime.replay import ProvisionState, ReplayState
from lovspor.legaltime.verify import PROVEN, SectionVerdict, Verdict, Verification, verify
from tests.unit.test_legaltime_baseline import ACT, _act

MARK = "\u2013 \u2013 \u2013"
HEADING = "Endringer i andre lover"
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


def _elided(shown: int, replayed: int) -> str:
    return f"oracle elides text: {shown} shown of {replayed} replayed ledd agree, the rest unread"


def test_barnevernsloven_18_2_shape_is_not_proven() -> None:
    """One shown ledd ending in the marker, 55 replayed ledd after it that nothing reads."""
    result = _verify((f"{INTRO} {MARK}",), (INTRO, *ITEMS), heading=HEADING)
    (section,) = result.sections
    assert (section.verdict, section.detail) == ("unresolved", _elided(1, 56))
    assert section.verdict not in PROVEN
    assert result.counts == {"unresolved": 1}
    assert result.ledd_counts == {"oracle_ledd": 1, "ledd_unresolved": 1}


def test_arveloven_181_shape_the_replay_lacks_the_list_too_is_not_proven() -> None:
    """The reader dropped the amendment list the oracle elides: nobody compared it."""
    section = _section((f"{INTRO} {MARK}",), (INTRO,), heading=HEADING)
    assert (section.verdict, section.detail) == ("unresolved", _elided(1, 1))


@pytest.mark.parametrize("mine", [(INTRO,), (INTRO, *ITEMS[:3])], ids=["intro-only", "tail"])
def test_an_amendment_list_heading_without_a_marker_is_not_proven(mine: tuple[str, ...]) -> None:
    """Lovdata omits the list without a marker; an exact match of the intro proves nothing."""
    section = _section((INTRO,), mine, heading=HEADING)
    assert (section.verdict, section.detail) == ("unresolved", _elided(1, len(mine)))


@pytest.mark.parametrize(
    "heading",
    [
        "Endringar i andre lover",
        "Ikrafttredelse og endringer i andre lover",
        "Endring i andre lover",
    ],
    ids=["nynorsk", "mid-heading", "singular"],
)
def test_every_amendment_heading_form_is_not_proven(heading: str) -> None:
    """Nynorsk and a phrase after other words are amendment headings too, not plain text."""
    oracle = Provision(key="§1", label="§1", heading=heading, ledd=_ledd((INTRO,)))
    mine = ProvisionState(key="§1", label="§1", heading=heading, ledd=_ledd((INTRO,)))
    state = ReplayState(
        act=ACT, at=date(2023, 1, 1), status="replayed", provisions=(mine,),
        applied=(), future=(), pending=(), unresolved=(), act_level_problems=(),
    )  # fmt: skip
    (section,) = verify(state, _act().model_copy(update={"provisions": (oracle,)})).sections
    assert section.verdict == "unresolved"
    assert section.verdict not in PROVEN


def test_an_exact_raw_match_under_an_amendment_heading_is_not_proven() -> None:
    oracle = Provision(key="§1", label="§1", heading=HEADING, ledd=_ledd((INTRO,)))
    mine = ProvisionState(key="§1", label="§1", heading=HEADING, ledd=_ledd((INTRO,)))
    state = ReplayState(
        act=ACT, at=date(2023, 1, 1), status="replayed", provisions=(mine,),
        applied=(), future=(), pending=(), unresolved=(), act_level_problems=(),
    )  # fmt: skip
    (section,) = verify(state, _act().model_copy(update={"provisions": (oracle,)})).sections
    assert section.verdict == "unresolved"


@pytest.mark.parametrize("hidden", ["Endret tekst.", "Opprinnelig tekst.", ""])
def test_a_ledd_behind_the_marker_is_unread_whatever_it_says(hidden: str) -> None:
    section = _section(("Første ledd. " + MARK,), ("Første ledd.", hidden))
    assert (section.verdict, section.detail) == ("unresolved", _elided(1, 2))


def test_list_items_as_ledd_under_the_elision_are_unread() -> None:
    section = _section((f"{INTRO} {MARK}",), (INTRO, "a) en", "b) to", "Fortsettelse."))
    assert (section.verdict, section.detail) == ("unresolved", _elided(1, 4))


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
@pytest.mark.parametrize("tail", [(), ("Skjult.",)], ids=["no-tail", "tail"])
def test_a_marker_anywhere_is_never_proven(shown: tuple[str, ...], tail: tuple[str, ...]) -> None:
    """Agreement on the shown text, marker removed, leaves the elided text unread."""
    mine = (*(" ".join(text.replace(MARK, "").split()) for text in shown), *tail)
    section = _section(shown, mine)
    assert (section.verdict, section.detail) == ("unresolved", _elided(len(shown), len(mine)))


@pytest.mark.parametrize(
    "mine",
    [(f"{INTRO} a) en b) to",), ("Annen innledning:", *ITEMS[:2]), ("En.",)],
    ids=["text-in-the-elided-place", "intro-differs", "fewer-replay-ledd"],
)
def test_a_disagreement_in_the_shown_text_is_still_a_difference(mine: tuple[str, ...]) -> None:
    """Elision never masks what the oracle does show: a real difference stays text_differs."""
    section = _section((f"{INTRO} {MARK}", "To."), mine, heading=HEADING)
    assert section.verdict == "text_differs"


def test_a_whole_ledd_marker_compares_an_empty_ledd_and_differs() -> None:
    assert _section(("En.", MARK), ("En.", "To.", "Tre.")).verdict == "text_differs"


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


@pytest.mark.parametrize(
    "shown,mine,verdict",
    [
        (("En.",), ("En.",), "exact_raw"),
        (("En.",), ("En.", "To."), "text_differs"),
        (("En.", "To."), ("En.",), "text_differs"),
    ],
)
def test_an_oracle_with_no_marker_and_no_amendment_heading_is_compared_as_before(
    shown: tuple[str, ...], mine: tuple[str, ...], verdict: str
) -> None:
    assert _section(shown, mine).verdict == verdict


def test_a_differing_heading_is_a_difference_even_when_elided() -> None:
    oracle = Provision(key="§1", label="§1", heading=HEADING, ledd=_ledd((f"{INTRO} {MARK}",)))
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
    """The elision detail is for an elided oracle only, never for a provision the replay refused."""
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


def test_a_marked_section_without_legal_effect_stays_not_in_force() -> None:
    oracle = Provision(key="§1", label="§1", heading="", ledd=_ledd((f"En. {MARK}",)))
    mine = ProvisionState(
        key="§1", label="§1", heading="", ledd=_ledd(("En.",)), in_force="pending"
    )
    state = ReplayState(
        act=ACT, at=date(2023, 1, 1), status="replayed", provisions=(mine,),
        applied=(), future=(), pending=(), unresolved=(), act_level_problems=(),
    )  # fmt: skip
    (section,) = verify(state, _act().model_copy(update={"provisions": (oracle,)})).sections
    assert section.verdict == "not_in_force"


def test_no_positive_class_is_left_for_an_elided_oracle() -> None:
    """editorial_omission had no complete path left, so it is gone from the vocabulary."""
    assert frozenset({"exact_raw", "exact_normalized"}) == PROVEN
    assert "editorial_omission" not in typing.get_args(Verdict)


def test_the_replay_version_is_bumped_for_the_stricter_verdict() -> None:
    assert run.REPLAY_VERSION == "legaltime-replay-25"
