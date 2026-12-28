"""Regression tests for the exact short-name citation contract (#585)."""

import json
from collections.abc import Callable, Collection
from datetime import UTC, datetime
from pathlib import Path

import pytest

from lovspor.mcp import CorpusReader, _slug_token_in_citation
from lovspor.slug_index import (
    SlugIndex,
    build_slug_index,
    names_in,
    short_name_entry,
    slugs_named,
)
from lovspor.storage.manifest import ManifestRecord


def cited_acts(
    slugs: Collection[str],
    citation_lower: str,
    token_in: Callable[[str, str], bool],
    claimed: Collection[str] = (),
) -> tuple[list[str], str | None]:
    """The acts that a whole citation names in one corpus state."""
    return names_in(slugs, citation_lower, token_in, claimed).acts_in(citation_lower)


@pytest.mark.parametrize("name", ["SKATTELOVEN", "SKTL."])
def test_short_names_are_case_insensitive(name: str) -> None:
    assert slugs_named(["skatteloven-sktl", "husleieloven-husll"], name) == ["skatteloven-sktl"]


@pytest.mark.parametrize(
    "citation",
    [
        "presskatteloven § 1",
        "skattelovenx § 1",
        "skatteloven-ekstra § 1",
        "presktl. § 1",
        "sktlx. § 1",
        "sktl § 1",
    ],
)
def test_short_name_citations_do_not_resolve_partial_tokens(citation: str) -> None:
    assert cited_acts(["skatteloven-sktl"], citation, _slug_token_in_citation) == ([], None)


@pytest.mark.parametrize(
    ("word", "slug"),
    [
        ("straffelovens", "straffelovens-ikraftsettingslov"),
        ("psykisk", "psykisk-helsevernforskriften"),
        ("REACH", "reach-forskriften"),
        ("brexit", "brexit-loven"),
        ("veglister", "veglister-normaltransport"),
    ],
)
def test_one_word_that_does_not_end_like_the_name_of_an_act_names_none(
    word: str, slug: str
) -> None:
    assert slugs_named([slug], word) == []
    assert slugs_named([slug], slug) == [slug]


@pytest.mark.parametrize(
    ("name", "slug"),
    [
        ("vegtrafikklov", "vegtrafikklov-vtrl"),
        ("skatteloven", "skatteloven-sktl"),
        ("barnelova", "barnelova-bl"),
        ("satsforskrift", "satsforskrift-fin"),
        ("byggesaksforskriften", "byggesaksforskriften-sak10"),
        ("merkeforskrifta", "merkeforskrifta-mat"),
        ("tjenestereglement", "tjenestereglement-forsvaret"),
        ("hovedreglementet", "hovedreglementet-hær"),
        ("delegeringsinstruks", "delegeringsinstruks-mlfm"),
        ("regnskapsinstruksen", "regnskapsinstruksen-folketrygdfondet"),
        ("psykisk-helsevernlov", "psykisk-helsevernlov-phvl"),
        ("nasjonal-transportplan", "nasjonal-transportplan-ntp"),
        ("tolltariffen", "tolltariffen-2026"),
        ("nytek23", "nytek23"),
    ],
)
def test_the_name_of_an_act_an_exact_slug_and_a_name_without_its_year_count(
    name: str, slug: str
) -> None:
    assert slugs_named([slug], name) == [slug]


@pytest.mark.parametrize(
    "word", ["ledd.", "mat.", "gass.", "avfall.", "17a.", "101.", "jordbruksvarer."]
)
def test_the_last_word_of_a_sentence_is_no_abbreviation(word: str) -> None:
    slugs = [
        "forskrift-til-sameigeloven-15-fjerde-ledd",
        "forskrift-om-ny-mat",
        "del-av-mynd-oppbevaring-av-gass",
        "forskrift-om-radioaktiv-forurensning-og-avfall",
        "overføring-av-myndighet-etter-bilansvarslova-17a",
        "delegering-etter-arbeidsmiljøloven-101",
        "markedsreguleringsforskriften-jordbruksvarer",
    ]
    assert slugs_named(slugs, word) == []
    assert cited_acts(
        ["skatteloven-sktl", *slugs], f"skatteloven § 5-12 {word}", _slug_token_in_citation
    ) == (["skatteloven-sktl"], None)


