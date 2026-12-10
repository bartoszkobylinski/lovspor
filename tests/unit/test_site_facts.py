"""The fact mechanism: sources, kinds, ledger and template boundary (ADR-0014 Decision 4)."""

import inspect
import re

import jinja2
import pytest
from markupsafe import Markup
from pydantic import ValidationError

from lovspor.site import facts as facts_module
from lovspor.site.errors import SiteBuildError
from lovspor.site.facts import (
    FactLedger,
    FactRegistry,
    FactSource,
    KindMismatchError,
    LedgerEntry,
    Unobserved,
    fact_reader,
    fact_renderer,
    fact_text_renderer,
)
from lovspor.site.templates import badge, page_globals, site_environment

CAPABILITIES = "deployment-capabilities.json"
MANIFEST = "corpus/site-manifest.json"


def _sources() -> tuple[FactSource, ...]:
    return (
        FactSource(
            id="corpus.documents", kind="corpus", artifact=MANIFEST, field="documents", value=5900
        ),
        FactSource(
            id="code.tool_surface.tool_count",
            kind="code",
            artifact="tool-surface@" + "a" * 40,
            field="tool_count",
            value=17,
        ),
        FactSource(
            id="hosted.transport.authenticated.served_tool_count",
            kind="hosted",
            artifact=CAPABILITIES,
            field="observation.transport.authenticated.served_tool_count",
            value=17,
        ),
        FactSource(
            id="hosted.process.tool_count",
            kind="hosted",
            artifact=CAPABILITIES,
            field="observation.process.tool_count",
            unobserved=Unobserved(reason="timeout", observed_at="2026-01-01T00:00:00Z"),
        ),
        FactSource(
            id="code.licence",
            kind="code",
            artifact="LICENSE",
            field="identifier",
            value='AGPL-3.0 <script>alert("x")</script>',
        ),
        FactSource(
            id="hosted.oauth",
            kind="hosted",
            artifact=CAPABILITIES,
            field="observation.process.oauth_configured",
            value=True,
        ),
    )


@pytest.fixture
def registry() -> FactRegistry:
    return FactRegistry(sources=_sources())


class TestFactSource:
    def test_hosted_reads_the_capability_document_only(self) -> None:
        with pytest.raises(ValidationError, match="hosted"):
            FactSource(id="x", kind="hosted", artifact=MANIFEST, field="documents", value=1)

    def test_corpus_reads_the_release_manifest_only(self) -> None:
        with pytest.raises(ValidationError, match="corpus"):
            FactSource(id="x", kind="corpus", artifact=CAPABILITIES, field="documents", value=1)

    @pytest.mark.parametrize(
        "artifact", [CAPABILITIES, MANIFEST, "/etc/passwd", "../x", "tool-surface@main"]
    )
    def test_code_reads_a_checkout_path_or_the_descriptor(self, artifact: str) -> None:
        with pytest.raises(ValidationError):
            FactSource(id="x", kind="code", artifact=artifact, field="f", value=1)

    def test_code_accepts_a_repository_relative_path_and_the_descriptor(self) -> None:
        FactSource(id="x", kind="code", artifact="docs/mcp.md", field="f", value="v")
        FactSource(
            id="y", kind="code", artifact="tool-surface@" + "b" * 40, field="names", value="a"
        )

    def test_a_source_has_a_value_or_an_unobserved_record_never_both_or_neither(self) -> None:
        with pytest.raises(ValidationError):
            FactSource(id="x", kind="hosted", artifact=CAPABILITIES, field="f")
        with pytest.raises(ValidationError):
            FactSource(
                id="x",
                kind="hosted",
                artifact=CAPABILITIES,
                field="f",
                value=1,
                unobserved=Unobserved(reason="timeout", observed_at="2026-01-01T00:00:00Z"),
            )

    def test_only_a_hosted_fact_can_be_unobserved(self) -> None:
        """Code and corpus facts come from the checkout and the manifest,
        always; only an observation can fail to observe."""
        with pytest.raises(ValidationError, match="hosted"):
            FactSource(
                id="x",
                kind="corpus",
                artifact=MANIFEST,
                field="documents",
                unobserved=Unobserved(reason="timeout", observed_at="2026-01-01T00:00:00Z"),
            )

    def test_values_keep_their_type(self) -> None:
        assert FactSource(id="a", kind="code", artifact="x", field="f", value=True).value is True
        assert FactSource(id="a", kind="code", artifact="x", field="f", value=5).value == 5
        assert FactSource(id="a", kind="code", artifact="x", field="f", value="5").value == "5"


