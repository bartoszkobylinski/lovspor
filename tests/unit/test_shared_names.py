"""One name, an act that has started and one that has not (#1397).

``forvaltningsloven`` is the slug of the act of 2025, which waits for the King, and
``forvaltningsloven-fvl`` that of the act of 1967, which applies until then. The titles,
the ids and the words about the start are the real ones.
"""

from datetime import UTC, date, datetime
from time import process_time

import pytest

from lovspor.shared_names import SharedName, shared_name
from lovspor.slug_index import SlugIndex, build_slug_index
from lovspor.storage.manifest import ManifestRecord

CHRISTMAS_EVE = date(2026, 12, 24)
NEW_ACT = "Lov om saksbehandlingen i offentlig forvaltning (forvaltningsloven)"
OLD_ACT = "Lov om behandlingsmåten i forvaltningssaker (forvaltningsloven)"
Act = tuple[str, str, str, str | None]
"""Document id, slug, title, and what the source says about the start."""
NEW: Act = ("nl-20250620-081", "forvaltningsloven", NEW_ACT, "Kongen bestemmer")
OLD: Act = ("nl-19670210-000", "forvaltningsloven-fvl", OLD_ACT, "1970-01-01")


def _index(*acts: Act) -> SlugIndex:
    return build_slug_index(
        {
            doc_id: ManifestRecord(
                doc_type="lov",
                xml_hash="a" * 64,
                markdown_path=f"lover/{doc_id}.md",
                source_dataset="gjeldende-lover",
                last_seen=datetime(2026, 12, 24, tzinfo=UTC),
                status="current",
                slug=slug,
                title=title,
                commencement_source=words,
            )
            for doc_id, slug, title, words in acts
        }
    )


def _starting(words: str | None, act: Act = NEW) -> Act:
    return (*act[:3], words)


def _shared(*acts: Act, slug: str | None = "forvaltningsloven") -> SharedName | None:
    return shared_name(_index(*acts), slug, CHRISTMAS_EVE)


def _in_the_started_act(citation: str) -> str | None:
    """``citation`` read in the act of 1967, or ``None`` when it means that of 2025."""
    shared = _shared(NEW, OLD)
    assert shared is not None
    return shared.in_started_act(citation)


# --- which acts share a name ---


def test_the_two_acts_of_one_name_and_how_each_is_cited() -> None:
    shared = _shared(NEW, OLD)

    assert shared is not None
    assert [(act.slug, act.doc_id, act.cite_as) for act in (shared.waiting, shared.started)] == [
        ("forvaltningsloven", "nl-20250620-081", "forvaltningsloven av 2025"),
        ("forvaltningsloven-fvl", "nl-19670210-000", "forvaltningsloven-fvl"),
    ]


@pytest.mark.parametrize("words", ["1970-01-01, Kongen bestemmer", "1970-01-01, 2027-01-01"])
def test_an_act_that_has_started_in_part_has_started(words: str) -> None:
    """An old act often keeps one provision that was never put into effect."""
    assert _shared(NEW, _starting(words, OLD)) is not None


@pytest.mark.parametrize(
    "words",
    [
        "2026-12-24",  # the day has come
        "2026-12-01, Kongen bestemmer",  # a part has started
        "Budsjettåret 2027",  # the words were not read
        "",  # the source says nothing
        None,  # a manifest without the words
    ],
)
def test_only_an_act_known_not_to_have_started_gives_its_name_away(words: str | None) -> None:
    assert _shared(_starting(words), OLD) is None


@pytest.mark.parametrize("words", ["2027-01-01", "Kongen bestemmer", "Budsjettåret 2026", "", None])
def test_the_other_act_must_be_known_to_have_started(words: str | None) -> None:
    assert _shared(NEW, _starting(words, OLD)) is None


@pytest.mark.parametrize(
    ("ours", "theirs"),
    [
        ("Lov om forvaltning (saksbehandling)", OLD_ACT),
        (NEW_ACT, "Lov om forvaltning"),
        ("Lov om forvaltning", "Lov om forvaltning"),
        ("Lov om forvaltning ()", "Lov om forvaltning ()"),
        (NEW_ACT, "Lov om forvaltning (forvaltningsloven) og annet"),
    ],
)
def test_a_shared_slug_stem_without_a_shared_short_title_is_no_shared_name(
    ours: str, theirs: str
) -> None:
    """``endringslov-til-straffeloven`` and its ``-mv`` amend the same act and are two acts."""
    assert _shared((*NEW[:2], ours, NEW[3]), (*OLD[:2], theirs, OLD[3])) is None


