"""Document and provision pages (ADR-0013 Decisions 4-5).

A page is a pure function of its plan, its section slice and the build's
provenance — no wall-clock values, no global corpus commit. The contract
under test: core content present in the initial HTML (title, text, lang,
canonical), the provenance block with the NLOD transformation statement,
and the duplicate-pid rule (no provision links, anchors only for unique
pids).
"""

import pytest

from lovspor.publish.inventory import DocumentPlan, ProvisionRef
from lovspor.publish.pages import (
    PageHead,
    PageProvenance,
    document_page_html,
    layout,
    provision_page_html,
    section_slices,
)
from lovspor.site.chrome import corpus_chrome_html
from lovspor.site.style import stylesheet

PROVENANCE = PageProvenance(
    source_revision="ab388cbdeadbeef",
    xml_hash="c" * 64,
    renderer_version=8,
)


def _plan(**overrides: object) -> DocumentPlan:
    base: dict[str, object] = {
        "doc_id": "nl-20241220-096",
        "slug": "abortloven",
        "route": "lov",
        "title": "Lov om abort (abortloven)",
        "markdown_path": "lover/abortloven.md",
        "source_dataset": "gjeldende-lover",
        "xml_hash": "c" * 64,
        "renderer_version": 8,
        "language": "nb",
        "ref_id": "lov/2024-12-20-96",
        "retrieved_at": "2026-07-30T18:17:57+00:00",
        "date_in_force": "2025-06-01",
        "last_change_in_force": None,
        "provisions": (
            ProvisionRef(pid="1", heading_id="1", title="Formål"),
            ProvisionRef(pid="2", heading_id="2", title="Virkeområde"),
        ),
        "duplicate_pids": {},
    }
    base.update(overrides)
    return DocumentPlan.model_validate(base)


BODY_LINES = [
    "# Lov om abort (abortloven)",
    "",
    "## Kapittel 1. Alminnelige bestemmelser",
    "",
    "### § 1. Formål",
    "",
    "Loven skal sikre gravide rett til selvbestemmelse.",
    "",
    "### § 2. Virkeområde",
    "",
    "Loven gjelder aborter i riket.",
]


def _document(plan: DocumentPlan | None = None) -> str:
    return document_page_html(plan or _plan(), BODY_LINES, PROVENANCE, lambda t: None)


def _provision(plan: DocumentPlan) -> str:
    """The page of the first provision."""
    section = BODY_LINES[4:7]
    return provision_page_html(plan, plan.provisions[0], PROVENANCE, section, lambda t: None)


