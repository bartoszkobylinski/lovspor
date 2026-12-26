"""What ``validate_citation`` reads in a citation, and what it says about the rest.

One act and one § are checked. A citation that names more is refused, and
words beside the § that nothing checked come back in ``not_checked``, so a
``valid: true`` never covers more than was looked up.
"""

import json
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
    "personopplysningsloven": ["1"],
    "ekteskapsloven-el": ["5"],
    "satsforskriften-2025": ["5"],
    "satsforskriften-2026": ["5"],
    "tolltariffen-2026": ["1"],
    "grunnloven-bokmål-grl": ["100"],
    "arbeidsmiljøloven-aml": ["2", "2 A-1"],
    "plan-og-bygningsloven-pbl": ["1-1"],
    "psykisk-helsevernloven-phvl": ["3-2"],
    "stortingets-forretningsorden": ["5"],
    "medisinf-rforskriften": ["5"],
    "se-loven": ["5"],
    "lar-forskriften": ["5"],
    "aksjeloven-asl": ["5-1"],
    "allmennaksjeloven-asal": ["5-1"],
    "forskrift-om-skifte-asal": ["1"],
    "skifteopphevingsloven": ["5"],
    "nav-loven": ["14 a"],
    "forskrift-om-planter-gmo": ["1"],
}
TITLES = {
    "arveloven": "Lov om arv, dødsboskifte og pliktdel m.m. (arveloven)",
    "skifteopphevingsloven": "Lov om oppheving av lov om skifte og andre lover",
    "forskrift-om-skifte-asal": "Overgangsregler til lov 14. juni 2019 nr. 21 om arv. Oslo m.v.",
    "nav-loven": "Lov om velferdsforvaltningen (arbeids- og velferdsforvaltningsloven) [Nav-loven]",
    "forskrift-om-planter-gmo": "Forskrift etter lov om gener (genloven) (planteforskriften)",
    "forskrift-om-rentesats": "Forskrift om sats etter arveloven § 5 og §§ 2-1 og 3-4 i lov "
    "26. mars 1999 nr. 14 om skatt (skatteloven).",
    "deleg-til-arbeidstilsynet-etter-aml": "Delegering etter arbeidsmiljøloven § 5",
    "forskrift-om-tvisteløsning-etter-aml": "Forskrift om tvisteløsning etter arbeidsmiljøloven",
    "overgangsregler-til-arveloven": "Overgangsregler til lov om endringer i arveloven (skifte)",
    "gebyrforskriften": "Forskrift om gebyr etter arveloven § 5 (gebyrforskriften)",
    "takstforskriften": "Forskrift om takst etter arveloven § 5 (takstforskriften) m.m.",
    "overgangsregler-om-gebyr": "Overgangsregler til forskrift om gebyr etter arveloven § 5 "
    "(gebyrforskriften)",
}
"""The acts whose title a test compares. The others have their slug for a title."""
DOC_IDS = {
    "skatteloven-sktl": "nl-19990326-014",
    "straffeprosessloven-strpl": "nl-19810522-025",
    "plan-og-bygningsloven-pbl": "nl-20080627-071",
    "straffeloven-strl": "nl-20050520-028",
    "tolltariffen-2026": "sf-20251210-2500",
    "grunnloven-bokmål-grl": "nl-18140517-000",
    "forskrift-om-skifte-asal": "sf-20201211-2720",
    "forskrift-om-planter-gmo": "sf-20011221-1603",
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
        title=TITLES.get(slug, slug),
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
        ("§ 216 i [strpl.](lov/1981-05-22-25)", "straffeprosessloven-strpl", "216", None),
        ("§ 216 i `straffeprosessloven-strpl`", "straffeprosessloven-strpl", "216", None),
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
        ("§ 5-12 i 'skatteloven'", None),
        ("§ 5-12 i `skatteloven-sktl`", None),
        ("§ 5-12 i [skatteloven](lov/1999-03-26-14)", None),
        ("skatteloven § 5-12 i 2023", "i 2023"),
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
        "straffeprosessloven § 216 i 2023",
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
        "§ 5-12 \u2013 skatteloven",
        "## Skatteloven § 5-12",
        "| skatteloven | § 5-12 |",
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
        ("jfr.", "in"),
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
        ("forskrift etter skatteloven § 5-12", "forskrift"),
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
        ("Lov om 3 tiltak (skatteloven-sktl)", "skatteloven-sktl", "Lov om 3 tiltak"),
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
        "straffeloven nr. 28 § 257 (LOV-2005-05-20-28)",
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
        ("straffeloven (LOV-1902-05-22-10) § 257", "LOV-1902-05-22-10"),
        ("straffeloven (lov nr. 10 av 22. mai 1902) § 257", "lov nr. 10 av 22. mai 1902"),
        ("straffeloven 1902 § 257", "1902"),
        ("straffeloven (1902) § 257", "1902"),
        ("straffeloven av 1902 nr. 10 § 257", "1902 nr. 10"),
        ("straffeloven nr. 10 § 257", "nr. 10"),
        ("§ 257 i straffeloven av 1902", "1902"),
        ("§ 257 i lov 22. mai 1902 nr. 10 (straffeloven)", "lov 22. mai 1902 nr. 10"),
        ("lov av 22. mai 1902 nr. 10 om straff (straffeloven) § 257", "lov av 22. mai 1902 nr. 10"),
        ("straffeloven § 257 (LOV-1902-05-22-10)", "LOV-1902-05-22-10"),
        # In front of the name in brackets, wherever that stands in the text.
        ("Med hjemmel i lov 22. mai 1902 nr. 10 (straffeloven) § 257", "lov 22. mai 1902 nr. 10"),
        (
            "Fastsatt etter lov 22. mai 1902 nr. 10 om straff («straffeloven») § 257",
            "lov 22. mai 1902 nr. 10",
        ),
        # Behind the title, and whatever stands before the name.
        ("Lov om straff m.m. av 22. mai 1902 nr. 10 (straffeloven) § 257", "22. mai 1902 nr. 10"),
        ("Med hjemmel i lov 22. mai 1902 nr. 10, straffeloven § 257", "lov 22. mai 1902 nr. 10"),
        (
            'Gitt i lov 22. mai 1902 nr. 10 (heretter kalt "straffeloven") § 257',
            "lov 22. mai 1902 nr. 10",
        ),
        (
            "Lov om straff av 22. mai 1902 nr. 10 (heretter straffeloven) § 257",
            "22. mai 1902 nr. 10",
        ),
        # Right before the §, which is then a § of the act of that date.
        ("straffeloven, jf. lov 22. mai 1902 nr. 10 § 257", "lov 22. mai 1902 nr. 10"),
        ("straffeloven og lov 22. mai 1902 nr. 10 om straff § 257", "lov 22. mai 1902 nr. 10"),
        # One part that differs is enough.
        ("straffeloven av 20. mai 2005 nr. 27 § 257", "20. mai 2005 nr. 27"),
        ("straffeloven av 21. mai 2005 § 257", "21. mai 2005"),
        ("straffeloven av 20. juni 2005 § 257", "20. juni 2005"),
        ("straffeloven (LOV-2005-05-20-27) § 257", "LOV-2005-05-20-27"),
        # A regulation may have the date and number of a law.
        ("straffeloven (FOR-2005-05-20-28) § 257", "FOR-2005-05-20-28"),
        ("forskrift 20. mai 2005 nr. 28 (straffeloven) § 257", "forskrift 20. mai 2005 nr. 28"),
    ],
)
def test_a_date_or_number_of_another_act_is_refused(
    reader: CorpusReader, citation: str, said: str
) -> None:
    """The penal code of 1902 had a § 257 too, and it is not the one of 2005."""
    assert reader.validate_citation(citation) == _refused(
        "straffeloven-strl",
        f"the citation says {said!r}, but 'straffeloven-strl' is the law of 2005-05-20 nr. 28; "
        "check which act is meant",
    )


def test_an_act_alone_is_refused_with_the_date_of_another(reader: CorpusReader) -> None:
    assert reader.validate_citation("grunnloven-bokmål-grl av 1918") == _refused(
        "grunnloven-bokmål-grl",
        "the citation says '1918', but 'grunnloven-bokmål-grl' is the law of 1814-05-17; "
        "check which act is meant",
    )


def test_a_regulation_whose_title_names_a_law_is_not_that_law(reader: CorpusReader) -> None:
    title = "Forskrift til lov 20. mai 2005 nr. 28 om straff"
    result = reader.validate_citation(f"{title} (tolltariffen-2026) § 1")
    assert result == _confirmed("tolltariffen-2026", "1", title)


@pytest.mark.parametrize(
    "title",
    [
        "Forskrift om toll etter lov om straff av 22. mai 1902 nr. 10",
        "Forskrift om nordisk konvensjon 6. februar 1931 nr. 1 mellom Norge og Sverige",
        "Forskrift om avtale av 11. desember 2008 nr. 36",
        "Forskrift om samvirke mellom matvareloven 14. juni 1985 nr. 77 og andre lover",
    ],
)
def test_the_date_of_what_a_title_names_is_not_that_of_the_regulation(
    reader: CorpusReader, title: str
) -> None:
    result = reader.validate_citation(f"{title} (tolltariffen-2026) § 1")
    assert result == _confirmed("tolltariffen-2026", "1", title)


def test_the_section_right_behind_a_law_is_not_one_of_the_regulation(reader: CorpusReader) -> None:
    result = reader.validate_citation("tolltariffen-2026, jf. lov 20. mai 2005 nr. 28 § 1")
    assert (result["valid"], result["slug"]) == (False, "tolltariffen-2026")
    assert result["reason"].startswith("the citation says 'lov 20. mai 2005 nr. 28', but")


def test_a_regulation_is_not_the_law_of_its_date(reader: CorpusReader) -> None:
    assert reader.validate_citation("tolltariffen-2026 (LOV-2025-12-10-2500) § 1") == _refused(
        "tolltariffen-2026",
        "the citation says 'LOV-2025-12-10-2500', but 'tolltariffen-2026' is the regulation of "
        "2025-12-10 nr. 2500; check which act is meant",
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
        ("Lov om skatt av 26. mars 1999 nr. 14 (skatteloven) § 5-12", "Lov om skatt"),
        # The date of a treaty, and no number that says it is an act's.
        (
            "Lov om avtalen av 16. april 2021 (skatteloven) § 5-12",
            "Lov om avtalen av 16. april 2021",
        ),
        (
            "skatteloven (endret ved lov 20. mai 2005 nr. 28) § 5-12",
            "(endret ved lov 20. mai 2005 nr. 28)",
        ),
        ("skatteloven nr. 14 § 5-12 (LOV-1999-03-26-14) første ledd", "første ledd"),
        ("skatteloven nr. 14 § 5-12, lov 26. mars 1999, 258", "258"),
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
    ("citation", "not_checked"),
    [
        ("skatteloven § 5-12, jf. opplaeringslova", "opplaeringslova"),
        ("skatteloven § 5-12, jf. husleieloven", "husleieloven"),
        ("skatteloven § 5-12, jf. husll.", "husll."),
        ("sktl. § 5-12, jf. opplaeringslova", "opplaeringslova"),
        ("sktl. § 5-12, jf. husleieloven", "husleieloven"),
        ("sktl. § 5-12, jf. husll.", "husll."),
        ("skatteloven-sktl § 5-12, jf. husleieloven", "husleieloven"),
        ("skatteloven-sktl § 5-12, jf. husll.", "husll."),
        ("skatteloven § 5-12 første ledd, jf. husleieloven", "første ledd, jf. husleieloven"),
        ("skatteloven av 26. mars 1999 nr. 14 § 5-12, jf. husleieloven", "husleieloven"),
        ("skatteloven § 5-12 og husleieloven", "husleieloven"),
        ("§ 5-12 i skatteloven, jf. husleieloven", "husleieloven"),
        ("§ 5-12 første ledd i skatteloven, jf. husll.", "første ledd; husll."),
        ("husleieloven, jf. skatteloven § 5-12", "husleieloven"),
        # Nothing looks the other act up, so its name may be one of several acts.
        ("skatteloven § 5-12, jf. satsforskriften", "satsforskriften"),
    ],
)
def test_the_act_beside_the_section_counts_whatever_kind_of_name_each_act_has(
    reader: CorpusReader, citation: str, not_checked: str
) -> None:
    expected = _confirmed("skatteloven-sktl", "5-12", not_checked)
    assert reader.validate_citation(citation) == expected


BOTH_ACTS = "'skatteloven' names skatteloven-sktl; 'husleieloven' names husleieloven-husll"