def test_two_amending_acts_that_end_with_the_name_of_the_amended_one_are_two_acts() -> None:
    """A real pair, but for the second start (2027-01-15): here the later act starts first."""
    title = "Forskrift om endring i forskrift om førerkort (førerkortforskriften)"
    first: Act = ("sf-20260916-1833", "endr-i-førerkortforskriften", title, "2027-01-01")
    later: Act = ("sf-20261217-3012", "endr-i-førerkortforskriften-2026", title, "2026-12-17")

    assert _shared(first, later, slug=first[1]) is None


def test_the_short_title_is_read_as_a_name_and_not_letter_by_letter() -> None:
    old = (*OLD[:2], "Lov om behandlingsmåten i forvaltningssaker (Forvaltningsloven).", OLD[3])
    assert _shared(NEW, old) is not None


def test_a_short_title_of_several_words_is_a_name_too() -> None:
    title = "Lov om noe (lov om prøver)"
    new: Act = ("nl-20250620-001", "lov-om-prøver", title, "Kongen bestemmer")
    old: Act = ("nl-19670210-001", "lov-om-prøver-lop", title, "1970-01-01")

    shared = _shared(new, old, slug="lov-om-prøver")

    assert shared is not None
    assert shared.in_started_act("lov-om-prøver § 1") == "lov-om-prøver-lop § 1"


@pytest.mark.parametrize(
    ("words", "is_shared"),
    [
        ("1990-01-01", False),  # two have started
        ("Budsjettåret 2026", False),  # it may have started
        (None, False),
        ("2028-01-01", True),  # one more that has not
    ],
)
def test_a_third_act_of_that_name_must_not_have_started(words: str | None, is_shared: bool) -> None:
    third: Act = ("nl-20100101-001", "forvaltningsloven-3", OLD_ACT, words)
    assert (_shared(NEW, OLD, third) is not None) is is_shared


@pytest.mark.parametrize("claimed", ["forvaltningsloven-fvl", "forvaltningsloven-3"])
def test_a_slug_that_several_acts_claim_leaves_the_name_with_the_new_act(claimed: str) -> None:
    """Nothing can be served from such a slug, and one of its acts could be meant."""
    twins: list[Act] = [(i, claimed, *OLD[2:]) for i in ("nl-19700101-001", "sf-19700101-0001")]
    assert _shared(NEW, OLD, *twins) is None


@pytest.mark.parametrize("doc_id", ["nl-20250101-001", "lf-ukjent"])
def test_two_acts_that_no_year_tells_apart_are_read_as_their_slugs(doc_id: str) -> None:
    """There would be no way left to cite the new one."""
    assert _shared(NEW, (doc_id, *OLD[1:])) is None


@pytest.mark.parametrize("slug", [None, "forvaltningsloven-fvl", "finnesikke"])
def test_any_other_act_shares_no_name(slug: str | None) -> None:
    assert _shared(NEW, OLD, slug=slug) is None


# --- which of the two a citation means ---


@pytest.mark.parametrize(
    "citation",
    [
        # the year
        "forvaltningsloven av 2025 § 13",
        "lov 20. juni 2025 nr. 81 (forvaltningsloven) § 13",
        "LOV-2025-06-20-81 forvaltningsloven § 13",
        "nl-20250620-081 forvaltningsloven § 13",
        "forvaltningsloven av 2025 § 13, som erstatter loven av 1967",
        "forvaltningsloven av 2025 § 13, endret i 2026",
        "§ 13 i forvaltningsloven (2025)",
        "forvaltningsloven § 13 (LOV-2025-06-20-81)",
        "LOV-2025-06-20-81-§13 forvaltningsloven",
        "§ 13 endring av forvaltningsloven av 2025",
        "endret § 13 forvaltningsloven av 2025",
        "uendret § 13 i forvaltningsloven (2025)",
        "uendret forvaltningsloven (2025) § 13",
        # the word
        "den nye forvaltningsloven § 13",
        "§ 13 i ny  forvaltningsloven",
        "Nye Forvaltningsloven § 13",
        # the title
        f"{NEW_ACT} § 13",
        "forvaltningsloven (lov om  saksbehandlingen i offentlig forvaltning) § 13",
        f"{NEW_ACT} § 13, ikke loven av 1967",
        "Lov av 20.06.25 om saksbehandlingen i offentlig forvaltning (forvaltningsloven) § 1",
        # the act that it replaces is named behind it
        f"den nye forvaltningsloven § 13 (erstatter {OLD_ACT})",
        "lov 20. juni 2025 nr. 81 (forvaltningsloven) § 13, erstatter forvaltningsloven av 1967",
    ],
)
def test_a_citation_can_say_that_it_means_the_new_act(citation: str) -> None:
    assert _in_the_started_act(citation) is None


