"""Corpus coverage and freshness: facts and the public JSON (#1237).

The status page's *Corpus coverage & freshness* section and
``corpus-coverage.json`` read one set of facts, from two artifacts and
nothing else:

* the corpus release's ``site-manifest.json`` ``coverage`` block
  (``publish/coverage.py``) — counts, tombstones, the local dataset, the
  published forarbeider, the recorded-history boundary, each manifest's
  ``generated_at``;
* the checkout at ``lovspor_commit`` — the configured schedules of the
  upstream sync workflow and of the droplet's corpus refresh.

Each value is a ``FactSource`` in the build's one registry, so the page and
the JSON render the same reading and both land in the ledger. A value the
artifact does not hold is ``unknown`` with a reason: a manifest from before
the block, a shallow clone, a commit without the local dataset, a schedule
file absent or ambiguous. Zero is only ever a measured zero.

Facts no component records — when a source check was last attempted, when
one last succeeded — are listed in the JSON as ``not_tracked``, never
inferred from a commit date: a no-change sync writes no commit
(``sync/orchestrator.py``), so the corpus commit time is the last *change*,
not the last check.
"""

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from lovspor.mcp_forarbeider import DOCUMENT_TYPES
from lovspor.site.facts import (
    MANIFEST_ARTIFACT,
    FactLedger,
    FactRegistry,
    FactSource,
    FactValue,
)

COVERAGE_JSON_NAME = "corpus-coverage.json"
COVERAGE_JSON_SCHEMA_VERSION = "1"
DOCUMENTATION_URL = "https://github.com/bartoszkobylinski/lovspor/blob/main/docs/corpus-coverage.md"
SYNC_WORKFLOW = ".github/workflows/sync.yml"
FETCH_TIMER = "deploy/digitalocean/lovspor-fetch-corpus.timer"
SCHEDULE_ARTIFACTS = (SYNC_WORKFLOW, FETCH_TIMER)

_CRON = re.compile(r'^\s*-\s*cron:\s*"([^"]+)"\s*$', re.MULTILINE)
_ON_CALENDAR = re.compile(r"^OnCalendar=(.+?)\s*$", re.MULTILINE)
_Count = Annotated[int, Field(ge=0)]