@pytest.mark.parametrize(
    ("citation", "reason"),
    [
        ("skatteloven § 5-12, husleieloven", f"{BOTH_ACTS}; cite the canonical slug"),
        ("skatteloven § 5-12 (husleieloven)", f"{BOTH_ACTS}; cite the canonical slug"),
        ("skatteloven § 5-12, jf. husleieloven § 12-3", f"{BOTH_ACTS}; cite the canonical slug"),
        (
            "skatteloven, særlig § 5-12, husleieloven",
            f"it names more than one act (husleieloven-husll, skatteloven-sktl); {ONE_AT_A_TIME}",
        ),
        (
            "satsforskriften § 5-12, jf. skatteloven",
            "'satsforskriften' names satsforskriften-2025, satsforskriften-2026; 'skatteloven' "
            "names skatteloven-sktl; cite the canonical slug",
        ),
    ],
)
def test_two_short_names_are_refused_where_either_act_can_have_the_section(
    reader: CorpusReader, citation: str, reason: str
) -> None:
    expected = _refused(None, f"ambiguous citation: {reason}", "5-12")
    assert reader.validate_citation(citation) == expected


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
        ("helse- og omsorgstjenesteloven § 5, arveloven", "omsorgstjenesteloven"),
        ("arveloven § 5 i helse- og omsorgstjenesteloven", "omsorgstjenesteloven"),
        ("arveloven § 5, plan- eller bygningsloven", "bygningsloven"),
        # Its letters stand inside "bygningsloven", but its name does not begin there.
        ("ningsloven § 5, jf. arveloven", "ningsloven"),
        # A slug the corpus does not have.
        ("arveloven, jf. ekteskapsloven-ekt § 5", "ekteskapsloven-ekt"),
        ("arveloven, jf. forskrift-om-skifte-av-dødsbo § 5", "forskrift-om-skifte-av-dødsbo"),
        ("§ 5 i lov-om-skifte, jf. arveloven", "lov-om-skifte"),
        ("§ 5 (forskr-om-skifte), jf. arveloven", "forskr-om-skifte"),
        ("§ 5 i vedtak-om-skifte, jf. arveloven", "vedtak-om-skifte"),
        ("arveloven, jf. bergverksordning-for-svalbard § 5", "bergverksordning-for-svalbard"),
        ("arveloven, jf. forskrift-om-skifte-2026 § 5", "forskrift-om-skifte-2026"),
        ("arveloven, jf. tariff-av-2026-12-21 § 5", "tariff-av-2026-12-21"),
        ("arveloven § 5, endringslov-til-skifteloven-2026", "endringslov-til-skifteloven-2026"),
        # A document id that is not the one of the act.
        ("nl-19670210-000 § 5, jf. arveloven", "nl-19670210-000"),
        ("arveloven § 5, sf-20120323-0248", "sf-20120323-0248"),
        # Neither is beside the §, or the act stands behind a pause.
        ("§ 5 første ledd i gravferdsloven, jf. arveloven", "gravferdsloven"),
        ("§ 5 bokstav a i vedtak-om-skifte, jf. arveloven", "vedtak-om-skifte"),
        ("gravferdsloven kapittel 2 § 5, jf. arveloven", "gravferdsloven"),
        ("vedtak-om-skifte kapittel 2 § 5, jf. arveloven", "vedtak-om-skifte"),
        ("vedtak-om-skifte (2025) § 5, jf. arveloven", "vedtak-om-skifte"),
        ("arveloven; vedtak-om-skifte, § 5", "vedtak-om-skifte"),
        ("arveloven (jf. vedtak-om-skifte) § 5", "vedtak-om-skifte"),
        ("§ 5 vedtak-om-skifte, jf. arveloven", "vedtak-om-skifte"),
        ("I vedtak-om-skifte heter det i § 5: «jf. arveloven»", "vedtak-om-skifte"),
        ("gravferdsloven, særlig § 5, arveloven", "gravferdsloven"),
        ("gravferdsloven, særlig § 5 \u2013 arveloven", "gravferdsloven"),
        ("gravferdsloven, særlig § 5 / arveloven", "gravferdsloven"),
        ("gravferdsloven, reglene om pliktdel § 5, arveloven", "gravferdsloven"),
        ("I gravferdsloven heter det i § 5: «jf. arveloven»", "gravferdsloven"),
        ("Etter arveloven kan § 5 fravikes i en særlov.", "særlov"),
    ],
)
def test_an_unknown_name_of_an_act_that_can_have_the_section_is_refused(
    reader: CorpusReader, citation: str, name: str
) -> None:
    assert reader.validate_citation(citation) == _refused(
        None,
        f"ambiguous citation: the § can be one of {name!r}, and the slug 'arveloven' does not "
        f"carry that name; {ONE_AT_A_TIME}",
        "5",
    )


@pytest.mark.parametrize(
    ("citation", "section_id", "not_checked"),
    [
        ("gravferdsloven og arveloven § 5", "5", "gravferdsloven"),
        ("§ 5 i arveloven, jf. gravferdsloven", "5", "gravferdsloven"),
        ("§ 5 første ledd i arveloven, etter covid-19", "5", "første ledd; covid-19"),
        ("§ 5 første ledd i arveloven, jf. forskriften", "5", "første ledd; forskriften"),
        ("arveloven, jf. gravferdsloven", None, "gravferdsloven"),
    ],
)
def test_an_unknown_name_that_cannot_have_the_section_is_handed_back(
    reader: CorpusReader, citation: str, section_id: str | None, not_checked: str
) -> None:
    assert reader.validate_citation(citation) == _confirmed("arveloven", section_id, not_checked)


@pytest.mark.parametrize(
    ("citation", "slug", "section_id", "not_checked"),
    [
        # "§ 5 i ACT" says whose § it is, whatever stands before it or behind the act.
        ("føre-var-prinsippet, § 5 i arveloven", "arveloven", "5", "føre-var-prinsippet"),
        ("føre-var-prinsippet § 5 i arveloven", "arveloven", "5", "føre-var-prinsippet"),
        ("HR-2018-580-A, § 5-12 i skatteloven", "skatteloven-sktl", "5-12", "HR-2018-580-A"),
        (
            "HR-2018-580-A om § 5-12 første ledd i skatteloven",
            "skatteloven-sktl",
            "5-12",
            "HR-2018-580-A om; første ledd",
        ),
        ("Haagkonvensjonen § 5 i arveloven", "arveloven", "5", "Haagkonvensjonen"),
        ("§ 5 nr. 2 bokstav a og b i arveloven", "arveloven", "5", "nr. 2 bokstav a og b"),
        (
            "§ 5 «Pliktdel» i arveloven, jf. skifteloven",
            "arveloven",
            "5",
            "Pliktdel; skifteloven",
        ),
        (
            "§ 5 første ledd (sørge-for-ansvaret) i arveloven om arbeidsreglement",
            "arveloven",
            "5",
            "første ledd (sørge-for-ansvaret); om arbeidsreglement",
        ),
        # The act stands beside the §, and what stands before it can be a word of its title, its
        # short form, or a judgment, which has no §.
        ("Pliktdel § 5 (arveloven)", "arveloven", "5", "Pliktdel"),
        ("arvel. § 5 (arveloven)", "arveloven", "5", "arvel."),
        ("arvel. § 5, arveloven", "arveloven", "5", "arvel."),
        ("popplyl. § 1 personopplysningsloven", "personopplysningsloven", "1", "popplyl."),
        ("§ 5-12 i sktl, skatteloven", "skatteloven-sktl", "5-12", "i sktl"),
        ("HR-2018-580-A § 5 (arveloven)", "arveloven", "5", "HR-2018-580-A"),
        (
            "Etter lov om skifte er § 5 (arveloven) sentral",
            "arveloven",
            "5",
            "lov om skifte er; sentral",
        ),
    ],
)
def test_the_act_that_the_section_is_said_to_be_in_counts(
    reader: CorpusReader, citation: str, slug: str, section_id: str, not_checked: str
) -> None:
    assert reader.validate_citation(citation) == _confirmed(slug, section_id, not_checked)


@pytest.mark.parametrize(
    ("citation", "title"),
    [
        ("Lov om ekteskap § 5, jf. arveloven", "Lov om ekteskap"),
        ("Lov om ekteskap § 5, arveloven", "Lov om ekteskap"),
        ("Lov om arveavgift § 5, arveloven", "Lov om arveavgift"),
        ("§ 5 i lov om ekteskap, jf. lov om arv (arveloven)", "lov om ekteskap"),
        ("§ 5 i lov om ekteskap og lov om arv (arveloven)", "lov om ekteskap og"),
        ("Lov om ekteskap § 5, jf. lov om arv (arveloven)", "Lov om ekteskap"),
        ("Mellombels forskrift om skifte § 5, jf. arveloven", "Mellombels forskrift om skifte"),
        ("Lov um ektefolk § 5, jf. arveloven", "Lov um ektefolk"),
        ("Loven om ekteskap, særlig § 5, jf. arveloven", "Loven om ekteskap"),
        ("§ 5 i ny lov om ekteskap, jf. arveloven", "lov om ekteskap"),
        ("arveloven, jf. lov om ekteskap § 5", "lov om ekteskap"),
        ("arveloven og forskrift om skifte av dødsbo § 5", "forskrift om skifte av dødsbo"),
        ("§ 5 i lov om ekteskap, jf. arveloven", "lov om ekteskap"),
        ("§ 5 første ledd i lov om ekteskap og arveloven", "lov om ekteskap og"),
        ("§ 5 lov om ekteskap, jf. arveloven", "lov om ekteskap"),
        ("§ 5 (lov om ekteskap), jf. arveloven", "lov om ekteskap"),
        ("§ 5 forskrift om skifte, jf. arveloven", "forskrift om skifte"),
        ("§ 5 første ledd forskrift om skifte, jf. arveloven", "forskrift om skifte"),
        ("§ 5 i den nye loven om ekteskap, jf. arveloven", "loven om ekteskap"),
        ("arveloven, jf. § 5 i lov om ekteskap", "lov om ekteskap"),
        ("§ 5 i lov om ekteskap. Skifte (arveloven)", "lov om ekteskap"),
        ("Midlertidig forskrift om skifte § 5, jf. arveloven", "Midlertidig forskrift om skifte"),
        ("Stortingsvedtak om avgift for 2026 § 5, jf. arveloven", "Stortingsvedtak om avgift for"),
        ("Forskrifter for tilfluktsrom. § 5, jf. arveloven", "Forskrifter for tilfluktsrom"),
        ("Instruks for lensmenn mv. § 5, jf. arveloven", "Instruks for lensmenn mv"),
        ("Lov om ekteskap (tidligere arveloven) § 5", "Lov om ekteskap"),
        ("Lov om ekteskap (jf. arveloven) § 5", "Lov om ekteskap"),
        ("Lov 4. juli 1991 nr. 47 om ekteskap § 5, jf. arveloven", "Lov om ekteskap"),
        ("lov nr. 47 om ekteskap § 5, jf. arveloven", "lov nr. 47 om ekteskap"),
        # The act is right behind the §, and the title right before it.
        ("Lov om ekteskap § 5 (arveloven)", "Lov om ekteskap"),
        ("Lov om ekteskap, skifte og pliktdel § 5 (arveloven)", "Lov om ekteskap"),
        ("Se loven om ekteskap § 5 arveloven", "loven om ekteskap"),
        # The first title ends where the second is announced.
        ("§ 5 i lov om ekteskap, jf. også lov om arv (arveloven)", "lov om ekteskap"),
        ("§ 5 i lov om ekteskap, se også lov om arv (arveloven)", "lov om ekteskap"),
        ("§ 5 i lov om ekteskap, jf. bestemmelsene i lov om arv (arveloven)", "lov om ekteskap"),
        ("§ 5 i lov om ekteskap sammenholdt med lov om arv (arveloven)", "lov om ekteskap"),
        ("§ 5 i lov om ekteskap, jf. arv (arveloven)", "lov om ekteskap"),
        ("arveloven, jf. LOV-1991-07-04-47 om ekteskap § 5", "LOV om ekteskap"),
        (
            "§ 5 i forskrift om sammenlignende reklame, jf. arveloven",
            "forskrift om sammenlignende reklame",
        ),
    ],
)
def test_the_section_beside_a_title_is_not_one_of_the_act_named_elsewhere(
    reader: CorpusReader, citation: str, title: str
) -> None:
    assert reader.validate_citation(citation) == _refused(
        None,
        f"ambiguous citation: the § can be one of {title!r}, and the slug 'arveloven' does not "
        f"carry that name; {ONE_AT_A_TIME}",
        "5",
    )


@pytest.mark.parametrize(
    ("citation", "not_checked"),
    [
        ("Lov om arv og dødsboskifte (arveloven) § 5", "Lov om arv og dødsboskifte"),
        ("§ 5 i lov om arv og dødsboskifte (arveloven)", "i lov om arv og dødsboskifte"),
        ("§ 5 i lov om arv (heretter kalt «arveloven»)", "i lov om arv (heretter kalt"),
        ("arveloven (lov om arv (og skifte)) § 5", "(lov om arv (og skifte))"),
        ("Lov om endring av skifte (arveloven) § 5", "Lov om endring av skifte"),
        ("§ 5 i lov om ikraftsetting av skifte (arveloven)", "i lov om ikraftsetting av skifte"),
        ("arveloven (lov om endringer i lov om arv) § 5", "(lov om endringer i lov om arv)"),
        ("Lov om tillegg til lov om skifte [arveloven] § 5", "Lov om tillegg til lov om skifte"),
        ("Arveloven er en lov om arv. Etter § 5 gjelder", "er en lov om arv.; gjelder"),
        ("arveloven § 5, jf. lov om ekteskap", "lov om ekteskap"),
        (
            "arveloven, særlig § 5 om skifte etter lov om ekteskap",
            "særlig; om skifte etter lov om ekteskap",
        ),
    ],
)
def test_the_title_of_the_act_itself_leaves_the_section_to_it(
    reader: CorpusReader, citation: str, not_checked: str
) -> None:
    assert reader.validate_citation(citation) == _confirmed("arveloven", "5", not_checked)


