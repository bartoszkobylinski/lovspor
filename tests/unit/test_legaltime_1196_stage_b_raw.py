"""#1196 Stage B: the raw XML reconciled with the model (ADR-0020 Addendum 1, rules 3.4, 5a, 6, 8).

The raw XML is read again on its own path, not through the parser it checks. Every occurrence and
every stem hit gets a place: a provision, the editorial front list, the title, a chapter or part
heading, or text outside any provision. Per provision the raw count must equal the model's; a
provision holding a nested amendment of another act is a host (rule 5a). Only the header and the
front list may hold extra occurrences. The markup is synthetic; the shapes are the archive's
(lti/2021/nl-20210618-097.xml: front list item 15, §§ 13-2, 13-4, 15-8, and § 18-2 nr. 15).
"""

from lovspor.legaltime import actwide_raw as raw
from lovspor.legaltime import actwide_scan as scan
from lovspor.legaltime.document import Document
from tests.unit.test_legaltime_893_nested_timing import _doc, _header
from tests.unit.test_legaltime_1196_stage_b_scan import PAIRS, STEMS

ACT = "lov/2021-06-18-97"
MEMBER = "lti/2021/nl-20210618-097.xml"
FRISKOLE = "lov/2003-07-04-84"
FRONT = (
    '<article class="defaultP">Følgende lover endres:<ul class="defaultList">'
    '<li data-name="1"><article class="listArticle"><article class="legalP">'
    "Lov 4. juli 2003 nr. 84 om frittståande skolar (friskolelova).</article></article></li>"
    "</ul></article>"
)


def _article(key: str, *ledd: str, inner: str = "") -> str:
    label = key.replace("§", "§ ")
    body = "".join(f'<article class="legalP">{t}</article>' for t in ledd)
    return (
        f'<article class="legalArticle" data-name="{key}"><span class="legalArticleHeader">'
        f'<span class="legalArticleValue">{label}.</span></span>{body}{inner}</article>'
    )


NESTED = (
    '<article class="defaultP">15. I lov 4. juli 2003 nr. 84 om frittståande skolar gjøres'
    " følgende endringer:</article>"
)


def _act(
    *articles: str,
    front: str = FRONT,
    title: str = "Lov om barnevern",
    chapter: str = "Kapittel 13",
) -> Document:
    head = _header(ACT, "Kongen bestemmer", "2021-06-18 12:50", title, (FRISKOLE,))
    section = f'<section class="section"><h2>{chapter}</h2>{"".join(articles)}</section>'
    body = f"<h1>{title}</h1>{front}{section}"
    return _doc(MEMBER, head, body)


def _reconcile(document: Document) -> raw.Reconciled:
    assert STEMS is not None
    return raw.reconcile_act(document, PAIRS, STEMS)


def test_occurrences_held_by_the_model_reconcile_and_the_front_list_is_editorial() -> None:
    document = _act(
        _article("§13-2", "Elevar i skular etter friskolelova."), _article("§13-3", "Anna.")
    )
    result = _reconcile(document)
    assert result.complete
    assert (result.act_grounds, result.provision_grounds) == ((), {})
    assert result.located == {"§13-2": (1, 0, 0, 0, 0)}


def test_a_nested_amendment_makes_its_provision_a_host() -> None:
    document = _act(
        _article("§13-2", "Elevar i skular etter friskolelova."),
        _article("§18-2", "Endringar i andre lover:", inner=NESTED),
    )
    result = _reconcile(document)
    assert result.complete and result.act_grounds == ()
    assert list(result.provision_grounds) == ["§18-2"]
    assert "nested amendment" in result.provision_grounds["§18-2"]


def test_a_host_is_recorded_and_every_occurrence_in_it_is_its_ground() -> None:
    """Rule 8 (every occurrence nested) is decided on S⁻, so the raw reading names the hosts."""
    document = _act(_article("§18-2", "Elevar etter friskolelova.", inner=NESTED))
    result = _reconcile(document)
    assert result.hosts == ("§18-2",) and "rule 5a" in result.provision_grounds["§18-2"]


def test_an_occurrence_in_the_title_is_act_level() -> None:
    document = _act(_article("§1", "Anna."), title="Lov om friskolar")
    assert any("title" in g for g in _reconcile(document).act_grounds)


def test_an_occurrence_in_a_chapter_heading_is_act_level() -> None:
    document = _act(_article("§1", "Anna."), chapter="Kapittel 3. Friskolar")
    assert any("heading" in g for g in _reconcile(document).act_grounds)


def test_text_outside_any_provision_that_is_no_front_list_is_act_level() -> None:
    front = '<article class="defaultP">Merknad: friskolelova gjeld.</article>'
    result = _reconcile(_act(_article("§1", "Anna."), front=front))
    assert not result.complete
    assert any("outside" in g for g in result.act_grounds)


def test_a_front_list_citing_an_act_the_header_does_not_list_is_not_editorial() -> None:
    front = FRONT.replace("Lov 4. juli 2003 nr. 84", "Lov 4. juli 2003 nr. 85")
    assert not _reconcile(_act(_article("§1", "Anna."), front=front)).complete


def test_an_occurrence_in_a_note_the_model_drops_is_pinned_to_its_provision() -> None:
    note = '<article class="changesToParent">Endret ved friskolelova.</article>'
    document = _act(_article("§13-2", "Anna.", inner=note))
    result = _reconcile(document)
    assert result.complete
    assert "§13-2" in result.provision_grounds


def test_a_member_without_raw_xml_never_reconciles() -> None:
    document = _act(_article("§1", "Anna.")).model_copy(update={"raw": b""})
    result = _reconcile(document)
    assert not result.complete and result.act_grounds


def test_an_amending_member_reconciles_as_a_whole() -> None:
    amender = _doc(
        "lti/2022/nl-20220325-013.xml",
        _header("lov/2022-03-25-13", "2022-07-01", "2022-03-25 12:00", "Lov om endringar", (ACT,)),
        '<h1>Lov om endringar i friskolelova</h1><section class="section"><h2>I</h2>'
        '<article class="defaultP">I lov 18. juni 2021 nr. 97 om barnevern gjøres følgende'
        " endringer:</article>"
        '<article class="defaultP">§ 1 skal lyde:</article>'
        '<article class="futureLegalArticle" data-name="§1">'
        '<span class="futureLegalArticleHeader">§ 1.</span>'
        '<article class="legalP">Elevar etter friskolelova.</article></article></section>',
    )
    assert STEMS is not None
    assert raw.reconcile_member(amender, PAIRS, STEMS) is None
    dropped = '<article class="changesToParent">friskolelova</article>'
    noted = _doc(
        "lti/2022/nl-20220325-014.xml",
        _header("lov/2022-03-25-14", "2022-07-01", "2022-03-25 12:00", "Lov", (ACT,)),
        f'<section class="section"><h2>I</h2><article class="defaultP">Anna.{dropped}</article>'
        "</section>",
    )
    assert "raw XML" in (raw.reconcile_member(noted, PAIRS, STEMS) or "")


def test_scan_type_is_reused() -> None:
    assert scan.Hits is raw.Hits


def test_an_amending_law_listed_as_an_act_holds_only_nested_text() -> None:
    """Item 8, lov/2021-06-11-78: its occurrences are text for other acts (rule 8)."""
    future = (
        '<article class="futureLegalArticle" data-name="§7-4">'
        '<article class="legalP">Elevar i friskolar.</article></article>'
    )
    result = _reconcile(_act(_article("§1", "Anna."), future, front=""))
    assert any("another act outside every provision" in g for g in result.act_grounds)