class TestFactRegistry:
    def test_rejects_duplicate_ids(self) -> None:
        source = FactSource(id="x", kind="code", artifact="a", field="f", value=1)

        with pytest.raises(ValidationError, match="x"):
            FactRegistry(sources=(source, source))

    def test_unknown_fact_is_a_build_error(self, registry: FactRegistry) -> None:
        with pytest.raises(SiteBuildError, match="nope"):
            registry.get("nope")

    def test_get_returns_the_source(self, registry: FactRegistry) -> None:
        assert registry.get("corpus.documents").value == 5900


class TestFactRenderer:
    def test_renders_the_escaped_value_in_a_marked_span(self, registry: FactRegistry) -> None:
        fact = fact_renderer("/", "en", registry, FactLedger())

        html = fact("code.licence", kind="code")

        assert isinstance(html, Markup)
        assert html == (
            '<span data-fact="code.licence" data-kind="code">'
            "AGPL-3.0 &lt;script&gt;alert(&#34;x&#34;)&lt;/script&gt;</span>"
        )

    def test_formats_numbers_per_language(self, registry: FactRegistry) -> None:
        nb = fact_renderer("/", "nb", registry, FactLedger())
        en = fact_renderer("/en/", "en", registry, FactLedger())
        pl = fact_renderer("/pl/", "pl", registry, FactLedger())

        assert ">5\u00a0900<" in nb("corpus.documents", kind="corpus")
        assert ">5,900<" in en("corpus.documents", kind="corpus")
        assert ">5\u00a0900<" in pl("corpus.documents", kind="corpus")

    def test_renders_booleans_verbatim(self, registry: FactRegistry) -> None:
        fact = fact_renderer("/status/", "nb", registry, FactLedger())

        assert ">true<" in fact("hosted.oauth", kind="hosted")

    def test_renders_false_booleans_lowercase(self) -> None:
        assert facts_module._format_value(False, "en") == "false"

    def test_kind_mismatch_fails_the_build(self, registry: FactRegistry) -> None:
        """A hosted value under a code label, or a code value under a hosted
        label, is a defect in repository content (ADR:747-752)."""
        fact = fact_renderer("/", "nb", registry, FactLedger())

        with pytest.raises(KindMismatchError, match="hosted"):
            fact("hosted.transport.authenticated.served_tool_count", kind="code")
        with pytest.raises(KindMismatchError, match="code"):
            fact("code.tool_surface.tool_count", kind="hosted")
        with pytest.raises(KindMismatchError):
            fact("corpus.documents", kind="code")
        assert issubclass(KindMismatchError, SiteBuildError)

    def test_kind_mismatch_names_the_rendering_page(self, registry: FactRegistry) -> None:
        fact = fact_renderer("/en/status/", "en", registry, FactLedger())

        with pytest.raises(KindMismatchError) as raised:
            fact("corpus.documents", kind="code")

        assert str(raised.value).startswith("/en/status/: fact 'corpus.documents'")

    def test_kind_is_a_required_keyword(self, registry: FactRegistry) -> None:
        fact = fact_renderer("/", "nb", registry, FactLedger())

        with pytest.raises(TypeError):
            fact("corpus.documents")  # type: ignore[call-arg]
        with pytest.raises(TypeError):
            fact("corpus.documents", "corpus")  # type: ignore[misc]

    def test_a_mismatch_leaves_no_ledger_entry(self, registry: FactRegistry) -> None:
        ledger = FactLedger()
        fact = fact_renderer("/", "nb", registry, ledger)

        with pytest.raises(KindMismatchError):
            fact("corpus.documents", kind="hosted")

        assert ledger.entries == ()

    @pytest.mark.parametrize(
        ("lang", "wording"),
        [
            (
                "nb",
                "ikke attestert ved denne utgivelsen — uobservert (timeout), "
                "observert 2026-01-01T00:00:00Z",
            ),
            (
                "en",
                "not attested at this release — unobserved (timeout), "
                "observed 2026-01-01T00:00:00Z",
            ),
            (
                "pl",
                "niepotwierdzone w tym wydaniu — brak obserwacji (timeout), "
                "obserwacja 2026-01-01T00:00:00Z",
            ),
        ],
    )
    def test_a_hosted_fact_over_an_unobserved_record_degrades_in_the_page_language(
        self, registry: FactRegistry, lang: str, wording: str
    ) -> None:
        """Never the previous value, never blank, never zero (ADR:940-948)."""
        fact = fact_renderer("/status/", lang, registry, FactLedger())  # type: ignore[arg-type]

        html = fact("hosted.process.tool_count", kind="hosted")

        assert (
            html
            == f'<span data-fact="hosted.process.tool_count" data-kind="hosted">{wording}</span>'
        )
        assert not re.search(r"\d", re.sub(r"observ(?:ert|ed) .*|obserwacja .*", "", str(html)))

    def test_writes_one_ledger_entry_per_rendered_value(self, registry: FactRegistry) -> None:
        ledger = FactLedger()
        fact = fact_renderer("/en/status/", "en", registry, ledger)

        fact("hosted.transport.authenticated.served_tool_count", kind="hosted")
        fact("hosted.process.tool_count", kind="hosted")
        fact("hosted.transport.authenticated.served_tool_count", kind="hosted")

        assert ledger.entries == (
            LedgerEntry(
                page="/en/status/",
                artifact=CAPABILITIES,
                field="observation.transport.authenticated.served_tool_count",
                kind="hosted",
                value=17,
                unobserved=None,
            ),
            LedgerEntry(
                page="/en/status/",
                artifact=CAPABILITIES,
                field="observation.process.tool_count",
                kind="hosted",
                value=None,
                unobserved=Unobserved(reason="timeout", observed_at="2026-01-01T00:00:00Z"),
            ),
        )

    def test_the_ledger_keeps_pages_apart(self, registry: FactRegistry) -> None:
        ledger = FactLedger()
        fact_renderer("/", "nb", registry, ledger)("corpus.documents", kind="corpus")
        fact_renderer("/en/", "en", registry, ledger)("corpus.documents", kind="corpus")

        assert [entry.page for entry in ledger.entries] == ["/", "/en/"]
        assert all(entry.value == 5900 for entry in ledger.entries)