@pytest.mark.parametrize(
    ("citation", "not_checked"),
    [
        (
            "Lov 26. mars 1999 nr. 14 om skatt (skatteloven) § 5-12, jf. X-loven",
            "om skatt; X-loven",
        ),
        (
            "§ 5-12 i lov av 26. mars 1999 nr. 14 om skatt (skatteloven), jf. X-loven",
            "i om skatt; X-loven",
        ),
        (
            "skatteloven (lov 26. mars 1999 nr. 14 om skatt) § 5-12, jf. X-loven",
            "om skatt); X-loven",
        ),
        ("skatteloven (LOV-1999-03-26-14 om skatt) § 5-12, jf. X-loven", "om skatt); X-loven"),
    ],
)
def test_the_date_in_the_title_of_the_act_leaves_the_section_to_it(
    reader: CorpusReader, citation: str, not_checked: str
) -> None:
    assert reader.validate_citation(citation) == _confirmed("skatteloven-sktl", "5-12", not_checked)


@pytest.mark.parametrize(
    ("citation", "slug", "not_checked"),
    [
        # The title the corpus has, or how it begins, away from the name.
        ("Lov om arv § 5, arveloven", "arveloven", "Lov om arv"),
        ("§ 5 i loven om arv m.m., jf. arveloven", "arveloven", "i loven om arv m.m."),
        (
            "Arveloven \u2013 lov om arv, dødsboskifte og pliktdel § 5",
            "arveloven",
            "lov om arv, dødsboskifte og pliktdel",
        ),
        ("Lov 14. juni 2019 om arv § 5 (arveloven)", "arveloven", "Lov 14. juni 2019 om arv"),
        # A law about another law, by its own name.
        (
            "Lov om oppheving av lov om skifte (skifteopphevingsloven) § 5",
            "skifteopphevingsloven",
            "Lov om oppheving av lov om skifte",
        ),
        (
            "§ 5 i lov om oppheving av lov om skifte og andre lover (skifteopphevingsloven)",
            "skifteopphevingsloven",
            None,
        ),
        # Of two acts with title and name, the one that the § is said to be in.
        (
            "§ 5 i lov om ekteskap (ekteskapsloven-el), jf. lov om arv (arveloven)",
            "ekteskapsloven-el",
            "i lov om ekteskap; lov om arv (arveloven)",
        ),
        (
            "§ 5 i lov om ekteskap (ekteskapsloven-el), jf. også lov om arv (arveloven)",
            "ekteskapsloven-el",
            "i lov om ekteskap; også lov om arv (arveloven)",
        ),
        (
            "Lov om arv (arveloven), jf. lov om ekteskap (ekteskapsloven-el) § 5",
            "ekteskapsloven-el",
            "Lov om arv (arveloven), jf. lov om ekteskap",
        ),
    ],
)
def test_the_title_that_the_corpus_has_tells_the_act(
    reader: CorpusReader, citation: str, slug: str, not_checked: str | None
) -> None:
    assert reader.validate_citation(citation) == _confirmed(slug, "5", not_checked)


@pytest.mark.parametrize(
    "title",
    [
        "Overgangsregler til lov 14. juni 2019 nr. 21 om arv. Oslo m.v.",
        "overgangsregler til lov om arv m.v.",
        "Overgangsregler til lov av 14. juni 2019 om arv",
    ],
)
def test_a_title_is_compared_without_the_dates_in_it(reader: CorpusReader, title: str) -> None:
    result = reader.validate_citation(f"§ 1 i {title} (forskrift-om-skifte-asal)")
    assert (result["valid"], result["slug"]) == (True, "forskrift-om-skifte-asal")


@pytest.mark.parametrize(
    ("citation", "word"),
    [
        ("Haagkonvensjonen § 5, jf. arveloven", "Haagkonvensjonen"),
        ("«Haagkonvensjonen» § 5, jf. arveloven", "Haagkonvensjonen"),
        ("arveloven og Haagkonvensjonen § 5", "Haagkonvensjonen"),
        ("arveloven; Haagkonvensjonen § 5", "Haagkonvensjonen"),
        ("Haagkonvensjonen (jf. arveloven) § 5", "Haagkonvensjonen"),
        ("§ 5 i Haagkonvensjonen, jf. arveloven", "Haagkonvensjonen"),
        ("§ 5 første ledd i «Haagkonvensjonen» og arveloven", "Haagkonvensjonen"),
        ("§ 5 i den nye avtalen, jf. arveloven", "avtalen"),
        ("§ 5 i vedtektene etter arveloven", "vedtektene"),
        ("§ 5 pkt. 2 i kontrakten, jf. arveloven", "kontrakten"),
        ("§ 5 i kapittel 2 i avtalen, jf. arveloven", "avtalen"),
        ("Haagkonvensjonen (HK) § 5, jf. arveloven", "Haagkonvensjonen"),
        ("arveloven, vedtektene § 5", "vedtektene"),
        ("Vedtektenes § 5, jf. arveloven", "Vedtektenes"),
        ("arveloven, jf. § 5 i vedtektene", "vedtektene"),
        # Another sentence, or another member of a list, is about another thing.
        ("Se arveloven. Haagkonvensjonen § 5 gjelder", "Haagkonvensjonen"),
        ("Se arveloven. § 5 i Haagkonvensjonen gjelder", "Haagkonvensjonen"),
        ("§ 5 i Haagkonvensjonen. Arveloven gjelder ikke", "Haagkonvensjonen"),
        ("arveloven, Haagkonvensjonen om barn § 5", "Haagkonvensjonen om barn"),
        ("arveloven/Haagkonvensjonen § 5", "Haagkonvensjonen"),
        ("ikke arveloven, men vedtektene § 5", "vedtektene"),
        # The act is right behind the §, or the name stands inside a sentence.
        ("Haagkonvensjonen § 5 (arveloven)", "Haagkonvensjonen"),
        ("TEK17 § 5 arveloven", "TEK17"),
        ("gravfl. § 5 (arveloven)", "gravfl"),
        ("Det følger av avtalen § 5, arveloven", "avtalen"),
        ("Rettsgrunnlaget er Hovedavtalen § 5, jf. arveloven", "Hovedavtalen"),
        ("I vedtektene heter det i § 5: «jf. arveloven»", "vedtektene"),
        ("Haagkonvensjonen sin § 5, jf. arveloven", "Haagkonvensjonen"),
        ("Haagkonvensjonen kapittel 2, § 5, jf. arveloven", "Haagkonvensjonen"),
        ("Hovedavtalen \u2013 særlig § 5, jf. arveloven", "Hovedavtalen"),
        ("§ 5 i selskapets vedtekter, jf. arveloven", "selskapets vedtekter"),
        ("§ 5 i avtalen (arveloven)", "avtalen"),
        ("§ 5 av vedtektene, jf. arveloven", "vedtektene"),
        ("våre vedtekter § 5, jf. arveloven", "våre vedtekter"),
        ("personalhåndboken § 5, arveloven", "personalhåndboken"),
        ("arveloven, personalhåndboken § 5", "personalhåndboken"),
        ("Det følger av personalhandboka § 5, arveloven", "personalhandboka"),
        ("Manualen § 5 (arveloven)", "Manualen"),
        ("selskapets manual § 5, arveloven", "selskapets manual"),
        ("§ 5 i HMS-håndboken (arveloven)", "HMS-håndboken"),
        # Abbreviations that the corpus does not have.
        ("gravfl. § 5, jf. arveloven", "gravfl"),
        ("el. § 5, jf. arveloven", "el"),
        ("arveloven, jf. ekl § 5", "ekl"),
        ("§ 5 ekl., jf. arveloven", "ekl"),
        ("§ 5 i ekl, jf. arveloven", "ekl"),
        ("bl. § 5, jf. arveloven", "bl"),
        ("aksjel. § 5, jf. arveloven", "aksjel"),
        ("Aksjel. § 5, arveloven", "Aksjel"),
        ("åndsv.l. § 5, arveloven", "åndsv.l"),
        ("ekl § 5, arveloven", "ekl"),
        ("TEK17 § 5, jf. arveloven", "TEK17"),
        ("TEK 17, § 5, jf. arveloven", "TEK 17"),
        ("TEK17 kapittel 1, særlig § 5, jf. arveloven", "TEK17"),
        ("NS 8405:2008 § 5, arveloven", "NS 8405:2008"),
        ("NS-EN ISO 9001:2015 § 5 (arveloven)", "NS-EN ISO 9001:2015"),
        ("gravfl., særlig § 5, arveloven", "gravfl"),
        ("i henhold til TEK17 § 5, arveloven", "TEK17"),
        ("arveloven, jf. FSFIN § 5", "FSFIN"),
        ("FSFIN § 5, arveloven", "FSFIN"),
        ("§ 5 i TEK17, jf. arveloven", "TEK17"),
        ("§ 5 TEK17, jf. arveloven", "TEK17"),
    ],
)
def test_the_section_right_beside_another_name_is_not_one_of_the_act(
    reader: CorpusReader, citation: str, word: str
) -> None:
    _the_section_can_be_one_of(word, citation, reader)


@pytest.mark.parametrize(
    ("citation", "word"),
    [
        ("personalhåndboken § 5, jf. arveloven", "personalhåndboken"),
        ("personalhåndboken § 5 er i strid med arveloven", "personalhåndboken"),
        ("Konkurransegrunnlaget § 5, jf. arveloven", "Konkurransegrunnlaget"),
        ("den opphevede loven § 5, jf. arveloven", "opphevede loven"),
        ("§ 5 i forslag til lov om arv, jf. arveloven", "forslag"),
        ("personalhåndboken § 5, som viser til arveloven", "personalhåndboken"),
        ("personalhåndboken § 5 første ledd, gitt i medhold av arveloven", "personalhåndboken"),
        ("Det følger av personalhåndboken § 5, jf. arveloven", "personalhåndboken"),
        ("reguleringsbestemmelsene § 5, jf. arveloven", "reguleringsbestemmelsene"),
        ("personalhåndboken § 5, se også arveloven", "personalhåndboken"),
        ("personalhåndboken § 5 og arveloven", "personalhåndboken"),
        ("personalhåndboken § 5 eller arveloven", "personalhåndboken"),
        ("arveloven eller personalhåndboken § 5", "personalhåndboken"),
        ("personalhåndboken § 5 & arveloven", "personalhåndboken"),
        ("arveloven + personalhåndboken § 5", "personalhåndboken"),
        ("§ 5 i personalhåndboken / arveloven", "personalhåndboken"),
        ("arveloven & § 5 i personalhåndboken", "personalhåndboken"),
        ("personalhåndboken (jf. arveloven) § 5", "personalhåndboken"),
        ("arveloven, jf. personalhåndboken kapittel 2 § 5", "personalhåndboken"),
        ("arveloven, jf. personalhåndboken kap. 2 § 5", "personalhåndboken"),
        ("arveloven og personalhåndboken § 5", "personalhåndboken"),
        ("arveloven i tillegg til personalhåndboken § 5", "personalhåndboken"),
        ("§ 5 i personalhåndboken, jf. arveloven", "personalhåndboken"),
        ("§ 5 i personalhåndboken og arveloven", "personalhåndboken"),
        ("§ 5 i en ny avtale med banken, jf. arveloven", "avtale"),
        ("§ 5 i tidligere reguleringsplan, jf. arveloven", "reguleringsplan"),
        # The kind of act that arveloven is not.
        ("Ny forskrift § 5, jf. arveloven", "forskrift"),
        ("§ 5 i ny forskrift, jf. arveloven", "forskrift"),
        ("arveloven og utkast til forskrift § 5", "forskrift"),
        ("§ 5 in the Marriage Act, jf. arveloven", "Marriage Act"),
        ("§ 5 of the Marriage Act, cf. arveloven", "Marriage Act"),
        ("Marriage Act § 5, cf. arveloven", "Marriage Act"),
        # A number with a year in it is a part of the name, and the target of a link is none.
        ("Rundskriv nr. 5/2020 § 5, jf. arveloven", "Rundskriv nr. 5/2020"),
        ("NS-EN 1990:2002 § 5, jf. arveloven", "NS-EN 1990:2002"),
        ("[personalhåndboken](https://example.org/a) § 5, jf. arveloven", "personalhåndboken"),
        ("<i>personalhåndboken</i> § 5, jf. arveloven", "personalhåndboken"),
        # A name that is misspelled, and what a decision is about.
        ("ekteskapslvoen § 5, jf. arveloven", "ekteskapslvoen"),
        ("Delegering av myndighet § 5, jf. arveloven", "myndighet"),
    ],
)
def test_two_sources_are_told_apart_whatever_the_first_is_called(
    reader: CorpusReader, citation: str, word: str
) -> None:
    """What stands right before the § has it when words part it from the act."""
    _the_section_can_be_one_of(word, citation, reader)