class DatasetCount(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    current: _Count
    removed: _Count


class CentralCoverage(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    manifest_generated_at: str | None
    lover: DatasetCount | None = None
    forskrifter: DatasetCount | None = None


class LocalCoverage(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    manifest_generated_at: str | None
    current: _Count
    removed: _Count
    authorities_with_current: dict[str, _Count]


class HistoryCoverage(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    first_manifest_commit: str | None
    first_recorded_at: str | None
    reason: str | None


class ForarbeiderCoverage(BaseModel):
    """``by_document_type`` was added within schema ``1`` (#1373): a block written
    before it has none, and the per-type facts read ``unknown``, never ``0``."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    published: _Count
    unreadable: _Count
    by_document_type: dict[str, _Count] | None = None


class ManifestCoverage(BaseModel):
    """``site-manifest.json``'s ``coverage`` block, schema ``1``.

    ``forarbeider`` was added within schema ``1`` (#1311): a block written
    before it has none, and its facts read ``unknown``, never ``0``.
    """

    model_config = ConfigDict(frozen=True, extra="ignore")

    schema_version: Literal["1"]
    central: CentralCoverage
    lokale_forskrifter: LocalCoverage | None
    history: HistoryCoverage
    forarbeider: ForarbeiderCoverage | None = None


class CoverageField(BaseModel):
    """One published coverage fact: its id and the unit its value is in."""

    model_config = ConfigDict(frozen=True)

    id: str
    unit: str


#: The facts the section and the JSON publish, in order.
COVERAGE_FIELDS: tuple[CoverageField, ...] = tuple(
    CoverageField(id=fact_id, unit=unit)
    for fact_id, unit in (
        ("corpus.coverage.lover.current", "current document records"),
        ("corpus.coverage.lover.removed", "tombstoned document records"),
        ("corpus.coverage.forskrifter.current", "current document records"),
        ("corpus.coverage.forskrifter.removed", "tombstoned document records"),
        ("corpus.coverage.central.manifest_generated_at", "UTC instant"),
        ("corpus.coverage.history.first_recorded_at", "UTC instant"),
        ("corpus.coverage.history.first_manifest_commit", "lovverk commit"),
        ("corpus.coverage.local.current", "current document records"),
        ("corpus.coverage.local.removed", "withdrawn document records"),
        ("corpus.coverage.local.kommune", "distinct KLASS codes"),
        ("corpus.coverage.local.fylkeskommune", "distinct KLASS codes"),
        ("corpus.coverage.local.manifest_generated_at", "UTC instant"),
        ("corpus.coverage.forarbeider.published", "published documents"),
        ("corpus.coverage.forarbeider.unreadable", "files not served"),
        *(
            (f"corpus.coverage.forarbeider.by_type.{name}", "published documents")
            for name in DOCUMENT_TYPES
        ),
        ("code.schedule.sync_cron", "cron expression, UTC"),
        ("code.schedule.fetch_on_calendar", "systemd OnCalendar expression"),
    )
)

#: Facts no component records; published as such, never inferred.
NOT_TRACKED: tuple[str, ...] = (
    "source_check.last_attempted_at",
    "source_check.last_succeeded_at",
)


def _corpus(fact_id: str, field: str, value: FactValue | None, reason: str) -> FactSource:
    if value is None:
        return FactSource(
            id=fact_id, kind="corpus", artifact=MANIFEST_ARTIFACT, field=field, unknown=reason
        )
    return FactSource(
        id=fact_id, kind="corpus", artifact=MANIFEST_ARTIFACT, field=field, value=value
    )


def _central_facts(coverage: ManifestCoverage | None) -> tuple[FactSource, ...]:
    central = None if coverage is None else coverage.central
    facts = []
    for name in ("lover", "forskrifter"):
        dataset = None if central is None else getattr(central, name)
        for status in ("current", "removed"):
            facts.append(
                _corpus(
                    f"corpus.coverage.{name}.{status}",
                    f"coverage.central.{name}.{status}",
                    None if dataset is None else getattr(dataset, status),
                    "not_in_manifest",
                )
            )
    generated = None if central is None else central.manifest_generated_at
    reason = "not_in_manifest" if central is None else "not_recorded"
    field = "coverage.central.manifest_generated_at"
    fact_id = "corpus.coverage.central.manifest_generated_at"
    return (*facts, _corpus(fact_id, field, generated, reason))


def _history_facts(coverage: ManifestCoverage | None) -> tuple[FactSource, ...]:
    history = None if coverage is None else coverage.history
    reason = "not_in_manifest" if history is None else (history.reason or "not_recorded")
    return tuple(
        _corpus(
            f"corpus.coverage.history.{name}",
            f"coverage.history.{name}",
            None if history is None else getattr(history, name),
            reason,
        )
        for name in ("first_recorded_at", "first_manifest_commit")
    )


def _local_values(local: LocalCoverage) -> dict[str, FactValue | None]:
    authorities = local.authorities_with_current
    return {
        "current": local.current,
        "removed": local.removed,
        "kommune": authorities.get("kommune"),
        "fylkeskommune": authorities.get("fylkeskommune"),
        "manifest_generated_at": local.manifest_generated_at,
    }


_LOCAL_FIELDS = {
    "current": "current",
    "removed": "removed",
    "kommune": "authorities_with_current.kommune",
    "fylkeskommune": "authorities_with_current.fylkeskommune",
    "manifest_generated_at": "manifest_generated_at",
}


def _local_facts(coverage: ManifestCoverage | None) -> tuple[FactSource, ...]:
    local = None if coverage is None else coverage.lokale_forskrifter
    values = {} if local is None else _local_values(local)
    absent = "not_in_manifest" if coverage is None else "no_local_dataset"
    return tuple(
        _corpus(
            f"corpus.coverage.local.{name}",
            f"coverage.lokale_forskrifter.{field}",
            values.get(name),
            absent if local is None else "not_recorded",
        )
        for name, field in _LOCAL_FIELDS.items()
    )


def _forarbeider_facts(coverage: ManifestCoverage | None) -> tuple[FactSource, ...]:
    """Published forarbeider, apart from every central and local total."""
    forarbeider = None if coverage is None else coverage.forarbeider
    return tuple(
        _corpus(
            f"corpus.coverage.forarbeider.{name}",
            f"coverage.forarbeider.{name}",
            None if forarbeider is None else getattr(forarbeider, name),
            "not_in_manifest",
        )
        for name in ("published", "unreadable")
    )


def _forarbeider_type_facts(coverage: ManifestCoverage | None) -> tuple[FactSource, ...]:
    """Published forarbeider per ``document_type``, each family the server serves (#1373)."""
    forarbeider = None if coverage is None else coverage.forarbeider
    counts = None if forarbeider is None else forarbeider.by_document_type
    return tuple(
        _corpus(
            f"corpus.coverage.forarbeider.by_type.{name}",
            f"coverage.forarbeider.by_document_type.{name}",
            None if counts is None else counts.get(name, 0),
            "not_in_manifest",
        )
        for name in DOCUMENT_TYPES
    )


def corpus_coverage_facts(coverage: ManifestCoverage | None) -> tuple[FactSource, ...]:
    """Every coverage fact the manifest holds, or ``unknown`` with the reason it does not."""
    return (
        *_central_facts(coverage),
        *_history_facts(coverage),
        *_local_facts(coverage),
        *_forarbeider_facts(coverage),
        *_forarbeider_type_facts(coverage),
    )


def _single(pattern: re.Pattern[str], text: str | None) -> tuple[str | None, str]:
    if text is None:
        return None, "absent_from_checkout"
    found = pattern.findall(text)
    if len(found) != 1:
        return None, "ambiguous" if found else "not_configured"
    return found[0], ""


def schedule_facts(schedules: dict[str, bytes]) -> tuple[FactSource, ...]:
    """The configured schedules, read from the two files at ``lovspor_commit``."""
    readings = (
        ("code.schedule.sync_cron", SYNC_WORKFLOW, "on.schedule.cron", _CRON),
        ("code.schedule.fetch_on_calendar", FETCH_TIMER, "Timer.OnCalendar", _ON_CALENDAR),
    )
    facts = []
    for fact_id, artifact, field, pattern in readings:
        raw = schedules.get(artifact)
        value, reason = _single(pattern, None if raw is None else raw.decode("utf-8"))
        facts.append(
            FactSource(id=fact_id, kind="code", artifact=artifact, field=field, value=value)
            if value is not None
            else FactSource(id=fact_id, kind="code", artifact=artifact, field=field, unknown=reason)
        )
    return tuple(facts)


def _entry(source: FactSource, unit: str) -> dict[str, object]:
    return {
        "id": source.id,
        "status": "measured" if source.unknown is None else "unknown",
        "value": source.value,
        "reason": source.unknown,
        "unit": unit,
        "source": {"kind": source.kind, "artifact": source.artifact, "field": source.field},
    }


def coverage_document(
    release: dict[str, object], registry: FactRegistry, ledger: FactLedger
) -> dict[str, object]:
    """``corpus-coverage.json``: the section's facts, bound to the release that holds them."""
    facts = []
    for field in COVERAGE_FIELDS:
        source = registry.get(field.id)
        ledger.record(f"/{COVERAGE_JSON_NAME}", source)
        facts.append(_entry(source, field.unit))
    return {
        "schema_version": COVERAGE_JSON_SCHEMA_VERSION,
        "documentation": DOCUMENTATION_URL,
        "release": release,
        "facts": facts,
        "not_tracked": [{"id": fact_id, "status": "not_tracked"} for fact_id in NOT_TRACKED],
    }
