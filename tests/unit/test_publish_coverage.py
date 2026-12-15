"""The coverage block of ``site-manifest.json`` (#1237), against real git corpora.

Counts are the README block's (one rule, two readers); the history boundary
is a git fact, so it is tested on real commits: the first commit that holds
a manifest, not the repository's root; the pinned commit's ancestry, not
HEAD's; ``null`` with a reason for a shallow clone, never the clone's edge.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

from lovspor.publish.coverage import coverage_block, history_boundary, utc_instant
from lovspor.publish.inventory import PublishError
from lovspor.snapshot import CorpusSnapshot


def _git(repo: Path, *args: str, when: str = "2026-04-26T19:05:14Z") -> str:
    stamp = {
        "GIT_AUTHOR_DATE": when,
        "GIT_COMMITTER_DATE": when,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t",
    }
    result = subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True,
        env={**os.environ, **stamp},
    )  # fmt: skip
    return result.stdout.strip()


def _commit(repo: Path, message: str, when: str) -> str:
    _git(repo, "add", "-A", when=when)
    _git(repo, "commit", "-q", "--allow-empty", "-m", message, when=when)
    return _git(repo, "rev-parse", "HEAD")


def _entry(dataset: str, status: str, authority: tuple[str, str] | None = None) -> dict[str, str]:
    entry = {"source_dataset": dataset, "status": status}
    if authority is not None:
        entry |= {"authority_type": authority[0], "authority_id": authority[1]}
    return entry


def _central() -> dict[str, object]:
    return {
        "generated_at": "2026-11-27T13:32:35.557094Z",
        "documents": {
            "a": _entry("gjeldende-lover", "current"),
            "b": _entry("gjeldende-lover", "removed"),
            "c": _entry("gjeldende-sentrale-forskrifter", "current"),
            "d": _entry("gjeldende-sentrale-forskrifter", "current"),
        },
    }


def _local() -> dict[str, object]:
    kommune, other, fylke = ("kommune", "5025"), ("kommune", "1848"), ("fylkeskommune", "46")
    return {
        "generated_at": "2026-10-20T19:00:04+02:00",
        "documents": {
            "lk-5025-1": _entry("lokale-forskrifter", "current", kommune),
            "lk-5025-2": _entry("lokale-forskrifter", "current", kommune),
            "lk-1848-1": _entry("lokale-forskrifter", "current", other),
            "lk-46-1": _entry("lokale-forskrifter", "current", fylke),
            "lk-3101-1": _entry("lokale-forskrifter", "removed", ("kommune", "3101")),
        },
    }


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A root commit with no manifest, then the first sync, then the local dataset."""
    repo = tmp_path / "lovverk"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "README.md").write_text("# lovverk\n", encoding="utf-8")
    _commit(repo, "chore: initialize", "2026-04-22T11:57:10Z")
    (repo / "manifest.json").write_text(json.dumps(_central()), encoding="utf-8")
    _commit(repo, "sync: first", "2026-04-26T21:05:14+02:00")
    (repo / "lokale-forskrifter").mkdir()
    (repo / "lokale-forskrifter/manifest.json").write_text(json.dumps(_local()), encoding="utf-8")
    _commit(repo, "promote: local", "2026-10-20T17:00:04Z")
    return repo


def _block(repo: Path, sha: str) -> dict[str, object]:
    return coverage_block(repo, sha, CorpusSnapshot(repo, sha))


def test_central_counts_split_current_from_tombstones(repo: Path) -> None:
    block = _block(repo, _git(repo, "rev-parse", "HEAD"))

    assert block["schema_version"] == "1"
    assert block["central"] == {
        "manifest_generated_at": "2026-11-27T13:32:35.557094+00:00",
        "lover": {"current": 1, "removed": 1},
        "forskrifter": {"current": 2, "removed": 0},
    }


def test_local_counts_distinct_authorities_by_type_with_a_current_record(repo: Path) -> None:
    block = _block(repo, _git(repo, "rev-parse", "HEAD"))

    assert block["lokale_forskrifter"] == {
        "manifest_generated_at": "2026-10-20T17:00:04+00:00",
        "current": 4,
        "removed": 1,
        # 5025 twice is one kommune; 3101 holds only a withdrawn record.
        "authorities_with_current": {"fylkeskommune": 1, "kommune": 2},
    }


def test_a_commit_without_the_local_dataset_has_no_local_block(repo: Path) -> None:
    before_local = _git(repo, "rev-parse", "HEAD~1")

    assert _block(repo, before_local)["lokale_forskrifter"] is None


def test_history_begins_at_the_first_manifest_commit_in_utc_author_time(repo: Path) -> None:
    first = _git(repo, "rev-parse", "HEAD~1")

    assert history_boundary(repo, _git(repo, "rev-parse", "HEAD")) == {
        "first_manifest_commit": first,
        "first_recorded_at": "2026-04-26T19:05:14+00:00",
        "reason": None,
    }


def test_history_is_read_on_the_pinned_ancestry_not_head(tmp_path: Path) -> None:
    repo = tmp_path / "lovverk"
    repo.mkdir()
    _git(repo, "init", "-q")
    pinned = _commit(repo, "chore: initialize", "2026-04-22T00:00:00Z")
    (repo / "manifest.json").write_text(json.dumps(_central()), encoding="utf-8")
    _commit(repo, "sync: later", "2026-05-01T00:00:00Z")

    assert history_boundary(repo, pinned)["reason"] == "no_manifest"
    assert history_boundary(repo, pinned)["first_recorded_at"] is None


def test_a_shallow_clone_reports_no_boundary_rather_than_its_own_edge(
    repo: Path, tmp_path: Path
) -> None:
    clone = tmp_path / "shallow"
    _git(tmp_path, "clone", "-q", "--depth", "1", f"file://{repo}", str(clone))

    assert history_boundary(clone, _git(clone, "rev-parse", "HEAD")) == {
        "first_manifest_commit": None,
        "first_recorded_at": None,
        "reason": "shallow",
    }


def test_a_commit_without_a_central_manifest_is_refused(repo: Path) -> None:
    root = _git(repo, "rev-list", "--max-parents=0", "HEAD")

    with pytest.raises(PublishError, match="manifest.json is absent"):
        _block(repo, root)


def test_an_unrecorded_instant_stays_unrecorded() -> None:
    assert utc_instant(None) is None


def test_an_authority_type_without_records_is_a_counted_zero(tmp_path: Path) -> None:
    repo = tmp_path / "lovverk"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "manifest.json").write_text(json.dumps(_central()), encoding="utf-8")
    (repo / "lokale-forskrifter").mkdir()
    only_kommune = {
        "generated_at": None,
        "documents": {"lk-5025-1": _entry("lokale-forskrifter", "current", ("kommune", "5025"))},
    }
    (repo / "lokale-forskrifter/manifest.json").write_text(
        json.dumps(only_kommune), encoding="utf-8"
    )
    sha = _commit(repo, "one", "2026-05-01T00:00:00Z")

    local = _block(repo, sha)["lokale_forskrifter"]

    assert local["authorities_with_current"] == {"fylkeskommune": 0, "kommune": 1}
    assert local["manifest_generated_at"] is None
