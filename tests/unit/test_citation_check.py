"""What ``validate_citation`` reads in a citation, and what it says about the rest.

One act and one § are checked. A citation that names more is refused, and
words beside the § that nothing checked come back in ``not_checked``, so a
``valid: true`` never covers more than was looked up.
"""

import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from lovspor.mcp import CorpusReader
from lovspor.storage.manifest import Manifest, ManifestRecord, write_manifest

ACTS = {
    "skatteloven-sktl": ["2-1", "3-4", "5-12", "10-3"],
    "husleieloven-husll": ["12-3"],
    "barnelova-bl": ["43", "43 a"],
    "straffeprosessloven-strpl": ["216", "216 i"],
    "forvaltningsloven-fvl": ["12", "13", "13 f"],
    "politiloven-politil": ["14 i"],
    "taubaneloven": ["23", "23", "23 i"],
    "a-opplysningsloven": ["6", "6 a"],
    "opplaeringslova": ["1-1"],
    "nytek23": ["1"],
    "endringslov-til-skatteloven-2": ["1"],
    "førerkortforskriften": ["1", "10-1", "1"],
}

ONE_AT_A_TIME = "check one act and one § at a time"


def _write_corpus(root: Path, acts: dict[str, list[str]]) -> CorpusReader:
    records = {}
    for number, (slug, sections) in enumerate(acts.items()):
        path = root / "lover" / f"{slug}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        body = "".join(f"### § {section}. Regel\n\nTekst.\n\n" for section in sections)
        path.write_text(f"---\nid: x\n---\n\n# {slug}\n\n{body}", encoding="utf-8")
        records[f"nl-{number}"] = _record(slug)
    write_manifest(
        Manifest(generated_at=datetime.now(UTC), documents=records), root / "manifest.json"
    )
    return CorpusReader(root)


def _record(slug: str) -> ManifestRecord:
    return ManifestRecord(
        doc_type="lov",
        xml_hash="a" * 64,
        markdown_path=f"lover/{slug}.md",
        source_dataset="gjeldende-lover",
        last_seen=datetime(2026, 4, 27, tzinfo=UTC),
        status="current",
        slug=slug,
        title=slug,
    )


@pytest.fixture(scope="module")
def reader(tmp_path_factory: pytest.TempPathFactory) -> CorpusReader:
    return _write_corpus(tmp_path_factory.mktemp("corpus"), ACTS)


def _confirmed(slug: str, section_id: str | None, not_checked: str | None) -> dict[str, Any]:
    """The whole answer for a confirmed citation."""
    answer: dict[str, Any] = {
        "valid": True,
        "slug": slug,
        "section_id": section_id,
        "heading": f"§ {section_id}. Regel" if section_id else None,
        "reason": None,
    }
    return answer if not_checked is None else {**answer, "not_checked": not_checked}


def _refused(slug: str | None, reason: str, section_id: str | None = None) -> dict[str, Any]:
    return {
        "valid": False,
        "slug": slug,
        "section_id": section_id,
        "heading": None,
        "reason": reason,
    }


# --- the § is read whole, and only the § ---


@pytest.mark.parametrize(
    ("citation", "slug", "section_id", "not_checked"),
    [
        # "første" is not the letter f, and "førerkortforskriften" is not § 10-1 f.
        ("skatteloven-sktl § 2-1 første ledd", "skatteloven-sktl", "2-1", "første ledd"),
        ("§ 2-1 første ledd i skatteloven", "skatteloven-sktl", "2-1", "første ledd"),
        ("§ 10-1 førerkortforskriften", "førerkortforskriften", "10-1", None),
        # § 13 f exists, and still it is § 13 that was cited.
        ("forvaltningsloven-fvl § 13 første ledd", "forvaltningsloven-fvl", "13", "første ledd"),
        ("§ 13 f forvaltningsloven-fvl", "forvaltningsloven-fvl", "13 f", None),
        # § 6 a exists, and still the a belongs to the name of the act.
        ("§ 6 a-opplysningsloven", "a-opplysningsloven", "6", None),
        ("a-opplysningsloven § 6 a", "a-opplysningsloven", "6 a", None),
        ("barnelova-bl § 43 a første ledd", "barnelova-bl", "43 a", "første ledd"),
        # Right before the act the "i" is the preposition, though the act has a § 216 i too.
        ("§ 216 i straffeprosessloven", "straffeprosessloven-strpl", "216", None),
        ("§ 216 i\u00a0 strpl.", "straffeprosessloven-strpl", "216", None),
        ("§ 12 i forvaltningsloven-fvl", "forvaltningsloven-fvl", "12", None),
        # Where it can only be the letter, or the act has no § 14, it is the letter.
        ("§ 216 i i straffeprosessloven", "straffeprosessloven-strpl", "216 i", None),
        ("§ 216 i (straffeprosessloven)", "straffeprosessloven-strpl", "216 i", None),
        ("straffeprosessloven § 216 i", "straffeprosessloven-strpl", "216 i", None),
        ("§ 14 i politiloven", "politiloven-politil", "14 i", None),
    ],
)
def test_the_cited_section_is_neither_cut_nor_lengthened(
    reader: CorpusReader,
    citation: str,
    slug: str,
    section_id: str,
    not_checked: str | None,
) -> None:
    assert reader.validate_citation(citation) == _confirmed(slug, section_id, not_checked)


