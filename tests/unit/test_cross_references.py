"""The references of one section: a link is checked where it points, a bare ``§`` is never denied.

The renderer keeps Lovdata's references as links, ``[§ 5-2](lov/1969-06-13-26/§5-2)``.
The target names the act and the section, while the words around the link name the act
by its date or title, seldom by the address this server uses. Found on åndsverkloven
§ 81 (#1034): its reference to skadeserstatningsloven § 5-2 was handed on as
``§ 5-2 not found in 'åndsverkloven'``, a denial of a true citation.

What has no link is often about something else than the act it stands in: an earlier number
(``tidligere § 20`` in atomenergiloven § 19), or a section of an act named in words
(``regnskapsloven § 2-7``). Such a ``§`` is never confirmed in the act it stands in.

The acts are invented; only their names and numbers are real.
"""

import time
from pathlib import Path
from typing import Any

import pytest

from lovspor.mcp import CorpusReader
from tests.unit.test_mcp import _record, _seed_corpus
from tests.unit.test_mcp_recorded_at import _commit_all, _doc, _manifest, _run_git
from tests.unit.test_mcp_recorded_at import _record as _dated_record

OWN = "åndsverkloven"
SKL = "skadeserstatningsloven-skl"
STRL = "straffeloven-strl"
STRPL = "straffeprosessloven-strpl"
WASTE = "avfallsforskriften"
REGULATION = "nyforskriften"

ACTS: dict[str, tuple[str, list[str]]] = {
    "nl-20180615-040": (OWN, ["3", "7", "14", "43 a"]),
    "nl-19690613-026": (SKL, ["5-2", "5A-2"]),
    "nl-20050520-028": (STRL, ["251", "254"]),
    "nl-19810522-025": (STRPL, ["216", "216 e", "216 i"]),
    "nl-18140517-000": ("grunnloven", ["100"]),
    "sf-20040601-0930": (WASTE, ["18-3", "18-3-17"]),
    "sf-20260911-1775": (REGULATION, ["2", "3", "7", "14", "20 i"]),
}
DATASETS = {"nl": "gjeldende-lover", "sf": "gjeldende-sentrale-forskrifter"}
NO_LINK = "the text has no link that says which act it means"
EARLIER = "the text calls this an earlier number, not a section of today"


def _sections(section_ids: list[str]) -> str:
    return "".join(f"### § {section_id}. Regel\n\nTekst.\n\n" for section_id in section_ids)


def _references(root: Path, text: str, own: str = OWN) -> list[dict[str, Any]]:
    """The references of § 1 with this text; the law and the regulation have § 3, § 7 and § 14."""
    bodies = {slug: _sections(section_ids) for slug, section_ids in ACTS.values()}
    bodies[own] = f"### § 1. Formål\n\n{text}\n\n{bodies[own]}"
    records = {
        doc_id: _record(slug=slug, title=slug, source_dataset=DATASETS[doc_id[:2]])
        for doc_id, (slug, _ids) in ACTS.items()
    }
    _seed_corpus(root, records, body_for=bodies)
    references = CorpusReader(root).get_section(own, "1")["cross_references"]
    assert isinstance(references, list)
    return references


def _found(text: str, slug: str, section_id: str) -> dict[str, Any]:
    return {
        "text": text,
        "target_slug": slug,
        "target_section_id": section_id,
        "valid": True,
        "reason": None,
    }


def _open(text: str, section_id: str, reason: str) -> dict[str, Any]:
    """Neither confirmed nor denied, and no act named."""
    return {
        "text": text,
        "target_slug": None,
        "target_section_id": section_id,
        "valid": None,
        "reason": reason,
    }


def _another(words: str) -> str:
    return f"the text names another act beside it, {words!r}, so it was not looked up"


def _not_here(act: str) -> str:
    return (
        f"the link names {act}, and no current document can be looked up for it in this "
        "corpus state, so its sections cannot be checked here"
    )


# --- a link to a section ---


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Ansvar kan lempes etter [lov 13. juni 1969 nr. 26](lov/1969-06-13-26) om "
            "skadeserstatning [§ 5-2](lov/1969-06-13-26/§5-2).",
            [_found("§ 5-2", SKL, "5-2")],
        ),
        ("Bruk som nevnt i [§ 3](lov/2018-06-15-40/§3) tredje ledd.", [_found("§ 3", OWN, "3")]),
        # The second number has no § of its own; both are sections of the penal code.
        (
            "[straffeloven (2005) §§ 251](lov/2005-05-20-28/§251), [254](lov/2005-05-20-28/§254)",
            [_found("straffeloven (2005) §§ 251", STRL, "251"), _found("254", STRL, "254")],
        ),
        # Read whole: neither § 216 nor § 18-3, which these acts also have.
        ("[§ 216 e](lov/1981-05-22-25/§216e)", [_found("§ 216 e", STRPL, "216e")]),
        ("[§ 18-3-17](forskrift/2004-06-01-930/§18-3-17)", [_found("§ 18-3-17", WASTE, "18-3-17")]),
        # The act writes § 5A-2, the text § 5 A-2, and the target goes on after the section.
        ("[§ 5 A-2](lov/1969-06-13-26/§5A-2/ledd/1/bokstav/a)", [_found("§ 5 A-2", SKL, "5a-2")]),
        ("[tredje ledd](lov/2018-06-15-40/§3/ledd/3)", [_found("tredje ledd", OWN, "3")]),
        ("[lova[^1] §§ 5-2](lov/1969-06-13-26/§5-2)", [_found("lova[^1] §§ 5-2", SKL, "5-2")]),
        # An address beside the link has no say in where the link points.
        ("(ikke straffeloven-strl) [§ 3](lov/2018-06-15-40/§3)", [_found("§ 3", OWN, "3")]),
    ],
)
def test_a_link_to_a_section_is_checked_where_it_points(
    tmp_path: Path, text: str, expected: list[dict[str, Any]]
) -> None:
    assert _references(tmp_path, text) == expected


@pytest.mark.parametrize(
    ("act", "slug", "section_id"),
    [
        ("lov/1969-06-13-26", SKL, "5-2"),
        ("lov/1814-05-17", "grunnloven", "100"),
        ("forskrift/2004-06-01-930", WASTE, "18-3"),
        ("forskrift/2026-09-11-1775", "nyforskriften", "2"),
    ],
)
def test_the_date_and_number_in_a_link_name_the_document(
    tmp_path: Path, act: str, slug: str, section_id: str
) -> None:
    assert _references(tmp_path, f"[x]({act}/§{section_id})") == [_found("x", slug, section_id)]