class TestFactTextRenderer:
    """The plain-text twin of the renderer, for an artifact that is not HTML.

    ``llms.txt`` states counts but has no markup to wrap a ledgered value in
    and no escaping boundary to cross. What must not differ is the rest: the
    same registry, the same kind check, the same ledger entry (#340).
    """

    def test_renders_the_bare_value_with_no_markup(self, registry: FactRegistry) -> None:
        fact = fact_text_renderer("/llms.txt", "en", registry, FactLedger())

        assert fact("corpus.documents", kind="corpus") == "5,900"

    def test_does_not_escape_because_there_is_no_markup_to_escape_into(
        self, registry: FactRegistry
    ) -> None:
        """The HTML renderer escapes at the template boundary; a text file has
        no such boundary, so the value arrives exactly as the artifact holds
        it. Pinned so nobody later feeds this into markup by mistake."""
        fact = fact_text_renderer("/llms.txt", "en", registry, FactLedger())

        assert fact("code.licence", kind="code") == 'AGPL-3.0 <script>alert("x")</script>'

    def test_formats_numbers_in_the_page_language(self, registry: FactRegistry) -> None:
        ledger = FactLedger()
        norwegian = fact_text_renderer("/llms.txt", "nb", registry, ledger)

        assert norwegian("corpus.documents", kind="corpus") == "5\u00a0900"

    def test_records_one_ledger_entry_per_rendered_value(self, registry: FactRegistry) -> None:
        ledger = FactLedger()
        fact = fact_text_renderer("/llms.txt", "en", registry, ledger)

        fact("corpus.documents", kind="corpus")
        fact("corpus.documents", kind="corpus")

        assert [entry.field for entry in ledger.entries] == ["documents"]
        assert ledger.entries[0].page == "/llms.txt"

    def test_a_kind_mismatch_fails_and_leaves_no_ledger_entry(self, registry: FactRegistry) -> None:
        ledger = FactLedger()
        fact = fact_text_renderer("/llms.txt", "en", registry, ledger)

        with pytest.raises(KindMismatchError, match="corpus.documents"):
            fact("corpus.documents", kind="code")

        assert ledger.entries == ()

    def test_a_kind_mismatch_names_the_text_artifact(self, registry: FactRegistry) -> None:
        fact = fact_text_renderer("/llms.txt", "en", registry, FactLedger())

        with pytest.raises(KindMismatchError) as raised:
            fact("corpus.documents", kind="code")

        assert str(raised.value).startswith("/llms.txt: fact 'corpus.documents'")

    def test_an_unobserved_hosted_value_degrades_rather_than_reading_as_a_number(
        self, registry: FactRegistry
    ) -> None:
        fact = fact_text_renderer("/llms.txt", "en", registry, FactLedger())

        assert fact("hosted.process.tool_count", kind="hosted") == (
            "not attested at this release — unobserved (timeout), observed 2026-01-01T00:00:00Z"
        )

    def test_the_two_renderers_ledger_identically(self, registry: FactRegistry) -> None:
        markup_ledger, text_ledger = FactLedger(), FactLedger()

        fact_renderer("/x/", "en", registry, markup_ledger)("corpus.documents", kind="corpus")
        fact_text_renderer("/x/", "en", registry, text_ledger)("corpus.documents", kind="corpus")

        assert markup_ledger.entries == text_ledger.entries


