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

Published forarbeider (#1311) are counted from the files under
``forarbeider/documents/`` at the pinned commit, by the predicate
``list_forarbeider`` serves with (``mcp_forarbeider.count_served``): a
document the MCP tools serve is ``published``, a file they name under
``unreadable`` is counted apart, and a commit without the folder is a measured
zero. ``by_document_type`` splits ``published`` by the ``document_type`` each
served file states (#1373), every family the server knows counted even at
zero. They are a dataset of their own, outside the central and local counts.
"""

import os
import subprocess
from collections import Counter
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from lovspor.corpus_readme import (
    LOCAL_MANIFEST,
    AuthorityCount,
    CorpusStatus,
    DatasetStatus,
    status_from_manifests,
)
from lovspor.mcp_forarbeider import DOCUMENTS, count_served, is_listed
from lovspor.publish.inventory import PublishError
from lovspor.snapshot import CorpusSnapshot

COVERAGE_SCHEMA_VERSION = "1"
CENTRAL_MANIFEST = "manifest.json"
_DATASET_NAMES = {"lover/": "lover", "forskrifter/": "forskrifter"}
#: Authority types counted even at zero, so a zero is a measured one (KLASS, ADR-0016).
AUTHORITY_TYPES = ("fylkeskommune", "kommune")
#: Git tree modes of a regular file; a symlink (120000), a tree or a submodule is not one.
_REGULAR_MODES = frozenset({"100644", "100755"})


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
        "forarbeider": forarbeider_coverage(corpus, sha),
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


def forarbeider_coverage(corpus: Path, sha: str) -> dict[str, object]:
    """The forarbeider ``list_forarbeider`` would serve from the tree at ``sha``."""
    count = count_served(_forarbeider_files(corpus, sha))
    return {
        "published": count.served,
        "unreadable": count.unreadable,
        "by_document_type": count.by_document_type,
    }


def _forarbeider_files(corpus: Path, sha: str) -> Iterator[tuple[str, bytes | None]]:
    """``(name, content)`` of each listed entry of the folder; ``None`` for a non-regular one."""
    listing = _git_bytes(corpus, "ls-tree", "-z", sha, "--", f"{DOCUMENTS.as_posix()}/")
    for entry in filter(None, listing.split(b"\0")):
        meta, _, path = entry.partition(b"\t")
        mode, kind, oid = meta.decode("ascii").split(" ")
        name = PurePosixPath(os.fsdecode(path)).name
        if not is_listed(name):
            continue
        regular = kind == "blob" and mode in _REGULAR_MODES
        yield name, _git_bytes(corpus, "cat-file", "blob", oid) if regular else None


def _git_bytes(corpus: Path, *args: str) -> bytes:
    result = subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607
        cwd=corpus,
        capture_output=True,
        check=True,
    )
    return result.stdout


def _git(corpus: Path, *args: str) -> str:
    result = subprocess.run(  # noqa: S603
        ["git", "-c", "core.quotePath=false", *args],  # noqa: S607
        cwd=corpus,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()
