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

from lovspor.also_a_word import ALSO_A_WORD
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
    "skatteloven-sktl": "Lov om skatt av formue og inntekt (skatteloven)",
    "straffeprosessloven-strpl": "Lov om rettergang i straffesaker (straffeprosessloven)",
    "ekteskapsloven-el": "Lov om ekteskap (ekteskapsloven)",
    "havneloven-havnel": "Lov om havner, kaier og farleder (havneloven)",
    "dyrevernloven-dyrevl": "Lov om dyrevern (dyrevernloven)",
    "fergeforskriften": "Forskrift om fergetakster (fergeforskriften)",
    "nattfergeforskriften": "Forskrift om fergetakster om natten (nattfergeforskriften)",
    "kennelforskriften-kennelf": "Forskrift om hold av hund i kennel (kennelforskriften)",
    "endringsforskrift-til-havneloven": "Forskrift om endringer i havneloven og gebyr",
    "eksamensreglement-for-losskolen": "Eksamensreglement for losskolen",
    "avgiftsvedtaket": "Stortingsvedtak om avgifter for 2026",
    "avgiftsloven": "Stortingsvedtak om avgifter for 2026",
    "arveloven": "Lov om arv, dødsboskifte og pliktdel m.m. (arveloven)",
    "skifteopphevingsloven": "Lov om oppheving av lov om skifte og andre lover",
    "forskrift-om-skifte-asal": "Overgangsregler til lov 14. juni 2019 nr. 21 om arv. Oslo m.v.",
    "sis-loven": "Lov om Schengen informasjonssystem (SIS) [SIS-loven]",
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
        ("| § 216 i | Straffeprosessloven |", "straffeprosessloven-strpl", "216 i", None),
        # A paragraph does not end in a preposition, and a line can.
        ("§ 216 i\n\nStraffeprosessloven", "straffeprosessloven-strpl", "216 i", None),
        ("§ 216 i \n \n straffeprosessloven", "straffeprosessloven-strpl", "216 i", None),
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


@pytest.mark.parametrize(
    "citation",
    [
        "§ 216 i straffeprosessloven",
        "§ 216 i <i>straffeprosessloven</i>",
        "§ 216 i\nStraffeprosessloven",
        "§ 216 i\n**Straffeprosessloven**",
    ],
)
def test_an_i_before_the_act_is_the_preposition_though_the_act_has_both(
    reader: CorpusReader, citation: str
) -> None:
    result = reader.validate_citation(citation)
    assert (result["valid"], result["section_id"]) == (True, "216")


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
        # So has any other text a date.
        ("Vedtak av 3. mars 2015 § 257, straffeloven", "3. mars 2015"),
        ("kongelig resolusjon 5. juli 1928 nr. 5 § 257 i straffeloven", "5. juli 1928 nr. 5"),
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


@pytest.mark.parametrize(
    ("title", "cited"),
    [
        ("Forskrift til lov 20. mai 2005 nr. 28 om straff", "tolltariffen-2026) § 1"),
        ("Forskrift om toll etter lov om straff av 22. mai 1902 nr. 10", "tolltariffen-2026) § 1"),
        ("Forskrift om avtale av 11. desember 2008 nr. 36", "tolltariffen-2026) § 1"),
        (
            "Forskrift om nordisk konvensjon 6. februar 1931 nr. 1 mellom Norge og Sverige",
            "tolltariffen-2026) § 1",
        ),
        # The date of a treaty, and no number that says it is an act's.
        ("Lov om avtalen av 16. april 2021", "skatteloven) § 5-12"),
    ],
)
def test_the_date_of_what_a_title_names_is_not_that_of_the_act(
    reader: CorpusReader, title: str, cited: str
) -> None:
    """It is the title that is not the one of the act, and the refusal says so."""
    result = reader.validate_citation(f"{title} ({cited}")
    assert (result["valid"], result["slug"]) == (False, None)
    assert f"it also says {title!r}, so the § can be one of another text" in result["reason"]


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
        # The address names another § than the words of the link.
        "[§ 5-12](https://lovspor.no/lov/skatteloven-sktl/paragraf/3-4/)",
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
        ("5\nSkatteloven-sktl", "5"),
        ("\n\n5\n\nskatteloven-sktl\n", "5"),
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
        # Characters that stand for the act and the § inside the reader.
        "opplaeringslova § 1-1, jf. skatteloven-sktl \x01",
        "skatteloven-sktl og \x00 opplaeringslova § 1-1",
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
        (
            "skatteloven § 5-12, husleieloven",
            f"it names more than one act (husleieloven-husll, skatteloven-sktl); {ONE_AT_A_TIME}",
        ),
        ("skatteloven § 5-12 (husleieloven)", f"{BOTH_ACTS}; cite the canonical slug"),
        ("skatteloven § 5-12, jf. husleieloven § 12-3", f"{BOTH_ACTS}; cite the canonical slug"),
        ("skatteloven, særlig § 5-12, husleieloven", f"{BOTH_ACTS}; cite the canonical slug"),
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


# --- whose § it is ---

RIGHT_AT_IT = [
    "arveloven § 5",
    "«arveloven» § 5",
    "arveloven «§ 5»",
    "**arveloven** § 5",
    "[arveloven](lov/2019-06-14-21) § 5",
    "arveloven[^1] § 5",
    "arveloven\u00b9 § 5",
    "arveloven ny § 5",
    "arveloven nye § 5",
    "arveloven kapittel 2 § 5",
    "arveloven avdeling I § 5",
    "arveloven del A avsnitt 2 a § 5",
    "arveloven kap. 2a § 5",
    "arveloven (sist endret ved lov 17. juni 2016 nr. 71) § 5",
    "arveloven, som endret ved lov 17. juni 2016 nr. 71, § 5",
    "Lov om arv (arveloven) § 5",
    "arveloven (loven om arv, dødsboskifte og pliktdel m.m.) § 5",
    "arveloven (Lov om arv mv.) § 5",
    "§ 5 i arveloven",
    "§ 5 i «arveloven»",
    "§ 5 av arveloven",
    "§ 5 of the arveloven",
    "§ 5 in arveloven",
    "§ 5 i den nye arveloven",
    "§ 5 i den norske arveloven",
    "§ 5 i det nye arveloven",
    "§ 5 i gjeldende arveloven",
    "§ 5 i Lov om arv (arveloven)",
    "§ 5 «Regel» i arveloven",
    "§ 5 \u201cRegel\u201d i arveloven",
    "§ 5 (regel) i arveloven",
    # A place in the act parts them no more behind the § than before it.
    "§ 5 i kapittel 2 i arveloven",
    "§ 5 (kapittel 2) i arveloven",
    "§ 5 (i kapittel 2) i arveloven",
    "§ 5 første ledd kap. 2 a i arveloven",
    "§ 5 i del I i arveloven",
    "§ 5 inkl. annet ledd i arveloven",
    # Quotes and links around no more than its names.
    "«Lov om arv (arveloven)» § 5",
    "[Lov om arv](lov/1) (arveloven) § 5",
    "Lov om arv [heretter arveloven] § 5",
    "§ 5 nr. [2](lov/1) i arveloven",
    '"arveloven" § 5',
    "«den nye arveloven» § 5",
    "[den norske arveloven](lov/1) § 5",
    "*arveloven* § 5",
    "<i>arveloven</i> § 5",
    "avtalen* og arveloven* § 5",
    "«Den nye arveloven» § 5",
    "<b> arveloven </b> § 5",
    "§ 5 i <i>arveloven</i>",
    "§ 5 i\n*arveloven*",
    # A line does not end in a word that calls for the next one.
    "§ 5 i\nArveloven",
    "§ 5 av\n\nArveloven",
    "§ 5 første ledd i\nArveloven",
    "§ 5 av\nArveloven",
    "§ 5 i den nye\nArveloven",
    "§ 5 [første ledd](lov/1) i arveloven",
    "[§ 5](lov/1) [første ledd](lov/1) i [arveloven](lov/1)",
    "[lov 14. juni 2019 nr. 21](lov/1) om arv, dødsboskifte og pliktdel (arveloven) § 5",
    "«§ 5» i arveloven",
    '"§ 5" i arveloven',
    # The address of the act names it, and can name its § too.
    "[§ 5](https://lovspor.no/lov/arveloven/)",
    "[§ 5](https://lovspor.no/lov/arveloven/paragraf/5/)",
    "[§ 5](https://lovspor.no/lov/arveloven/) i arveloven",
    "[§ 5 i arveloven](https://lovspor.no/lov/arveloven/)",
    "arveloven [§ 5](https://lovspor.no/lov/arveloven/#paragraf-5)",
    "[loven](https://lovspor.no/lov/arveloven/) § 5",
    "[loven](https://lovspor.no/lov/arveloven/?utm_source=chatgpt.com) § 5",
    "[arveloven](https://lovspor.no/lov/arveloven/) § 5",
    "[arveloven](https://lovspor.no/lov/arveloven/paragraf/5/)",
    "[den nye arveloven](https://lovspor.no/lov/arveloven/) § 5",
    "[Lov om arv](https://lovspor.no/lov/arveloven/) § 5",
    "[Arveloven | Lovspor](https://lovspor.no/lov/arveloven/) § 5",
    "[Inheritance Act](https://lovspor.no/lov/arveloven/) § 5",
    "[arveloven § 5](https://lovspor.no/lov/arveloven/)",
    "[arveloven § 5](https://lovspor.no/lov/arveloven/paragraf/5/)",
    "https://lovspor.no/lov/arveloven/paragraf/5/",
    "<https://lovspor.no/lov/arveloven/> § 5",
    "arveloven § 5 ([lovspor.no](https://lovspor.no/lov/arveloven/paragraf/5/?utm_source=openai))",
    "[lovspor.no/lov/arveloven/paragraf/5](https://lovspor.no/lov/arveloven/paragraf/5/)",
    "[§ 5](https://lovspor.no/lov/arveloven/) (arveloven)",
    '<a href="https://lovspor.no/lov/arveloven/paragraf/5/">§ 5</a>',
    "<a href=https://lovspor.no/lov/arveloven/>arveloven</a> § 5",
    # With each of the characters without a width.
    "arve\xadlo\ufeffven\u200b §\u20605",
    "ar\u200cve\u200dloven § 5",
]


@pytest.mark.parametrize("citation", RIGHT_AT_IT)
@pytest.mark.parametrize(
    "text",
    [
        "{}",
        "Personalhåndboken, {}",
        "{}, jf. personalhåndboken",
        "Etter avtalen av 3. mars 2015 gjelder {} ikke",
    ],
)
def test_the_section_is_one_of_the_act_right_at_it_whatever_else_is_named(
    reader: CorpusReader, citation: str, text: str
) -> None:
    result = reader.validate_citation(text.format(citation))
    assert (result["valid"], result["slug"], result["section_id"]) == (True, "arveloven", "5")


ORDINALS = (
    "første fyrste andre anna annen annet tredje fjerde femte sjette sjuende syvende åttende "
    "åttande niende tiende ellevte tolvte trettende fjortande femtende sekstende syttende "
    "søttande attende nittende tjuende siste"
)
PARTS = "punktum punkt pkt. pkt setning strekpunkt avsnitt"
JOINTS = "og eller til samt i"


@pytest.mark.parametrize(
    "part",
    [
        *(f"{number} ledd" for number in ORDINALS.split()),
        *(f"første {part}" for part in PARTS.split()),
        *(f"første {joint} andre ledd" for joint in JOINTS.split()),
        *("nr. 1", "nr. 12", "(1)", "(a)", "1", "ii", "2. ledd", "1. pkt.", "første ledd i.f."),
        *("bokstav a", "bokstav a)", "litra a", "første ledd bokstav a, b og i"),
        *("bokstav a/b", "bokstav a - b", "bokstav a-c", "bokstav a til c", "bokstav a samt i"),
        *(
            "nr. 1-3",
            "nr. 2 a",
            "første ledd a 2. punktum",
            "1. ledd nr. 3",
            "annet ledd, bokstav f",
        ),
    ],
)
def test_the_parts_of_a_section_name_no_other_text(reader: CorpusReader, part: str) -> None:
    result = reader.validate_citation(f"Personalhåndboken, § 5 {part} i arveloven")
    assert (result["valid"], result["slug"], result["section_id"]) == (True, "arveloven", "5")
    assert result["not_checked"] == f"Personalhåndboken; {part}"


