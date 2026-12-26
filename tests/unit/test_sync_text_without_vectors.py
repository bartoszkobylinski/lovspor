"""The law is published although its vectors cannot be bought.

Text and vectors used to leave a sync together or not at all: on 2026-11-14 the
cost guard refused the vectors of 57 changed laws, and every law of that night
and the next three stayed unpublished. A refusal now holds back the vectors
only. What still stops a run is a change of the source format, which is not a
change of the law (#679): publishing it would record false changes. A wave of new
law, as on 1 January and 1 July, goes out.
"""

import subprocess
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import httpx
import numpy as np
import pytest

import lovspor.sync.orchestrator as orchestrator_module
from lovspor.corpus_audit import audit_published_corpus
from lovspor.errors import EmbeddingUnavailableError, MassReembedError
from lovspor.rendering.markdown_renderer import RENDERER_VERSION
from lovspor.settings import Settings
from lovspor.storage.manifest import ManifestRecord, read_manifest
from lovspor.sync.orchestrator import run_sync
from lovspor.sync.vector_supply import WaitingVectors
from tests.unit.test_sync_change_guard_before_backfill import _live_migrations
from tests.unit.test_sync_change_reembed_guard import (
    _CORPUS,
    _corpus,
    _CountingEmbedder,
    _doc,
    _state,
)
from tests.unit.test_sync_orchestrator import _git

_AMENDED = "Body. Amended."


def _no_tokenizer(_settings: Settings) -> None:
    raise EmbeddingUnavailableError("the tokenizer vocabulary could not be loaded")


class _FailingEmbedder(_CountingEmbedder):
    """The provider, answering ``answers`` requests and failing every later one."""

    def __init__(self, answers: int, failure: Exception | None = None) -> None:
        super().__init__()
        self.answers = answers
        self.requests = 0
        self.failure = failure or httpx.ConnectError("provider unreachable")

    def encode(self, texts: list[str]) -> np.ndarray:
        self.requests += 1
        if self.requests > self.answers:
            raise self.failure
        return super().encode(texts)


def _published(tmp_path: Path, size: int = _CORPUS) -> Settings:
    """A committed, embedded corpus that needs no older migration."""
    settings = _corpus(tmp_path, size)
    history = settings.lovverk_repo_path / "lover" / "history"
    history.mkdir(parents=True, exist_ok=True)
    (history / ".keep").write_text("", encoding="utf-8")
    _git(settings.lovverk_repo_path, "add", "-A")
    _git(settings.lovverk_repo_path, "commit", "-q", "-m", "history")
    return settings


def _docs(amended: set[int], size: int = _CORPUS) -> list:
    return [_doc(i, _AMENDED) if i in amended else _doc(i) for i in range(size)]


def _records(settings: Settings) -> dict[str, ManifestRecord]:
    return read_manifest(settings.lovverk_repo_path / "manifest.json").documents


def _at_head(settings: Settings, path: str) -> bytes:
    return subprocess.run(
        ["git", "show", f"HEAD:{path}"],
        cwd=settings.lovverk_repo_path,
        check=True,
        capture_output=True,
    ).stdout


def _subjects(settings: Settings) -> list[str]:
    log = subprocess.run(
        ["git", "log", "--format=%s"],
        cwd=settings.lovverk_repo_path,
        check=True,
        capture_output=True,
        text=True,
    )
    return log.stdout.splitlines()


def _new_renderer(monkeypatch: pytest.MonkeyPatch, change: Callable[[str], str]) -> None:
    """A later renderer version whose output differs, over unchanged XML."""
    real = orchestrator_module.render_full_document
    monkeypatch.setattr(
        orchestrator_module, "render_full_document", lambda *args: change(real(*args))
    )
    monkeypatch.setattr(
        orchestrator_module, "RENDERER_VERSION", orchestrator_module.RENDERER_VERSION + 1
    )