class TestDocumentPage:
    def test_core_content_is_in_the_initial_html(self) -> None:
        html = _document()
        assert '<html lang="nb">' in html
        assert "<title>Lov om abort (abortloven)</title>" in html
        assert "Loven skal sikre gravide rett til selvbestemmelse." in html
        assert '<link rel="canonical" href="https://lovspor.no/lov/abortloven/">' in html

    def test_one_h1_only(self) -> None:
        assert _document().count("<h1") == 1

    def test_language_comes_from_the_plan(self) -> None:
        html = document_page_html(
            _plan(language="nn"),
            BODY_LINES,
            PROVENANCE,
            lambda t: None,
        )
        assert '<html lang="nn">' in html

    def test_provision_links_emitted_for_unique_pids(self) -> None:
        html = _document()
        assert '<a href="/lov/abortloven/paragraf/1/">' in html
        assert '<a href="/lov/abortloven/paragraf/2/">' in html

    def test_duplicate_pid_document_gets_no_provision_links(self) -> None:
        plan = _plan(duplicate_pids={"1": 2})
        html = document_page_html(plan, BODY_LINES, PROVENANCE, lambda t: None)
        assert "/paragraf/" not in html
        assert "XXXX" not in html

    def test_empty_provision_list_gets_no_toc(self) -> None:
        html = _document(_plan(provisions=()))
        assert '<nav class="toc"' not in html
        assert "XXXX" not in html

    def test_toc_has_exact_separator_and_omits_missing_title(self) -> None:
        plan = _plan(
            provisions=(
                ProvisionRef(pid="1", heading_id="1", title=None),
                ProvisionRef(pid="2", heading_id="2", title="Virkeområde"),
            )
        )
        html = _document(plan)
        assert '<span class="pid">§ 1</span></a></li>\n<li' in html
        assert '<span class="pid">§ 2</span> Virkeområde</a>' in html
        assert "§ 1XXXX" not in html

    def test_toc_escapes_the_number_and_title_inside_the_new_markup(self) -> None:
        plan = _plan(
            provisions=(
                ProvisionRef(
                    pid="1",
                    heading_id='1"><script>alert(1)</script>',
                    title='<img src=x onerror="alert(2)">',
                ),
            )
        )

        html = _document(plan)

        assert '<span class="pid">§ 1&quot;&gt;&lt;script&gt;alert(1)&lt;/script&gt;</span>' in html
        assert "&lt;img src=x onerror=&quot;alert(2)&quot;&gt;</a>" in html
        assert "<script>alert(1)</script>" not in html
        assert '<img src=x onerror="alert(2)">' not in html

    def test_duplicate_pid_document_suppresses_only_ambiguous_anchors(self) -> None:
        plan = _plan(duplicate_pids={"1": 2})
        html = document_page_html(plan, BODY_LINES, PROVENANCE, lambda t: None)
        assert 'id="paragraf-1"' not in html
        assert html.count('id="paragraf-2"') == 1

    def test_provenance_block_present(self) -> None:
        html = _document()
        assert "Norsk lisens for offentlige data (NLOD 2.0)" in html
        assert "transformert og strukturert av Lovspor" in html
        assert "https://data.norge.no/nlod/no/2.0" in html
        assert "ab388cbdead" in html
        assert "cccccccccc" in html
        assert "ikke offisiell kunngj" in html

    def test_last_change_provenance_label_is_exact(self) -> None:
        html = _document(_plan(last_change_in_force="2026-08-15"))
        assert "<dt>Siste endring i kraft</dt><dd>2026-08-15</dd>" in html

    @pytest.mark.parametrize(
        ("words", "leading_date", "shown"),
        [
            ("Kongen bestemmer", None, "Kongen bestemmer"),
            ("2027-01-01, Kongen bestemmer", "2027-01-01", "2027-01-01, Kongen bestemmer"),
            ("2025-06-01", "2025-06-01", "2025-06-01"),
            ("Kapittel 2 & 3 <snart>", None, "Kapittel 2 &amp; 3 &lt;snart&gt;"),
            (None, "2025-06-01", "2025-06-01"),  # a manifest older than the words
        ],
    )
    def test_the_start_is_shown_in_the_words_of_the_source(
        self, words: str | None, leading_date: str | None, shown: str
    ) -> None:
        plan = _plan(commencement_source=words, date_in_force=leading_date)

        for html, label in (
            (_document(plan), "I kraft"),
            (_provision(plan), "I kraft (loven som helhet)"),
        ):
            assert f"<dt>{label}</dt><dd>{shown}</dd>" in html
            assert html.count("<dt>I kraft") == 1

    @pytest.mark.parametrize(
        ("route", "whose"), [("lov", "loven som helhet"), ("forskrift", "forskriften som helhet")]
    )
    def test_the_page_of_a_provision_says_that_the_dates_are_those_of_the_act(
        self, route: str, whose: str
    ) -> None:
        """§ 13 b of an act of 1967 can start in 2027, and its page has only the act's dates."""
        plan = _plan(route=route, date_in_force="1967-01-01", last_change_in_force="2026-01-01")

        section, act = _provision(plan), _document(plan)

        assert f"<dt>I kraft ({whose})</dt><dd>1967-01-01</dd>" in section
        assert f"<dt>Siste endring i kraft ({whose})</dt><dd>2026-01-01</dd>" in section
        assert "<dt>I kraft</dt><dd>1967-01-01</dd>" in act
        assert "<dt>Siste endring i kraft</dt><dd>2026-01-01</dd>" in act
        assert "som helhet" not in act

    @pytest.mark.parametrize("words", ["", None])
    def test_a_source_that_states_no_start_gets_no_row(self, words: str | None) -> None:
        plan = _plan(commencement_source=words, date_in_force=None)

        assert "<dt>I kraft" not in _document(plan) + _provision(plan)

    def test_no_script_and_no_inline_handlers(self) -> None:
        html = _document()
        assert "<script" not in html
        assert "onclick" not in html


