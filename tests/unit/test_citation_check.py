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
    "straffeloven-strl": ["257"],
    "arveloven": ["5"],
    "ekteskapsloven-el": ["5"],
    "satsforskriften-2025": ["5"],
    "satsforskriften-2026": ["5"],
    "tolltariffen-2026": ["1"],
    "grunnloven-bokmål-grl": ["100"],
    "arbeidsmiljøloven-aml": ["2", "2 A-1"],
}
DOC_IDS = {
    "skatteloven-sktl": "nl-19990326-014",
    "straffeloven-strl": "nl-20050520-028",
    "tolltariffen-2026": "sf-20251210-2500",
    "grunnloven-bokmål-grl": "nl-18140517-000",
}
"""The acts whose date and number a test compares. The others have none to compare."""

ONE_AT_A_TIME = "check one act and one § at a time"


def _write_corpus(
    root: Path, acts: dict[str, list[str]], doc_ids: dict[str, str] | None = None
) -> CorpusReader:
    records = {}
    for number, (slug, sections) in enumerate(acts.items()):
        path = root / "lover" / f"{slug}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        body = "".join(f"### § {section}. Regel\n\nTekst.\n\n" for section in sections)
        path.write_text(f"---\nid: x\n---\n\n# {slug}\n\n{body}", encoding="utf-8")
        records[(doc_ids or {}).get(slug, f"nl-{number}")] = _record(slug)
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
    return _write_corpus(tmp_path_factory.mktemp("corpus"), ACTS, DOC_IDS)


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


@pytest.mark.parametrize("dash", ["\u2013", "\u2212"])
def test_a_dash_behind_the_letter_of_a_chapter_is_read_as_a_hyphen(
    reader: CorpusReader, dash: str
) -> None:
    result = reader.validate_citation(f"arbeidsmiljøloven § 2 A{dash}1 første ledd")
    assert result == _confirmed("arbeidsmiljøloven-aml", "2 A-1", "første ledd")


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
        "forvaltningsloven § 12 i",
        "forvaltningsloven § 12 i.",
        "(forvaltningsloven § 12 i)",
        "§ 12 i (forvaltningsloven)",
        "§ 12 i, forvaltningsloven",
        "forvaltningsloven § 12 i første ledd",
        "forvaltningsloven § 12 i 2. ledd",
        "forvaltningsloven § 12 i nr. 2",
        "forvaltningsloven § 12 i bokstav a",
        "forvaltningsloven § 12 i litra a",
        "§ 12 i siste punktum i forvaltningsloven",
    ],
)
def test_an_i_that_is_not_the_preposition_is_a_letter_of_the_number(
    reader: CorpusReader, citation: str
) -> None:
    """The act has a § 12 and no § 12 i, so nothing is confirmed, as for ``§ 12i``."""
    result = reader.validate_citation(citation)

    assert (result["valid"], result["section_id"]) == (False, "12 i")
    assert result["reason"].startswith("section '12i' not found in 'forvaltningsloven-fvl'")


@pytest.mark.parametrize(
    ("citation", "not_checked"),
    [
        ("§ 5-12 i «skatteloven»", None),
        ('§ 5-12 i "skatteloven-sktl"', None),
        ("skatteloven § 5-12 i bruk", "i bruk"),
        ("skatteloven § 5-12 i «naturalytelser»", "i «naturalytelser"),
        ("§ 5-12 i lov om skatt (skatteloven)", "i lov om skatt"),
        ("§ 5-12 i den norske skatteloven", "i den norske"),
    ],
)
def test_an_i_before_another_word_is_the_preposition(
    reader: CorpusReader, citation: str, not_checked: str | None
) -> None:
    expected = _confirmed("skatteloven-sktl", "5-12", not_checked)
    assert reader.validate_citation(citation) == expected


@pytest.mark.parametrize(
    "citation",
    [
        "straffeprosessloven § 216 i praksis",
        "straffeprosessloven § 216 i gjelder skjult avlytting",
        "§ 216 i lov om rettergang (straffeprosessloven)",
    ],
)
def test_an_i_that_can_be_either_is_refused_when_the_act_has_both(
    reader: CorpusReader, citation: str
) -> None:
    assert reader.validate_citation(citation) == _refused(
        "straffeprosessloven-strpl",
        "ambiguous citation: 'straffeprosessloven-strpl' has both § 216 and § 216 i, and the "
        f"text does not say which is meant; {ONE_AT_A_TIME}",
        "216",
    )


