"""Corpus coverage & freshness on /status/ and in corpus-coverage.json (#1237).

Units first — how each manifest or checkout shape becomes a fact, a measured
zero, or an unknown with its reason — then one real build: the three status
twins and the JSON render the same registry readings, bound to one release.
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from lovspor.publish.emit import emit_site
from lovspor.site.build import SiteInputs, build_site
from lovspor.site.coverage import (
    COVERAGE_FIELDS,
    COVERAGE_JSON_NAME,
    FETCH_TIMER,
    NOT_TRACKED,
    SYNC_WORKFLOW,
    ManifestCoverage,
    corpus_coverage_facts,
    coverage_document,
    schedule_facts,
)
from lovspor.site.facts import FactLedger, FactRegistry, FactSource
from lovspor.tool_surface import describe_tool_surface
from tests.unit.site_fixtures import (
    add_publication,
    available_observation,
    checkout_for,
    document_for,
    throwaway_checkout,
    throwaway_corpus,
    with_surface,
)

_REPO = Path(__file__).resolve().parents[2]
_STATUS_PAGES = ("/status/", "/en/status/", "/pl/status/")
_ANCHORS = (
    "coverage",
    "coverage-scope",
    "coverage-freshness",
    "coverage-history",
    "coverage-removed",
    "coverage-local",
    "coverage-forarbeider",
    "coverage-links",
)


def _coverage(**changes: Any) -> ManifestCoverage:
    block: dict[str, Any] = {
        "schema_version": "1",
        "central": {
            "manifest_generated_at": "2026-11-27T13:32:35.557094+00:00",
            "lover": {"current": 753, "removed": 11},
            "forskrifter": {"current": 5160, "removed": 114},
        },
        "lokale_forskrifter": {
            "manifest_generated_at": "2026-10-20T17:00:04.618698+00:00",
            "current": 29,
            "removed": 0,
            "authorities_with_current": {"fylkeskommune": 0, "kommune": 6},
        },
        "history": {
            "first_manifest_commit": "5" * 40,
            "first_recorded_at": "2026-04-26T19:05:14+00:00",
            "reason": None,
        },
    }
    return ManifestCoverage.model_validate(block | changes)


def _by_id(sources: tuple[FactSource, ...]) -> dict[str, FactSource]:
    return {source.id: source for source in sources}


class TestCorpusFacts:
    def test_every_published_corpus_field_has_a_source(self) -> None:
        ids = set(_by_id(corpus_coverage_facts(_coverage())))
        wanted = {field.id for field in COVERAGE_FIELDS if field.id.startswith("corpus.")}

        assert ids == wanted

    def test_measured_values_are_the_manifest_s(self) -> None:
        facts = _by_id(corpus_coverage_facts(_coverage()))

        assert facts["corpus.coverage.lover.current"].value == 753
        assert facts["corpus.coverage.forskrifter.removed"].value == 114
        assert facts["corpus.coverage.local.current"].value == 29
        assert facts["corpus.coverage.local.kommune"].value == 6
        assert facts["corpus.coverage.history.first_recorded_at"].value == (
            "2026-04-26T19:05:14+00:00"
        )

    def test_a_type_with_no_authority_is_a_measured_zero(self) -> None:
        """The emitter counted county authorities and found none: zero is measured."""
        fact = _by_id(corpus_coverage_facts(_coverage()))["corpus.coverage.local.fylkeskommune"]

        assert fact.value == 0
        assert fact.unknown is None

    def test_an_authority_type_the_block_does_not_count_is_unknown(self) -> None:
        local = _coverage().lokale_forskrifter
        assert local is not None
        bare = local.model_copy(update={"authorities_with_current": {"kommune": 6}})
        facts = _by_id(corpus_coverage_facts(_coverage(lokale_forskrifter=bare.model_dump())))

        assert facts["corpus.coverage.local.fylkeskommune"].unknown == "not_recorded"

    def test_a_manifest_from_before_the_block_makes_every_fact_unknown(self) -> None:
        """An older release's manifest: no count, no date is invented, none reads as zero."""
        facts = corpus_coverage_facts(None)

        assert {source.unknown for source in facts} == {"not_in_manifest"}
        assert all(source.value is None for source in facts)

    def test_a_commit_without_the_local_dataset_is_not_a_zero(self) -> None:
        facts = _by_id(corpus_coverage_facts(_coverage(lokale_forskrifter=None)))
        local = [source for fact_id, source in facts.items() if ".local." in fact_id]

        assert local
        assert {source.unknown for source in local} == {"no_local_dataset"}

    def test_a_shallow_history_is_unknown_with_its_reason(self) -> None:
        history = {"first_manifest_commit": None, "first_recorded_at": None, "reason": "shallow"}
        facts = _by_id(corpus_coverage_facts(_coverage(history=history)))

        assert facts["corpus.coverage.history.first_recorded_at"].unknown == "shallow"
        assert facts["corpus.coverage.history.first_manifest_commit"].unknown == "shallow"

    def test_an_unrecorded_generated_at_is_unknown_not_the_commit_time(self) -> None:
        central = {"manifest_generated_at": None}
        facts = _by_id(corpus_coverage_facts(_coverage(central=central)))

        assert facts["corpus.coverage.central.manifest_generated_at"].unknown == "not_recorded"
        assert facts["corpus.coverage.lover.current"].unknown == "not_in_manifest"

    def test_another_block_schema_is_refused(self) -> None:
        with pytest.raises(ValueError, match="schema_version"):
            _coverage(schema_version="2")


