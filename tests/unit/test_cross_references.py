"""The references of one section: a link is checked where it points, a bare ``§`` is never denied.

The renderer keeps Lovdata's references as links, ``[§ 5-2](lov/1969-06-13-26/§5-2)``.
The target names the act and the section, while the words around the link name the act
by its date or title, seldom by the address this server uses. Found on åndsverkloven
§ 81 (#1034): its reference to skadeserstatningsloven § 5-2 was handed on as
``§ 5-2 not found in 'åndsverkloven'``, a denial of a true citation.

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

ACTS: dict[str, tuple[str, list[str]]] = {
    "nl-20180615-040": (OWN, ["3", "7", "14", "43 a"]),
    "nl-19690613-026": (SKL, ["5-2", "5A-2"]),
    "nl-20050520-028": (STRL, ["251", "254"]),
    "nl-19810522-025": (STRPL, ["216", "216 e", "216 i"]),
    "nl-18140517-000": ("grunnloven", ["100"]),
    "sf-20040601-0930": (WASTE, ["18-3", "18-3-17"]),
    "sf-20260911-1775": ("nyforskriften", ["2"]),
}
NO_LINK = "the text has no link that says which act it means"


def _sections(section_ids: list[str]) -> str:
    return "".join(f"### § {section_id}. Regel\n\nTekst.\n\n" for section_id in section_ids)


def _references(root: Path, text: str) -> list[dict[str, Any]]:
    """The references of a section with this text, in an act that has § 3, § 7, § 14 and § 43 a."""
    bodies = {slug: _sections(section_ids) for slug, section_ids in ACTS.values()}
    bodies[OWN] = f"### § 1. Formål\n\n{text}\n\n{bodies[OWN]}"
    records = {doc_id: _record(slug=slug, title=slug) for doc_id, (slug, _ids) in ACTS.items()}
    _seed_corpus(root, records, body_for=bodies)
    references = CorpusReader(root).get_section(OWN, "1")["cross_references"]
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


def test_a_linked_act_with_a_heading_nobody_can_read_is_not_denied(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-20180615-040": _record(slug=OWN, title=OWN),
            "nl-19690613-026": _record(slug=SKL, title=SKL),
        },
        body_for={
            OWN: "### § 1. Formål\n\n[§ 5-9](lov/1969-06-13-26/§5-9)\n",
            SKL: "### § y-z. Uleselig overskrift\n\nTekst.\n",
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
        "[tidligere versjon av § 3](HIST/lov/1984-06-08-59-20240408/§3)",
        "[rundskrivet til § 3](https://example.org/rundskriv)",
        "[forskriften](forskrift/2001-12-14-1412/§)",
    ],
)
def test_a_link_that_names_no_section_of_an_act_is_no_reference(tmp_path: Path, text: str) -> None:
    assert _references(tmp_path, f"Se {text}.") == []


# --- a § outside links ---


@pytest.mark.parametrize(
    ("text", "written", "slug", "section_id"),
    [
        ("Se § 3 første ledd.", "§ 3", OWN, "3"),
        ("Se § 43 a første ledd.", "§ 43 a", OWN, "43a"),
        ("Etter § 3 i forskriften gjelder dette.", "§ 3", OWN, "3"),
        # Here the act has a § 216 i, so the letter is part of the number.
        ("Etter § 216 i straffeprosessloven-strpl.", "§ 216 i", STRPL, "216i"),
        ("Se § 14.3.", "§ 14", OWN, "14"),
        ("Se § 18-3-17 i avfallsforskriften.", "§ 18-3-17", WASTE, "18-3-17"),
        # The act named by a link right before the § is seen as before, by its address.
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
        ("Etter § 5-2 i lov om skadeserstatning.", "§ 5-2", "5-2", OWN),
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
        "[straffeloven-strl § 251](lov/2005-05-20-28/§251) og § 7",
        "§ 7 og [straffeloven-strl om vold](lov/2005-05-20-28/§251)",
        "§ 7 og [vedtak etter straffeloven-strl § 251](forskrift/1997-05-02-423)",
    ],
)
def test_a_link_with_a_section_ends_the_words_that_count_for_its_neighbour(
    tmp_path: Path, text: str
) -> None:
    assert _found("§ 7", OWN, "7") in _references(tmp_path, text)


def test_the_references_stand_in_the_order_of_the_text(tmp_path: Path) -> None:
    text = "§ 7, [§ 5-2](lov/1969-06-13-26/§5-2), § 3 og [§ 14](lov/2018-06-15-40/§14)"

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


# --- length ---


@pytest.mark.parametrize(
    "text",
    ["[" * 100_000, "[§ 1](" * 20_000, "[a[b]" * 20_000, "[" + "[b]" * 30_000, "§ 1.1" * 20_000],
    ids=["brackets", "open-links", "open-texts", "nested", "signs"],
)
def test_a_very_long_section_is_read_at_once(tmp_path: Path, text: str) -> None:
    _references(tmp_path, "")
    reader = CorpusReader(tmp_path)
    path = tmp_path / "lover" / f"{OWN}.md"
    path.write_text(f"### § 1. Formål\n\n{text}\n", "utf-8")

    start = time.perf_counter()
    reader.get_section(OWN, "1")

    assert time.perf_counter() - start < 1