def test_a_cost_refusal_holds_back_the_vectors_and_not_the_law(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _published(tmp_path).model_copy(update={"reembed_guard_max_tokens": 1})
    before = _records(settings)["lov-0"]
    sidecar = _at_head(settings, "lover/embeddings/lov-0.bin")
    embedder = _CountingEmbedder()
    _live_migrations(monkeypatch, _docs({0}), embedder)

    report = run_sync(settings)

    assert report.changed_count == 1
    assert report.waiting_vectors.documents == 1
    assert "token workload" in str(report.waiting_vectors.reason)
    assert embedder.texts == 0
    assert b"Amended" in _at_head(settings, "lover/lov-0.md")
    assert _state(settings.lovverk_repo_path)[1] == ""
    record = _records(settings)["lov-0"]
    assert record.xml_hash != before.xml_hash
    assert record.embedding_hash is None
    # The older sidecar is still there and still says what it is (ADR-0006 §5).
    assert _at_head(settings, "lover/embeddings/lov-0.bin") == sidecar
    assert record.embedding_space_id == before.embedding_space_id
    assert record.embedding_input_hash == before.embedding_input_hash
    assert record.embedding_sidecar_sha256 == before.embedding_sidecar_sha256


def test_a_new_renderer_reaches_every_document_although_the_guard_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every file changes and no source does: the corpus is healed, no change of law recorded."""
    settings = _published(tmp_path)
    embedder = _CountingEmbedder()
    _live_migrations(monkeypatch, _docs(set()), embedder)
    _new_renderer(monkeypatch, lambda text: text.replace("Body.", "Body^."))

    report = run_sync(settings)

    assert (report.changed_count, report.rerendered_count) == (0, _CORPUS)
    assert report.waiting_vectors.documents == _CORPUS
    assert "document fraction" in str(report.waiting_vectors.reason)
    assert embedder.texts == 0
    assert b"Body^." in _at_head(settings, "lover/lov-99.md")
    assert any(subject.startswith("migration: re-render 100") for subject in _subjects(settings))


@pytest.mark.parametrize("later_renderer", [False, True])
def test_a_wave_of_new_law_is_published(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, later_renderer: bool
) -> None:
    """On 20 June 2026 one law in six changed in one night, over the vectors' limit of 2 %."""
    settings = _published(tmp_path)
    embedder = _CountingEmbedder()
    _live_migrations(monkeypatch, _docs(set(range(33))), embedder)
    if later_renderer:
        _new_renderer(monkeypatch, lambda text: text.replace("Body.", "Body^."))

    report = run_sync(settings)

    assert (report.changed_count, embedder.texts) == (33, 0)
    assert report.waiting_vectors.documents == (_CORPUS if later_renderer else 33)
    assert b"Amended" in _at_head(settings, "lover/lov-32.md")


def _reformatted(count: int) -> list:
    """``count`` laws whose source changed and whose words did not."""
    docs = _docs(set())
    return [replace(d, xml_hash="b" * 64) if i < count else d for i, d in enumerate(docs)]


@pytest.mark.parametrize("vectors", ["bought", "too many", "no tokenizer", "no key"])
@pytest.mark.parametrize("later_renderer", [False, True])
@pytest.mark.parametrize(
    ("docs", "said"),
    [
        (_docs(set(range(34))), "34 changed document.* have other words in the text"),
        (_reformatted(3), "3 changed document.* kept the words of their text and their ministry"),
    ],
    ids=["a third has new words", "a few keep their words"],
)
def test_a_change_of_the_source_format_stops_the_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    docs: list,
    said: str,
    later_renderer: bool,
    vectors: str,
) -> None:
    """Whether the vectors could be bought says nothing about what the source did."""
    limit = 1 if vectors == "too many" else 10**9
    settings = _published(tmp_path).model_copy(
        update={"reembed_guard_max_fraction": 1.0, "reembed_guard_max_tokens": limit}
    )
    before = _state(settings.lovverk_repo_path)
    embedder = _CountingEmbedder()
    _live_migrations(monkeypatch, docs, embedder)
    if vectors in ("no tokenizer", "no key"):
        load = _no_tokenizer if vectors == "no tokenizer" else (lambda _settings: None)
        monkeypatch.setattr(orchestrator_module, "_load_embedder", load)
    if later_renderer:
        _new_renderer(monkeypatch, lambda text: text.replace("Body.", "Body^."))

    with pytest.raises(MassReembedError, match=said):
        run_sync(settings)

    assert embedder.texts == 0
    assert _state(settings.lovverk_repo_path) == before