@pytest.mark.parametrize(
    ("abbreviation", "slug"),
    [
        ("feriel.", "ferieloven-feriel"),
        ("emgll.", "eiendomsmeglingsloven-emgll"),
        ("TEK17.", "byggteknisk-forskrift-tek17"),
        ("fsvl.", "lov-om-forsvunne-personar-fsvl"),
        ("tvangsloven.", "tvangsfullbyrdelsesloven-tvangsloven"),
        # Lovdata's own, which nothing in the slug shows to be abbreviations.
        ("fel.", "forskrift-om-elektriske-lavspenningsanlegg-fel"),
        ("fosa.", "forskrift-om-forsvars-og-sikkerhetsanskaffelser-fosa"),
        ("pkk.", "forskrift-om-periodisk-kjøretøykontroll-pkk"),
        ("spn.", "mandat-for-statens-pensjonsfond-norge-spn"),
        ("spu.", "mandat-for-statens-pensjonsfond-utland-spu"),
        ("fiskekspal.", "lov-om-eksportavgift-på-fiskevarer-fiskekspal"),
    ],
)
def test_an_abbreviation_stands_behind_the_name_of_an_act_or_ends_like_one(
    abbreviation: str, slug: str
) -> None:
    assert slugs_named([slug], abbreviation) == [slug]


def test_a_word_that_is_an_abbreviation_in_one_slug_names_every_slug_that_ends_in_it() -> None:
    # Naming only the first would confirm "§ 3 gjelder ferdsel i fjell." in that act.
    slugs = ["fjellova-fjell", "forskrift-om-ferdsel-i-fjell"]
    assert slugs_named(slugs, "fjell.") == slugs


def test_repeated_short_name_and_abbreviation_identify_one_act() -> None:
    assert cited_acts(
        ["skatteloven-sktl"],
        "skatteloven (sktl.) § 1, jf. skatteloven",
        _slug_token_in_citation,
    ) == (["skatteloven-sktl"], None)


def test_shared_abbreviation_refuses_both_acts() -> None:
    slugs = ["testloven-abc", "annenloven-abc"]

    assert slugs_named(slugs, "abc.") == slugs
    assert cited_acts(slugs, "abc. § 1", _slug_token_in_citation) == (
        [],
        "ambiguous citation: 'abc.' names 2 acts: testloven-abc, annenloven-abc; "
        "cite the canonical slug",
    )


@pytest.mark.parametrize("other", ["skatteloven-2", "delegering-etter-sktl"])
def test_a_name_of_one_act_says_which_a_shared_name_means(other: str) -> None:
    """Either name can be the shared one."""
    citation = "skatteloven (sktl.) § 5-12"
    found = cited_acts(["skatteloven-sktl", other], citation, _slug_token_in_citation)
    assert found == (["skatteloven-sktl"], None)


def test_a_name_of_another_act_settles_nothing() -> None:
    slugs = ["testloven-abc", "annenloven-abc", "tredjeloven-xyz"]
    assert cited_acts(slugs, "tredjeloven (abc.) § 1", _slug_token_in_citation) == (
        [],
        "ambiguous citation: 'tredjeloven' names tredjeloven-xyz; "
        "'abc.' names testloven-abc, annenloven-abc; cite the canonical slug",
    )


def test_canonical_slug_disambiguates_a_shared_abbreviation() -> None:
    assert cited_acts(
        ["testloven-abc", "annenloven-abc"],
        "testloven-abc (abc.) § 1",
        _slug_token_in_citation,
    ) == (["testloven-abc"], None)


def test_shared_abbreviation_includes_a_multiply_claimed_slug() -> None:
    assert cited_acts(
        ["testloven-abc"],
        "abc. § 1",
        _slug_token_in_citation,
        claimed=["annenloven-abc"],
    ) == (
        [],
        "ambiguous citation: 'abc.' names 2 acts: testloven-abc, annenloven-abc; "
        "cite the canonical slug",
    )


# --- whose abbreviation it is ---


