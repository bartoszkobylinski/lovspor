"""A sync writes the source's words about the start into every record, changed or not.

The first sync here stands for the published corpus. ``forget_the_words`` then turns its
manifest into one that an engine before the field wrote.
"""

import json
import subprocess
from pathlib import Path

import pytest
from pytest_httpx import HTTPXMock

from lovspor.settings import Settings
from lovspor.storage.manifest import ManifestRecord, read_manifest, write_manifest
from lovspor.sync.orchestrator import SyncReport, run_sync
from lovspor.temporal import TEMPORAL_PARSER_VERSION
from lovspor.temporal_attestation import read_attestation
from tests.integration.test_orchestrator import (
    _build_tarball,
    _git_init_corpus,
    _install_fake_embedder,
    _register_lovdata_mocks,
)
from tests.unit.commencement_support import act_xml

LEFT_OPEN = act_xml("Prøveloven", "Kongen bestemmer")
DATED = act_xml("Avgiftsloven", "2027-01-01")
SILENT = act_xml("Ordensloven", None)
REGULATION = act_xml("Prøveforskriften", "Budsjettåret 2026")
WORDS = {
    "nl-1": "Kongen bestemmer",
    "nl-2": "2027-01-01",
    "nl-3": "",
    "sf-1": "Budsjettåret 2026",
}


def _git(corpus: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=corpus, check=True, capture_output=True, text=True)
    return done.stdout.strip()


class _Nights:
    """One corpus and the archives of each night it is synced on."""

    def __init__(self, tmp_path: Path, httpx_mock: HTTPXMock) -> None:
        self.tmp_path, self.httpx_mock = tmp_path, httpx_mock
        self.corpus = tmp_path / "lovverk"
        self.laws = {"nl-1": LEFT_OPEN, "nl-2": DATED, "nl-3": SILENT}
        self.regulations = {"sf-1": REGULATION}
        _git_init_corpus(self.corpus)

    def sync(self, *, force_rerender: bool = False, **options: str) -> SyncReport:
        lover, forskrifter = self.tmp_path / "lover.tar.bz2", self.tmp_path / "forskrifter.tar.bz2"
        _build_tarball(lover, [(f"nl/{i}.xml", xml) for i, xml in self.laws.items()])
        _build_tarball(forskrifter, [(f"sf/{i}.xml", x) for i, x in self.regulations.items()])
        _register_lovdata_mocks(self.httpx_mock, lover, forskrifter)
        paths = {"data_dir": self.tmp_path / "data", "lovverk_repo_path": self.corpus}
        settings = Settings.model_validate({**paths, **options})
        return run_sync(settings, force_rerender=force_rerender)

    def records(self) -> dict[str, ManifestRecord]:
        return read_manifest(self.corpus / "manifest.json").documents

    def words(self) -> dict[str, str | None]:
        return {doc_id: record.commencement_source for doc_id, record in self.records().items()}

    def forget_the_words(self) -> None:
        """The manifest as an engine before the field left it."""
        path = self.corpus / "manifest.json"
        manifest = read_manifest(path)
        records = {
            doc_id: record.model_copy(update={"commencement_source": None})
            for doc_id, record in manifest.documents.items()
        }
        write_manifest(manifest.model_copy(update={"documents": records}), path)
        assert "commencement_source" not in path.read_text(encoding="utf-8")
        _git(self.corpus, "commit", "-q", "-am", "an older engine")

    def head(self) -> str:
        return _git(self.corpus, "rev-parse", "HEAD")

    def files(self) -> dict[str, str]:
        """Every published file and the hash of its content at HEAD."""
        listing = _git(self.corpus, "ls-tree", "-r", "HEAD").splitlines()
        return {line.split("\t")[1]: line.split()[2] for line in listing}


@pytest.fixture
def nights(tmp_path: Path, httpx_mock: HTTPXMock) -> _Nights:
    return _Nights(tmp_path, httpx_mock)


def test_every_new_act_is_recorded_with_the_words_of_its_header(nights: _Nights) -> None:
    nights.sync()

    assert nights.words() == WORDS
    documents = json.loads((nights.corpus / "manifest.json").read_text(encoding="utf-8"))
    assert documents["documents"]["nl-3"]["commencement_source"] == ""