@pytest.mark.parametrize(
    ("citation", "word"),
    [
        ("§ 5 og arveloven", "og"),
        ("Se § 5 eller arveloven", "eller"),
        ("jf. § 5 samt arveloven", "samt"),
        ("§ 5, og arveloven", "og"),
        ("§ 5 (og arveloven)", "og"),
        ("§ 5 og i arveloven", "og"),
        ("§ 5 og i «arveloven»", "og"),
        ("§ 5 første ledd bokstav a og arveloven", "og"),
        ("§ 5 «Regel» og arveloven", "og"),
        ("Etter loven § 5 og arveloven kapittel 2", "og"),
        ("personalhåndboken, særlig § 5 og arveloven", "og"),
    ],
)
def test_a_section_and_an_act_that_are_only_listed_are_two_sources(
    reader: CorpusReader, citation: str, word: str
) -> None:
    """No text is named that has the ``§``, so the act behind the word need not be the one."""
    why = f"{word!r} stands between the § and 'arveloven', so the § can be one of another text"
    reason = f"ambiguous citation: {why}; {ONE_AT_A_TIME}"
    assert reader.validate_citation(citation) == _refused(None, reason, "5")


@pytest.mark.parametrize(
    ("citation", "not_checked"),
    [
        # The act stands before the § as well, or has the § behind it too.
        ("arveloven, § 5 og arveloven", None),
        ("Arveloven gjelder her. Se § 5 og arveloven", "gjelder her."),
        ("§ 5 og arveloven § 5", None),
        # The word joins two parts of the §, and none of them to the act.
        ("§ 5 første og andre ledd arveloven", "første og andre ledd"),
        ("§ 5 første ledd og andre ledd i arveloven", "første ledd og andre ledd"),
    ],
)
def test_a_section_that_stands_beside_the_act_too_is_one_of_it(
    reader: CorpusReader, citation: str, not_checked: str | None
) -> None:
    assert reader.validate_citation(citation) == _confirmed("arveloven", "5", not_checked)


@pytest.mark.parametrize(
    ("heading", "citation", "not_checked"),
    [
        ("Krav til driftshåndbok", "Driftshåndboken § 5, arveloven", "Driftshåndboken"),
        ("Oppsigelse", "Oppsigelse § 5, jf. arveloven", "Oppsigelse"),
        ("Oppsigelse", "Oppsigelse § 5 (se arveloven)", "Oppsigelse"),
        ("Vern mot usaklig oppsigelse", "Oppsigelsen § 5, jf. arveloven", "Oppsigelsen"),
        ("Arveavtaler", "Arveavtale § 5, jf. arveloven", "Arveavtale"),
        ("Avl", "Avl § 5, jf. arveloven", "Avl"),
        ("Avl", "Avl. § 5, jf. arveloven", "Avl."),
        ("HMS", "HMS § 5, jf. arveloven", "HMS"),
        ("Føre-var-prinsippet", "Føre-var-prinsippet § 5, jf. arveloven", "Føre-var-prinsippet"),
        ("Gave av hus", "Arveloven, jf. gave av hus § 5", "gave av hus"),
        ("Utbetaling til NAV", "Utbetaling til NAV § 5, jf. arveloven", "Utbetaling til NAV"),
        ("Tiltak (EU) 2019/796", "Tiltak (EU) 2019/796 § 5, jf. arveloven", "Tiltak (EU) 2019/796"),
        ("Forskrift", "Forskrift § 5, jf. arveloven", "Forskrift"),
        # A name that has the form of one can be the heading when it is not the whole of it.
        ("Krav til avtalen", "Krav til avtalen § 5, jf. arveloven", "Krav til avtalen"),
        ("Avtalens innhold", "Avtalens innhold § 5, jf. arveloven", "Avtalens innhold"),
        ("Vedtektenes form", "Arveloven. Vedtektenes form § 5", "Vedtektenes form"),
    ],
)
def test_the_heading_of_the_section_beside_it_is_handed_back(
    tmp_path: Path, heading: str, citation: str, not_checked: str
) -> None:
    result = _with_headings(tmp_path, heading).validate_citation(citation)

    assert (result["slug"], result.get("not_checked")) == ("arveloven", not_checked)


@pytest.mark.parametrize(
    ("heading", "word"),
    [
        ("Forholdet til pliktdel", "Avskjed"),
        ("Forholdet til pliktdel", "aksjel."),
        # A name that has the form of one is no less another source for standing in the heading.
        ("Krav til avtalen", "Avtalen"),
        ("Endringer i gravferdsloven", "gravferdsloven"),
    ],
)
def test_what_is_not_the_heading_of_the_section_is_another_source(
    tmp_path: Path, heading: str, word: str
) -> None:
    result = _with_headings(tmp_path, heading).validate_citation(f"{word} § 5, jf. arveloven")

    assert result["slug"] is None
    assert f"the § can be one of {word.rstrip('.')!r}" in result["reason"]


def test_the_heading_of_the_chapter_beside_the_section_is_handed_back(tmp_path: Path) -> None:
    reader = _with_headings(tmp_path, "Voldtekt", "Kapittel 2. Seksuallovbrudd")

    result = reader.validate_citation("Arveloven, jf. seksuallovbrudd § 5")

    assert (result["slug"], result["not_checked"]) == ("arveloven", "seksuallovbrudd")


def test_a_section_that_the_act_does_not_have_is_said_not_to_be_there(
    reader: CorpusReader,
) -> None:
    """Which heading it would have cannot be known, and nothing is confirmed either way."""
    result = reader.validate_citation("Oppsigelse § 99, jf. arveloven")

    assert result["valid"] is False
    assert "section '99' not found in 'arveloven'" in result["reason"]


def _with_headings(root: Path, heading: str, chapter: str | None = None) -> CorpusReader:
    reader = _write_corpus(root, {"arveloven": ["5"]})
    path = root / "lover" / "arveloven.md"
    text = path.read_text("utf-8").replace("Regel", heading)
    if chapter is not None:
        text = text.replace("### §", f"## {chapter}\n\n### §")
    path.write_text(text, encoding="utf-8")
    return reader


def _the_section_can_be_one_of(word: str, citation: str, reader: CorpusReader) -> None:
    assert reader.validate_citation(citation) == _refused(
        None,
        f"ambiguous citation: the § can be one of {word!r}, and the slug 'arveloven' does not "
        f"carry that name; {ONE_AT_A_TIME}",
        "5",
    )


@pytest.mark.parametrize(
    ("citation", "not_checked"),
    [
        ("Etter § 5, jf. arveloven", None),
        ("Vilkårene følger av § 5, jf. arveloven", "Vilkårene følger"),
        ("Dette er rett. § 5, jf. arveloven", "Dette er rett."),
        ("Se arveloven. § 5 gjelder", "gjelder"),
        ("Se arveloven. Deretter følger § 5", "Deretter følger"),
        ("Jeg finner ingen § 5, jf. arveloven", "Jeg finner ingen"),
        ("Virkeområdeparagrafen § 5, jf. arveloven", "Virkeområdeparagrafen"),
        ("Se lov om ekteskap. Arveloven kapittel 2, § 5", "lov om ekteskap.; kapittel 2"),
        ("arveloven, Kapittel 2 § 5", "Kapittel 2"),
        ("arveloven om pliktdel § 5", "om pliktdel"),
        ("arveloven, nærmere bestemt § 5", "nærmere bestemt"),
        ("arveloven, pliktdel § 5", "pliktdel"),
        ("arveloven, jf. del III § 5", "del III"),
        ("arveloven og andre ledd § 5", "andre ledd"),
        ("arveloven, og lovens § 5", "lovens"),
        ("arveloven, eller mer presist § 5", "eller mer presist"),
        ("Arveloven / § 5", None),
        ("arveloven, jf. mer konkret § 5", "mer konkret"),
        ("arveloven, og eventuelt § 5", "eventuelt"),
        ("arveloven og den aktuelle § 5", "den aktuelle"),
        ("Hjemmel § 5, arveloven", "Hjemmel"),
        ("Rettsgrunnlag § 5, jf. arveloven", "Rettsgrunnlag"),
        ("En egen paragraf § 5 i strid med arveloven", "En egen paragraf; i strid med"),
        ("arveloven og hovedregelen § 5", "hovedregelen"),
        ("Lovbestemmelsen § 5, jf. arveloven", "Lovbestemmelsen"),
        # It can be what the § is about, in every order of the words.
        ("Oppsigelsesvern § 5, arveloven", "Oppsigelsesvern"),
        ("Oppsigelsesvern § 5 (arveloven)", "Oppsigelsesvern"),
        ("Oppsigelsesvern § 5 i den nye arveloven", "Oppsigelsesvern; i den nye"),
        ("HMS § 5, arveloven", "HMS"),
        ("Forurenser-betaler-prinsippet § 5, arveloven", "Forurenser-betaler-prinsippet"),
        ("Arveloven, Midlertidig ansettelse § 5", "Midlertidig ansettelse"),
        ("Arveloven krever saklig grunn § 5", "krever saklig grunn"),
        ("Personalhåndbok § 5, arveloven", "Personalhåndbok"),
        ("arveloven om personalhåndboken § 5", "om personalhåndboken"),
        ("Arveloven. Pliktdel § 5", "Pliktdel"),
        ("Arv, dødsboskifte og pliktdel § 5, arveloven", "Arv, dødsboskifte og pliktdel"),
        ("arveloven om vold og trusler § 5", "om vold og trusler"),
        ("arveloven om føre-var-prinsippet § 5", "om føre-var-prinsippet"),
        ("arveloven for inntektsåret § 5", "for inntektsåret"),
        ("arveloven om avtalen § 5", "om avtalen"),
        ("The Inheritance Act (Norwegian: arveloven) § 5", "Inheritance Act (Norwegian"),
        ("§ 5 in the Inheritance Act (arveloven)", "Inheritance Act"),
        ("§ 5 of the Inheritance Act, arveloven", "Inheritance Act"),
        ("Inheritance Act § 5 (arveloven)", "Inheritance Act"),
        ("Inheritance Act § 5, arveloven", "Inheritance Act"),
        ("§ 5 of the Act, cf. arveloven", "Act, cf."),
        ("§ 5 i vedtaket (arveloven)", "i vedtaket"),
        ("arveloven, del II § 5", "del II"),
        # The sentence is about the agreement, and the § is not said to be in it.
        ("Avtalen kan settes til side etter § 5, arveloven", "Avtalen kan settes til side"),
        ("Avtalen kan settes til side etter § 5, jf. arveloven", "Avtalen kan settes til side"),
        ("Avtalen kan settes til side, § 5, arveloven", "Avtalen kan settes til side"),
        ("Avtalen er ugyldig § 5, jf. arveloven", "Avtalen er ugyldig"),
        ("Etter arveloven kan avtalen settes til side, § 5", "kan avtalen settes til side"),
        ("Avtalen skal være skriftlig (§ 5, arveloven)", "Avtalen skal være skriftlig"),
        ("arveloven om oppsigelse av avtalen § 5", "om oppsigelse av avtalen"),
        ("ETTER § 5, JF. ARVELOVEN", None),
        # Abbreviations that are no law's.
        ("arveloven mfl. § 5", "mfl."),
        ("jf. arveloven, ifl. § 5", "ifl."),
        ("Pliktdel: § 5, jf. arveloven", "Pliktdel"),
        ("paragrafnummeret § 5 er hentet fra arveloven", "paragrafnummeret; er hentet fra"),
        ("§ 5 i dag, jf. arveloven", "i dag"),
        ("§ 5 i sin helhet, jf. arveloven", "i sin helhet"),
        ("§ 5 i samme lov, jf. arveloven", "i samme lov"),
        ("Loven § 5, jf. arveloven", "Loven"),
        ("Personalhåndboken, særlig § 5, jf. arveloven", "Personalhåndboken, særlig"),
        ("§ 5 i kapittel 2 i arveloven", "i kapittel 2"),
        ("§ 5 i avsnittet om pliktdel, arveloven", "i avsnittet om pliktdel"),
        ("§ 5 i innledningen til arveloven", "i innledningen til"),
        # Right behind the § it can be the heading.
        ("§ 5 Pliktdel, jf. arveloven", "Pliktdel"),
        ("§ 5 (forskrift om pliktdel), jf. arveloven", "(forskrift om pliktdel)"),
        ("§ 5 bl.a. om pliktdel, jf. arveloven", "bl.a. om pliktdel"),
        ("§ 5 kl. 12, jf. arveloven", "kl. 12"),
        ("arveloven § 5 i Haagkonvensjonen", "i Haagkonvensjonen"),
    ],
)
def test_any_other_word_beside_the_section_is_handed_back(
    reader: CorpusReader, citation: str, not_checked: str | None
) -> None:
    assert reader.validate_citation(citation) == _confirmed("arveloven", "5", not_checked)


@pytest.mark.parametrize(
    ("citation", "slug", "section_id", "not_checked"),
    [
        (
            "§ 14 a i arbeids- og velferdsforvaltningsloven (NAV-loven)",
            "nav-loven",
            "14 a",
            "i arbeids- og velferdsforvaltningsloven",
        ),
        (
            "NAV-loven (arbeids- og velferdsforvaltningsloven) § 14 a",
            "nav-loven",
            "14 a",
            "(arbeids- og velferdsforvaltningsloven)",
        ),
        (
            "§ 1 i planteforskriften (forskrift-om-planter-gmo)",
            "forskrift-om-planter-gmo",
            "1",
            "i planteforskriften",
        ),
    ],
)
def test_the_name_that_a_title_gives_in_brackets_is_one_of_the_act(
    reader: CorpusReader, citation: str, slug: str, section_id: str, not_checked: str
) -> None:
    assert reader.validate_citation(citation) == _confirmed(slug, section_id, not_checked)