def test_a_section_with_the_letter_i_does_not_stand_in_for_the_one_without(
    reader: CorpusReader,
) -> None:
    result = reader.validate_citation("§ 14 i lov om politiet (politiloven)")

    assert (result["valid"], result["section_id"]) == (False, "14")
    assert result["reason"].startswith("section '14' not found in 'politiloven-politil'")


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
        # An en dash and a minus sign, for the act has a § 5-12.
        "skatteloven-sktl § 5\u201312",
        "§ 5\u221212 i skatteloven",
        "skatteloven paragraf 5\u201312",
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
        ("skatteloven-sktl § 5\u201312 nr. 2\u20133", "nr. 2\u20133"),
        ("skatteloven-sktl § 5-12, 3. ledd", "3. ledd"),
        ("skatteloven-sktl § 5-12, 1. og 2. ledd", "1. og 2. ledd"),
        ("skatteloven-sktl § 5-12 (3)", "(3)"),
        ("skatteloven-sktl § 5-12 første ledd, annet punktum", "første ledd, annet punktum"),
        ("skatteloven-sktl kapittel 5 § 5-12", "kapittel 5"),
        ("skatteloven-sktl § 5-12, 26. mars 1999", "26. mars 1999"),
        ("skatteloven-sktl § 5-12 - i bruk", "i bruk"),
        # The letter i is a letter like any other.
        ("skatteloven-sktl § 5-12 første ledd bokstav i", "første ledd bokstav i"),
        ("skatteloven-sktl § 5-12 litra i", "litra i"),
        ("skatteloven-sktl § 5-12 (i)", "(i)"),
        ("skatteloven-sktl § 5-12 bokstav h og i", "bokstav h og i"),
        ("§ 5-12 bokstav i skatteloven-sktl", "bokstav i"),
        ("§ 5-12 bokstav i i skatteloven-sktl", "bokstav i"),
        ("§ 5-12 bokstav h og i skatteloven-sktl", "bokstav h og i"),
        ("§ 5-12 bokstav g, h, i skatteloven-sktl", "bokstav g, h, i"),
        ("§ 5-12 bokstav h eller i skatteloven-sktl", "bokstav h eller i"),
        ("§ 5-12 bokstav h samt i skatteloven-sktl", "bokstav h samt i"),
        ("§ 5-12 bokstav a til i skatteloven-sktl", "bokstav a til i"),
        ("§ 5-12 bokstav a - i skatteloven-sktl", "bokstav a - i"),
        ("§ 5-12 litra i skatteloven-sktl", "litra i"),
        # Here it is the preposition.
        ("§ 5-12 bokstav h i skatteloven-sktl", "bokstav h"),
        ("§ 5-12 tredje ledd, i skatteloven-sktl", "tredje ledd"),
        # And here it begins an abbreviation: in fine, i henhold til.
        ("skatteloven-sktl § 5-12 i.f.", "i.f."),
        ("§ 5-12 i.f. i skatteloven-sktl", "i.f."),
        ("§ 5-12 i.h.t. skatteloven-sktl", "i.h.t."),
        ("i henhold til skatteloven-sktl § 5-12", "i henhold til"),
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


@pytest.mark.parametrize("part", ["ledd", "punktum", "punkt", "setning", "strekpunkt", "avsnitt"])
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
        ("skatteloven av 26. mars 1999 nr. 14", "skatteloven-sktl", None),
        ("skatteloven (26.03.1999 nr 14)", "skatteloven-sktl", None),
        ("skatteloven (LOV-1999-03-26-14)", "skatteloven-sktl", None),
        ("skatteloven (1999-03-26 nr. 14)", "skatteloven-sktl", None),
        ("skatteloven (1999)", "skatteloven-sktl", None),
        # This act has no date to compare with, so the year was not checked.
        ("husleieloven (1999)", "husleieloven-husll", "(1999)"),
        ("husleieloven av 26. mars 1999 nr. 17", "husleieloven-husll", "26. mars 1999 nr. 17"),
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


# --- the date and number of the act ---