@pytest.mark.parametrize(
    "citation",
    [
        "§ 5, jf. nr. 3 i arveloven",
        "§ 5, jf. første ledd i arveloven",
        "§ 5 første ledd, jf. annet ledd i arveloven",
        "§ 5 (jf. 7 i arveloven)",
        "§ 5 samt pkt. 2 i arveloven",
        "§ 5 og annet ledd i arveloven",
        "§ 5; første ledd i arveloven",
        "§ 5. Annet ledd i arveloven",
        "§ 5, kapittel 3 i arveloven",
    ],
)
def test_a_second_reference_can_be_to_another_text_than_the_first(
    reader: CorpusReader, citation: str
) -> None:
    """``nr. 3 i arveloven`` is in the act, and § 5 is one of the lease."""
    alone = reader.validate_citation(citation)
    beside_another = reader.validate_citation(f"Leieavtalen {citation} gjelder ikke")
    assert (beside_another["valid"], beside_another["slug"]) == (False, None)
    assert beside_another["reason"].endswith(CITE_IT)
    assert (alone["valid"], alone["slug"]) in {(True, "arveloven"), (False, None)}


@pytest.mark.parametrize(
    "citation",
    [
        # What an open bracket or a new sentence begins is not said of the § before it.
        "Vedtektene § 5 (i arveloven er det annerledes)",
        "Vedtektene § 5 (av arveloven følger noe annet)",
        "Vedtektene § 5\nI arveloven er det annerledes",
        # The act has the forms and the clauses of another text for its own.
        "§ 5 i arvelovens standardvedtekter, jf. arveloven",
        "§ 5 i arvelovens forskrifter, jf. arveloven",
        "§ 5 i arveloven sin forskrift",
        "Arveloven-avtalen § 5, jf. arveloven",
        "arvelov-utkastet § 5, arveloven",
        # A circular has a letter and a number for its name.
        "§ 5 i G-1/98, arveloven",
        "§ 5 i T-5/95, arveloven",
        "§ 5 i L 100, arveloven",
        "arveloven (§ 5 i G-1/98)",
        # A closing quote ends the reference, and a capital begins a sentence.
        "«Leieavtalen § 5» første ledd i arveloven",
        "Vedtektene § 5\nI kapittel 2 i arveloven er det annerledes",
        "§ 5 arveloven sin forskrift",
        "§ 5 i arveloven sitt utkast, jf. arveloven",
        "§ 5 i arveloven sine forskrifter, jf. arveloven",
        "§ 5 i arvelova si forskrift, jf. arveloven",
        "§ 5 i arvelovens nye forskrift, jf. arveloven",
        "§ 5 i arvelovens «normalavtale», jf. arveloven",
        "§ 5 i arveloven's forskrift",
        '§ 5 i arveloven\'s "forskrift om skifte"',
        "§ 5 i arveloven\u2019s forskrift",
        '§ 5 i arvelovens "normalavtale", jf. arveloven',
        "§ 5 i arveloven sin «forskrift om skifte»",
        # The quote ends the name of the handbook, not the one of the act.
        "«Håndbok til arveloven» § 5",
        '"Vedtekter etter arveloven" § 5',
        "'Håndbok til arveloven' § 5",
        "„Håndbok til arveloven“ § 5",
        "[Håndbok til arveloven](https://example.org/h.pdf) § 5",
        "''Håndbok til arveloven'' § 5",
        # So does what sets a title apart in Markdown and HTML.
        "*Håndbok til arveloven* § 5",
        "**Håndbok til arveloven** § 5",
        "_Håndbok til arveloven_ § 5",
        "`Håndbok til arveloven` § 5",
        "<i>Håndbok til arveloven</i> § 5",
        '<STRONG class="t">Håndbok til arveloven</STRONG> § 5',
        "«Håndbok til arveloven kapittel 2» § 5",
        "[*Håndbok til arveloven*](https://example.org/h.pdf) § 5",
        "**[Håndbok til arveloven](https://example.org/h.pdf)** § 5",
        # The name can hold quotes itself.
        '«Håndbok "A" til arveloven» § 5',
        '"Håndbok "A" til arveloven" § 5',
        "“Håndbok \u2018A\u2019 til arveloven” § 5",
        "«Håndbok til «arveloven»» § 5",
        '«Håndbok til "arveloven"» § 5',
        '«Hvem arver? "Alt!" arveloven» § 5',
        "«Håndbok for A/S'et til arveloven» § 5",
        '[Håndbok "A" til arveloven](https://example.org/h.pdf) § 5',
        '*Håndbok "A" til arveloven* § 5',
        "*Håndbok A» til arveloven* § 5",
        # A quote that opens says no more of the § before it than a bracket does.
        "Vedtektene § 5 «av arveloven følger noe annet»",
        'Vedtektene § 5 "av arveloven følger noe annet"',
        # A line ends a sentence as well, if the next one does not go on with it.
        "Avtalen bygger på arveloven\n§ 5 i avtalen gir mer",
        "Avtalen bygger på arveloven\n\nparagraf 5 i avtalen gir mer",
        "Vedtektene § 5\nFørste ledd i arveloven gjelder ikke",
        "Vedtektene § 5\nKapittel 2 i arveloven gjelder ikke",
        "Vedtektene § 5\n\nførste ledd i arveloven gjelder ikke",
        "Vedtektene § 5\nÅttende ledd i arveloven gjelder ikke",
        "Vedtektene § 5\n- første ledd i arveloven gjelder ikke",
        "Vedtektene § 5\n* første ledd i arveloven gjelder ikke",
        "Vedtektene § 5\n\u2022 første ledd i arveloven gjelder ikke",
        "Vedtektene § 5\n\u2013 første ledd i arveloven gjelder ikke",
        # Whatever signs it begins with.
        "Avtalen bygger på arveloven\n**§ 5** i avtalen gir mer",
        "Vedtektene § 5\n## Første ledd i arveloven gjelder ikke",
        "Vedtektene § 5\n> (Første ledd i arveloven gjelder ikke)",
        "| Vedtektene § 5 | første ledd i arveloven |",
        "Vedtektene § 5: Første ledd i arveloven gjelder ikke",
        "Gjelder vedtektene § 5? Første ledd i arveloven gjelder ikke",
        "Husk vedtektene § 5! Første ledd i arveloven gjelder ikke",
        # An appendix has a § 5 of its own.
        "§ 5 i arveloven vedlegg 1",
        "§ 5 i arveloven (vedlegg 1)",
        "§ 5 i arveloven, vedlegg 1",
        # The link leads to the act, and its words name another text or the § of one.
        "[Vedtektene § 5](https://lovspor.no/lov/arveloven/)",
        "[§ 5](https://lovspor.no/lov/arveloven/) i vedtektene",
        "[§ 5](https://lovspor.no/lov/arveloven/) av vedtektene",
        "[§ 5](https://lovspor.no/lov/arveloven/) til vedtektene",
        "[§ 5](https://lovspor.no/lov/arveloven/) in the agreement",
        "[§ 5](https://lovspor.no/lov/arveloven/) of the agreement",
        "[§ 5](https://lovspor.no/lov/arveloven/) første ledd i vedtektene",
        "[§ 5](https://lovspor.no/lov/arveloven/) (1) nr. 2, i vedtektene",
        '<a href="https://lovspor.no/lov/arveloven/">§ 5</a> i vedtektene',
        '<a href="https://lovspor.no/lov/arveloven/paragraf/5/">skifteloven</a>',
        "[Håndbok til arveloven](https://lovspor.no/lov/arveloven/) § 5",
        "[Håndbok til arveloven](https://lovspor.no/lov/arveloven/paragraf/5/)",
        "[arvelovens forskrift](https://lovspor.no/lov/arveloven/) § 5",
        "[Lov om skifte](https://lovspor.no/lov/arveloven/) § 5",
        "[skifteloven](https://lovspor.no/lov/arveloven/) § 5",
        "[skifteloven](https://lovspor.no/lov/arveloven/paragraf/5/)",
        "[skifteloven § 5](https://lovspor.no/lov/arveloven/paragraf/5/)",
        "skifteloven [§ 5](https://lovspor.no/lov/arveloven/)",
        "arveloven vedlegg 1 § 5",
        "Vedlegg 1 § 5, arveloven",
        "arveloven, § 5 i vedlegg 1",
        # The title of a draft or a commentary is not the one of the act.
        "Lovforslag om arv, dødsboskifte og pliktdel § 5, arveloven",
        "Lovkommentar om arv § 5, arveloven",
    ],
)
def test_a_section_that_is_said_to_be_one_of_another_text_is_not_confirmed(
    reader: CorpusReader, citation: str
) -> None:
    result = reader.validate_citation(citation)
    assert (result["valid"], result["slug"]) == (False, None)
    assert result["reason"].endswith(CITE_IT)


@pytest.mark.parametrize(
    "citation",
    [
        "[§ 5](https://example.org/arveloven/)",
        "[Håndbok](https://example.org/arveloven/) § 5",
        "<https://example.org/arveloven/> § 5",
        '<a href="https://example.org/arveloven/">§ 5</a>',
    ],
)
def test_the_address_of_another_page_does_not_name_the_act(
    reader: CorpusReader, citation: str
) -> None:
    """Such a citation raised an error: the act was gone with the address."""
    why = "ambiguous citation: only the address of a link names 'arveloven'"
    assert reader.validate_citation(citation) == _refused(None, f"{why}; {CITE_IT}", "5")


@pytest.mark.parametrize(
    "citation",
    [
        "[skatteloven § 5-12](https://lovspor.no/lov/arveloven/)",
        "[§ 5-12 i skatteloven](https://lovspor.no/lov/arveloven/)",
        "[§ 5-12](https://lovspor.no/lov/arveloven/) i skatteloven",
        "[§ 5-12](https://lovspor.no/lov/arveloven/) første ledd i skatteloven",
        "[§ 5-12](https://lovspor.no/lov/arveloven/) (skatteloven)",
        '<a href="https://lovspor.no/lov/arveloven/paragraf/5/">skatteloven</a>',
        "skatteloven [§ 5-12](https://lovspor.no/lov/arveloven/)",
        # It stands on the other side of the link than the act, or behind other signs.
        "skatteloven [§ 5-12](https://lovspor.no/lov/arveloven/) arveloven",
        "Etter skatteloven [§ 5-12](https://lovspor.no/lov/arveloven/), arveloven",
        "skatteloven [§ 5-12](https://lovspor.no/lov/arveloven/) (arveloven)",
        "[§ 5-12](https://lovspor.no/lov/arveloven/) første ledd <i>i skatteloven</i>",
        '<a href="https://lovspor.no/lov/arveloven/"><b>§ 5-12</b></a> første ledd i skatteloven',
        "[skatteloven](https://lovspor.no/lov/arveloven/) § 5",
        "[skatteloven](https://lovspor.no/lov/arveloven/paragraf/5/)",
        "[lovspor.no/lov/skatteloven-sktl/](https://lovspor.no/lov/arveloven/) § 5",
        "[ skatteloven ](https://lovspor.no/lov/arveloven/) § 5",
    ],
)
def test_a_link_to_an_act_whose_words_name_another_is_refused(
    reader: CorpusReader, citation: str
) -> None:
    result = reader.validate_citation(citation)
    assert (result["valid"], result["slug"]) == (False, None)
    assert "skatteloven" in result["reason"]
    assert "arveloven" in result["reason"]


def test_a_link_and_the_words_behind_it_have_to_say_the_same_section(reader: CorpusReader) -> None:
    differ = (
        "the link and the words beside it do not name the same § of the same act; "
        "check one act and one § at a time"
    )
    link = "[§ 5](https://lovspor.no/lov/arveloven/)"
    assert reader.validate_citation(f"{link} a") == _refused("arveloven", differ)
    unknown = "skatteloven [§ 5-12](https://lovspor.no/lov/ukjent/)"
    assert reader.validate_citation(unknown) == _refused("skatteloven-sktl", differ)

    act = "https://lovspor.no/lov/straffeprosessloven-strpl/"
    confirmed = reader.validate_citation(f"[§ 216 i]({act}paragraf/216i/)")
    assert (confirmed["valid"], confirmed["section_id"]) == (True, "216 i")
    unclear = reader.validate_citation(f"[§ 216]({act}paragraf/216/) i praksis")
    assert unclear["valid"] is False
    assert "has both § 216 and § 216 i" in unclear["reason"]


