"""#1311: the sync never deletes, overwrites or stages lovverk's ``forarbeider/`` folder.

Forarbeider are committed by the operator (``lovspor ops forarbeider-publish``),
never by the sync. A real sync over a real Git corpus, adding a law and then
removing it, must leave a committed forarbeider file byte for byte where it
was, and no sync commit may name a path under ``forarbeider/``. A written but
not yet committed file stops the sync before it starts, and stays as written.
"""

import subprocess
from pathlib import Path

import pytest
from pytest_httpx import HTTPXMock

from lovspor.errors import CorpusStateError
from lovspor.settings import Settings
from lovspor.sync.document_io import dataset_dir
from lovspor.sync.orchestrator import run_sync
from tests.integration.test_orchestrator import (
    _build_tarball,
    _git_init_corpus,
    _minimal_law_html,
    _register_lovdata_mocks,
)

COMMITTED = "forarbeider/documents/regjeringen-9000001.md"
UNCOMMITTED = "forarbeider/documents/regjeringen-9000002.md"


def _git(corpus: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=corpus, check=True, capture_output=True, text=True)
    return done.stdout


def _write(corpus: Path, name: str, raw: bytes) -> None:
    (corpus / name).parent.mkdir(parents=True, exist_ok=True)
    (corpus / name).write_bytes(raw)


def _seed(corpus: Path) -> bytes:
    _git_init_corpus(corpus)
    raw = b"---\nbasis: committed\n---\n"
    _write(corpus, COMMITTED, raw)
    _git(corpus, "add", "--", COMMITTED)
    _git(corpus, "commit", "-q", "-m", "seed forarbeider")
    return raw


def _sync(tmp_path: Path, httpx_mock: HTTPXMock, laws: list[tuple[str, bytes]]) -> None:
    lover, forskrifter = tmp_path / "tar" / "lover.tar.bz2", tmp_path / "tar" / "f.tar.bz2"
    _build_tarball(lover, laws)
    _build_tarball(forskrifter, [])
    _register_lovdata_mocks(httpx_mock, lover, forskrifter)
    run_sync(Settings(data_dir=tmp_path / "data", lovverk_repo_path=tmp_path / "lovverk"))


def test_sync_adding_and_removing_a_law_leaves_forarbeider_alone(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    corpus = tmp_path / "lovverk"
    raw = _seed(corpus)
    law = ("nl/lov-19990326-014.xml", _minimal_law_html("19990326-014", "Skatteloven"))
    _sync(tmp_path, httpx_mock, [law])
    assert (corpus / "lover" / "skatteloven.md").exists()
    _sync(tmp_path, httpx_mock, [])
    assert not (corpus / "lover" / "skatteloven.md").exists()
    assert (corpus / COMMITTED).read_bytes() == raw
    assert _git(corpus, "status", "--porcelain") == ""
    assert int(_git(corpus, "rev-list", "--count", "HEAD")) > 2
    history = _git(corpus, "log", "--format=%s", "--name-only", "--", "forarbeider")
    assert history.split("\n", 1)[0] == "seed forarbeider"
    assert history.split() == ["seed", "forarbeider", COMMITTED]


def test_an_uncommitted_forarbeider_file_stops_the_sync_and_stays(tmp_path: Path) -> None:
    corpus = tmp_path / "lovverk"
    _seed(corpus)
    _write(corpus, UNCOMMITTED, b"uncommitted\n")
    with pytest.raises(CorpusStateError):
        run_sync(Settings(data_dir=tmp_path / "data", lovverk_repo_path=corpus))
    assert (corpus / UNCOMMITTED).read_bytes() == b"uncommitted\n"
    assert _git(corpus, "status", "--porcelain") == f"?? {UNCOMMITTED}\n"


def test_no_sync_dataset_maps_to_forarbeider(tmp_path: Path) -> None:
    for dataset in ("gjeldende-lover", "gjeldende-sentrale-forskrifter"):
        assert dataset_dir(tmp_path, dataset).name != "forarbeider"