BOKMAAL, NYNORSK = "grunnloven-bokmål-grl", "grunnlova-nynorsk-grl"


@pytest.mark.parametrize(
    "text",
    [
        "[§ 6](lov/1814-05-17/§6)",
        "[Grunnlova § 6](lov/1814-05-17)",
        "[Grunnlova](lov/1814-05-17) § 6",
        "§ 6 i [Grunnlova](lov/1814-05-17)",
    ],
)
@pytest.mark.parametrize(("own", "slug"), [(BOKMAAL, BOKMAAL), (NYNORSK, NYNORSK), (STRL, BOKMAAL)])
def test_each_text_of_the_constitution_links_to_itself(
    tmp_path: Path, text: str, own: str, slug: str
) -> None:
    """The two texts share a date, so § 41 of the Nynorsk text was answered for the Bokmål one.
    From another act the link stays with the document of its date and number."""
    acts = {"nl-18140517-000": BOKMAAL, "nl-18140517-000-nn": NYNORSK, "nl-20050520-028": STRL}
    records = {doc_id: _record(slug=act, title=act) for doc_id, act in acts.items()}
    body = f"### § 1. Regel\n\n{text}\n\n### § 6. Regel\n\nTekst.\n"
    _seed_corpus(tmp_path, records, body_for=dict.fromkeys(acts.values(), body))

    (reference,) = CorpusReader(tmp_path).get_section(own, "1")["cross_references"]

    assert (reference["target_slug"], reference["target_section_id"]) == (slug, "6")
    assert reference["valid"] is True


def test_a_section_the_linked_act_does_not_have_is_denied(tmp_path: Path) -> None:
    """The link leaves no doubt about the act, so here ``false`` is a fact."""
    assert _references(tmp_path, "[§ 5-9](lov/1969-06-13-26/§5-9)") == [
        {
            "text": "§ 5-9",
            "target_slug": SKL,
            "target_section_id": "5-9",
            "valid": False,
            "reason": f"§ 5-9 not found in '{SKL}'",
        }
    ]


@pytest.mark.parametrize(
    "heading",
    [
        "§ y-z. Uleselig overskrift",
        # The number of § 6-13 in the regulation that satsforskriften § 2 refers to.
        "[§ 5-9](forskrift/1999-11-22-1160/§6-13). Opphold utenfor hjemmet",
        # As § 14 c stands in the sanctions regulation on Ukraine: without its sign.
        "5-9a. Opphold utenfor hjemmet",
    ],
)
def test_a_linked_act_with_a_heading_nobody_can_read_is_not_denied(
    tmp_path: Path, heading: str
) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-20180615-040": _record(slug=OWN, title=OWN),
            "nl-19690613-026": _record(slug=SKL, title=SKL),
        },
        body_for={
            OWN: "### § 1. Formål\n\n[§ 5-9](lov/1969-06-13-26/§5-9)\n",
            SKL: f"### {heading}\n\nTekst.\n",
        },
    )

    [reference] = CorpusReader(tmp_path).get_section(OWN, "1")["cross_references"]

    assert (reference["target_slug"], reference["valid"]) == (SKL, None)
    assert "that index is incomplete" in reference["reason"]


def test_a_link_to_an_act_that_is_not_current_here_is_left_open(tmp_path: Path) -> None:
    assert _references(tmp_path, "[§ 4](lov/1903-06-09-7/§4)") == [
        _open("§ 4", "4", _not_here("lov/1903-06-09-7"))
    ]


def test_the_same_section_of_two_such_acts_is_two_references(tmp_path: Path) -> None:
    text = (
        "[§ 4](lov/1903-06-09-7/§4), [§ 4](lov/1902-05-22-10/§4) og "
        "[fjerde paragraf](lov/1903-06-09-7/§4)"
    )

    assert _references(tmp_path, text) == [
        _open("§ 4", "4", _not_here("lov/1903-06-09-7")),
        _open("§ 4", "4", _not_here("lov/1902-05-22-10")),
    ]


def test_a_link_to_one_of_two_documents_that_share_an_address_is_left_open(tmp_path: Path) -> None:
    """``bergverksordning-for-svalbard`` names two current documents, so neither is served."""
    _seed_corpus(
        tmp_path,
        {
            "nl-20180615-040": _record(slug=OWN, title=OWN),
            "nl-19250807-000": _record(slug="bergverksordning", title="Bergverksordning"),
            "nl-19250807-001": _record(slug="bergverksordning", title="Bergverksordning"),
        },
        body_for={
            OWN: "### § 1. Formål\n\n[§ 2](lov/1925-08-07/§2)\n",
            "bergverksordning": _sections(["2"]),
        },
    )

    references = CorpusReader(tmp_path).get_section(OWN, "1")["cross_references"]

    assert references == [_open("§ 2", "2", _not_here("lov/1925-08-07"))]


@pytest.mark.parametrize(
    "text",
    [
        "[loven](lov/1969-06-13-26)",
        "[kapittel 5](lov/1969-06-13-26/kap5)",
        # Which act this § belongs to is said in words; the link is to the regulation.
        "[forskrift om nydyrking etter jordlova § 3](forskrift/1997-05-02-423)",
        "[forskrift 2. juni 1960 nr. 1 etter jordlovas § 3 om inngrep](forskrift/1960-06-02-1)",
        "[forskrift om delegering av myndighet etter § 3 i jordlova](forskrift/1987-10-02-776)",
        "[tidligere versjon av § 3](HIST/lov/1984-06-08-59-20240408/§3)",
        "[rundskrivet til § 3](https://example.org/rundskriv)",
        "[forskriften](forskrift/2001-12-14-1412/§)",
    ],
)
def test_a_link_that_names_no_section_of_an_act_is_no_reference(tmp_path: Path, text: str) -> None:
    assert _references(tmp_path, f"Se {text}.") == []


# --- a § in the text of a link whose target names no section ---