class TestFactReader:
    """``reading`` lets a template branch on a status without leaving the ledger."""

    def test_returns_the_value_and_ledgers_it(self, registry: FactRegistry) -> None:
        ledger = FactLedger()
        reading = fact_reader("/", registry, ledger)

        assert reading("hosted.oauth", kind="hosted") is True
        assert [(entry.page, entry.field) for entry in ledger.entries] == [
            ("/", "observation.process.oauth_configured")
        ]

    def test_an_unobserved_value_reads_as_none(self, registry: FactRegistry) -> None:
        ledger = FactLedger()

        assert (
            fact_reader("/", registry, ledger)("hosted.process.tool_count", kind="hosted") is None
        )
        assert ledger.entries[0].unobserved is not None

    def test_a_kind_mismatch_fails(self, registry: FactRegistry) -> None:
        with pytest.raises(KindMismatchError):
            fact_reader("/", registry, FactLedger())("hosted.oauth", kind="code")


class TestPercentValues:
    @pytest.mark.parametrize(("lang", "text"), [("nb", "19,5"), ("en", "19.5"), ("pl", "19,5")])
    def test_a_float_renders_one_decimal_in_the_page_language(self, lang: str, text: str) -> None:
        source = FactSource(
            id="llhb.rate", kind="code", artifact="benchmarks/llhb/r.json", field="rate", value=19.5
        )
        fact = fact_renderer("/", lang, FactRegistry(sources=(source,)), FactLedger())  # type: ignore[arg-type]

        assert fact("llhb.rate", kind="code") == (
            f'<span data-fact="llhb.rate" data-kind="code">{text}</span>'
        )

    def test_a_whole_float_keeps_its_decimal(self) -> None:
        source = FactSource(
            id="llhb.rate", kind="code", artifact="benchmarks/llhb/r.json", field="rate", value=12.0
        )
        fact = fact_renderer("/", "en", FactRegistry(sources=(source,)), FactLedger())

        assert "12.0</span>" in fact("llhb.rate", kind="code")


class TestBadge:
    @pytest.mark.parametrize(
        ("status", "lang", "label"),
        [
            ("current", "nb", "Gjeldende"),
            ("current", "en", "Current"),
            ("planned", "nb", "Planlagt"),
            ("planned", "en", "Planned"),
            ("research", "nb", "Forskning"),
            ("research", "en", "Research"),
            ("early_access", "nb", "Tidlig tilgang"),
            ("early_access", "en", "Early access"),
            ("current", "pl", "Aktualne"),
            ("planned", "pl", "Planowane"),
            ("research", "pl", "Badania"),
            ("early_access", "pl", "Wczesny dostęp"),
        ],
    )
    def test_renders_the_one_vocabulary(self, status: str, lang: str, label: str) -> None:
        html = badge(status, lang)  # type: ignore[arg-type]

        assert isinstance(html, Markup)
        assert html == f'<span class="tag" data-status="{status}">{label}</span>'

    def test_refuses_a_status_outside_the_vocabulary(self) -> None:
        with pytest.raises(SiteBuildError, match="coming_soon"):
            badge("coming_soon", "nb")  # type: ignore[arg-type]


