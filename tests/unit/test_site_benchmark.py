"""The benchmark publication manifest (ADR-0014 Decision 4, ADR:706).

The builder reads LLHB values from ``benchmarks/llhb/PUBLICATION.json`` and
from the files it names, and nothing else under ``benchmarks/llhb/results/``.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from lovspor.site.benchmark import (
    PUBLICATION_PATH,
    PublicationManifest,
    fact_id,
    load_publication,
)
from lovspor.site.errors import SiteBuildError
from tests.unit.site_fixtures import add_publication, throwaway_checkout

_REPO = Path(__file__).resolve().parents[2]
_REPORT = "benchmarks/llhb/results/reports/pair.json"
_LABEL = {"nb": "post hoc-diagnostisk", "en": "post-hoc diagnostic"}


def _report() -> dict[str, Any]:
    return {
        "cases_scored": 250,
        "scorer_version": "llhb-score-v2",
        "metrics": {
            "rate": {"control": {"numerator": 42.0, "denominator": 215.0, "rate": 42 / 215}},
            "delta": {"maximum": -0.1, "minimum": -0.2},
        },
    }


def _entry(**overrides: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "id": "rate",
        "source": _REPORT,
        "values": {
            "numerator": {"field": "metrics.rate.control.numerator", "format": "count"},
            "percent": {"field": "metrics.rate.control.rate", "format": "percent"},
            "scorer": {"field": "scorer_version", "format": "text"},
        },
        "label": _LABEL,
        "ruling": "DECISIONS.md #30(a)",
        "wording": {"nb": "Svar", "en": "Answers"},
    }
    entry.update(overrides)
    return entry


def _manifest(*entries: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": "1",
        "benchmark": "LLHB v1",
        "approved_by_role": "project owner",
        "approved_on": "2026-10-07",
        "entries": list(entries) or [_entry()],
    }


def _checkout(tmp_path: Path, manifest: dict[str, Any], report: dict[str, Any]) -> Path:
    (tmp_path / _REPORT).parent.mkdir(parents=True)
    (tmp_path / _REPORT).write_text(json.dumps(report), encoding="utf-8")
    (tmp_path / PUBLICATION_PATH).write_text(json.dumps(manifest), encoding="utf-8")
    return tmp_path


class TestLoad:
    @pytest.mark.parametrize(
        ("raw", "expected"), [(0, 0.0), (1, 100.0), (0.1225, 12.3), (0.0005, 0.1)]
    )
    def test_percent_endpoints_and_half_up_ties(
        self, tmp_path: Path, raw: int | float, expected: float
    ) -> None:
        """The module contract specifies [0, 1] and decimal half-up rounding."""
        entry = _entry(values={"v": {"field": "rate", "format": "percent"}})
        publication = load_publication(_checkout(tmp_path, _manifest(entry), {"rate": raw}))

        assert publication is not None
        assert publication.facts[0].value == expected
        assert type(publication.facts[0].value) is float

    @pytest.mark.parametrize(
        "raw",
        [
            -(10**1000 + 1),
            -(2**100),
            -1,
            0,
            1,
            2**100,
            2**53 + 1,
            10**1000 + 1,
            42,
            42.0,
            -0.0,
        ],
    )
    def test_a_whole_count_is_kept_exact(self, tmp_path: Path, raw: int | float) -> None:
        """An int count never passes through float (Codex test on PR #586)."""
        entry = _entry(values={"v": {"field": "count", "format": "count"}})
        publication = load_publication(_checkout(tmp_path, _manifest(entry), {"count": raw}))

        assert publication is not None
        assert publication.facts[0].value == int(raw)
        assert type(publication.facts[0].value) is int

    def test_no_manifest_publishes_nothing(self, tmp_path: Path) -> None:
        assert load_publication(tmp_path) is None

    def test_values_are_read_from_the_named_fields_as_code_facts(self, tmp_path: Path) -> None:
        publication = load_publication(_checkout(tmp_path, _manifest(), _report()))

        assert publication is not None
        facts = {source.id: source for source in publication.facts}
        assert facts["llhb.rate.numerator"].value == 42
        assert isinstance(facts["llhb.rate.numerator"].value, int)
        assert facts["llhb.rate.percent"].value == 19.5
        assert facts["llhb.rate.scorer"].value == "llhb-score-v2"
        assert {source.kind for source in facts.values()} == {"code"}
        assert {source.artifact for source in facts.values()} == {_REPORT}
        assert facts["llhb.rate.percent"].field == "metrics.rate.control.rate"

    def test_percent_rounds_half_up_to_one_decimal(self, tmp_path: Path) -> None:
        report = _report()
        report["metrics"]["rate"]["control"]["rate"] = 0.12345
        publication = load_publication(_checkout(tmp_path, _manifest(), report))

        assert publication is not None
        assert {s.id: s.value for s in publication.facts}["llhb.rate.percent"] == 12.3

    def test_every_named_file_and_the_manifest_are_hashed(self, tmp_path: Path) -> None:
        checkout = _checkout(tmp_path, _manifest(), _report())
        publication = load_publication(checkout)

        assert publication is not None
        assert publication.artifact_hashes() == (
            (
                PUBLICATION_PATH,
                hashlib.sha256((checkout / PUBLICATION_PATH).read_bytes()).hexdigest(),
            ),
            (_REPORT, hashlib.sha256((checkout / _REPORT).read_bytes()).hexdigest()),
        )

    def test_an_unlisted_report_is_never_opened(self, tmp_path: Path) -> None:
        checkout = _checkout(tmp_path, _manifest(), _report())
        (checkout / "benchmarks/llhb/results/reports/other.json").write_text("not json")

        publication = load_publication(checkout)

        assert publication is not None
        assert [path for path, _ in publication.artifact_hashes()] == [PUBLICATION_PATH, _REPORT]

    def test_the_context_names_wording_label_and_fact_ids_per_language(
        self, tmp_path: Path
    ) -> None:
        publication = load_publication(_checkout(tmp_path, _manifest(), _report()))

        assert publication is not None
        context = publication.context("en")
        assert context["rate"]["wording"] == "Answers"
        assert context["rate"]["label"] == "post-hoc diagnostic"
        assert context["rate"]["ids"]["percent"] == fact_id("rate", "percent")
        assert publication.context("nb")["rate"]["wording"] == "Svar"
        assert publication.context("nb")["rate"]["label"] == _LABEL["nb"]
        assert context["rate"]["ruling"] == "DECISIONS.md #30(a)"

    def test_without_polish_wording_the_manifest_does_not_speak_polish(
        self, tmp_path: Path
    ) -> None:
        """Polish benchmark copy is the benchmark owner's to approve: absent
        from the manifest, the context refuses to fall back to English."""
        publication = load_publication(_checkout(tmp_path, _manifest(), _report()))

        assert publication is not None
        assert publication.speaks("nb") and publication.speaks("en")
        assert not publication.speaks("pl")
        with pytest.raises(SiteBuildError, match="no pl wording"):
            publication.context("pl")

    def test_polish_wording_in_every_entry_is_published_in_polish(self, tmp_path: Path) -> None:
        entry = _entry(
            label={**_LABEL, "pl": "diagnostyka post hoc"},
            wording={"nb": "Svar", "en": "Answers", "pl": "Odpowiedzi"},
        )
        publication = load_publication(_checkout(tmp_path, _manifest(entry), _report()))

        assert publication is not None
        assert publication.speaks("pl")
        assert publication.context("pl")["rate"]["wording"] == "Odpowiedzi"
        assert publication.context("pl")["rate"]["label"] == "diagnostyka post hoc"

    def test_one_entry_without_polish_label_keeps_the_manifest_silent_in_polish(
        self, tmp_path: Path
    ) -> None:
        entry = _entry(wording={"nb": "Svar", "en": "Answers", "pl": "Odpowiedzi"})
        publication = load_publication(_checkout(tmp_path, _manifest(entry), _report()))

        assert publication is not None
        assert not publication.speaks("pl")


@pytest.mark.parametrize("missing_key", ["label", "wording"])
@pytest.mark.parametrize("incomplete_first", [False, True])
def test_polish_publication_requires_both_texts_in_every_entry(
    tmp_path: Path, missing_key: str, incomplete_first: bool
) -> None:
    """Publication.speaks promises approved wording AND label for every entry."""
    complete = _entry(
        label={**_LABEL, "pl": "diagnostyka post hoc"},
        wording={"nb": "Svar", "en": "Answers", "pl": "Odpowiedzi"},
    )
    incomplete = {**complete, "id": "second"}
    incomplete[missing_key] = {
        key: value for key, value in complete[missing_key].items() if key != "pl"
    }
    entries = (incomplete, complete) if incomplete_first else (complete, incomplete)
    publication = load_publication(_checkout(tmp_path, _manifest(*entries), _report()))

    assert publication is not None
    assert not publication.speaks("pl")
    assert publication.speaks("nb")
    assert publication.speaks("en")
    with pytest.raises(SiteBuildError, match="no pl wording"):
        publication.context("pl")
    assert set(publication.context("en")) == {"rate", "second"}


def test_approved_polish_copy_changes_manifest_hash_but_preserves_source_facts(
    tmp_path: Path,
) -> None:
    """Optional locale copy is manifest data, not a new benchmark measurement."""
    checkout = _checkout(tmp_path, _manifest(), _report())
    before = load_publication(checkout)
    assert before is not None
    manifest_path = checkout / PUBLICATION_PATH
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["entries"][0]["label"]["pl"] = "diagnostyka post hoc"
    manifest["entries"][0]["wording"]["pl"] = "Odpowiedzi"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    after = load_publication(checkout)

    assert after is not None
    assert after.speaks("pl")
    assert after.manifest_sha256 != before.manifest_sha256
    assert after.manifest_sha256 == hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    assert after.source_hashes == before.source_hashes
    assert after.facts == before.facts
    for entry_id, context in after.context("pl").items():
        original = before.context("en")[entry_id]
        assert context["ids"] == original["ids"]
        assert context["ruling"] == original["ruling"]
    assert load_publication(checkout) == after


class TestRefusals:
    @pytest.mark.parametrize(
        "raw", [-0.001, 1.001, True, False, "0.5", None, float("nan"), float("inf")]
    )
    def test_percent_requires_a_numeric_rate_in_the_closed_unit_interval(
        self, tmp_path: Path, raw: object
    ) -> None:
        entry = _entry(values={"v": {"field": "rate", "format": "percent"}})
        checkout = _checkout(tmp_path, _manifest(entry), {"rate": raw})

        with pytest.raises(SiteBuildError, match="not a rate"):
            load_publication(checkout)

    @pytest.mark.parametrize("bound", ["above", "below"])
    @pytest.mark.parametrize("raw", [0, True, "0", None])
    def test_requirement_bounds_are_strict_and_require_numbers(
        self, tmp_path: Path, bound: str, raw: object
    ) -> None:
        entry = _entry(requires=[{"field": "guard", bound: 0}])
        checkout = _checkout(tmp_path, _manifest(entry), {**_report(), "guard": raw})

        with pytest.raises(SiteBuildError, match="guard .*no longer supports"):
            load_publication(checkout)

    @pytest.mark.parametrize("raw", [b'{"rate":', b"\xff"])
    def test_malformed_source_json_names_the_source(self, tmp_path: Path, raw: bytes) -> None:
        checkout = _checkout(tmp_path, _manifest(), _report())
        (checkout / _REPORT).write_bytes(raw)

        with pytest.raises(SiteBuildError, match="pair.json is not JSON"):
            load_publication(checkout)

    @pytest.mark.parametrize(
        ("value", "message"),
        [
            ({"field": "metrics.rate.missing", "format": "count"}, "metrics.rate.missing"),
            ({"field": "metrics.rate.control.rate", "format": "count"}, "not a whole count"),
            ({"field": "scorer_version", "format": "percent"}, "not a rate"),
            ({"field": "cases_scored", "format": "text"}, "not text"),
            ({"field": "metrics.rate.control.numerator.deeper", "format": "count"}, "deeper"),
        ],
    )
    def test_a_value_that_does_not_match_its_field_fails_the_build(
        self, tmp_path: Path, value: dict[str, str], message: str
    ) -> None:
        checkout = _checkout(tmp_path, _manifest(_entry(values={"v": value})), _report())

        with pytest.raises(SiteBuildError, match=message):
            load_publication(checkout)

    def test_a_requirement_that_no_longer_holds_fails_the_build(self, tmp_path: Path) -> None:
        entry = _entry(requires=[{"field": "metrics.delta.maximum", "above": 0}])
        checkout = _checkout(tmp_path, _manifest(entry), _report())

        with pytest.raises(SiteBuildError, match=r"metrics\.delta\.maximum"):
            load_publication(checkout)

    def test_requirements_that_hold_pass(self, tmp_path: Path) -> None:
        entry = _entry(
            requires=[
                {"field": "metrics.delta.maximum", "below": 0},
                {"field": "metrics.delta.minimum", "above": -0.3},
            ]
        )

        assert load_publication(_checkout(tmp_path, _manifest(entry), _report())) is not None

    def test_a_missing_source_fails_the_build(self, tmp_path: Path) -> None:
        entry = _entry(source="benchmarks/llhb/results/reports/absent.json")
        checkout = _checkout(tmp_path, _manifest(entry), _report())

        with pytest.raises(SiteBuildError, match="absent.json"):
            load_publication(checkout)

    def test_a_malformed_manifest_fails_the_build(self, tmp_path: Path) -> None:
        checkout = _checkout(tmp_path, {"schema_version": "1"}, _report())

        with pytest.raises(SiteBuildError, match="PUBLICATION.json"):
            load_publication(checkout)

    @pytest.mark.parametrize(
        "source",
        [
            "/etc/passwd",
            "benchmarks/llhb/../../secrets.json",
            "src/lovspor/site/build.py",
            "benchmarks/llhb/PUBLICATION.json",
        ],
    )
    def test_a_source_outside_the_benchmark_tree_is_refused(self, source: str) -> None:
        with pytest.raises(ValidationError):
            PublicationManifest.model_validate(_manifest(_entry(source=source)))

    def test_entry_ids_are_unique(self) -> None:
        with pytest.raises(ValidationError, match="twice"):
            PublicationManifest.model_validate(_manifest(_entry(), _entry()))

    def test_a_requirement_names_exactly_one_bound(self) -> None:
        for bounds in ({}, {"below": 0, "above": 0}):
            with pytest.raises(ValidationError):
                PublicationManifest.model_validate(
                    _manifest(_entry(requires=[{"field": "x", **bounds}]))
                )

    def test_the_approval_is_recorded(self) -> None:
        manifest = _manifest()
        del manifest["approved_on"]

        with pytest.raises(ValidationError):
            PublicationManifest.model_validate(manifest)


@pytest.fixture
def withdrawn(tmp_path: Path) -> Path:
    """A checkout with the manifest of 2026-10-07 and the reports it names."""
    checkout, _ = throwaway_checkout(tmp_path / "lovspor")
    add_publication(checkout)
    return checkout


class TestTheWithdrawnManifest:
    """The owner-approved values of 2026-10-07, read from the real reports."""

    def test_reads_the_approved_values(self, withdrawn: Path) -> None:
        publication = load_publication(withdrawn)

        assert publication is not None
        assert publication.manifest.approved_by_role == "project owner"
        assert publication.manifest.approved_on == "2026-10-07"
        values = {source.id: source.value for source in publication.facts}
        expected = {
            "pair.cases": 250,
            "model.model": "claude-opus-5",
            "citation_hallucination_rate.control_numerator": 42,
            "citation_hallucination_rate.control_denominator": 215,
            "citation_hallucination_rate.control_percent": 19.5,
            "citation_hallucination_rate.treatment_numerator": 30,
            "citation_hallucination_rate.treatment_denominator": 249,
            "citation_hallucination_rate.treatment_percent": 12.0,
            "citation_accuracy.control_numerator": 128,
            "citation_accuracy.control_denominator": 189,
            "citation_accuracy.control_percent": 67.7,
            "citation_accuracy.treatment_numerator": 431,
            "citation_accuracy.treatment_denominator": 494,
            "citation_accuracy.treatment_percent": 87.2,
            "correct_provision_identification.control_numerator": 8,
            "correct_provision_identification.treatment_numerator": 30,
            "correct_provision_identification.treatment_denominator": 90,
            "false_premise_rejection_rate.control_numerator": 0,
            "false_premise_rejection_rate.treatment_numerator": 8,
            "false_premise_rejection_rate.treatment_denominator": 35,
            "no_invention_rate.control_numerator": 7,
            "no_invention_rate.control_denominator": 7,
            "no_invention_rate.treatment_numerator": 7,
            "no_invention_rate.treatment_denominator": 11,
            "c2_hallucination.control_numerator": 1,
            "c2_hallucination.control_denominator": 28,
            "c2_hallucination.treatment_numerator": 8,
            "c2_hallucination.treatment_denominator": 40,
            "stability.repeats": 5,
        }
        for key, value in expected.items():
            assert values[f"llhb.{key}"] == value, key

    def test_every_source_lives_under_the_benchmark_tree(self, withdrawn: Path) -> None:
        publication = load_publication(withdrawn)

        assert publication is not None
        for path, _ in publication.artifact_hashes():
            assert path.startswith("benchmarks/llhb/"), path


@pytest.mark.parametrize("raw", [float("inf"), float("nan"), 4.5, True, "42"])
def test_a_count_that_is_not_a_finite_whole_number_is_refused(tmp_path: Path, raw: object) -> None:
    entry = _entry(values={"v": {"field": "count", "format": "count"}})
    with pytest.raises(SiteBuildError, match="not a whole count"):
        load_publication(_checkout(tmp_path, _manifest(entry), {"count": raw}))


@pytest.mark.parametrize("value_format", ["count", "percent", "text"])
def test_invalid_value_error_names_the_manifest_value(tmp_path: Path, value_format: str) -> None:
    entry = _entry(values={"bad_value": {"field": "broken", "format": value_format}})
    checkout = _checkout(tmp_path, _manifest(entry), {"broken": None})

    with pytest.raises(SiteBuildError) as raised:
        load_publication(checkout)

    assert str(raised.value).startswith("bad_value: None is not ")


@pytest.mark.parametrize("requirement", [False, True])
def test_missing_field_error_names_the_source(tmp_path: Path, requirement: bool) -> None:
    entry = (
        _entry(requires=[{"field": "missing.guard", "above": 0}])
        if requirement
        else _entry(values={"v": {"field": "missing.value", "format": "count"}})
    )
    checkout = _checkout(tmp_path, _manifest(entry), _report())

    with pytest.raises(SiteBuildError) as raised:
        load_publication(checkout)

    field = "missing.guard" if requirement else "missing.value"
    assert str(raised.value) == f"{_REPORT}: field {field!r} is not in the source"


def test_shared_sources_are_hashed_once_without_losing_entry_facts(tmp_path: Path) -> None:
    """Publication promises every named file's hash and every entry's facts."""
    other = "benchmarks/llhb/results/reports/a.json"
    checkout = _checkout(
        tmp_path,
        _manifest(_entry(), _entry(id="second"), _entry(id="other", source=other)),
        _report(),
    )
    (checkout / other).write_text(json.dumps(_report()), encoding="utf-8")

    publication = load_publication(checkout)

    assert publication is not None
    assert publication.source_hashes == tuple(
        (path, hashlib.sha256((checkout / path).read_bytes()).hexdigest())
        for path in sorted((_REPORT, other))
    )
    assert {fact.id for fact in publication.facts} == {
        fact_id(entry_id, name)
        for entry_id in ("rate", "second", "other")
        for name in ("numerator", "percent", "scorer")
    }
    assert {fact.artifact for fact in publication.facts if fact.id.startswith("llhb.other.")} == {
        other
    }


def test_source_hash_tracks_bytes_even_when_published_values_are_unchanged(tmp_path: Path) -> None:
    """The publication hashes source artifacts, rather than their selected fields."""
    checkout = _checkout(tmp_path, _manifest(), _report())
    before = load_publication(checkout)
    assert before is not None
    assert load_publication(checkout) == before

    raw = json.dumps(_report(), indent=2).encode("utf-8") + b"\n"
    (checkout / _REPORT).write_bytes(raw)
    after = load_publication(checkout)

    assert after is not None
    assert after.facts == before.facts
    assert after.manifest_sha256 == before.manifest_sha256
    assert after.source_hashes == ((_REPORT, hashlib.sha256(raw).hexdigest()),)
    assert after.source_hashes != before.source_hashes


@pytest.mark.parametrize("raw", [10**1000, -(10**1000)])
def test_oversized_integer_rate_is_refused_as_a_build_error(tmp_path: Path, raw: int) -> None:
    """A numeric rate outside the documented [0, 1] interval is invalid input."""
    entry = _entry(values={"v": {"field": "rate", "format": "percent"}})
    checkout = _checkout(tmp_path, _manifest(entry), {"rate": raw})

    with pytest.raises(SiteBuildError, match="not a rate"):
        load_publication(checkout)


_CLEARED_SCORERS: frozenset[str] = frozenset()
"""Scorers whose counts are what the site's labels say; at present none (#1421).

``llhb-score-v2`` marks "Jeg kan ikke bekrefte at bioteknologiloven har en § 2-13a" as an
invented citation, and gives a real § to whichever act stands nearest. A name is added here
by the change that publishes a manifest of it, with the reading that clears it.
"""


def _not_cleared(checkout: Path) -> set[str]:
    """The published files with counts of a scorer nobody cleared, or that do not name theirs.

    Wherever the file lies: only the metadata of a run holds no counts.
    """
    published = load_publication(checkout)
    named = {entry.source for entry in published.manifest.entries} if published else set()
    counted = {source for source in named if Path(source).name != "run-metadata.json"}
    return {source for source in counted if _scorer(checkout / source) not in _CLEARED_SCORERS}


def _scorer(counts: Path) -> str | None:
    fields = json.loads(counts.read_text())
    return fields.get("scorer_version") or fields.get("semantic_scorer")


def test_the_site_shows_only_counts_of_a_scorer_that_was_cleared() -> None:
    assert _not_cleared(_REPO) == set()


def test_the_withdrawn_manifest_names_no_cleared_scorer(withdrawn: Path) -> None:
    """The report of the five repeats names no scorer at all: that is no way past the rule."""
    reports = "benchmarks/llhb/results/reports"

    assert _not_cleared(withdrawn) == {
        f"{reports}/llhb-v1-run-20260812-frozen2-vs-treatfrozen4-scorev2.json",
        f"{reports}/llhb-v1-stability30x5.json",
    }


def test_uncleared_report_outside_reports_directory_is_not_cleared(tmp_path: Path) -> None:
    source = "benchmarks/llhb/relocated-pair.json"
    checkout = _checkout(tmp_path, _manifest(_entry(source=source)), _report())
    (checkout / source).write_text(json.dumps(_report()), encoding="utf-8")

    assert _not_cleared(checkout) == {source}