@pytest.mark.parametrize(
    ("link", "written", "slug", "section_id"),
    [
        ("[skadeserstatningslova § 5-2](lov/1969-06-13-26)", "§ 5-2", SKL, "5-2"),
        ("[§ 5-2 første ledd](lov/1969-06-13-26/a5)", "§ 5-2", SKL, "5-2"),
        ("[§§ 5A-2](lov/1969-06-13-26/5A-2)", "§ 5A-2", SKL, "5a-2"),
        ("[§ 3](lov/2018-06-15-40)", "§ 3", OWN, "3"),
        (
            "[forskrift 1. juni 2004 nr. 930 § 18-3](forskrift/2004-06-01-930/KAPITTEL_18)",
            "§ 18-3",
            WASTE,
            "18-3",
        ),
        ("[Forskrift om avfall § 18-3](forskrift/2004-06-01-930)", "§ 18-3", WASTE, "18-3"),
    ],
)
def test_a_section_in_the_text_of_a_link_to_its_act_is_looked_up_there(
    tmp_path: Path, link: str, written: str, slug: str, section_id: str
) -> None:
    assert _references(tmp_path, f"Se {link}.") == [_found(written, slug, section_id)]


@pytest.mark.parametrize(
    ("text", "written", "section_id", "reason"),
    [
        ("(tidligere [§ 3](lov/2018-06-15-40))", "§ 3", "3", EARLIER),
        (
            "Se [§ 9](lov/1969-06-13-26) a-2.",
            "§ 9",
            "9",
            f"the link names '{SKL}', and § 9 is not in that act",
        ),
        (
            "Se [§ 9](lov/2018-06-15-40).",
            "§ 9",
            "9",
            f"the link names '{OWN}', and § 9 is not in that act",
        ),
        (
            "Se [forskrift om verksteder § 3](forskrift/2009-05-13-589).",
            "§ 3",
            "3",
            _another("forskrift/2009-05-13-589"),
        ),
        # The date in the target is written without its hyphens.
        (
            "Se [§ 3](forskrift/20261218-2981/§3).",
            "§ 3",
            "3",
            "the link names no act that can be read",
        ),
    ],
)
def test_a_section_in_the_text_of_a_link_that_cannot_be_shown_is_left_open(
    tmp_path: Path, text: str, written: str, section_id: str, reason: str
) -> None:
    assert _references(tmp_path, text) == [_open(written, section_id, reason)]


def test_a_list_goes_on_in_the_act_whose_link_begins_it(tmp_path: Path) -> None:
    text = "Se [skadeserstatningslova § 5-2](lov/1969-06-13-26) og § 5A-2."

    assert _references(tmp_path, text) == [
        _found("§ 5-2", SKL, "5-2"),
        _found("§ 5A-2", SKL, "5a-2"),
    ]


def test_a_list_after_a_section_of_another_act_than_the_linked_one_is_not_looked_up(
    tmp_path: Path,
) -> None:
    """Both are sections of the law; the link is to the regulation made under it."""
    text = "Se [forskrift etter jordlova § 3](forskrift/2004-06-01-930) og § 18-3."

    assert _references(tmp_path, text) == [
        _open("§ 18-3", "18-3", _another("forskrift/2004-06-01-930"))
    ]


# --- a § outside links ---


@pytest.mark.parametrize(
    ("text", "written", "slug", "section_id"),
    [
        ("Se § 3 første ledd.", "§ 3", OWN, "3"),
        ("Se § 43 a første ledd.", "§ 43 a", OWN, "43a"),
        ("Etter § 3 i andre tilfeller gjelder dette.", "§ 3", OWN, "3"),
        # Right before the name of the act the "i" is the preposition, though § 216 i exists.
        ("Etter § 216 i straffeprosessloven-strpl.", "§ 216", STRPL, "216"),
        ("Etter § 5-2 i lov skadeserstatningsloven-skl.", "§ 5-2", SKL, "5-2"),
        ("Etter Straffeloven-strl § 251.", "§ 251", STRL, "251"),
        # The act beside the § wins over a longer address further away.
        ("Som skadeserstatningsloven-skl og grunnloven § 100.", "§ 100", "grunnloven", "100"),
        ("Se § 14.3.", "§ 14", OWN, "14"),
        ("Se § 18-3-17 i avfallsforskriften.", "§ 18-3-17", WASTE, "18-3-17"),
        ("Se [straffeloven-strl](lov/2005-05-20-28) § 251.", "§ 251", STRL, "251"),
    ],
)
def test_a_section_sign_in_the_text_is_confirmed_in_the_act_near_it(
    tmp_path: Path, text: str, written: str, slug: str, section_id: str
) -> None:
    assert _references(tmp_path, text) == [_found(written, slug, section_id)]


@pytest.mark.parametrize(
    ("text", "written", "section_id", "looked_in"),
    [
        ("Etter § 5-2 i slike saker.", "§ 5-2", "5-2", OWN),
        ("Etter § 9 i skadeserstatningsloven-skl.", "§ 9", "9", SKL),
        # § 43 a exists, § 3 exists; neither is what was cited.
        ("Se § 43 b.", "§ 43 b", "43b", OWN),
        ("Se § 3 a.", "§ 3 a", "3a", OWN),
        ("Se § 9.3.", "§ 9", "9", OWN),
        ("Se §§ 3-7.", "§ 3-7", "3-7", OWN),
    ],
)
def test_a_section_sign_that_fits_no_act_is_left_open_never_denied(
    tmp_path: Path, text: str, written: str, section_id: str, looked_in: str
) -> None:
    reason = f"{NO_LINK}, and § {section_id} is not in '{looked_in}'"
    assert _references(tmp_path, text) == [_open(written, section_id, reason)]


def test_a_number_that_cannot_be_a_section_is_no_reference(tmp_path: Path) -> None:
    assert _references(tmp_path, "Se § 3ø og § x.") == []


# --- links and bare signs together ---


@pytest.mark.parametrize(
    "text",
    [
        "Etter straffeloven-strl. Se [x](lov/2018-06-15-40/§3) og § 7.",
        "[straffeloven-strl § 251](lov/2005-05-20-28/§251) gjelder ikke, men § 7",
        "§ 7 og [straffeloven-strl om vold](lov/2005-05-20-28/§251)",
        "§ 7 og [vedtak etter straffeloven-strl § 251](forskrift/1997-05-02-423)",
    ],
)
def test_a_link_with_a_section_ends_the_words_that_count_for_its_neighbour(
    tmp_path: Path, text: str
) -> None:
    assert _found("§ 7", OWN, "7") in _references(tmp_path, text)