def test_two_laws_that_keep_their_words_go_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Some do on many nights; the vectors they have are the vectors of their text."""
    settings = _published(tmp_path)
    embedder = _CountingEmbedder()
    _live_migrations(monkeypatch, _reformatted(2), embedder)

    report = run_sync(settings)

    assert (report.changed_count, embedder.texts) == (2, 0)
    assert report.waiting_vectors == WaitingVectors()


@pytest.mark.parametrize(
    ("failure", "requests"),
    [
        (httpx.ConnectError("provider unreachable"), 3),
        (
            httpx.HTTPStatusError(
                "429", request=httpx.Request("POST", "https://x"), response=httpx.Response(429)
            ),
            2,
        ),
    ],
    ids=["unreachable", "refused"],
)
def test_a_failing_service_costs_no_law(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: Exception, requests: int
) -> None:
    """The third act may be reached when the second was not. An account that is refused
    for one act is refused for all."""
    settings = _published(tmp_path).model_copy(update={"reembed_guard_max_fraction": 0.5})
    embedder = _FailingEmbedder(answers=1, failure=failure)
    _live_migrations(monkeypatch, _docs({0, 1, 2}), embedder)

    report = run_sync(settings)

    assert embedder.requests == requests
    assert (report.changed_count, report.waiting_vectors.documents) == (3, 2)
    assert type(failure).__name__ in str(report.waiting_vectors.reason)
    records = _records(settings)
    assert records["lov-0"].embedding_hash == records["lov-0"].xml_hash
    assert [records[f"lov-{i}"].embedding_hash for i in (1, 2)] == [None, None]
    assert all(b"Amended" in _at_head(settings, f"lover/lov-{i}.md") for i in range(3))
    assert _state(settings.lovverk_repo_path)[1] == ""


def test_an_adapter_that_cannot_start_holds_back_no_law(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its tokenizer is downloaded on first use, and that ended the run before any text."""
    settings = _published(tmp_path)
    _live_migrations(monkeypatch, _docs({0}), _CountingEmbedder())
    monkeypatch.setattr(orchestrator_module, "_load_embedder", _no_tokenizer)

    report = run_sync(settings)

    assert (report.changed_count, report.waiting_vectors.documents) == (1, 1)
    assert report.waiting_vectors.reason == (
        "EmbeddingUnavailableError: the tokenizer vocabulary could not be loaded"
    )
    record = _records(settings)["lov-0"]
    assert record.embedding_hash is None
    assert record.embedding_input_hash is not None, "the older sidecar lost its identity"
    monkeypatch.setattr(orchestrator_module, "_load_embedder", lambda _s: _CountingEmbedder())
    assert run_sync(settings).waiting_vectors == WaitingVectors()


@pytest.mark.parametrize(("largest_share", "requests"), [(0.02, 0), (0.5, 1)])
def test_what_costs_nothing_is_made_on_a_night_when_nothing_can_be_bought(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, largest_share: float, requests: int
) -> None:
    """A law that keeps its words, or only moves, keeps its vectors when others wait for theirs."""
    settings = _published(tmp_path).model_copy(update={"reembed_guard_max_fraction": largest_share})
    docs = [
        _doc(0, _AMENDED),
        replace(_doc(1), xml_hash="b" * 64),
        orchestrator_module._with_slug(_doc(2), "lov-2-ny"),
        *_docs(set())[3:],
    ]
    embedder = _FailingEmbedder(answers=0)
    _live_migrations(monkeypatch, docs, embedder)

    report = run_sync(settings)

    assert (embedder.requests, report.waiting_vectors.documents) == (requests, 1)
    records = _records(settings)
    waits = [i for i in range(3) if records[f"lov-{i}"].embedding_hash is None]
    assert waits == [0]
    assert _at_head(settings, "lover/embeddings/lov-2-ny.bin")
    audit = audit_published_corpus(settings.lovverk_repo_path, RENDERER_VERSION)
    assert audit.integrity_findings == ()


def test_a_new_law_is_published_without_a_sidecar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _published(tmp_path)
    _live_migrations(monkeypatch, _docs(set(), _CORPUS + 1), _FailingEmbedder(answers=0))

    report = run_sync(settings)

    assert (report.new_count, report.waiting_vectors.documents) == (1, 1)
    record = _records(settings)["lov-100"]
    assert (record.embedding_hash, record.embedding_space_id) == (None, None)
    assert _at_head(settings, "lover/lov-100.md")
    # The gate between the sync and the push names the gap and lets the law through.
    audit = audit_published_corpus(settings.lovverk_repo_path, RENDERER_VERSION)
    assert audit.integrity_findings == ()
    assert [(f.kind, f.doc_id) for f in audit.advisory_findings] == [
        ("waiting_embedding", "lov-100")
    ]