def index_of(*acts: tuple[str, str, str]) -> SlugIndex:
    """One state of the corpus: the slug, the title and the short title of each act.

    An empty short title is one the file has as ``null``, ``-`` one it says nothing of.
    """
    records = {f"nl-{n}": _record(slug, title) for n, (slug, title, _short) in enumerate(acts)}
    lines = {"": "short_title: null\n", "-": ""}
    files = {
        f"{slug}.md": f"---\n{lines.get(short, f'short_title: {json.dumps(short)}{chr(10)}')}---\n"
        for slug, _title, short in acts
    }
    return build_slug_index(records, lambda record: files[record.markdown_path])


def _record(slug: str, title: str) -> ManifestRecord:
    return ManifestRecord(
        doc_type="lov",
        xml_hash="a" * 64,
        markdown_path=f"{slug}.md",
        source_dataset="gjeldende-lover",
        last_seen=datetime(2026, 4, 27, tzinfo=UTC),
        status="current",
        slug=slug,
        title=title,
    )


WORKING_ENVIRONMENT = (
    "arbeidsmiljøloven-aml",
    "Lov om arbeidsmiljø (arbeidsmiljøloven)",
    "Arbeidsmiljøloven \u2013 aml",
)
DELEGATED_UNDER_IT = (
    "deleg-til-arbeidstilsynet-etter-aml",
    "Delegering av myndighet etter arbeidsmiljøloven § 4-1",
    "Deleg. til Arbeidstilsynet etter aml.",
)
COMPANIES = ("selskapsloven-sel", "Lov om ansvarlige selskaper", "Selskapsloven \u2013 sel")


@pytest.mark.parametrize("name", ["aml.", "Aml.", "AML."])
@pytest.mark.parametrize(
    "acts",
    [
        (WORKING_ENVIRONMENT, DELEGATED_UNDER_IT),
        (DELEGATED_UNDER_IT, WORKING_ENVIRONMENT),
        # Written with its dot, and in capitals.
        (
            ("arbeidsmiljøloven-aml", "Lov om arbeidsmiljø", "Arbeidsmiljøloven \u2013 AML."),
            ("forskrift-om-delegering-etter-aml", "Forskrift om vern", "Delegering etter AML"),
        ),
    ],
)
def test_an_abbreviation_is_the_name_of_the_act_that_has_it_as_its_own(
    acts: tuple[tuple[str, str, str], ...], name: str
) -> None:
    """``aml. § 14-9`` was refused: the slugs of five regulations under the act end in ``aml``."""
    index = index_of(*acts)
    entry = short_name_entry(index, name)

    assert entry is not None
    assert entry[1].slug == "arbeidsmiljøloven-aml"
    assert cited_acts(index, f"{name.lower()} § 14-9", _slug_token_in_citation) == (
        ["arbeidsmiljøloven-aml"],
        None,
    )


def test_an_abbreviation_of_two_acts_is_refused_with_these_two() -> None:
    index = index_of(
        ("grunnloven-bokmål-grl", "Kongeriket Norges Grunnlov", "Grunnloven (bokmål) \u2013 Grl."),
        ("deleg-etter-grl", "Delegering etter Grunnloven", "Deleg. etter grl."),
        ("grunnlova-nynorsk-grl", "Kongeriket Noregs grunnlov", "Grunnlova (nynorsk) \u2013 Grl."),
    )
    assert cited_acts(index, "grl. § 100", _slug_token_in_citation) == (
        [],
        "ambiguous citation: 'grl.' names 2 acts: grunnloven-bokmål-grl, grunnlova-nynorsk-grl; "
        "cite the canonical slug",
    )


@pytest.mark.parametrize(
    ("word", "slug", "title", "short"),
    [
        (
            "offanskl.",
            "deleg-til-ad-etter-offanskl",
            "Delegering etter lov om offentlige anskaffelser",
            "Deleg. til AD etter offanskl.",
        ),
        (
            "tobakksl.",
            "ikrafttr-av-lov-1997-13-tobakksl",
            "Ikrafttredelse av lov 17. januar 1997 nr. 13",
            "Ikrafttr. av lov 1997:13 (tobakksl.)",
        ),
        (
            "fugl.",
            "forskrift-om-jakt-på-utsatt-fugl",
            "Forskrift om jakt på utsatt fugl",
            "Forskrift om jakt på utsatt fugl",
        ),
        ("strutsefugl.", "forskrift-om-strutsefugl", "Forskrift om strutsefugl", ""),
    ],
)
def test_an_abbreviation_that_no_act_has_as_its_own_names_none(
    word: str, slug: str, title: str, short: str
) -> None:
    """``offanskl. § 5`` was read as § 5 of the delegation that mentions the law."""
    index = index_of((slug, title, short))
    assert short_name_entry(index, word) is None
    assert cited_acts(index, f"{word} § 5", _slug_token_in_citation) == ([], None)


