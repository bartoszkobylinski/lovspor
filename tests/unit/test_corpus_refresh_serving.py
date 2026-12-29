"""A running server across refreshes of the clone it reads.

The hosted server is never restarted for a new corpus: its reader looks at the
manifest on disk at every call (``CorpusReader._refresh_if_stale``). These tests
drive that reader and the real refresh together.
"""

from pathlib import Path

import pytest

from lovspor.mcp import CorpusReader
from lovspor.publication_seal import SealVerificationError
from tests.unit.corpus_publication_support import Consumer, new_publisher
from tests.unit.local_dataset_fixtures import build_central
from tests.unit.publication_seal_support import requires_ssh_keygen

pytestmark = requires_ssh_keygen

_ACT = "ordensloven"
_FILE = Path("lover") / f"{_ACT}.md"


def _dated(monkeypatch: pytest.MonkeyPatch, day: str) -> None:
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_DATE", f"{day}T12:00:00+00:00")


@pytest.fixture
def served(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Consumer:
    publisher = new_publisher(tmp_path, monkeypatch)
    build_central(publisher.origin)
    _dated(monkeypatch, "2026-12-01")
    publisher.push("first")
    consumer = Consumer(tmp_path / "clone", publisher)
    consumer.refresh()
    return consumer


def _amend(served: Consumer, *, sealed: bool = True) -> str:
    """The next publication: ``ordensloven`` § 2 says twelve years, not ten."""
    act = served.publisher.origin / _FILE
    act.write_text(act.read_text("utf-8").replace("ti år", "tolv år"), "utf-8")
    manifest = served.publisher.origin / "manifest.json"
    manifest.write_text(manifest.read_text("utf-8").replace("2026-09-01", "2026-12-02"), "utf-8")
    return served.publisher.push("second", sealed=sealed)


def _hits(reader: CorpusReader, query: str) -> list[str]:
    return [hit["slug"] for hit in reader.search_body(query)]


def test_the_next_question_after_a_refresh_is_answered_from_the_new_revision(
    served: Consumer, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = CorpusReader(served.path)
    assert "ti år" in reader.get_section(_ACT, "2")["body"]
    assert _hits(reader, "tolv") == []
    _dated(monkeypatch, "2026-12-02")
    head = _amend(served)

    assert served.refresh().action == "updated"

    status = reader.corpus_status()
    assert status["head_commit"] == head[:7]
    assert status["manifest_generated_at"].startswith("2026-12-02")
    assert "tolv år" in reader.get_section(_ACT, "2")["body"]
    assert _hits(reader, "tolv") == [_ACT]
    assert "ti år" in reader.get_law_at(_ACT, "2026-12-01")
    assert "tolv år" in reader.get_law_at(_ACT, "2026-12-02")


def test_a_check_that_finds_nothing_leaves_the_built_index_in_place(served: Consumer) -> None:
    reader = CorpusReader(served.path)
    assert _hits(reader, "saksmappe") == [_ACT]
    index = reader._body_index

    assert served.refresh().action == "unchanged"

    assert _hits(reader, "saksmappe") == [_ACT]
    assert index is not None
    assert reader._body_index is index


def test_a_refused_revision_is_invisible_to_the_server(served: Consumer) -> None:
    reader = CorpusReader(served.path)
    before = reader.corpus_status()
    _amend(served, sealed=False)

    with pytest.raises(SealVerificationError):
        served.refresh()

    assert reader.corpus_status() == before
    assert "ti år" in reader.get_section(_ACT, "2")["body"]