def test_the_law_that_the_title_of_a_regulation_gives_in_brackets_is_another_act(
    reader: CorpusReader,
) -> None:
    assert reader.validate_citation("§ 1 i genloven (forskrift-om-planter-gmo)") == _refused(
        None,
        "ambiguous citation: the § can be one of 'genloven', and the slug "
        f"'forskrift-om-planter-gmo' does not carry that name; {ONE_AT_A_TIME}",
        "1",
    )


@pytest.mark.parametrize(
    ("citation", "word"),
    [
        ("den gamle straffeloven § 257", "gamle"),
        ("§ 257 første ledd i den tidligere straffeloven", "tidligere"),
        ("tidl. strl. § 257", "tidl."),
        ("den da gjeldende straffeloven § 257", "da gjeldende"),
        ("den tidligere gjeldende straffeloven § 257", "tidligere gjeldende"),
        ("den gang gjeldende straffelov § 257, jf. straffeloven", "den gang gjeldende"),
        ("§ 257, jf. gammel straffeloven", "gammel"),
        ("eldre straffelov § 257, jf. straffeloven", "eldre"),
        ("tidligere lov § 257, jf. straffeloven", "tidligere"),
        ("§ 257 i eldre straffelov og straffeloven", "eldre"),
        ("Utkastet til ny straffelov § 257, jf. straffeloven", "Utkastet til ny"),
        ("den svenske straffeloven § 257", "svenske"),
        ("§ 257 i dansk straffelov, jf. straffeloven", "dansk"),
        ("den gamle straffeloven", "gamle"),
    ],
)
def test_a_former_a_drafted_and_a_foreign_act_are_not_the_act_of_that_name(
    reader: CorpusReader, citation: str, word: str
) -> None:
    """Its slug is given with the refusal, as it is for the date of another act."""
    assert reader.validate_citation(citation) == _refused(
        "straffeloven-strl",
        f"the citation says {word!r}, but 'straffeloven-strl' is the law of 2005-05-20 nr. 28; "
        "check which act is meant",
    )


def test_a_former_act_given_by_its_title_is_not_the_act_of_that_title(
    reader: CorpusReader,
) -> None:
    assert reader.validate_citation("eldre lov om arv § 5, jf. arveloven") == _refused(
        "arveloven",
        "the citation says 'eldre', but 'arveloven' is another act; check which act is meant",
    )


def _two_acts_of_one_name(root: Path) -> CorpusReader:
    """The act of 2025 has the bare name for its slug from the day it is passed."""
    ids = {"forvaltningsloven": "nl-20250620-081", "forvaltningsloven-fvl": "nl-19670210-000"}
    return _write_corpus(root, {slug: ["13"] for slug in ids}, ids)


@pytest.mark.parametrize(
    ("citation", "not_checked"),
    [
        ("den gamle forvaltningsloven-fvl § 13", "den gamle"),
        ("Den gamle forvaltningsloven (forvaltningsloven-fvl) § 13", "Den gamle"),
        (
            "§ 13 i tidligere forvaltningslov, jf. forvaltningsloven-fvl",
            "i tidligere forvaltningslov",
        ),
    ],
)
def test_the_act_that_lost_its_name_to_a_later_one_is_the_former_act_of_that_name(
    tmp_path: Path, citation: str, not_checked: str
) -> None:
    result = _two_acts_of_one_name(tmp_path).validate_citation(citation)
    assert result == _confirmed("forvaltningsloven-fvl", "13", not_checked)


@pytest.mark.parametrize(
    ("citation", "slug", "word", "act"),
    [
        (
            "den gamle forvaltningsloven § 13",
            "forvaltningsloven",
            "gamle",
            "the law of 2025-06-20 nr. 81",
        ),
        (
            "den svenske forvaltningsloven-fvl § 13",
            "forvaltningsloven-fvl",
            "svenske",
            "the law of 1967-02-10",
        ),
        (
            "gammel forskrift § 13, forvaltningsloven-fvl",
            "forvaltningsloven-fvl",
            "gammel",
            "the law of 1967-02-10",
        ),
    ],
)
def test_the_former_act_of_a_name_is_no_other_act_than_the_one_that_lost_it(
    tmp_path: Path, citation: str, slug: str, word: str, act: str
) -> None:
    result = _two_acts_of_one_name(tmp_path).validate_citation(citation)
    reason = f"the citation says {word!r}, but {slug!r} is {act}; check which act is meant"
    assert result == _refused(slug, reason)


def test_a_name_inside_another_name_is_not_that_act(reader: CorpusReader) -> None:
    """``aksjelov`` ends ``allmennaksjelov``, and they are two acts."""
    assert reader.validate_citation("aksjelov § 5-1 (allmennaksjeloven)") == _refused(
        None,
        "ambiguous citation: the § can be one of 'aksjelov', and the slug "
        f"'allmennaksjeloven-asal' does not carry that name; {ONE_AT_A_TIME}",
        "5-1",
    )


@pytest.mark.parametrize(
    ("citation", "half"),
    [
        ("aksje- og allmennaksjeloven § 5-1", "aksje- og"),
        ("§ 5-1 i aksje- eller allmennaksjeloven", "aksje- eller"),
        ("Aksje-  og allmennaksjeloven", "Aksje- og"),
    ],
)
def test_half_a_name_before_the_act_is_another_act(
    reader: CorpusReader, citation: str, half: str
) -> None:
    result = reader.validate_citation(citation)
    assert result == _refused(
        None,
        f"ambiguous citation: {half!r} before 'allmennaksjeloven-asal' names another act too; "
        f"{ONE_AT_A_TIME}",
        "5-1" if "§" in citation else None,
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
        ("Skattelovens § 5-12, jf. skatteloven", "skatteloven-sktl", "5-12", "Skattelovens"),
        ("sktl § 5-12, skatteloven-sktl", "skatteloven-sktl", "5-12", "sktl"),
        ("aml § 2, arbeidsmiljøloven", "arbeidsmiljøloven-aml", "2", "aml"),
        (
            "§ 2 i gjeldende arbeidsmiljølov, arbeidsmiljøloven",
            "arbeidsmiljøloven-aml",
            "2",
            "i gjeldende arbeidsmiljølov",
        ),
        ("den norske arveloven § 5", "arveloven", "5", "den norske"),
        ("den nye arveloven § 5", "arveloven", "5", "den nye"),
        ("en dansk arving etter arveloven § 5", "arveloven", "5", "en dansk arving"),
        ("den tidligere omtalte arveloven § 5", "arveloven", "5", "den tidligere omtalte"),
        ("arveloven, tidligere § 5", "arveloven", "5", "tidligere"),
        ("forslag til endring av arveloven § 5", "arveloven", "5", "forslag til endring"),
        # Of another act than the one beside the §.
        ("arveloven § 5, jf. dansk arvelov", "arveloven", "5", "dansk arvelov"),
        ("arveloven § 5, jf. den gamle arveloven", "arveloven", "5", "den gamle"),
        ("Grunnlova § 100 (grunnloven-bokmål-grl)", "grunnloven-bokmål-grl", "100", "Grunnlova"),
        ("lovens § 5, arveloven", "arveloven", "5", "lovens"),
        ("nl-19990326-014 § 5-12 (skatteloven)", "skatteloven-sktl", "5-12", "nl-19990326-014"),
        ("arveloven § 5 i arve- og skiftesaker", "arveloven", "5", "i arve- og skiftesaker"),
        ("arveloven § 5 (sørge-for-ansvaret)", "arveloven", "5", "(sørge-for-ansvaret)"),
        ("§ 5 (sørge-for-ansvaret), arveloven", "arveloven", "5", "(sørge-for-ansvaret)"),
        ("§ 5 (forskrift om skifte), jf. arveloven", "arveloven", "5", "(forskrift om skifte)"),
        ("arveloven § 5, jf. vedtak-om-skifte", "arveloven", "5", "vedtak-om-skifte"),
    ],
)
def test_another_word_beside_the_section_does_not_unsettle_the_act(
    reader: CorpusReader, citation: str, slug: str, section_id: str, not_checked: str
) -> None:
    assert reader.validate_citation(citation) == _confirmed(slug, section_id, not_checked)


@pytest.mark.parametrize(
    ("citation", "word", "slug", "kind"),
    [
        ("etter arveloven; den aktuelle forskriften § 5", "forskriften", "arveloven", "law"),
        ("§ 5 i forskrifta til arveloven", "forskrifta", "arveloven", "law"),
        ("arveloven, jf. reglementet § 5", "reglementet", "arveloven", "law"),
        ("arveloven, og instruksens § 5", "instruksens", "arveloven", "law"),
        ("førerkortforskriften, jf. lovens § 10-1", "lovens", "førerkortforskriften", "regulation"),
        ("førerkortforskriften, etter lova § 10-1", "lova", "førerkortforskriften", "regulation"),
    ],
)
def test_the_other_kind_of_act_beside_the_section_is_refused(
    citation: str, word: str, slug: str, kind: str, tmp_path: Path
) -> None:
    doc_ids = {"arveloven": "nl-20190614-021", "førerkortforskriften": "sf-20040119-298"}
    acts = {name: ACTS[name] for name in doc_ids}

    assert _write_corpus(tmp_path, acts, doc_ids).validate_citation(citation) == _refused(
        None,
        f"ambiguous citation: {word!r} stands beside the §, and {slug!r} is a {kind}; "
        f"{ONE_AT_A_TIME}",
        citation.partition("§ ")[2].split()[0],
    )


@pytest.mark.parametrize(
    ("citation", "word"),
    [
        ("Forskriften § 10-1, jf. førerkortforskriften", None),
        ("Ny forskrift § 10-1, jf. førerkortforskriften", None),
        ("Ny lov § 10-1, jf. førerkortforskriften", "lov"),
        ("§ 10-1 i ny lov, jf. førerkortforskriften", "lov"),
    ],
)
def test_the_kind_of_act_alone_is_the_act_only_if_it_is_of_that_kind(
    citation: str, word: str | None, tmp_path: Path
) -> None:
    name = "førerkortforskriften"
    reader = _write_corpus(tmp_path, {name: ACTS[name]}, {name: "sf-20040119-298"})

    result = reader.validate_citation(citation)

    assert (result["valid"], result["slug"]) == (word is None, None if word else name)
    assert word is None or f"the § can be one of {word!r}" in result["reason"]


@pytest.mark.parametrize(
    ("citation", "slug", "section_id", "not_checked"),
    [
        ("plan- og bygningsloven § 1-1", "plan-og-bygningsloven-pbl", "1-1", None),
        ("§ 1-1 i Plan- og bygningsloven", "plan-og-bygningsloven-pbl", "1-1", None),
        ("Etter plan- og  bygningsloven § 1-1", "plan-og-bygningsloven-pbl", "1-1", None),
        ("Psykisk helsevernloven § 3-2 (2023)", "psykisk-helsevernloven-phvl", "3-2", "(2023)"),
        (
            "[plan- og bygningsloven](lov/2008-06-27-71) § 1-1",
            "plan-og-bygningsloven-pbl",
            "1-1",
            None,
        ),
        ("Stortingets forretningsorden § 5", "stortingets-forretningsorden", "5", None),
        ("medisinfôrforskriften § 5", "medisinf-rforskriften", "5", None),
        # Another act is handed back the way it was written.
        (
            "skatteloven-sktl § 5-12, jf. plan- og bygningsloven",
            "skatteloven-sktl",
            "5-12",
            "plan- og bygningsloven",
        ),
    ],
)
def test_a_name_of_several_words_is_the_name_of_its_act(
    reader: CorpusReader, citation: str, slug: str, section_id: str, not_checked: str | None
) -> None:
    assert reader.validate_citation(citation) == _confirmed(slug, section_id, not_checked)


@pytest.mark.parametrize(
    "citation",
    [
        "plan og bygningslover § 1-1",
        "plan- og, bygningsloven § 1-1",
        "helsevernloven § 3-2",
        "psykisk (helsevernloven) § 3-2",
        "forretningsorden § 5",
    ],
)
def test_a_part_of_a_name_of_several_words_names_nothing(
    reader: CorpusReader, citation: str
) -> None:
    result = reader.validate_citation(citation)
    assert (result["valid"], result["slug"]) == (False, None)


def test_the_longest_name_counts_when_another_ends_in_the_same_words(tmp_path: Path) -> None:
    acts = {"teknisk-og-operasjonell-forskrift": ["1"], "operasjonell-forskrift": ["2"]}
    result = _write_corpus(tmp_path, acts).validate_citation(
        "Teknisk og operasjonell forskrift § 1"
    )
    assert result == _confirmed("teknisk-og-operasjonell-forskrift", "1", None)


@pytest.mark.parametrize(
    "citation",
    ["Se loven § 5", "Loven lar forskriften § 5 gjelde", "§ 6 a opplysningsloven"],
)
def test_words_of_a_sentence_are_no_name(reader: CorpusReader, citation: str) -> None:
    """``se-loven``, ``lar-forskriften`` and ``a-opplysningsloven`` are acts."""
    result = reader.validate_citation(citation)
    assert (result["valid"], result["slug"]) == (False, None)
    assert "no act identifier" in result["reason"]


@pytest.mark.parametrize(
    ("citation", "slug"),
    [
        ("SE-loven § 5", "se-loven"),
        ("LAR-forskriften § 5", "lar-forskriften"),
        ("arveloven (se loven § 5)", "arveloven"),
    ],
)
def test_a_name_with_a_hyphen_is_one_word(reader: CorpusReader, citation: str, slug: str) -> None:
    result = reader.validate_citation(citation)
    assert (result["valid"], result["slug"], result["section_id"]) == (True, slug, "5")