@pytest.mark.parametrize(
    ("citation", "read"),
    [
        ("forvaltningsloven § 13 b", "forvaltningsloven-fvl § 13 b"),
        ("§ 12 i FORVALTNINGSLOVEN.", "§ 12 i forvaltningsloven-fvl."),
        (
            "Lov 10. februar 1967 (forvaltningsloven) § 13 B, jf. offentleglova",
            "Lov 10. februar 1967 (forvaltningsloven-fvl) § 13 B, jf. offentleglova",
        ),
        (
            "forvaltningsloven § 1, skatteforvaltningsloven og forvaltningsloven",
            "forvaltningsloven-fvl § 1, skatteforvaltningsloven og forvaltningsloven-fvl",
        ),
        ("forvaltningsloven § 12025", "forvaltningsloven-fvl § 12025"),
        # the year stands behind the §: it dates the reading, or another act
        ("forvaltningsloven § 13, lest 2025-11-03", "forvaltningsloven-fvl § 13, lest 2025-11-03"),
        ("forvaltningsloven § 13 (per 2025)", "forvaltningsloven-fvl § 13 (per 2025)"),
        (
            "forvaltningsloven § 13, jf. lov 20. juni 2025 nr. 82",
            "forvaltningsloven-fvl § 13, jf. lov 20. juni 2025 nr. 82",
        ),
        (
            "forvaltningsloven § 13 (opphevet ved lov 20. juni 2025 nr. 81)",
            "forvaltningsloven-fvl § 13 (opphevet ved lov 20. juni 2025 nr. 81)",
        ),
        # the year is that of an amendment, or stands behind that of the act
        (
            "forvaltningsloven av 1967 § 13, sist endret 2025",
            "forvaltningsloven-fvl av 1967 § 13, sist endret 2025",
        ),
        (
            "forvaltningsloven (sist endret 2025) § 13",
            "forvaltningsloven-fvl (sist endret 2025) § 13",
        ),
        (
            "sak 12025 etter forvaltningsloven § 13",
            "sak 12025 etter forvaltningsloven-fvl § 13",
        ),
        (
            "forvaltningsloven § 13, endra ved lov 20. juni 2025 nr. 81",
            "forvaltningsloven-fvl § 13, endra ved lov 20. juni 2025 nr. 81",
        ),
        (
            "forvaltningsloven av 1967, ikke den av 2025, § 13",
            "forvaltningsloven-fvl av 1967, ikke den av 2025, § 13",
        ),
        (
            "forvaltningsloven av 1967 § 1 (til den nye forvaltningsloven trer i kraft)",
            "forvaltningsloven-fvl av 1967 § 1 (til den nye forvaltningsloven-fvl trer i kraft)",
        ),
        # the title is that of the act of 1967, whatever else is said
        (
            "Lov om behandlingsmåten i forvaltningssaker (forvaltningsloven) § 13 (per 2025)",
            "Lov om behandlingsmåten i forvaltningssaker (forvaltningsloven-fvl) § 13 (per 2025)",
        ),
        ("fornye forvaltningsloven § 13", "fornye forvaltningsloven-fvl § 13"),
        (
            "den nye skatteloven og forvaltningsloven",
            "den nye skatteloven og forvaltningsloven-fvl",
        ),
        # the first name counts, and not what is said of the second
        (
            "gamle forvaltningsloven § 13 (avløses av ny forvaltningsloven)",
            "gamle forvaltningsloven-fvl § 13 (avløses av ny forvaltningsloven-fvl)",
        ),
        (
            "forvaltningsloven § 13, jf. forvaltningsloven av 2025 § 13",
            "forvaltningsloven-fvl § 13, jf. forvaltningsloven-fvl av 2025 § 13",
        ),
        # an id behind the §: the first of the two acts, and no other act's
        ("forvaltningsloven § 13 (LOV-1967-02-10)", "forvaltningsloven-fvl § 13 (LOV-1967-02-10)"),
        (
            "forvaltningsloven § 13 (LOV-1967-02-10), avløses av LOV-2025-06-20-81",
            "forvaltningsloven-fvl § 13 (LOV-1967-02-10), avløses av LOV-2025-06-20-81",
        ),
        (
            "forvaltningsloven § 13, jf. LOV-2025-06-03-28",
            "forvaltningsloven-fvl § 13, jf. LOV-2025-06-03-28",
        ),
        (
            "forvaltningsloven § 13 og skattelov-2025-06-20-81",
            "forvaltningsloven-fvl § 13 og skattelov-2025-06-20-81",
        ),
        (
            "forvaltningsloven § 13, endret ved LOV-2025-06-20-81",
            "forvaltningsloven-fvl § 13, endret ved LOV-2025-06-20-81",
        ),
        (
            "skatteforvaltningsloven av 2025 § 1, forvaltningsloven § 13",
            "skatteforvaltningsloven av 2025 § 1, forvaltningsloven-fvl § 13",
        ),
        ("forvaltningslovens forgjenger", "forvaltningslovens forgjenger"),
    ],
)
def test_in_every_other_citation_the_name_means_the_act_that_has_started(
    citation: str, read: str
) -> None:
    """Nothing but the name changes."""
    assert _in_the_started_act(citation) == read