@pytest.mark.parametrize(
    "citation",
    [
        "straffeloven av 20. mai 2005 nr. 28 § 257",
        "straffeloven av 20 mai 2005 § 257",
        "strl. (20.05.2005 nr. 28) § 257",
        "straffeloven (2005-05-20) § 257",
        "straffeloven (LOV-2005-05-20-28) § 257",
        "straffeloven (lov nr. 28 av 20. mai 2005) § 257",
        "straffeloven, lov av 20. mai 2005 nr. 28, § 257",
        "straffeloven of 20 May 2005 No. 28 § 257",
        "straffeloven 2005 § 257",
        "straffeloven (2005) § 257",
        "straffeloven av 2005 nr. 28 § 257",
        "straffeloven nr. 28 § 257",
        "§ 257 i straffeloven av 2005",
        "§ 257 i lov 20. mai 2005 nr. 28 (straffeloven)",
        "straffeloven § 257 (LOV-2005-05-20-28)",
        "Etter lov 20. mai 2005 nr. 28 (straffeloven) § 257",
    ],
)
def test_the_date_and_number_of_the_act_are_part_of_its_name(
    reader: CorpusReader, citation: str
) -> None:
    assert reader.validate_citation(citation) == _confirmed("straffeloven-strl", "257", None)


@pytest.mark.parametrize(
    "word", ["i", "jf.", "jfr.", "etter", "iht.", "ifølge", "se", "see", "under"]
)
def test_a_word_may_lead_to_the_date_of_the_act(reader: CorpusReader, word: str) -> None:
    result = reader.validate_citation(f"{word} lov 20. mai 2005 nr. 28 (straffeloven) § 257")
    assert result == _confirmed("straffeloven-strl", "257", None)


@pytest.mark.parametrize(
    ("citation", "said"),
    [
        ("straffeloven av 22. mai 1902 nr. 10 § 257", "22. mai 1902 nr. 10"),
        ("straffeloven av 22 mai 1902 § 257", "22 mai 1902"),
        ("strl. (22.05.1902 nr. 10) § 257", "22.05.1902 nr. 10"),
        ("straffeloven (1902-05-22) § 257", "1902-05-22"),
        ("straffeloven (LOV-1902-05-22-10) § 257", "1902-05-22-10"),
        ("straffeloven (lov nr. 10 av 22. mai 1902) § 257", "nr. 10 av 22. mai 1902"),
        ("straffeloven 1902 § 257", "1902"),
        ("straffeloven (1902) § 257", "1902"),
        ("straffeloven av 1902 nr. 10 § 257", "1902 nr. 10"),
        ("straffeloven nr. 10 § 257", "nr. 10"),
        ("§ 257 i straffeloven av 1902", "1902"),
        ("§ 257 i lov 22. mai 1902 nr. 10 (straffeloven)", "22. mai 1902 nr. 10"),
        ("lov av 22. mai 1902 nr. 10 om straff (straffeloven) § 257", "22. mai 1902 nr. 10"),
        ("straffeloven § 257 (LOV-1902-05-22-10)", "1902-05-22-10"),
        # One part that differs is enough.
        ("straffeloven av 20. mai 2005 nr. 27 § 257", "20. mai 2005 nr. 27"),
        ("straffeloven av 21. mai 2005 § 257", "21. mai 2005"),
        ("straffeloven av 20. juni 2005 § 257", "20. juni 2005"),
        ("straffeloven (LOV-2005-05-20-27) § 257", "2005-05-20-27"),
    ],
)
def test_a_date_or_number_of_another_act_is_refused(
    reader: CorpusReader, citation: str, said: str
) -> None:
    """The penal code of 1902 had a § 257 too, and it is not the one of 2005."""
    assert reader.validate_citation(citation) == _refused(
        None,
        f"the citation says {said!r}, but 'straffeloven-strl' is the act of 2005-05-20 nr. 28; "
        "check which act is meant",
        "257",
    )


def test_an_act_alone_is_refused_with_the_date_of_another(reader: CorpusReader) -> None:
    assert reader.validate_citation("grunnloven-bokmål-grl av 1918") == _refused(
        None,
        "the citation says '1918', but 'grunnloven-bokmål-grl' is the act of 1814-05-17; "
        "check which act is meant",
    )