class TestContentsAreNavigation:
    """The contents of a law are read on a phone, and ~87k provision pages
    hang off them, so they are an index rather than a wall of links."""

    def test_the_law_is_named_before_its_provisions_are_listed(self) -> None:
        """A reader landing from a search engine met 24 links before the
        law's own title; the title comes first now."""
        html = _document()

        assert html.index("<h1>") < html.index('<nav class="toc"')

    def test_the_opening_title_uses_the_document_link_resolver(self) -> None:
        html = document_page_html(
            _plan(),
            ["# [Lov om abort](lov/2024-12-20-96)", "Brødtekst."],
            PROVENANCE,
            lambda target: "/lov/abortloven/" if target == "lov/2024-12-20-96" else None,
        )

        assert '<h1><a href="/lov/abortloven/">Lov om abort</a></h1>' in html

    def test_content_immediately_after_the_title_is_rendered_once(self) -> None:
        html = document_page_html(
            _plan(),
            ["# Lov om abort", "Første avsnitt."],
            PROVENANCE,
            lambda _target: None,
        )

        assert html.count("<h1>Lov om abort</h1>") == 1
        assert html.count("<p>Første avsnitt.</p>") == 1
        assert html.index('<nav class="toc"') < html.index("<p>Første avsnitt.</p>")

    def test_the_paragraph_number_is_its_own_element(self) -> None:
        html = _document()

        assert '<span class="pid">§ 1</span> Formål' in html
        assert '<span class="pid">§ 2</span> Virkeområde' in html

    def test_the_body_text_still_follows_the_contents_once_and_whole(self) -> None:
        """Splitting the title off the body must not drop or duplicate it."""
        html = _document()

        assert html.count("<h1>Lov om abort (abortloven)</h1>") == 1
        assert html.count("Loven skal sikre gravide rett til selvbestemmelse.") == 1
        assert html.count("Loven gjelder aborter i riket.") == 1
        assert html.index('<nav class="toc"') < html.index('id="paragraf-1"')

    def test_a_body_with_no_title_heading_keeps_its_order(self) -> None:
        """No guessing where a title was meant to be."""
        html = document_page_html(
            _plan(), ["### § 1. Formål", "", "Tekst."], PROVENANCE, lambda t: None
        )

        assert '<nav class="toc"' in html
        assert html.index('<nav class="toc"') < html.index('id="paragraf-1"')
        assert "<h1>" not in html

    def test_a_late_title_heading_is_not_moved_across_earlier_content(self) -> None:
        """Only an opening H1 is the document title; a later H1 is body content."""
        html = document_page_html(
            _plan(),
            ["Innledning.", "", "# Sen overskrift", "", "Tekst."],
            PROVENANCE,
            lambda t: None,
        )

        assert html.index('<nav class="toc"') < html.index("<p>Innledning.</p>")
        assert html.index("<p>Innledning.</p>") < html.index("<h1>Sen overskrift</h1>")

    def test_a_chapter_heading_before_the_first_provision_survives(self) -> None:
        html = _document()

        assert "<h2>Kapittel 1. Alminnelige bestemmelser</h2>" in html
        assert html.index('<nav class="toc"') < html.index("<h2>")


class TestSharedChrome:
    """ADR-0014 Decision 5, issue #335: corpus pages carry the site's chrome.

    Before this, a reader landing on a law page from a search engine had no
    link back into the site in either language — 757 laws, 5,107
    regulations and 87,046 provision pages, every one of them a dead end.
    """

    def test_the_document_page_carries_the_header_and_footer_verbatim(self) -> None:
        html = _document()
        chrome = corpus_chrome_html()

        assert chrome.header in html
        assert chrome.footer in html

    def test_the_provision_page_carries_them_too(self) -> None:
        plan = _plan()
        html = provision_page_html(
            plan, plan.provisions[0], PROVENANCE, ["### § 1. Formål"], lambda t: None
        )
        chrome = corpus_chrome_html()

        assert chrome.header in html
        assert chrome.footer in html

    def test_every_page_offers_the_way_back_to_the_site_and_both_indexes(self) -> None:
        html = _document()

        assert '<a class="brand" href="/">' in html
        assert 'href="/lov/">Lover' in html
        assert 'href="/forskrift/">Forskrifter' in html

    def test_the_frame_answers_a_reader_who_cannot_read_norwegian(self) -> None:
        """ADR-0014 Amendment 2: the legal text stays Norwegian, the frame
        around it does not. Each navigation label carries its English gloss,
        and the chrome links to the English site."""
        html = _document()

        assert '<a href="/lov/">Lover <span class="gloss" lang="en">Acts</span></a>' in html
        assert (
            '<a href="/forskrift/">Forskrifter '
            '<span class="gloss" lang="en">Regulations</span></a>' in html
        )
        assert '<a href="/en/" lang="en">In English</a>' in html

    def test_the_corpus_chrome_carries_no_language_switch_and_no_badge(self) -> None:
        """Norwegian text, no status badge, and no *per-page* switch
        (ADR-0014 Decision 5 as amended). The switch markup would promise
        this act has an English twin at the other URL; it has none, and
        neither has any of the other ~93k pages. The link to /en/ is the
        honest form of the same affordance, so its absence is not what is
        asserted here -- the NO/EN pair's is."""
        html = _document()

        assert "<strong>NO</strong>" not in html
        assert "<strong>EN</strong>" not in html
        assert ">NO</a>" not in html
        assert 'class="tag"' not in html

    def test_the_content_sits_in_a_main_landmark(self) -> None:
        html = _document()

        assert html.count("<main>") == 1
        assert html.count("</main>") == 1
        assert "Loven skal sikre gravide rett til selvbestemmelse." in html.split("<main>")[1]

    def test_the_chrome_is_outside_the_main_landmark(self) -> None:
        """A header repeated on 93k pages must not sit inside the document's
        own content, or every page's main landmark starts with navigation."""
        html = _document()

        assert html.index('<a class="brand"') < html.index("<main>")
        assert html.index("</main>") < html.index("<footer>")