@pytest.mark.parametrize(
    "short", ["Byggteknisk forskrift (TEK17)", "Byggteknisk forskrift \u2013 TEK17"]
)
def test_an_abbreviation_right_behind_the_name_of_the_act_is_its_own(short: str) -> None:
    title = "Forskrift om tekniske krav til byggverk (Byggteknisk forskrift)"
    index = index_of(("byggteknisk-forskrift-tek17", title, short))
    assert short_name_entry(index, "TEK17.") == index["byggteknisk-forskrift-tek17"]


@pytest.mark.parametrize(
    "other",
    [
        (
            "deleg-etter-forskrift-om-sel",
            "Delegering av myndighet etter forskrift om forvaltning av sel på norskekysten § 5",
            "Deleg. etter forskrift om sel",
        ),
        (
            "forskrift-om-fangstforbud-av-ross-sel",
            "Forskrift om forbud mot fangst av Ross-sel.",
            "Forskrift om fangstforbud av Ross-sel",
        ),
        # Nothing says what the act is called.
        ("deleg-etter-sel", "Delegering", "-"),
    ],
)
def test_an_abbreviation_that_is_a_word_as_well_names_the_acts_it_did(
    other: tuple[str, str, str],
) -> None:
    """``§ 3 gjelder fangst av sel.`` is not a citation of ``Selskapsloven \u2013 sel``: the title
    of the other act is written out, and has the word."""
    index = index_of(COMPANIES, other)
    assert cited_acts(index, "sel. § 3", _slug_token_in_citation) == (
        [],
        f"ambiguous citation: 'sel.' names 2 acts: selskapsloven-sel, {other[0]}; "
        "cite the canonical slug",
    )


def test_a_slug_two_acts_claim_can_be_the_owner_of_the_abbreviation() -> None:
    called = {
        "deleg-etter-aml": "Deleg. etter aml.",
        "arbeidsmiljøloven-aml": "Arbeidsmiljøloven \u2013 aml",
    }
    slugs = [*called, "arbeidsmiljøloven-aml"]
    index = build_slug_index(
        {f"nl-{number}": _record(slug, "Lov") for number, slug in enumerate(slugs)},
        lambda record: f'---\nshort_title: "{called[record.slug or ""]}"\n---\n',
    )
    acts, refusal = cited_acts(index, "aml. § 1", _slug_token_in_citation, index.ambiguous)
    assert acts == []
    assert refusal is not None
    assert "a slug several current documents claim" in refusal


def test_a_file_is_read_once_and_only_for_an_abbreviation() -> None:
    asked: list[str] = []

    def text_of(record: ManifestRecord) -> str:
        asked.append(record.markdown_path)
        return '---\nshort_title: "Arbeidsmiljøloven \u2013 aml"\n---\n'

    index = build_slug_index({"nl-1": _record("arbeidsmiljøloven-aml", "Lov")}, text_of)
    short_name_entry(index, "arbeidsmiljøloven")
    assert asked == []
    short_name_entry(index, "aml.")
    short_name_entry(index, "aml.")
    assert asked == ["arbeidsmiljøloven-aml.md"]


def test_the_files_of_every_abbreviation_in_a_citation_are_read_at_once() -> None:
    asked: list[list[str]] = []

    def texts_of(records: list[ManifestRecord]) -> list[str | None]:
        asked.append([record.markdown_path for record in records])
        return [f'---\nshort_title: "Loven \u2013 {path[-6:-3]}"\n---\n' for path in asked[-1]]

    slugs = ["prøveloven-aal", "deleg-etter-aal", "prøveloven-bbl", "militærloven-milaal", "x-cll"]
    records = {f"nl-{number}": _record(slug, "Lov") for number, slug in enumerate(slugs)}
    index = build_slug_index(records, texts_of=texts_of)

    for _ in range(2):
        names_in(index, "prøveloven-aal, aal., mil. aal. og bbl. § 1", _slug_token_in_citation)

    assert asked == [[f"{slug}.md" for slug in slugs[:4]]]
    assert short_name_entry(index, "bbl.") == ("nl-2", records["nl-2"])
    assert len(asked) == 1