def test_a_section_that_stands_twice_is_not_exchanged_for_its_lettered_neighbour(
    reader: CorpusReader,
) -> None:
    """Two § 23 are not no § 23: the citation is ambiguous, not § 23 i."""
    result = reader.validate_citation("§ 23 i taubaneloven")

    assert (result["valid"], result["section_id"]) == (False, "23")
    assert "ambiguous" in result["reason"]


def test_an_i_written_to_the_number_is_never_the_preposition(reader: CorpusReader) -> None:
    result = reader.validate_citation("§ 216i straffeprosessloven")

    assert (result["valid"], result["heading"]) == (True, "§ 216 i. Regel")


def test_a_missing_section_before_the_preposition_is_named_without_it(
    reader: CorpusReader,
) -> None:
    result = reader.validate_citation("§ 99 i skatteloven")

    assert (result["valid"], result["section_id"]) == (False, "99")
    assert result["reason"].startswith("section '99' not found in 'skatteloven-sktl'")


@pytest.mark.parametrize(
    "citation",
    [
        "skatteloven-sktl paragraf 5-12",
        "paragraf 5-12 i skatteloven",
        "Paragrafen 5-12 skatteloven-sktl",
        # The hyphens a word processor writes, U+2010 and U+2011, and a soft one.
        "skatteloven-sktl § 5\u201012",
        "§ 5\u201112 skatteloven\u2011sktl",
        "skatte\u00adloven-sktl § 5-12",
        "skatteloven-sktl\u00a0§\u00a05-12",
        "Skatteloven (skatteloven-sktl) § 5-12.",
        "«§ 5-12 i skatteloven»",
        "skatteloven-sktl § 5-12?",
        "skatteloven-sktl § 5-12 og § 5-12",
    ],
)
def test_the_same_section_written_another_way(reader: CorpusReader, citation: str) -> None:
    assert reader.validate_citation(citation) == _confirmed("skatteloven-sktl", "5-12", None)


@pytest.mark.parametrize(
    ("before", "between"),
    [
        ("per", "of"),
        ("under", "of the"),
        ("see", "in"),
        ("and", "in"),
        ("etter", "i"),
        ("iht.", "av"),
        ("Ifølge", "i"),
        ("Se", "i"),
        ("jf.", "i"),
        ("jfr.", "og"),
    ],
)
def test_words_that_only_join_the_act_and_the_section_are_not_reported(
    reader: CorpusReader, before: str, between: str
) -> None:
    result = reader.validate_citation(f"{before} § 5-12 {between} skatteloven-sktl")
    assert result == _confirmed("skatteloven-sktl", "5-12", None)


# --- words that belong to the § but were not checked ---


@pytest.mark.parametrize(
    ("citation", "not_checked"),
    [
        ("skatteloven-sktl § 5-12 bokstav a nr. 2", "bokstav a nr. 2"),
        ("skatteloven-sktl § 5-12 første ledd bokstav a", "første ledd bokstav a"),
        ("skatteloven-sktl § 5-12 nr. 2 og 3", "nr. 2 og 3"),
        ("skatteloven-sktl § 5-12, 3. ledd", "3. ledd"),
        ("skatteloven-sktl § 5-12, 1. og 2. ledd", "1. og 2. ledd"),
        ("skatteloven-sktl § 5-12 (3)", "(3)"),
        ("skatteloven-sktl § 5-12 første ledd, annet punktum", "første ledd, annet punktum"),
        ("skatteloven-sktl kapittel 5 § 5-12", "kapittel 5"),
        ("skatteloven-sktl av 26. mars 1999 nr. 14 § 5-12", "26. mars 1999 nr. 14"),
        ("skatteloven-sktl § 5-12, 26. mars 1999", "26. mars 1999"),
        ("skatteloven-sktl § 5-12 - i bruk", "bruk"),
        ("skatteloven-sktl § 5-12 om renter og kapitalinntekt", "om renter og kapitalinntekt"),
        # Two runs of words, each as it was written.
        ("Lov om skatt (skatteloven) § 5-12 første ledd", "Lov om skatt; første ledd"),
        # The words that say it is another act than the tax act itself.
        ("forskrift til skatteloven § 5-12", "forskrift til"),
        # § 5-12 was looked up in the act beside it, the other act was not.
        ("skatteloven-sktl § 5-12, jf. opplaeringslova", "opplaeringslova"),
        ("skatteloven-sktl § 5-12 og a-opplysningsloven", "a-opplysningsloven"),
    ],
)
def test_words_beside_the_section_are_reported_as_not_checked(
    reader: CorpusReader, citation: str, not_checked: str
) -> None:
    expected = _confirmed("skatteloven-sktl", "5-12", not_checked)
    assert reader.validate_citation(citation) == expected