class TestScheduleFacts:
    def test_the_repository_s_schedules_are_read(self) -> None:
        schedules = {path: (_REPO / path).read_bytes() for path in (SYNC_WORKFLOW, FETCH_TIMER)}
        facts = _by_id(schedule_facts(schedules))

        assert facts["code.schedule.sync_cron"].value == "0 4 * * *"
        assert facts["code.schedule.fetch_on_calendar"].value == "*-*-* 05:30:00 UTC"
        assert facts["code.schedule.sync_cron"].artifact == SYNC_WORKFLOW

    def test_an_absent_file_is_unknown(self) -> None:
        facts = _by_id(schedule_facts({}))

        assert facts["code.schedule.sync_cron"].unknown == "absent_from_checkout"
        assert facts["code.schedule.fetch_on_calendar"].unknown == "absent_from_checkout"

    def test_two_schedules_are_ambiguous_and_none_is_not_configured(self) -> None:
        two = b'on:\n  schedule:\n    - cron: "0 4 * * *"\n    - cron: "0 5 * * *"\n'
        facts = _by_id(schedule_facts({SYNC_WORKFLOW: two, FETCH_TIMER: b"[Timer]\n"}))

        assert facts["code.schedule.sync_cron"].unknown == "ambiguous"
        assert facts["code.schedule.fetch_on_calendar"].unknown == "not_configured"


class TestDocument:
    def _document(self, coverage: ManifestCoverage | None) -> tuple[dict[str, Any], FactLedger]:
        registry = FactRegistry(sources=(*corpus_coverage_facts(coverage), *schedule_facts({})))
        ledger = FactLedger()
        return coverage_document({"corpus_commit": "c" * 40}, registry, ledger), ledger

    def test_every_field_once_in_order_with_unit_and_source(self) -> None:
        document, _ = self._document(_coverage())

        assert document["schema_version"] == "1"
        assert [fact["id"] for fact in document["facts"]] == [f.id for f in COVERAGE_FIELDS]
        first = document["facts"][0]
        assert first == {
            "id": "corpus.coverage.lover.current",
            "status": "measured",
            "value": 753,
            "reason": None,
            "unit": "current document records",
            "source": {
                "kind": "corpus",
                "artifact": "corpus/site-manifest.json",
                "field": "coverage.central.lover.current",
            },
        }

    def test_unknown_values_are_null_with_a_reason(self) -> None:
        document, _ = self._document(None)

        assert {fact["status"] for fact in document["facts"]} == {"unknown"}
        assert all(fact["value"] is None and fact["reason"] for fact in document["facts"])

    def test_untracked_facts_are_listed_never_filled(self) -> None:
        document, _ = self._document(_coverage())

        assert document["not_tracked"] == [
            {"id": fact_id, "status": "not_tracked"} for fact_id in NOT_TRACKED
        ]
        assert "source_check.last_attempted_at" in NOT_TRACKED

    def test_its_readings_are_ledgered(self) -> None:
        _, ledger = self._document(_coverage())

        assert {entry.page for entry in ledger.entries} == {f"/{COVERAGE_JSON_NAME}"}
        assert len(ledger.entries) == len(COVERAGE_FIELDS)


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("coverage")
    checkout, _ = throwaway_checkout(root / "lovspor")
    lovspor_commit = add_publication(checkout)
    corpus, corpus_commit = throwaway_corpus(root / "lovverk")
    emit_site(corpus, corpus_commit, root / "corpus-site")
    descriptor = describe_tool_surface(corpus)
    observation = with_surface(available_observation(), descriptor.schema_sha256)
    document = document_for(observation, checkout_for(lovspor_commit, descriptor.schema_sha256))
    capabilities = root / "capabilities.json"
    capabilities.write_text(json.dumps(document), encoding="utf-8")
    out = root / "site"
    build_site(
        SiteInputs(
            checkout=checkout,
            corpus=corpus,
            corpus_manifest=root / "corpus-site" / "site-manifest.json",
            capabilities=capabilities,
            out=out,
        )
    )
    return out