def test_the_references_stand_in_the_order_of_the_text(tmp_path: Path) -> None:
    text = (
        "Se § 7. Når [§ 5-2](lov/1969-06-13-26/§5-2) er brukt, "
        "gjelder § 3 og [§ 14](lov/2018-06-15-40/§14)."
    )

    assert _references(tmp_path, text) == [
        _found("§ 7", OWN, "7"),
        _found("§ 5-2", SKL, "5-2"),
        _found("§ 3", OWN, "3"),
        _found("§ 14", OWN, "14"),
    ]


def test_one_section_is_listed_once_as_it_is_first_written(tmp_path: Path) -> None:
    text = "[§ 3](lov/2018-06-15-40/§3), § 3 og [første ledd](lov/2018-06-15-40/§3/ledd/1)"

    assert _references(tmp_path, text) == [_found("§ 3", OWN, "3")]


def test_a_missing_section_is_left_open_without_a_link_and_denied_with_one(tmp_path: Path) -> None:
    """The uncertain answer does not hide the certain one."""
    first, second = _references(tmp_path, "§ 99 og [§ 99](lov/2018-06-15-40/§99)")

    assert first == _open("§ 99", "99", f"{NO_LINK}, and § 99 is not in '{OWN}'")
    assert (second["target_slug"], second["valid"]) == (OWN, False)


# --- a number the text calls an earlier one ---


@pytest.mark.parametrize(
    ("text", "numbers"),
    [
        ("> Endret ved lov 20 des 2018 nr. 117 (i kraft 1 jan 2019, tidligere § 3).", ["3"]),
        ("> Endra ved lov 20 des 2018 nr. 117, tidlegare § 3.", ["3"]),
        ("(tidl. § 3)", ["3"]),
        ("\u2013 tidl § 3 (se noten)", ["3"]),
        ("den dagjeldende § 3", ["3"]),
        ("(i kraft 1 juli 2025, tidligere til § 3)", ["3"]),
        ("(i kraft 1 des 2003, tidligere del av § 3)", ["3"]),
        ("(tidligere § 3 og § 7)", ["3", "7"]),
        ("(tidligere § 3, § 7 og § 14)", ["3", "7", "14"]),
        ("(tidligere § 3 første ledd nr. 2 bokstav a, jf. § 7)", ["3", "7"]),
        # The second number has no § of its own and is not read.
        ("(tidligere §§ 3 til 7)", ["3"]),
        ("(tidligere §§ 9)", ["9"]),
        # The "i" that follows is never part of such a number in the corpus.
        ("Loven trådte ifølge tidligere § 3 i kraft straks.", ["3"]),
    ],
)
def test_an_earlier_number_is_never_confirmed(
    tmp_path: Path, text: str, numbers: list[str]
) -> None:
    assert _references(tmp_path, text) == [_open(f"§ {n}", n, EARLIER) for n in numbers]


@pytest.mark.parametrize(
    "text",
    [
        "(tidligere § 3 og ny § 7)",
        "(tidligere § 3, nå § 7)",
        "Endret paragrafnummer fra § 3 til § 7.",
        "Endra frå § 3 til § 7.",
        "(tidligere § 3). Se § 7.",
    ],
)
def test_the_present_number_beside_an_earlier_one_is_still_confirmed(
    tmp_path: Path, text: str
) -> None:
    assert _references(tmp_path, text) == [_open("§ 3", "3", EARLIER), _found("§ 7", OWN, "7")]


@pytest.mark.parametrize(
    ("text", "earlier_first"),
    [
        ("Etter § 3 gjelder dette.\n\n> Endret ved lov 1 juni 2020 (tidligere § 3).", False),
        ("(tidligere § 3). Etter § 3 gjelder dette, jf. § 3.", True),
    ],
)
def test_an_earlier_number_and_the_same_number_of_today_are_two_references(
    tmp_path: Path, text: str, earlier_first: bool
) -> None:
    both = [_open("§ 3", "3", EARLIER), _found("§ 3", OWN, "3")]

    assert _references(tmp_path, text) == (both if earlier_first else both[::-1])


@pytest.mark.parametrize(
    "text",
    [
        "Som tidligere nevnt i § 7 gjelder dette.",
        "Et tidligere vedtak etter § 7 står ved lag.",
        "Tidligere gjaldt § 7.",
        "Saken er avgjort tidligere. § 7 gjelder da ikke.",
        "Det er endret fra 1. januar, jf. § 7.",
    ],
)
def test_the_word_tidligere_alone_makes_no_earlier_number(tmp_path: Path, text: str) -> None:
    assert _references(tmp_path, text) == [_found("§ 7", OWN, "7")]


# --- an act named in words beside the § ---


@pytest.mark.parametrize(
    ("before", "words"),
    [
        ("regnskapsloven", "regnskapsloven"),
        ("Regnskapslovens", "Regnskapslovens"),
        ("avtaleloven av 31 mai 1918", "avtaleloven av 31 mai 1918"),
        ("avtaleloven (avtl.) av 31. mai 1918 nr. 4", "avtaleloven (avtl.) av 31. mai 1918 nr. 4"),
        ("lov nr. 2 av 21. juli 1916", "lov nr. 2 av 21. juli 1916"),
        ("lov 17. desember 1976 nr. 100 om renter m.m.", None),
        ("lov om merking av fartøyer,", "lov om merking av fartøyer"),
        ("lov av 3 mai 1871 angående ildsfarlige Gjenstande", None),
        ("reglement for Arbeidsdirektoratet", None),
        ("forskrift om tjeneste (turnustjeneste) for leger", None),
        ("lov om aksjeselskaper mv. (aksjeloven)", "aksjeloven"),
        ("forskrift til utfylling av kapittel 3", None),
        ("studietilsynsforskriften kapittel 3", None),
        ("regnskapslovens andre kapittel", None),
        (
            "regnskapslovens andre kapittel, «Om føring»,",
            "regnskapslovens andre kapittel, «Om føring»",
        ),
        ("regnskapsloven kapittel 2 «Om føring» (", "regnskapsloven kapittel 2 «Om føring»"),
        ("regnskapsloven (", "regnskapsloven"),
        ("lov om årsregnskap (regnskapsloven) (", "regnskapsloven"),
        # What the Storting decides is an act of its own.
        ("Stortingets vedtak om særavgifter mv.", "vedtak om særavgifter mv."),
        ("kjøre- og hviletidsforskriften", None),
        ("samme lovs", None),
        ("den nevnte forskriften", None),
        ("tidligere lov", None),
        ("endringslovens", None),
        ("økonomireglementet", None),
        ("asl.", None),
        ("mval", None),
        ("forskr. 15 okt 2004 nr. 1338", None),
        ("forskrift av 4.9.1987 nr. 790", None),
        # An address that no act has today.
        ("regnskapsloven-rskl", None),
        ("traktatens artikkel 14", "artikkel 14"),
        ("traktatens art. 14", "art. 14"),
        # The link names the whole act, the § after it is its own.
        ("[lov om jakt](lov/1925-07-17-11) av 17. juli 1925", "lov om jakt av 17. juli 1925"),
        ("regnskapsloven[^1]", "regnskapsloven"),
        # A regulation in a law, and an earlier act with the name of this one.
        ("forskriften", None),
        ("åndsverkloven av 1961", None),
    ],
)
def test_a_section_of_an_act_named_before_it_is_not_looked_up_here(
    tmp_path: Path, before: str, words: str | None
) -> None:
    references = _references(tmp_path, f"Dette gjelder etter {before} § 3 første ledd.")

    assert references == [_open("§ 3", "3", _another(words or before))]


