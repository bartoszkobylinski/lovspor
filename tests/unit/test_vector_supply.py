"""The record of a text written without vectors, and the history it is repaired from."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from lovspor.storage.manifest import ManifestRecord
from lovspor.sync.document_io import embeddings_path
from lovspor.sync.git_commit import GitCommandError, head_commit, last_writes, read_at
from lovspor.sync.vector_supply import keep_older_sidecar
from tests.unit.test_sync_orchestrator import _git, _settings

_STAMPS = {
    "embedding_space": "openai/text-embedding-3-large",
    "embedding_space_id": "1" * 32,
    "embedding_input_hash": "2" * 64,
    "embedding_sidecar_sha256": "3" * 64,
}


def _record(slug: str = "skatteloven", **fields: object) -> ManifestRecord:
    return ManifestRecord(
        doc_type="lov",
        xml_hash="a" * 64,
        markdown_path=f"lover/{slug}.md",
        source_dataset="gjeldende-lover",
        last_seen=datetime(2026, 12, 23, tzinfo=UTC),
        status="current",
        slug=slug,
        title="Skatteloven",
        **fields,
    )


def _with_sidecar(repo: Path) -> Path:
    sidecar = embeddings_path(repo, "gjeldende-lover", "skatteloven")
    sidecar.parent.mkdir(parents=True)
    sidecar.write_bytes(b"older vectors")
    return repo


def test_a_text_only_record_describes_the_sidecar_that_stays(tmp_path: Path) -> None:
    prior = _record(embedding_hash="b" * 64, **_STAMPS)

    kept = keep_older_sidecar(_with_sidecar(tmp_path), _record(), prior)

    assert kept == _record(**_STAMPS)


def test_no_sidecar_at_the_address_means_none_is_described(tmp_path: Path) -> None:
    prior = _record(embedding_hash="b" * 64, **_STAMPS)

    assert keep_older_sidecar(tmp_path, _record(), prior) == _record()


@pytest.mark.parametrize(
    ("record", "prior"),
    [
        (_record(), None),
        (_record(), _record("skatteloven-2", embedding_hash="b" * 64, **_STAMPS)),
        (_record(embedding_hash="a" * 64), _record(embedding_hash="b" * 64, **_STAMPS)),
    ],
    ids=["new act", "another address", "vectors of its own"],
)
def test_a_record_is_left_alone(
    tmp_path: Path, record: ManifestRecord, prior: ManifestRecord | None
) -> None:
    assert keep_older_sidecar(_with_sidecar(tmp_path), record, prior) == record


def _commit(repo: Path, **files: str) -> str:
    for name, text in files.items():
        path = repo / "lover" / f"{name}.md"
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "publish")
    return str(head_commit(repo))


def test_every_file_is_given_with_the_newest_commit_that_wrote_it(tmp_path: Path) -> None:
    repo = _settings(tmp_path).lovverk_repo_path
    first = _commit(repo, åndsverkloven="før", skatteloven="før")
    second = _commit(repo, åndsverkloven="etter")
    (repo / "manifest.json").write_text("{}", encoding="utf-8")
    _commit(repo)

    writes = last_writes(repo, "lover")

    assert writes == {"lover/åndsverkloven.md": second, "lover/skatteloven.md": first}
    assert read_at(repo, first, "lover/åndsverkloven.md") == "før"
    with pytest.raises(GitCommandError):
        read_at(repo, first, "lover/finnes-ikke.md")