def test_the_words_follow_the_header(nights: _Nights) -> None:
    """The King decides on a date: one header field changes, and the record with it."""
    nights.sync()
    nights.laws["nl-1"] = act_xml("Prøveloven", "2027-01-01, Kongen bestemmer")

    report = nights.sync()

    assert report.changed_count == 1
    assert nights.words() == {**WORDS, "nl-1": "2027-01-01, Kongen bestemmer"}


@pytest.mark.parametrize("mode", ["per-document", "single"])
def test_a_quiet_night_completes_a_manifest_that_lacks_only_the_words(
    nights: _Nights, mode: str
) -> None:
    nights.sync(git_commit_mode=mode)
    published = nights.records()
    nights.forget_the_words()
    before, files = nights.head(), nights.files()

    report = nights.sync(git_commit_mode=mode)

    counts = (report.new_count, report.changed_count, report.removed_count, report.rerendered_count)
    assert (counts, report.unchanged_count) == ((0, 0, 0, 0), 4)
    assert nights.records() == published
    assert _git(nights.corpus, "rev-list", "--count", f"{before}..HEAD") == "1"
    assert _git(nights.corpus, "status", "--porcelain") == ""
    after = nights.files()
    assert {name for name in after if after[name] != files.get(name)} == {"manifest.json"}
    assert set(after) == set(files)
    assert read_attestation(nights.corpus, nights.head(), TEMPORAL_PARSER_VERSION) is not None


def test_a_completed_manifest_is_not_written_again(nights: _Nights) -> None:
    nights.sync()
    nights.forget_the_words()
    nights.sync()
    head, manifest = nights.head(), (nights.corpus / "manifest.json").read_bytes()

    nights.sync()

    assert nights.head() == head
    assert (nights.corpus / "manifest.json").read_bytes() == manifest


def test_completing_the_manifest_buys_and_writes_no_vectors(
    nights: _Nights, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls, _keys = _install_fake_embedder(monkeypatch)
    nights.sync(openai_api_key="sk-test")
    published, bought = nights.records(), len(calls)
    nights.forget_the_words()
    files = nights.files()

    nights.sync(openai_api_key="sk-test")

    assert bought > 0
    assert len(calls) == bought
    assert nights.records() == published
    after = nights.files()
    assert {name for name in after if after[name] != files.get(name)} == {"manifest.json"}


def test_other_changes_of_the_night_do_not_hold_the_words_back(nights: _Nights) -> None:
    """One act changes, one leaves, one arrives; the two that stay are completed as well."""
    nights.sync()
    nights.forget_the_words()
    nights.laws["nl-2"] = act_xml("Avgiftsloven", "2027-01-01", "Loven gjelder ikke.")
    nights.laws["nl-4"] = act_xml("Nyloven", "Ikkje i kraft")
    del nights.laws["nl-3"]

    report = nights.sync()

    counts = (report.new_count, report.changed_count, report.removed_count, report.unchanged_count)
    assert counts == (1, 1, 1, 2)
    assert nights.words() == {**WORDS, "nl-3": None, "nl-4": "Ikkje i kraft"}


def test_an_act_that_is_rendered_again_gets_the_words_as_well(nights: _Nights) -> None:
    """A run over the whole corpus writes one act anew and finds the others as they were."""
    nights.sync()
    nights.forget_the_words()
    page = nights.corpus / nights.records()["nl-1"].markdown_path
    page.write_text(page.read_text(encoding="utf-8") + "An older renderer.\n", encoding="utf-8")
    _git(nights.corpus, "commit", "-q", "-am", "an older renderer")

    report = nights.sync(force_rerender=True)

    assert (report.rerendered_count, report.changed_count) == (1, 0)
    assert nights.words() == WORDS


def test_a_tombstone_gets_no_words(nights: _Nights) -> None:
    nights.sync()
    del nights.laws["nl-1"]
    nights.sync()
    nights.forget_the_words()
    tombstone = nights.records()["nl-1"]

    nights.sync()

    assert nights.records()["nl-1"] == tombstone
    assert tombstone.status == "removed"
    assert nights.words() == {**WORDS, "nl-1": None}