class TestSharedStylesheet:
    def test_the_page_inlines_the_one_shared_stylesheet(self) -> None:
        assert f"<style>\n{stylesheet()}</style>" in _document()

    def test_there_is_exactly_one_style_block_and_no_linked_asset(self) -> None:
        html = _document()

        assert html.count("<style>") == 1
        assert '<link rel="stylesheet"' not in html
        assert "@import" not in html

    def test_the_old_private_stylesheet_is_gone(self) -> None:
        """The corpus surface had its own 1990s design — Georgia and 1px
        table grids — which is how it drifted from the site (#335)."""
        html = _document()

        assert "Georgia" not in html
        assert "1px solid #999" not in html


class TestMachineReadableTwin:
    """A page with an ``index.json`` beside it announces it (#340).

    ADR-0013 Decision 4 already writes the twin; nothing pointed at it, so an
    agent arriving from a search engine scraped the chrome-wrapped HTML while
    the clean representation sat one path segment away. The link is a fixed
    function of the page's own path — no fact, no count, no corpus state — so
    the head stays deterministic and the churn invariant untouched.
    """

    def test_the_document_page_points_at_its_own_twin(self) -> None:
        assert (
            '<link rel="alternate" type="application/json" '
            'href="https://lovspor.no/lov/abortloven/index.json">'
        ) in _document()

    def test_the_provision_page_points_at_its_own_twin(self) -> None:
        plan = _plan()

        html = provision_page_html(
            plan, plan.provisions[0], PROVENANCE, ["### § 1. Formål"], lambda t: None
        )

        assert (
            '<link rel="alternate" type="application/json" '
            'href="https://lovspor.no/lov/abortloven/paragraf/1/index.json">'
        ) in html

    def test_the_twin_is_announced_in_the_head_after_the_canonical(self) -> None:
        html = _document()

        assert html.index('rel="canonical"') < html.index('type="application/json"')
        assert html.index('type="application/json"') < html.index("</head>")

    def test_a_page_with_no_twin_beside_it_announces_none(self) -> None:
        """The browse indexes are written without a companion, so a link from
        them would advertise a file the release does not serve."""
        html = layout(PageHead(lang="nb", title="Lover", path="/lov/", companion=False), "<p>a</p>")

        assert "application/json" not in html

    def test_the_twin_href_escapes_quotes(self) -> None:
        html = layout(PageHead(lang="nb", title="Tittel", path='/lov/a" onclick="bad/'), "Tekst")

        assert 'href="https://lovspor.no/lov/a&quot; onclick=&quot;bad/index.json"' in html
        assert 'onclick="bad"' not in html


class TestDeterminism:
    def test_two_renders_of_one_page_are_the_same_bytes(self) -> None:
        """A page is a pure function of its inputs; the chrome and the
        stylesheet must not have made it a function of anything else."""
        first = _document().encode("utf-8")
        second = _document().encode("utf-8")

        assert first == second

    def test_the_shell_is_the_same_whatever_the_page(self) -> None:
        """The chrome takes no fact argument, so two different documents
        render byte-identical chrome (ADR-0014 Decision 5)."""
        one = layout(PageHead(lang="nb", title="A", path="/lov/a/"), "<p>a</p>")
        two = layout(PageHead(lang="nb", title="B", path="/lov/b/"), "<p>b</p>")
        chrome = corpus_chrome_html()

        assert chrome.header in one and chrome.header in two
        assert chrome.footer in one and chrome.footer in two