@pytest.mark.parametrize("part", ["ledd", "punktum", "setning", "strekpunkt", "avsnitt"])
def test_the_number_of_a_part_is_not_a_second_section(reader: CorpusReader, part: str) -> None:
    result = reader.validate_citation(f"skatteloven-sktl § 5-12, 2. {part}")
    assert result == _confirmed("skatteloven-sktl", "5-12", f"2. {part}")


# --- an act alone ---


@pytest.mark.parametrize(
    ("citation", "slug", "not_checked"),
    [
        ("skatteloven-sktl", "skatteloven-sktl", None),
        ("skatteloven", "skatteloven-sktl", None),
        ("nytek23", "nytek23", None),
        ("endringslov-til-skatteloven-2", "endringslov-til-skatteloven-2", None),
        # A date and a number name the act, never a provision of it.
        (
            "skatteloven av 26. mars 1999 nr. 14",
            "skatteloven-sktl",
            "26. mars 1999 nr. 14",
        ),
        ("skatteloven (26.03.1999 nr 14)", "skatteloven-sktl", "(26.03.1999 nr 14)"),
        ("skatteloven (LOV-1999-03-26-14)", "skatteloven-sktl", "(LOV-1999-03-26-14)"),
        ("skatteloven (1999-03-26 nr. 14)", "skatteloven-sktl", "(1999-03-26 nr. 14)"),
        ("skatteloven (1999)", "skatteloven-sktl", "(1999)"),
        # So does a number in the title that stands before the name.
        ("Forskrift om 3 tiltak (skatteloven-sktl)", "skatteloven-sktl", "Forskrift om 3 tiltak"),
        ("skatteloven-sktl om kapitalinntekt", "skatteloven-sktl", "om kapitalinntekt"),
        ("skatteloven-sktl, tek17 og covid-19", "skatteloven-sktl", "tek17 og covid-19"),
    ],
)
def test_an_act_alone_is_valid(
    reader: CorpusReader, citation: str, slug: str, not_checked: str | None
) -> None:
    assert reader.validate_citation(citation) == _confirmed(slug, None, not_checked)


@pytest.mark.parametrize(
    ("citation", "slug"),
    [
        ("nytek23 § 1", "nytek23"),
        ("§ 1 endringslov-til-skatteloven-2", "endringslov-til-skatteloven-2"),
    ],
)
def test_a_number_in_the_name_of_the_act_is_not_a_provision(
    reader: CorpusReader, citation: str, slug: str
) -> None:
    assert reader.validate_citation(citation) == _confirmed(slug, "1", None)


# --- more than one provision ---


@pytest.mark.parametrize(
    "citation",
    [
        "skatteloven-sktl § 3-4 og § 999-1",
        "skatteloven-sktl § 3-4, jf. § 999-1",
        "skatteloven-sktl § 3-4 og 999-1",
        "skatteloven-sktl § 3-4, 999-1",
        "§ 3-4 skatteloven-sktl og 999-1",
        "skatteloven-sktl § 3-4 jf. 999-1",
        "skatteloven-sktl § 3-4 første ledd og 999-1",
        "skatteloven-sktl § 3-4, jf. kapittel 999",
        "skatteloven-sktl § 3-4 og kap. 999",
        "skatteloven-sktl § 3-4 og artikkel 999",
        "skatteloven-sktl § 3-4 samt art. 999",
        "skatteloven-sktl § 3-4 og vedlegg 999",
        "skatteloven-sktl kapittel 5 og kapittel 6",
        "skatteloven-sktl § 5-12 til 5-14",
        "skatteloven-sktl § 5-12 til og med 5-14",
        "skatteloven-sktl § 5-12\u20135-14",
        "skatteloven-sktl § 5-12 - 5-14",
        "skatteloven-sktl § 5-12 flg.",
        "skatteloven-sktl § 5-12 ff.",
    ],
)
def test_a_second_provision_is_refused_whether_or_not_it_exists(
    reader: CorpusReader, citation: str
) -> None:
    assert reader.validate_citation(citation) == _refused(
        "skatteloven-sktl", f"the citation names more than one provision; {ONE_AT_A_TIME}"
    )