def test_a_long_citation_is_read_in_good_time() -> None:
    """Every place of the name is compared with the words near it and no others."""
    shared = _shared(NEW, OLD)
    assert shared is not None
    began = process_time()

    assert shared.in_started_act("forvaltningsloven " * 20_000) is not None

    assert process_time() - began < 2


def test_a_title_that_both_acts_have_does_not_tell_them_apart() -> None:
    """The two titles of ``barnelova`` are the same, word by word."""
    title = "Lov om barn og foreldre (barnelova)"
    new: Act = ("nl-20250620-040", "barnelova", title, "Kongen fastset")
    old: Act = ("nl-19810408-007", "barnelova-bl", title, "1982-01-01")

    shared = _shared(new, old, slug="barnelova")

    assert shared is not None
    assert shared.in_started_act(f"{title} § 1") == "Lov om barn og foreldre (barnelova-bl) § 1"
    assert shared.in_started_act(f"{title}, 2025, § 1") is None


@pytest.mark.parametrize(
    ("ours", "theirs", "citation", "is_new"),
    [
        # one title goes on where the other ends, or begins inside it
        ("Lov om prøver (prøveloven)", "Lov om prøver og fisk (prøveloven)", "theirs", False),
        ("Lov om prøver og fisk (prøveloven)", "Lov om prøver (prøveloven)", "ours", True),
        ("Lov om tilsyn om prøver (prøveloven)", "Lov om prøver (prøveloven)", "ours", True),
        # a title without "om", and none at all
        ("Prøvelov for fisk (prøveloven)", "Prøvelov (prøveloven)", "ours", True),
        ("(prøveloven)", "Lov om prøver (prøveloven)", "theirs", False),
        ("Lov om prøver (prøveloven)", "(prøveloven)", "theirs", False),
    ],
)
def test_a_title_inside_the_other_one_is_not_taken_for_it(
    ours: str, theirs: str, citation: str, *, is_new: bool
) -> None:
    new: Act = ("nl-20250620-001", "prøveloven", ours, "Kongen bestemmer")
    old: Act = ("nl-19670210-001", "prøveloven-prl", theirs, "1970-01-01")
    shared = _shared(new, old, slug="prøveloven")
    assert shared is not None

    read = shared.in_started_act(f"{ours if citation == 'ours' else theirs} § 1")

    assert (read is None) is is_new