@pytest.mark.parametrize("year", ["2026", "(2026)", "(2025)", "av 10. desember 2025 nr. 2500"])
def test_the_year_in_the_address_of_an_act_is_no_contradiction(
    reader: CorpusReader, year: str
) -> None:
    """The customs tariff of 2026 was adopted in 2025."""
    result = reader.validate_citation(f"tolltariffen {year} § 1")
    assert result == _confirmed("tolltariffen-2026", "1", None)


@pytest.mark.parametrize(
    ("citation", "not_checked"),
    [
        ("skatteloven for inntektsåret 2020 § 5-12", "for inntektsåret 2020"),
        ("skatteloven (sist endret 2024) § 5-12", "(sist endret 2024)"),
        ("skatteloven § 5-12 (2024)", "(2024)"),
        ("skatteloven § 5-12, 20. mai 2005", "20. mai 2005"),
        ("skatteloven § 5-12, jf. lov 20. mai 2005 nr. 28", "lov 20. mai 2005 nr. 28"),
        (
            "skatteloven § 5-12 endret ved lov 20. mai 2005 nr. 28",
            "endret ved lov 20. mai 2005 nr. 28",
        ),
        (
            "lov 26. mars 1999 nr. 14 om skatt (skatteloven) § 5-12 annet ledd",
            "om skatt; annet ledd",
        ),
        ("Forskrift til skatteloven av 26. mars 1999 nr. 14 § 5-12", "Forskrift til"),
    ],
)
def test_a_date_that_is_not_beside_the_act_is_handed_back(
    reader: CorpusReader, citation: str, not_checked: str
) -> None:
    expected = _confirmed("skatteloven-sktl", "5-12", not_checked)
    assert reader.validate_citation(citation) == expected


@pytest.mark.parametrize(
    "citation",
    ["lov 17. juni 2005 nr. 62 § 14-9", "LOV-2005-06-17-62-§14-9", "§ 14-9 i lov av 17.06.2005"],
)
def test_an_act_named_by_its_date_alone_is_told_how_acts_are_looked_up(
    reader: CorpusReader, citation: str
) -> None:
    assert reader.validate_citation(citation) == _refused(
        None,
        "ambiguous citation: § 14-9 found, but an act is looked up by its slug or short name, "
        "not by its date and number; many acts have a section by that id",
        "14-9",
    )


def test_a_date_alone_is_told_how_acts_are_looked_up(reader: CorpusReader) -> None:
    assert reader.validate_citation("lov 17. juni 2005 nr. 62") == _refused(
        None,
        "could not parse citation 'lov 17. juni 2005 nr. 62': no § id and no known slug found, "
        "and an act is looked up by its slug or short name, not by its date and number",
    )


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
        "skatteloven-sktl § 5-12 \u2212 5-14",
        # Dashes inside a number, but the act has no § 5-11 and no § 5-12-5-14.
        "skatteloven-sktl § 5\u201311",
        "skatteloven-sktl § 5\u221211",
        "§ 5\u201312\u20135\u201314 i skatteloven-sktl",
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


@pytest.mark.parametrize("second", ["5-14", "6"])
@pytest.mark.parametrize(
    "joint", ["/", ";", "&", "+", "\u2014", "eller", "samt", "jfr.", "and", "or", "to"]
)
def test_whatever_joins_two_provisions_the_second_is_refused(
    reader: CorpusReader, joint: str, second: str
) -> None:
    result = reader.validate_citation(f"skatteloven-sktl § 5-12 {joint} {second}")
    assert "more than one provision" in result["reason"]


@pytest.mark.parametrize("joint", ["og", "eller", "samt", "and", "or", "jf.", "jfr."])
def test_a_second_provision_behind_a_part_of_the_first_is_refused(
    reader: CorpusReader, joint: str
) -> None:
    result = reader.validate_citation(f"skatteloven-sktl § 5-12 første ledd {joint} 5-14")
    assert "more than one provision" in result["reason"]


@pytest.mark.parametrize(
    "citation",
    [
        "barnelova-bl § 43 a og b",
        "barnelova-bl § 43 a eller b",
        "barnelova-bl § 43 a samt b",
        "barnelova-bl § 43 a til c",
        "barnelova-bl § 43 a-c",
        "barnelova-bl § 43 a og i",
        "barnelova-bl § 43 i og 44",
        "barnelova-bl § 43 i flg.",
        "barnelova-bl § 43 i ff.",
    ],
)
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
        ("artiklene om skatt i skatteloven-sktl", "artiklene om skatt"),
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
        ("section five of skatteloven-sktl", "section five"),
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