@pytest.mark.parametrize(
    "joint", ["/", ";", "&", "+", "\u2014", "eller", "samt", "jfr.", "and", "or", "to"]
)
def test_whatever_joins_two_provisions_the_second_is_refused(
    reader: CorpusReader, joint: str
) -> None:
    result = reader.validate_citation(f"skatteloven-sktl § 5-12 {joint} 5-14")
    assert "more than one provision" in result["reason"]


@pytest.mark.parametrize("citation", ["barnelova-bl § 43 a og b", "barnelova-bl § 43 a-c"])
def test_a_list_of_lettered_sections_is_refused(reader: CorpusReader, citation: str) -> None:
    assert reader.validate_citation(citation) == _refused(
        "barnelova-bl", f"the citation names more than one provision; {ONE_AT_A_TIME}"
    )


def test_the_double_sign_is_refused_as_before(reader: CorpusReader) -> None:
    assert reader.validate_citation("skatteloven-sktl §§ 5-12 og 5-13") == _refused(
        None, "range citations (§§) are not supported; cite a single § section instead"
    )


# --- a provision that is not an act and one § ---


@pytest.mark.parametrize(
    ("citation", "unread"),
    [
        ("skatteloven-sktl kapittel 999", "kapittel 999"),
        ("skatteloven-sktl kapitlene", "kapitlene"),
        ("kap 5 i skatteloven-sktl", "kap 5"),
        ("skatteloven-sktl artikkel 6", "artikkel 6"),
        ("art. 6 første punktum skatteloven-sktl", "art. 6 første punktum"),
        ("skatteloven-sktl vedlegg", "vedlegg"),
        ("skatteloven-sktl 999-1", "999-1"),
        ("999-1 om skatt, skatteloven-sktl", "999-1 om skatt"),
        ("skatteloven-sktl nr. 5", "nr. 5"),
        ("5 i skatteloven-sktl", "5"),
        ("skatteloven-sktl første ledd", "første ledd"),
        ("skatteloven-sktl annet punktum", "annet punktum"),
        ("skatteloven-sktl bokstav a", "bokstav a"),
        ("paragrafene skatteloven-sktl", "paragrafene"),
        ("skatteloven-sktl § 5-12ø", "§ 5-12ø"),
        ("skatteloven § x", "§ x"),
        ("skatteloven-sktl §", "§"),
        # The English order: "section" is not read as §, so § 5-12 is not confirmed.
        ("skatteloven-sktl section 5-12", "section 5-12"),
        ("section 5-12 of skatteloven-sktl", "section 5-12"),
        ("sec. five of skatteloven-sktl", "sec. five"),
        ("chapter five, skatteloven-sktl", "chapter five"),
        ("article five, skatteloven-sktl", "article five"),
    ],
)
def test_a_provision_that_was_not_read_is_never_confirmed(
    reader: CorpusReader, citation: str, unread: str
) -> None:
    assert reader.validate_citation(citation) == _refused(
        "skatteloven-sktl",
        f"only an act and one § can be checked, and {unread!r} was not read; "
        "write the provision as § and its number, or cite the act alone",
    )


@pytest.mark.parametrize(
    ("citation", "section_id"),
    [("skatteloven-sktl § 5-12a", "5-12a"), ("skatteloven-sktl paragraf 999-1", "999-1")],
)
def test_a_section_the_act_does_not_have_is_refused(
    reader: CorpusReader, citation: str, section_id: str
) -> None:
    result = reader.validate_citation(citation)
    assert (result["valid"], result["section_id"]) == (False, section_id)
    assert result["reason"].startswith(f"section '{section_id}' not found in 'skatteloven-sktl'")
    assert "not_checked" not in result


def test_a_section_with_two_occurrences_is_refused_with_both(reader: CorpusReader) -> None:
    result = reader.validate_citation("førerkortforskriften § 1 første ledd")
    assert (result["valid"], result["section_id"]) == (False, "1")
    assert "occurrence" in result["reason"]


# --- more than one act ---