def test_a_file_that_cannot_be_read_leaves_the_abbreviation_open() -> None:
    records = {
        f"nl-{n}": _record(slug, "Lov") for n, slug in enumerate(["aloven-aal", "bloven-aal"])
    }
    said = '---\nshort_title: "Aloven \u2013 aal"\n---\n'
    both = build_slug_index(records, texts_of=lambda _records: [said, said.replace("aal", "bbl")])
    one = build_slug_index(records, texts_of=lambda _records: [said, None])

    assert slugs_named(both, "aal.", both) == ["aloven-aal"]
    assert slugs_named(one, "aal.", one) == ["aloven-aal", "bloven-aal"]


@pytest.mark.parametrize("name", ["ehandelsloven", "Ehandelsloven", "e-hl.", "ehandelsloven-e-hl"])
def test_an_abbreviation_can_have_a_hyphen(name: str) -> None:
    """``ehandelsloven § 8`` named no act: only ``hl`` was left off."""
    assert slugs_named(["ehandelsloven-e-hl", "ehandelsforskriften"], name) == [
        "ehandelsloven-e-hl"
    ]


@pytest.mark.parametrize(
    ("name", "slug"),
    [
        ("ehandelsloven-e", "ehandelsloven-e-hl"),
        ("hl.", "ehandelsloven-e-hl"),
        # "m.fl." and "i fjell" are no abbreviations of an act.
        ("sentralbankloven", "sentralbankloven-m-fl"),
        ("m-fl.", "endringslov-til-sentralbankloven-m-fl"),
        ("forskrift-om-jakt", "forskrift-om-jakt-i-fjell"),
        ("i-fjell.", "forskrift-om-jakt-i-fjell"),
    ],
)
def test_the_two_last_parts_of_a_slug_are_no_other_abbreviation(name: str, slug: str) -> None:
    assert slugs_named([slug], name) == []


def test_a_number_that_ends_a_sentence_names_no_act() -> None:
    """``grunnloven § 2, endret i 1977.`` was confirmed for the regulation of 1977."""
    slugs = ["prøveloven-pl", "forskrift-om-avsetning-1977"]

    assert slugs_named(slugs, "1977.") == []
    assert cited_acts(slugs, "prøveloven § 2, endret i 1977.", _slug_token_in_citation) == (
        ["prøveloven-pl"],
        None,
    )


@pytest.mark.parametrize("name", ["lex", "LEX", "lex.", "LEX."])
def test_three_character_name_requires_abbreviation_dot(name: str) -> None:
    expected = ["lex"] if name.endswith(".") else []
    assert slugs_named(["lex"], name) == expected


@pytest.mark.parametrize(
    ("name", "slug"),
    [("LEX.", "lex"), ("lex..", "lex"), ("appendix", "appendix"), ("APPENDIX.", "appendix")],
)
def test_short_name_preserves_terminal_letters_when_stripping_dots(
    name: str,
    slug: str,
) -> None:
    assert slugs_named([slug], name) == [slug]


@pytest.mark.parametrize("name", ["APPENDIXX", "APPENDIXX.", "APPENDIXX..", "appendiXX."])
def test_short_name_keeps_repeated_terminal_x_after_case_normalization(name: str) -> None:
    assert slugs_named(["appendi", "appendix", "appendixx"], name) == ["appendixx"]


@pytest.mark.parametrize(
    "citation",
    [
        "testloven-abc pretestloven-abc",
        "pretestloven-abc testloven-abc pretestloven-abc",
    ],
)
def test_slug_token_finds_valid_occurrence_before_invalid_last(citation: str) -> None:
    assert _slug_token_in_citation("testloven-abc", citation)


@pytest.mark.parametrize(
    ("slug", "citation", "expected"),
    [("a", "aa a", True), ("aaa", "aaaa aaa", True), ("aaa", "aaaa", False)],
)
def test_overlapping_slug_occurrences_respect_word_boundaries(
    slug: str,
    citation: str,
    expected: bool,
) -> None:
    assert _slug_token_in_citation(slug, citation) is expected