@pytest.mark.parametrize(
    ("part", "after", "words"),
    [
        ("", "regnskapsloven gjelder", "regnskapsloven"),
        ("", "forskrift om opptak til høyere utdanning", "forskrift om opptak"),
        (" annet ledd bokstav a nr. 2", "lov om tvister", "lov om tvister"),
        (
            " bokstavene d), e) og f)",
            "forskrift 1. mars 2007 nr. 2",
            "forskrift 1. mars 2007 nr. 2",
        ),
        (" siste ledd,", "lov nr. 3 av 23. juni 1888", "lov nr. 3 av 23. juni 1888"),
        (" nr. 2.1", "forskrift av 4.9.1987 om sikring", "forskrift av 4.9.1987 om sikring"),
        ("", "den nevnte loven gjelder", "den nevnte loven"),
        ("", "ftrl. gjelder", "ftrl."),
        ("", "forskriften gjelder", "forskriften"),
        ("", "[forskrift av 8. juni 2005](forskrift/2005-06-08-539)", "forskrift av 8. juni 2005"),
        ("", "lov av [21. juni 1963](lov/1963-06-21-12) om veg", "lov av 21. juni 1963 om veg"),
        # A § in the text of the link does not make the link a section.
        ("", "[forskrift etter jordlova § 7](forskrift/1997-05-02-4)", "forskrift etter jordlova"),
    ],
)
def test_a_section_of_an_act_named_after_it_is_not_looked_up_here(
    tmp_path: Path, part: str, after: str, words: str
) -> None:
    references = _references(tmp_path, f"Etter § 3{part} i {after}.")

    assert references == [_open("§ 3", "3", _another(words))]


# --- each word of the word lists, so that one that is lost is noticed ---

BEFORE_A_NAME = (
    "den det samme nevnte ny nye gamle tidligere tidlegare midlertidig mellombels Stortingets "
    "lov forskrift"
)
MONTHS = "jan feb mars apr mai juni juli aug sep okt nov des"
ORDINALS = (
    "første fyrste andre annet anna tredje fjerde femte sjette sjuende sjuande syvende åttende "
    "åttande niende tiende siste"
)
ENDS_NO_TITLE = (
    "i etter av og eller til fra frå med for jf jfr se under som at gjelder gjeld skal er "
    "unntatt enn"
)


@pytest.mark.parametrize(
    "name",
    [
        "regnskapsloven",
        "regnskapslova",
        "byggeforskriften",
        "bevilgningsreglementet",
        "reiseregulativet",
        "påtaleinstruksen",
        "vedtektene",
        "skattevedtaket",
        "hovedavtalen",
    ],
)
def test_an_act_is_known_by_the_ending_of_its_name(tmp_path: Path, name: str) -> None:
    expected = [_open("§ 3", "3", _another(name))]

    assert _references(tmp_path, f"Etter {name} § 3.") == expected
    assert _references(tmp_path, f"Etter {name} (§ 3).") == expected


@pytest.mark.parametrize("name", ["asl.", "ftrl", "mval.", "husll.", "pbl.85", "forskr."])
def test_an_act_is_known_by_its_abbreviation(tmp_path: Path, name: str) -> None:
    assert _references(tmp_path, f"Etter {name} § 3.") == [_open("§ 3", "3", _another(name))]


@pytest.mark.parametrize(
    "date",
    [
        *(f"3 {month} 2004" for month in MONTHS.split()),
        *(
            "3. juli 1953",
            "av 1918",
            "av 2005",
            "fra 1953",
            "frå 3. juli 1953",
            "av 4.9.1987",
            "nr. 4",
        ),
    ],
)
def test_a_date_may_stand_between_an_act_and_the_section(tmp_path: Path, date: str) -> None:
    expected = [_open("§ 3", "3", _another(f"regnskapsloven {date}"))]

    assert _references(tmp_path, f"Etter regnskapsloven {date} § 3.") == expected


@pytest.mark.parametrize("word", ["inkl.", "ekskl.", "evtl.", "sml."])
def test_an_abbreviation_that_only_ends_like_one_is_no_act(tmp_path: Path, word: str) -> None:
    assert _references(tmp_path, f"Etter søknad, {word} § 7.") == [_found("§ 7", OWN, "7")]


@pytest.mark.parametrize("word", BEFORE_A_NAME.split())
def test_a_word_may_stand_before_the_name_of_an_act(tmp_path: Path, word: str) -> None:
    expected = [_open("§ 3", "3", _another(f"{word} regnskapslov"))]

    assert _references(tmp_path, f"Etter § 3 i {word} regnskapslov.") == expected


@pytest.mark.parametrize(
    "part",
    [
        *(f"{number} ledd" for number in ORDINALS.split()),
        *(f"{word} 5" for word in ("og", "eller", "og/eller", "samt", "til", "til og med")),
        *(
            f"{word} 5"
            for word in ("punkt", "pkt.", "nr.", "jf.", "jfr.", "og kapittel", "og kap.")
        ),
        *(f"første {word}" for word in ("leddet", "punktum", "setning", "strekpunkt", "avsnitt")),
        *("andre alternativ", "flg.", "ff.", "(2)", "2-5"),
        *("bokstav b", "bokstaver b", "bokstavene b", "litra b"),
    ],
)
def test_a_part_may_stand_between_a_section_and_its_act(tmp_path: Path, part: str) -> None:
    expected = [_open("§ 3", "3", _another("regnskapsloven"))]

    assert _references(tmp_path, f"Etter § 3 {part} i regnskapsloven.") == expected