@pytest.mark.parametrize(
    "citation",
    [
        "ekteskapsloven § 5, arveloven",
        "ekteskapsloven § 5. Arveloven gjelder tilsvarende.",
        "arveloven § 5 (ekteskapsloven)",
        "arveloven § 5 i ekteskapsloven",
        "«ekteskapsloven» § 5 arveloven",
        "ekteskapsloven-el § 5, arveloven",
        # The date belongs to the name before it.
        "ekteskapsloven av 4. juli 1991 nr. 47 § 5, arveloven",
        "ekteskapsloven (1991) § 5, arveloven",
    ],
)
def test_an_act_on_each_side_of_the_section_is_refused(reader: CorpusReader, citation: str) -> None:
    """One is named by its address and one by its short name; the § can be of either."""
    reason = "ambiguous citation: it names more than one act (arveloven, ekteskapsloven-el)"
    assert reader.validate_citation(citation) == _refused(None, f"{reason}; {ONE_AT_A_TIME}", "5")


def test_a_name_several_acts_carry_counts_on_the_other_side_too(reader: CorpusReader) -> None:
    assert reader.validate_citation("satsforskriften § 5, arveloven") == _refused(
        None,
        "ambiguous citation: 'satsforskriften' names 2 acts: satsforskriften-2025, "
        "satsforskriften-2026; cite the canonical slug",
        "5",
    )


@pytest.mark.parametrize(
    ("citation", "name"),
    [
        ("ekteskapslova § 5, arveloven", "ekteskapslova"),
        ("Ekteskapslovens § 5, jf. arveloven", "Ekteskapslovens"),
        ("§ 5 i gravferdsloven, jf. arveloven", "gravferdsloven"),
        ("arveloven § 5 (testamentsforskrifta)", "testamentsforskrifta"),
        ("arveloven § 5 (tjenestereglementet)", "tjenestereglementet"),
        ("arveloven § 5 (påtaleinstruksen)", "påtaleinstruksen"),
        # Two words that share their ending are one name.
        ("plan- og bygningsloven § 5, arveloven", "bygningsloven"),
        ("arveloven § 5 i plan- og bygningsloven", "bygningsloven"),
        ("arveloven § 5, plan- eller bygningsloven", "bygningsloven"),
    ],
)
def test_an_unknown_name_of_an_act_beside_the_section_is_refused(
    reader: CorpusReader, citation: str, name: str
) -> None:
    assert reader.validate_citation(citation) == _refused(
        None,
        f"ambiguous citation: {name!r} stands beside the §, and the slug 'arveloven' does not "
        f"carry that name; {ONE_AT_A_TIME}",
        "5",
    )


@pytest.mark.parametrize(
    ("citation", "slug", "section_id", "not_checked"),
    [
        ("arveloven § 5, jf. ekteskapsloven", "arveloven", "5", "ekteskapsloven"),
        ("arveloven § 5 og ekteskapsloven", "arveloven", "5", "ekteskapsloven"),
        (
            "arveloven § 5 første ledd, ekteskapsloven",
            "arveloven",
            "5",
            "første ledd, ekteskapsloven",
        ),
        # The name of the act itself with another ending, and no name at all.
        ("skattelovens § 5-12 (skatteloven-sktl)", "skatteloven-sktl", "5-12", "skattelovens"),
        ("skattelova § 5-12 (skatteloven)", "skatteloven-sktl", "5-12", "skattelova"),
        ("Grunnlova § 100 (grunnloven-bokmål-grl)", "grunnloven-bokmål-grl", "100", "Grunnlova"),
        ("lovens § 5, arveloven", "arveloven", "5", "lovens"),
        ("arveloven § 5 i arve- og skiftesaker", "arveloven", "5", "i arve- og skiftesaker"),
    ],
)
def test_another_word_beside_the_section_does_not_unsettle_the_act(
    reader: CorpusReader, citation: str, slug: str, section_id: str, not_checked: str
) -> None:
    assert reader.validate_citation(citation) == _confirmed(slug, section_id, not_checked)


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