@pytest.mark.parametrize(
    ("citation", "reason"),
    [
        ("[§ 5](https://lovspor.no/lov/arveloven/#paragraf-7)", "more than one provision"),
        (
            "[arveloven § 5](https://lovspor.no/lov/arveloven/paragraf/7/)",
            "more than one provision",
        ),
        ("[arveloven § 5](https://lovspor.no/lov/arveloven/§7)", "more than one provision"),
        (
            "[Forskrift til arveloven](https://lovspor.no/lov/arveloven/) § 5",
            "title of another act",
        ),
        (
            "Forskrift til arveloven [§ 5](https://lovspor.no/lov/arveloven/) (arveloven)",
            "title of another act",
        ),
        (
            "Forskriften [§ 5](https://lovspor.no/lov/arveloven/), arveloven",
            "'Forskriften' stands beside",
        ),
        (
            "[§ 5](https://lovspor.no/lov/arveloven/) Stortingets forretningsorden",
            "names more than one act",
        ),
        ("[§ 5](https://lovspor.no/lov/arveloven/) flg.", "more than one provision"),
        ("[§ 5](https://lovspor.no/lov/arveloven/) a", "do not name the same §"),
        ("[Lov om skatt [skatteloven]](https://lovspor.no/lov/arveloven/) § 5", "Lov om skatt"),
        (
            "[Stortingets forretningsorden](https://lovspor.no/lov/arveloven/) § 5",
            "stortingets-forretningsorden",
        ),
        (
            "[§ 5](https://lovspor.no/lov/arveloven/) (stortingets-forretningsorden)",
            "stortingets-forretningsorden",
        ),
        ("[§ 5](https://notlovspor.no/lov/arveloven/)", "only the address of a link names"),
        ("https://notlovspor.no/lov/arveloven/paragraf/5/", "was not read"),
        ("https://example.org/?u=https://lovspor.no/lov/arveloven/paragraf/5/", "was not read"),
        ("[§ 5](https://lovspor.no/lov/arveloven/kapittel/2/)", "only the address of a link names"),
    ],
)
def test_an_address_says_no_more_than_the_act_and_the_section_in_it(
    reader: CorpusReader, citation: str, reason: str
) -> None:
    result = reader.validate_citation(citation)
    assert result["valid"] is False
    assert reason in result["reason"]


@pytest.mark.parametrize(
    "citation",
    [
        '«Den nye "arveloven"» § 5',
        '*Den nye "arveloven"* § 5',
        '"arveloven" "§ 5"',
        'Avtalen "A" etter "arveloven" § 5',
        "Hans' avtale etter arveloven' § 5",
        '"Avtalen etter "arveloven" § 5',
    ],
)
def test_a_quote_that_ends_no_name_of_another_text_does_not_part_the_two(
    reader: CorpusReader, citation: str
) -> None:
    result = reader.validate_citation(citation)
    assert (result["valid"], result["slug"], result["section_id"]) == (True, "arveloven", "5")


def test_what_the_act_has_is_named_with_it(reader: CorpusReader) -> None:
    result = reader.validate_citation("§ 5 i arvelovens standardvedtekter, jf. arveloven")
    assert "the § can be one of 'arvelovens standardvedtekter'" in result["reason"]


@pytest.mark.parametrize(
    "citation", ["§ 5 arveloven", "§ 5 (arveloven)", "§ 5 første ledd arveloven"]
)
@pytest.mark.parametrize(
    ("text", "valid"),
    [
        ("{}", True),
        ("Se {} om pliktdel", True),
        ("{}, jf. personalhåndboken", True),
        ("Lov om arv {}, jf. personalhåndboken", True),
        ("Personalhåndboken {}", False),
        ("Etter avtalen gjelder {}", False),
        ("Lov om skifte {}", False),
        ("Regel {}", False),
    ],
)
def test_an_act_right_behind_the_section_has_it_when_nothing_is_named_before(
    reader: CorpusReader, citation: str, text: str, valid: bool
) -> None:
    result = reader.validate_citation(text.format(citation))
    assert (result["valid"], result["slug"]) == (valid, "arveloven" if valid else None)


APART = [
    "arveloven, § 5",
    "arveloven: § 5",
    "arveloven \u2013 § 5",
    "arveloven - § 5",
    "arveloven; § 5",
    "arveloven / § 5",
    "| arveloven | § 5 |",
    "arveloven » § 5",
    "§ 5 » arveloven",
    "[arveloven] § 5",
    "(arveloven) § 5",
    "arveloven (§ 5)",
    "arveloven kapittel 2 (§ 5",
    "arveloven kapittel 2, § 5",
    "arveloven i § 5",
    "arveloven sin § 5",
    "arveloven mv. § 5",
    "arveloven m. v. § 5",
    "arveloven m.m. § 5",
    "arveloven, særlig § 5",
    "arveloven, herunder § 5",
    "arveloven (bl.a. § 5",
    "arveloven, bl. a. § 5",
    "arveloven, bla. § 5",
    "arveloven, blant annet § 5",
    "arveloven, f.eks. § 5",
    "arveloven, f. eks. § 5",
    "arveloven, feks § 5",
    "arveloven, nemlig § 5",
    "arveloven, nærmere bestemt § 5",
    "arveloven, dvs. § 5",
    "arveloven (se § 5",
    "arveloven, jf. § 5",
    "arveloven, jfr. § 5",
    "arveloven, jf. særlig dens § 5",
    "arveloven med unntak av § 5",
    "arveloven, særleg § 5",
    "arveloven, mellom anna § 5",
    "arveloven, til dømes § 5",
    "arveloven, nemleg § 5",
    "arveloven, nærare bestemt § 5",
    "arveloven (sjå § 5",
    "arveloven, jamfør § 5",
    "arveloven » § 5",
    "arveloven (see § 5",
    "§ 5, arveloven",
    "§ 5 første ledd, arveloven",
    "§ 5, i arveloven",
    "§ 5: arveloven",
    "§ 5 \u2013 arveloven",
    "§ 5) (arveloven",
    "§ 5, kapittel 2, arveloven",
    "§ 5 i kapittel 2, arveloven",
    "§ 5, jf. første ledd, arveloven",
    "arveloven > § 5",
    "arveloven \u203a kapittel 2 \u203a § 5",
    "§ 5 \u2022 arveloven",
    "arveloven\n§ 5",
    "arveloven\n* § 5",
    "arveloven\n\n### § 5",
    "§ 5\n\narveloven",
    "§ 5\n\nførste ledd i arveloven",
]


@pytest.mark.parametrize("citation", APART)
@pytest.mark.parametrize(
    "text",
    [
        "{}",
        "Se {}.",
        "jf. {}",
        "Etter {}",
        "I medhold av {}",
        "I henhold til {}",
        "Iht. {}",
        "Ifølge {}",
        "Med hjemmel i {}",
        "Hjemmel: {}",
        "Rettsgrunnlag: {}",
        "Kilde: {}",
        "Slug: {}",
        "Gjelder {}",
        "Sjå {}",
        "Jamfør {}",
        "I samsvar med {}",
        "Ifølgje {}",
        "Med heimel i {}",
        "See {}",
        "Under {}",
        "Per {}",
        "Pursuant to {}",
        "According to {}",
        "Kapittel 2, {}",
        "{} (regel)",
        "Lov om arv, {}",
        "Lov om arv, dødsboskifte og pliktdel mv., {}",
    ],
)
def test_an_act_that_a_sign_parts_from_the_section_has_it_when_nothing_else_is_named(
    reader: CorpusReader, citation: str, text: str
) -> None:
    result = reader.validate_citation(text.format(citation))
    assert (result["valid"], result["slug"], result["section_id"]) == (True, "arveloven", "5")


@pytest.mark.parametrize(
    "citation",
    ["arveloven, § 5", "arveloven; § 5", "arveloven (§ 5", "arveloven » § 5", "§ 5, arveloven"],
)
@pytest.mark.parametrize(
    ("text", "named"),
    [
        # Acts that the corpus does not have, by name, by address and by title.
        ("Gravferdsloven, {}", "Gravferdsloven"),
        ("ekteskapslvoen, {}", "ekteskapslvoen"),
        ("gravfl., {}", "gravfl"),
        ("FSFIN, {}", "FSFIN"),
        ("vedtak-om-skifte, {}", "vedtak-om-skifte"),
        ("The Marriage Act, {}", "The Marriage Act"),
        ("Lov om ekteskap, {}", "Lov om ekteskap"),
        ("Lov om arveavgift, {}", "Lov om arveavgift"),
        ("Lov om arv og avgift, {}", "Lov om arv og avgift"),
        # Any other text, and none of them is on a list.
        ("Avtalen, {}", "Avtalen"),
        ("Vår personalhåndbok, {}", "Vår personalhåndbok"),
        ("Haagkonvensjonen, {}", "Haagkonvensjonen"),
        ("Vedtekter for laget, {}", "Vedtekter for laget"),
        ("Vedtak av 3. mars 2015, {}", "Vedtak"),
        ("Rundskriv nr. 5/2020, {}", "Rundskriv nr. 5/2020"),
        ("NS 8405:2008, {}", "NS 8405"),
        ("HR-2018-580-A, {}", "HR-2018-580-A"),
        ("[notatet](https://example.org/a), {}", "notatet"),
        ("Hansen, {}", "Hansen"),
        # What can be the subject as well as a source.
        ("Oppsigelse, {}", "Oppsigelse"),
        ("Den ansatte har krav på fri etter {}", "Den ansatte har krav på fri"),
        # Behind the two it can be named as well.
        ("{} i avtalen", "avtalen"),
        ("{} og vedtektene", "og vedtektene"),
        ("{}, ikke skifteloven", "ikke skifteloven"),
    ],
)
def test_anything_else_that_is_named_can_have_a_section_that_a_sign_parts_from_the_act(
    reader: CorpusReader, citation: str, text: str, named: str
) -> None:
    result = reader.validate_citation(text.format(citation))
    assert (result["valid"], result["slug"], result["section_id"]) == (False, None, "5")
    assert repr(named) in result["reason"]
    assert result["reason"].endswith(f"; {CITE_IT}")


CITE_IT = "if § 5 of 'arveloven' is meant, cite \"arveloven § 5\""


@pytest.mark.parametrize(
    ("citation", "between"),
    [
        ("§ 5 og arveloven", "og"),
        ("§ 5 første ledd bokstav a eller arveloven", "eller"),
        ("§ 5 samt i «arveloven»", "samt"),
        ("§ 5 & arveloven", "&"),
        ("§ 5 + arveloven", "+"),
        ("§ 5 / arveloven", "/"),
        ("arveloven \u2026 § 5", "\u2026"),
        ("Gjelder arveloven? § 5", "?"),
        ("Les arveloven! § 5", "!"),
        ("§ 5; arveloven", ";"),
        ("§ 5. Kapittel 2 i arveloven", "."),
        ("§ 5, ikke arveloven", "ikke"),
        ("§ 5, jf. arveloven", "jf"),
        ("§ 5, herunder arveloven", "herunder"),
        ("§ 5 er gitt i medhold av arveloven", "er gitt i medhold"),
        ("§ 5 i avtalen, arveloven", "i avtalen"),
        ("§ 5 i kapitalavtalen, arveloven", "i kapitalavtalen"),
        ("§ 5 om pliktdel i arveloven", "om pliktdel"),
        ("§ 5 «Regel om avtalen» i arveloven", "om avtalen"),
        ("arveloven. § 5", "."),
        ("arveloven kapittel 2. § 5", "."),
        ("Avtalen bygger på arveloven kap. 2. § 5 i avtalen gir mer", "."),
        ("arveloven, også § 5", "også"),
        ("arveloven, men § 5", "men"),
        ("§ 5 i a-ordningen, arveloven", "i a-ordningen"),
        ("arveloven & § 5", "&"),
        ("arveloven og § 5", "og"),
        ("arveloven, avtalen, § 5", "avtalen"),
        ("arveloven, kapitalavtale 2, § 5", "kapitalavtale 2"),
        ("arveloven, jf. gravferdsloven kapittel 2 § 5", "gravferdsloven"),
        ("arveloven om habilitet i § 5", "om habilitet"),
        ("arveloven for inntektsåret 2020 § 5", "for inntektsåret"),
        ("arveloven kan fravikes, § 5", "kan fravikes"),
        ("arveloven, tidligere § 5", "tidligere"),
        ("arveloven mfl. § 5", "mfl"),
        ("arveloven med forskrifter § 5", "med forskrifter"),
        # Whole words, and only those that stand between the two.
        ("arveloven krever medisin § 5", "krever medisin"),
        ("Regler om skifte av dødsbo: arveloven, ikke § 5", "ikke"),
        ("arveloven, ikke § 5 om skifte av dødsbo", "ikke"),
        ("arveloven om skifte av dødsbo, arveloven, ikke § 5", "ikke"),
    ],
)
def test_any_other_word_or_sign_between_the_act_and_the_section_parts_the_two(
    reader: CorpusReader, citation: str, between: str
) -> None:
    assert reader.validate_citation(citation) == _refused(
        None,
        f"ambiguous citation: {between!r} stands between the § and 'arveloven', so the § can be "
        f"one of another text; {CITE_IT}",
        "5",
    )