def test_citation_checks_adjacent_occurrences_of_manifest_slug(tmp_path: Path) -> None:
    # Manifests accept string slugs without an alphabet restriction. An underscore
    # is a non-word boundary under the citation parser's documented alphabet.
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "version": 1,
                "generated_at": "2026-05-01T04:00:00Z",
                "documents": {
                    "doc-a": {
                        "doc_type": "lov",
                        "xml_hash": "hash-a",
                        "markdown_path": "lover/_.md",
                        "source_dataset": "gjeldende-lover",
                        "last_seen": "2026-05-01T04:00:00Z",
                        "status": "current",
                        "slug": "_",
                    },
                },
            },
        ),
    )
    verdict = CorpusReader(tmp_path).validate_citation("a__")
    assert verdict["valid"] is True
    assert verdict["slug"] == "_"


@pytest.mark.parametrize(
    ("slug", "citation", "expected"),
    [
        ("", "", True),
        ("", "x", False),
        ("", "x y", False),
        ("lov", "lov", True),
        ("lov", "", False),
        ("lov", "blov lovb lov-x xlov", False),
        ("lov", "blov lovb lov-x xlov lov", True),
        ("lov", "lovlovlov lov", True),
        ("æøå-loven", "xæøå-loven, æøå-loven.", True),
        ("æøå-loven", "xæøå-lovenå", False),
        ("a.b", "a.b", True),
        ("a.b", "axb", False),
    ],
)
def test_slug_token_every_occurrence_is_tried_and_both_ends_are_boundaries(
    slug: str,
    citation: str,
    expected: bool,
) -> None:
    # Guards #674: a bounded iteration must still visit every occurrence,
    # including overlapping ones, and judge both boundaries of each.
    assert _slug_token_in_citation(slug, citation) is expected


def test_slug_token_search_is_bounded_by_the_citation_length() -> None:
    # Guards #674: the search over a citation that repeats a non-token
    # occurrence many times ends after a number of steps proportional to
    # the citation, so a broken advance cannot loop forever.
    citation = "x" + "presskatteloven-sktl " * 2_000
    assert not _slug_token_in_citation("skatteloven-sktl", citation)
    assert _slug_token_in_citation("skatteloven-sktl", citation + "skatteloven-sktl")


@pytest.mark.parametrize("slug", ["a+b", "a*b", "a?b", "a[b", "a(b", r"a\b", "a|b", "^a$"])
def test_slug_token_regex_metacharacters_remain_literal(slug: str) -> None:
    # The former str.find contract accepts literal strings, including strings
    # that would be invalid regex syntax or would match different text.
    assert _slug_token_in_citation(slug, f"({slug})")
    assert not _slug_token_in_citation(slug, "ab aab a b")


@pytest.mark.parametrize(
    ("adjacent", "expected"),
    [
        ("0", False),
        ("-", False),
        ("ä", False),
        ("ö", False),
        ("ü", False),
        ("_", True),
        (".", True),
        ("\n", True),
    ],
)
def test_slug_token_preserves_boundary_alphabet_on_each_side(
    adjacent: str,
    expected: bool,
) -> None:
    # Both boundaries use _SLUG_CHARACTER, rather than regex word boundaries.
    assert _slug_token_in_citation("lov", adjacent + "lov") is expected
    assert _slug_token_in_citation("lov", "lov" + adjacent) is expected


def test_the_titles_are_those_of_every_act_though_several_claim_one_slug() -> None:
    titles = ["Lov om havner (havneloven)", "Lov om havner og kaier", "Lov om havner", "Lov om ro"]
    slugs = ["havneloven", "kailoven", "to-lover", "to-lover"]
    index = index_of(*((slug, title, "") for slug, title in zip(slugs, titles, strict=True)))

    assert [index.shares_its_title(slug) for slug in ("havneloven", "kailoven")] == [False, False]
    assert index.another_is_called(["lov", "om", "ro"], "kailoven")
    assert index.another_is_called(["lov", "om", "havner"], "kailoven")
    assert not index.another_is_called(["lov", "om", "havner"], "havneloven")
    assert not index.another_is_called(["lov", "om", "havner", "og"], "havneloven")