@pytest.mark.parametrize("word", ENDS_NO_TITLE.split())
def test_a_word_that_ends_no_title_leaves_the_section_here(tmp_path: Path, word: str) -> None:
    text = f"Departementet gir forskrift om gebyr {word} § 7."

    assert _references(tmp_path, text) == [_found("§ 7", OWN, "7")]


@pytest.mark.parametrize("word", ["om", "for", "til", "etter"])
def test_a_link_in_the_title_of_a_regulation_is_not_the_regulation(
    tmp_path: Path, word: str
) -> None:
    text = f"Etter § 5-2 i forskrift {word} [erstatningsloven](lov/1969-06-13-26)."

    assert _references(tmp_path, text) == [
        _open("§ 5-2", "5-2", _another(f"forskrift {word} erstatningsloven"))
    ]


# --- one act for a list, and an act that is only mentioned ---


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("Etter § 3, § 7 første ledd og § 14 i lov om tvister.", "lov om tvister"),
        ("Etter regnskapsloven § 3 første ledd, § 7 og § 14.", "regnskapsloven"),
        ("Etter regnskapsloven §§ 3, § 7 jf. § 14.", "regnskapsloven"),
    ],
)
def test_an_act_named_once_counts_for_the_whole_list(tmp_path: Path, text: str, words: str) -> None:
    assert _references(tmp_path, text) == [
        _open(f"§ {n}", n, _another(words)) for n in ("3", "7", "14")
    ]


@pytest.mark.parametrize(
    "text",
    [
        "Etter [skatteloven § 4](lov/1903-06-09-7/§4), § 3 og § 7.",
        "Etter [§ 4](lov/1903-06-09-7/§4) \u2013 § 3 første ledd og § 7.",
        "Etter § 3, § 7 og [§ 4](lov/1903-06-09-7/§4).",
        "Etter [§ 4](lov/1903-06-09-7/§4) tredje ledd, jf. § 3 og § 7.",
    ],
)
def test_a_list_goes_on_in_the_act_its_link_names(tmp_path: Path, text: str) -> None:
    loose = [ref for ref in _references(tmp_path, text) if ref["target_section_id"] != "4"]

    assert loose == [_open(f"§ {n}", n, _another("lov/1903-06-09-7")) for n in ("3", "7")]


@pytest.mark.parametrize(
    "text",
    [
        "Etter regnskapsloven § 3 skal styret melde fra, og § 7 gjelder tilsvarende.",
        "- regnskapsloven § 3\n- § 7",
        "- § 7\n- § 3 i regnskapsloven",
        "| § 7 | § 3 i regnskapsloven |",
    ],
)
def test_a_list_ends_with_its_line_and_at_any_other_word(tmp_path: Path, text: str) -> None:
    references = _references(tmp_path, text)

    assert _found("§ 7", OWN, "7") in references
    assert _open("§ 3", "3", _another("regnskapsloven")) in references


# --- an act named by a link beside the § ---

SKL_LINK = "](lov/1969-06-13-26)"
STRL_LINK = "](lov/2005-05-20-28)"


@pytest.mark.parametrize(
    ("text", "slug", "section_ids"),
    [
        # The words are no address, or that of another act: only the target names the act.
        (f"Etter § 5-2 i [skadeserstatningsloven{SKL_LINK}.", SKL, ["5-2"]),
        (f"Etter § 5-2 første ledd i [grunnloven{SKL_LINK}.", SKL, ["5-2"]),
        (f"Etter [straffeloven-strl{SKL_LINK} § 5-2.", SKL, ["5-2"]),
        (f"Etter [lov om skadeserstatning{SKL_LINK} av 13. juni 1969 nr. 26 § 5-2.", SKL, ["5-2"]),
        (f"Etter lov av [13. juni 1969{SKL_LINK} om skadeserstatning § 5-2.", SKL, ["5-2"]),
        (f"Etter [erstatningslovens{SKL_LINK} andre kapittel, «Om ansvar», § 5-2.", SKL, ["5-2"]),
        (f"Etter [erstatningsloven{SKL_LINK} «Om ansvar» (§ 5-2).", SKL, ["5-2"]),
        (f"Etter § 5-2 i den nevnte [loven{SKL_LINK}.", SKL, ["5-2"]),
        (f"Etter § 5-2 i lov av [13. juni 1969{SKL_LINK} om skadeserstatning.", SKL, ["5-2"]),
        (f"Etter § 251 og § 254 i [straffeloven{STRL_LINK}.", STRL, ["251", "254"]),
        (f"Etter [straffeloven{STRL_LINK} § 251, jf. § 254.", STRL, ["251", "254"]),
        # A link to a section of the act names the act too.
        ("Etter § 254 i [straffeloven](lov/2005-05-20-28/§251).", STRL, ["254", "251"]),
        ("Etter [§ 251](lov/2005-05-20-28/§251) og § 254.", STRL, ["251", "254"]),
        ("Etter § 251 og [§ 254](lov/2005-05-20-28/§254).", STRL, ["251", "254"]),
        ("Etter straffeloven (§ 251 og [§ 254](lov/2005-05-20-28/§254)).", STRL, ["251", "254"]),
    ],
)
def test_a_link_beside_a_section_names_the_act_it_belongs_to(
    tmp_path: Path, text: str, slug: str, section_ids: list[str]
) -> None:
    found = [(ref["target_slug"], ref["target_section_id"]) for ref in _references(tmp_path, text)]
    assert found == [(slug, section_id) for section_id in section_ids]


@pytest.mark.parametrize(
    "text",
    [f"Etter § 3 i [skadeserstatningsloven{SKL_LINK}.", f"Etter [erstatningsloven{SKL_LINK} § 3."],
)
def test_a_section_the_act_in_the_link_beside_it_does_not_have_is_left_open(
    tmp_path: Path, text: str
) -> None:
    """The link names the act and not the section, so the text may mean something else."""
    reason = f"the link names '{SKL}', and § 3 is not in that act"
    assert _references(tmp_path, text) == [_open("§ 3", "3", reason)]