@pytest.mark.parametrize("name", ["arbeidsmiljøloven (aml.)", "aml. (arbeidsmiljøloven)"])
def test_an_abbreviation_beside_the_full_name_means_the_same_act(tmp_path: Path, name: str) -> None:
    """Lovdata gives the abbreviation to the regulations under the act as well."""
    acts = {"arbeidsmiljøloven-aml": ["2"], "forskrift-om-lovens-område-aml": ["2"]}
    result = _write_corpus(tmp_path, acts).validate_citation(f"{name} § 2")
    assert result == _confirmed("arbeidsmiljøloven-aml", "2", None)


@pytest.mark.parametrize(
    "acts", [("prøveloven", "prøveloven-prl"), ("prøveloven-prl", "prøveloven")]
)
@pytest.mark.parametrize(
    ("citation", "slug", "not_checked"),
    [
        ("prøveloven § 1", "prøveloven", None),
        ("prøveloven § 1, jf. prøveloven-prl", "prøveloven", "prøveloven-prl"),
        ("prøveloven-prl § 1, jf. prøveloven", "prøveloven-prl", "prøveloven"),
        ("prøveloven-prl; prøveloven § 1", "prøveloven", "prøveloven-prl"),
        # Two names side by side mean the act that both can mean.
        ("prøveloven-prl (prøveloven) § 1", "prøveloven-prl", None),
        ("Prøveloven (prøveloven-prl) § 1", "prøveloven-prl", None),
        ("§ 1 i prøveloven-prl («prøveloven»)", "prøveloven-prl", None),
        ("prøveloven (prl.) § 1", "prøveloven-prl", None),
        ("prl. (prøveloven) § 1", "prøveloven-prl", None),
        ("§ 1 i prøveloven, prl.", "prøveloven-prl", None),
    ],
)
def test_the_slug_of_one_act_is_a_short_name_of_another(
    tmp_path: Path, acts: tuple[str, str], citation: str, slug: str, not_checked: str | None
) -> None:
    """``forvaltningsloven`` and ``forvaltningsloven-fvl``. Which of the two was confirmed
    hung on their order in the manifest, and the other was not mentioned."""
    corpus = {slug: ["1"] for slug in (*acts, "delegering-etter-prl")}
    result = _write_corpus(tmp_path, corpus).validate_citation(citation)
    assert result == _confirmed(slug, "1", not_checked)


@pytest.mark.parametrize(
    "citation",
    [
        "arveloven, særlig § 5, ekteskapsloven-el",
        "Etter arveloven gjelder § 5; ekteskapsloven-el",
        "arveloven første ledd § 5. Ekteskapsloven-el",
        "ekteskapsloven, særlig § 5, arveloven",
        # The brackets hold a remark on the act before them.
        "arveloven (jf. ekteskapsloven-el) § 5",
        "ekteskapsloven-el [tidligere arveloven] § 5",
        "Etter arveloven (se ekteskapsloven-el for øvrig) § 5",
    ],
)
def test_a_section_that_can_be_of_either_act_is_not_taken_for_one_of_the_second(
    reader: CorpusReader, citation: str
) -> None:
    """It was, when the second was named by its slug; two short names were refused."""
    reason = "ambiguous citation: it names more than one act (arveloven, ekteskapsloven-el)"
    assert reader.validate_citation(citation) == _refused(None, f"{reason}; {ONE_AT_A_TIME}", "5")


@pytest.mark.parametrize(
    ("citation", "not_checked"),
    [
        ("arveloven, særlig § 5 i ekteskapsloven-el", "arveloven, særlig"),
        ("Etter arveloven gjelder § 5 (ekteskapsloven-el)", "arveloven gjelder"),
        ("Se særlig § 5, ekteskapsloven-el", "særlig"),
        ("Etter § 5, ekteskapsloven-el, jf. arveloven", "arveloven"),
        ("arveloven, jf. (ekteskapsloven-el) § 5", "arveloven"),
    ],
)
def test_the_act_right_beside_the_section_is_the_one_it_is_of(
    reader: CorpusReader, citation: str, not_checked: str
) -> None:
    assert reader.validate_citation(citation) == _confirmed("ekteskapsloven-el", "5", not_checked)


# --- the title of the act beside its slug ---

RATE = TITLES["forskrift-om-rentesats"]
NAV = TITLES["nav-loven"].removesuffix(" [Nav-loven]")


@pytest.fixture(scope="module")
def rates(tmp_path_factory: pytest.TempPathFactory) -> CorpusReader:
    acts = {
        "arveloven": ["5"],
        "skatteloven-sktl": ["2-1"],
        "forskrift-om-rentesats": ["1", "5"],
        "overgangsregler-til-arveloven": ["1"],
        "gebyrforskriften": ["1", "5"],
        "takstforskriften": ["1", "5"],
        "overgangsregler-om-gebyr": ["1"],
        "nav-loven": ["1"],
    }
    ids = {
        "skatteloven-sktl": "nl-19990326-014",
        "forskrift-om-rentesats": "sf-20201211-2720",
        "overgangsregler-til-arveloven": "sf-20201211-2721",
        "gebyrforskriften": "sf-20201211-2722",
        "takstforskriften": "sf-20201211-2723",
        "overgangsregler-om-gebyr": "sf-20201211-2724",
    }
    return _write_corpus(tmp_path_factory.mktemp("rates"), acts, ids)


@pytest.mark.parametrize(
    ("citation", "not_checked"),
    [
        (f"{RATE} (forskrift-om-rentesats) § 1", None),
        (f"{RATE} [forskrift-om-rentesats] § 1", None),
        (f"{RATE}, forskrift-om-rentesats § 1 første ledd", "første ledd"),
        (f"§ 1 i forskrift-om-rentesats, {RATE}", None),
        (f"§ 1 i forskrift-om-rentesats ({RATE})", None),
        (f"forskrift-om-rentesats \u2013 {RATE} \u2013 § 1", None),
        (f"Se {RATE.upper().replace(' ', '  ')} (Forskrift-om-rentesats) § 1", None),
        # The two together are one name, and so they are handed back.
        (f"forskrift-om-rentesats § 1, jf. {RATE} (forskrift-om-rentesats)", None),
    ],
)
def test_the_title_of_an_act_beside_its_slug_is_its_name(
    rates: CorpusReader, citation: str, not_checked: str | None
) -> None:
    """What the title names inside, two acts, a date and three ``§``, is no part of the citation."""
    expected = _confirmed("forskrift-om-rentesats", "1", not_checked)
    assert rates.validate_citation(citation) == expected


@pytest.mark.parametrize(
    ("citation", "slug", "not_checked"),
    [
        (f"{RATE} § 1 (forskrift-om-rentesats)", "forskrift-om-rentesats", None),
        (f"{RATE}, § 1 (forskrift-om-rentesats)", "forskrift-om-rentesats", None),
        (
            f"Se {RATE.upper()} § 1 (Forskrift-om-rentesats) første ledd, jf. X-loven",
            "forskrift-om-rentesats",
            "første ledd, jf. X-loven",
        ),
        ("Forskrift om gebyr etter arveloven § 5 § 1 (gebyrforskriften)", "gebyrforskriften", None),
        (
            "Forskrift om gebyr etter arveloven § 5, § 1 (gebyrforskriften)",
            "gebyrforskriften",
            None,
        ),
        (f"{TITLES['gebyrforskriften']} § 1 (gebyrforskriften)", "gebyrforskriften", None),
        (
            "Forskrift om takst etter arveloven § 5 § 1 (takstforskriften) m.m.",
            "takstforskriften",
            None,
        ),
    ],
)
def test_the_section_may_stand_between_the_title_of_the_act_and_its_slug(
    rates: CorpusReader, citation: str, slug: str, not_checked: str | None
) -> None:
    """The answer is the one for the same words with the ``§`` behind them."""
    assert rates.validate_citation(citation) == _confirmed(slug, "1", not_checked)


@pytest.mark.parametrize(
    "slug", ["forskrift-om-rentesats", "gebyrforskriften", "overgangsregler-om-gebyr"]
)
@pytest.mark.parametrize(
    ("form", "not_checked"),
    [
        ("{title} § 1, {slug}", None),
        ("{title}, § 1, {slug}", None),
        ("{title} § 1 \u2013 {slug}", None),
        ("{title} § 1 - {slug}", None),
        ("{title} § 1 [{slug}]", None),
        ("{title} § 1: {slug}", None),
        ("{title} § 1; {slug}", None),
        ("(jf. {title} § 1, {slug})", None),
        ("{title} § 1, {slug} første ledd, jf. X-loven", "første ledd, jf. X-loven"),
        # The slug first.
        ("{slug} § 1 ({title})", None),
        ("{slug}, § 1 ({title})", None),
        ("{slug} § 1 [{title}]", None),
        ("{slug} § 1, {title}", None),
        ("{slug} § 1 \u2013 {title}", None),
        ("(jf. {slug} § 1, {title})", None),
        ("Se {slug} § 1, {title}.", None),
        ("{slug} § 1 ({title}) første ledd, jf. X-loven", "første ledd, jf. X-loven"),
    ],
)
def test_any_sign_may_part_the_section_from_the_slug_and_either_may_be_first(
    rates: CorpusReader, slug: str, form: str, not_checked: str | None
) -> None:
    citation = form.format(title=TITLES[slug], slug=slug)
    assert rates.validate_citation(citation) == _confirmed(slug, "1", not_checked)


@pytest.mark.parametrize(
    ("form", "slug"),
    [
        ("Forskrift om gebyr etter arveloven § 5 § 1, {}", "gebyrforskriften"),
        ("Forskrift om gebyr etter arveloven § 5, § 1 \u2013 {}", "gebyrforskriften"),
        ("(jf. Forskrift om gebyr etter arveloven § 5 § 1; {})", "gebyrforskriften"),
        ("(Forskrift om gebyr etter arveloven § 5 § 1 [{}])", "gebyrforskriften"),
        ("Forskrift om takst etter arveloven § 5 § 1, {} m.m.", "takstforskriften"),
        # Square ones there.
        (f"{NAV} § 1, {{}}", "nav-loven"),
        (f"{NAV} § 1 [{{}}]", "nav-loven"),
        (f"{NAV} § 1 ({{}})", "nav-loven"),
    ],
)
def test_the_slug_in_a_title_needs_no_brackets_behind_the_section(
    rates: CorpusReader, form: str, slug: str
) -> None:
    """The title has them, ``Forskrift om gebyr … (gebyrforskriften)``."""
    assert rates.validate_citation(form.format(slug)) == _confirmed(slug, "1", None)


@pytest.mark.parametrize("form", ["{} § 9, {}", "{} § 9 [{}]", "{1} § 9 ({0})", "{1} § 9, {0}"])
def test_a_section_between_the_two_is_looked_up_too(rates: CorpusReader, form: str) -> None:
    result = rates.validate_citation(form.format(RATE, "forskrift-om-rentesats"))
    assert (result["valid"], result["slug"]) == (False, "forskrift-om-rentesats")
    assert result["reason"].startswith("section '9' not found in 'forskrift-om-rentesats'")


@pytest.mark.parametrize("form", ["{} § 1, {} § 5", "§ 5 i {1} § 1 ({0})"])
def test_a_section_between_the_two_and_another_one_are_two(rates: CorpusReader, form: str) -> None:
    result = rates.validate_citation(form.format(RATE, "forskrift-om-rentesats"))
    assert result["valid"] is False
    assert "more than one provision" in result["reason"]


@pytest.mark.parametrize("slug", ["gebyrforskriften", "takstforskriften"])
@pytest.mark.parametrize(
    ("form", "not_checked"),
    [
        ("{} § 1", None),
        ("§ 1 i {}", None),
        ("§ 1 første ledd i {}", "første ledd"),
        ("Se {}, § 1", None),
    ],
)
def test_a_title_that_holds_the_slug_of_its_act_is_its_name(
    rates: CorpusReader, slug: str, form: str, not_checked: str | None
) -> None:
    expected = _confirmed(slug, "1", not_checked)
    assert rates.validate_citation(form.format(TITLES[slug])) == expected


@pytest.mark.parametrize(
    "form", ["{} ({}) § 1", "{} § 1 ({})", "{1} ({0}) § 1", "§ 1 i {1}, {0}", "§ 1 i {} ({})"]
)
def test_a_title_that_ends_in_the_title_and_slug_of_another_act_is_read_whole(
    rates: CorpusReader, form: str
) -> None:
    slug = "overgangsregler-om-gebyr"
    citation = form.format(TITLES[slug], slug)
    assert rates.validate_citation(citation) == _confirmed(slug, "1", None)


def test_a_section_at_the_end_of_the_title_is_not_the_one_that_is_cited(
    tmp_path: Path,
) -> None:
    slug = "deleg-til-arbeidstilsynet-etter-aml"
    acts = {slug: ["5"], "arbeidsmiljøloven-aml": ["5"]}
    reader = _write_corpus(tmp_path, acts)
    citation = f"{TITLES[slug]} ({slug})"
    assert reader.validate_citation(citation) == _confirmed(slug, None, None)