def test_a_law_that_also_moved_claims_no_sidecar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its older vectors lay at the older address and go with it."""
    settings = _published(tmp_path)
    moved = orchestrator_module._with_slug(_doc(0, _AMENDED), "lov-0-ny")
    docs = [moved, *_docs(set())[1:]]
    _live_migrations(monkeypatch, docs, _FailingEmbedder(answers=0))

    report = run_sync(settings)

    record = _records(settings)["lov-0"]
    stamps = record.model_dump(
        include={name for name in type(record).model_fields if "embed" in name}
    )
    assert (report.waiting_vectors.documents, record.slug) == (1, "lov-0-ny")
    assert set(stamps.values()) == {None}
    assert not (settings.lovverk_repo_path / "lover" / "embeddings" / "lov-0.bin").exists()
    assert _state(settings.lovverk_repo_path)[1] == ""
    audit = audit_published_corpus(settings.lovverk_repo_path, RENDERER_VERSION)
    assert audit.integrity_findings == ()


def test_the_next_run_makes_up_the_vectors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Recovery ends in the bytes an undisturbed run would have written."""
    held, straight = _published(tmp_path / "held"), _published(tmp_path / "straight")
    _live_migrations(monkeypatch, _docs({0}), _FailingEmbedder(answers=0))
    run_sync(held)
    _live_migrations(monkeypatch, _docs({0}), _CountingEmbedder())
    recovered = run_sync(held)
    run_sync(straight)

    assert (recovered.changed_count, recovered.waiting_vectors.documents) == (0, 0)
    assert recovered.waiting_vectors.reason is None
    path = "lover/embeddings/lov-0.bin"
    assert _at_head(held, path) == _at_head(straight, path)
    stamps = {"embedding_hash", "embedding_space_id", "embedding_input_hash"}
    kept, made = _records(held)["lov-0"], _records(straight)["lov-0"]
    assert kept.model_dump(include=stamps) == made.model_dump(include=stamps)


def test_a_refused_repair_does_not_stop_tonights_law(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _published(tmp_path)
    repo = settings.lovverk_repo_path
    for index in range(10, 20):
        (repo / "lover" / "embeddings" / f"lov-{index}.bin").unlink()
    _git(repo, "commit", "-qam", "ten sidecars lost")
    embedder = _CountingEmbedder()
    _live_migrations(monkeypatch, _docs({0}), embedder)

    report = run_sync(settings)

    assert report.changed_count == 1
    assert "10 document(s) selected for re-embedding" in str(report.waiting_vectors.reason)
    record = _records(settings)["lov-0"]
    assert record.embedding_hash == record.xml_hash
    assert embedder.texts == 1


def test_a_night_with_two_reasons_names_both(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One waits for the owner and the other passes by itself: the operator must see each."""
    settings = _published(tmp_path)
    repo = settings.lovverk_repo_path
    for index in range(10, 20):
        (repo / "lover" / "embeddings" / f"lov-{index}.bin").unlink()
    _git(repo, "commit", "-qam", "ten sidecars lost")
    _live_migrations(monkeypatch, _docs({0}), _FailingEmbedder(answers=0))

    reason = str(run_sync(settings).waiting_vectors.reason)

    assert "10 document(s) selected for re-embedding" in reason
    assert reason.endswith("ConnectError: the embedding service could not be reached for lov-0.")


def test_a_repair_that_breaks_off_keeps_what_was_paid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _published(tmp_path).model_copy(update={"reembed_guard_max_fraction": 0.5})
    repo = settings.lovverk_repo_path
    for index in range(3):
        (repo / "lover" / "embeddings" / f"lov-{index}.bin").unlink()
    _git(repo, "commit", "-qam", "three sidecars lost")
    embedder = _FailingEmbedder(answers=2)
    _live_migrations(monkeypatch, _docs(set()), embedder)

    report = run_sync(settings)

    assert embedder.requests == 3
    assert "ConnectError" in str(report.waiting_vectors.reason)
    assert _at_head(settings, "lover/embeddings/lov-1.bin")
    assert not (repo / "lover" / "embeddings" / "lov-2.bin").exists()
    assert _subjects(settings)[0] == "migration: backfill embeddings for 2 documents"
    assert _state(repo)[1] == ""


def test_a_run_that_bought_everything_reports_nothing_waiting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _published(tmp_path)
    _live_migrations(monkeypatch, _docs({0}), _CountingEmbedder())

    report = run_sync(settings)

    assert report.waiting_vectors == WaitingVectors()