@pytest.mark.parametrize(
    ("text", "words"),
    [
        # The § is a section of the regulation, and the link is to the law it was made under.
        (
            f"Etter § 5-2 i forskrift om krav etter [erstatningsloven{SKL_LINK}.",
            "forskrift om krav",
        ),
        # The link stands beside another act.
        (f"Etter [erstatningsloven{SKL_LINK} og regnskapsloven § 5-2.", "regnskapsloven"),
    ],
)
def test_a_link_to_another_act_than_the_one_named_beside_the_section_does_not_count(
    tmp_path: Path, text: str, words: str
) -> None:
    assert _references(tmp_path, text) == [_open("§ 5-2", "5-2", _another(words))]


def test_an_earlier_number_beside_a_link_stays_an_earlier_number(tmp_path: Path) -> None:
    text = f"Krav i medhold av tidligere § 5-2 i [skadeserstatningsloven{SKL_LINK}."

    assert _references(tmp_path, text) == [_open("§ 5-2", "5-2", EARLIER)]


def test_the_same_number_of_two_named_acts_is_two_references(tmp_path: Path) -> None:
    text = "Etter regnskapsloven § 3 og aksjeloven § 3. Se § 3."

    assert _references(tmp_path, text) == [
        _open("§ 3", "3", _another("regnskapsloven")),
        _open("§ 3", "3", _another("aksjeloven")),
        _found("§ 3", OWN, "3"),
    ]


@pytest.mark.parametrize(
    "text",
    [
        "Regnskap føres etter regnskapsloven. Se § 7.",
        "Regnskap føres etter regnskapsloven. § 7 gjelder tilsvarende.",
        "Regnskap føres etter lov om årsregnskap. § 7 gjelder tilsvarende.",
        "Uten hinder av forvaltningsloven gjelder § 7.",
        "Brudd på regnskapsloven eller § 7 straffes.",
        "a) regnskapsloven\n\n§ 7 gjelder også her.",
        "Disse gjelder:\n\n- § 7\n\nI regnskapsloven finnes flere.",
        "Etter § 7 og i forskrift om opptak kan det gjøres unntak.",
        "Departementet kan i forskrift gjøre unntak fra § 7.",
        "Departementet kan gi forskrift om unntak fra § 7.",
        "Departementet gir forskrift til gjennomføring av § 7.",
        "Forskrift om gebyr er gitt. Etter avtale brukes § 7.",
        "Se lov om gebyr (gebyrloven). Etter avtale brukes § 7.",
        "Se lov om gebyr; etter avtale brukes § 7.",
        "Dette sier lov om gebyr: etter avtale brukes § 7.",
        "Vedtak gitt for å håndheve § 7 kan påklages.",
        "Etter forutgående varsel. § 7 gjelder likevel.",
        "Ved import, evtl. § 7 om eksport.",
        "Etter § 7 i alle saker om lov og rett.",
        "Etter § 7 gjelder regnskapsloven § 99.",
        # The bracket says where this act writes of them.
        "Dokumentet skal inneholde selskapets vedtekter (§ 7) og navn.",
        "Departementet gir nærmere regler i forskrift (§ 7).",
        "> Endret ved forskrifter 5 nov 1999 nr. 1145 (§ 7 i kraft straks).",
    ],
)
def test_an_act_mentioned_elsewhere_does_not_take_the_section(tmp_path: Path, text: str) -> None:
    assert _references(tmp_path, text)[0] == _found("§ 7", OWN, "7")


# --- the act the text stands in, named in words ---


@pytest.mark.parametrize(
    ("own", "text"),
    [
        (OWN, "Etter denne loven § 3."),
        (OWN, "Etter § 3 i denne lova."),
        (OWN, "Etter § 3 i loven her."),
        (OWN, "Etter § 3 i nærværende lov."),
        (OWN, "Etter loven § 3."),
        (OWN, "Etter lovens § 3."),
        (OWN, "Etter § 3 annet ledd i lova."),
        (OWN, "Etter lovas § 3."),
        (OWN, "Etter åndsverkloven § 3."),
        (OWN, "Etter § 3 i åndsverkloven."),
        (OWN, "Etter åndsverklovens § 3."),
        (OWN, "Etter [loven](lov/2018-06-15-40) § 3."),
        (OWN, "Etter § 3 i [lov om opphavsrett](lov/2018-06-15-40)."),
        (REGULATION, "Etter denne forskriften § 3."),
        (REGULATION, "Etter § 3 i denne forskrift."),
        (REGULATION, "Etter § 3 i forskrifta her."),
        (REGULATION, "Etter § 3 i instruksen her."),
        (REGULATION, "Etter § 3 i dette reglementet."),
        (REGULATION, "Etter § 3 i desse forskriftene."),
        (REGULATION, "Etter forskriften § 3."),
        (REGULATION, "Etter forskriftens § 3."),
        (REGULATION, "Etter § 3 første ledd i forskrifta."),
        (REGULATION, "Etter disse forskrifter § 3."),
        (REGULATION, "Etter [forskriften](forskrift/2026-09-11-1775) § 3."),
    ],
)
def test_words_for_the_act_itself_keep_the_section_there(
    tmp_path: Path, own: str, text: str
) -> None:
    """Even when another act is named by its address in the same breath."""
    found = [_found("§ 3", own, "3")]

    assert _references(tmp_path, text, own) == found
    assert _references(tmp_path, f"Som grunnloven. {text}", own) == found


def test_the_short_name_of_the_act_itself_is_that_act(tmp_path: Path) -> None:
    text = "Se straffeprosessloven § 216 e, strpl. § 216 og § 216 e i straffeprosessloven."

    assert _references(tmp_path, text, STRPL) == [
        _found("§ 216 e", STRPL, "216e"),
        _found("§ 216", STRPL, "216"),
    ]


@pytest.mark.parametrize("text", ["(lov/2018-06-15-40/§14) og § 3", "(lov/2018-06-15-40/§14), § 3"])
def test_a_list_after_a_link_to_the_act_itself_stays_there(tmp_path: Path, text: str) -> None:
    assert _references(tmp_path, f"Etter [§ 14]{text}.")[1:] == [_found("§ 3", OWN, "3")]


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("Etter loven § 3.", "loven"),
        ("Etter lovens § 3.", "lovens"),
        ("Etter § 3 annet ledd i lova.", "lova"),
        ("Etter § 3 og 7 i loven.", "loven"),
        ("Etter grunnloven av 1814 med lovens § 3.", "lovens"),
    ],
)
def test_the_law_in_a_regulation_is_the_law_it_was_made_under(
    tmp_path: Path, text: str, words: str
) -> None:
    assert _references(tmp_path, text, REGULATION) == [_open("§ 3", "3", _another(words))]