@pytest.mark.parametrize(
    "citation",
    [
        "Overgangsregler til lov om endringer i arveloven (overgangsregler-til-arveloven) § 1",
        "Overgangsregler til lov om endringer i arveloven [overgangsregler-til-arveloven], § 1",
    ],
)
def test_a_law_at_the_end_of_a_title_cut_short_is_no_name_of_the_act(
    rates: CorpusReader, citation: str
) -> None:
    """The whole title goes on, so the two do not stand beside each other as one name."""
    title = "Overgangsregler til lov om endringer i arveloven"
    expected = _confirmed("overgangsregler-til-arveloven", "1", title)
    assert rates.validate_citation(citation) == expected


def test_another_act_with_its_title_is_handed_back_as_written(rates: CorpusReader) -> None:
    citation = f"arveloven § 5, jf. {RATE} (forskrift-om-rentesats)"
    expected = _confirmed("arveloven", "5", f"{RATE} (forskrift-om-rentesats)")
    assert rates.validate_citation(citation) == expected


@pytest.mark.parametrize(
    ("citation", "reason"),
    [
        # Not the whole title, more than the title, and the title of another act.
        (f"{RATE[:-1]} (forskrift-om-rentesats) § 1", "range citations"),
        (f"{RATE} Oslo (forskrift-om-rentesats) § 1", "range citations"),
        (f"{RATE} (arveloven) § 5", "range citations"),
        (f"U{RATE} (forskrift-om-rentesats) § 1", "range citations"),
        # Nor with the § of the citation between the two.
        (f"{RATE[:-1]} § 1 (forskrift-om-rentesats)", "range citations"),
        (f"{RATE} Oslo § 1 (forskrift-om-rentesats)", "range citations"),
        (f"{RATE} § 5 (arveloven)", "range citations"),
        (f"U{RATE} § 1 (forskrift-om-rentesats)", "range citations"),
        (f"{RATE[:-1]} § 1, forskrift-om-rentesats", "range citations"),
        (f"{RATE.replace('sats', 'satser')} § 1, forskrift-om-rentesats", "range citations"),
        (f"{RATE} § 5, arveloven", "range citations"),
        # A sign has to part the two: the letter in ``§ 1 i`` can be one of the number.
        (f"{RATE} § 1 i forskrift-om-rentesats", "range citations"),
        # With the slug first nothing may follow the title: a longer one can begin with it.
        (f"forskrift-om-rentesats § 1 ({RATE[:-1]})", "range citations"),
        (f"forskrift-om-rentesats § 1 ({RATE} Oslo)", "range citations"),
        (f"forskrift-om-rentesats § 1, {RATE} § 5", "range citations"),
        (f"forskrift-om-rentesats § 1, {RATE} \u2013 Oslo (gebyrforskriften)", "range citations"),
        (f"arveloven § 5 ({RATE})", "range citations"),
        ("Forskrift om gebyr etter arveloven § 1 (gebyrforskriften)", "more than one act"),
        ("Forskrift om gebyr etter arveloven (gebyrforskriften) m.m. § 5", "more than one act"),
        ("Forskrift om sats etter arveloven § 5 (forskrift-om-rentesats) § 1", "more than one act"),
    ],
)
def test_what_is_not_the_title_of_the_act_is_read_as_before(
    rates: CorpusReader, citation: str, reason: str
) -> None:
    result = rates.validate_citation(citation)
    assert result["valid"] is False
    assert reason in result["reason"]


# --- the title of a regulation names a law ---


@pytest.mark.parametrize(
    ("citation", "title", "slug"),
    [
        ("Forskrift til arveloven § 5", "Forskrift til", "arveloven"),
        ("forskriften til arveloven § 5", "forskriften til", "arveloven"),
        ("§ 5 i forskrift til arveloven", "forskrift til", "arveloven"),
        ("§ 5 forskrift til arveloven", "forskrift til", "arveloven"),
        ("Forskrift til arveloven", "Forskrift til", "arveloven"),
        ("arveloven, jf. forskrift til arveloven § 5", "forskrift til", "arveloven"),
        (
            "forskrift til plan- og bygningsloven § 1-1",
            "forskrift til",
            "plan-og-bygningsloven-pbl",
        ),
        (
            "Forskrift om gebyr etter plan- og bygningsloven § 1-1",
            "Forskrift om gebyr etter",
            "plan-og-bygningsloven-pbl",
        ),
        (
            "Forskrift om attest i henhold til arveloven § 5 «Framgangsmåte»",
            "Forskrift om attest i henhold til",
            "arveloven",
        ),
        ("Forskrift om skifte, arveloven § 5", "Forskrift om skifte", "arveloven"),
        (
            "Forskrift om skifte etter arveloven i utlandet § 5",
            "Forskrift om skifte etter",
            "arveloven",
        ),
        ("Forskr. om skifte etter arveloven § 5", "Forskr. om skifte etter", "arveloven"),
        ("Overgangsregler til arveloven § 5", "Overgangsregler til", "arveloven"),
        ("Overgangsbestemmelser for arveloven § 5", "Overgangsbestemmelser for", "arveloven"),
        ("Overgangsbestemmelser etter arveloven § 5", "Overgangsbestemmelser etter", "arveloven"),
        ("Økonomiforskrift til arveloven § 5", "Økonomiforskrift til", "arveloven"),
        ("Forskriftene til arveloven § 5", "Forskriftene til", "arveloven"),
        ("overgangsføresegner til arveloven § 5", "overgangsføresegner til", "arveloven"),
        # A regulation that gives something, or was made: no power to make one.
        ("I tillegg gir forskrift til arveloven § 5 en rett", "forskrift til", "arveloven"),
        ("Fristen gir Forskrift til arveloven § 5", "Forskrift til", "arveloven"),
        (
            "har gitt forskrift om skifte etter arveloven § 5",
            "forskrift om skifte etter",
            "arveloven",
        ),
        (
            "Departementet har fastsatt Forskrift om skifte etter arveloven § 5",
            "Forskrift om skifte etter",
            "arveloven",
        ),
        # A law about another law.
        (
            "Lov om ikraftsetting av straffeloven 2005 § 257",
            "Lov om ikraftsetting av",
            "straffeloven-strl",
        ),
        ("lov om endringer i arveloven § 5", "lov om endringer i", "arveloven"),
        (
            "Lov om endringer i lov om arv (arveloven) § 5",
            "Lov om endringer i lov om arv",
            "arveloven",
        ),
        (
            "Lov om endringer i lov 26. mars 1999 nr. 14 om skatt (skatteloven) § 5-12",
            "Lov om endringer i lov 26. mars 1999 nr. 14 om skatt",
            "skatteloven-sktl",
        ),
        ("§ 5 i lov om ikrafttredelse av arveloven", "lov om ikrafttredelse av", "arveloven"),
        ("Lov om oppheving av arveloven § 5", "Lov om oppheving av", "arveloven"),
        ("Lov om unntak fra arveloven § 5", "Lov om unntak fra", "arveloven"),
        ("Lov om visse endringer i arveloven § 5", "Lov om visse endringer i", "arveloven"),
        (
            "Lov om midlertidige unntak fra arveloven § 5",
            "Lov om midlertidige unntak fra",
            "arveloven",
        ),
        (
            "Lov om endringer i ekteskapsloven-el, og endringer i arveloven § 5",
            "Lov om endringer i ekteskapsloven-el, og endringer i",
            "arveloven",
        ),
        ("Lov om tillegg til arveloven § 5", "Lov om tillegg til", "arveloven"),
        (
            "§ 5 i lov om oppheving av lov om skifte (arveloven)",
            "lov om oppheving av lov om skifte",
            "arveloven",
        ),
        (
            "Lov om endringer i ekteskapsloven-el og arveloven § 5",
            "Lov om endringer i ekteskapsloven-el og",
            "arveloven",
        ),
        # A title that names two laws.
        (
            "Forskrift om gebyr etter skatteloven og arveloven § 5",
            "Forskrift om gebyr etter skatteloven og",
            "arveloven",
        ),
        (
            "Forskrift om gebyr etter ekteskapsloven-el, skatteloven eller arveloven § 5",
            "Forskrift om gebyr etter ekteskapsloven-el, skatteloven eller",
            "arveloven",
        ),
        (
            "Forskrift om gebyr etter skatteloven, og arveloven § 5",
            "Forskrift om gebyr etter skatteloven, og",
            "arveloven",
        ),
        (
            "Overgangsregler til sktl. og/eller arveloven § 5",
            "Overgangsregler til sktl. og/eller",
            "arveloven",
        ),
        (
            "Forskrift om gebyr etter skatteloven og arveloven § 5, jf. ekteskapsloven-el",
            "Forskrift om gebyr etter skatteloven og",
            "arveloven",
        ),
        # The law that a regulation is made under is not its name.
        ("§ 5 i forskrift om skifte (arveloven)", "forskrift om skifte", "arveloven"),
        # The law with its abbreviation is still the law in the title.
        ("Forskrift til skatteloven (sktl.) § 5-12", "Forskrift til", "skatteloven-sktl"),
        ("Forskrift til skatteloven (sktl.)", "Forskrift til", "skatteloven-sktl"),
        ("Forskrift nr. 1158 til skatteloven § 5-12", "Forskrift nr. 1158 til", "skatteloven-sktl"),
        (
            "forskrift (FOR-1999-11-19-1158) til skatteloven § 5-12",
            "forskrift (FOR-1999-11-19-1158) til",
            "skatteloven-sktl",
        ),
        # Its own date and number, or those of the law.
        (
            "Forskrift 1. juli 2025 nr. 1418 til skatteloven § 5-12",
            "Forskrift 1. juli 2025 nr. 1418 til",
            "skatteloven-sktl",
        ),
        (
            "Forskrift til lov 26. mars 1999 nr. 14 om skatt (skatteloven) § 5-12",
            "Forskrift til lov 26. mars 1999 nr. 14 om skatt",
            "skatteloven-sktl",
        ),
        (
            "Forskrift til skatteloven av 26. mars 1999 nr. 14 § 5-12",
            "Forskrift til",
            "skatteloven-sktl",
        ),
    ],
)
def test_the_title_of_another_act_is_not_the_law_it_names(
    reader: CorpusReader, citation: str, title: str, slug: str
) -> None:
    """The § behind such a title is as a rule the regulation's, and no act here has that name."""
    section = citation.partition("§ ")[2].split(" ")[0].strip(",") or None
    assert reader.validate_citation(citation) == _refused(
        None,
        f"ambiguous citation: {title!r} before {slug!r} can begin the title of another act; "
        "cite that act by its slug or short name, or the law alone",
        section,
    )


@pytest.mark.parametrize(
    ("citation", "not_checked"),
    [
        # The § of the law under which a regulation is made.
        ("forskrift etter arveloven § 5", "forskrift"),
        ("Forskrift om skifte med hjemmel i arveloven § 5", "Forskrift om skifte med hjemmel"),
        ("Forskrift om arv gitt i medhold av arveloven § 5", "Forskrift om arv gitt i medhold"),
        (
            "Forskrift til arveloven er fastsatt med heimel i arveloven § 5",
            "Forskrift til; er fastsatt med heimel",
        ),
        # Two things that are cited, one behind the other.
        ("Forskrift om skifte, jf. arveloven § 5", "Forskrift om skifte"),
        ("forskrift om skifte og arveloven § 5", "forskrift om skifte"),
        ("Se forskrift om skifte. Arveloven § 5 gjelder", "forskrift om skifte.; gjelder"),
        ("forskrift om skifte; arveloven § 5", "forskrift om skifte"),
        ("arveloven § 5, jf. forskrift til arveloven", "forskrift til"),
        # No title: a power to make one, and the § that gives it.
        (
            "Kongen kan gi forskrift om skifte etter arveloven § 5",
            "Kongen kan gi forskrift om skifte",
        ),
        (
            "Departementet kan fastsette nærmere forskrifter for skifte etter arveloven § 5",
            "Departementet kan fastsette nærmere forskrifter for skifte",
        ),
        ("Kongen gjev forskrift om skifte etter arveloven § 5", "Kongen gjev forskrift om skifte"),
        (
            "Direktoratet fastsetter forskrift om skifte etter arveloven § 5",
            "Direktoratet fastsetter forskrift om skifte",
        ),
        ("Det kan gis forskrift om skifte etter arveloven § 5", "Det kan gis forskrift om skifte"),
        (
            "retten til å vedta forskrift om skifte etter arveloven § 5",
            "retten til å vedta forskrift om skifte",
        ),
        # No title: several regulations.
        ("Forskriftene om skifte bygger på arveloven § 5", "Forskriftene om skifte bygger på"),
        (
            "Brudd på forskriftene for skifte straffes etter arveloven § 5",
            "Brudd på forskriftene for skifte straffes",
        ),
        # No title: the regulation does something.
        ("Forskriften gjelder arv etter arveloven § 5", "Forskriften gjelder arv"),
    ],
)
def test_a_regulation_named_beside_the_law_leaves_the_section_to_the_law(
    reader: CorpusReader, citation: str, not_checked: str
) -> None:
    assert reader.validate_citation(citation) == _confirmed("arveloven", "5", not_checked)