def _page(out: Path, path: str) -> str:
    return (out / path.lstrip("/") / "index.html").read_text(encoding="utf-8")


def _rendered(markup: str, fact_id: str) -> str:
    found = re.search(
        rf'<span data-fact="{re.escape(fact_id)}" data-kind="\w+">([^<]*)</span>', markup
    )
    assert found is not None, fact_id
    return found.group(1)


class TestBuild:
    def test_the_json_is_written_and_bound_to_the_release(self, site: Path) -> None:
        coverage = json.loads((site / COVERAGE_JSON_NAME).read_text(encoding="utf-8"))
        facts = json.loads((site / "site-facts.json").read_text(encoding="utf-8"))

        assert coverage["release"]["corpus_commit"] == facts["corpus_commit"]
        assert coverage["release"]["lovspor_commit"] == facts["lovspor_commit"]
        assert coverage["release"]["site_manifest_sha256"] == facts["site_manifest_sha256"]

    def test_the_throwaway_corpus_reads_as_measured_or_explained(self, site: Path) -> None:
        """One act, no regulation, no local dataset: zeros are measured, local is unknown."""
        coverage = json.loads((site / COVERAGE_JSON_NAME).read_text(encoding="utf-8"))
        facts = {fact["id"]: fact for fact in coverage["facts"]}

        assert facts["corpus.coverage.lover.current"]["value"] == 1
        assert facts["corpus.coverage.forskrifter.current"]["value"] == 0
        assert facts["corpus.coverage.forskrifter.current"]["status"] == "measured"
        assert facts["corpus.coverage.local.current"]["reason"] == "no_local_dataset"
        assert facts["code.schedule.sync_cron"]["value"] == "0 4 * * *"

    @pytest.mark.parametrize("path", _STATUS_PAGES)
    def test_each_status_twin_renders_every_field_with_stable_anchors(
        self, site: Path, path: str
    ) -> None:
        markup = _page(site, path)

        for field in COVERAGE_FIELDS:
            _rendered(markup, field.id)
        for anchor in _ANCHORS:
            assert f'id="{anchor}"' in markup
        assert 'href="#coverage"' in markup
        assert 'href="/corpus-coverage.json"' in markup

    def test_html_and_json_agree_for_measured_values(self, site: Path) -> None:
        coverage = json.loads((site / COVERAGE_JSON_NAME).read_text(encoding="utf-8"))
        markup = _page(site, "/en/status/")

        for fact in coverage["facts"]:
            if fact["status"] == "measured":
                assert _rendered(markup, fact["id"]) == f"{fact['value']}".replace(",", "")
            else:
                assert f"unknown at this release ({fact['reason']})" in _rendered(
                    markup, fact["id"]
                )

    def test_the_twins_state_the_same_values(self, site: Path) -> None:
        coverage = json.loads((site / COVERAGE_JSON_NAME).read_text(encoding="utf-8"))
        measured = [fact for fact in coverage["facts"] if fact["status"] == "measured"]
        pages = [_page(site, path) for path in _STATUS_PAGES]

        for fact in measured:
            texts = {_rendered(markup, fact["id"]) for markup in pages}
            assert len(texts) == 1, (fact["id"], texts)

    def test_the_existing_status_facts_remain(self, site: Path) -> None:
        markup = _page(site, "/en/status/")

        for fact_id in ("corpus.documents", "corpus.commit", "hosted.state"):
            _rendered(markup, fact_id)