@pytest.mark.parametrize(
    ("citation", "section_id", "other"),
    [
        ("skatteloven-sktl § 10-3 og husleieloven-husll § 12-3", "10-3", "husleieloven-husll"),
        # The exact address is not the act beside the §, so neither is chosen.
        ("skatteloven § 5-12, jf. opplaeringslova", "5-12", "opplaeringslova"),
        ("opplaeringslova § 1-1 skatteloven-sktl", "1-1", "opplaeringslova"),
        ("skatteloven-sktl og opplaeringslova", None, "opplaeringslova"),
    ],
)
def test_two_acts_are_refused_and_named(
    reader: CorpusReader, citation: str, section_id: str | None, other: str
) -> None:
    reason = f"ambiguous citation: it names more than one act ({other}, skatteloven-sktl)"
    expected = _refused(None, f"{reason}; {ONE_AT_A_TIME}", section_id)
    assert reader.validate_citation(citation) == expected


@pytest.mark.parametrize(
    "citation",
    [
        "opplaeringslova § 1-1, jf. skatteloven-sktl",
        "§ 1-1 opplaeringslova, jf. skatteloven-sktl",
        "§ 1-1 i opplaeringslova, jf. skatteloven-sktl",
        "skatteloven-sktl, jf. opplaeringslova § 1-1",
        "skatteloven-sktl, jf. opplaeringslova (§ 1-1)",
        # Characters that stand for the act and the § inside the reader.
        "opplaeringslova § 1-1, jf. skatteloven-sktl \x01",
        "skatteloven-sktl og \x00 § 1-1 opplaeringslova",
    ],
)
def test_of_several_acts_the_one_beside_the_section_counts(
    reader: CorpusReader, citation: str
) -> None:
    result = reader.validate_citation(citation)
    assert result == _confirmed("opplaeringslova", "1-1", "skatteloven-sktl")


def test_one_section_spelled_two_ways_is_one_provision(reader: CorpusReader) -> None:
    result = reader.validate_citation("barnelova-bl § 43 a og § 43A")
    assert result == _confirmed("barnelova-bl", "43 a", None)


def test_a_lettered_section_joined_to_its_act_with_i_is_beside_it(reader: CorpusReader) -> None:
    result = reader.validate_citation("§ 43 a i barnelova-bl, jf. skatteloven-sktl")
    assert result == _confirmed("barnelova-bl", "43 a", "skatteloven-sktl")


def test_a_second_act_whose_name_several_acts_carry_is_refused(tmp_path: Path) -> None:
    acts = {"skatteloven-sktl": ["5-12"], "skatteloven-2": ["5-12"], "opplaeringslova": ["1-1"]}
    result = _write_corpus(tmp_path, acts).validate_citation(
        "skatteloven § 5-12, jf. opplaeringslova"
    )
    assert result == _refused(
        None,
        "ambiguous citation: 'skatteloven' names 2 acts: skatteloven-sktl, skatteloven-2; "
        "cite the canonical slug",
        "5-12",
    )


# --- hostile length ---


@pytest.fixture(scope="module")
def large_reader(tmp_path_factory: pytest.TempPathFactory) -> CorpusReader:
    """As many acts as the real corpus has, since each is looked for in the text."""
    root = tmp_path_factory.mktemp("large")
    records = {f"nl-{n}": _record(f"forskrift-om-prøving-av-tiltak-{n}-ptl") for n in range(6_000)}
    write_manifest(
        Manifest(generated_at=datetime.now(UTC), documents=records), root / "manifest.json"
    )
    reader = CorpusReader(root)
    reader.validate_citation("forskrift-om-prøving-av-tiltak-1-ptl")
    return reader


@pytest.mark.parametrize("filler", ["skatteloven ", "§ 5-12 ", "(", "\x00", "§ 1 a og ", "1, "])
def test_a_very_long_citation_is_refused_at_once(large_reader: CorpusReader, filler: str) -> None:
    citation = (filler * 100_000)[:100_000]
    started = time.perf_counter()
    result = large_reader.validate_citation(citation)
    assert time.perf_counter() - started < 0.5
    assert result == _refused(
        None,
        "the citation is 100000 characters long and at most 1000 can be checked; " + ONE_AT_A_TIME,
    )


@pytest.mark.parametrize(("length", "valid"), [(1_000, True), (1_001, False)])
def test_a_thousand_characters_can_be_checked(
    reader: CorpusReader, length: int, valid: bool
) -> None:
    """Room for the longest title of a current act: 538 characters on 2026-12-23."""
    citation = " (skatteloven-sktl) § 5-12".rjust(length, "x")
    assert reader.validate_citation(citation)["valid"] is valid