@pytest.mark.parametrize(
    "citation",
    [
        "Avtalen kan ikke ta utgangspunkt i andre myndigheters praksis som en norm etter § 5, da "
        "vurderingstema etter eksempelvis arveloven vil være et annet",
        "Styret skal vurdere om vilkårene er oppfylt etter arveloven, og deretter gi forslag til "
        "beregning av tilbudet etter § 5",
        "Dette gjelder særlig arveloven med forskrifter, det vises til merknadene til § 5",
        "Fristen framgår av § 5. Kapittel 7 i arveloven gjelder ikke for slike saker",
    ],
)
def test_the_section_of_a_sentence_that_names_an_act_elsewhere_is_not_confirmed(
    reader: CorpusReader, citation: str
) -> None:
    result = reader.validate_citation(citation)
    assert (result["valid"], result["slug"]) == (False, None)
    assert result["reason"].endswith(CITE_IT)


@pytest.mark.parametrize(
    ("citation", "section_id", "not_checked"),
    [
        ("gravferdsloven og arveloven § 5", "5", "gravferdsloven"),
        ("arveloven § 5 i Haagkonvensjonen", "5", "i Haagkonvensjonen"),
        ("Haagkonvensjonen § 5 i arveloven", "5", "Haagkonvensjonen"),
        ("føre-var-prinsippet, § 5 i arveloven", "5", "føre-var-prinsippet"),
        ("Lov om ekteskap, jf. § 5 i arveloven", "5", "Lov om ekteskap"),
        ("Lov om ekteskap jfr. § 5 i arveloven", "5", "Lov om ekteskap"),
        ("Lov om ekteskap, cf. § 5 i arveloven", "5", "Lov om ekteskap, cf."),
        ("Lov om ekteskap (se § 5 i arveloven)", "5", "Lov om ekteskap"),
        ("§ 5 første ledd i arveloven, etter covid-19", "5", "første ledd; covid-19"),
        ("§ 5 første ledd i arveloven, jf. forskriften", "5", "første ledd; forskriften"),
        ("§ 5 nr. 2 bokstav a og b i arveloven", "5", "nr. 2 bokstav a og b"),
        ("§ 5 første og andre ledd arveloven", "5", "første og andre ledd"),
        ("en dansk arving etter arveloven § 5", "5", "en dansk arving"),
        ("forslag til endring av arveloven § 5", "5", "forslag til endring"),
        ("den tidligere omtalte arveloven § 5", "5", "den tidligere omtalte"),
        ("arveloven § 5, jf. den gamle arveloven", "5", "den gamle"),
        ("Unntak, arveloven § 5, Unntak gjelder ikke", "5", "Unntak; Unntak gjelder ikke"),
        ("arveloven § 5, jf. dansk arvelov", "5", "dansk arvelov"),
        ("arveloven § 5 i arve- og skiftesaker", "5", "i arve- og skiftesaker"),
        ("arveloven § 5 (sørge-for-ansvaret)", "5", "(sørge-for-ansvaret)"),
        ("arveloven § 5, jf. vedtak-om-skifte", "5", "vedtak-om-skifte"),
        ("arveloven, særlig § 5", "5", "særlig"),
        ("Lov om arv, arveloven, § 5", "5", "Lov om arv"),
        ("arveloven, jf. gravferdsloven", None, "gravferdsloven"),
        # Neither the lines of a table nor the end of one is a word.
        ("| arveloven | § 5 | første ledd |", "5", "første ledd"),
        ("Avtalen gjelder ikke\nArveloven § 5", "5", "Avtalen gjelder ikke"),
        # A line that only ends in the letter of a preposition does not call for the next one.
        ("arveloven § 5 om energi\nFristen er kort", "5", "om energi | Fristen er kort"),
        ("arveloven § 5 om frister i\nSkiftesaker", "5", "om frister i Skiftesaker"),
        ("[§ 5](https://lovspor.no/lov/arveloven/) om pliktdel", "5", "om pliktdel"),
        ("[loven](https://lovspor.no/lov/arveloven/) § 5", "5", "loven"),
        ("[Se loven](https://lovspor.no/lov/arveloven/) § 5", "5", "loven"),
        ("[Les mer.](https://lovspor.no/lov/arveloven/) § 5", "5", "Les mer."),
        ("[Pliktdel mv.](https://lovspor.no/lov/arveloven/paragraf/5/)", "5", "Pliktdel mv."),
        ("[[1]](https://lovspor.no/lov/arveloven/paragraf/5/)", "5", "[1]"),
        ("[§ 5 nr. 2](https://lovspor.no/lov/arveloven/)", "5", "nr. 2"),
        ("[§ 5 andre ledd.](https://lovspor.no/lov/arveloven/)", "5", "andre ledd."),
        ("Håndboken, [§ 5](https://lovspor.no/lov/arveloven/) (arveloven)", "5", "Håndboken"),
        (
            "Unntak [§ 5](https://lovspor.no/lov/arveloven/) gir ikke Unntak",
            "5",
            "Unntak; gir ikke Unntak",
        ),
        (
            "Avtalen gir [§ 5](https://lovspor.no/lov/arveloven/) første ledd ikke",
            "5",
            "Avtalen gir; første ledd ikke",
        ),
        (
            "Avtalen gir [§ 5 første ledd](https://lovspor.no/lov/arveloven/) ikke",
            "5",
            "Avtalen gir; første ledd ikke",
        ),
        ("[Pliktdel](https://lovspor.no/lov/arveloven/#paragraf-5)", "5", "Pliktdel"),
        # An address with a § is a whole citation.
        ("[Vedtektene § 5](https://lovspor.no/lov/arveloven/paragraf/5/)", "5", "Vedtektene"),
        ("arveloven § 5 [[1]](https://lovspor.no/lov/arveloven/paragraf/5/)", "5", "[1]"),
        ("[§ 5](https://lovspor.no/lov/arveloven/paragraf/5/) i avtalen", "5", "i avtalen"),
        ("[Arveloven | Lovspor](https://lovspor.no/lov/arveloven/) § 5", "5", "Lovspor"),
        ("[arveloven](https://example.org/a) § 5", "5", "(https://example.org/a)"),
        ("[arveloven § 5](https://example.org/a)", "5", "(https://example.org/a)"),
        ("arveloven § 5 [første ledd](lov/1)", "5", "[første ledd](lov/1)"),
        ("[arveloven, kapittel 2] § 5", "5", "kapittel 2"),
        ("**Etter arveloven** § 5", "5", None),
        ("_Etter arveloven_ § 5", "5", None),
        ("## Kapittel 2, arveloven § 5", "5", "Kapittel 2"),
        ("> arveloven kapittel 2 > § 5", "5", "kapittel 2"),
    ],
)
def test_the_words_beside_the_act_and_its_section_are_handed_back(
    reader: CorpusReader, citation: str, section_id: str | None, not_checked: str | None
) -> None:
    assert reader.validate_citation(citation) == _confirmed("arveloven", section_id, not_checked)


@pytest.mark.parametrize(
    ("citation", "name"),
    [
        ("arveloven § 5 (testamentsforskrifta)", "testamentsforskrifta"),
        ("arveloven § 5 (tjenestereglementet)", "tjenestereglementet"),
        ("arveloven § 5 (påtaleinstruksen)", "påtaleinstruksen"),
        ("arveloven § 5 første ledd i gravferdsloven", "gravferdsloven"),
        ("Ekteskapslovens § 5 i arveloven", "Ekteskapslovens"),
        # Two words that share their ending are one name.
        ("arveloven § 5 i helse- og omsorgstjenesteloven", "omsorgstjenesteloven"),
        ("arveloven § 5 i ekteskaps- eller samboerloven", "samboerloven"),
        ("arveloven § 5, plan- eller bygningsloven", "bygningsloven"),
        # Its letters end "arveloven", but its name does not begin there.
        ("eloven § 5 i arveloven", "eloven"),
        # An address and an id that the corpus does not have.
        ("ekteskapsloven-ekt § 5 i arveloven", "ekteskapsloven-ekt"),
        ("arveloven § 5, endringslov-til-skifteloven-2026", "endringslov-til-skifteloven-2026"),
        ("arveloven § 5, sf-20120323-0248", "sf-20120323-0248"),
        ("arveloven § 5, nl-19910704-047", "nl-19910704-047"),
        # A title says it as well as a name.
        ("arveloven § 5 i lov om ekteskap", "lov om ekteskap"),
        ("arveloven § 5 (midlertidig forskrift om skifte)", "midlertidig forskrift om skifte"),
        ("arveloven § 5 (mellombels lov um skifte)", "mellombels lov um skifte"),
        ("arveloven § 5 i den nye loven om ekteskap", "loven om ekteskap"),
        ("arveloven § 5 i lova for skifteretten", "lova for skifteretten"),
        ("Forskrifter til lov om ekteskap § 5 i arveloven", "Forskrifter til lov om ekteskap"),
        ("Reglementet for skifteretten § 5 i arveloven", "Reglementet for skifteretten"),
        ("Forskr. som gjelder ekteskap § 5 i arveloven", "Forskr. som gjelder ekteskap"),
        ("Forskrift angående skifte § 5 i arveloven", "Forskrift angående skifte"),
        ("Forskrift vedrørende skifte § 5 i arveloven", "Forskrift vedrørende skifte"),
        (
            "Forskrift (ordensregler) for skoler § 5 i arveloven",
            "Forskrift (ordensregler) for skoler",
        ),
        ("arveloven § 5 første ledd, lov nr. 47 om ekteskap", "lov nr. 47 om ekteskap"),
        ("Lov 4. juli 1991 nr. 47 om ekteskap § 5 i arveloven", "Lov om ekteskap"),
        ("Stortingsvedtak om avgift for 2026 § 5 i arveloven", "Stortingsvedtak om avgift for"),
        ("Instruks for lensmenn mv. § 5 i arveloven", "Instruks for lensmenn mv"),
    ],
)
def test_a_name_of_an_act_on_the_other_side_of_the_section_can_have_it(
    reader: CorpusReader, citation: str, name: str
) -> None:
    """Though the act stands right at it: the text names two acts for one ``§``."""
    assert reader.validate_citation(citation) == _refused(
        None,
        f"ambiguous citation: the § can be one of {name!r}, and the slug 'arveloven' does not "
        f"carry that name; {CITE_IT}",
        "5",
    )