@pytest.mark.parametrize(
    ("own", "text", "written", "section_id"),
    [
        # The act has both § 216 and § 216 i.
        (STRPL, "Etter § 216 i denne loven.", "§ 216", "216"),
        (STRPL, "Etter § 216 i straffeprosessloven.", "§ 216", "216"),
        (STRPL, "Etter § 216 i i denne loven.", "§ 216 i", "216i"),
        (STRPL, "Etter § 216 i første ledd.", "§ 216 i", "216i"),
        (STRPL, "Etter denne loven § 216 i.", "§ 216 i", "216i"),
        # The act has a § 20 i and no § 20.
        (REGULATION, "Etter § 20 i denne forskriften.", "§ 20 i", "20i"),
    ],
)
def test_an_i_before_the_act_is_the_preposition_when_the_section_exists_without_it(
    tmp_path: Path, own: str, text: str, written: str, section_id: str
) -> None:
    assert _references(tmp_path, text, own) == [_found(written, own, section_id)]


def test_each_section_of_a_list_keeps_its_own_letter(tmp_path: Path) -> None:
    """Only the second "i" stands before the act."""
    assert _references(tmp_path, "Etter § 216 i og § 216 i denne loven.", STRPL) == [
        _found("§ 216 i", STRPL, "216i"),
        _found("§ 216", STRPL, "216"),
    ]


# --- the same rule for a dated state ---


def test_a_dated_reference_is_checked_in_the_state_of_that_date(tmp_path: Path) -> None:
    """The linked act had another address and another § then, and a third act was not there yet."""
    repo = tmp_path / "corpus"
    (repo / "lover").mkdir(parents=True)
    _run_git(repo, "init", "-b", "main")
    _run_git(repo, "config", "user.email", "test@example.com")
    _run_git(repo, "config", "user.name", "Test")
    _run_git(repo, "config", "commit.gpgsign", "false")
    links = "[§ 5-2](lov/1969-06-13-26/§5-2) og [§ 2](lov/2026-05-04-9/§2)"
    own = _doc(OWN, f"### § 1. Formål\n\n{links}\n")
    states = [
        ({"nl-19690613-026": "skadeserstatningsloven"}, "5-2", "2026-05-01T12:00:00Z"),
        ({"nl-19690613-026": SKL, "nl-20260504-009": "nyloven"}, "5-3", "2026-05-10T12:00:00Z"),
    ]
    for others, section_id, when in states:
        slugs = {"nl-20180615-040": OWN, **others}
        (repo / "lover" / f"{OWN}.md").write_text(own, "utf-8")
        for slug in others.values():
            body = _sections([section_id, "2"])
            (repo / "lover" / f"{slug}.md").write_text(_doc(slug, body), "utf-8")
        records = {doc_id: _dated_record(slug, f"hash-{when}") for doc_id, slug in slugs.items()}
        (repo / "manifest.json").write_text(_manifest(records), "utf-8")
        _commit_all(repo, "sync", when)
    reader = CorpusReader(repo)

    then = reader.at_state("2026-05-05").get_section(OWN, "1")["cross_references"]
    now = reader.get_section(OWN, "1")["cross_references"]

    assert then == [
        _found("§ 5-2", "skadeserstatningsloven", "5-2"),
        _open("§ 2", "2", _not_here("lov/2026-05-04-9")),
    ]
    assert [(ref["target_slug"], ref["valid"]) for ref in now] == [(SKL, False), ("nyloven", True)]


def test_the_words_beside_a_section_count_in_a_dated_state_too(tmp_path: Path) -> None:
    repo = tmp_path / "corpus"
    (repo / "lover").mkdir(parents=True)
    _run_git(repo, "init", "-b", "main")
    _run_git(repo, "config", "user.email", "test@example.com")
    _run_git(repo, "config", "user.name", "Test")
    _run_git(repo, "config", "commit.gpgsign", "false")
    text = "Etter § 3 i denne loven og regnskapsloven § 3 (tidligere § 3)."
    body = f"### § 1. Formål\n\n{text}\n\n{_sections(['3'])}"
    (repo / "lover" / f"{OWN}.md").write_text(_doc(OWN, body), "utf-8")
    (repo / "manifest.json").write_text(
        _manifest({"nl-20180615-040": _dated_record(OWN, "hash")}), "utf-8"
    )
    _commit_all(repo, "sync", "2026-05-01T12:00:00Z")

    references = CorpusReader(repo).at_state("2026-05-05").get_section(OWN, "1")["cross_references"]

    assert references == [
        _found("§ 3", OWN, "3"),
        _open("§ 3", "3", _another("regnskapsloven")),
        _open("§ 3", "3", EARLIER),
    ]


# --- length ---


LONG_TEXTS = {
    "brackets": "[" * 100_000,
    "open-links": "[§ 1](" * 20_000,
    "open-texts": "[a[b]" * 20_000,
    "nested": "[" + "[b]" * 30_000,
    "signs": "§ 1.1" * 20_000,
    "list": "§ 1, " * 20_000,
    "list-of-one-act": "regnskapsloven § 1" + " og § 1" * 14_000,
    "earlier": "tidligere § 1, " * 7_000,
    "acts-before": "etter lov om tvister av 1. mai 2005 nr. 3 § 1 " * 2_200,
    "acts-after": "§ 1 i lov om tvister, " * 4_500,
    "links-between": "[lov](lov/2005-06-17-90) § 1 " * 3_500,
    "long-word": "lov-" * 25_000 + " § 1 i " + "lov-" * 25_000,
    "long-title": "lov om " * 14_000 + "§ 1",
    "open-round-brackets": "lov (" * 20_000 + "§ 1",
    "one-letters": "§ 1 a b c " * 10_000,
    "blanks-before-the-number": "§" + " " * 40_000 + "1",
}


@pytest.mark.parametrize("text", LONG_TEXTS.values(), ids=LONG_TEXTS)
def test_a_very_long_section_is_read_at_once(tmp_path: Path, text: str) -> None:
    _references(tmp_path, "")
    reader = CorpusReader(tmp_path)
    path = tmp_path / "lover" / f"{OWN}.md"
    path.write_text(f"### § 1. Formål\n\n{text}\n", "utf-8")

    start = time.process_time()
    reader.get_section(OWN, "1")

    assert time.process_time() - start < 3