@pytest.mark.parametrize(
    ("citation", "not_checked"),
    [
        ("Forskrift til arveloven (forskrift-om-skifte-asal) § 1", "Forskrift til arveloven"),
        # The transition is a part of the title, and "lov om" begins no other one.
        (
            "§ 1 i forskrift om gebyr og overgangsregler til lov om arv (forskrift-om-skifte-asal)",
            "i forskrift om gebyr og overgangsregler til lov om arv",
        ),
    ],
)
def test_the_title_of_a_regulation_before_its_own_name_is_part_of_it(
    reader: CorpusReader, citation: str, not_checked: str
) -> None:
    result = reader.validate_citation(citation)
    assert result == _confirmed("forskrift-om-skifte-asal", "1", not_checked)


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


# --- whose abbreviation it is ---


def _with_short_titles(root: Path, short_titles: dict[str, str]) -> CorpusReader:
    """A corpus of acts with one ``§`` 5 each, whose files say what each is called for short."""
    reader = _write_corpus(root, {slug: ["5"] for slug in short_titles})
    for slug, short_title in short_titles.items():
        path = root / "lover" / f"{slug}.md"
        said = f"id: x\nshort_title: {json.dumps(short_title)}"
        path.write_text(path.read_text("utf-8").replace("id: x", said), encoding="utf-8")
    return reader


WORKING_ENVIRONMENT = {
    "deleg-til-arbeidstilsynet-etter-aml": "Deleg. til Arbeidstilsynet etter aml.",
    "arbeidsmiljøloven-aml": "Arbeidsmiljøloven \u2013 aml",
    "forskrift-om-tvisteløsning-etter-aml": "Forskrift om tvisteløsning etter aml",
}


@pytest.mark.parametrize(
    ("citation", "not_checked"),
    [
        ("aml. § 5", None),
        ("Aml. § 5", None),
        ("AML. § 5", None),
        ("aml. § 5, jf. arbeidsmiljøloven", None),
        ("§ 5 i aml.", None),
        ("aml. § 5 første ledd", "første ledd"),
        ("arbeidsmiljøloven (aml.) § 5", None),
    ],
)
def test_an_abbreviation_is_read_as_the_act_that_has_it_as_its_own(
    tmp_path: Path, citation: str, not_checked: str | None
) -> None:
    """``aml. § 14-9`` was refused: the slugs of five regulations under the act end in ``aml``."""
    reader = _with_short_titles(tmp_path, WORKING_ENVIRONMENT)
    expected = _confirmed("arbeidsmiljøloven-aml", "5", not_checked)
    assert reader.validate_citation(citation) == expected
    assert reader.get_section("aml.", "5")["slug"] == "arbeidsmiljøloven-aml"


MARKETING = {"arveloven": "", "markedsføringsloven-mfl": "Markedsføringsloven \u2013 mfl"}


@pytest.mark.parametrize(
    ("citation", "other"),
    [
        # "mfl." is "med flere" there, as in the short title "Deleg. etter aksjeloven mfl.".
        ("arveloven mfl. § 5", None),
        ("Etter arveloven mfl., § 5", None),
        # Brackets behind the name of an act give another name of it.
        ("arveloven (markedsføringsloven) § 5", None),
        ("arveloven [markedsføringsloven-mfl], § 5", None),
        ("gravferdsloven mfl. § 5", "gravferdsloven"),
        ("Overgangsregler (1979-forskriften mfl.) | § 5.", "1979-forskriften"),
        ("Hovedavtalen mfl. § 5", "Hovedavtalen"),
        ("Se vedtektene mfl. § 5", "vedtektene"),
        ("personalhåndboken mfl. § 5", "personalhåndboken"),
    ],
)
def test_the_section_behind_two_names_run_together_can_be_one_of_either(
    tmp_path: Path, citation: str, other: str | None
) -> None:
    result = _with_short_titles(tmp_path, MARKETING).validate_citation(citation)
    two = "it names more than one act (arveloven, markedsføringsloven-mfl)"
    one = f"the § can be one of {other!r}, and the slug 'markedsføringsloven-mfl' does not carry"
    assert (result["valid"], result["slug"]) == (False, None)
    assert (one if other else two) in result["reason"]


@pytest.mark.parametrize(
    ("citation", "not_checked"),
    [
        ("markedsføringsloven mfl. § 5", None),
        ("arveloven, mfl. § 5", "arveloven"),
        ("arveloven og mfl. § 5", "arveloven"),
        ("Villedende markedsføring mfl. § 5", "Villedende markedsføring"),
        # A whole name has one meaning.
        ("arveloven markedsføringsloven § 5", "arveloven"),
        # Nothing but the citation says that the first is a name of the second.
        ("Reklameloven (mfl.) § 5", "Reklameloven"),
    ],
)
def test_the_words_before_an_abbreviation_leave_the_section_to_it(
    tmp_path: Path, citation: str, not_checked: str | None
) -> None:
    result = _with_short_titles(tmp_path, MARKETING).validate_citation(citation)
    assert result == _confirmed("markedsføringsloven-mfl", "5", not_checked)


@pytest.mark.parametrize(
    ("citation", "why"),
    [
        ("§ 5 mfl.", "no act identifier"),
        ("jf. § 5 første ledd bokstav a) mfl.", "no act identifier"),
        ("Se § 5 mfl. i arveloven", "more than one provision"),
        ("arveloven § 5 mfl.", "more than one provision"),
        ("markedsføringsloven § 5 mfl.", "more than one provision"),
    ],
)
def test_a_section_and_others_is_none_of_the_act_with_that_abbreviation(
    tmp_path: Path, citation: str, why: str
) -> None:
    """``mfl.`` is "med flere" there."""
    result = _with_short_titles(tmp_path, MARKETING).validate_citation(citation)
    assert result["valid"] is False
    assert why in result["reason"]


@pytest.mark.parametrize("citation", ["§ 5 i mfl.", "§ 5 (mfl.)", "jf. mfl. § 5"])
def test_the_abbreviation_of_the_marketing_act_is_one_elsewhere(
    tmp_path: Path, citation: str
) -> None:
    result = _with_short_titles(tmp_path, MARKETING).validate_citation(citation)
    assert result == _confirmed("markedsføringsloven-mfl", "5", None)


ALSO_WORDS = {
    "arveloven": "",
    "skatteloven-sktl": "Skatteloven \u2013 sktl",
    "inkassoloven-inkl": "Inkassoloven \u2013 inkl",
    "fjellova-fjell": "Fjellova \u2013 fjell",
}


@pytest.mark.parametrize(
    ("citation", "other"),
    [
        ("arveloven, inkl. § 5", "inkassoloven-inkl"),
        ("arveloven kap. 2 (inkl. § 5)", "inkassoloven-inkl"),
        ("Reglene i sktl., inkl. § 5", "inkassoloven-inkl"),
        ("Etter arveloven kan ingen arve et fjell. § 5 gjelder resten", "fjellova-fjell"),
    ],
)
def test_the_section_behind_a_word_can_be_one_of_the_act_before_it(
    tmp_path: Path, citation: str, other: str
) -> None:
    """``inkl. § 5`` is "§ 5 included" there, and not only § 5 of inkassoloven."""
    result = _with_short_titles(tmp_path, ALSO_WORDS).validate_citation(citation)
    assert (result["valid"], result["slug"]) == (False, None)
    assert other in result["reason"]


@pytest.mark.parametrize(
    ("citation", "not_checked"),
    [
        ("inkl. § 5", None),
        ("inkl. § 5, jf. arveloven", "arveloven"),
        ("arveloven, jf. inkassoloven (inkl.) § 5", "arveloven"),
        ("arveloven, jf. inkl. § 5", "arveloven"),
        ("Arveloven sier noe annet, se også inkl. § 5", "Arveloven sier noe annet, se også"),
        ("Krav etter arveloven drives inn etter inkl. § 5", "Krav etter arveloven drives inn"),
    ],
)
def test_the_abbreviation_of_the_debt_collection_act_is_one_elsewhere(
    tmp_path: Path, citation: str, not_checked: str | None
) -> None:
    result = _with_short_titles(tmp_path, ALSO_WORDS).validate_citation(citation)
    assert result == _confirmed("inkassoloven-inkl", "5", not_checked)


PENAL_CODES = {
    "arveloven": "",
    "straffeloven-strl": "Straffeloven \u2013 strl",
    "militær-straffelov-milstrl": "Militær straffelov \u2013 milstrl",
}


@pytest.mark.parametrize(
    "citation",
    [
        "mil.strl. § 5",
        "mil. strl. § 5",
        "Se mil. strl. § 5, jf. arveloven",
        "mil. strl. § 5, jf. straffeloven",
        # The corpus does not have these, so nothing says which act they mean.
        "gml.strl. § 5",
        "da.strl. § 5, jf. arveloven",
    ],
)
def test_an_abbreviation_can_be_the_end_of_a_longer_one(tmp_path: Path, citation: str) -> None:
    """``mil. strl.`` is ``milstrl.``: § 5 of straffeloven is another ``§``."""
    result = _with_short_titles(tmp_path, PENAL_CODES).validate_citation(citation)
    assert (result["valid"], result["slug"]) == (False, None)


@pytest.mark.parametrize(
    ("citation", "slug", "not_checked"),
    [
        ("milstrl. § 5", "militær-straffelov-milstrl", None),
        ("§ 5 i mil. strl.", "militær-straffelov-milstrl", None),
        ("jf.strl. § 5", "straffeloven-strl", None),
        ("jfr. strl. § 5", "straffeloven-strl", None),
        ("Se bl.a. strl. § 5", "straffeloven-strl", "bl.a."),
        ("arveloven § 5, jf. mil. strl.", "arveloven", "mil. strl."),
    ],
)
def test_a_word_before_an_abbreviation_is_no_part_of_it(
    tmp_path: Path, citation: str, slug: str, not_checked: str | None
) -> None:
    result = _with_short_titles(tmp_path, PENAL_CODES).validate_citation(citation)
    assert result == _confirmed(slug, "5", not_checked)


def test_an_act_that_mentions_an_abbreviation_does_not_have_it(tmp_path: Path) -> None:
    """``offanskl. § 5`` was read as § 5 of the delegation under the law on procurement."""
    mentions = {"deleg-til-ad-etter-offanskl": "Deleg. til AD etter offanskl."}
    result = _with_short_titles(tmp_path, mentions).validate_citation("offanskl. § 5")
    assert (result["valid"], result["slug"]) == (False, None)
    assert "no act identifier" in result["reason"]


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
    started = time.process_time()
    result = large_reader.validate_citation(citation)
    assert time.process_time() - started < 0.5
    assert result == _refused(
        None,
        "the citation is 100000 characters long and at most 1000 can be checked; " + ONE_AT_A_TIME,
    )


@pytest.mark.parametrize(
    "filler",
    [
        "lov om ",
        "lov om (",
        "lov om a. b ",
        "arveloven (lov om (",
        "og ordet ",
        "(",
        "ordet (",
        "§ 5 ",
        "§ 5 i ",
        "§ 5 (a) i ",
        "§ 5 og a, ",
        "§ 5 i den nye avtalen ",
        "av avtalen ",
        "er avtalen ",
        "avtalens ord ",
        "i strid med ",
        "kapittel 2, ",
        "a.b.",
        "gravfl. ",
        "AB ",
        "a-",
        "nl-1 ",
    ],
)
def test_the_longest_citation_is_read_at_once(large_reader: CorpusReader, filler: str) -> None:
    citation = (filler * 1_000)[:965] + " forskrift-om-prøving-av-tiltak-1-ptl"
    started = time.process_time()
    large_reader.validate_citation(citation[:1_000])
    assert time.process_time() - started < 3


@pytest.mark.parametrize(
    "word", ["paragraf", "hjemmel", "bestemmelsen", "avtale", "lov", "forskrift"]
)
@pytest.mark.parametrize("end", ["_ § 5, jf.", "_ § 5", "x § 5, jf."])
def test_a_word_repeated_without_a_gap_is_read_at_once(
    large_reader: CorpusReader, word: str, end: str
) -> None:
    """Nothing says where one of them ends, so a pattern may not try every way to part them."""
    started = time.process_time()
    large_reader.validate_citation(f"{word * 70}{end} forskrift-om-prøving-av-tiltak-1-ptl")
    assert time.process_time() - started < 3


@pytest.mark.parametrize(
    "citation",
    [
        "§ 5" + " a." * 22 + " ordet, {}",
        "§ 5" + ", nr. 1" * 18 + ", jf. {}",
        "{} § 5" + ", 1." * 22 + " ordet",
        "Avtalen" + " nr. i:" * 22 + " ordet § 5, jf. {}",
        "Avtalen" + " nr. 12:" * 22 + " ordet § 5, jf. {}",
        "Lov om" + " m" * 36 + " ordet § 5, jf. {}",
    ],
    ids=["letters", "numbers", "behind the act", "Roman numerals", "two figures", "m.m."],
)
def test_no_part_of_a_citation_doubles_the_time(large_reader: CorpusReader, citation: str) -> None:
    """A part that can be read in two ways does: with these the answer took 5 to 20 seconds."""
    started = time.process_time()
    large_reader.validate_citation(citation.format("forskrift-om-prøving-av-tiltak-1-ptl"))
    assert time.process_time() - started < 0.5


@pytest.mark.parametrize(("length", "valid"), [(1_000, True), (1_001, False)])
def test_a_thousand_characters_can_be_checked(
    reader: CorpusReader, length: int, valid: bool
) -> None:
    """Room for the longest title of a current act: 538 characters on 2026-12-23."""
    citation = " (skatteloven-sktl) § 5-12".rjust(length, "x")
    assert reader.validate_citation(citation)["valid"] is valid