@pytest.mark.parametrize(
    ("citation", "not_checked"),
    [
        ("Lov om arv, dødsboskifte (arveloven) § 5", "Lov om arv, dødsboskifte"),
        ("§ 5 i lov om arv, dødsboskifte (arveloven)", "i lov om arv, dødsboskifte"),
        ("§ 5 i lov om arv (heretter kalt «arveloven»)", "i lov om arv (heretter kalt"),
        ("arveloven § 5, jf. lov om ekteskap", "lov om ekteskap"),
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


def test_of_a_link_whose_name_is_the_date_of_the_act_the_address_is_left(
    reader: CorpusReader,
) -> None:
    result = reader.validate_citation("[lov 26. mars 1999 nr. 14](lov/1), skatteloven § 5-12")
    assert result == _confirmed("skatteloven-sktl", "5-12", "(lov/1)")


@pytest.mark.parametrize("before", ["", "Personalhåndboken, "])
def test_a_title_can_end_in_a_bracket_of_its_own(tmp_path: Path, before: str) -> None:
    title = "Lov om Schengen informasjonssystem (SIS)"
    reader = _write_corpus(tmp_path, {"sis-loven": ["1"]})
    result = reader.validate_citation(f"{before}§ 1 i {title} (sis-loven)")
    assert (result["valid"], result["slug"], result["section_id"]) == (True, "sis-loven", "1")


@pytest.mark.parametrize(
    "title",
    [
        "Overgangsregler til lov 14. juni 2019 nr. 21 om arv. Oslo m.v.",
        "Overgangsregler til lov 14. juni 2019 nr. 21 om arv",
    ],
)
def test_a_title_is_compared_without_the_dates_in_it(reader: CorpusReader, title: str) -> None:
    result = reader.validate_citation(f"§ 1 i {title} (forskrift-om-skifte-asal)")
    assert (result["valid"], result["slug"]) == (True, "forskrift-om-skifte-asal")


@pytest.mark.parametrize(
    ("heading", "citation", "not_checked"),
    [
        ("Oppsigelse", "Oppsigelse, arveloven, § 5", "Oppsigelse"),
        ("Oppsigelse", "§ 5 oppsigelse, arveloven", "oppsigelse"),
        ("Vern mot oppsigelse", "arveloven, § 5 (vern mot oppsigelse)", "(vern mot oppsigelse)"),
        ("Vern mot oppsigelse", "§ 5, arveloven: vern mot oppsigelse", "vern mot oppsigelse"),
        ("Føre-var-prinsippet", "§ 5 (føre-var-prinsippet), arveloven", "(føre-var-prinsippet)"),
        ("Tiltak (EU) 2019/796", "§ 5 Tiltak (EU) 2019/796, arveloven", "Tiltak (EU) 2019/796"),
        ("Utbetaling til NAV", "§ 5 Utbetaling til NAV i arveloven", "Utbetaling til NAV"),
        # One that names a text, too.
        (
            "Krav til avtalen",
            "§ 5 første ledd: Krav til avtalen (arveloven)",
            "første ledd: Krav til avtalen",
        ),
        ("Vedtekter", "§ 5. Vedtekter, arveloven", "Vedtekter"),
        # One with a sign of its own at the end.
        ("Arvingens død.", "§ 5. Arvingens død. (arveloven)", "Arvingens død."),
        ("Omfanget av arven mv.", "§ 5 Omfanget av arven mv., arveloven", "Omfanget av arven mv."),
        ("Avkall (arv m.m.)", "§ 5 Avkall (arv m.m.), arveloven", "Avkall (arv m.m.)"),
        # One with a link, as the corpus writes it.
        (
            "Unntak fra [direktivet](eu/1)",
            "arveloven, § 5. Unntak fra [direktivet](eu/1)",
            "Unntak fra [direktivet](eu/1)",
        ),
        # One that begins like the parts of a §.
        ("Andre krav", "§ 5. Andre krav, arveloven", "Andre krav"),
    ],
)
def test_the_whole_heading_of_the_section_names_nothing_else(
    tmp_path: Path, heading: str, citation: str, not_checked: str
) -> None:
    result = _with_headings(tmp_path, heading).validate_citation(citation)
    assert (result["slug"], result.get("not_checked")) == ("arveloven", not_checked)


@pytest.mark.parametrize("part", ["Første ledd", "Kapittel 3"])
def test_a_section_without_a_heading_ends_a_sentence_too(tmp_path: Path, part: str) -> None:
    """An empty heading was found right behind the ``§``, and went with the full stop."""
    reader = _with_headings(tmp_path, "")
    result = reader.validate_citation(f"Kontrakten § 5. {part} i arveloven gjelder ikke")
    assert (result["valid"], result["slug"]) == (False, None)
    assert reader.validate_citation("arveloven, § 5")["valid"] is True


def test_a_full_stop_that_the_heading_does_not_have_parts_the_section_from_the_act(
    tmp_path: Path,
) -> None:
    result = _with_headings(tmp_path, "Oppsigelse").validate_citation("§ 5 Oppsigelse. Arveloven")
    assert (result["valid"], result["slug"]) == (False, None)
    assert "'.' stands between the § and 'arveloven'" in result["reason"]


@pytest.mark.parametrize(
    "citation",
    [
        "Vedtekter § 5, arveloven",
        "Vedtekter § 5 (arveloven)",
        "Vedtekter, § 5, arveloven",
        "arveloven, vedtekter § 5",
        "arveloven vedtekter § 5",
        "arveloven (vedtekter) § 5",
        "Vedtekter (arveloven) § 5",
        "§ 5 i vedtekter, arveloven",
        "§ 5 i vedtekter (arveloven)",
    ],
)
def test_a_heading_that_does_not_stand_as_one_can_be_the_name_of_another_text(
    tmp_path: Path, citation: str
) -> None:
    result = _with_headings(tmp_path, "Vedtekter").validate_citation(citation)
    assert (result["valid"], result["slug"]) == (False, None)
    assert "vedtekter'" in result["reason"].lower()


@pytest.mark.parametrize(
    ("heading", "word"),
    [
        ("Vern mot usaklig oppsigelse", "Oppsigelse"),
        ("Krav til driftshåndbok", "Driftshåndboken"),
        ("Krav til avtalen", "Avtalen"),
        ("Endringer i gravferdsloven", "gravferdsloven"),
        ("Voldtekt", "Seksuallovbrudd"),
    ],
)
def test_a_part_of_the_heading_or_the_one_of_the_chapter_can_name_another_text(
    tmp_path: Path, heading: str, word: str
) -> None:
    reader = _with_headings(tmp_path, heading, "Kapittel 2. Seksuallovbrudd")
    result = reader.validate_citation(f"{word}, arveloven, § 5")
    assert (result["valid"], result["slug"]) == (False, None)
    assert f"it also says '{word}'" in result["reason"]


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
    ("citation", "name"),
    [
        ("§ 1 i genloven (forskrift-om-planter-gmo)", "genloven"),
        ("§ 1 i planteforskriften (forskrift-om-planter-gmo)", "planteforskriften"),
        (
            "§ 14 a i arbeids- og velferdsforvaltningsloven (NAV-loven)",
            "velferdsforvaltningsloven",
        ),
    ],
)
def test_a_name_that_only_the_title_of_the_act_has_can_be_the_one_of_another(
    reader: CorpusReader, citation: str, name: str
) -> None:
    """The title of the regulation has both names in brackets, and one is the law it is under."""
    result = reader.validate_citation(citation)
    assert (result["valid"], result["slug"]) == (False, None)
    assert f"the § can be one of {name!r}, and the slug " in result["reason"]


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
        ("§ 257 i eldre straffelov og straffeloven", "eldre"),
        ("Utkastet til ny straffelov § 257, jf. straffeloven", "Utkastet til ny"),
        ("den svenske straffeloven § 257", "svenske"),
        # With quotes, a bracket or "norske" between the two.
        ("den gamle norske straffeloven § 257", "gamle"),
        ("den gamle «straffeloven» § 257", "gamle"),
        ("(dansk) straffeloven § 257", "dansk"),
        ("[dansk] straffeloven § 257", "dansk"),
        # Of a country that is on no list.
        ("etter den ungarske straffeloven § 257", "ungarske"),
        ("the old straffeloven § 257", "old"),
        ("the earlier straffeloven § 257", "earlier"),
        ("§ 257 of the Danish straffeloven", "Danish"),
        ("§ 257 i dansk straffelov, jf. straffeloven", "dansk"),
        ("den gamle straffeloven", "gamle"),
        # At the end of the line before.
        ("den gamle\nStraffeloven § 257", "gamle"),
        ("den gamle\n\nStraffeloven § 257", "gamle"),
        ("den svenske\nStraffeloven § 257", "svenske"),
        ("Forslag til\nStraffeloven § 257", "Forslag til"),
        # In a link to the act that has the name today, or beside its address.
        ("[den gamle straffeloven](https://lovspor.no/lov/straffeloven-strl/) § 257", "gamle"),
        ("[den gamle straffeloven § 257](https://lovspor.no/lov/straffeloven-strl/)", "gamle"),
        (
            "<a href=https://lovspor.no/lov/straffeloven-strl/>den gamle straffeloven § 257</a>",
            "gamle",
        ),
        ("den gamle [straffeloven](https://lovspor.no/lov/straffeloven-strl/) § 257", "gamle"),
        ("den gamle straffeloven [§ 257](https://lovspor.no/lov/straffeloven-strl/)", "gamle"),
        ("[§ 257](https://lovspor.no/lov/straffeloven-strl/) i den gamle straffeloven", "gamle"),
        ("[den gamle loven](https://lovspor.no/lov/straffeloven-strl/) § 257", "gamle"),
        (
            "den gamle straffeloven § 257: https://lovspor.no/lov/straffeloven-strl/paragraf/257/",
            "gamle",
        ),
        ("den gamle straffeloven (https://lovspor.no/lov/straffeloven-strl/) § 257", "gamle"),
        # Behind the name, set apart from it.
        ("straffeloven (opphevet) § 257", "opphevet"),
        ("straffeloven, som nå er opphevet, § 257", "opphevet"),
        ("straffeloven som ble opphevet i 2015 § 257", "opphevet"),
        ("§ 257 i straffeloven (den gamle)", "gamle"),
        ("§ 257 i straffeloven (opphevet i 2015)", "opphevet"),
        ("§ 257 i straffeloven, opphevet", "opphevet"),
        ("§ 257 i straffeloven som er opphevet", "opphevet"),
        ("§ 257 i straffeloven (utkast)", "utkast"),
        ("§ 257 i straffeloven (svensk lov)", "svensk"),
        ("straffeloven (opphevet)", "opphevet"),
        # Behind the §, or with the name of the country.
        ("straffeloven § 257 (den gamle)", "gamle"),
        ("straffeloven § 257 (den gamle loven)", "gamle"),
        ("straffeloven § 257 (gammel lov)", "gammel"),
        ("straffeloven § 257 (den gamle straffeloven)", "gamle"),
        ("straffeloven § 257 (gammel straffelov)", "gammel"),
        ("straffeloven § 257 (den svenske straffeloven)", "svenske"),
        ("straffeloven § 257 (den danske loven)", "danske"),
        ("straffeloven § 257 første ledd (dansk rett)", "dansk"),
        ("straffeloven, § 257 [Danmark]", "Danmark"),
        ("§ 257 i straffeloven (Sverige)", "Sverige"),
        # A year before the one of the act.
        ("straffeloven § 257 av 1902", "1902"),
        ("strl. § 257 (1902), jf. straffeloven", "1902"),
        ("straffeloven § 257 av 22. mai 1902 nr. 10", "22. mai 1902 nr. 10"),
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


@pytest.mark.parametrize(
    ("citation", "not_checked"),
    [
        # Said of the §, of its text in a later year, or of something else.
        ("straffeloven § 257 (opphevet)", "(opphevet)"),
        ("straffeloven § 257 (2020)", "(2020)"),
        ("straffeloven § 257 av 2005", "2005"),
        ("dommen fra Sverige, straffeloven § 257", "dommen fra Sverige"),
        ("den er opphevet, straffeloven § 257 gjelder", "den er opphevet; gjelder"),
        # A sentence that ends in such a word, and the citation behind it.
        ("Vedtaket ble opphevet (straffeloven § 257)", "Vedtaket ble opphevet"),
        ("Avtalen kan være på engelsk [straffeloven § 257]", "Avtalen kan være på engelsk"),
        ("Vedtaket er opphevet \u2013 straffeloven § 257", "Vedtaket er opphevet"),
        ("Dommen er opphevet\nStraffeloven § 257", "Dommen er opphevet"),
        ("straffeloven § 257, jf. dansk rett (Danmark)", "dansk rett (Danmark)"),
    ],
)
def test_a_year_or_a_country_that_is_not_the_one_of_the_act_is_handed_back(
    reader: CorpusReader, citation: str, not_checked: str
) -> None:
    result = reader.validate_citation(citation)
    assert result == _confirmed("straffeloven-strl", "257", not_checked)


def test_a_former_act_given_by_its_title_is_not_the_act_of_that_title(
    reader: CorpusReader,
) -> None:
    assert reader.validate_citation("eldre lov om arv (arveloven) § 5") == _refused(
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
        ("forvaltningsloven-fvl § 13 (den gamle)", "(den gamle)"),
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
        "'allmennaksjeloven-asal' does not carry that name; if § 5-1 of 'allmennaksjeloven-asal' "
        'is meant, cite "allmennaksjeloven-asal § 5-1"',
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
        # The name of the act itself with another ending, and no name at all.
        ("skattelovens § 5-12 (skatteloven-sktl)", "skatteloven-sktl", "5-12", "skattelovens"),
        ("skattelova § 5-12 (skatteloven)", "skatteloven-sktl", "5-12", "skattelova"),
        ("Skattelovens § 5-12, jf. skatteloven", "skatteloven-sktl", "5-12", "Skattelovens"),
        (
            "§ 2 i gjeldende arbeidsmiljølov, arbeidsmiljøloven",
            "arbeidsmiljøloven-aml",
            "2",
            "i gjeldende arbeidsmiljølov",
        ),
        ("den norske arveloven § 5", "arveloven", "5", "den norske"),
        ("den nye arveloven § 5", "arveloven", "5", "den nye"),
        ("Grunnlova § 100 (grunnloven-bokmål-grl)", "grunnloven-bokmål-grl", "100", "Grunnlova"),
        ("nl-19990326-014 § 5-12 (skatteloven)", "skatteloven-sktl", "5-12", None),
        (
            "X-avtalen, arvelovens kapittel 2 § 5, arveloven",
            "arveloven",
            "5",
            "X-avtalen, arvelovens kapittel 2",
        ),
        (
            "X-avtalen, arvelovens nye § 5, jf. arveloven",
            "arveloven",
            "5",
            "X-avtalen, arvelovens nye",
        ),
        (
            "X-avtalen, § 5 i arvelovens kapittel 2 (arveloven)",
            "arveloven",
            "5",
            "X-avtalen; i arvelovens kapittel 2",
        ),
        # At the end of a sentence.
        ("X-avtalen og arveloven, jf. § 5 i arvelova.", "arveloven", "5", "X-avtalen; i arvelova."),
    ],
)
def test_another_word_beside_the_section_does_not_unsettle_the_act(
    reader: CorpusReader, citation: str, slug: str, section_id: str, not_checked: str | None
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
    ("citation", "slug", "section_id", "not_checked"),
    [
        ("plan- og bygningsloven § 1-1", "plan-og-bygningsloven-pbl", "1-1", None),
        ("§ 1-1 i Plan- og bygningsloven", "plan-og-bygningsloven-pbl", "1-1", None),
        ("Etter plan- og  bygningsloven § 1-1", "plan-og-bygningsloven-pbl", "1-1", None),
        ("Hva er § 1-1 i plan- og bygningsloven?", "plan-og-bygningsloven-pbl", "1-1", "Hva er"),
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
        "Etter § 5, ekteskapsloven-el, jf. arveloven",
        "ekteskapsloven-el, jf. arveloven (§ 5)",
        # The brackets hold a remark on the act before them.
        "arveloven (jf. ekteskapsloven-el) § 5",
        "arveloven, jf. (ekteskapsloven-el) § 5",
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
        ("Se særlig § 5, ekteskapsloven-el", "særlig"),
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
        ("Kongen kan gi Forskrift til arveloven § 5", "Forskrift til", "arveloven"),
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
            "Lov om endringer i",
            "arveloven",
        ),
        (
            "Lov om endringer i lov 26. mars 1999 nr. 14 om skatt (skatteloven) § 5-12",
            "Lov om endringer i",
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
        ("Endringslov til arveloven § 5", "Endringslov til", "arveloven"),
        ("§ 5 i innføringsloven til arveloven", "innføringsloven til", "arveloven"),
        ("Tilleggslov 6. mars 1992 nr. 12 til arveloven § 5", "Tilleggslov til", "arveloven"),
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
            "Forskrift til",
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
        # What the law gives a power to, and no law that goes with another one.
        (
            "tillatelse etter gravferdsloven til å skifte som nevnt i arveloven § 5",
            "tillatelse etter gravferdsloven til å skifte som nevnt",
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


# --- the title of another act beside the name ---

HARBOUR = {
    "havneloven-havnel": "Havneloven \u2013 havnel",
    "dyrevernloven-dyrevl": "Dyrevernloven \u2013 dyrevl",
    "fergeforskriften": "",
    "kennelforskriften-kennelf": "",
    "endringsforskrift-til-havneloven": "",
}
"""Two laws and three regulations with a ``§`` 5 each. The title of the last names a law."""


@pytest.fixture(scope="module")
def harbour(tmp_path_factory: pytest.TempPathFactory) -> CorpusReader:
    ids = {slug: f"sf-20200101-000{n}" for n, slug in enumerate([*HARBOUR][2:])}
    ids["havneloven-havnel"] = "nl-20190621-070"
    return _with_short_titles(tmp_path_factory.mktemp("harbour"), HARBOUR, ids)


@pytest.mark.parametrize(
    ("citation", "slug"),
    [
        ("Lov om havner (havneloven) § 5", "havneloven-havnel"),
        (
            "Lov om havner, kaier og farleder mv. (havneloven \u2013 havnel.) § 5",
            "havneloven-havnel",
        ),
        ("§ 5 i loven om havner (heretter kalt «havneloven»)", "havneloven-havnel"),
        ("havneloven (lov om havner, kaier og farleder) § 5", "havneloven-havnel"),
        ("havneloven (heretter havnel.) § 5", "havneloven-havnel"),
        ("havneloven (også kalt havnel.) § 5", "havneloven-havnel"),
        ("havneloven (slug: `havneloven-havnel`) § 5", "havneloven-havnel"),
        ("Lova om havner, kaier og farleder m. v. (havneloven) § 5", "havneloven-havnel"),
        ("§ 5 i forskrifta om fergetakster (fergeforskriften)", "fergeforskriften"),
        ("Lov om havner, kaier og farleder § 5 (havneloven)", "havneloven-havnel"),
        ("Forskrift om fergetakster (fergeforskriften) § 5", "fergeforskriften"),
        (
            "Forskrift om endringer i havneloven (endringsforskrift-til-havneloven) § 5",
            "endringsforskrift-til-havneloven",
        ),
        # In other words, with the date of the act.
        ("lov 21. juni 2019 nr. 70 om havnevesenet (havneloven) § 5", "havneloven-havnel"),
        ("havnel. (lov 21. juni 2019 nr. 70 om havnevesenet (og kaier)) § 5", "havneloven-havnel"),
        (
            "lov 21. juni 2019 nr. 70 om havnevesenet (forordning (EU) 2017/352) (havneloven) § 5",
            "havneloven-havnel",
        ),
        ("§ 5 (lov 21. juni 2019 nr. 70 om havnevesenet, havneloven)", "havneloven-havnel"),
        ("havneloven § 5, lov 21. juni 2019 nr. 70 om havner, kapittel 1", "havneloven-havnel"),
        (
            "kennelforskriften § 5 \u2013 forskrift 1. januar 2020 nr. 1 om kenneler, kapittel 1",
            "kennelforskriften-kennelf",
        ),
    ],
)
def test_the_title_of_the_act_beside_its_name_is_one_name_with_it(
    harbour: CorpusReader, citation: str, slug: str
) -> None:
    result = harbour.validate_citation(f"{citation}, jf. avtalen")
    assert (result["valid"], result["slug"]) == (True, slug)


@pytest.mark.parametrize(
    ("citation", "title"),
    [
        # Of an act of the other kind, though the words are the same.
        ("Lov om fergetakster § 5 (fergeforskriften)", "Lov om fergetakster"),
        ("Lov om fergetakster (fergeforskriften) § 5", "Lov om fergetakster"),
        ("Forskrift om havner § 5 (havneloven)", "Forskrift om havner"),
        ("havneloven § 5 i Forskrift om havner og kaier", "Forskrift om havner og kaier"),
        # Of another act of the corpus, and of one that it does not have.
        ("Lov om dyrevern § 5 (havneloven)", "Lov om dyrevern"),
        ("Lov om dyrevern (havneloven) § 5", "Lov om dyrevern"),
        ("Lov om dyrevern, havneloven, § 5", "Lov om dyrevern"),
        ("havneloven (lov om dyrevern) § 5", "lov om dyrevern"),
        ("Lov om gravplasser (havnel.) § 5", "Lov om gravplasser"),
        ("Forskrift om fergetakster (kennelforskriften-kennelf) § 5", "Forskrift om fergetakster"),
        ("Forskrift om fyr (kennelforskriften) § 5", "Forskrift om fyr"),
        ("Lov angående fyr (havneloven) § 5", "Lov angående fyr"),
        # The one of the act in other words cannot be told from these.
        ("Lov om havnevesenet (havneloven) § 5", "Lov om havnevesenet"),
        ("Lov om havner, gebyr og farleder (havnel.) § 5", "gebyr og farleder"),
        ("havneloven (lov om havner (og kaier)) § 5", "og kaier"),
        ("Forskrift til dyrevernloven (kennelforskriften) § 5", "dyrevernloven"),
        # A regulation that changes the one in brackets, or is made under it.
        (
            "Forskrift om endring i forskrift om hold av hund (kennelforskriften) § 5",
            "Forskrift om endring",
        ),
        ("Forskrift om endring i forskrift om hund § 5, kennelforskriften", "Forskrift om endring"),
        (
            "Forskrift om gebyr etter forskrift om hold av hund (kennelforskriften) § 5",
            "Forskrift om gebyr",
        ),
    ],
)
def test_the_title_of_another_act_beside_the_name_can_have_the_section(
    harbour: CorpusReader, citation: str, title: str
) -> None:
    result = harbour.validate_citation(citation)
    assert (result["valid"], result["slug"]) == (False, None)
    assert f"'{title}" in result["reason"]


@pytest.mark.parametrize(
    ("citation", "title"),
    [
        ("Forskrift om endring av fergeforskriften § 5", "Forskrift om endring av"),
        ("Forskrift om endring i kennelforskriften § 5", "Forskrift om endring i"),
        ("Endringsforskrift til kennelforskriften § 5", "Endringsforskrift til"),
        ("Forskrift om unntak fra den nye kennelforskriften § 5", "Forskrift om unntak fra den"),
        ("Overgangsregler til fergeforskriften § 5", "Overgangsregler til"),
        ("Forskrift om endring av fergeforskriften § 5, fergeforskriften", "Forskrift om endring"),
        ("Forskrift om endring av fergeforskriften § 5 (fergeforskriften)", "Forskrift om endring"),
        ("Forskrift som utfyller fergeforskriften § 5", "Forskrift som utfyller"),
        (
            "Forskrift om gebyr etter dyrevernloven, kennelforskriften og fergeforskriften § 5",
            "Forskrift om gebyr etter dyrevernloven, kennelforskriften og",
        ),
    ],
)
def test_the_title_of_a_regulation_about_a_regulation_is_another_act(
    harbour: CorpusReader, citation: str, title: str
) -> None:
    result = harbour.validate_citation(citation)
    assert (result["valid"], result["slug"]) == (False, None)
    assert f"ambiguous citation: '{title}" in result["reason"]
    assert result["reason"].endswith("by its slug or short name, or the regulation alone")


@pytest.mark.parametrize(
    "title",
    [
        "Lov om endringer i dyrevernloven og",
        "Lov om ikraftsetting av dyrevernloven og",
        "Lov om ikrafttredelse av dyrevernloven og",
        "Lov om visse midlertidige unntak fra dyrevernloven og",
        "Lov om opphevelse av dyrevernloven samt",
        "Loven om gjennomføring av",
        "Lov om dispensasjon fra",
        "Lov om gebyr og avgift i",
        "Lov om fergetakster m.m. for øyene, og endringer i",
        "Lov om fergetakster mv. og endringer i",
        "Endringslova til",
        "Forskrifter til",
        "Forskrifta om gebyr etter",
        "Forskr. om gebyr etter",
        "Forskrift av 1. mai 2009 nr. 461 til",
        "Forskrift nr. 461 til",
        "Forskrift for havner etter",
        "Forskrift om gebyr etter dyrevernlova samt",
        "Forskrift om gebyr etter skipsl. og/eller",
        "Overgangsbestemmelser etter",
        "Overgangsregler om gebyr etter",
        "Overgangsføresegner for skip etter",
    ],
)
def test_the_title_of_an_act_about_a_law_is_another_act(harbour: CorpusReader, title: str) -> None:
    result = harbour.validate_citation(f"{title} havneloven § 5")
    assert (result["valid"], result["slug"]) == (False, None)
    assert "can begin the title of another act" in result["reason"]


@pytest.mark.parametrize(
    "citation",
    [
        *(
            f"Forskrift om gebyr {goes_on} havneloven § 5"
            for goes_on in (
                *("jf.", "jfr.", "(se", "med hjemmel i", "med heimel i", "hjemlet i", "gitt etter"),
                *("fastsatt i medhold av", "gjelder ikke, men", "og", "eller", "samt"),
            )
        ),
        *(
            f"{who} nærmere forskrifter om gebyr etter havneloven § 5"
            for who in (
                *("Kongen kan gi", "Det kan gis", "Kongen skal gje", "Styret kan fastsette"),
                *("Det må fastsettes", "Styret kan fastsetje", "Retten til å vedta"),
                *("Det kan vedtas", "Kongen gjev", "Departementet gir", "Direktoratet fastsetter"),
                "Departementet fastset",
            )
        ),
        "Overgangsreglene i havneloven § 5",
        "Overgangsstønad etter havneloven § 5",
    ],
)
def test_the_law_that_a_regulation_is_made_under_has_the_section(
    harbour: CorpusReader, citation: str
) -> None:
    result = harbour.validate_citation(citation)
    assert (result["valid"], result["slug"]) == (True, "havneloven-havnel")


VERBS = "kan skal må vil bør er var blir ble har hadde får fikk gir gjelder følger"


@pytest.mark.parametrize(
    "citation",
    [
        *(f"Forskriften om fyr {verb} etter {{}} § 5" for verb in VERBS.split()),
        "dyrevernloven og forskrift om fyr etter havneloven, som begge viser til {} § 5",
        "Forskrift om fyr åpner for garn i den utstrekning dette er unntatt i medhold av {} § 5",
        "Forskriften om fyr må leses i lys av {} § 5",
        "Dette følger ikke av forskrift om fyr, men av {} § 5",
        "Utgiftene til tilsyn etter lov om havner m.v., fordeles på skip som nevnt i {} § 5",
    ],
)
def test_a_title_does_not_go_on_into_another_clause(harbour: CorpusReader, citation: str) -> None:
    """No title of the corpus has a verb before the short name of another regulation."""
    result = harbour.validate_citation(citation.format("fergeforskriften"))
    assert (result["valid"], result["slug"]) == (True, "fergeforskriften")


def test_the_title_of_a_regulation_can_name_the_law_behind_a_verb(harbour: CorpusReader) -> None:
    """``Forskrift om hvem som er luftfartsmyndighet etter luftfartsloven`` is one."""
    result = harbour.validate_citation("Forskrift om hvem som er los etter havneloven § 5")
    assert (result["valid"], result["slug"]) == (False, None)


def test_the_title_of_the_act_that_a_regulation_changes_is_not_its_own(tmp_path: Path) -> None:
    """The slug of an examination regulation begins with a word that is no title."""
    slug = "eksamensreglement-for-losskolen"
    reader = _write_corpus(tmp_path, {slug: ["5"]}, {slug: "sf-20200101-0001"})
    title = TITLES[slug]

    changed = reader.validate_citation(f"{slug} (forskrift om endring av {title}) § 5")
    own = reader.validate_citation(f"{slug} ({title}) § 5")

    assert (changed["valid"], changed["slug"]) == (False, None)
    assert own == _confirmed(slug, "5", None)


def test_a_title_that_two_acts_share_tells_neither(tmp_path: Path) -> None:
    """The excise duties of a year have one title and two acts."""
    acts = {"avgiftsvedtaket": ["5"], "avgiftsloven": ["5"], "havneloven-havnel": ["5"]}
    reader = _write_corpus(tmp_path, acts)
    title = TITLES["avgiftsloven"]

    beside = reader.validate_citation(f"{title} (avgiftsloven) § 5")
    alone = reader.validate_citation(f"{title} (havneloven) § 5")

    assert beside == _confirmed("avgiftsloven", "5", title)
    assert (alone["valid"], alone["slug"]) == (False, None)


@pytest.mark.parametrize(
    ("slug", "valid"), [("fergeforskriften", True), ("nattfergeforskriften", False)]
)
@pytest.mark.parametrize("form", ["{} § 5, {}", "{}, § 5, {}", "{} § 5 ({})", "{} ({}) § 5"])
def test_a_title_cut_short_that_is_the_whole_one_of_another_act_is_that_of_the_other(
    tmp_path: Path, form: str, slug: str, valid: bool
) -> None:
    """``Forskrift om fergetakster`` and ``Forskrift om fergetakster om natten`` are two acts."""
    reader = _write_corpus(tmp_path, {"fergeforskriften": ["5"], "nattfergeforskriften": ["5"]})
    result = reader.validate_citation(form.format("Forskrift om fergetakster", slug))
    assert (result["valid"], result["slug"]) == (valid, slug if valid else None)


def test_a_title_ends_with_a_whole_word(tmp_path: Path) -> None:
    """The title of the second act is the name of the first but for its abbreviation."""
    reader = _write_corpus(tmp_path, {"havneloven-havnel": ["5"], "havneloven": ["5"]})
    result = reader.validate_citation("avtalen, jf. havneloven (havneloven-havnel) § 5")
    assert result == _confirmed("havneloven-havnel", "5", "avtalen")


# --- whose abbreviation it is ---


def _with_short_titles(
    root: Path, short_titles: dict[str, str], doc_ids: dict[str, str] | None = None
) -> CorpusReader:
    """A corpus of acts with one ``§`` 5 each, whose files say what each is called for short."""
    reader = _write_corpus(root, {slug: ["5"] for slug in short_titles}, doc_ids)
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
    ("citation", "not_checked"),
    [
        ("arbeidsmiljøloven (aml) § 5", "(aml)"),
        ("arbeidsmiljøloven [AML], § 5", "[AML]"),
        ("Etter arbeidsmiljøloven (heretter kalt AML) § 5 gjelder", "(heretter kalt AML); gjelder"),
        ("Avtalen, jf. arbeidsmiljøloven (AML) § 5", "Avtalen; (AML)"),
        ("Arbeidsmiljøloven \u2013 aml § 5", "aml"),
        ("arbeidsmiljøloven - AML § 5", "AML"),
    ],
)
def test_behind_the_name_of_its_act_an_abbreviation_needs_no_dot(
    tmp_path: Path, citation: str, not_checked: str
) -> None:
    """The file of the act has the two so for a short title."""
    result = _with_short_titles(tmp_path, WORKING_ENVIRONMENT).validate_citation(citation)
    assert result == _confirmed("arbeidsmiljøloven-aml", "5", not_checked)


@pytest.mark.parametrize(
    "citation",
    [
        "aml § 5",
        "arbeidsmiljøloven (xaml) § 5",
        "arbeidsmiljøloven (aml-avtalen) § 5",
        "Arbeidsmiljøloven \u2013 aml-avtalen § 5",
        "arbeidsmiljøloven (avtalen om aml) § 5",
        "arbeidsmiljøloven, avtalen (aml) § 5",
        "arbeidsmiljøloven, jf. aml § 5",
        "Avtale om AML (arbeidsmiljøloven) § 5",
        # The last part of their slugs is the abbreviation of another act, and a word.
        "forskrift-om-tvisteløsning-etter-aml (aml) § 5",
        "sanksjonsforskriften (vedtekter) § 5",
    ],
)
def test_elsewhere_a_word_that_an_act_has_for_its_abbreviation_is_no_name_without_the_dot(
    tmp_path: Path, citation: str
) -> None:
    acts = {**WORKING_ENVIRONMENT, "sanksjonsforskriften-vedtekter": ""}
    result = _with_short_titles(tmp_path, acts).validate_citation(citation)
    assert (result["valid"], result["slug"]) == (False, None)


@pytest.mark.parametrize(
    ("citation", "not_checked"),
    [
        ("aml § 5 (arbeidsmiljøloven)", "aml"),
        ("AML § 5, arbeidsmiljøloven", "AML"),
        ("aml § 5 første ledd (arbeidsmiljøloven)", "aml; første ledd"),
        ("§ 5 i aml (arbeidsmiljøloven)", "i aml"),
    ],
)
def test_before_the_section_an_abbreviation_needs_no_dot_when_its_act_is_named_behind_it(
    tmp_path: Path, citation: str, not_checked: str
) -> None:
    result = _with_short_titles(tmp_path, WORKING_ENVIRONMENT).validate_citation(citation)
    assert result == _confirmed("arbeidsmiljøloven-aml", "5", not_checked)


@pytest.mark.parametrize(
    ("citation", "said"),
    [
        ("Avtale om AML § 5 (arbeidsmiljøloven)", "it also says 'Avtale om"),
        ("aml-avtalen § 5 (arbeidsmiljøloven)", "it also says 'aml-avtalen'"),
        ("HMS-aml § 5 (arbeidsmiljøloven)", "it also says 'HMS-aml'"),
        ("aml § 5 i avtalen (arbeidsmiljøloven)", "'i avtalen' stands between"),
    ],
)
def test_an_abbreviation_without_its_dot_can_be_a_word_of_another_text(
    tmp_path: Path, citation: str, said: str
) -> None:
    result = _with_short_titles(tmp_path, WORKING_ENVIRONMENT).validate_citation(citation)
    assert (result["valid"], result["slug"]) == (False, None)
    assert said in result["reason"]


def test_a_longer_word_that_begins_with_the_abbreviation_is_named_whole(tmp_path: Path) -> None:
    reader = _with_short_titles(tmp_path, WORKING_ENVIRONMENT)
    assert reader.validate_citation("§ 5 i aml.s forskrift")["valid"] is False
    result = reader.validate_citation("Arbeidsmiljøloven \u2013 aml-avtalen § 5")
    assert "'aml-avtalen' stands between the § and 'arbeidsmiljøloven-aml'" in result["reason"]


def test_an_abbreviation_in_a_slug_is_read_as_it_is(tmp_path: Path) -> None:
    result = _write_corpus(tmp_path, {"husloven-(l": ["5"]}).validate_citation("husloven (l) § 5")
    assert result == _confirmed("husloven-(l", "5", "(l)")


@pytest.mark.parametrize(
    "citation",
    [
        "arveloven (markedsføringsloven) § 5",
        "arveloven [markedsføringsloven-mfl], § 5",
    ],
)
def test_brackets_behind_the_name_of_an_act_give_another_name_of_it(
    tmp_path: Path, citation: str
) -> None:
    """These two are of two acts, so the ``§`` can be one of either."""
    result = _with_short_titles(tmp_path, MARKETING).validate_citation(citation)
    assert (result["valid"], result["slug"]) == (False, None)
    two = "it names more than one act (arveloven, markedsføringsloven-mfl)"
    assert two in result["reason"]


@pytest.mark.parametrize(
    ("citation", "not_checked"),
    [("markedsføringsloven mfl. § 5", None), ("arveloven markedsføringsloven § 5", "arveloven")],
)
def test_a_whole_name_right_before_the_section_has_one_meaning(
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
        ("inkl. § 5, jf. arveloven", "inkassoloven-inkl"),
        ("arveloven, jf. inkl. § 5", "inkassoloven-inkl"),
        ("Arveloven sier noe annet, se også inkl. § 5", "inkassoloven-inkl"),
        ("Krav etter arveloven drives inn etter inkl. § 5", "inkassoloven-inkl"),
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
        ("arveloven, jf. inkassoloven (inkl.) § 5", "arveloven"),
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
    "forstraffeloven-forstrl": "Forstraffeloven \u2013 forstrl",
}


@pytest.mark.parametrize(
    "citation",
    [
        "mil.strl. § 5",
        "mil. strl. § 5",
        "mil strl. § 5",
        "Etter mil strl. § 5 er dette forbudt",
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
        ("§ 5 i mil strl.", "militær-straffelov-milstrl", None),
        ("jf.strl. § 5", "straffeloven-strl", None),
        ("jfr. strl. § 5", "straffeloven-strl", None),
        ("Se bl.a. strl. § 5", "straffeloven-strl", "bl.a."),
        ("arveloven § 5, jf. mil. strl.", "arveloven", "mil. strl."),
        # "for" is a word, though an act is called "forstrl.".
        ("krav for strl. § 5", "straffeloven-strl", "krav for"),
        ("krav etter forstrl. § 5", "forstraffeloven-forstrl", "krav"),
    ],
)
def test_a_word_before_an_abbreviation_is_no_part_of_it(
    tmp_path: Path, citation: str, slug: str, not_checked: str | None
) -> None:
    result = _with_short_titles(tmp_path, PENAL_CODES).validate_citation(citation)
    assert result == _confirmed(slug, "5", not_checked)


@pytest.mark.parametrize("name", ["strl.-forskriften", "Strl.-forskriften", "strl.-forskrift"])
@pytest.mark.parametrize("form", ["{} § 5", "§ 5 i {}", "straffeloven, jf. {} § 5", "{}, § 5"])
def test_an_abbreviation_can_be_the_beginning_of_a_longer_name(
    tmp_path: Path, name: str, form: str
) -> None:
    """``strl.-forskriften`` is a regulation under straffeloven."""
    result = _with_short_titles(tmp_path, PENAL_CODES).validate_citation(form.format(name))
    assert (result["valid"], result["slug"]) == (False, None)


@pytest.mark.parametrize(
    ("citation", "slug", "not_checked"),
    [
        ("jfr.strl. § 5", "straffeloven-strl", None),
        ("iht.strl. § 5", "straffeloven-strl", None),
        ("cf.strl. § 5", "straffeloven-strl", "cf."),
        # Two letters with a dot are initials, and no part of an abbreviation.
        ("Hr. F. kjl. § 5", "kjøpsloven-kjl", "Hr. F."),
        ("Etter bl.a. kjl. § 5", "kjøpsloven-kjl", "bl.a."),
        # A whole name has one meaning, whatever stands before it.
        ("strl. kjøpsloven § 5", "kjøpsloven-kjl", "strl."),
    ],
)
def test_what_stands_before_an_abbreviation_can_be_run_together_with_it(
    tmp_path: Path, citation: str, slug: str, not_checked: str | None
) -> None:
    buying = {
        "straffeloven-strl": PENAL_CODES["straffeloven-strl"],
        "kjøpsloven-kjl": "Kjøpsloven \u2013 kjl",
    }
    result = _with_short_titles(tmp_path, buying).validate_citation(citation)
    assert result == _confirmed(slug, "5", not_checked)


def test_an_act_that_mentions_an_abbreviation_does_not_have_it(tmp_path: Path) -> None:
    """``offanskl. § 5`` was read as § 5 of the delegation under the law on procurement."""
    mentions = {"deleg-til-ad-etter-offanskl": "Deleg. til AD etter offanskl."}
    result = _with_short_titles(tmp_path, mentions).validate_citation("offanskl. § 5")
    assert (result["valid"], result["slug"]) == (False, None)
    assert "no act identifier" in result["reason"]


# --- an abbreviation that is a word as well ---

WORDS = {
    "inkl.": "inkassoloven-inkl",
    "mfl.": "markedsføringsloven-mfl",
    "fjell.": "fjellova-fjell",
    "hol.": "holtlova-hol",
    "sel.": "selskapsloven-sel",
    "fat": "fat",
    "trafikkregler": "trafikkregler",
}
"""The names that a count in the corpus found in another sense, each with an act."""


@pytest.fixture(scope="module")
def words(tmp_path_factory: pytest.TempPathFactory) -> CorpusReader:
    own = {
        slug: f"{slug.split('-')[0].title()} \u2013 {word[:-1]}" if word.endswith(".") else ""
        for word, slug in WORDS.items()
    }
    others = {
        "arveloven": "",
        "dyrevernloven-dyrevl": "Dyrevernloven \u2013 dyrevl",
        "allmennaksjeloven-asal": "Allmennaksjeloven \u2013 asal",
        "sjøloven-sjøl": "Sjøloven \u2013 sjøl",
    }
    ids = {"inkassoloven-inkl": "nl-19880513-026"}
    return _with_short_titles(tmp_path_factory.mktemp("words"), others | own, ids)


def test_the_words_are_those_of_one_list() -> None:
    assert {word.rstrip(".") for word in WORDS} == ALSO_A_WORD


@pytest.mark.parametrize(
    ("citation", "slug", "not_checked"),
    [
        (
            "Etter asal. § 5 hører forvaltningen under styret",
            "allmennaksjeloven-asal",
            "hører forvaltningen under styret",
        ),
        ("avtalen, jf. sjøl. § 5 (ansvar)", "sjøloven-sjøl", "avtalen; (ansvar)"),
    ],
)
def test_an_abbreviation_that_is_a_word_only_without_its_dot_is_like_any_other(
    words: CorpusReader, citation: str, slug: str, not_checked: str
) -> None:
    """``asal`` is a tree, and the corpus never has it with a dot."""
    assert words.validate_citation(citation) == _confirmed(slug, "5", not_checked)


@pytest.mark.parametrize(
    "citation",
    [
        "Hansen mfl. § 5, jf. markedsføringsloven",
        "Gebyr, inkl. § 5, jf. inkassoloven",
        "Lufthavnens trafikkregler § 5",
        "Avtale om 500 fat § 5",
    ],
)
def test_a_word_right_at_the_section_has_it_alone_though_the_act_is_named_elsewhere(
    words: CorpusReader, citation: str
) -> None:
    result = words.validate_citation(citation)
    assert (result["valid"], result["slug"]) == (False, None)
    assert "it also says" in result["reason"]


@pytest.mark.parametrize(("word", "slug"), WORDS.items())
@pytest.mark.parametrize(
    ("form", "not_checked"),
    [
        ("{} § 5", None),
        ("{} § 5 første ledd", "første ledd"),
        ("Etter {} § 5", None),
        ("§ 5 i {}", None),
        ("§ 5 ({})", None),
        ("Regel, jf. {} § 5", "Regel"),
    ],
)
def test_the_act_of_a_word_has_the_section_when_nothing_else_is_named(
    words: CorpusReader, form: str, not_checked: str | None, word: str, slug: str
) -> None:
    assert words.validate_citation(form.format(word)) == _confirmed(slug, "5", not_checked)


@pytest.mark.parametrize("word", WORDS)
@pytest.mark.parametrize(
    "form", ["{} {} § 5", "{}, {} § 5", "{} og {} § 5", "{}, jf. {} § 5", "{} kap. 2 ({} § 5)"]
)
@pytest.mark.parametrize(
    "other", ["arveloven", "dyrevl.", "Lov om dyrevern", "gravferdsloven", "avtalen"]
)
def test_the_section_behind_a_word_can_be_one_of_whatever_else_is_named(
    words: CorpusReader, form: str, other: str, word: str
) -> None:
    """``aml. mfl. § 5`` is "aml. and others", ``ACT, inkl. § 5`` "§ 5 included"."""
    result = words.validate_citation(form.format(other, word))
    assert (result["valid"], result["slug"]) == (False, None)
    assert result["reason"].startswith("ambiguous citation: ")


@pytest.mark.parametrize(
    ("citation", "slug", "not_checked"),
    [
        # The whole name beside the abbreviation has one meaning.
        ("arveloven, jf. inkassoloven (inkl.) § 5", "inkassoloven-inkl", "arveloven"),
        ("markedsføringsloven (mfl.) § 5, jf. avtalen", "markedsføringsloven-mfl", "avtalen"),
        ("mfl. (markedsføringsloven) § 5", "markedsføringsloven-mfl", None),
        ("mfl. § 5 (markedsføringsloven)", "markedsføringsloven-mfl", None),
        ("§ 5 mfl. § 5", "markedsføringsloven-mfl", None),
        ("inkl. av 13. mai 1988 § 5", "inkassoloven-inkl", None),
        # The word joins what follows or what precedes, and names no act.
        ("arveloven § 5 inkl. annet ledd", "arveloven", "inkl. annet ledd"),
        ("§ 5 inkl. annet ledd i arveloven", "arveloven", "inkl. annet ledd"),
        ("§ 5 inkl. 2. ledd, arveloven", "arveloven", "inkl. 2. ledd"),
        ("§ 5 inkl. 2.ledd i arveloven", "arveloven", "inkl. 2.ledd"),
        ("arveloven § 5, inkl. forskrifter til loven", "arveloven", "inkl. forskrifter til loven"),
        ("arveloven § 5 bokstav h mfl.", "arveloven", "bokstav h mfl."),
        ("arveloven § 5 bokstav i mfl.", "arveloven", "bokstav i mfl."),
        ("arveloven § 5 bokstav h og i mfl.", "arveloven", "bokstav h og i mfl."),
        ("arveloven § 5 bokstav g, h eller i) mfl.", "arveloven", "bokstav g, h eller i) mfl."),
        ("arveloven § 5 litra a til i mfl.", "arveloven", "litra a til i mfl."),
        ("arveloven § 5 første punktum mfl.", "arveloven", "første punktum mfl."),
        ("arveloven § 5 første ledd m.fl.", "arveloven", "første ledd m.fl."),
        ("§ 5 i arveloven m.fl.", "arveloven", "m.fl."),
    ],
)
def test_a_word_that_can_name_no_act_there_leaves_the_section_to_the_one_that_is_named(
    words: CorpusReader, citation: str, slug: str, not_checked: str
) -> None:
    assert words.validate_citation(citation) == _confirmed(slug, "5", not_checked)


@pytest.mark.parametrize(
    ("citation", "why"),
    [
        ("§ 5 inkl. annet ledd", "§ 5 found but no act identifier"),
        ("§ 5 bokstav i mfl.", "§ 5 found but no act identifier"),
        ("mfl. § 5 mfl.", "the citation names more than one provision"),
        ("mfl. § 5 m.fl.", "the citation names more than one provision"),
        ("arveloven § 5 m.fl.", "the citation names more than one provision"),
        ("arveloven § 5, m. fl.", "the citation names more than one provision"),
        ("arveloven § 5a mfl.", "the citation names more than one provision"),
        ("arveloven m.fl. § 5", "'m.fl' stands between the § and 'arveloven'"),
        ("arveloven inkl. forskrift § 5", "'inkl. forskrift' stands between the § and 'arveloven'"),
        ("§ 5 inkl. arveloven", "'inkl' stands between the § and 'arveloven'"),
        ("Hansen mfl. § 5", "it also says 'Hansen'"),
        ("Gebyr, inkl. § 5", "it also says 'Gebyr'"),
        ("Etter avtalen om fangst av sel. § 5", "it also says 'avtalen om fangst'"),
        ("Ingen kan arve et fjell. § 5", "it also says 'Ingen kan arve et'"),
        ("arveloven, sel. § 5", "it also says 'arveloven'"),
        ("§ 5 sel. i vedtektene", "it also says 'vedtektene'"),
        ("§ 5 fat i vedtektene", "it also says 'vedtektene'"),
    ],
)
def test_a_refusal_says_what_a_word_can_mean(words: CorpusReader, citation: str, why: str) -> None:
    result = words.validate_citation(citation)
    assert result["valid"] is False
    assert why in result["reason"]


def test_a_number_before_and_others_keeps_its_letters(tmp_path: Path) -> None:
    """``§ 5-12 m.fl.`` was looked up as § 5-12 m."""
    reader = _write_corpus(tmp_path, {"skatteloven-sktl": ["5-12", "5-12 m"]})
    lettered = reader.validate_citation("skatteloven § 5-12 m")
    assert lettered == _confirmed("skatteloven-sktl", "5-12 m", None)
    result = reader.validate_citation("skatteloven § 5-12 første ledd m.fl.")
    assert (result["valid"], result["section_id"]) == (True, "5-12")
    result = reader.validate_citation("skatteloven § 5-12 m.fl.")
    assert "more than one provision" in result["reason"]


# --- hostile length ---


@pytest.fixture(scope="module")
def large_reader(tmp_path_factory: pytest.TempPathFactory) -> CorpusReader:
    """As many acts as the real corpus has, since each is looked for in the text."""
    root = tmp_path_factory.mktemp("large")
    title = "Forskrift om prøving av tiltak nr. {} (forskrift om tiltak)"
    records = {
        f"nl-{n}": _record(f"forskrift-om-prøving-av-tiltak-{n}-ptl").model_copy(
            update={"title": title.format(n)}
        )
        for n in range(6_000)
    }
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
        "kapittel 2 ",
        "sist endret ved ",
        "nærmere bestemt ",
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


def test_no_part_of_a_title_doubles_the_time(harbour: CorpusReader) -> None:
    started = time.process_time()
    harbour.validate_citation("Forskrift om gebyr i" + " de" * 24 + " ord fergeforskriften § 5")
    assert time.process_time() - started < 0.5


def test_the_titles_of_the_corpus_are_read_once(large_reader: CorpusReader) -> None:
    """The beginning of a title was compared with every one of them each time it is said."""
    beginnings = "Forskrift om prøving av tiltak " * 30
    started = time.process_time()
    large_reader.validate_citation(f"{beginnings} forskrift-om-prøving-av-tiltak-1-ptl § 5")
    assert time.process_time() - started < 1.5


@pytest.mark.parametrize(("length", "valid"), [(1_000, True), (1_001, False)])
def test_a_thousand_characters_can_be_checked(
    reader: CorpusReader, length: int, valid: bool
) -> None:
    """Room for the longest title of a current act: 538 characters on 2026-12-23."""
    citation = " skatteloven-sktl § 5-12".rjust(length, "x")
    assert reader.validate_citation(citation)["valid"] is valid
