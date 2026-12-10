"""The coverage block of ``site-manifest.json`` (#1237).

What the corpus at one pinned commit holds, counted the way the lovverk
README block counts it (:func:`lovspor.corpus_readme.status_from_manifests`),
and where its recorded history begins. Read from the commit, never the
working tree or the clock, so the block is as deterministic as the rest of
the manifest.

The history boundary is the first commit, on the pinned commit's ancestry,
that touched the central ``manifest.json``: the earliest corpus state that
holds documents. Its *author* date is reported because that is the axis the
history tools filter on (``snapshot.resolve_corpus_state``,
``timetravel``). A shallow clone cannot see where history begins, so its
boundary is ``null`` with the reason, never the clone's own edge
(ADR-0003's shallow/boundary split).

Removed counts are tombstones: records that left the source dataset and
stay in the manifest. A tombstone is not evidence of repeal.
"""

import subprocess
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from lovspor.corpus_readme import (
    LOCAL_MANIFEST,
    AuthorityCount,
    CorpusStatus,
    DatasetStatus,
    status_from_manifests,
)
from lovspor.publish.inventory import PublishError
from lovspor.snapshot import CorpusSnapshot

COVERAGE_SCHEMA_VERSION = "1"
CENTRAL_MANIFEST = "manifest.json"
_DATASET_NAMES = {"lover/": "lover", "forskrifter/": "forskrifter"}
#: Authority types counted even at zero, so a zero is a measured one (KLASS, ADR-0016).
AUTHORITY_TYPES = ("fylkeskommune", "kommune")


def coverage_block(corpus: Path, sha: str, snapshot: CorpusSnapshot) -> dict[str, object]:
    """The block for the corpus state at ``sha``."""
    central = snapshot.read_text(CENTRAL_MANIFEST)
    if central is None:
        raise PublishError(f"{CENTRAL_MANIFEST} is absent at {sha}")
    local = snapshot.read_text(LOCAL_MANIFEST)
    status = status_from_manifests(
        central.encode("utf-8"), None if local is None else local.encode("utf-8")
    )
    return {
        "schema_version": COVERAGE_SCHEMA_VERSION,
        "central": _central(status),
        "lokale_forskrifter": None
        if status.local is None
        else _local(status.local, status.authorities),
        "history": history_boundary(corpus, sha),
    }


def utc_instant(value: datetime | None) -> str | None:
    """An instant in UTC ISO 8601, or ``None`` for an unrecorded one."""
    return None if value is None else value.astimezone(UTC).isoformat()


def _central(status: CorpusStatus) -> dict[str, object]:
    generated = status.central[0].generated_at if status.central else None
    block: dict[str, object] = {"manifest_generated_at": utc_instant(generated)}
    for dataset in status.central:
        block[_DATASET_NAMES[dataset.directory]] = {
            "current": dataset.current,
            "removed": dataset.removed,
        }
    return block


def _local(dataset: DatasetStatus, authorities: tuple[AuthorityCount, ...]) -> dict[str, object]:
    """Counts of one manifest; authorities are distinct KLASS codes with a current record."""
    distinct = Counter(dict.fromkeys(AUTHORITY_TYPES, 0))
    distinct.update(authority.authority_type for authority in authorities)
    return {
        "manifest_generated_at": utc_instant(dataset.generated_at),
        "current": dataset.current,
        "removed": dataset.removed,
        "authorities_with_current": dict(sorted(distinct.items())),
    }


def history_boundary(corpus: Path, sha: str) -> dict[str, object]:
    """The first manifest commit on ``sha``'s ancestry, or ``null`` with the reason."""
    if _git(corpus, "rev-parse", "--is-shallow-repository") == "true":
        return {"first_manifest_commit": None, "first_recorded_at": None, "reason": "shallow"}
    log = _git(corpus, "log", "--reverse", "--format=%H %aI", sha, "--", CENTRAL_MANIFEST)
    first = log.splitlines()[0] if log else ""
    if not first:
        return {"first_manifest_commit": None, "first_recorded_at": None, "reason": "no_manifest"}
    commit, _, authored = first.partition(" ")
    return {
        "first_manifest_commit": commit,
        "first_recorded_at": utc_instant(datetime.fromisoformat(authored)),
        "reason": None,
    }


def _git(corpus: Path, *args: str) -> str:
    result = subprocess.run(  # noqa: S603
        ["git", "-c", "core.quotePath=false", *args],  # noqa: S607
        cwd=corpus,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()