class TestSiteEnvironment:
    def test_is_configured_for_deterministic_escaped_output(self) -> None:
        environment = site_environment()

        assert environment.autoescape is True
        assert environment.undefined is jinja2.StrictUndefined
        assert environment.keep_trailing_newline is True
        assert environment.trim_blocks is True
        assert environment.lstrip_blocks is True
        assert environment.auto_reload is False
        assert isinstance(environment.loader, jinja2.FileSystemLoader)
        assert "now" not in environment.globals
        assert "badge" not in environment.globals
        assert "fact" not in environment.globals
        assert "reading" not in environment.globals

    def test_page_globals_bind_fact_and_badge_to_the_page(self, registry: FactRegistry) -> None:
        ledger = FactLedger()
        template = site_environment().from_string(
            '{{ fact("corpus.documents", kind="corpus") }} {{ badge("planned") }} {{ lang }}\n'
        )

        html = template.render(page_globals("/status/", "nb", registry, ledger))

        assert html == (
            '<span data-fact="corpus.documents" data-kind="corpus">5\u00a0900</span> '
            '<span class="tag" data-status="planned">Planlagt</span> nb\n'
        )
        assert [entry.page for entry in ledger.entries] == ["/status/"]

    def test_a_missing_value_fails_instead_of_rendering_blank(self, registry: FactRegistry) -> None:
        template = site_environment().from_string("{{ missing }}")

        with pytest.raises(jinja2.UndefinedError):
            template.render(page_globals("/", "nb", registry, FactLedger()))

    def test_a_kind_mismatch_in_a_template_surfaces_as_the_build_error(
        self, registry: FactRegistry
    ) -> None:
        template = site_environment().from_string('{{ fact("corpus.documents", kind="hosted") }}')

        with pytest.raises(KindMismatchError):
            template.render(page_globals("/", "nb", registry, FactLedger()))

    def test_context_values_are_escaped(self, registry: FactRegistry) -> None:
        template = site_environment().from_string("{{ title }}")

        assert template.render(title="<b>") == "&lt;b&gt;"

    def test_the_fact_signature_is_id_and_keyword_kind(self, registry: FactRegistry) -> None:
        fact = fact_renderer("/", "nb", registry, FactLedger())
        parameters = inspect.signature(fact).parameters

        assert list(parameters) == ["fact_id", "kind"]
        assert parameters["kind"].kind is inspect.Parameter.KEYWORD_ONLY
        assert parameters["kind"].default is inspect.Parameter.empty


def test_reader_kind_mismatch_names_page_and_leaves_ledger_empty(registry: FactRegistry) -> None:
    ledger = FactLedger()
    reading = fact_reader("/en/status/", registry, ledger)

    with pytest.raises(KindMismatchError) as raised:
        reading("hosted.oauth", kind="code")

    assert str(raised.value) == "/en/status/: fact 'hosted.oauth' is hosted, rendered as code"
    assert ledger.entries == ()


class TestUnknown:
    """A corpus or code value the release does not hold renders as unknown (#1237)."""

    def _unknown(self) -> FactSource:
        return FactSource(
            id="corpus.coverage.history.first_recorded_at",
            kind="corpus",
            artifact=MANIFEST,
            field="coverage.history.first_recorded_at",
            unknown="shallow",
        )

    def test_renders_its_reason_in_every_language_never_a_value(self) -> None:
        registry = FactRegistry(sources=(self._unknown(),))
        rendered = {
            lang: fact_renderer("/status/", lang, registry, FactLedger())(
                "corpus.coverage.history.first_recorded_at", kind="corpus"
            )
            for lang in ("nb", "en", "pl")
        }

        assert "unknown at this release (shallow)" in rendered["en"]
        assert "ukjent ved denne utgivelsen (shallow)" in rendered["nb"]
        assert "nieznane w tym wydaniu (shallow)" in rendered["pl"]

    def test_is_ledgered_with_its_reason_and_no_value(self) -> None:
        registry = FactRegistry(sources=(self._unknown(),))
        ledger = FactLedger()
        reading = fact_reader("/status/", registry, ledger)

        assert reading("corpus.coverage.history.first_recorded_at", kind="corpus") is None
        assert ledger.entries[0].unknown == "shallow"
        assert ledger.entries[0].value is None

    def test_a_hosted_fact_is_never_unknown(self) -> None:
        with pytest.raises(ValidationError, match="never unknown"):
            FactSource(id="x", kind="hosted", artifact=CAPABILITIES, field="f", unknown="absent")

    def test_unknown_and_a_value_are_exclusive(self) -> None:
        with pytest.raises(ValidationError, match="exactly one"):
            FactSource(
                id="x", kind="corpus", artifact=MANIFEST, field="f", value=0, unknown="absent"
            )

    def test_a_reason_is_a_token_not_free_text(self) -> None:
        with pytest.raises(ValidationError):
            FactSource(id="x", kind="code", artifact="a.txt", field="f", unknown="since 2026")