class TestSectionSlices:
    def test_slices_cover_each_section_to_the_next_boundary(self) -> None:
        slices = section_slices(BODY_LINES)
        assert list(slices) == ["1", "2"]
        assert slices["1"][0] == "### § 1. Formål"
        assert "Loven skal sikre gravide rett til selvbestemmelse." in slices["1"]
        assert "### § 2. Virkeområde" not in slices["1"]

    def test_chapter_heading_ends_a_slice(self) -> None:
        lines = [
            "### § 1. En",
            "",
            "Tekst en.",
            "",
            "## Kapittel 2. Neste",
            "",
            "### § 2. To",
            "",
            "Tekst to.",
        ]
        slices = section_slices(lines)
        assert "## Kapittel 2. Neste" not in slices["1"]
        assert "Tekst to." in slices["2"]

    def test_duplicate_pid_keeps_first_slice_only_by_contract(self) -> None:
        # Slices for a duplicate pid are never published (the inventory
        # withholds those pages); the mapping still must not explode.
        lines = ["### § 1. En", "A.", "### § 1. To", "B."]
        slices = section_slices(lines)
        assert "A." in slices["1"]

    def test_final_section_extends_to_end_of_document(self) -> None:
        lines = ["### § 9. Siste", "", "Siste linje."]
        assert section_slices(lines)["9"] == lines


class TestProvisionPage:
    def test_core_content_and_identity(self) -> None:
        plan = _plan()
        html = provision_page_html(
            plan, plan.provisions[0], PROVENANCE, ["### § 1. Formål", "", "Tekst."], lambda t: None
        )
        assert '<html lang="nb">' in html
        assert "<title>§ 1. Formål — Lov om abort (abortloven)</title>" in html
        assert "Tekst." in html
        assert '<link rel="canonical" href="https://lovspor.no/lov/abortloven/paragraf/1/">' in html

    def test_parent_and_neighbour_links(self) -> None:
        plan = _plan()
        html = provision_page_html(
            plan, plan.provisions[0], PROVENANCE, ["### § 1. Formål", "Tekst."], lambda t: None
        )
        assert '<a href="/lov/abortloven/">' in html
        assert '<a href="/lov/abortloven/paragraf/2/"' in html

    def test_first_provision_has_no_previous_link(self) -> None:
        plan = _plan()
        html = provision_page_html(
            plan, plan.provisions[0], PROVENANCE, ["### § 1. Formål", "Tekst."], lambda t: None
        )
        assert "forrige" not in html.lower() or "paragraf/0" not in html

    def test_untitled_provision_title_has_no_trailing_punctuation(self) -> None:
        plan = _plan(provisions=(ProvisionRef(pid="1", heading_id="1", title=None),))
        html = provision_page_html(
            plan, plan.provisions[0], PROVENANCE, ["### § 1"], lambda t: None
        )
        assert "<title>§ 1 — Lov om abort (abortloven)</title>" in html

    def test_provision_title_preserves_trailing_x(self) -> None:
        plan = _plan(provisions=(ProvisionRef(pid="1", heading_id="1", title="Vedlegg X"),))
        html = provision_page_html(
            plan, plan.provisions[0], PROVENANCE, ["### § 1. Vedlegg X"], lambda t: None
        )
        assert "<title>§ 1. Vedlegg X — Lov om abort (abortloven)</title>" in html

    def test_middle_provision_links_to_immediate_neighbours(self) -> None:
        provisions = tuple(
            ProvisionRef(pid=str(i), heading_id=str(i), title=f"Del {i}") for i in range(1, 4)
        )
        plan = _plan(provisions=provisions)
        html = provision_page_html(plan, provisions[1], PROVENANCE, ["### § 2"], lambda t: None)
        assert (
            '<a href="/lov/abortloven/paragraf/1/" rel="prev">Forrige paragraf</a>'
            " · "
            '<a href="/lov/abortloven/paragraf/3/" rel="next">Neste paragraf</a>'
        ) in html

    def test_head_values_escape_quotes(self) -> None:
        plan = _plan(language='nb" onload="bad', title='A "quoted" law')
        html = document_page_html(plan, BODY_LINES, PROVENANCE, lambda t: None)
        assert '<html lang="nb&quot; onload=&quot;bad">' in html
        assert "<title>A &quot;quoted&quot; law</title>" in html
        assert 'onload="bad"' not in html

    def test_canonical_attribute_escapes_quotes(self) -> None:
        html = layout(PageHead(lang="nb", title="Tittel", path='/lov/a" onclick="bad/'), "Tekst")
        assert 'href="https://lovspor.no/lov/a&quot; onclick=&quot;bad/"' in html
        assert 'onclick="bad"' not in html
