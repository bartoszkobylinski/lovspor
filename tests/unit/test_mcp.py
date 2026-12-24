"""Unit tests for lovspor.mcp.

Cover the CorpusReader business logic (filtering, sorting, lookups,
error paths) without exercising the MCP wire protocol — that belongs
to Anthropic's SDK and isn't ours to test. The build_server / FastMCP
glue is tested by constructing the server instance and verifying the
four expected tool names are registered.
"""

import asyncio
import inspect
import json
import os
import shlex
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from io import StringIO
from pathlib import Path

import numpy as np
import pytest
from httpx import Response
from mcp.server.auth.middleware.auth_context import auth_context_var, get_access_token
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from mcp.server.auth.provider import AccessToken
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from starlette.testclient import TestClient

import lovspor.mcp as mcp_module
from lovspor.access import (
    Credential,
    CredentialStore,
    Limits,
    hash_token,
    write_credential_file,
)
from lovspor.attestation import ProcessAttestation, RuntimeIdentity, compute_attestation
from lovspor.cross_references import KnownActs, reference_marks
from lovspor.embeddings import (
    LEGACY_SPACE_DESCRIPTOR,
    OpenAIEmbedder,
    esi_for_descriptor,
    write_embeddings,
)
from lovspor.embeddings.search import SearchHit
from lovspor.errors import (
    AmbiguousSlugError,
    ConfigError,
    CorpusStateError,
    EmbeddingUnavailableError,
    UnsupportedSidecarVersionError,
)
from lovspor.mcp import (
    _MAX_MARKER_TOLERANT_QUERY,
    _MAX_RESULT_LIMIT,
    _MCP_EMBED_MAX_RETRIES,
    _MCP_EMBED_TIMEOUT_SECONDS,
    _QUOTE_FOLD_TABLE,
    _SECTION_HEADING,
    _SNIPPET_CONTEXT_CHARS,
    _TABLE_ROW_SNIPPET_CHARS,
    CORPUS_SCOPE_NOTE,
    CorpusAmbiguousSectionError,
    CorpusNotFoundError,
    CorpusReader,
    HttpConfig,
    ParsedSection,
    SectionIndex,
    _add_health_routes,
    _bounded_limit,
    _build_embedder,
    _compute_match_owner_starts,
    _diff_section_maps,
    _extract_cross_references,
    _no_strong_match_notice,
    _normalize_for_quote_match,
    _offload_to_thread,
    _parse_sections,
    _record_summary,
    _resolve_dataset,
    _resolve_slug_in_window,
    _slug_token_in_citation,
    _snippet,
    _strip_frontmatter_and_h1,
    _subdir_for_dataset,
    _with_quota,
    build_server,
)
from lovspor.quota import QuotaEnforcer, QuotaExceededError
from lovspor.storage.manifest import Manifest, ManifestRecord, write_manifest
from lovspor.timetravel import RevisionNotFoundError, RevisionResult, ShallowHistoryError
from lovspor.usage_metrics import METRICS_TAG, ToolCall, UsageRecorder
from lovspor.workos_auth import CompositeVerifier

# The identity a stamped, corpus-compatible record and its query embedder
# share. Records seeded without it are Unknown/legacy and are refused.
LEGACY_SPACE_ID = esi_for_descriptor(LEGACY_SPACE_DESCRIPTOR)

_AUTHKIT_DOMAIN = "https://vigilant-beacon-78-staging.authkit.app"
_PUBLIC_URL = "https://lovspor.bartoszkobylinski.com/mcp"


def test_reader_initializes_mutable_caches_and_epoch(tmp_path: Path) -> None:
    _seed_corpus(tmp_path, {})
    reader = CorpusReader(tmp_path)

    assert reader._excluded_bins == {}
    assert reader._doc_bodies == {}
    assert reader._section_ids_cache == {}
    assert reader._epoch == 0


@pytest.mark.parametrize(
    "heading", ["§ ??? Uleselig", "[§ 2](lov/2016-05-27-14/§2). Regel", "14c. Forbud mot eksport"]
)
def test_snapshot_section_index_reports_complete_and_suspicious_headings(heading: str) -> None:
    complete = mcp_module._section_index_from_body("### § 1. Regel\n\nTekst.\n")
    incomplete = mcp_module._section_index_from_body(f"### § 1. Regel\n\nTekst.\n### {heading}\n")

    assert complete == SectionIndex(ids={"1"}, complete=True)
    assert "1" in incomplete.ids
    assert incomplete.complete is False


@pytest.mark.parametrize("heading", ["1. Innledning", "2-1. Formål", "14 c", "Vedlegg 2a. Skjema"])
def test_a_heading_that_is_no_section_leaves_the_index_complete(heading: str) -> None:
    index = mcp_module._section_index_from_body(f"### § 1. Regel\n\nTekst.\n### {heading}\n")

    assert index.complete is True


def test_slug_suggestions_pin_cutoff_and_three_result_cap() -> None:
    slugs = ["skatteloven", "skattelovena", "skattelovenb", "skattelovenc", "helt-ulik"]

    assert mcp_module._slug_suggestions_from(slugs, "SKATTELOVENX") == [
        "skatteloven",
        "skattelovenc",
        "skattelovenb",
    ]
    assert mcp_module._slug_suggestions_from(["abcdef"], "abcxyz") == []


def test_citation_hint_includes_boundary_length_token_and_caps_suggestions() -> None:
    boundary = "x" * mcp_module._MIN_SUGGESTION_TOKEN_CHARS
    slugs = [boundary + suffix for suffix in ("a", "b", "c", "d")]

    assert mcp_module._citation_hint_from(slugs, boundary) == (
        f"; did you mean {slugs[3]}, {slugs[2]}, {slugs[1]}? Use search_laws for canonical slugs"
    )


def test_citation_verdict_preserves_range_diagnostic_and_longest_slug() -> None:
    range_verdict = mcp_module._citation_verdict("skatteloven §§ 1-2", {"skatteloven"}, None)
    assert range_verdict["reason"] == (
        "range citations (§§) are not supported; cite a single § section instead"
    )

    calls: list[tuple[str, str]] = []

    def resolve(slug: str, section_id: str) -> tuple[str, dict[str, str], None]:
        calls.append((slug, section_id))
        return section_id, {"heading": "§ 1"}, None

    verdict = mcp_module._citation_verdict("mini-lov § 1", {"lov", "mini-lov"}, resolve)
    assert calls == [("mini-lov", "1")]
    assert verdict["slug"] == "mini-lov"


def test_resolve_cited_section_looks_up_only_the_numbers_it_is_given() -> None:
    looked_up: list[str] = []

    def missing(_slug: str, section_id: str) -> dict[str, object]:
        looked_up.append(section_id)
        raise CorpusNotFoundError(f"no {section_id}")

    resolve = mcp_module._resolve_cited_section_with
    assert resolve(missing, "testloven", "1 i") == ("1 i", None, "no 1 i")
    assert looked_up == ["1 i"]
    assert resolve(missing, "testloven", "1", "1 i") == ("1", None, "no 1")
    assert looked_up == ["1 i", "1", "1 i"]


def test_resolve_cited_section_stops_at_a_number_that_stands_twice() -> None:
    def twice(_slug: str, section_id: str) -> dict[str, object]:
        if section_id == "1":
            raise CorpusAmbiguousSectionError("two of them")
        return {"heading": f"§ {section_id}"}

    resolve = mcp_module._resolve_cited_section_with
    assert resolve(twice, "testloven", "1", "1 i") == ("1", None, "two of them")
    assert resolve(twice, "testloven", "1 i", "1") == ("1 i", {"heading": "§ 1 i"}, None)


def test_iter_search_docs_requires_current_owned_slug_and_body() -> None:
    current = _record(slug="current", title="Current")
    removed = _record(slug="removed", title="Removed", status="removed")
    duplicate = _record(slug="current", title="Duplicate")
    documents = {"owner": current, "removed": removed, "duplicate": duplicate}
    slug_index = {"current": ("owner", current), "removed": ("removed", removed)}
    looked_up: list[str] = []

    docs = list(
        mcp_module._iter_search_docs(
            documents,
            slug_index,
            lambda slug: looked_up.append(slug) or ("body" if slug == "current" else None),
        )
    )

    assert docs == [("owner", current, "body")]
    assert looked_up == ["current"]


def test_iter_search_docs_skips_a_foreign_claim_and_keeps_later_documents() -> None:
    """A record whose slug the index assigns to another document is skipped,
    not the end of the stream: every record-skipping branch in this module is
    one keystroke from dropping the rest of the corpus."""
    current = _record(slug="current", title="Current")
    duplicate = _record(slug="current", title="Duplicate")
    later = _record(slug="later", title="Later")
    documents = {"duplicate": duplicate, "owner": current, "after": later}
    slug_index = {"current": ("owner", current), "later": ("after", later)}

    docs = list(mcp_module._iter_search_docs(documents, slug_index, lambda slug: f"{slug}-body"))

    assert docs == [("owner", current, "current-body"), ("after", later, "later-body")]


def test_a_reader_without_an_embedder_has_no_paid_query_path(tmp_path: Path) -> None:
    """The spend hook attaches to `_query_embedder`; without an embedder there
    must be nothing to attach to, or a keyless server would build a query
    embedder around None and fail on the first paid request instead of at
    `semantic_search`'s own refusal."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="one", title="One")})

    assert CorpusReader(tmp_path)._query_embedder is None


def test_parse_recorded_at_accepts_today_in_utc() -> None:
    today = datetime.now(UTC).date()
    assert mcp_module._parse_recorded_at(today.isoformat()) == today


class _FlushSpy(StringIO):
    """In-memory stderr that records the observable ``print(..., flush=True)`` call."""

    def __init__(self) -> None:
        super().__init__()
        self.flush_calls = 0

    def flush(self) -> None:
        self.flush_calls += 1
        super().flush()


def _record(
    *,
    slug: str,
    title: str,
    source_dataset: str = "gjeldende-lover",
    status: str = "current",
    last_changed: str | None = None,
    total_changes: int | None = None,
    eu_basis: list[str] | None = None,
    embedding_space_id: str | None = LEGACY_SPACE_ID,
) -> ManifestRecord:
    subdir = "lover" if source_dataset == "gjeldende-lover" else "forskrifter"
    return ManifestRecord(
        doc_type="lov" if source_dataset == "gjeldende-lover" else "forskrift",
        xml_hash="a" * 64,
        markdown_path=f"{subdir}/{slug}.md",
        source_dataset=source_dataset,
        last_seen=datetime(2026, 4, 27, tzinfo=UTC),
        status=status,  # type: ignore[arg-type]
        slug=slug,
        title=title,
        last_changed=last_changed,
        total_changes=total_changes,
        eu_basis=eu_basis,
        # As the sync stamps it: vectors of the text the record describes.
        embedding_hash="a" * 64 if embedding_space_id else None,
        embedding_space=LEGACY_SPACE_DESCRIPTOR if embedding_space_id else None,
        embedding_space_id=embedding_space_id,
    )


def _seed_corpus(
    root: Path,
    records: dict[str, ManifestRecord],
    *,
    write_files: bool = True,
    write_history_for: list[str] | None = None,
    generated_at: datetime | None = None,
    body_for: dict[str, str] | None = None,
) -> None:
    root.mkdir(parents=True, exist_ok=True)
    write_manifest(
        Manifest(
            generated_at=generated_at or datetime.now(UTC),
            documents=records,
        ),
        root / "manifest.json",
    )
    if write_files:
        for doc_id, record in records.items():
            doc_path = root / record.markdown_path
            doc_path.parent.mkdir(parents=True, exist_ok=True)
            custom_body = (body_for or {}).get(record.slug or "")
            body = custom_body if custom_body is not None else f"# {record.title}\n"
            doc_path.write_text(
                f"---\nid: {doc_id}\ntitle: {record.title}\n---\n\n{body}",
                encoding="utf-8",
            )
    if write_history_for:
        for slug in write_history_for:
            record = next(r for r in records.values() if r.slug == slug)
            subdir = "lover" if record.source_dataset == "gjeldende-lover" else "forskrifter"
            history_dir = root / subdir / "history"
            history_dir.mkdir(parents=True, exist_ok=True)
            (history_dir / f"{slug}.json").write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "slug": slug,
                        "doc_id": "nl-x",
                        "events": [
                            {
                                "date": "2026-04-27",
                                "commit": "abc1234",
                                "type": "added",
                                "subject": f"add(lov): {slug}",
                            },
                        ],
                    },
                ),
                encoding="utf-8",
            )


class _FakeEmbedder:
    """Stands in for the production adapter, so it claims the production space.

    ``space_id`` is not decoration here: CorpusReader refuses to search when
    the embedder's space is not the one the corpus was built in, and an
    adapter that declares no space is treated as unknown — which is refused
    too. A fake that omitted it would exercise the refusal path in every test
    that means to exercise search.
    """

    def __init__(self, vector: list[float], space_id: str = LEGACY_SPACE_ID) -> None:
        self.vector = np.asarray(vector, dtype=np.float32)
        self.queries: list[str] = []
        self._space_id = space_id

    def encode(self, texts: list[str]) -> np.ndarray:
        self.queries.extend(texts)
        return np.asarray([self.vector for _ in texts], dtype=np.float32)

    def get_dimension(self) -> int:
        return int(self.vector.shape[0])

    @property
    def space_id(self) -> str:
        return self._space_id


def test_mcp_low_level_helpers_have_stable_public_contracts() -> None:
    record = _record(
        slug="skatteloven-sktl",
        title="Skatteloven",
        last_changed="2026-04-27",
        total_changes=3,
    )

    assert _slug_token_in_citation(
        "skatteloven-sktl",
        "presskatteloven-sktl og skatteloven-sktl.",
    )
    assert not _slug_token_in_citation("skatteloven-sktl", "skatteloven-sktlx")
    assert (
        _resolve_slug_in_window(
            "jf. kort-lov og lang-lov-med-navn § 1",
            "kort-lov",
            {"kort-lov", "lang-lov-med-navn"},
        )
        == "lang-lov-med-navn"
    )
    assert _normalize_for_quote_match("  Dette\nER\tTekst  ") == "dette er tekst"
    assert _record_summary("nl-1", record) == {
        "slug": "skatteloven-sktl",
        "doc_id": "nl-1",
        "title": "Skatteloven",
        "dataset": "lover",
        "last_changed": "2026-04-27",
        "total_changes": 3,
    }
    assert _subdir_for_dataset("gjeldende-sentrale-forskrifter") == "forskrifter"
    assert _resolve_dataset("lover") == "gjeldende-lover"
    assert _resolve_dataset("gjeldende-sentrale-forskrifter") == ("gjeldende-sentrale-forskrifter")
    with pytest.raises(CorpusNotFoundError, match="unknown source_dataset"):
        _subdir_for_dataset("bogus")
    with pytest.raises(CorpusNotFoundError, match="use one of: lover, forskrifter"):
        _resolve_dataset("bogus")


def test_strip_frontmatter_h1_and_snippet_boundaries_are_stable() -> None:
    rendered = (
        "---\ntitle: Skatteloven\n---\n\n# Skatteloven\n\n## Kapittel 1\n### § 1. Start\nBody text."
    )
    assert _strip_frontmatter_and_h1(rendered) == ("## Kapittel 1\n### § 1. Start\nBody text.")
    assert _strip_frontmatter_and_h1("plain text") == "plain text"

    body = "a" * 60 + "TARGET" + "b" * 60
    snippet = _snippet(body, 60, len("TARGET"))
    assert snippet == "..." + ("a" * 50) + "TARGET" + ("b" * 50) + "..."


def test_strip_frontmatter_and_h1_cut_boundaries_leak_nothing() -> None:
    """Every offset in the cut is one character away from leaking metadata
    into the body, which is exactly the body-only contract violation Codex
    caught on the original search_body PR. The shapes below are the ones the
    happy-path document above cannot distinguish."""
    # Closing delimiter on the line right after the opening one (frontmatter
    # with no fields): the search for it starts inside the block, so starting
    # one character later would leave both delimiters in the body.
    assert _strip_frontmatter_and_h1("---\n\n---\nKroppstekst.") == "Kroppstekst."

    # H1 with no blank line after it: the cut lands on the newline that ends
    # the title, not on the first character of the body.
    assert (
        _strip_frontmatter_and_h1("---\ntitle: T\n---\n# Lov om test\nFørste linje.")
        == "Første linje."
    )

    # Newlines are the only thing stripped — a body opening on any other
    # character keeps it, on both the frontmatter and the H1 path.
    assert _strip_frontmatter_and_h1("---\ntitle: T\n---\n\nX-stråling omfattes.") == (
        "X-stråling omfattes."
    )
    assert _strip_frontmatter_and_h1("---\ntitle: T\n---\n\n# Lov\n\nX-stråling omfattes.") == (
        "X-stråling omfattes."
    )


def test_corpus_reader_constructor_and_safe_join_errors_are_specific(tmp_path: Path) -> None:
    missing = tmp_path / "missing"
    with pytest.raises(CorpusNotFoundError) as exc_info:
        CorpusReader(tmp_path / "missing")
    assert str(exc_info.value) == f"corpus path does not exist: {missing}"

    tmp_path.mkdir(exist_ok=True)
    with pytest.raises(CorpusNotFoundError) as exc_info:
        CorpusReader(tmp_path)
    assert str(exc_info.value) == f"corpus path is missing manifest.json: {tmp_path}"

    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
    )
    reader = CorpusReader(tmp_path)
    with pytest.raises(CorpusNotFoundError) as escape_info:
        reader._safe_join("..", "outside.md")
    # Whole string, not a substring: the path-escape refusal is a security
    # message and both its wording and the '/' that rebuilds the offending
    # path are load-bearing.
    assert str(escape_info.value) == "path '../outside.md' escapes corpus root"


def test_build_embedder_reads_supported_env_names_and_warns_when_absent(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    created: list[str] = []

    class FakeOpenAIEmbedder:
        def __init__(self, api_key: str, **_kwargs: object) -> None:
            created.append(api_key)

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_APIKEY", raising=False)
    monkeypatch.delenv("LOVSPOR_EMBEDDING_API_KEY", raising=False)
    # Patched where the adapter is defined, not on lovspor.mcp: the MCP module
    # no longer constructs a provider itself, it asks the factory for one.
    monkeypatch.setattr("lovspor.embeddings.model.OpenAIEmbedder", FakeOpenAIEmbedder)

    assert _build_embedder() is None
    # Whole string: this is the operator's only signal that one of the twenty-one
    # tools is silently unavailable, and the remediation is the point of it.
    assert capsys.readouterr().err == (
        "lovspor mcp: OPENAI_API_KEY not set; semantic_search will be disabled "
        "but the other twenty tools work normally. Set OPENAI_API_KEY "
        "and restart to enable semantic search.\n"
    )

    monkeypatch.setenv("OPENAI_APIKEY", "sk-compact")
    assert _build_embedder().__class__ is FakeOpenAIEmbedder
    assert created == ["sk-compact"]


def test_build_embedder_flushes_the_missing_key_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The warning must reach a block-buffered stderr immediately.

    This needs no subprocess: ``print(..., flush=True)`` calls the stream's
    observable ``flush`` method. A ``flush=False`` mutant must fail here.
    """
    stderr = _FlushSpy()
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_APIKEY", raising=False)
    monkeypatch.delenv("LOVSPOR_EMBEDDING_API_KEY", raising=False)
    monkeypatch.setattr(mcp_module.sys, "stderr", stderr)

    assert _build_embedder() is None

    assert stderr.flush_calls == 1


@pytest.mark.parametrize("error", [ConfigError, EmbeddingUnavailableError])
def test_build_embedder_reports_and_flushes_invalid_configuration(
    monkeypatch: pytest.MonkeyPatch, error: type[Exception]
) -> None:
    """Configuration errors use the same immediate operator warning contract.

    So does an adapter whose tokenizer cannot be downloaded: twenty tools need none.
    """
    stderr = _FlushSpy()

    def invalid_config():  # type: ignore[no-untyped-def]
        raise error("bad provider")

    monkeypatch.setattr(mcp_module.EmbeddingConfig, "from_env", invalid_config)
    monkeypatch.setattr(mcp_module.sys, "stderr", stderr)

    assert _build_embedder() is None
    assert stderr.getvalue() == (
        "lovspor mcp: embedding provider not configured: bad provider "
        "semantic_search will be disabled; the other twenty tools work normally.\n"
    )
    assert stderr.flush_calls == 1


def test_build_embedder_uses_tight_interactive_timeout_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The MCP server is single-threaded stdio: a hung OpenAI request blocks
    every tool for the session. The embedder it builds must carry an
    interactive timeout/retry budget, not the engine's 180s x 3 batch
    defaults (~9 min worst case) that _build_embedder used to inherit."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")

    embedder = _build_embedder()

    assert isinstance(embedder, OpenAIEmbedder)
    assert embedder._timeout_seconds == _MCP_EMBED_TIMEOUT_SECONDS
    assert embedder._max_retries == _MCP_EMBED_MAX_RETRIES
    # Strictly tighter than the batch defaults it previously inherited.
    assert embedder._timeout_seconds < 180.0
    assert embedder._max_retries < 3


def test_at_head_state_installs_callable_live_namespace_providers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pinned HEAD maps no name of today and reads the live slug namespace."""
    reader = object.__new__(CorpusReader)
    ref = mcp_module.CorpusStateRef(
        sha="a" * 40,
        commit_date=datetime(2026, 9, 2, tzinfo=UTC),
    )
    data = object()
    monkeypatch.setattr(reader, "_head_ref", lambda: ref)
    monkeypatch.setattr(reader, "_state_data", lambda actual: data)
    monkeypatch.setattr(reader, "_load_slug_index", lambda: ["a", "b"])

    state = reader.at_head_state()

    assert state._data is data
    assert state._record_of_todays_act("anything") is None
    assert state._today() == ["a", "b"]


def _hammer_cold_cache(
    trigger: Callable[[], object],
    *,
    workers: int = 8,
) -> None:
    """Fire ``trigger`` from ``workers`` threads that all start together.

    A barrier releases every thread at once so they hit a cold cache
    simultaneously; the seam under test sleeps briefly while building,
    which guarantees every caller clears the ``is None`` check before the
    first one populates the cache. ``future.result()`` re-raises any
    worker exception in the main thread.
    """
    barrier = threading.Barrier(workers)

    def worker() -> None:
        barrier.wait(timeout=5)
        trigger()

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(worker) for _ in range(workers)]
        for future in futures:
            future.result()


def test_concurrent_cold_manifest_load_builds_once(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    reader = CorpusReader(tmp_path)
    builds: list[int] = []
    real_read_manifest = mcp_module.read_manifest

    def slow_counting(path: Path) -> Manifest:
        builds.append(1)
        time.sleep(0.05)
        return real_read_manifest(path)

    monkeypatch.setattr(mcp_module, "read_manifest", slow_counting)

    _hammer_cold_cache(lambda: reader.get_law("skatteloven"))

    assert builds == [1]  # one build under concurrency, not one per racing thread


def test_concurrent_cold_body_index_builds_once(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={"skatteloven": "## Kapittel 1\n### § 1. Start\nbody text"},
    )
    reader = CorpusReader(tmp_path)
    strips: list[int] = []
    real_strip = mcp_module._strip_frontmatter_and_h1

    def slow_counting(text: str) -> str:
        strips.append(1)
        time.sleep(0.05)
        return real_strip(text)

    monkeypatch.setattr(mcp_module, "_strip_frontmatter_and_h1", slow_counting)

    _hammer_cold_cache(lambda: reader.search_body("body"))

    # One current doc => the 45 MB body index strips exactly once per build;
    # a lock-free double build strips once per racing thread instead.
    assert strips == [1]


def _write_embedding_file(
    root: Path,
    dataset_subdir: str,
    slug: str,
    sections: list[tuple[str, list[int]]],
    *,
    scale: float = 1.0,
    esi: str | None = None,
) -> None:
    write_embeddings(
        root / dataset_subdir / "embeddings" / f"{slug}.bin",
        [(section_id, np.asarray(vector, dtype=np.int8)) for section_id, vector in sections],
        scale=scale,
        dim=len(sections[0][1]) if sections else 3,
        embedding_space_id=esi,
    )


# ---------- CorpusReader construction ----------


def test_reader_raises_when_corpus_path_missing(tmp_path: Path) -> None:
    with pytest.raises(CorpusNotFoundError, match="does not exist"):
        CorpusReader(tmp_path / "nope")


def test_reader_raises_when_manifest_missing(tmp_path: Path) -> None:
    tmp_path.mkdir(exist_ok=True)
    with pytest.raises(CorpusNotFoundError, match=r"missing manifest\.json"):
        CorpusReader(tmp_path)


def test_reader_loads_manifest_lazily(tmp_path: Path) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})
    reader = CorpusReader(tmp_path)
    assert "nl-1" in reader.manifest.documents
    # second access uses cached value (no exception when manifest file removed)
    (tmp_path / "manifest.json").unlink()
    assert "nl-1" in reader.manifest.documents


# ---------- get_law ----------


def test_slug_lookups_use_cached_index(tmp_path: Path) -> None:
    """Point lookups resolve through a slug index built once from the
    manifest, not a per-call linear scan over every record."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    reader = CorpusReader(tmp_path)
    assert "# Skatteloven" in reader.get_law("skatteloven")

    # Mutating the manifest after the first lookup must not affect
    # resolution: the index is pinned for the reader's lifetime, the
    # same contract as the cached manifest itself.
    reader.manifest.documents.clear()
    assert "# Skatteloven" in reader.get_law("skatteloven")


def test_duplicate_slug_lookup_raises_ambiguous_slug_error(tmp_path: Path) -> None:
    """Issue #243: two current records sharing a slug (the real corpus has
    one — ``bergverksordning-for-svalbard`` is both a lov and a forskrift).
    First-wins silently made one document unreachable; the owner's decision
    is to name both candidates and pick neither."""
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="dupe", title="First", eu_basis=["32016R0679"]),
            "nl-2": _record(
                slug="dupe", title="Second", source_dataset="gjeldende-sentrale-forskrifter"
            ),
            "nl-3": _record(slug="unique", title="Unique"),
        },
    )
    reader = CorpusReader(tmp_path)
    expected = (
        "slug 'dupe' names 2 current documents: nl-1 (lov), nl-2 (forskrift); "
        "no tool accepts a doc_id yet, so none of them can be fetched by slug — "
        "search_laws lists them all with their doc_id and dataset"
    )
    with pytest.raises(AmbiguousSlugError) as excinfo:
        reader.get_law("dupe")
    assert str(excinfo.value) == expected
    assert isinstance(excinfo.value, CorpusNotFoundError)
    with pytest.raises(AmbiguousSlugError, match="nl-1 \\(lov\\), nl-2 \\(forskrift\\)"):
        reader.get_eu_basis("dupe")
    with pytest.raises(AmbiguousSlugError, match="names 2 current documents"):
        reader.get_section("dupe", "1-1")
    assert "# Unique" in reader.get_law("unique")
    with pytest.raises(
        CorpusNotFoundError, match="no current law with slug 'gone'; use search_laws"
    ):
        reader.get_law("gone")


def test_slug_index_keeps_ambiguous_candidates_out_of_the_unique_map(tmp_path: Path) -> None:
    """The unique map keeps its ``slug -> (doc_id, record)`` shape for every
    consumer that iterates it; the collision is recorded beside it, in
    manifest order, and a removed record never claims a slug."""
    first = _record(slug="dupe", title="First")
    second = _record(slug="dupe", title="Second")
    _seed_corpus(
        tmp_path,
        {
            "nl-1": first,
            "nl-2": second,
            "nl-3": _record(slug="dupe", title="Gone", status="removed"),
            "nl-4": _record(slug="unique", title="Unique"),
        },
    )
    index = CorpusReader(tmp_path)._load_slug_index()
    assert set(index) == {"unique"}
    assert index.ambiguous == {"dupe": [("nl-1", first), ("nl-2", second)]}


def test_search_laws_exposes_every_ambiguous_slug_candidate(tmp_path: Path) -> None:
    """The ambiguity error's recovery instruction is actionable: metadata
    search returns every claimant with the fields that distinguish them."""
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="dupe", title="Dupe lov"),
            "nl-2": _record(
                slug="dupe",
                title="Dupe forskrift",
                source_dataset="gjeldende-sentrale-forskrifter",
            ),
        },
        write_files=False,
    )

    rows = CorpusReader(tmp_path).search_laws("dupe")

    assert [(row["doc_id"], row["dataset"]) for row in rows] == [
        ("nl-1", "lover"),
        ("nl-2", "forskrifter"),
    ]


def test_duplicate_slug_stays_ambiguous_after_search_body(tmp_path: Path) -> None:
    """Codex PR #62 round 1 found point lookups flipping between the two
    records once ``search_body`` loaded its body index. Under #243 the slug
    is ambiguous before and after that load, and the body index — built from
    the same slug index — carries no body for it, so ``search_body`` neither
    crashes nor reports one record's text under the shared slug."""
    first = _record(slug="dupe", title="First")
    second = _record(slug="dupe", title="Second").model_copy(
        update={"markdown_path": "lover/dupe-second.md"},
    )
    _seed_corpus(tmp_path, {"nl-1": first, "nl-2": second}, write_files=False)
    (tmp_path / "lover").mkdir(parents=True, exist_ok=True)
    (tmp_path / "lover" / "dupe.md").write_text(
        "---\nid: x\ntitle: First\n---\n\n## Kapittel 1.\n\n### § 1-1. F\n\nFirst body.\n",
        encoding="utf-8",
    )
    (tmp_path / "lover" / "dupe-second.md").write_text(
        "---\nid: x\ntitle: Second\n---\n\n## Kapittel 9.\n\n### § 9-9. S\n\nSecond body.\n",
        encoding="utf-8",
    )
    reader = CorpusReader(tmp_path)

    with pytest.raises(AmbiguousSlugError):
        reader.get_section("dupe", "1-1")
    assert reader.search_body("First body") == []
    assert reader.search_body("Second body") == []
    with pytest.raises(AmbiguousSlugError):
        reader.get_section("dupe", "1-1")
    verdict = reader.verify_quote("dupe", "1-1", "First body.")
    assert verdict["verified"] is False
    assert "names 2 current documents: nl-1 (lov), nl-2 (lov)" in verdict["reason"]


def test_get_law_returns_file_content(tmp_path: Path) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    out = CorpusReader(tmp_path).get_law("skatteloven")
    assert "# Skatteloven" in out


def test_get_law_raises_for_unknown_slug(tmp_path: Path) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})
    with pytest.raises(CorpusNotFoundError, match="no current law"):
        CorpusReader(tmp_path).get_law("does-not-exist")


def test_get_law_unknown_slug_suggests_closest_match(tmp_path: Path) -> None:
    """A near-miss that is not a short name ('skattelov') stays unknown;
    the error must offer the near-miss so the AI recovers in one step
    instead of a search_laws round trip."""
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="skatteloven-sktl", title="Skatteloven"),
            "nl-2": _record(slug="husleieloven", title="Husleieloven"),
        },
    )
    with pytest.raises(CorpusNotFoundError) as exc_info:
        CorpusReader(tmp_path).get_law("skattelov")

    message = str(exc_info.value)
    assert "skatteloven-sktl" in message
    assert "did you mean" in message


def test_get_law_unknown_slug_without_near_miss_omits_suggestions(tmp_path: Path) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="husleieloven", title="Husleieloven")})
    with pytest.raises(CorpusNotFoundError) as exc_info:
        CorpusReader(tmp_path).get_law("zzz-qqq-vvv")

    message = str(exc_info.value)
    assert "did you mean" not in message
    assert "search_laws" in message


def test_citation_suggestion_hint_pins_its_exact_wording(tmp_path: Path) -> None:
    # The near-miss hint is the AI's one-step recovery from a colloquial slug;
    # its wording is a contract, not decoration. Substring tests let the phrase
    # around "did you mean" mutate freely (5 survivors) — pin it whole.
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven-sktl", title="Skatteloven")})
    reader = CorpusReader(tmp_path)

    assert reader._citation_suggestion_hint("skatteloven") == (
        "; did you mean skatteloven-sktl? Use search_laws for canonical slugs"
    )
    # No near miss -> empty string, so token-less citations keep their pinned
    # exact-reason error intact.
    assert reader._citation_suggestion_hint("zzz-qqq-vvv") == ""


def test_validate_citation_unmatched_slug_suggests_canonical_form(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven-sktl", title="Skatteloven")},
    )
    out = CorpusReader(tmp_path).validate_citation("§ 5-12 skattelov")

    assert out["valid"] is False
    assert "skatteloven-sktl" in (out["reason"] or "")


def test_get_law_skips_tombstoned_records(tmp_path: Path) -> None:
    """A removed law is not retrievable via get_law — its file is gone."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="gone", title="Gone", status="removed")},
        write_files=False,
    )
    with pytest.raises(CorpusNotFoundError) as excinfo:
        CorpusReader(tmp_path).get_law("gone")
    # Whole string: the recovery routes are the point of this error, and with no
    # near-miss slug the "did you mean" hint must be absent entirely.
    assert str(excinfo.value) == (
        "no current law with slug 'gone'; use search_laws or list_recent_changes to discover slugs"
    )


def test_get_law_raises_when_manifest_references_missing_file(tmp_path: Path) -> None:
    """Corpus drift: manifest says file exists but disk doesn't have it."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        write_files=False,
    )
    with pytest.raises(CorpusNotFoundError) as exc_info:
        CorpusReader(tmp_path).get_law("x")
    assert str(exc_info.value) == (
        "manifest references 'lover/x.md' but file is missing; "
        "run 'git pull' in the corpus to refresh"
    )


def test_get_law_refuses_path_escape_via_markdown_path(tmp_path: Path) -> None:
    """HIGH security regression. A manifest with markdown_path
    containing ``..`` would otherwise let CorpusReader serve files
    from outside the corpus root via the MCP wire (e.g. SSH keys,
    secrets, anything readable by the server process)."""
    secret = tmp_path / "secret.txt"
    secret.write_text("you should not see this", encoding="utf-8")
    corpus = tmp_path / "corpus"
    _seed_corpus(corpus, {"nl-1": _record(slug="evil", title="E")}, write_files=False)
    bad = json.loads((corpus / "manifest.json").read_text(encoding="utf-8"))
    bad["documents"]["nl-1"]["markdown_path"] = "../secret.txt"
    (corpus / "manifest.json").write_text(json.dumps(bad), encoding="utf-8")

    with pytest.raises(CorpusNotFoundError, match="escapes corpus root"):
        CorpusReader(corpus).get_law("evil")


def test_get_law_history_refuses_path_escape_via_slug(tmp_path: Path) -> None:
    """Same defense for the history file lookup. A malicious slug in
    the manifest would otherwise resolve outside the corpus root via
    the constructed ``<dataset>/history/<slug>.json`` path."""
    secret = tmp_path / "outside.json"
    secret.write_text('{"x": 1}', encoding="utf-8")
    corpus = tmp_path / "corpus"
    _seed_corpus(corpus, {"nl-1": _record(slug="evil", title="E")}, write_files=False)
    # From corpus/lover/history/, three ../ steps reach corpus's parent
    # (tmp_path), then 'outside' targets tmp_path/outside.json.
    escape_slug = "../../../outside"
    bad = json.loads((corpus / "manifest.json").read_text(encoding="utf-8"))
    bad["documents"]["nl-1"]["slug"] = escape_slug
    (corpus / "manifest.json").write_text(json.dumps(bad), encoding="utf-8")

    with pytest.raises(CorpusNotFoundError, match="escapes corpus root"):
        CorpusReader(corpus).get_law_history(escape_slug)


# ---------- get_law_history ----------


def test_get_law_history_returns_parsed_json(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        write_history_for=["skatteloven"],
    )
    history = CorpusReader(tmp_path).get_law_history("skatteloven")
    assert history["slug"] == "skatteloven"
    assert history["schema_version"] == 1
    assert len(history["events"]) == 1
    assert history["events"][0]["type"] == "added"


def test_get_law_history_raises_when_history_file_missing(tmp_path: Path) -> None:
    """Pre-Sprint-5 corpus has no history files yet."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})
    with pytest.raises(CorpusNotFoundError) as exc_info:
        CorpusReader(tmp_path).get_law_history("x")
    assert str(exc_info.value) == (
        "history file missing for 'x'; corpus may predate the Sprint 5 history layer"
    )


def test_get_law_history_raises_for_unknown_slug(tmp_path: Path) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})
    with pytest.raises(CorpusNotFoundError) as excinfo:
        CorpusReader(tmp_path).get_law_history("missing")
    assert str(excinfo.value) == (
        "no current law with slug 'missing'; "
        "use search_laws or list_recent_changes to discover slugs"
    )


def test_get_law_history_is_unreachable_for_a_tombstoned_slug_even_with_the_file_on_disk(
    tmp_path: Path,
) -> None:
    """docs/mcp.md's troubleshooting section (and the ADR-0009 tombstone bullet)
    both say a tombstone's ``history/<slug>.json`` is kept on disk but ``get_law_history``
    still raises "no current law" for it — the slug-index gate that
    ``_find_current_by_slug`` shares with ``get_law`` filters on
    ``status == "current"`` before the history lookup ever runs, so the file's
    presence is irrelevant. This pins that MVP limitation so a slug-index
    change can't silently start serving (or keep silently refusing to serve)
    tombstone history without a test noticing."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="gone", title="Gone", status="removed")},
        write_files=False,
        write_history_for=["gone"],
    )
    assert (tmp_path / "lover" / "history" / "gone.json").exists()

    with pytest.raises(CorpusNotFoundError) as excinfo:
        CorpusReader(tmp_path).get_law_history("gone")
    assert str(excinfo.value) == (
        "no current law with slug 'gone'; use search_laws or list_recent_changes to discover slugs"
    )


def test_unknown_slug_error_offers_near_miss_suggestions(tmp_path: Path) -> None:
    """The 'did you mean' hint is the affordance that lets an AI recover from a
    kortform in one step instead of citing from memory. Nothing pinned its
    wording or the ', ' that separates multiple candidates, so both could be
    mutated while the suite stayed green."""
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="skatteloven", title="Skatteloven"),
            "nl-2": _record(slug="skatteloven-2", title="Skatteloven 2"),
        },
    )

    with pytest.raises(CorpusNotFoundError) as excinfo:
        CorpusReader(tmp_path).get_law("skatteloven-3")

    assert str(excinfo.value) == (
        "no current law with slug 'skatteloven-3'; "
        "did you mean skatteloven-2, skatteloven? "
        "use search_laws or list_recent_changes to discover slugs"
    )


# ---------- list_recent_changes ----------


def test_list_recent_changes_orders_newest_first(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="a", title="A", last_changed="2024-01-01"),
            "nl-2": _record(slug="b", title="B", last_changed="2026-04-27"),
            "nl-3": _record(slug="c", title="C", last_changed="2025-08-15"),
        },
    )
    rows = CorpusReader(tmp_path).list_recent_changes()
    assert [r["slug"] for r in rows] == ["b", "c", "a"]


def test_list_recent_changes_respects_limit(tmp_path: Path) -> None:
    bulk = {
        f"nl-{i}": _record(slug=f"s{i}", title=f"S{i}", last_changed="2026-04-27")
        for i in range(50)
    }
    _seed_corpus(tmp_path, bulk)
    rows = CorpusReader(tmp_path).list_recent_changes(limit=5)
    assert len(rows) == 5


def test_list_recent_changes_default_limit_is_twenty(tmp_path: Path) -> None:
    bulk = {
        f"nl-{i:02d}": _record(
            slug=f"s{i:02d}",
            title=f"S{i}",
            last_changed=f"2026-04-{(i % 28) + 1:02d}",
        )
        for i in range(25)
    }
    _seed_corpus(tmp_path, bulk)

    assert len(CorpusReader(tmp_path).list_recent_changes()) == 20


def test_list_recent_changes_filters_by_dataset_alias(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="a", title="A", last_changed="2026-04-27"),
            "sf-1": _record(
                slug="b",
                title="B",
                source_dataset="gjeldende-sentrale-forskrifter",
                last_changed="2026-04-27",
            ),
        },
    )
    reader = CorpusReader(tmp_path)
    assert [r["slug"] for r in reader.list_recent_changes(dataset="lover")] == ["a"]
    assert [r["slug"] for r in reader.list_recent_changes(dataset="forskrifter")] == ["b"]


def test_list_recent_changes_filters_by_since_date(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="old", title="O", last_changed="2024-01-01"),
            "nl-2": _record(slug="recent", title="R", last_changed="2026-04-27"),
        },
    )
    rows = CorpusReader(tmp_path).list_recent_changes(since="2025-01-01")
    assert [r["slug"] for r in rows] == ["recent"]


def test_list_recent_changes_excludes_records_without_last_changed(tmp_path: Path) -> None:
    """Sprint 4 manifests have no last_changed; they should not appear
    in the recent-changes list (would break the date sort order)."""
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="legacy", title="L"),  # last_changed=None
            "nl-2": _record(slug="modern", title="M", last_changed="2026-04-27"),
        },
    )
    rows = CorpusReader(tmp_path).list_recent_changes()
    assert [r["slug"] for r in rows] == ["modern"]


def test_list_recent_changes_rejects_negative_limit(tmp_path: Path) -> None:
    """LOW regression. Python slicing with a negative limit returns
    'all but the last N' results, not 'last N' — confusing semantics
    that an AI caller could not predict. Reject the input explicitly."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X", last_changed="2026-04-27")},
    )
    with pytest.raises(ValueError) as exc_info:
        CorpusReader(tmp_path).list_recent_changes(limit=-1)
    assert str(exc_info.value) == "limit must be non-negative, got -1"


def test_list_recent_changes_zero_limit_is_empty(tmp_path: Path) -> None:
    """limit=0 is a valid request ('give me 0 results') and returns []."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X", last_changed="2026-04-27")},
    )
    assert CorpusReader(tmp_path).list_recent_changes(limit=0) == []


def test_list_recent_changes_normalizes_alternate_iso_since_form(tmp_path: Path) -> None:
    """Codex PR-A regression: date.fromisoformat() accepts both
    '2026-04-27' AND '20260427' (no dashes), but the manifest stores
    last_changed in canonical 'YYYY-MM-DD' form. A naive lexicographic
    compare against the alternate form silently filters everything out
    (digits sort before '-'). Normalize after parsing so both inputs
    reach the comparator in the same canonical form."""
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="recent", title="R", last_changed="2026-04-27"),
            "nl-2": _record(slug="older", title="O", last_changed="2024-01-01"),
        },
    )
    reader = CorpusReader(tmp_path)
    canonical = reader.list_recent_changes(since="2026-04-27")
    alternate = reader.list_recent_changes(since="20260427")
    assert [r["slug"] for r in canonical] == [r["slug"] for r in alternate] == ["recent"]


def test_list_recent_changes_rejects_malformed_since_date(tmp_path: Path) -> None:
    """Documented contract is YYYY-MM-DD; malformed strings would
    otherwise compare lexicographically as opaque text."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X", last_changed="2026-04-27")},
    )
    with pytest.raises(ValueError) as exc_info:
        CorpusReader(tmp_path).list_recent_changes(since="not a date")
    assert str(exc_info.value) == "since must be ISO date YYYY-MM-DD, got 'not a date'"


def test_list_recent_changes_accepts_full_lovdata_dataset_keys(tmp_path: Path) -> None:
    """The dataset alias resolver pins both the friendly Norwegian
    aliases AND the full Lovdata archive keys (mutmut survivor guard)."""
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="a", title="A", last_changed="2026-04-27"),
            "sf-1": _record(
                slug="b",
                title="B",
                source_dataset="gjeldende-sentrale-forskrifter",
                last_changed="2026-04-27",
            ),
        },
    )
    reader = CorpusReader(tmp_path)
    assert [r["slug"] for r in reader.list_recent_changes(dataset="gjeldende-lover")] == ["a"]
    assert [
        r["slug"] for r in reader.list_recent_changes(dataset="gjeldende-sentrale-forskrifter")
    ] == ["b"]


def test_list_recent_changes_excludes_tombstones(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="alive", title="A", last_changed="2026-04-27"),
            "nl-2": _record(
                slug="gone",
                title="G",
                status="removed",
                last_changed="2026-04-27",
            ),
        },
        write_files=False,
    )
    rows = CorpusReader(tmp_path).list_recent_changes()
    assert [r["slug"] for r in rows] == ["alive"]


# ---------- search_laws ----------


def test_bounded_limit_rejects_negative_and_clamps_large() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        _bounded_limit(-1)
    assert _bounded_limit(5) == 5
    assert _bounded_limit(_MAX_RESULT_LIMIT) == _MAX_RESULT_LIMIT
    assert _bounded_limit(10_000) == _MAX_RESULT_LIMIT


def test_search_laws_caps_results_at_limit(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {f"nl-{i}": _record(slug=f"lov-{i}", title=f"Lov {i}") for i in range(5)},
        write_files=False,
    )
    rows = CorpusReader(tmp_path).search_laws("lov", limit=2)
    assert len(rows) == 2


def test_search_laws_clamps_huge_limit_to_max(tmp_path: Path) -> None:
    """A broad query with a huge limit cannot return the whole corpus in one
    response — the result count is capped at _MAX_RESULT_LIMIT."""
    _seed_corpus(
        tmp_path,
        {
            f"nl-{i}": _record(slug=f"lov-{i}", title=f"Lov {i}")
            for i in range(_MAX_RESULT_LIMIT + 10)
        },
        write_files=False,
    )
    rows = CorpusReader(tmp_path).search_laws("lov", limit=10_000)
    assert len(rows) == _MAX_RESULT_LIMIT


def test_search_laws_substring_matches_slug(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="skatteloven", title="Lov om skatt"),
            "nl-2": _record(slug="opplaeringslova", title="Lov om grunnskolen"),
        },
    )
    rows = CorpusReader(tmp_path).search_laws("skatte")
    assert [r["slug"] for r in rows] == ["skatteloven"]


def test_search_laws_row_pins_the_full_response_contract(tmp_path: Path) -> None:
    # The tool row is _record_summary output; pin the whole dict at the tool
    # boundary so a renamed field is a hard failure, not a survivor. Every
    # value is deterministic (no snippet), so this is a clean exact-dict.
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(
                slug="skatteloven",
                title="Skatteloven",
                last_changed="2026-04-27",
                total_changes=3,
            ),
        },
        write_files=False,
    )
    rows = CorpusReader(tmp_path).search_laws("skatte")
    assert rows == [
        {
            "slug": "skatteloven",
            "doc_id": "nl-1",
            "title": "Skatteloven",
            "dataset": "lover",
            "last_changed": "2026-04-27",
            "total_changes": 3,
        },
    ]


def test_search_laws_substring_matches_title(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="x", title="Lov om jernbane"),
            "nl-2": _record(slug="y", title="Lov om noe annet"),
        },
    )
    rows = CorpusReader(tmp_path).search_laws("jernbane")
    assert [r["slug"] for r in rows] == ["x"]


def test_search_laws_is_case_insensitive(tmp_path: Path) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    assert CorpusReader(tmp_path).search_laws("SKATTE")
    assert CorpusReader(tmp_path).search_laws("skatte")


def test_search_laws_empty_query_returns_empty(tmp_path: Path) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})
    assert CorpusReader(tmp_path).search_laws("") == []
    assert CorpusReader(tmp_path).search_laws("   ") == []


def test_search_laws_filters_by_dataset(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="x", title="Trafikkloven"),
            "sf-1": _record(
                slug="y",
                title="Trafikkforskriften",
                source_dataset="gjeldende-sentrale-forskrifter",
            ),
        },
    )
    reader = CorpusReader(tmp_path)
    assert [r["slug"] for r in reader.search_laws("trafikk", dataset="lover")] == ["x"]
    assert [r["slug"] for r in reader.search_laws("trafikk", dataset="forskrifter")] == ["y"]


def test_search_laws_accepts_full_lovdata_dataset_keys(tmp_path: Path) -> None:
    """Mutmut survivor guard — same as the list_recent_changes variant."""
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="x", title="Trafikkloven"),
            "sf-1": _record(
                slug="y",
                title="Trafikkforskriften",
                source_dataset="gjeldende-sentrale-forskrifter",
            ),
        },
    )
    reader = CorpusReader(tmp_path)
    assert [r["slug"] for r in reader.search_laws("trafikk", dataset="gjeldende-lover")] == ["x"]
    assert [
        r["slug"] for r in reader.search_laws("trafikk", dataset="gjeldende-sentrale-forskrifter")
    ] == ["y"]


def test_search_laws_excludes_tombstones(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="alive", title="Alive Law"),
            "nl-2": _record(slug="gone", title="Gone Law", status="removed"),
        },
        write_files=False,
    )
    rows = CorpusReader(tmp_path).search_laws("law")
    assert [r["slug"] for r in rows] == ["alive"]


def test_search_laws_rejects_unknown_dataset(tmp_path: Path) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})
    with pytest.raises(CorpusNotFoundError, match="unknown dataset"):
        CorpusReader(tmp_path).search_laws("anything", dataset="bogus")


# ---------- search_body ----------


def test_search_body_finds_substring_in_body_text(tmp_path: Path) -> None:
    body = "# Skatteloven\n\n§ 1. Skattefradrag for boligkjøp er regulert her.\n"
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={"skatteloven": body},
    )
    rows = CorpusReader(tmp_path).search_body("boligkjøp")
    assert len(rows) == 1
    assert rows[0]["slug"] == "skatteloven"
    assert rows[0]["match_count"] == 1
    assert "boligkjøp" in rows[0]["snippet"].lower()


def test_search_body_matches_neither_frontmatter_nor_the_h1_title(tmp_path: Path) -> None:
    """The body-only contract at API level: the title lives in the frontmatter
    and in the H1, and search_body must see neither, while the body line that
    directly follows the H1 stays whole down to its first character."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="Tittelmarkør")},
        body_for={"x": "# Tittelmarkør\nParagraftekst om boligkjøp."},
    )
    reader = CorpusReader(tmp_path)
    assert reader.search_body("Tittelmarkør") == []
    assert [row["slug"] for row in reader.search_body("Paragraftekst")] == ["x"]


def test_search_body_row_pins_the_full_response_contract(tmp_path: Path) -> None:
    # The row key set is an API contract every MCP consumer depends on:
    # renaming a field breaks them all while the field-level tests above stay
    # green (the mutants that rename doc_id / title / dataset survived exactly
    # because no test asserted the whole row). Pin it as an exact dict.
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={"skatteloven": "§ 1. Skattefradrag for boligkjøp."},
    )
    rows = CorpusReader(tmp_path).search_body("boligkjøp")
    assert rows == [
        {
            "slug": "skatteloven",
            "doc_id": "nl-1",
            "title": "Skatteloven",
            "dataset": "lover",
            "match_count": 1,
            "snippet": "§ 1. Skattefradrag for boligkjøp.",
        },
    ]


def test_search_body_returns_match_count_for_repeated_substring(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        body_for={"x": "skatte skatte SKATTE Skatte"},
    )
    rows = CorpusReader(tmp_path).search_body("skatte")
    assert rows[0]["match_count"] == 4


def test_search_body_snippet_includes_context_around_first_match(tmp_path: Path) -> None:
    body = "lorem ipsum " * 20 + "TARGET" + " dolor sit amet" * 20
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        body_for={"x": body},
    )
    snippet = CorpusReader(tmp_path).search_body("target")[0]["snippet"]
    assert "TARGET" in snippet
    assert snippet.startswith("...")
    assert snippet.endswith("...")
    # Snippet collapses whitespace and stays roughly bounded.
    assert len(snippet) < 200


def test_search_body_is_case_insensitive(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        body_for={"x": "JERNBANE"},
    )
    assert CorpusReader(tmp_path).search_body("jernbane")
    assert CorpusReader(tmp_path).search_body("Jernbane")
    assert CorpusReader(tmp_path).search_body("jERnBaNE")


def test_search_body_empty_query_returns_empty(tmp_path: Path) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})
    reader = CorpusReader(tmp_path)
    assert reader.search_body("") == []
    assert reader.search_body("   ") == []


def test_search_body_no_matches_returns_empty(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        body_for={"x": "irrelevant content"},
    )
    assert CorpusReader(tmp_path).search_body("boligkjøp") == []


# ---------- search_body across a footnote marker ----------
#
# The renderer writes a footnote marker flush against the word it annotates,
# mid-sentence. Nobody searching for the sentence types it, so the plain
# substring scan silently loses the phrase — the same defect class that made
# verify_quote reject honest quotes. Measured on the renderer-5 body index
# (5,913 documents): 11,839 markers in 1,081 of them; the character after a
# marker is whitespace 10,131 times, "," 728, "." 511. Exactly one marker in
# the corpus splits a word (a table cell, "HORRAT[^\*]R"), so the
# phrase-crossing-a-word-boundary case below is the one that matters.


def test_search_body_finds_a_phrase_a_footnote_marker_interrupts(tmp_path: Path) -> None:
    # Verbatim from adopsjonsloven § 52 in the live corpus.
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="adopsjonsloven", title="Adopsjonsloven")},
        body_for={"adopsjonsloven": "Loven gjelder fra det tidspunktet[^1] Kongen bestemmer."},
    )
    rows = CorpusReader(tmp_path).search_body("tidspunktet Kongen bestemmer")
    assert len(rows) == 1
    assert rows[0]["match_count"] == 1
    # The snippet window spans the whole match, marker included, so the AI can
    # see why the text it gets back is not byte-identical to what it searched.
    assert "tidspunktet[^1] Kongen bestemmer" in rows[0]["snippet"]


def test_search_body_finds_a_phrase_a_marker_interrupts_before_punctuation(
    tmp_path: Path,
) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        body_for={"x": "Departementet kan gi forskrift[^2], og fastsette gebyr."},
    )
    rows = CorpusReader(tmp_path).search_body("gi forskrift, og fastsette")
    assert len(rows) == 1
    assert rows[0]["match_count"] == 1


def test_search_body_counts_marker_broken_and_plain_matches_together(
    tmp_path: Path,
) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        body_for={"x": "Kongen bestemmer. Kongen[^1] bestemmer. Kongen bestemmer."},
    )
    rows = CorpusReader(tmp_path).search_body("kongen bestemmer")
    assert rows[0]["match_count"] == 3


def test_search_body_finds_a_word_a_footnote_marker_splits(tmp_path: Path) -> None:
    # The corpus has one marker splitting a word rather than a phrase boundary
    # (a table cell, "HORRAT[^\*]R"). If the optional group were limited to
    # word boundaries this exact case — the branch justification in the source
    # comment — would still be missed.
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        body_for={"x": "Tabelltekst HORRAT[^*]R slutt."},
    )

    rows = CorpusReader(tmp_path).search_body("HORRATR")

    assert len(rows) == 1
    assert rows[0]["match_count"] == 1
    assert "HORRAT[^*]R" in rows[0]["snippet"]


@pytest.mark.parametrize("note", ["", "[^1]"])
def test_search_body_finds_a_phrase_with_an_escaped_sign(tmp_path: Path, note: str) -> None:
    # A list that goes 1., 3. is written with escapes, or Markdown would count it 1., 2.
    body = f"- 1\\. en oversikt over utvalget\n- 3\\. navn{note} på 5\\*3 medlemmer"
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")}, body_for={"x": body})
    reader = CorpusReader(tmp_path)
    for query in ("1. en oversikt", "3. navn på", "5*3 medlemmer", "3\\. navn"):
        (row,) = reader.search_body(query)
        assert row["match_count"] == 1
    assert "- 1\\. en oversikt over utvalget" in reader.search_body("1. en")[0]["snippet"]
    assert reader.search_body("1 en oversikt") == []


def test_search_body_marker_tolerance_does_not_invent_a_match(tmp_path: Path) -> None:
    # Tolerating a marker must not degrade into tolerating any bracketed run:
    # a link label or a bracketed aside between two words is real text, and
    # skipping it would report a phrase the statute never contains.
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        body_for={"x": "alfa[^1] beta [se § 4] gamma [^a-very-long-marker-name] delta"},
    )
    reader = CorpusReader(tmp_path)
    assert reader.search_body("alfa gamma") == []
    assert reader.search_body("beta gamma") == []
    assert reader.search_body("gamma delta") == []


def test_search_body_drops_marker_tolerance_past_the_query_cap(tmp_path: Path) -> None:
    # The tolerant pattern is ~25 bytes of regex per query character, so an
    # uncapped query is a caller-controlled compile cost on a public server.
    # Past the cap the scan degrades to exactly the pre-existing literal match:
    # the marker-interrupted phrase is missed, the literal one still found.
    filler = "x" * _MAX_MARKER_TOLERANT_QUERY
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        body_for={"x": f"{filler} alfa[^1] beta and {filler} alfa beta"},
    )
    reader = CorpusReader(tmp_path)
    over_cap = f"{filler} alfa beta"
    assert len(over_cap) > _MAX_MARKER_TOLERANT_QUERY
    assert reader.search_body(over_cap)[0]["match_count"] == 1
    assert reader.search_body("alfa beta")[0]["match_count"] == 2


# The cap is a boundary, and the test above only stands well clear of it on one
# side. Both edges below, because `<=` vs `<` and 2000 vs 2001 are exactly the
# two ways this silently stops tolerating a marker — or starts tolerating one
# past the limit that exists to bound compile cost.

_CAP_TAIL = " alfa beta"
_CAP_HEAD = "a" * (_MAX_MARKER_TOLERANT_QUERY - len(_CAP_TAIL))


def test_search_body_tolerates_a_marker_for_a_query_exactly_at_the_cap(
    tmp_path: Path,
) -> None:
    query = f"{_CAP_HEAD}{_CAP_TAIL}"
    assert len(query) == _MAX_MARKER_TOLERANT_QUERY
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        body_for={"x": f"{_CAP_HEAD} alfa[^1] beta"},
    )

    assert CorpusReader(tmp_path).search_body(query)[0]["match_count"] == 1


def test_search_body_drops_marker_tolerance_one_character_past_the_cap(
    tmp_path: Path,
) -> None:
    query = f"{_CAP_HEAD}x{_CAP_TAIL}"
    assert len(query) == _MAX_MARKER_TOLERANT_QUERY + 1
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        body_for={"x": f"{_CAP_HEAD}x alfa[^1] beta"},
    )

    assert CorpusReader(tmp_path).search_body(query) == []


def test_marker_tolerant_query_cap_is_the_number_the_tool_promises(tmp_path: Path) -> None:
    """The two boundary tests above build their queries FROM the constant, so
    they move with it and can never notice it moving — which is exactly how a
    mutant that shifts the cap survived them. The value is a promise made to
    callers in the tool description, so pin the literal and the sentence
    together: they change as a pair or not at all.
    """
    assert _MAX_MARKER_TOLERANT_QUERY == 2000

    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})
    description = build_server(tmp_path)._tool_manager._tools["search_body"].description

    assert "Above 2,000 characters the query is matched literally" in description


def test_search_body_snippet_window_extends_past_the_end_of_the_match(
    tmp_path: Path,
) -> None:
    """The window runs _SNIPPET_CONTEXT_CHARS either side of the whole match,
    so its far edge is measured from where the match ENDS. Asserted as an exact
    string: a window that stopped short would still contain the query, which is
    all the looser assertions elsewhere in this file check.
    """
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        body_for={"x": "b" * 60 + "boligkjøp" + "e" * 60},
    )
    snippet = CorpusReader(tmp_path).search_body("boligkjøp")[0]["snippet"]

    assert snippet == (
        "..." + "b" * _SNIPPET_CONTEXT_CHARS + "boligkjøp" + "e" * _SNIPPET_CONTEXT_CHARS + "..."
    )


def test_search_body_snippet_survives_a_length_changing_lowercase(tmp_path: Path) -> None:
    """``str.lower`` is not length-preserving — ``"\\u0130".lower()`` is two
    characters. Matching runs in the lowercased copy while the snippet is cut
    from the original, so one such character earlier in an act shifts every
    later window one position right. It fails silently: the match is still
    found and match_count stays correct, only the context is wrong.

    Pinned against a control body that lowercases at a stable length: the two
    snippets must be identical, because the text around the match is.
    """
    tail = "a" * 60 + " boligkjøp zzzzz"
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="shifting", title="Shifting"),
            "nl-2": _record(slug="stable", title="Stable"),
        },
        body_for={"shifting": "İ" + tail, "stable": tail},
    )
    rows = {row["slug"]: row for row in CorpusReader(tmp_path).search_body("boligkjøp")}

    assert rows["shifting"]["snippet"] == rows["stable"]["snippet"]
    assert rows["shifting"]["snippet"].endswith(" boligkjøp zzzzz")


def test_search_body_marker_snippet_survives_a_length_changing_lowercase(
    tmp_path: Path,
) -> None:
    """Same translation on the marker-tolerant path, which reads its offsets
    out of a regex match rather than str.find."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="shifting", title="Shifting")},
        body_for={"shifting": "İ" + "a" * 60 + " bolig[^1]kjøp zzzzz"},
    )
    snippet = CorpusReader(tmp_path).search_body("boligkjøp")[0]["snippet"]

    assert snippet.endswith(" bolig[^1]kjøp zzzzz")


def test_search_body_marker_body_keeps_the_plain_substring_result(tmp_path: Path) -> None:
    # A body that carries a marker elsewhere must still report an ordinary,
    # uninterrupted hit with the same count and the same snippet window.
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        body_for={"x": "boligkjøp er regulert her.[^1] Senere: boligkjøp igjen."},
    )
    rows = CorpusReader(tmp_path).search_body("boligkjøp")
    assert rows[0]["match_count"] == 2
    assert rows[0]["snippet"].startswith("boligkjøp er regulert")


# ---------- tombstone exclusion across the index-building loops ----------
#
# A removed act keeps its slug and its file — it is a tombstone, not a deletion —
# so `status != "current"` is the only thing standing between repealed law and a
# live-looking answer. Returning superseded law is the worst failure this product
# can produce, worse than returning nothing. Four loops carry the identical guard
# (search_body, _find_current_by_slug's slug index, the body index, the embedding
# index); each mutation-tested guard is exercised here through the surface that
# consumes it, with the tombstone ordered first so a guard that stops the scan
# instead of skipping the record also drops the live match that follows.


def test_get_law_never_returns_a_removed_but_slugged_record(tmp_path: Path) -> None:
    # The point-lookup path is the sharpest: a broken filter here does not merely
    # list the tombstone, it returns the repealed act's full text. The file is on
    # disk (write_files defaults True), so nothing downstream masks the leak — the
    # status filter is the whole defense. The existing tombstone test uses
    # write_files=False, which hides this: the leak then fails at the file read.
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="gone", title="Gone", status="removed"),
            "nl-2": _record(slug="alive", title="Alive"),
        },
    )
    reader = CorpusReader(tmp_path)
    with pytest.raises(CorpusNotFoundError, match="no current law"):
        reader.get_law("gone")
    # The live record after the tombstone must still resolve — a guard that breaks
    # the loop instead of skipping the tombstone would swallow it.
    assert reader.get_law("alive")


def test_body_index_excludes_a_removed_but_slugged_record(tmp_path: Path) -> None:
    # The body index feeds point-lookup grounding, so a tombstone leaking into it
    # would surface repealed text as the evidence behind a citation. Asserted
    # against the index directly because search_body's own status filter would
    # otherwise mask a leak here (it drops the tombstone before the body lookup).
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="gone", title="Gone", status="removed"),
            "nl-2": _record(slug="alive", title="Alive"),
        },
        body_for={"gone": "opphevet", "alive": "gjeldende"},
    )
    index = CorpusReader(tmp_path)._load_body_index()
    assert "gone" not in index
    assert "alive" in index


# ---------- neither loop may truncate the corpus on a skip ----------
#
# The same defect class #155/#156 closed in _load_embedding_index, one index
# over. Every `continue` below is one keystroke from `break`, and a `break`
# drops every LATER document out of search_body while the suite stays green —
# on a partially rendered corpus that is most of it. A mutation run over
# mcp.py on 2026-07-28 found five of these unasserted: three skip branches in
# _load_body_index and two in search_body. Each test pairs the record that
# must be skipped with a later one that must still come through.
#
# Two mutants on these lines are equivalent and are not chased:
#   search_body's `record.status != "current" or record.slug is None` mutated
#   to `and` — every case it stops leaking is stopped again downstream by
#   _load_body_index's own copy of the filter, so nothing observable changes.
#   The guard is redundant, not unasserted.
#   The sort tiebreak `hit["slug"] or ""` mutated to `or "XXXX"` — the loop
#   has already skipped every record whose slug is None, so the fallback is
#   unreachable. The `and ""` form of the same mutation is NOT equivalent and
#   is killed below.


def test_body_index_skips_an_ambiguous_slug_and_keeps_later_documents(tmp_path: Path) -> None:
    # The body index is built from the slug index, so an ambiguous slug
    # (#243) has no body — the document after the pair still gets one.
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="dupe", title="First"),
            "nl-2": _record(slug="dupe", title="Second"),
            "nl-3": _record(slug="later", title="Later"),
        },
        body_for={"dupe": "første", "later": "senere"},
    )
    assert set(CorpusReader(tmp_path)._load_body_index()) == {"later"}


def test_body_index_skips_a_missing_file_and_keeps_later_documents(tmp_path: Path) -> None:
    # A manifest record whose Markdown file is absent is the normal state of a
    # partially synced corpus, not an error.
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="gone", title="Gone"),
            "nl-2": _record(slug="later", title="Later"),
        },
        body_for={"gone": "borte", "later": "senere"},
    )
    (tmp_path / "lover" / "gone.md").unlink()

    assert set(CorpusReader(tmp_path)._load_body_index()) == {"later"}


def test_body_index_skips_an_escaping_path_and_keeps_later_documents(tmp_path: Path) -> None:
    # The slug needs enough '..' segments to actually leave the root — the same
    # trap the embedding-index test documents. Files are written by hand here so
    # seeding the escaping record cannot write outside tmp_path.
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="../../../escape", title="E"),
            "nl-2": _record(slug="later", title="Later"),
        },
        write_files=False,
    )
    (tmp_path / "lover").mkdir(parents=True, exist_ok=True)
    (tmp_path / "lover" / "later.md").write_text(
        "---\nid: x\ntitle: Later\n---\n\nsenere\n",
        encoding="utf-8",
    )

    assert set(CorpusReader(tmp_path)._load_body_index()) == {"later"}


def test_search_body_skips_an_ambiguous_slug_and_keeps_later_documents(
    tmp_path: Path,
) -> None:
    # A slug two current records claim is ambiguous (#243): neither claimant
    # reports a hit under it. The document after them still has to be searched.
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="dupe", title="First"),
            "nl-2": _record(slug="dupe", title="Second"),
            "nl-3": _record(slug="later", title="Later"),
        },
        body_for={"dupe": "boligkjøp her", "later": "boligkjøp der"},
    )
    rows = CorpusReader(tmp_path).search_body("boligkjøp")

    assert sorted(row["slug"] for row in rows) == ["later"]


def test_search_body_skips_a_record_without_a_body_and_keeps_later_documents(
    tmp_path: Path,
) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="gone", title="Gone"),
            "nl-2": _record(slug="later", title="Later"),
        },
        body_for={"gone": "boligkjøp borte", "later": "boligkjøp senere"},
    )
    (tmp_path / "lover" / "gone.md").unlink()

    assert [row["slug"] for row in CorpusReader(tmp_path).search_body("boligkjøp")] == [
        "later",
    ]


def test_search_body_breaks_a_match_count_tie_on_slug(tmp_path: Path) -> None:
    # "Sorted by match_count descending, then by slug" is the documented
    # ordering contract. Manifest order here is the reverse of slug order, so a
    # tiebreak that collapses to a constant leaves the rows as the manifest had
    # them and the contract silently stops holding.
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="zeta", title="Zeta"),
            "nl-2": _record(slug="alfa", title="Alfa"),
        },
        body_for={"zeta": "boligkjøp", "alfa": "boligkjøp"},
    )
    rows = CorpusReader(tmp_path).search_body("boligkjøp")

    assert [row["slug"] for row in rows] == ["alfa", "zeta"]


def test_search_body_does_not_surface_a_removed_but_slugged_record(tmp_path: Path) -> None:
    # End-to-end guard on the property itself: repealed law never appears in a
    # body search, whichever internal filter enforces it.
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="gone", title="Gone", status="removed"),
            "nl-2": _record(slug="alive", title="Alive"),
        },
        body_for={"gone": "opphevet paragraf", "alive": "opphevet paragraf"},
    )
    rows = CorpusReader(tmp_path).search_body("opphevet")
    assert [row["slug"] for row in rows] == ["alive"]


def test_search_body_filters_by_dataset(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="lovact", title="Lov"),
            "sf-1": _record(
                slug="forskact",
                title="Forskrift",
                source_dataset="gjeldende-sentrale-forskrifter",
            ),
        },
        body_for={"lovact": "common term here", "forskact": "common term here too"},
    )
    reader = CorpusReader(tmp_path)
    assert [r["slug"] for r in reader.search_body("common", dataset="lover")] == ["lovact"]
    assert [r["slug"] for r in reader.search_body("common", dataset="forskrifter")] == ["forskact"]


def test_search_body_excludes_tombstones(tmp_path: Path) -> None:
    """Tombstoned doc has no body file on disk anymore — search must
    skip it rather than raise."""
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="alive", title="A"),
            "nl-2": _record(slug="gone", title="G", status="removed"),
        },
        body_for={"alive": "boligkjøp matched here"},
    )
    rows = CorpusReader(tmp_path).search_body("boligkjøp")
    assert [r["slug"] for r in rows] == ["alive"]


def test_search_body_skips_records_without_slug(tmp_path: Path) -> None:
    """Pre-Sprint-4 records have slug=None; search_body must silently
    skip them rather than raise."""
    legacy = ManifestRecord(
        doc_type="lov",
        xml_hash="a" * 64,
        markdown_path="lover/nl-legacy.md",
        source_dataset="gjeldende-lover",
        last_seen=datetime.now(UTC),
        status="current",
    )
    write_manifest(
        Manifest(
            generated_at=datetime.now(UTC),
            documents={"nl-1": legacy},
        ),
        tmp_path / "manifest.json",
    )
    assert CorpusReader(tmp_path).search_body("anything") == []


def test_search_body_respects_limit(tmp_path: Path) -> None:
    records = {f"nl-{i}": _record(slug=f"s{i}", title=f"S{i}") for i in range(50)}
    _seed_corpus(
        tmp_path,
        records,
        body_for={f"s{i}": "needle" for i in range(50)},
    )
    rows = CorpusReader(tmp_path).search_body("needle", limit=5)
    assert len(rows) == 5


def test_search_body_rejects_negative_limit(tmp_path: Path) -> None:
    """Same contract as list_recent_changes — Python's negative-slice
    semantics ('all but the last N') is unambiguously not what an AI
    caller intends."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})
    with pytest.raises(ValueError) as exc_info:
        CorpusReader(tmp_path).search_body("anything", limit=-1)
    assert str(exc_info.value) == "limit must be non-negative, got -1"


def test_search_body_default_limit_is_twenty(tmp_path: Path) -> None:
    records = {f"nl-{i:02d}": _record(slug=f"s{i:02d}", title=f"S{i}") for i in range(25)}
    _seed_corpus(
        tmp_path,
        records,
        body_for={f"s{i:02d}": "needle" for i in range(25)},
    )

    assert len(CorpusReader(tmp_path).search_body("needle")) == 20


def test_search_body_zero_limit_returns_empty(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        body_for={"x": "match here"},
    )
    assert CorpusReader(tmp_path).search_body("match", limit=0) == []


def test_search_body_orders_by_match_count_descending(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="few", title="F"),
            "nl-2": _record(slug="many", title="M"),
            "nl-3": _record(slug="some", title="S"),
        },
        body_for={
            "few": "needle",
            "many": "needle needle needle needle needle",
            "some": "needle needle",
        },
    )
    rows = CorpusReader(tmp_path).search_body("needle")
    assert [r["slug"] for r in rows] == ["many", "some", "few"]


def test_search_body_lazy_loads_index_only_once(tmp_path: Path) -> None:
    """Body index is loaded on first call and cached; subsequent calls
    reuse the cached dict (verified by deleting one of the source
    files between calls — the second call still finds the deleted
    doc's content because the index was cached)."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="cached", title="C")},
        body_for={"cached": "kryptovaluta er regulert"},
    )
    reader = CorpusReader(tmp_path)
    first = reader.search_body("kryptovaluta")
    assert len(first) == 1
    # Pull the rug from under the file system after the first scan.
    (tmp_path / "lover" / "cached.md").unlink()
    second = reader.search_body("kryptovaluta")
    assert second == first  # cached, not re-scanned


def test_search_body_rejects_unknown_dataset(tmp_path: Path) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})
    with pytest.raises(CorpusNotFoundError, match="unknown dataset"):
        CorpusReader(tmp_path).search_body("anything", dataset="bogus")


def test_search_body_ignores_frontmatter_and_title_heading(tmp_path: Path) -> None:
    """Codex PR-A regression. The contract is 'scan body text only'.
    Without stripping frontmatter / H1, search_body would return false
    positives for terms that appear only in metadata (e.g. ministry,
    license, source_provider, or the title-duplicating H1 line).
    Both kinds of metadata are already surfaced via search_laws +
    get_law metadata, so a body hit on them is wrong by contract."""
    # Body text mentions only 'paragraph_term', frontmatter only
    # 'frontmatter_term', H1 only the title 'Skatteloven'.
    body_md = "## Kapittel 1.\n\n### § 1. Virkeområde\n\nparagraph_term explained here.\n"
    # Override the file contents directly to control frontmatter shape.
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={"skatteloven": body_md},
    )
    raw = (tmp_path / "lover" / "skatteloven.md").read_text(encoding="utf-8")
    # Confirm the seeded file actually has frontmatter that contains
    # 'frontmatter_term' so the test would catch a regression — patch
    # the seeded file to inject the term into the frontmatter block.
    patched = raw.replace("id: nl-1\n", "id: nl-1\nministry: frontmatter_term\n")
    (tmp_path / "lover" / "skatteloven.md").write_text(patched, encoding="utf-8")

    reader = CorpusReader(tmp_path)
    # Body term IS findable.
    assert [r["slug"] for r in reader.search_body("paragraph_term")] == ["skatteloven"]
    # Frontmatter term is NOT findable via search_body (frontmatter stripped).
    assert reader.search_body("frontmatter_term") == []
    # H1 title is NOT findable via search_body (H1 stripped); search_laws
    # is the right tool for title matching.
    assert reader.search_body("Skatteloven") == []


# ---------- semantic_search ----------


def test_semantic_search_default_limit_is_twenty() -> None:
    assert inspect.signature(CorpusReader.semantic_search).parameters["limit"].default == 20


def test_semantic_search_passes_the_default_limit_to_the_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Omitting ``limit`` must bound the actual search to twenty candidates."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})
    reader = CorpusReader(tmp_path, embedder=_FakeEmbedder([1.0, 0.0, 0.0]))

    class _RecordingIndex:
        unique_slugs = frozenset({"x"})

        def __bool__(self) -> bool:
            return True

        def top_k(
            self,
            vector: object,
            *,
            k: int,
            allowed_slugs: object,
        ) -> list[object]:
            del vector, allowed_slugs
            assert k == 20
            return []

    monkeypatch.setattr(reader, "_load_embedding_index", _RecordingIndex)

    assert reader.semantic_search("query")["results"] == []


def test_semantic_search_requires_embedder(tmp_path: Path) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})

    with pytest.raises(CorpusNotFoundError) as excinfo:
        CorpusReader(tmp_path).semantic_search("bolig")

    # Pin the availability message whole — a substring match let mutations to any
    # fragment survive (Theme 1: this operator guidance wording is load-bearing).
    assert str(excinfo.value) == (
        "semantic_search is unavailable: OPENAI_API_KEY was not set "
        "at MCP server startup. Set the environment variable and "
        "restart the server."
    )


def test_semantic_search_returns_grounded_hits_with_metadata(tmp_path: Path) -> None:
    body = (
        "## Kapittel 2. Leie\n\n"
        "### § 2-10. Vedlikehold\n\n"
        "Utleieren plikter å holde boligen i stand i leietiden.\n"
    )
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(
                slug="husleieloven",
                title="Husleieloven",
                last_changed="2026-04-27",
            ),
            "nl-2": _record(slug="skatteloven", title="Skatteloven"),
        },
        body_for={"husleieloven": body},
    )
    _write_embedding_file(
        tmp_path,
        "lover",
        "husleieloven",
        [("2-10", [10, 0, 0])],
    )
    _write_embedding_file(
        tmp_path,
        "lover",
        "skatteloven",
        [("5-12", [0, 10, 0])],
    )
    embedder = _FakeEmbedder([1.0, 0.0, 0.0])

    out = CorpusReader(tmp_path, embedder=embedder).semantic_search("leierettigheter")

    assert embedder.queries == ["leierettigheter"]
    assert out["notice"] is None
    rows = out["results"]
    assert rows[0] == {
        "slug": "husleieloven",
        "section_id": "2-10",
        "occurrence": 1,
        "ambiguous_section": False,
        "score": 1.0,
        "title": "Husleieloven",
        "dataset": "lover",
        "citation_hint": "§ 2-10 husleieloven",
        "heading": "§ 2-10. Vedlikehold",
        "snippet": "Utleieren plikter å holde boligen i stand i leietiden.",
        "last_changed": "2026-04-27",
    }
    # The 0.0-score hit falls below the default min_score and is
    # filtered out — similarity that low is noise, not a candidate.
    assert [row["slug"] for row in rows] == ["husleieloven"]


def test_semantic_search_discloses_query_truncation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="husleieloven", title="Husleieloven")})
    _write_embedding_file(
        tmp_path,
        "lover",
        "husleieloven",
        [("2-10", [10, 0, 0])],
    )
    monkeypatch.setenv("LOVSPOR_SEMANTIC_QUERY_MAX_TOKENS", "2")
    embedder = _FakeEmbedder([1.0, 0.0, 0.0])

    out = CorpusReader(tmp_path, embedder=embedder).semantic_search(
        "dette spørsmålet er langt",
        min_score=0.0,
    )

    assert embedder.queries != ["dette spørsmålet er langt"]
    assert out["notice"] == (
        "Query truncated to the first 2 tokens before matching; results reflect "
        "that opening portion only."
    )


def test_semantic_search_excludes_a_removed_but_slugged_record(tmp_path: Path) -> None:
    # semantic_search builds its candidate list straight from the on-disk
    # embedding files, so the status filter is the only guard between a removed
    # act's embeddings and a live-looking, high-scoring hit. Both records embed
    # along the query direction, so both would score 1.0 if the tombstone leaked;
    # correct behavior returns only the current act. The tombstone is ordered
    # first so a guard that stops the scan also drops the live record behind it.
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="gone", title="Gone", status="removed"),
            "nl-2": _record(slug="husleieloven", title="Husleieloven"),
        },
        body_for={
            "gone": "### § 1-1. Opphevet\n\nDenne loven er opphevet.\n",
            "husleieloven": "### § 2-10. Vedlikehold\n\nUtleieren plikter.\n",
        },
    )
    _write_embedding_file(tmp_path, "lover", "gone", [("1-1", [10, 0, 0])])
    _write_embedding_file(tmp_path, "lover", "husleieloven", [("2-10", [10, 0, 0])])

    out = CorpusReader(
        tmp_path,
        embedder=_FakeEmbedder([1.0, 0.0, 0.0]),
    ).semantic_search("noe", min_score=0.0)

    assert [row["slug"] for row in out["results"]] == ["husleieloven"]


def test_semantic_search_min_score_zero_returns_all_hits(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="husleieloven", title="Husleieloven"),
            "nl-2": _record(slug="skatteloven", title="Skatteloven"),
        },
    )
    _write_embedding_file(tmp_path, "lover", "husleieloven", [("2-10", [10, 0, 0])])
    _write_embedding_file(tmp_path, "lover", "skatteloven", [("5-12", [0, 10, 0])])

    out = CorpusReader(
        tmp_path,
        embedder=_FakeEmbedder([1.0, 0.0, 0.0]),
    ).semantic_search("leierettigheter", min_score=0.0)

    assert [row["slug"] for row in out["results"]] == ["husleieloven", "skatteloven"]
    assert out["results"][1]["score"] == 0.0


def test_semantic_search_all_hits_below_min_score_returns_explicit_notice(
    tmp_path: Path,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    _write_embedding_file(tmp_path, "lover", "skatteloven", [("5-12", [0, 10, 0])])

    out = CorpusReader(
        tmp_path,
        embedder=_FakeEmbedder([1.0, 0.0, 0.0]),
    ).semantic_search("noe helt annet")

    assert out["results"] == []
    notice = out["notice"]
    assert notice is not None
    assert "0.25" in notice  # the default min_score
    assert "0.00" in notice  # best candidate score, so the AI can judge the miss
    assert "do not cite" in notice.lower()


def test_semantic_search_handles_an_index_returning_no_candidates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The empty-results contract also covers a loaded index whose top-k query
    returns no candidates; absence of a best score must not become an exception."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    reader = CorpusReader(tmp_path, embedder=_FakeEmbedder([1.0, 0.0, 0.0]))

    class _EmptyIndex:
        unique_slugs = frozenset({"skatteloven"})

        def __bool__(self) -> bool:
            return True

        def top_k(self, *args: object, **kwargs: object) -> list[object]:
            return []

    monkeypatch.setattr(reader, "_load_embedding_index", _EmptyIndex)

    out = reader.semantic_search("noe helt annet")

    assert out["results"] == []
    assert out["notice"] is not None
    assert "no candidates were scored" in out["notice"]


def test_semantic_search_grounding_fields_are_null_for_stale_embedding(
    tmp_path: Path,
) -> None:
    """A .bin section id that no longer exists in the rendered Markdown
    (corpus drift) must surface as null grounding fields, not crash."""
    body = "## Kapittel 1.\n\n### § 1-1. Finnes\n\nInnhold.\n"
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="husleieloven", title="Husleieloven")},
        body_for={"husleieloven": body},
    )
    _write_embedding_file(tmp_path, "lover", "husleieloven", [("9-9", [10, 0, 0])])

    out = CorpusReader(
        tmp_path,
        embedder=_FakeEmbedder([1.0, 0.0, 0.0]),
    ).semantic_search("vedlikehold")

    row = out["results"][0]
    assert row["section_id"] == "9-9"
    assert row["heading"] is None
    assert row["snippet"] is None


def test_semantic_search_snippet_is_truncated_and_single_line(tmp_path: Path) -> None:
    long_paragraph = "ord " * 200
    body = f"## Kapittel 1.\n\n### § 1-1. Lang\n\n{long_paragraph}\n"
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="husleieloven", title="Husleieloven")},
        body_for={"husleieloven": body},
    )
    _write_embedding_file(tmp_path, "lover", "husleieloven", [("1-1", [10, 0, 0])])

    out = CorpusReader(
        tmp_path,
        embedder=_FakeEmbedder([1.0, 0.0, 0.0]),
    ).semantic_search("noe")

    snippet = out["results"][0]["snippet"]
    assert snippet.endswith("...")
    assert len(snippet) <= 203  # 200 chars + ellipsis
    assert "\n" not in snippet


def test_semantic_search_filters_by_dataset(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="lovact", title="Lov"),
            "sf-1": _record(
                slug="forskact",
                title="Forskrift",
                source_dataset="gjeldende-sentrale-forskrifter",
            ),
        },
    )
    _write_embedding_file(tmp_path, "lover", "lovact", [("1", [10, 0, 0])])
    _write_embedding_file(tmp_path, "forskrifter", "forskact", [("2", [10, 0, 0])])
    reader = CorpusReader(tmp_path, embedder=_FakeEmbedder([1.0, 0.0, 0.0]))

    assert [r["slug"] for r in reader.semantic_search("common", dataset="lover")["results"]] == [
        "lovact",
    ]
    assert [
        r["slug"] for r in reader.semantic_search("common", dataset="forskrifter")["results"]
    ] == ["forskact"]


def test_semantic_search_raises_when_no_embeddings_found(tmp_path: Path) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})

    with pytest.raises(CorpusNotFoundError, match="no embeddings found"):
        CorpusReader(tmp_path, embedder=_FakeEmbedder([1.0, 0.0, 0.0])).semantic_search("query")


def test_semantic_search_rejects_unknown_dataset(tmp_path: Path) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})
    _write_embedding_file(tmp_path, "lover", "x", [("1", [10, 0, 0])])

    with pytest.raises(CorpusNotFoundError, match="unknown dataset"):
        CorpusReader(
            tmp_path,
            embedder=_FakeEmbedder([1.0, 0.0, 0.0]),
        ).semantic_search("query", dataset="bogus")


def test_semantic_search_does_not_call_embedder_when_dataset_filter_has_no_hits(
    tmp_path: Path,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})
    _write_embedding_file(tmp_path, "lover", "x", [("1", [10, 0, 0])])
    embedder = _FakeEmbedder([1.0, 0.0, 0.0])

    out = CorpusReader(tmp_path, embedder=embedder).semantic_search(
        "query",
        dataset="forskrifter",
    )

    assert out["results"] == []
    # Pin the no-embeddings notice whole, not by the dataset substring (Theme 1).
    assert out["notice"] == (
        "no embedded sections available in dataset 'forskrifter'; "
        "embeddings may not be backfilled for it yet."
    )
    assert embedder.queries == []


def test_semantic_search_skips_corrupt_embedding_files(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="bad", title="Bad"),
            "nl-2": _record(slug="good", title="Good"),
        },
    )
    bad_path = tmp_path / "lover" / "embeddings" / "bad.bin"
    bad_path.parent.mkdir(parents=True, exist_ok=True)
    bad_path.write_bytes(b"not an embedding file")
    _write_embedding_file(tmp_path, "lover", "good", [("1", [10, 0, 0])])

    rows = CorpusReader(
        tmp_path,
        embedder=_FakeEmbedder([1.0, 0.0, 0.0]),
    ).semantic_search("query")["results"]

    assert [r["slug"] for r in rows] == ["good"]
    # The stderr warning is one of two traces that a document was dropped —
    # the other is the excluded['corrupt'] counter surfaced in the coverage
    # notice. This test pins the warning; the counter has its own coverage.
    # Pin the part mcp.py owns exactly — the trailing text is read_embeddings'
    # exception, and asserting it here would couple this test to that module's
    # wording for no gain.
    err = capsys.readouterr().err
    assert err.startswith("semantic_search: skipping corrupt bad.bin: ")
    assert err.endswith("\n")
    assert str(bad_path) in err


def test_semantic_search_flushes_the_corrupt_file_warning(tmp_path: Path) -> None:
    """Same reasoning as the _build_embedder warning: print(..., flush=True)
    calls the stream's own flush(), so a flush=False regression is observable
    without a subprocess."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="bad", title="Bad")})
    bad_path = tmp_path / "lover" / "embeddings" / "bad.bin"
    bad_path.parent.mkdir(parents=True, exist_ok=True)
    bad_path.write_bytes(b"not an embedding file")
    stderr = _FlushSpy()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(mcp_module.sys, "stderr", stderr)
        CorpusReader(tmp_path, embedder=_FakeEmbedder([1.0, 0.0, 0.0]))._load_embedding_index()

    assert stderr.flush_calls == 1


def test_semantic_search_flushes_the_dimension_mismatch_warning(tmp_path: Path) -> None:
    """The second warning in the same loop, for the same reason."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="legacy", title="Legacy")})
    _write_embedding_file(tmp_path, "lover", "legacy", [("1", [1, 2])])
    stderr = _FlushSpy()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(mcp_module.sys, "stderr", stderr)
        CorpusReader(tmp_path, embedder=_FakeEmbedder([1.0, 0.0, 0.0]))._load_embedding_index()

    assert stderr.flush_calls == 1


def test_embedding_index_skips_a_document_without_embeddings_and_keeps_the_rest(
    tmp_path: Path,
) -> None:
    """A document with no .bin must be skipped, not end the index build.

    This is the highest-traffic version of that invariant: a missing embedding
    file is the NORMAL state of a partially backfilled corpus, so `continue` ->
    `break` here would let the first un-embedded document silently truncate the
    index for every document after it.
    """
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="not-yet-embedded", title="Not yet"),
            "nl-2": _record(slug="good", title="Good"),
        },
    )
    # Only the second document gets an embedding file.
    _write_embedding_file(tmp_path, "lover", "good", [("1", [10, 0, 0])])

    rows = CorpusReader(
        tmp_path,
        embedder=_FakeEmbedder([1.0, 0.0, 0.0]),
    ).semantic_search("query")["results"]

    assert [r["slug"] for r in rows] == ["good"]


def test_embedding_index_skips_one_unresolvable_record_and_keeps_the_rest(
    tmp_path: Path,
) -> None:
    """A record whose source_dataset is unknown must be SKIPPED, not abort the
    whole index build. `continue` -> `break` there would silently drop every
    later document — the opposite of the documented "one bad file cannot block
    semantic_search across the rest of the corpus"."""
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="unresolvable", title="U", source_dataset="totally-unknown"),
            "nl-2": _record(slug="good", title="Good"),
        },
    )
    _write_embedding_file(tmp_path, "lover", "good", [("1", [10, 0, 0])])

    rows = CorpusReader(
        tmp_path,
        embedder=_FakeEmbedder([1.0, 0.0, 0.0]),
    ).semantic_search("query")["results"]

    assert [r["slug"] for r in rows] == ["good"]


def test_embedding_index_skips_one_escaping_record_and_keeps_the_rest(
    tmp_path: Path,
) -> None:
    """Same invariant for a slug whose .bin path escapes the corpus root. The
    slug needs enough '..' segments to leave the root — '../escape' resolves
    back inside it and never reaches this branch."""
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="../../../escape", title="E"),
            "nl-2": _record(slug="good", title="Good"),
        },
    )
    _write_embedding_file(tmp_path, "lover", "good", [("1", [10, 0, 0])])

    rows = CorpusReader(
        tmp_path,
        embedder=_FakeEmbedder([1.0, 0.0, 0.0]),
    ).semantic_search("query")["results"]

    assert [r["slug"] for r in rows] == ["good"]


def test_semantic_search_skips_embedding_files_with_wrong_dimension(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="current", title="Current"),
            "nl-2": _record(slug="legacy", title="Legacy"),
        },
    )
    good_vector = [10] + [0] * 3071
    _write_embedding_file(tmp_path, "lover", "current", [("1", good_vector)])
    _write_embedding_file(tmp_path, "lover", "legacy", [("2", [10, 0])])

    rows = CorpusReader(
        tmp_path,
        embedder=_FakeEmbedder([1.0] + [0.0] * 3071),
    ).semantic_search("query")["results"]

    assert [r["slug"] for r in rows] == ["current"]
    assert rows[0]["section_id"] == "1"
    stderr = capsys.readouterr().err
    assert "skipping legacy.bin with dim 2" in stderr
    assert "embedder expects 3072" in stderr
    assert "file is from an older model and will be re-embedded on next sync" in stderr
    assert stderr.rstrip().endswith("next sync")


def test_semantic_search_continues_after_wrong_dimension_file(
    tmp_path: Path,
) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="legacy", title="Legacy"),
            "nl-2": _record(slug="current", title="Current"),
        },
    )
    _write_embedding_file(tmp_path, "lover", "legacy", [("1", [10, 0])])
    _write_embedding_file(tmp_path, "lover", "current", [("2", [10, 0, 0])])

    rows = CorpusReader(
        tmp_path,
        embedder=_FakeEmbedder([1.0, 0.0, 0.0]),
    ).semantic_search("query")["results"]

    assert [r["slug"] for r in rows] == ["current"]
    assert rows[0]["section_id"] == "2"


@pytest.mark.parametrize("stale_count", [1, 2])
def test_semantic_search_raises_when_all_embedding_files_have_wrong_dimension(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    stale_count: int,
) -> None:
    records = {
        f"nl-{idx}": _record(slug=f"legacy-{idx}", title=f"Legacy {idx}")
        for idx in range(1, stale_count + 1)
    }
    _seed_corpus(tmp_path, records)
    for idx in range(1, stale_count + 1):
        _write_embedding_file(
            tmp_path,
            "lover",
            f"legacy-{idx}",
            [(str(idx), [10, 0])],
        )

    expected_message = (
        f"no usable embeddings: all {stale_count} .bin file(s) are from an older "
        "model with a different dimension. The sync's staleness check keys on "
        "content hash, not dimension, so it will not re-embed these on its own — "
        "delete the stale <dataset>/embeddings/*.bin and run 'lovspor sync' with "
        "OPENAI_API_KEY set (missing files are re-embedded), then 'git pull' in "
        "the corpus to refresh."
    )
    with pytest.raises(CorpusNotFoundError, match=rf"all {stale_count} \.bin file") as exc_info:
        CorpusReader(
            tmp_path,
            embedder=_FakeEmbedder([1.0, 0.0, 0.0]),
        ).semantic_search("query")

    assert str(exc_info.value) == expected_message
    stderr = capsys.readouterr().err
    for idx in range(1, stale_count + 1):
        assert f"skipping legacy-{idx}.bin with dim 2" in stderr


def test_semantic_search_no_embedding_files_uses_bootstrap_message(
    tmp_path: Path,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})
    reader = CorpusReader(tmp_path, embedder=_FakeEmbedder([1.0, 0.0, 0.0]))

    assert reader._stale_bin_count == 0
    with pytest.raises(CorpusNotFoundError) as exc_info:
        reader.semantic_search("query")

    message = str(exc_info.value)
    # Pin the operator remediation whole: a substring check passes against a
    # message mutated around the fragment it searches for (mutants 399-401,
    # 442-444). This is the instruction that gets embeddings turned on.
    assert message == (
        "no embeddings found in corpus; run 'lovspor sync' with OPENAI_API_KEY "
        "set to populate per-document .bin files, then 'git pull' in the "
        "corpus to refresh."
    )
    assert "older model" not in message  # the stale-bin branch must not fire
    assert reader._stale_bin_count == 0


def test_semantic_search_reuses_cached_embedding_index_and_stale_count(
    tmp_path: Path,
) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="legacy", title="Legacy"),
            "nl-2": _record(slug="current", title="Current"),
        },
    )
    _write_embedding_file(tmp_path, "lover", "legacy", [("1", [10, 0])])
    current_path = tmp_path / "lover" / "embeddings" / "current.bin"
    _write_embedding_file(tmp_path, "lover", "current", [("2", [10, 0, 0])])
    embedder = _FakeEmbedder([1.0, 0.0, 0.0])
    reader = CorpusReader(tmp_path, embedder=embedder)

    first_rows = reader.semantic_search("first")["results"]
    assert [row["slug"] for row in first_rows] == ["current"]
    assert first_rows[0]["section_id"] == "2"
    assert reader._stale_bin_count == 1

    current_path.unlink()
    second_rows = reader.semantic_search("second")["results"]

    assert [row["slug"] for row in second_rows] == ["current"]
    assert second_rows[0]["section_id"] == "2"
    assert reader._stale_bin_count == 1
    assert embedder.queries == ["first", "second"]


def test_semantic_search_empty_query_and_zero_limit_return_notice(tmp_path: Path) -> None:
    """Contract: empty results ALWAYS carry a notice explaining why —
    the AI must never have to guess whether nothing matched or the
    call itself was a no-op (Codex PR #63 round 1)."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})
    reader = CorpusReader(tmp_path, embedder=_FakeEmbedder([1.0, 0.0, 0.0]))

    empty_query = reader.semantic_search("")
    assert empty_query["results"] == []
    assert "empty" in (empty_query["notice"] or "")

    zero_limit = reader.semantic_search("query", limit=0)
    assert zero_limit["results"] == []
    assert "limit" in (zero_limit["notice"] or "")


def test_semantic_search_rejects_negative_limit(tmp_path: Path) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})

    with pytest.raises(ValueError, match="limit must be non-negative"):
        CorpusReader(
            tmp_path,
            embedder=_FakeEmbedder([1.0, 0.0, 0.0]),
        ).semantic_search("query", limit=-1)


# ---------- list_sections ----------


def test_list_sections_returns_toc_in_document_order(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={"skatteloven": _SAMPLE_BODY_WITH_SECTIONS},
    )
    toc = CorpusReader(tmp_path).list_sections("skatteloven")

    assert toc == [
        {
            "section_id": "1-1",
            "occurrence": 1,
            "heading": "§ 1-1. Virkeområde",
            "parent_chapter": "Kapittel 1. Alminnelige bestemmelser",
            "layer": "main",
            "kind": "section",
        },
        {
            "section_id": "1-2",
            "occurrence": 1,
            "heading": "§ 1-2. Hvem som pålegger skatt",
            "parent_chapter": "Kapittel 1. Alminnelige bestemmelser",
            "layer": "main",
            "kind": "section",
        },
        {
            # A non-§ heading is addressable content, not just a boundary.
            "section_id": "#subsection-grouping-without-section",
            "occurrence": 1,
            "heading": "Subsection grouping without section",
            "parent_chapter": "Kapittel 5. Alminnelig inntekt og fradragene",
            "layer": "main",
            "kind": "block",
        },
        {
            "section_id": "5-12",
            "occurrence": 1,
            "heading": "§ 5-12. Boligsparing for ungdom",
            "parent_chapter": "Kapittel 5. Alminnelig inntekt og fradragene",
            "layer": "main",
            "kind": "section",
        },
        {
            "section_id": "5-13",
            "occurrence": 1,
            "heading": "§ 5-13. Annet",
            "parent_chapter": "Kapittel 5. Alminnelig inntekt og fradragene",
            "layer": "main",
            "kind": "section",
        },
    ]


def test_list_sections_empty_act_returns_empty_list(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="tom-lov", title="Tom lov")},
        body_for={"tom-lov": "Ingen paragrafer her.\n"},
    )
    assert CorpusReader(tmp_path).list_sections("tom-lov") == []


def test_list_sections_unknown_slug_raises_with_recovery_hint(tmp_path: Path) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven-sktl", title="Skatteloven")})
    with pytest.raises(CorpusNotFoundError, match="no current law"):
        CorpusReader(tmp_path).list_sections("finnes-ikke")


def test_list_sections_does_not_load_full_body_index(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="skatteloven", title="Skatteloven"),
            "nl-2": _record(slug="annen-lov", title="Annen lov"),
        },
        body_for={"skatteloven": _SAMPLE_BODY_WITH_SECTIONS},
    )
    reader = CorpusReader(tmp_path)
    reader.list_sections("skatteloven")

    assert reader._body_index is None
    assert set(reader._doc_bodies) == {"skatteloven"}


# ---------- get_section ----------


_SAMPLE_BODY_WITH_SECTIONS = """\
## Kapittel 1. Alminnelige bestemmelser

### § 1-1. Virkeområde

(1) Denne lov gjelder formuesskatt til stat og kommune.

(2) Stortinget kan fastsette unntak.

### § 1-2. Hvem som pålegger skatt

Denne paragraf regulerer skattepliktens omfang.

## Kapittel 5. Alminnelig inntekt og fradragene

### Subsection grouping without section
### § 5-12. Boligsparing for ungdom

(1) Skattefradraget gis for sparing til bolig.

(2) Fradraget reduseres ved utbetaling.

### § 5-13. Annet
Innhold for § 5-13.
"""


def test_get_section_returns_expected_fields(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={"skatteloven": _SAMPLE_BODY_WITH_SECTIONS},
    )
    reader = CorpusReader(tmp_path)
    section = reader.get_section("skatteloven", "5-12")
    assert section["slug"] == "skatteloven"
    assert section["section_id"] == "5-12"
    assert section["heading"] == "§ 5-12. Boligsparing for ungdom"
    assert section["parent_chapter"] == "Kapittel 5. Alminnelig inntekt og fradragene"
    assert "Skattefradraget gis for sparing til bolig" in section["body"]
    assert "Fradraget reduseres ved utbetaling" in section["body"]
    assert section["cross_references"] == []
    # No cross-references -> no other act was read or parsed, and the
    # corpus-wide body index stayed untouched.
    assert set(reader._section_ids_cache) == {"skatteloven"}
    assert reader._body_index is None


@pytest.mark.parametrize(
    "raw_section_id",
    ["§ 5-12", "§5-12", "5-12.", " 5-12 ", "§ 5-12."],
)
def test_get_section_normalizes_section_id_forms(
    tmp_path: Path,
    raw_section_id: str,
) -> None:
    """AIs naturally write '§ 5-12' or '5-12.'; the bare id is the
    documented form but the obvious variants must not cost an error
    round trip. The response always carries the canonical bare id."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={"skatteloven": _SAMPLE_BODY_WITH_SECTIONS},
    )
    section = CorpusReader(tmp_path).get_section("skatteloven", raw_section_id)

    assert section["section_id"] == "5-12"
    assert section["heading"] == "§ 5-12. Boligsparing for ungdom"


def test_verify_quote_normalizes_section_id_forms(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={"skatteloven": _SAMPLE_BODY_WITH_SECTIONS},
    )
    out = CorpusReader(tmp_path).verify_quote(
        "skatteloven",
        "§ 5-12",
        "Skattefradraget gis for sparing til bolig",
    )

    assert out["verified"] is True
    assert out["section_id"] == "5-12"


def test_get_section_extracts_same_act_cross_references(tmp_path: Path) -> None:
    body = (
        "## Kapittel 1.\n\n"
        "### § 1-1. Main\n\n"
        "Se § 1-2 for definisjonen. Se også § 1-99 og deretter § 1-2 igjen.\n\n"
        "### § 1-2. Defined\n\n"
        "Target body.\n"
    )
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="egen-lov", title="Egen lov")},
        body_for={"egen-lov": body},
    )

    section = CorpusReader(tmp_path).get_section("egen-lov", "1-1")

    assert section["cross_references"] == [
        {
            "text": "§ 1-2",
            "target_slug": "egen-lov",
            "target_section_id": "1-2",
            "valid": True,
            "reason": None,
        },
        {
            "text": "§ 1-99",
            "target_slug": None,
            "target_section_id": "1-99",
            "valid": None,
            "reason": (
                "the text has no link that says which act it means, and § 1-99 is not in 'egen-lov'"
            ),
        },
    ]


def test_get_section_extracts_cross_act_references_from_slug_window(
    tmp_path: Path,
) -> None:
    current_body = (
        "## Kapittel 1.\n\n"
        "### § 1-1. Main\n\n"
        "Se § 2-1 i annen-lov. Brudd på § 9-9 i annen-lov er ugyldig.\n"
    )
    target_body = "## Kapittel 2.\n\n### § 2-1. Target\n\nTarget body.\n"
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="egen-lov", title="Egen lov"),
            "nl-2": _record(slug="annen-lov", title="Annen lov"),
        },
        body_for={
            "egen-lov": current_body,
            "annen-lov": target_body,
        },
    )

    section = CorpusReader(tmp_path).get_section("egen-lov", "1-1")

    assert section["cross_references"] == [
        {
            "text": "§ 2-1",
            "target_slug": "annen-lov",
            "target_section_id": "2-1",
            "valid": True,
            "reason": None,
        },
        {
            "text": "§ 9-9",
            "target_slug": None,
            "target_section_id": "9-9",
            "valid": None,
            "reason": (
                "the text has no link that says which act it means, and § 9-9 is not in 'annen-lov'"
            ),
        },
    ]


def test_get_section_keeps_adjacent_reference_contexts_separate(
    tmp_path: Path,
) -> None:
    current_body = (
        "## Kapittel 5.\n\n"
        "### § 5-12. Main\n\n"
        "Se § 5-13. Likevel kan det iht. § 9-3 i annen-lov gjelde unntak.\n\n"
        "### § 5-13. Same act target\n\n"
        "Same act body.\n"
    )
    target_body = "## Kapittel 9.\n\n### § 9-3. Cross act target\n\nCross act body.\n"
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="egen-lov", title="Egen lov"),
            "nl-2": _record(slug="annen-lov", title="Annen lov"),
        },
        body_for={
            "egen-lov": current_body,
            "annen-lov": target_body,
        },
    )

    section = CorpusReader(tmp_path).get_section("egen-lov", "5-12")

    assert section["cross_references"] == [
        {
            "text": "§ 5-13",
            "target_slug": "egen-lov",
            "target_section_id": "5-13",
            "valid": True,
            "reason": None,
        },
        {
            "text": "§ 9-3",
            "target_slug": "annen-lov",
            "target_section_id": "9-3",
            "valid": True,
            "reason": None,
        },
    ]


def test_get_section_slug_before_next_reference_does_not_leak_backward(
    tmp_path: Path,
) -> None:
    current_body = (
        "## Kapittel 5.\n\n"
        "### § 5-12. Main\n\n"
        "Se § 5-13. Etter annen-lov § 9-3.\n\n"
        "### § 5-13. Same act target\n\n"
        "Same act body.\n"
    )
    target_body = "## Kapittel 9.\n\n### § 9-3. Cross act target\n\nCross act body.\n"
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="egen-lov", title="Egen lov"),
            "nl-2": _record(slug="annen-lov", title="Annen lov"),
        },
        body_for={
            "egen-lov": current_body,
            "annen-lov": target_body,
        },
    )

    section = CorpusReader(tmp_path).get_section("egen-lov", "5-12")

    assert section["cross_references"] == [
        {
            "text": "§ 5-13",
            "target_slug": "egen-lov",
            "target_section_id": "5-13",
            "valid": True,
            "reason": None,
        },
        {
            "text": "§ 9-3",
            "target_slug": "annen-lov",
            "target_section_id": "9-3",
            "valid": True,
            "reason": None,
        },
    ]


def test_get_section_keeps_three_reference_contexts_separate(
    tmp_path: Path,
) -> None:
    current_body = (
        "## Kapittel 5.\n\n"
        "### § 5-12. Main\n\n"
        "Se § 5-13. Likevel kan § 9-3 i annen-lov gjelde. "
        f"{'fylltekst ' * 12}Se også § 5-14.\n\n"
        "### § 5-13. First same act target\n\n"
        "First target body.\n\n"
        "### § 5-14. Second same act target\n\n"
        "Second target body.\n"
    )
    target_body = "## Kapittel 9.\n\n### § 9-3. Cross act target\n\nCross act body.\n"
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="egen-lov", title="Egen lov"),
            "nl-2": _record(slug="annen-lov", title="Annen lov"),
        },
        body_for={
            "egen-lov": current_body,
            "annen-lov": target_body,
        },
    )

    section = CorpusReader(tmp_path).get_section("egen-lov", "5-12")

    assert section["cross_references"] == [
        {
            "text": "§ 5-13",
            "target_slug": "egen-lov",
            "target_section_id": "5-13",
            "valid": True,
            "reason": None,
        },
        {
            "text": "§ 9-3",
            "target_slug": "annen-lov",
            "target_section_id": "9-3",
            "valid": True,
            "reason": None,
        },
        {
            "text": "§ 5-14",
            "target_slug": "egen-lov",
            "target_section_id": "5-14",
            "valid": True,
            "reason": None,
        },
    ]


def test_get_section_cross_ref_context_excludes_eighty_first_char(
    tmp_path: Path,
) -> None:
    current_body = (
        "## Kapittel 1.\n\n"
        "### § 1-1. Main\n\n"
        f"x{' ' * 80}§ 1-2 omtales her.\n\n"
        "### § 1-2. Same act target\n\n"
        "Target body.\n"
    )
    other_body = "## Kapittel 1.\n\n### § 9-9. Other target\n\nOther body.\n"
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="egen-lov", title="Egen lov"),
            "nl-2": _record(slug="x", title="X"),
        },
        body_for={
            "egen-lov": current_body,
            "x": other_body,
        },
    )

    section = CorpusReader(tmp_path).get_section("egen-lov", "1-1")

    assert section["cross_references"] == [
        {
            "text": "§ 1-2",
            "target_slug": "egen-lov",
            "target_section_id": "1-2",
            "valid": True,
            "reason": None,
        },
    ]


def test_get_section_first_reference_context_can_start_at_body_start(
    tmp_path: Path,
) -> None:
    current_body = "## Kapittel 1.\n\n### § 1-1. Main\n\nx § 9-9 omtales her.\n"
    other_body = "## Kapittel 9.\n\n### § 9-9. Other target\n\nOther body.\n"
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="egen-lov", title="Egen lov"),
            "nl-2": _record(slug="x", title="X"),
        },
        body_for={
            "egen-lov": current_body,
            "x": other_body,
        },
    )

    section = CorpusReader(tmp_path).get_section("egen-lov", "1-1")

    assert section["cross_references"] == [
        {
            "text": "§ 9-9",
            "target_slug": "x",
            "target_section_id": "9-9",
            "valid": True,
            "reason": None,
        },
    ]


def test_get_section_second_reference_does_not_scan_before_previous_ref(
    tmp_path: Path,
) -> None:
    current_body = "## Kapittel 1.\n\n### § 1-1. Main\n\nannen-lov § 5-13. Se § 9-3 i kort-lov.\n"
    first_target_body = "## Kapittel 5.\n\n### § 5-13. First target\n\nFirst body.\n"
    second_target_body = "## Kapittel 9.\n\n### § 9-3. Second target\n\nSecond body.\n"
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="egen-lov", title="Egen lov"),
            "nl-2": _record(slug="annen-lov", title="Annen lov"),
            "nl-3": _record(slug="kort-lov", title="Kort lov"),
        },
        body_for={
            "egen-lov": current_body,
            "annen-lov": first_target_body,
            "kort-lov": second_target_body,
        },
    )

    section = CorpusReader(tmp_path).get_section("egen-lov", "1-1")
    second_ref = next(
        ref for ref in section["cross_references"] if ref["target_section_id"] == "9-3"
    )

    assert second_ref == {
        "text": "§ 9-3",
        "target_slug": "kort-lov",
        "target_section_id": "9-3",
        "valid": True,
        "reason": None,
    }


def test_get_section_prefers_longest_slug_token_in_reference_window(
    tmp_path: Path,
) -> None:
    current_body = "## Kapittel 1.\n\n### § 1-1. Main\n\nSe § 9-1 i lov lang-lov.\n"
    short_body = "## Kapittel 9.\n\n### § 9-2. Short target\n\nShort body.\n"
    long_body = "## Kapittel 9.\n\n### § 9-1. Long target\n\nLong body.\n"
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="egen-lov", title="Egen lov"),
            "nl-2": _record(slug="lov", title="Lov"),
            "nl-3": _record(slug="lang-lov", title="Lang lov"),
        },
        body_for={
            "egen-lov": current_body,
            "lov": short_body,
            "lang-lov": long_body,
        },
    )

    section = CorpusReader(tmp_path).get_section("egen-lov", "1-1")

    assert section["cross_references"] == [
        {
            "text": "§ 9-1",
            "target_slug": "lang-lov",
            "target_section_id": "9-1",
            "valid": True,
            "reason": None,
        },
    ]


def test_get_section_reuses_cached_section_ids_for_cross_references(
    tmp_path: Path,
) -> None:
    body = "## Kapittel 1.\n\n### § 1-1. Main\n\nSe § 1-2.\n\n### § 1-2. Target\n\nTarget body.\n"
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="egen-lov", title="Egen lov")},
        body_for={"egen-lov": body},
    )
    reader = CorpusReader(tmp_path)

    first_section = reader.get_section("egen-lov", "1-1")
    assert first_section["cross_references"][0]["valid"] is True
    cached_ids = reader._section_ids_cache["egen-lov"]

    second_section = reader.get_section("egen-lov", "1-1")

    assert second_section["cross_references"] == first_section["cross_references"]
    assert reader._section_ids_cache["egen-lov"] is cached_ids


def test_get_section_does_not_load_full_body_index(tmp_path: Path) -> None:
    """A point lookup must read only its own doc's file — never pay
    the corpus-wide body-index load that search_body needs."""
    body = "## Kapittel 1.\n\n### § 1-1. Main\n\nSe § 1-2 i annen-lov.\n\n### § 1-2. T\n\nB.\n"
    other = "## Kapittel 1.\n\n### § 1-2. Other\n\nOther body.\n"
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="egen-lov", title="Egen lov"),
            "nl-2": _record(slug="annen-lov", title="Annen lov"),
            "nl-3": _record(slug="untouched-lov", title="Untouched"),
        },
        body_for={"egen-lov": body, "annen-lov": other, "untouched-lov": other},
    )
    reader = CorpusReader(tmp_path)

    section = reader.get_section("egen-lov", "1-1")

    assert section["cross_references"][0]["target_slug"] == "annen-lov"
    assert section["cross_references"][0]["valid"] is True
    assert reader._body_index is None
    # Only the two acts involved in the lookup were read and parsed.
    assert set(reader._section_ids_cache) == {"egen-lov", "annen-lov"}
    assert set(reader._doc_bodies) == {"egen-lov", "annen-lov"}


def test_extract_cross_references_leaves_a_section_of_an_unknown_act_open() -> None:
    nothing = SectionIndex(ids=set(), complete=True)
    refs = _extract_cross_references(
        "Se § 1-1.", "missing-lov", KnownActs({}), lambda _slug: nothing
    )
    assert refs == [
        {
            "text": "§ 1-1",
            "target_slug": None,
            "target_section_id": "1-1",
            "valid": None,
            "reason": (
                "the text has no link that says which act it means, "
                "and § 1-1 is not in 'missing-lov'"
            ),
        },
    ]


def test_compute_match_owner_starts_detects_first_adjacent_slug_owner() -> None:
    body = "Se § 5-13. Etter annen-lov § 9-3."
    matches = reference_marks(body)

    owners = _compute_match_owner_starts(body.lower(), matches, {"annen-lov"})

    assert owners == {0: body.index("annen-lov")}


def test_compute_match_owner_starts_ignores_unknown_slug_shaped_filler() -> None:
    body = "Se § 5-13 samt § 9-3."
    matches = reference_marks(body)

    owners = _compute_match_owner_starts(body.lower(), matches, {"annen-lov"})

    assert owners == {}


def test_compute_match_owner_starts_continues_after_pair_without_owner() -> None:
    body = "Se § 1-1 og § 2-1. Deretter annen-lov § 9-3."
    matches = reference_marks(body)

    owners = _compute_match_owner_starts(body.lower(), matches, {"annen-lov"})

    assert owners == {1: body.index("annen-lov")}


def test_compute_match_owner_starts_requires_owner_immediately_before_section() -> None:
    body = "Se § 5-13. Etter annen-lov gjelder § 9-3."
    matches = reference_marks(body)

    owners = _compute_match_owner_starts(body.lower(), matches, {"annen-lov"})

    assert owners == {}


def test_get_section_body_excludes_next_section(tmp_path: Path) -> None:
    """Section body must end at the next ### or ## heading. § 5-12's
    body must NOT contain content from § 5-13 that follows."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={"skatteloven": _SAMPLE_BODY_WITH_SECTIONS},
    )
    section = CorpusReader(tmp_path).get_section("skatteloven", "5-12")
    assert "Annet" not in section["body"]
    assert "§ 5-13" not in section["body"]
    assert "Innhold for § 5-13" not in section["body"]


def test_get_section_body_excludes_next_chapter(tmp_path: Path) -> None:
    """Section body must end at the next ## chapter heading too."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={"skatteloven": _SAMPLE_BODY_WITH_SECTIONS},
    )
    section = CorpusReader(tmp_path).get_section("skatteloven", "1-2")
    assert "Kapittel 5" not in section["body"]
    assert "Skattefradraget" not in section["body"]


def test_get_section_handles_single_number_section(tmp_path: Path) -> None:
    """Acts with a single chapter use plain ``§ N`` (e.g.
    ``§ 1. Lovens virkeområde`` in Statsforetaksloven)."""
    body = (
        "## Kapittel 1.\n\n"
        "### § 1. Lovens virkeområde\n\n"
        "Denne lov gjelder statsforetak.\n\n"
        "### § 2. Definisjoner\n\n"
        "I denne lov forstås.\n"
    )
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="statsforetaksloven", title="Statsforetaksloven")},
        body_for={"statsforetaksloven": body},
    )
    section = CorpusReader(tmp_path).get_section("statsforetaksloven", "1")
    assert section["section_id"] == "1"
    assert "Denne lov gjelder statsforetak" in section["body"]


def test_get_section_handles_letter_suffix(tmp_path: Path) -> None:
    """Some sections use a letter suffix (e.g. ``§ 5-12a``) when the
    legislator inserted a section without renumbering siblings."""
    body = (
        "## Kapittel 5.\n\n"
        "### § 5-12. Original\nOriginal content.\n\n"
        "### § 5-12a. Inserted later\n\nLetter suffix content.\n"
    )
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={"skatteloven": body},
    )
    section = CorpusReader(tmp_path).get_section("skatteloven", "5-12a")
    assert section["heading"] == "§ 5-12a. Inserted later"
    assert "Letter suffix content" in section["body"]


def test_get_section_subsection_grouping_is_boundary(tmp_path: Path) -> None:
    """A ``### Title`` heading without ``§`` (e.g. a subsection
    grouping) closes the previous section but does not open a new
    one. Content between the grouping and the next ``### §`` is not
    attributed to any section."""
    body = (
        "## Kapittel 2.\n\n"
        "### § 2-5. Foo\nFoo body.\n\n"
        "### Subsection grouping\n"
        "Orphan content here.\n\n"
        "### § 2-10. Bar\nBar body.\n"
    )
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        body_for={"x": body},
    )
    reader = CorpusReader(tmp_path)
    foo = reader.get_section("x", "2-5")
    assert foo["body"] == "Foo body."
    bar = reader.get_section("x", "2-10")
    assert bar["body"] == "Bar body."
    # Orphan content was attributed to neither section.
    assert "Orphan" not in foo["body"]
    assert "Orphan" not in bar["body"]


def test_get_section_handles_empty_body(tmp_path: Path) -> None:
    """A section with no content between its heading and the next
    boundary returns an empty body, not a crash."""
    body = (
        "## Kapittel 1.\n\n### § 1-1. Heading only\n\n### § 1-2. Has content\nReal content here.\n"
    )
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        body_for={"x": body},
    )
    section = CorpusReader(tmp_path).get_section("x", "1-1")
    assert section["body"] == ""
    assert section["heading"] == "§ 1-1. Heading only"


def test_get_section_raises_with_available_list_when_section_missing(
    tmp_path: Path,
) -> None:
    """Codex-suggested UX: error message lists available section ids
    in natural order so the AI can recover without a separate
    get_law call."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={"skatteloven": _SAMPLE_BODY_WITH_SECTIONS},
    )
    with pytest.raises(CorpusNotFoundError) as exc_info:
        CorpusReader(tmp_path).get_section("skatteloven", "5-99")
    msg = str(exc_info.value)
    assert msg == (
        "section '5-99' not found in 'skatteloven'; "
        "available: § 1-1, § 1-2, § 5-12, § 5-13; "
        "1 non-§ content block(s) — call list_sections to see them"
    )


def test_get_section_missing_message_when_act_has_no_sections(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        body_for={"x": "## Kapittel uten paragrafer\nBare tekst."},
    )

    with pytest.raises(CorpusNotFoundError) as exc_info:
        CorpusReader(tmp_path).get_section("x", "1-1")

    assert str(exc_info.value) == (
        "section '1-1' not found in 'x'; available: (no sections in this act)"
    )


def test_get_section_natural_order_in_error_message(tmp_path: Path) -> None:
    """Available list must order ``5-2``, ``5-10``, ``5-11`` numerically
    rather than lexicographically — otherwise '5-10' would sort before
    '5-2' and confuse the AI."""
    body = (
        "## Kapittel 5.\n\n"
        "### § 5-1. A\nA.\n"
        "### § 5-2. B\nB.\n"
        "### § 5-10. C\nC.\n"
        "### § 5-11. D\nD.\n"
    )
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        body_for={"x": body},
    )
    with pytest.raises(CorpusNotFoundError) as exc_info:
        CorpusReader(tmp_path).get_section("x", "5-99")
    msg = str(exc_info.value)
    assert msg.index("§ 5-2") < msg.index("§ 5-10")
    assert msg.index("§ 5-10") < msg.index("§ 5-11")


def test_get_section_raises_for_unknown_slug(tmp_path: Path) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="real", title="Real")})
    with pytest.raises(CorpusNotFoundError, match="no current law"):
        CorpusReader(tmp_path).get_section("not-a-slug", "1-1")


def test_get_section_handles_untitled_legal_article_heading(tmp_path: Path) -> None:
    """Codex PR-B regression. Lovdata's source XML sometimes ships
    a ``legalArticleValue`` with no accompanying ``title`` field,
    in which case the renderer emits a bare ``### § N`` heading
    (no dot, no title text). The previous regex required ``\\.\\s+title``
    so these sections were invisible to get_section even though they
    exist in the rendered Markdown."""
    body = "## Kapittel 1.\n\n### § 5\n\nBody text here.\n\n### § 6\n\nMore body.\n"
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        body_for={"x": body},
    )
    section = CorpusReader(tmp_path).get_section("x", "5")
    assert section["section_id"] == "5"
    assert section["heading"] == "§ 5"
    assert section["body"] == "Body text here."


def test_get_section_available_list_with_letter_suffix_siblings_does_not_crash(
    tmp_path: Path,
) -> None:
    """Codex PR-B regression. When an act contains both ``§ 5-12``
    (numeric tail) and ``§ 5-12a`` (letter-suffix tail) and the AI
    asks for a missing section, the available-sections recovery
    message used to crash with TypeError because the natural-key
    sort mixed (5, 12) with (5, '12a'). The fix tags each segment
    with a numeric / string discriminator so comparisons stay
    type-homogeneous; numbers always sort before strings within a
    chapter."""
    body = (
        "## Kapittel 5.\n\n"
        "### § 5-2. Foo\nFoo.\n"
        "### § 5-12. Bar\nBar.\n"
        "### § 5-12a. Inserted\nInserted.\n"
    )
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        body_for={"x": body},
    )
    with pytest.raises(CorpusNotFoundError) as exc_info:
        CorpusReader(tmp_path).get_section("x", "5-99")
    msg = str(exc_info.value)
    # Order pinned: 5-2 < 5-12 (numeric) < 5-12a (letter suffix sorts last
    # within the same chapter because string > int under our key).
    assert msg.index("§ 5-2") < msg.index("§ 5-12")
    assert msg.index("§ 5-12") < msg.index("§ 5-12a")


def test_get_section_uses_cached_body_index_without_frontmatter(
    tmp_path: Path,
) -> None:
    """get_section reuses _load_body_index, so the parser only sees
    body content (frontmatter + H1 already stripped). A frontmatter
    field that happened to look like a section heading must not be
    parsed as one."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={"skatteloven": _SAMPLE_BODY_WITH_SECTIONS},
    )
    raw = (tmp_path / "lover" / "skatteloven.md").read_text(encoding="utf-8")
    # Inject a fake section heading INTO the frontmatter — must not be
    # picked up by the section parser.
    patched = raw.replace("id: nl-1\n", "id: nl-1\n### § 99-99. Fake\n")
    (tmp_path / "lover" / "skatteloven.md").write_text(patched, encoding="utf-8")
    with pytest.raises(CorpusNotFoundError):
        CorpusReader(tmp_path).get_section("skatteloven", "99-99")


# ---------- validate_citation ----------


def _seed_for_citation(tmp_path: Path) -> CorpusReader:
    """Set up a corpus with skatteloven-sktl + opplaeringslova having
    real sections, so citation validation has something to resolve
    against."""
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="skatteloven-sktl", title="Skatteloven"),
            "nl-2": _record(slug="opplaeringslova", title="Opplæringslova"),
        },
        body_for={
            "skatteloven-sktl": (
                "## Kapittel 5.\n\n### § 5-12. Boligsparing\nContent.\n### § 5-13. Annet\nMore.\n"
            ),
            "opplaeringslova": ("## Kapittel 1.\n\n### § 1-1. Virkeområde\nContent.\n"),
        },
    )
    return CorpusReader(tmp_path)


def test_validate_citation_valid_with_slug_and_section(tmp_path: Path) -> None:
    result = _seed_for_citation(tmp_path).validate_citation("§ 5-12 skatteloven-sktl")
    assert result["valid"] is True
    assert result["slug"] == "skatteloven-sktl"
    assert result["section_id"] == "5-12"
    assert result["heading"] == "§ 5-12. Boligsparing"
    assert result["reason"] is None


def test_validate_citation_accepts_reverse_order(tmp_path: Path) -> None:
    """Citation with slug FIRST then § id — Norwegian convention varies."""
    result = _seed_for_citation(tmp_path).validate_citation("skatteloven-sktl § 5-12")
    assert result["valid"] is True
    assert result["slug"] == "skatteloven-sktl"
    assert result["section_id"] == "5-12"


def test_validate_citation_accepts_norwegian_filler_word(tmp_path: Path) -> None:
    """``§ 5-12 i skatteloven-sktl`` — Norwegian for 'in'."""
    result = _seed_for_citation(tmp_path).validate_citation(
        "§ 5-12 i skatteloven-sktl",
    )
    assert result["valid"] is True


def test_validate_citation_accepts_no_space_between_paragraph_and_id(
    tmp_path: Path,
) -> None:
    """``§5-12`` (no space) is also valid Norwegian shorthand."""
    result = _seed_for_citation(tmp_path).validate_citation("§5-12 skatteloven-sktl")
    assert result["valid"] is True
    assert result["section_id"] == "5-12"


def test_validate_citation_slug_only_is_valid(tmp_path: Path) -> None:
    """A bare slug (no §) is valid as long as the slug is known —
    the user is referring to the whole act."""
    result = _seed_for_citation(tmp_path).validate_citation("skatteloven-sktl")
    assert result["valid"] is True
    assert result["slug"] == "skatteloven-sktl"
    assert result["section_id"] is None
    assert result["heading"] is None
    assert set(result) == {"valid", "slug", "section_id", "heading", "reason"}
    assert result["reason"] is None


def test_validate_citation_unknown_slug_is_invalid(tmp_path: Path) -> None:
    """A near miss ('skattelov') never fuzzy-matches 'skatteloven-sktl'
    (Q2=A): only an exact slug or an exact short name resolves (#585)."""
    result = _seed_for_citation(tmp_path).validate_citation("§ 5-12 skattelov")
    assert result["valid"] is False
    assert result["slug"] is None
    assert result["section_id"] == "5-12"
    assert "ambiguous" in result["reason"].lower()


# --- short names and abbreviations (#585) ---------------------------------------


def test_validate_citation_resolves_the_short_name_without_the_abbreviation(
    tmp_path: Path,
) -> None:
    """'skatteloven § 5-12' is how a person writes it; the slug carries
    Lovdata's abbreviation ('skatteloven-sktl')."""
    result = _seed_for_citation(tmp_path).validate_citation("skatteloven § 5-12")
    assert result == {
        "valid": True,
        "slug": "skatteloven-sktl",
        "section_id": "5-12",
        "heading": "§ 5-12. Boligsparing",
        "reason": None,
    }


def test_validate_citation_resolves_the_abbreviation_written_with_its_dot(
    tmp_path: Path,
) -> None:
    result = _seed_for_citation(tmp_path).validate_citation("sktl. § 5-12")
    assert result["valid"] is True
    assert result["slug"] == "skatteloven-sktl"
    assert result["heading"] == "§ 5-12. Boligsparing"


def test_validate_citation_abbreviation_without_its_dot_is_not_an_act(tmp_path: Path) -> None:
    """Without the dot a short token is a word, not an abbreviation."""
    result = _seed_for_citation(tmp_path).validate_citation("sktl § 5-12")
    assert result["valid"] is False
    assert result["slug"] is None
    assert result["reason"].startswith("ambiguous citation: § 5-12 found but no act identifier")


def test_validate_citation_short_name_is_the_whole_kortform(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="plan-og-bygningsloven-pbl", title="Plan- og bygningsloven")},
        body_for={"plan-og-bygningsloven-pbl": "### § 1-1. Formål\nContent.\n"},
    )
    reader = CorpusReader(tmp_path)
    assert reader.validate_citation("plan-og-bygningsloven § 1-1")["valid"] is True
    assert reader.validate_citation("bygningsloven § 1-1")["valid"] is False
    assert reader.validate_citation("pbl. § 1-1")["slug"] == "plan-og-bygningsloven-pbl"


def test_validate_citation_short_name_never_prefix_matches(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="folketrygdloven-ftrl", title="Folketrygdloven"),
            "nl-2": _record(slug="folketrygdfondloven", title="Folketrygdfondloven"),
        },
    )
    result = CorpusReader(tmp_path).validate_citation("folketrygd § 8-18")
    assert result["valid"] is False
    assert result["slug"] is None


def test_validate_citation_short_name_naming_several_acts_stays_refused(
    tmp_path: Path,
) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="skatteloven-sktl", title="Skatteloven"),
            "nl-2": _record(slug="skatteloven-2", title="Skatteloven (gammel)"),
        },
    )
    result = CorpusReader(tmp_path).validate_citation("skatteloven § 5-12")
    assert result == {
        "valid": False,
        "slug": None,
        "section_id": "5-12",
        "heading": None,
        "reason": (
            "ambiguous citation: 'skatteloven' names 2 acts: skatteloven-sktl, "
            "skatteloven-2; cite the canonical slug"
        ),
    }


def test_validate_citation_of_two_acts_checks_the_one_beside_the_section(
    tmp_path: Path,
) -> None:
    result = _seed_for_citation(tmp_path).validate_citation(
        "skatteloven § 5-12, jf. opplaeringslova"
    )
    # opplaeringslova is itself a slug, but the § stands beside the other act.
    assert (result["valid"], result["slug"]) == (True, "skatteloven-sktl")
    assert result["not_checked"] == "opplaeringslova"
    _seed_corpus(
        tmp_path / "two",
        {
            "nl-1": _record(slug="skatteloven-sktl", title="Skatteloven"),
            "nl-2": _record(slug="husleieloven-husll", title="Husleieloven"),
        },
    )
    result = CorpusReader(tmp_path / "two").validate_citation("skatteloven § 5-12, husll.")
    assert result["valid"] is False
    assert result["reason"] == (
        "ambiguous citation: it names more than one act (husleieloven-husll, skatteloven-sktl); "
        "check one act and one § at a time"
    )


def test_get_section_resolves_the_short_name_to_the_canonical_slug(tmp_path: Path) -> None:
    section = _seed_for_citation(tmp_path).get_section("skatteloven", "5-12")
    assert section["slug"] == "skatteloven-sktl"
    assert section["heading"] == "§ 5-12. Boligsparing"


def test_get_section_resolves_the_abbreviation_written_with_its_dot(tmp_path: Path) -> None:
    section = _seed_for_citation(tmp_path).get_section("sktl.", "5-12")
    assert section["slug"] == "skatteloven-sktl"


def test_get_law_short_name_naming_several_acts_is_refused_with_its_candidates(
    tmp_path: Path,
) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="skatteloven-sktl", title="Skatteloven"),
            "nl-2": _record(slug="skatteloven-2", title="Skatteloven (gammel)"),
        },
    )
    with pytest.raises(CorpusNotFoundError) as exc_info:
        CorpusReader(tmp_path).get_law("skatteloven")
    assert str(exc_info.value) == (
        "short name 'skatteloven' names 2 laws: skatteloven-sktl, skatteloven-2; "
        "cite the canonical slug"
    )


def test_validate_citation_paragraph_only_is_ambiguous(tmp_path: Path) -> None:
    """``§ 5-12`` without an act identifier is invalid because many
    acts have a section by that id — the AI can't be confirmed
    referring to a specific one."""
    result = _seed_for_citation(tmp_path).validate_citation("§ 5-12")
    assert result["valid"] is False
    assert result["slug"] is None
    assert result["section_id"] == "5-12"
    assert set(result) == {"valid", "slug", "section_id", "heading", "reason"}
    assert result["heading"] is None
    assert result["reason"] == (
        "ambiguous citation: § 5-12 found but no act identifier; "
        "many acts have a section by that id"
    )


def test_validate_citation_unparseable_returns_invalid(tmp_path: Path) -> None:
    """No § and no known slug → can't parse anything useful."""
    result = _seed_for_citation(tmp_path).validate_citation("just some prose")
    assert result["valid"] is False
    assert result["slug"] is None
    assert result["section_id"] is None
    assert set(result) == {"valid", "slug", "section_id", "heading", "reason"}
    assert result["heading"] is None
    assert result["reason"] == (
        "could not parse citation 'just some prose': no § id and no known slug found"
    )


def test_validate_citation_unknown_section_returns_helpful_error(
    tmp_path: Path,
) -> None:
    """Section that doesn't exist in the matched act → invalid +
    available-sections list quoted from get_section."""
    result = _seed_for_citation(tmp_path).validate_citation(
        "§ 5-99 skatteloven-sktl",
    )
    assert result["valid"] is False
    assert result["slug"] == "skatteloven-sktl"
    assert result["section_id"] == "5-99"
    assert set(result) == {"valid", "slug", "section_id", "heading", "reason"}
    assert result["heading"] is None
    assert "5-99" in result["reason"]
    assert "§ 5-12" in result["reason"]


def _seed_for_id_shapes(tmp_path: Path) -> CorpusReader:
    """One act carrying every citation-relevant id shape the corpus attests:
    spaced suffix (§ 9 a — forsikringslovvalgsloven), a genuine `` i`` suffix
    (§ 14 i — politiloven), multi-letter adjacent suffixes (§ 17a/§ 17aa —
    sanksjonsforskrift-ukraina), and the letter-led § x-1
    (forskrift-om-kulturhistoriske-eiendommer, Kapittel X)."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="formlov", title="Formlov")},
        body_for={
            "formlov": (
                "## Kapittel 1.\n\n"
                "### § 9. Grunnregel\nA.\n"
                "### § 9 a. Utvidelse\nB.\n"
                "### § 12. Saksbehandling\nC.\n"
                "### § 14 i. Forskriftshjemmel\nD.\n"
                "### § 17a. Første\nE.\n"
                "### § 17aa. Andre\nF.\n\n"
                "## Kapittel X. Ikraftsetting\n\n"
                "### § x-1. Ikraftsetting\nG.\n"
            ),
        },
    )
    return CorpusReader(tmp_path)


def test_validate_citation_letter_led_id_is_preserved(tmp_path: Path) -> None:
    """The old private pattern ([\\d-]+[a-z]?) could not read § x-1 at all —
    production returned valid:true with section_id null for the whole
    citation, silently dropping the section claim."""
    result = _seed_for_id_shapes(tmp_path).validate_citation("§ x-1 formlov")
    assert result["valid"] is True
    assert result["section_id"] == "x-1"
    assert result["heading"] == "§ x-1. Ikraftsetting"


def test_validate_citation_spaced_suffix_is_not_truncated(tmp_path: Path) -> None:
    """§ 9 a used to extract as '9' and validate § 9 — the validator
    confirming a DIFFERENT section than the one cited."""
    result = _seed_for_id_shapes(tmp_path).validate_citation("§ 9 a formlov")
    assert result["valid"] is True
    assert result["section_id"] == "9 a"
    assert result["heading"] == "§ 9 a. Utvidelse"


def test_validate_citation_adjacent_suffix_folds_to_the_same_section(tmp_path: Path) -> None:
    result = _seed_for_id_shapes(tmp_path).validate_citation("§ 9a formlov")
    assert result["valid"] is True
    assert result["heading"] == "§ 9 a. Utvidelse"


def test_validate_citation_multi_letter_suffix_is_not_truncated(tmp_path: Path) -> None:
    """§ 17aa used to extract as '17a' — with both sections real
    (sanksjonsforskrift-ukraina has exactly this neighbourhood), the old
    pattern validated the wrong one."""
    result = _seed_for_id_shapes(tmp_path).validate_citation("§ 17aa formlov")
    assert result["valid"] is True
    assert result["heading"] == "§ 17aa. Andre"


def test_validate_citation_preposition_i_still_reads_as_filler(tmp_path: Path) -> None:
    """§ 12 i formlov — the act has no § 12 i, so the longest read fails and
    the `` i`` tail is re-read as the preposition. Existing behaviour
    preserved."""
    result = _seed_for_id_shapes(tmp_path).validate_citation("§ 12 i formlov")
    assert result["valid"] is True
    assert result["section_id"] == "12"
    assert result["heading"] == "§ 12. Saksbehandling"


def test_validate_citation_genuine_i_suffix_wins_over_the_preposition(tmp_path: Path) -> None:
    """politiloven really has § 14 i. When the longest read exists in the
    cited act it wins — the citation is ambiguous to a human reader too, and
    the returned heading makes the chosen reading visible."""
    result = _seed_for_id_shapes(tmp_path).validate_citation("§ 14 i formlov")
    assert result["valid"] is True
    assert result["section_id"] == "14 i"
    assert result["heading"] == "§ 14 i. Forskriftshjemmel"


def test_validate_citation_missing_spaced_suffix_fails_closed(tmp_path: Path) -> None:
    """§ 9 a cited against an act that only has § 9: never confirm the
    shorter neighbour. Invalid, with the available-sections message."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="smallov", title="Smallov")},
        body_for={"smallov": "## Kapittel 1.\n\n### § 9. Eneste\nA.\n"},
    )
    result = CorpusReader(tmp_path).validate_citation("§ 9 a smallov")
    assert result["valid"] is False
    assert result["section_id"] == "9 a"
    assert result["heading"] is None
    assert "§ 9" in result["reason"]


def test_validate_citation_duplicate_id_is_invalid_not_an_exception(tmp_path: Path) -> None:
    """Codex (PR #182): an act really can carry two sections with one id
    (førerkortforskriften's vedlegg both open with § 1). get_section raises
    CorpusAmbiguousSectionError, but validate_citation promises a result
    dict — the citation names a real id without singling out one section,
    the same failure class as a §-only citation."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="dobbeltlov", title="Dobbeltlov")},
        body_for={
            "dobbeltlov": (
                "## Vedlegg 1.\n\n### § 2. Første\nA.\n\n## Vedlegg 2.\n\n### § 2. Andre\nB.\n"
            ),
        },
    )
    result = CorpusReader(tmp_path).validate_citation("§ 2 dobbeltlov")
    assert result["valid"] is False
    assert result["section_id"] == "2"
    assert result["heading"] is None
    assert "ambiguous" in result["reason"]
    assert "occurrence" in result["reason"]


def test_validate_citation_refuses_range_citations(tmp_path: Path) -> None:
    """§§ 6-8 is a range; validating '6-8' as chapter-6-section-8 would
    confirm something the caller never cited."""
    result = _seed_for_id_shapes(tmp_path).validate_citation("§§ 6-8 formlov")
    assert result["valid"] is False
    assert result["section_id"] is None
    assert "range" in result["reason"]


def test_validate_citation_picks_longest_slug_match(tmp_path: Path) -> None:
    """If multiple manifest slugs appear as substrings of the
    citation, pick the LONGEST one (most specific)."""
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="loven", title="Loven"),
            "nl-2": _record(slug="loven-extension", title="Loven Extension"),
        },
        body_for={
            "loven-extension": "## K\n### § 1. T\nC.\n",
        },
    )
    # Citation matches both slugs as substrings; longest wins.
    result = CorpusReader(tmp_path).validate_citation("§ 1 loven-extension")
    assert result["slug"] == "loven-extension"


def test_validate_citation_rejects_slug_with_extra_suffix_characters(
    tmp_path: Path,
) -> None:
    """Codex PR-C regression. Plain ``slug in citation`` substring
    match was too lax: ``'skatteloven-sktl' in 'skatteloven-sktlX'``
    is True, so a citation with garbage trailing characters silently
    validated. The strict contract requires token-boundary matching;
    the trailing ``X`` is itself a slug character so the right end of
    the match is not at a boundary."""
    reader = _seed_for_citation(tmp_path)

    plain = reader.validate_citation("skatteloven-sktlX")
    assert plain["valid"] is False
    assert plain["slug"] is None

    with_section = reader.validate_citation("§ 5-12 skatteloven-sktlX")
    assert with_section["valid"] is False
    assert with_section["slug"] is None
    # The § id is still extracted, but slug match is rejected so the
    # citation falls into the 'ambiguous: no act identifier' branch.
    assert with_section["section_id"] == "5-12"
    assert "ambiguous" in with_section["reason"].lower()


def test_validate_citation_rejects_slug_inside_longer_word(tmp_path: Path) -> None:
    """Same defense for the LEFT boundary: a slug appearing inside a
    longer alphanumeric run (e.g. ``preskatteloven-sktl``) must not
    match — the leading ``pre`` keeps the start of the match
    boundary-less."""
    result = _seed_for_citation(tmp_path).validate_citation(
        "preskatteloven-sktl",
    )
    assert result["valid"] is False
    assert result["slug"] is None


def test_validate_citation_finds_slug_after_punctuation(tmp_path: Path) -> None:
    """Punctuation around a slug counts as a token boundary, so
    citations like ``'§ 5-12, skatteloven-sktl.'`` (with comma /
    period delimiters) still resolve."""
    result = _seed_for_citation(tmp_path).validate_citation(
        "§ 5-12, skatteloven-sktl.",
    )
    assert result["valid"] is True
    assert result["slug"] == "skatteloven-sktl"


def test_validate_citation_excludes_tombstones(tmp_path: Path) -> None:
    """A removed law's slug must not match — only current docs are
    valid citation targets."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="goneloven", title="Gone", status="removed")},
        write_files=False,
    )
    result = CorpusReader(tmp_path).validate_citation("goneloven")
    assert result["valid"] is False
    assert result["slug"] is None


def test_search_body_match_count_is_non_overlapping(tmp_path: Path) -> None:
    """Pin the str.count semantics: 'aaaa'.count('aa') returns 2,
    not 3 — non-overlapping matches. Documented behavior, not an
    accident, so a regression here would surface as silent under-
    count rather than a crash."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        body_for={"x": "## H\n\naaaa"},
    )
    rows = CorpusReader(tmp_path).search_body("aa")
    assert rows[0]["match_count"] == 2


# ---------- verify_quote ----------


def test_verify_quote_accepts_case_and_whitespace_differences(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={
            "skatteloven": (
                "## Kapittel 1.\n\n"
                "### § 1-1. Virkeområde\n\n"
                "Dette er første\nlinje med tekst.\n\n"
                "### § 1-2. Annet\n\nAndre regler.\n"
            ),
        },
    )

    result = CorpusReader(tmp_path).verify_quote(
        "skatteloven",
        "1-1",
        "DETTE er første linje med tekst.",
    )

    assert result == {
        "verified": True,
        "slug": "skatteloven",
        "section_id": "1-1",
        "reason": None,
    }


@pytest.mark.parametrize(
    ("source_text", "quoted_text"),
    [
        # Curly vs straight apostrophe (chat UIs rewrite these).
        ("barnets «beste» og foreldres ansvar", "barnets «beste» og foreldres ansvar"),
        ("avtalens \u2019gyldighet\u2019 vurderes", "avtalens 'gyldighet' vurderes"),
        # Typographic double quotes vs straight.
        ("såkalt \u201cfast eiendom\u201d her", 'såkalt "fast eiendom" her'),
        # En dash / em dash vs hyphen.
        ("perioden 2020\u20132024 gjelder", "perioden 2020-2024 gjelder"),
        ("ansvaret \u2014 uansett grunn", "ansvaret - uansett grunn"),
        # Soft hyphen inside a word disappears in copy-paste.
        ("eien\u00addomsretten overføres", "eiendomsretten overføres"),
    ],
)
def test_verify_quote_folds_typographic_punctuation(
    tmp_path: Path,
    source_text: str,
    quoted_text: str,
) -> None:
    """Curly quotes, en/em dashes and soft hyphens differ between the
    corpus text and what an AI client pastes back; an honest quote must
    not fail verification over typography. § stays distinct from $ and
    digits are untouched — only punctuation variants fold."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={
            "skatteloven": (f"## Kapittel 1.\n\n### § 1-1. Virkeområde\n\n{source_text}\n"),
        },
    )

    result = CorpusReader(tmp_path).verify_quote("skatteloven", "1-1", quoted_text)

    assert result["verified"] is True


# _QUOTE_FOLD_TABLE is the whole reason verify_quote does not reject an honest
# quote over typography, and a guard that rejects real text teaches the AI to
# stop calling it. The parametrized test above reaches six of the table's
# eleven entries; a mutation run over mcp.py on 2026-07-28 found the other five
# (U+2018, U+201A, U+201B, U+201E, U+2212) entirely unasserted — their mutants
# survived because no test ever puts those characters through the function.
# Below: every entry, in both directions, plus a guard that a new entry cannot
# be added without a test.

_QUOTE_FOLD_CASES = [
    ("\u2018", "'"),  # left single quotation mark
    ("\u2019", "'"),  # right single quotation mark / typographic apostrophe
    ("\u201a", "'"),  # single low-9 quotation mark
    ("\u201b", "'"),  # single high-reversed-9 quotation mark
    ("\u201c", '"'),  # left double quotation mark
    ("\u201d", '"'),  # right double quotation mark
    ("\u201e", '"'),  # double low-9 quotation mark
    ("\u2013", "-"),  # en dash
    ("\u2014", "-"),  # em dash
    ("\u2212", "-"),  # minus sign
]


@pytest.mark.parametrize(("typographic", "ascii_form"), _QUOTE_FOLD_CASES)
def test_quote_fold_table_folds_every_entry(typographic: str, ascii_form: str) -> None:
    """Each entry folds to its ASCII equivalent, and the ASCII form is already
    at rest. Both halves matter: the corpus and the pasted quote go through the
    same function, so a fold that moved the ASCII character too would break the
    match from the other side."""
    assert _normalize_for_quote_match(f"a{typographic}b") == f"a{ascii_form}b"
    assert _normalize_for_quote_match(f"a{ascii_form}b") == f"a{ascii_form}b"


def test_quote_fold_table_drops_the_soft_hyphen_rather_than_folding_it() -> None:
    """The soft hyphen is invisible: a client that inserts one mid-word must
    not turn the word into two. It is the one entry mapped to None, so it is
    dropped rather than replaced.

    Its ``None -> ""`` mutant is equivalent and stays alive: str.maketrans
    deletes the character either way, so no test can tell the two apart.
    """
    assert _normalize_for_quote_match("eien\u00addomsretten") == "eiendomsretten"


def test_quote_fold_table_has_no_untested_entry() -> None:
    """A character added to the table without a case above would ride into
    production unasserted — which is exactly how five of these got there."""
    covered = {ord(typographic) for typographic, _ in _QUOTE_FOLD_CASES} | {0x00AD}

    assert set(_QUOTE_FOLD_TABLE) == covered


def test_verify_quote_does_not_fold_section_sign_or_digits(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={
            "skatteloven": ("## Kapittel 1.\n\n### § 1-1. Virkeområde\n\nSe § 5-12 i loven.\n"),
        },
    )
    reader = CorpusReader(tmp_path)

    assert reader.verify_quote("skatteloven", "1-1", "Se $ 5-12 i loven.")["verified"] is False
    assert reader.verify_quote("skatteloven", "1-1", "Se § 512 i loven.")["verified"] is False
    assert reader.verify_quote("skatteloven", "1-1", "Se § 5\u20132 i loven.")["verified"] is False


def test_verify_quote_rejects_text_from_different_section(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={
            "skatteloven": (
                "## Kapittel 1.\n\n"
                "### § 1-1. Virkeområde\n\n"
                "Riktig tekst.\n\n"
                "### § 1-2. Annet\n\n"
                "Tekst fra annen paragraf.\n"
            ),
        },
    )

    result = CorpusReader(tmp_path).verify_quote(
        "skatteloven",
        "1-1",
        "Tekst fra annen paragraf.",
    )

    assert result["verified"] is False
    assert result["reason"] == (
        "quote not found in § 1-1 of 'skatteloven' after case, "
        "whitespace and typographic-punctuation normalization. The quote "
        "may be from a different section, paraphrased rather than "
        "verbatim, or hallucinated. "
        "Call get_section('skatteloven', '1-1') to read the actual text."
    )


def test_verify_quote_empty_quote_returns_false(tmp_path: Path) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})

    result = CorpusReader(tmp_path).verify_quote("x", "1", "  ")

    assert result == {
        "verified": False,
        "slug": "x",
        "section_id": "1",
        "reason": "quote is empty",
    }


def test_verify_quote_unknown_section_returns_false_with_reason(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={"skatteloven": "## Kapittel 1.\n\n### § 1-1. Virkeområde\n\nTekst.\n"},
    )

    result = CorpusReader(tmp_path).verify_quote("skatteloven", "9-9", "Tekst.")

    assert result["verified"] is False
    assert result["slug"] == "skatteloven"
    assert result["section_id"] == "9-9"
    assert "section '9-9' not found" in result["reason"]


def test_verify_quote_not_found_row_pins_the_full_response_contract(tmp_path: Path) -> None:
    # The "quote not found after normalization" return is verify_quote's core
    # anti-hallucination path, and its key set is an API contract: renaming
    # "slug" or "section_id" here breaks every consumer while the logic tests
    # (verified / reason) stay green — those key-rename mutants survived exactly
    # because no test asserted the whole row. Pin the exact key set.
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={"skatteloven": "## Kapittel 1.\n\n### § 1-1. Virkeområde\n\nRiktig tekst.\n"},
    )

    result = CorpusReader(tmp_path).verify_quote("skatteloven", "1-1", "Hallusinert sitat.")

    assert set(result) == {"verified", "slug", "section_id", "reason"}
    assert result["verified"] is False
    assert result["slug"] == "skatteloven"
    assert result["section_id"] == "1-1"
    # Pin the anti-hallucination reason whole, not by substring (Theme 1).
    assert result["reason"] == (
        "quote not found in § 1-1 of 'skatteloven' after case, "
        "whitespace and typographic-punctuation normalization. The quote "
        "may be from a different section, paraphrased rather than "
        "verbatim, or hallucinated. "
        "Call get_section('skatteloven', '1-1') to read the actual text."
    )


def _seed_duplicate_id_corpus(tmp_path: Path) -> CorpusReader:
    """The betalingssystemloven shape: two `§ 6-2` in one act, with
    occurrence-distinct bodies so cross-occurrence matching is detectable."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="betalingssystemloven", title="Betalingssystemloven")},
        body_for={"betalingssystemloven": _DUPLICATE_ID_BODY},
    )
    return CorpusReader(tmp_path)


def test_verify_quote_unique_section_ignores_an_explicit_occurrence_of_one(
    tmp_path: Path,
) -> None:
    """Backward compatibility both ways: a unique id verifies without an
    occurrence exactly as before (the whole existing verify_quote suite pins
    that), and occurrence=1 on a unique id is a no-op, not an error — the
    caller who always forwards an occurrence is not punished for it."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={"skatteloven": "## Kapittel 1.\n\n### § 1-1. Virkeområde\n\nRiktig tekst.\n"},
    )
    reader = CorpusReader(tmp_path)

    assert reader.verify_quote("skatteloven", "1-1", "Riktig tekst.")["verified"] is True
    with_occurrence = reader.verify_quote("skatteloven", "1-1", "Riktig tekst.", occurrence=1)
    assert with_occurrence["verified"] is True
    assert with_occurrence["reason"] is None


def test_verify_quote_duplicate_id_without_occurrence_returns_ambiguity_in_band(
    tmp_path: Path,
) -> None:
    """The final trust guard must not dead-end on exactly the hits
    semantic_search flags ambiguous_section=true (system audit H2): a
    duplicate id without an occurrence is an in-band verified=false carrying
    the same candidate list get_section raises, never an exception and never
    a guess. Pinned whole: this reason IS the recovery path."""
    reader = _seed_duplicate_id_corpus(tmp_path)

    result = reader.verify_quote("betalingssystemloven", "6-2", "Kongen kan gi forskrifter")

    assert set(result) == {"verified", "slug", "section_id", "reason"}
    assert result["verified"] is False
    assert result["slug"] == "betalingssystemloven"
    assert result["section_id"] == "6-2"
    assert result["reason"] == (
        "section '6-2' is ambiguous in 'betalingssystemloven': 2 sections "
        "share that id — "
        "occurrence=1: § 6-2. Forskrifter [Kapittel 6. Øvrige bestemmelser]; "
        "occurrence=2: § 6-2. Endringer i andre lover [Kapittel 6. Øvrige bestemmelser]. "
        "Re-call with occurrence=N to choose one."
    )


def test_verify_quote_resolves_each_duplicate_occurrence_explicitly(
    tmp_path: Path,
) -> None:
    reader = _seed_duplicate_id_corpus(tmp_path)

    first = reader.verify_quote(
        "betalingssystemloven", "6-2", "Kongen kan gi forskrifter", occurrence=1
    )
    second = reader.verify_quote(
        "betalingssystemloven", "6-2", "Fra den tid loven trer i kraft", occurrence=2
    )

    assert first["verified"] is True
    assert first["reason"] is None
    assert second["verified"] is True
    assert second["reason"] is None


def test_verify_quote_never_matches_a_quote_across_occurrences(tmp_path: Path) -> None:
    """Critical property: with occurrence=1 selected, a quote that lives only
    in occurrence 2 must NOT verify. Anything else silently converts an
    ambiguous reference into a hidden cross-occurrence search, and the guard
    would confirm quotes against text the caller never selected."""
    reader = _seed_duplicate_id_corpus(tmp_path)

    result = reader.verify_quote(
        "betalingssystemloven", "6-2", "Fra den tid loven trer i kraft", occurrence=1
    )

    assert result["verified"] is False
    assert result["reason"] is not None
    assert "quote not found in § 6-2" in result["reason"]


def test_verify_quote_out_of_range_occurrence_returns_false_with_valid_range(
    tmp_path: Path,
) -> None:
    """Same contract as get_section's occurrence validation, delivered in-band:
    the reason carries the valid range so the caller can correct the request
    in one round trip."""
    reader = _seed_duplicate_id_corpus(tmp_path)

    result = reader.verify_quote(
        "betalingssystemloven", "6-2", "Kongen kan gi forskrifter", occurrence=99
    )

    assert result["verified"] is False
    assert result["reason"] == (
        "occurrence 99 of section '6-2' not found in 'betalingssystemloven'; it has 2 (valid: 1-2)"
    )


def test_ambiguous_semantic_hit_verifies_deterministically_via_occurrence(
    tmp_path: Path,
) -> None:
    """The end-to-end recovery path the audit found broken: semantic_search
    legitimately surfaces ambiguous_section=true with occurrence=null (the
    sidecar keys vectors by bare id, so the store cannot know which § matched
    — see the withholds-the-heading test). The hit's slug + section_id must
    now be enough to drive verify_quote to a deterministic verdict: the first
    call returns the candidate list in-band, and each occurrence-selected
    retry verifies against exactly one occurrence."""
    slug = "betalingssystemloven"
    body = (
        "## Kapittel 6. Øvrige bestemmelser\n\n"
        "### § 6-2. Forskrifter\n\nFørste forekomst.\n\n"
        "### § 6-2. Endringer i andre lover\n\nAndre forekomst.\n"
    )
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug=slug, title="Betalingssystemloven")},
        body_for={slug: body},
    )
    _write_embedding_file(tmp_path, "lover", slug, [("6-2", [1, 0]), ("6-2", [0, 1])])
    reader = CorpusReader(tmp_path, embedder=_FakeEmbedder([0.0, 1.0]))

    [hit] = reader.semantic_search("beta", limit=1)["results"]
    assert hit["ambiguous_section"] is True
    assert hit["occurrence"] is None

    unresolved = reader.verify_quote(hit["slug"], hit["section_id"], "Andre forekomst")
    assert unresolved["verified"] is False
    assert "ambiguous" in unresolved["reason"]
    assert "occurrence=N" in unresolved["reason"]

    in_second = reader.verify_quote(hit["slug"], hit["section_id"], "Andre forekomst", occurrence=2)
    not_in_first = reader.verify_quote(
        hit["slug"], hit["section_id"], "Andre forekomst", occurrence=1
    )
    assert in_second["verified"] is True
    assert not_in_first["verified"] is False


# ---------- time-machine tools ----------


def test_get_law_at_passes_manifest_path_and_parsed_date_to_timetravel(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    seen: dict[str, object] = {}

    def fake_get_law_at_revision(
        repo_path: Path,
        current_path: str,
        target_date: date,
    ) -> str:
        seen["args"] = (repo_path, current_path, target_date)
        return "historical markdown"

    monkeypatch.setattr("lovspor.mcp.get_law_at_revision", fake_get_law_at_revision)

    result = CorpusReader(tmp_path).get_law_at("skatteloven", "2026-04-27")

    assert result == "historical markdown"
    assert seen["args"] == (
        tmp_path,
        "lover/skatteloven.md",
        date(2026, 4, 27),
    )


def test_get_law_at_rejects_manifest_path_escaping_corpus_root(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A cloned manifest whose markdown_path escapes the corpus root must not
    reach git — get_law_at validates containment before the timetravel call
    (feeding '../..' raw into git pathspecs would crash or hit a stray file)."""
    evil = _record(slug="evil", title="Evil").model_copy(
        update={"markdown_path": "../../../../etc/passwd"},
    )
    _seed_corpus(tmp_path, {"nl-1": evil}, write_files=False)

    def fail_if_called(*_args: object) -> str:
        raise AssertionError("timetravel must not run for an escaping path")

    monkeypatch.setattr("lovspor.mcp.get_law_at_revision", fail_if_called)

    with pytest.raises(CorpusNotFoundError, match="escapes corpus root"):
        CorpusReader(tmp_path).get_law_at("evil", "2026-04-27")


def test_get_law_at_rejects_non_iso_date_before_manifest_lookup(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})

    def fail_if_called(*_args: object) -> str:
        raise AssertionError("timetravel lookup should not run")

    monkeypatch.setattr("lovspor.mcp.get_law_at_revision", fail_if_called)

    with pytest.raises(
        ValueError,
        match=r"^target_date must be ISO date YYYY-MM-DD, got '27-04-2026'$",
    ):
        CorpusReader(tmp_path).get_law_at("skatteloven", "27-04-2026")


_WIDER_THAN_YYYY_MM_DD = ["2026-9-1", "20260901", "2026-09-01T00:00:00", "2026-09-01\n"]
"""Forms ``date.fromisoformat`` may accept (``20260901`` since 3.11) that the
documented ``YYYY-MM-DD`` contract never promised (#225)."""


@pytest.mark.parametrize("target_date", _WIDER_THAN_YYYY_MM_DD)
def test_get_law_at_refuses_wider_iso_forms_than_the_contract(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    target_date: str,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})

    def fail_if_called(*_args: object) -> str:
        raise AssertionError("timetravel lookup should not run")

    monkeypatch.setattr("lovspor.mcp.get_law_at_revision", fail_if_called)

    with pytest.raises(ValueError) as exc_info:
        CorpusReader(tmp_path).get_law_at("skatteloven", target_date)
    assert str(exc_info.value) == f"target_date must be ISO date YYYY-MM-DD, got {target_date!r}"


def test_get_law_at_allows_todays_utc_date(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    today = datetime.now(UTC).date()

    def fake_get_law_at_revision(
        _repo_path: Path,
        _current_path: str,
        target_date: date,
    ) -> str:
        assert target_date == today
        return "today markdown"

    monkeypatch.setattr("lovspor.mcp.get_law_at_revision", fake_get_law_at_revision)

    assert CorpusReader(tmp_path).get_law_at("skatteloven", today.isoformat()) == ("today markdown")


def test_get_law_at_rejects_future_date_before_manifest_lookup(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})

    def fail_if_called(*_args: object) -> str:
        raise AssertionError("timetravel lookup should not run")

    monkeypatch.setattr("lovspor.mcp.get_law_at_revision", fail_if_called)

    today = datetime.now(UTC).date()
    with pytest.raises(
        ValueError,
        match=(
            r"^target_date 2999-01-01 is in the future "
            rf"\(today is {today.isoformat()}\); "
            r"use get_law for the current version$"
        ),
    ):
        CorpusReader(tmp_path).get_law_at("skatteloven", "2999-01-01")


def test_get_law_at_translates_missing_revision_to_corpus_not_found(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _git_init_corpus(tmp_path)
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    _commit_corpus_at(tmp_path, "add(lov): skatteloven", "2026-01-01T12:00:00+00:00")

    def fake_get_law_at_revision(*_args: object) -> str:
        raise RevisionNotFoundError("too early")

    monkeypatch.setattr("lovspor.mcp.get_law_at_revision", fake_get_law_at_revision)

    with pytest.raises(
        CorpusNotFoundError,
        match=(
            r"^law 'skatteloven' did not exist in the corpus on 2020-01-01; "
            r"call get_law_history\('skatteloven'\) to see when it first appeared$"
        ),
    ):
        CorpusReader(tmp_path).get_law_at("skatteloven", "2020-01-01")


# --- shallow corpus checkouts (ADR-0003: clone boundary is not corpus history) ---


def _git_corpus(repo: Path, message: str, when: str) -> None:
    env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", message],
        cwd=repo,
        check=True,
        capture_output=True,
        env=env,
    )


def _shallow_corpus_clone(tmp_path: Path) -> tuple[Path, Path]:
    """Real two-commit corpus origin plus a --depth 1 clone of it.

    The origin's first commit (2026-01-01) predates the clone boundary
    (2026-06-01): dates in between exist in corpus history but are invisible
    to the shallow clone — the exact hosted-deployment defect ADR-0003 names.
    """
    origin = tmp_path / "origin"
    _seed_corpus(origin, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    for args in (
        ["init", "-b", "main"],
        ["config", "user.email", "test@example.com"],
        ["config", "user.name", "Test"],
        ["config", "commit.gpgsign", "false"],
    ):
        subprocess.run(["git", *args], cwd=origin, check=True, capture_output=True)
    _git_corpus(origin, "add(lov): skatteloven", "2026-01-01T12:00:00+00:00")
    (origin / "lover" / "skatteloven.md").write_text("versjon 2\n", encoding="utf-8")
    _git_corpus(origin, "update(lov): skatteloven", "2026-06-01T12:00:00+00:00")
    clone = tmp_path / "clone"
    subprocess.run(
        ["git", "clone", "--depth", "1", f"file://{origin}", str(clone)],
        check=True,
        capture_output=True,
    )
    return origin, clone


def test_get_law_at_on_shallow_clone_raises_incomplete_history_not_absence(
    tmp_path: Path,
) -> None:
    """A date inside corpus history but before the shallow boundary must NOT
    produce the "did not exist in the corpus" claim — that statement would be
    false. It surfaces as ShallowHistoryError, untranslated."""
    _origin, clone = _shallow_corpus_clone(tmp_path)

    with pytest.raises(ShallowHistoryError) as excinfo:
        CorpusReader(clone).get_law_at("skatteloven", "2026-03-01")

    message = str(excinfo.value)
    assert "did not exist" not in message
    assert "in this shallow checkout" in message
    assert "locally available history for this path begins 2026-06-01" in message


def test_get_law_at_on_full_clone_still_reports_pre_corpus_absence(
    tmp_path: Path,
) -> None:
    """The distinction: on a FULL repository, a date before the document
    entered the corpus keeps the genuine CorpusNotFoundError."""
    origin, _clone = _shallow_corpus_clone(tmp_path)

    with pytest.raises(
        CorpusNotFoundError,
        match=(
            r"^law 'skatteloven' did not exist in the corpus on 2025-12-01; "
            r"call get_law_history\('skatteloven'\) to see when it first appeared$"
        ),
    ):
        CorpusReader(origin).get_law_at("skatteloven", "2025-12-01")


def test_diff_law_versions_on_shallow_clone_raises_incomplete_history(
    tmp_path: Path,
) -> None:
    """diff_law_versions resolves both sides through the same follow-log; a
    pre-boundary side on a shallow clone raises ShallowHistoryError instead
    of being converted to a nonexistence claim."""
    _origin, clone = _shallow_corpus_clone(tmp_path)

    with pytest.raises(ShallowHistoryError):
        CorpusReader(clone).diff_law_versions("skatteloven", "2026-03-01", "2026-07-01")


def test_list_law_versions_filters_content_events_and_sorts_oldest_first(
    tmp_path: Path,
) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        write_history_for=["skatteloven"],
    )
    history_path = tmp_path / "lover" / "history" / "skatteloven.json"
    history_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "slug": "skatteloven",
                "doc_id": "nl-1",
                "events": [
                    {
                        "date": "2026-04-29",
                        "commit": "upd2222",
                        "type": "updated",
                        "subject": "update(lov): skatteloven",
                        "lines_added": 5,
                        "lines_removed": 2,
                    },
                    {
                        "date": "2026-04-28",
                        "commit": "ren1111",
                        "type": "renamed",
                        "subject": "rename(lov): skatteloven",
                        "lines_added": 0,
                        "lines_removed": 0,
                    },
                    {
                        "date": "2026-04-27",
                        "commit": "add0000",
                        "type": "added",
                        "subject": "add(lov): skatteloven",
                    },
                    {
                        "date": "2026-04-30",
                        "commit": "rem3333",
                        "type": "removed",
                        "subject": "remove(lov): skatteloven",
                    },
                ],
            },
        ),
        encoding="utf-8",
    )

    versions = CorpusReader(tmp_path).list_law_versions("skatteloven")

    assert versions == [
        {
            "date": "2026-04-27",
            "commit": "add0000",
            "type": "added",
            "lines_added": None,
            "lines_removed": None,
        },
        {
            "date": "2026-04-29",
            "commit": "upd2222",
            "type": "updated",
            "lines_added": 5,
            "lines_removed": 2,
        },
    ]


def test_list_law_versions_coalesces_same_day_content_changes(
    tmp_path: Path,
) -> None:
    """Two content changes on one UTC date collapse to a single entry.

    get_law_at() resolves a date with end-of-day semantics, so it can
    only reach the latest commit on that day; the earlier same-day
    version is dropped from the listing rather than implying an
    addressability the date interface does not provide.
    """
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        write_history_for=["skatteloven"],
    )
    history_path = tmp_path / "lover" / "history" / "skatteloven.json"
    history_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "slug": "skatteloven",
                "doc_id": "nl-1",
                # get_law_history yields events newest-first, intra-day
                # included: the afternoon commit precedes the morning one.
                "events": [
                    {
                        "date": "2026-04-29",
                        "commit": "late999",
                        "type": "updated",
                        "subject": "update(lov): skatteloven (afternoon)",
                        "lines_added": 8,
                        "lines_removed": 1,
                    },
                    {
                        "date": "2026-04-29",
                        "commit": "early11",
                        "type": "updated",
                        "subject": "update(lov): skatteloven (morning)",
                        "lines_added": 3,
                        "lines_removed": 0,
                    },
                    {
                        "date": "2026-04-27",
                        "commit": "add0000",
                        "type": "added",
                        "subject": "add(lov): skatteloven",
                    },
                ],
            },
        ),
        encoding="utf-8",
    )

    versions = CorpusReader(tmp_path).list_law_versions("skatteloven")

    assert [v["date"] for v in versions] == ["2026-04-27", "2026-04-29"]
    same_day = next(v for v in versions if v["date"] == "2026-04-29")
    assert same_day["commit"] == "late999"
    assert same_day["lines_added"] == 8


# ---------- corpus_status ----------


def _git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _git_init_corpus(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git("init", "-b", "main", cwd=repo)
    _git("config", "user.email", "test@example.com", cwd=repo)
    _git("config", "user.name", "Test", cwd=repo)
    _git("config", "commit.gpgsign", "false", cwd=repo)


def _bump_mtime(path: Path) -> None:
    """Force a strictly-later mtime, regardless of filesystem granularity or
    how fast the test rewrote the file — a faithful stand-in for the mtime
    change a real ``git pull`` stamps on manifest.json."""
    later = path.stat().st_mtime_ns + 1_000_000_000
    os.utime(path, ns=(later, later))


def test_corpus_status_stops_self_contradicting_after_pull(tmp_path: Path) -> None:
    """Regression: the reader cached the manifest for the server's lifetime
    but read git HEAD fresh each call. After a ``git pull`` landed a new sync
    commit, corpus_status reported the freshly-pulled HEAD next to a stale
    'N days old, run git pull' manifest age — a direct self-contradiction.
    All manifest-derived fields must now reflect the pulled corpus."""
    repo = tmp_path / "lovverk"
    _git_init_corpus(repo)
    _seed_corpus(
        repo,
        {"nl-1": _record(slug="x", title="X")},
        generated_at=datetime.now(UTC) - timedelta(days=30),
    )
    _git("add", "-A", cwd=repo)
    _git("commit", "-m", "sync: 1 new, 0 changed, 0 removed", cwd=repo)

    reader = CorpusReader(repo)
    before = reader.corpus_status()
    assert before["is_stale"] is True
    assert before["total_current_documents"] == 1

    # Simulate `git pull`: a fresh sync rewrites manifest.json (new
    # generated_at + an extra current doc) and lands a new commit.
    _seed_corpus(
        repo,
        {
            "nl-1": _record(slug="x", title="X"),
            "nl-2": _record(slug="y", title="Y"),
        },
        generated_at=datetime.now(UTC),
    )
    _bump_mtime(repo / "manifest.json")
    _git("add", "-A", cwd=repo)
    _git("commit", "-m", "sync: 1 new, 0 changed, 0 removed", cwd=repo)

    after = reader.corpus_status()
    assert after["total_current_documents"] == 2
    assert after["manifest_age_days"] == 0
    assert after["is_stale"] is False
    assert "current" in after["notice"]
    # Fresh HEAD and fresh manifest now agree: no more contradiction.
    assert after["head_commit"] != before["head_commit"]


def test_search_tools_reflect_corpus_pulled_after_construction(tmp_path: Path) -> None:
    """The slug and body indices are built once and pinned. A law added by a
    ``git pull`` after those indices were primed must still become findable
    — otherwise search_laws / search_body / get_law serve the pre-pull
    corpus for the rest of the session."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={"skatteloven": "Skatt paa inntekt.\n"},
    )
    reader = CorpusReader(tmp_path)
    # Prime the slug + body indices against the pre-pull corpus.
    assert reader.search_laws("forvaltning") == []
    assert reader.search_body("forvaltning") == []
    assert reader.get_law("skatteloven")

    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="skatteloven", title="Skatteloven"),
            "nl-2": _record(slug="forvaltningsloven", title="Forvaltningsloven"),
        },
        body_for={
            "skatteloven": "Skatt paa inntekt.\n",
            "forvaltningsloven": "Regler for forvaltning.\n",
        },
    )
    _bump_mtime(tmp_path / "manifest.json")

    assert [hit["slug"] for hit in reader.search_laws("forvaltning")] == ["forvaltningsloven"]
    assert any(hit["slug"] == "forvaltningsloven" for hit in reader.search_body("forvaltning"))
    assert reader.get_law("forvaltningsloven")


def test_pulled_slug_collision_invalidates_previously_unique_lookup(tmp_path: Path) -> None:
    """Issue #243 must also hold across the reader's mtime refresh boundary.

    A server may have cached a slug and its body before a pull introduces a
    second claimant.  Neither cache may keep serving the former winner after
    the refreshed manifest says the slug is ambiguous.
    """
    first = _record(slug="dupe", title="First")
    _seed_corpus(tmp_path, {"nl-1": first}, body_for={"dupe": "first body"})
    reader = CorpusReader(tmp_path)

    assert "first body" in reader.get_law("dupe")
    assert [row["doc_id"] for row in reader.search_body("first body")] == ["nl-1"]

    second = _record(slug="dupe", title="Second").model_copy(
        update={"markdown_path": "lover/dupe-second.md"},
    )
    _seed_corpus(tmp_path, {"nl-1": first, "nl-2": second}, write_files=False)
    (tmp_path / "lover" / "dupe-second.md").write_text(
        "---\nid: nl-2\ntitle: Second\n---\n\n# Second\n\nsecond body\n",
        encoding="utf-8",
    )
    _bump_mtime(tmp_path / "manifest.json")

    with pytest.raises(AmbiguousSlugError, match="nl-1 \\(lov\\), nl-2 \\(lov\\)"):
        reader.get_law("dupe")
    assert reader.search_body("first body") == []


def test_reader_does_not_reload_when_manifest_unchanged(tmp_path: Path) -> None:
    """The invalidation must be surgical: with manifest.json untouched, the
    cached manifest object is reused so the O(1) index caching still pays
    off. Guards against over-invalidation that would rebuild on every call."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})
    reader = CorpusReader(tmp_path)

    first = reader.manifest
    reader._refresh_if_stale()

    assert reader.manifest is first


def test_corpus_status_reports_fresh_when_manifest_is_recent(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X", last_changed="2026-04-27")},
    )
    status = CorpusReader(tmp_path).corpus_status()
    assert status["is_stale"] is False
    assert status["manifest_age_days"] == 0
    assert status["total_current_documents"] == 1
    assert "current" in status["notice"]
    assert status["refresh_command"].endswith(f"{tmp_path} pull")


def test_corpus_status_reports_stale_when_manifest_is_old(tmp_path: Path) -> None:
    """Manifest older than the 7-day threshold flips is_stale and the
    notice nudges the user toward git pull."""
    old_date = datetime.now(UTC) - timedelta(days=14)
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        generated_at=old_date,
    )
    status = CorpusReader(tmp_path).corpus_status()
    assert status["is_stale"] is True
    assert status["manifest_age_days"] >= 14
    assert "14 days old" in status["notice"]
    assert "git -C" in status["notice"]


def test_corpus_status_reports_seven_day_boundary_correctly(tmp_path: Path) -> None:
    """7-day-old manifest is exactly at the threshold (not stale);
    8-day-old is stale. Pinned by ``> _STALE_THRESHOLD_DAYS``."""
    fresh_boundary = datetime.now(UTC) - timedelta(days=7, hours=1)
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")}, generated_at=fresh_boundary)
    assert CorpusReader(tmp_path).corpus_status()["is_stale"] is False

    stale_boundary = datetime.now(UTC) - timedelta(days=8, hours=1)
    other = tmp_path.parent / f"{tmp_path.name}_b"
    _seed_corpus(other, {"nl-1": _record(slug="x", title="X")}, generated_at=stale_boundary)
    assert CorpusReader(other).corpus_status()["is_stale"] is True


def test_corpus_status_includes_git_head_info_when_corpus_is_a_git_repo(
    tmp_path: Path,
) -> None:
    """End-to-end with a real tiny git repo: corpus_status() must
    surface the HEAD commit's short SHA, ISO date, and subject so the
    AI can show 'last commit was X about Y'."""
    repo = tmp_path / "lovverk"
    _git_init_corpus(repo)
    _seed_corpus(repo, {"nl-1": _record(slug="x", title="X")})
    _git("add", "manifest.json", cwd=repo)
    _git("commit", "-m", "sync: 1 new, 0 changed, 0 removed", cwd=repo)

    status = CorpusReader(repo).corpus_status()
    assert status["head_commit"] is not None
    assert len(status["head_commit"]) == 7
    assert status["head_commit_subject"] == "sync: 1 new, 0 changed, 0 removed"
    assert status["head_commit_date"]
    assert len(status["head_commit_date"]) == 10  # YYYY-MM-DD


def test_corpus_status_git_fields_are_none_when_the_head_subject_is_empty(
    tmp_path: Path,
) -> None:
    """`git log --format=%H%n%aI%n%s` collapses to two lines when the HEAD
    commit has an empty message, so the short-output guard is reachable with
    real git — not just when git is missing. corpus_status is the only place
    an AI asks 'is my corpus current?', so a half-filled answer there is a
    staleness signal that lies. All three fields drop to None together."""
    repo = tmp_path / "lovverk"
    _git_init_corpus(repo)
    _seed_corpus(repo, {"nl-1": _record(slug="x", title="X")})
    _git("add", "manifest.json", cwd=repo)
    _git("commit", "--allow-empty-message", "-m", "", cwd=repo)

    status = CorpusReader(repo).corpus_status()
    assert status["head_commit"] is None
    assert status["head_commit_date"] is None
    assert status["head_commit_subject"] is None
    # The rest of the answer still stands — the guard degrades, never raises.
    assert status["total_current_documents"] == 1
    assert status["refresh_command"]


def test_corpus_status_head_subject_keeps_its_last_character(tmp_path: Path) -> None:
    """The trailing-newline trim on git's stdout must strip newlines and
    nothing else. A subject whose final character would be eaten by a wider
    strip set is the only shape that shows the difference — hence the
    deliberately awkward 'NOX' ending."""
    repo = tmp_path / "lovverk"
    _git_init_corpus(repo)
    _seed_corpus(repo, {"nl-1": _record(slug="x", title="X")})
    _git("add", "manifest.json", cwd=repo)
    _git("commit", "-m", "sync(forskrift): oppdater forskrift om NOX", cwd=repo)

    status = CorpusReader(repo).corpus_status()
    assert status["head_commit_subject"] == "sync(forskrift): oppdater forskrift om NOX"


def test_corpus_status_handles_non_git_corpus_gracefully(tmp_path: Path) -> None:
    """Documented contract: a corpus directory that is NOT a git repo
    still returns a well-shaped status — git fields are None rather
    than the call raising."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})
    status = CorpusReader(tmp_path).corpus_status()
    assert status["head_commit"] is None
    assert status["head_commit_date"] is None
    assert status["head_commit_subject"] is None
    # Other fields still populated.
    assert status["total_current_documents"] == 1
    assert status["refresh_command"]


def test_corpus_status_row_pins_the_full_response_contract(tmp_path: Path) -> None:
    # Every field corpus_status returns is an API contract for AI consumers, but
    # the field-level tests only read a subset — so renaming an unread key (e.g.
    # manifest_generated_at) survived every test. Pin the exact key set; git
    # fields are present-and-None on a non-git corpus, which is all we need here.
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})

    status = CorpusReader(tmp_path).corpus_status()

    assert set(status) == {
        "manifest_generated_at",
        "manifest_age_days",
        "is_stale",
        "schema_compatible",
        "total_current_documents",
        "head_commit",
        "head_commit_date",
        "head_commit_subject",
        "refresh_command",
        "notice",
        "scope",
    }


def test_corpus_status_normalises_a_naive_manifest_timestamp_to_utc(
    tmp_path: Path,
) -> None:
    """A manifest written by an older engine can carry a tz-naive generated_at.
    It is normalised to UTC before the age arithmetic — without that, subtracting
    it from an aware now() raises TypeError and corpus_status dies on a corpus
    that is merely old. No test used a naive timestamp, so the normalisation was
    unguarded."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        # tz-naive on purpose — that is the condition under test
        generated_at=datetime(2026, 7, 1, 12, 0, 0),
    )

    status = CorpusReader(tmp_path).corpus_status()

    assert status["manifest_generated_at"] == "2026-07-01T12:00:00+00:00"
    assert status["manifest_age_days"] >= 0


def test_corpus_status_refresh_command_quotes_path_with_spaces(tmp_path: Path) -> None:
    """Codex PR-A regression. A corpus path containing spaces would
    otherwise produce 'git -C /tmp/lovverk test pull', which git parses
    as -C /tmp/lovverk with 'test' as a positional arg — silently
    targeting the wrong path. shlex.quote pins the contract: the
    refresh_command is shell-safe for any valid filesystem path."""
    spaced = tmp_path / "path with spaces"
    _seed_corpus(spaced, {"nl-1": _record(slug="x", title="X")})
    cmd = CorpusReader(spaced).corpus_status()["refresh_command"]
    # Authoritative test: shlex.split must round-trip the command back
    # to its intended argv. If the path were unquoted, parts[2] would
    # be just '/.../path' and 'with' / 'spaces' would become extra
    # positional args.
    parts = shlex.split(cmd)
    assert parts == ["git", "-C", str(spaced), "pull"]


def test_corpus_status_flags_pre_sprint_4_manifest_as_schema_stale(
    tmp_path: Path,
) -> None:
    """Manual-test regression. A manifest whose current docs have
    ``slug=None`` is on the pre-Sprint-4 schema. The MCP search/get
    tools all key off slug, so they silently return empty for every
    query — but the date-based is_stale signal would be False (the
    manifest itself was written recently by an older engine, e.g.
    when the user has an older checkout). Detect explicitly and
    surface a dedicated notice so the AI doesn't have to guess why
    everything returns empty."""
    legacy = ManifestRecord(
        doc_type="lov",
        xml_hash="a" * 64,
        markdown_path="lover/nl-19990326-014.md",
        source_dataset="gjeldende-lover",
        last_seen=datetime.now(UTC),
        status="current",
        # slug + title default to None — pre-Sprint-4 record shape
    )
    write_manifest(
        Manifest(generated_at=datetime.now(UTC), documents={"nl-1": legacy}),
        tmp_path / "manifest.json",
    )
    status = CorpusReader(tmp_path).corpus_status()
    assert status["schema_compatible"] is False
    assert status["is_stale"] is True
    # Pinned whole: this notice is the only signal that every MCP tool is
    # silently returning empty, so its remediation wording is load-bearing.
    assert status["notice"] == (
        "Corpus manifest is on the pre-Sprint-4 schema "
        "(1 of 1 current documents have no slug field). MCP search/get tools "
        "cannot operate on this schema. "
        f"Run: {status['refresh_command']} to refresh."
    )


def test_corpus_status_reports_schema_compatible_for_modern_manifest(
    tmp_path: Path,
) -> None:
    """Positive control: every record produced by the modern engine
    carries a slug, so schema_compatible is True."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})
    status = CorpusReader(tmp_path).corpus_status()
    assert status["schema_compatible"] is True


def test_corpus_status_schema_stale_wins_over_clock_skew_in_notice(
    tmp_path: Path,
) -> None:
    """Codex regression. When the manifest is BOTH future-dated
    (clock skew) AND on the pre-Sprint-4 schema, the previous notice
    chain put clock-skew first and ended with 'Treating as fresh',
    contradicting is_stale=True. Schema-staleness is the only
    actionable signal here (the MCP tools cannot work on the schema
    regardless of clock state) so it wins the notice slot."""
    legacy = ManifestRecord(
        doc_type="lov",
        xml_hash="a" * 64,
        markdown_path="lover/nl-19990326-014.md",
        source_dataset="gjeldende-lover",
        last_seen=datetime.now(UTC),
        status="current",
    )
    write_manifest(
        Manifest(
            generated_at=datetime.now(UTC) + timedelta(days=2),
            documents={"nl-1": legacy},
        ),
        tmp_path / "manifest.json",
    )
    status = CorpusReader(tmp_path).corpus_status()
    assert status["is_stale"] is True
    assert status["schema_compatible"] is False
    assert "pre-Sprint-4" in status["notice"]
    assert "Treating as fresh" not in status["notice"]


def test_corpus_status_mixed_slug_population_is_schema_stale(tmp_path: Path) -> None:
    """A manifest where SOME current records have slugs and others
    don't is still schema-incompatible — search/get on the slug-less
    ones would fail. Any non-zero count of current records without
    slug flips schema_compatible to false."""
    modern = _record(slug="modern", title="M")
    legacy = ManifestRecord(
        doc_type="lov",
        xml_hash="a" * 64,
        markdown_path="lover/nl-legacy.md",
        source_dataset="gjeldende-lover",
        last_seen=datetime.now(UTC),
        status="current",
    )
    write_manifest(
        Manifest(
            generated_at=datetime.now(UTC),
            documents={"nl-1": modern, "nl-2": legacy},
        ),
        tmp_path / "manifest.json",
    )
    status = CorpusReader(tmp_path).corpus_status()
    assert status["schema_compatible"] is False
    assert "1 of 2" in status["notice"]


def test_corpus_status_tombstones_only_is_schema_compatible(tmp_path: Path) -> None:
    """A manifest containing ONLY tombstones (no current docs) is
    vacuously schema_compatible — there are no current records to
    fail the slug check."""
    tombstone = ManifestRecord(
        doc_type="lov",
        xml_hash="a" * 64,
        markdown_path="lover/nl-gone.md",
        source_dataset="gjeldende-lover",
        last_seen=datetime.now(UTC),
        status="removed",
    )
    write_manifest(
        Manifest(
            generated_at=datetime.now(UTC),
            documents={"nl-1": tombstone},
        ),
        tmp_path / "manifest.json",
    )
    status = CorpusReader(tmp_path).corpus_status()
    assert status["schema_compatible"] is True
    assert status["total_current_documents"] == 0


def test_corpus_status_clamps_negative_age_for_future_dated_manifest(
    tmp_path: Path,
) -> None:
    """Codex PR-A regression. Clock skew on the user's machine (or a
    forged/manually-edited manifest) can produce a generated_at in the
    future. The previous output read 'Corpus is current (-1 days old)'
    which looks like a tooling bug. Now: clamp manifest_age_days to 0
    and surface a dedicated clock-skew notice so the AI can quote it
    verbatim."""
    future = datetime.now(UTC) + timedelta(days=2)
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="x", title="X")},
        generated_at=future,
    )
    status = CorpusReader(tmp_path).corpus_status()
    assert status["manifest_age_days"] == 0
    assert status["is_stale"] is False
    # Pinned whole: "Treating as fresh" is the part that stops the AI reading a
    # future-dated manifest as a tooling bug — it must survive verbatim.
    assert status["notice"] == (
        f"Corpus manifest is dated in the future ({status['manifest_generated_at']}); "
        "likely a clock-skew issue on your machine. Treating as fresh."
    )


def test_corpus_status_excludes_tombstones_from_total(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="alive", title="A"),
            "nl-2": _record(slug="gone", title="G", status="removed"),
        },
        write_files=False,
    )
    status = CorpusReader(tmp_path).corpus_status()
    assert status["total_current_documents"] == 1


# ---------- build_server ----------


def test_serve_loads_dotenv_before_building_server(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The `lovspor mcp` command does not build Settings, so serve() must
    load .env itself before build_server reads os.environ — otherwise an
    OPENAI_API_KEY set only in .env is missed and semantic_search is
    silently disabled."""
    calls: list[str] = []
    monkeypatch.setattr(mcp_module, "load_env", lambda: calls.append("load_env"))

    class _FakeServer:
        def run(self) -> None:
            calls.append("run")

    monkeypatch.setattr(mcp_module, "build_server", lambda _path: _FakeServer())

    mcp_module.serve(tmp_path)

    assert calls == ["load_env", "run"]


def test_build_server_registers_twenty_one_tools(tmp_path: Path) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})
    server = build_server(tmp_path)
    # FastMCP exposes registered tools via list_tools(); the wrapper is
    # async, so we verify by checking the internal registration count
    # via the underlying tool manager.
    tool_names = sorted(server._tool_manager._tools.keys())
    assert tool_names == sorted(
        [
            "get_law",
            "get_law_at",
            "list_law_versions",
            "diff_law_versions",
            "get_section",
            "list_sections",
            "get_law_history",
            "get_temporal_events",
            "get_observation_history",
            "list_recent_changes",
            "search_laws",
            "search_body",
            "semantic_search",
            "validate_citation",
            "verify_quote",
            "get_eu_basis",
            "search_eu_implementations",
            "corpus_status",
            "list_forarbeider",
            "get_forarbeider",
            "search_forarbeider",
        ],
    )


def test_build_server_preserves_name_bind_and_embedder(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})
    embedder = _FakeEmbedder([1.0, 0.0])
    monkeypatch.setattr(mcp_module, "_build_embedder", lambda: embedder)

    server = build_server(tmp_path, http=HttpConfig(host="127.0.0.9", port=9999))
    semantic_tool = server._tool_manager._tools["semantic_search"]
    reader = inspect.getclosurevars(semantic_tool.fn).nonlocals["fn"]
    reader = inspect.getclosurevars(reader).nonlocals["reader"]

    assert server.name == "lovverk"
    assert server.settings.host == "127.0.0.9"
    assert server.settings.port == 9999
    assert reader._embedder is embedder


_ADR_0002_CONTRACT_SENTENCES = (
    "the result represents the version available in the Lovspor corpus "
    "at the end of the specified UTC date.",
    "It does not establish which legal provisions were legally in force on that date.",
    "Corpus history starts when Lovspor first recorded the document; "
    "earlier states are not retrievable.",
    "The ``date_in_force`` frontmatter field is descriptive metadata and "
    "is not used to reconstruct validity history.",
)


def test_time_machine_tool_descriptions_pin_adr_0002_contract(tmp_path: Path) -> None:
    """ADR-0002: the user-facing descriptions of ``get_law_at`` and
    ``diff_law_versions`` must carry the full temporal contract, and
    ``list_law_versions`` must state that its dates are corpus-recording
    dates. Sentences are pinned whole (project rule for safety-critical
    wording: a fragment check would pass against a description corrupted
    around the fragment it searched for). Whitespace is normalized because
    docstring line wrapping is not part of the contract."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})
    server = build_server(tmp_path)
    tools = server._tool_manager._tools

    for name in ("get_law_at", "diff_law_versions"):
        description = " ".join((tools[name].description or "").split())
        for sentence in _ADR_0002_CONTRACT_SENTENCES:
            assert " ".join(sentence.split()) in description, (name, sentence)

    versions = " ".join((tools["list_law_versions"].description or "").split())
    assert (
        "listed dates are the UTC dates on which the Lovspor corpus "
        "recorded a content change — not entry-into-force dates." in versions
    )
    assert "They do not establish when a provision became legally applicable" in versions


def test_eu_tool_descriptions_state_the_coverage_limit(tmp_path: Path) -> None:
    """An empty ``eu_basis`` is recorded-absence, not evidence of no EU basis.

    No ``forskrift`` in the corpus carries an ``eu_basis`` at all, because the
    value comes from the source XML's ``eeaReferences`` block; regulations that
    cite EU documents inline in their text are invisible to it. A model reading
    ``[]`` as "implements no EU law" would be wrong about 87% of the corpus, so
    both EU tools must carry the limit in the description the model actually
    sees. Sentences are pinned whole: a fragment check would pass against a
    description corrupted around the fragment it searched for.
    """
    _seed_corpus(tmp_path, {"nl-1": _record(slug="x", title="X")})
    tools = build_server(tmp_path)._tool_manager._tools

    basis = " ".join((tools["get_eu_basis"].description or "").split())
    assert (
        "an empty ``eu_basis`` means no EU basis is recorded for this document; "
        "it is never evidence that the document implements no EU law." in basis
    )
    assert "no ``forskrift`` carries an ``eu_basis`` at all" in basis

    reverse = " ".join((tools["search_eu_implementations"].description or "").split())
    assert (
        "An empty result therefore does not establish that no Norwegian "
        "regulation implements the given EU document." in reverse
    )


def test_build_server_raises_eagerly_on_bad_corpus(tmp_path: Path) -> None:
    """Misconfigured corpus path fails at server startup, not first call."""
    with pytest.raises(CorpusNotFoundError):
        build_server(tmp_path / "nonexistent")


def _bump_manifest_mtime(root: Path) -> None:
    """Force a mtime move so _refresh_if_stale fires regardless of the
    filesystem's timestamp granularity."""
    manifest = root / "manifest.json"
    bumped = manifest.stat().st_mtime_ns + 1_000_000_000
    os.utime(manifest, ns=(bumped, bumped))


def test_doc_body_read_before_a_refresh_is_not_cached_after_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A body read that began before a corpus refresh must not land in the
    post-refresh cache. The write is atomic, but the DATA describes the old
    corpus — caching it serves the superseded legal text until the next
    refresh, which is worse than re-reading. (Codex, PR #139.)"""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={"skatteloven": "OLD"},
    )
    reader = CorpusReader(tmp_path)
    record, epoch = reader._resolve_current("skatteloven")
    reading = threading.Event()
    may_finish = threading.Event()
    real_read = reader._read_stripped_body

    def blocking_read(rec: ManifestRecord) -> str:
        body = real_read(rec)
        reading.set()
        may_finish.wait(timeout=5)
        return body

    monkeypatch.setattr(reader, "_read_stripped_body", blocking_read)

    with ThreadPoolExecutor(max_workers=1) as pool:
        in_flight = pool.submit(reader._body_for_record, record, epoch)
        assert reading.wait(timeout=5)
        # The corpus changes underneath the in-flight read.
        _seed_corpus(
            tmp_path,
            {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
            body_for={"skatteloven": "NEW"},
        )
        _bump_manifest_mtime(tmp_path)
        reader._refresh_if_stale()
        may_finish.set()
        in_flight.result()

    assert reader._doc_bodies.get("skatteloven") != "OLD"
    assert reader._body_for_record(*reader._resolve_current("skatteloven")) == "NEW"


def test_record_resolved_before_a_refresh_cannot_poison_the_new_epoch(
    tmp_path: Path,
) -> None:
    """A record and its epoch must be resolved atomically. Pairing a
    pre-refresh record with a post-refresh epoch would let the old record's
    markdown_path pass the write-back guard and poison the fresh cache — the
    slug can point at a different file after a refresh. (Codex, PR #139 rd 2.)"""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={"skatteloven": "old-body"},
    )
    reader = CorpusReader(tmp_path)
    old_record, old_epoch = reader._resolve_current("skatteloven")

    # The slug now resolves to a different file with different content.
    old_path = tmp_path / "lover" / "skatteloven.md"
    new_record = _record(slug="skatteloven", title="Skatteloven")
    new_record = new_record.model_copy(update={"markdown_path": "lover/skatteloven-ny.md"})
    write_manifest(
        Manifest(generated_at=datetime.now(UTC), documents={"nl-1": new_record}),
        tmp_path / "manifest.json",
    )
    (tmp_path / "lover" / "skatteloven-ny.md").write_text(
        "---\nid: x\ntitle: Skatteloven\n---\n\nnew-body",
        encoding="utf-8",
    )
    old_path.write_text("---\nid: x\ntitle: Skatteloven\n---\n\nold-body", encoding="utf-8")
    _bump_manifest_mtime(tmp_path)
    reader._refresh_if_stale()

    # A caller still holding the pre-refresh record must not cache its body.
    assert reader._body_for_record(old_record, old_epoch) == "old-body"
    assert "skatteloven" not in reader._doc_bodies

    # And resolution after the refresh pairs the NEW record with the NEW epoch.
    fresh_record, fresh_epoch = reader._resolve_current("skatteloven")
    assert fresh_record.markdown_path == "lover/skatteloven-ny.md"
    assert fresh_epoch == old_epoch + 1
    assert reader._body_for_record(fresh_record, fresh_epoch) == "new-body"


def test_section_ids_parsed_before_a_refresh_are_not_cached_after_it(
    tmp_path: Path,
) -> None:
    """Same staleness guard as the body cache, for the cross-reference
    section-id cache: an epoch captured before a refresh must not write back."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={"skatteloven": "### § 1-1. Old\nbody"},
    )
    reader = CorpusReader(tmp_path)
    _, stale_epoch = reader._resolve_current("skatteloven")

    _bump_manifest_mtime(tmp_path)
    reader._refresh_if_stale()

    reader._remember_section_ids("skatteloven", {"9-9"}, stale_epoch)

    assert "skatteloven" not in reader._section_ids_cache


def test_refresh_bumps_the_cache_epoch(tmp_path: Path) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    reader = CorpusReader(tmp_path)
    _, first = reader._resolve_current("skatteloven")

    _bump_manifest_mtime(tmp_path)
    reader._refresh_if_stale()

    assert reader._resolve_current("skatteloven")[1] == first + 1
    # An unchanged manifest must not churn the epoch, or every call would
    # discard its own cache write.
    reader._refresh_if_stale()
    assert reader._resolve_current("skatteloven")[1] == first + 1


# ---------- Sprint 12: Streamable HTTP transport ----------


def test_offload_to_thread_preserves_signature_and_leaves_the_caller_thread() -> None:
    """FastMCP derives a tool's schema from the signature and decides
    await-vs-inline from the callable itself, so the wrapper has to look like
    the original (via ``__wrapped__``) while being a coroutine function."""

    def probe(slug: str, limit: int = 5) -> str:
        """Probe docstring."""
        return f"{slug}|{limit}|{threading.current_thread().name}"

    wrapped = _offload_to_thread(probe)

    assert inspect.iscoroutinefunction(wrapped)
    assert inspect.signature(wrapped) == inspect.signature(probe)
    assert wrapped.__doc__ == "Probe docstring."

    result = asyncio.run(wrapped(slug="x", limit=2))

    assert result.startswith("x|2|")
    assert not result.endswith(threading.current_thread().name)


def test_http_mode_registers_offloaded_async_tools_with_intact_schemas(
    tmp_path: Path,
) -> None:
    """Async registration is what keeps a blocking body off the event loop;
    the schema must survive the wrapping or every tool call breaks."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})

    server = build_server(tmp_path, http=HttpConfig(host="127.0.0.1", port=9999))

    tools = server._tool_manager._tools
    assert len(tools) == 21
    assert all(tool.is_async for tool in tools.values())
    get_law = tools["get_law"]
    assert get_law.parameters["required"] == ["slug"]
    assert get_law.parameters["properties"]["slug"]["type"] == "string"
    history = tools["get_observation_history"].parameters
    assert history["required"] == ["document"]
    assert set(history["properties"]) == {"document", "observed_at", "include_text"}


def test_stdio_mode_registers_inline_sync_tools(tmp_path: Path) -> None:
    """stdio serves one client, one tool at a time — the thread hop would buy
    nothing, so it must not be applied there."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})

    server = build_server(tmp_path)

    tools = server._tool_manager._tools
    assert len(tools) == 21
    assert not any(tool.is_async for tool in tools.values())


def test_http_mode_warms_caches_while_stdio_stays_lazy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cold index build holds the cache lock for its whole duration and
    stalls every concurrent request; the hosted server pays it at startup
    instead. stdio keeps the lazy path so a metadata-only client starts fast."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    warmed: list[int] = []
    monkeypatch.setattr(CorpusReader, "warm", lambda _self: warmed.append(1))

    build_server(tmp_path)
    assert warmed == []

    build_server(tmp_path, http=HttpConfig())
    assert warmed == [1]


def test_warm_builds_indices_and_skips_embeddings_without_an_embedder(
    tmp_path: Path,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    reader = CorpusReader(tmp_path)

    reader.warm()

    assert reader._slug_index is not None
    assert reader._body_index is not None
    # semantic_search is disabled without an embedder, so the ~200 MB index
    # would be dead weight.
    assert reader._embedding_index is None


def test_warm_builds_the_embedding_index_when_an_embedder_is_configured(
    tmp_path: Path,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    _write_embedding_file(tmp_path, "lover", "skatteloven", [("1", [1, 0])])
    reader = CorpusReader(tmp_path, embedder=_FakeEmbedder([1.0, 0.0]))

    reader.warm()

    assert reader._embedding_index is not None


def test_health_routes_report_process_and_corpus_readiness(tmp_path: Path) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    server = build_server(tmp_path, http=HttpConfig())
    _add_health_routes(server, tmp_path, HttpConfig())

    client = TestClient(server.streamable_http_app())

    healthz = client.get("/healthz")
    assert healthz.status_code == 200
    assert healthz.json() == {"status": "ok"}

    readyz = client.get("/readyz")
    assert readyz.status_code == 200
    # The attestation of this very server instance, verbatim, after ``status``
    # (ADR-0014 Decision 4): the release probe captures it as the process record.
    attestation = compute_attestation(
        tmp_path, oauth_configured=False, server_factory=lambda _: server
    )
    assert readyz.json() == {"status": "ready", **attestation.model_dump(mode="json")}
    assert next(iter(readyz.json())) == "status"
    assert readyz.json()["ready"] is True
    assert readyz.json()["credential_modes"] == ["token"]
    assert readyz.json()["oauth_configured"] is False


def test_readyz_reports_unavailable_when_the_corpus_manifest_disappears(
    tmp_path: Path,
) -> None:
    """A probe must fail the instance out when the corpus vanishes underneath
    it rather than letting it serve on. The attestation still describes the
    process — only ``ready`` moves — so the probe records what runs."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    server = build_server(tmp_path, http=HttpConfig())
    _add_health_routes(server, tmp_path, HttpConfig())
    attestation = compute_attestation(
        tmp_path, oauth_configured=False, server_factory=lambda _: server
    )
    (tmp_path / "manifest.json").unlink()

    response = TestClient(server.streamable_http_app()).get("/readyz")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", **attestation.payload(ready=False)}
    assert response.json()["ready"] is False


def test_readyz_recovers_when_the_corpus_manifest_reappears_without_recomputing_attestation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Readiness is observed on every request even though process identity is
    fixed at startup, so restoring the corpus must recover the same process."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    manifest = tmp_path / "manifest.json"
    manifest_bytes = manifest.read_bytes()
    server = build_server(tmp_path, http=HttpConfig())
    attestation = ProcessAttestation(
        ready=False,
        runtime_identity=RuntimeIdentity(
            tree_sha256="1" * 64,
            environment_sha256="2" * 64,
            interpreter="cpython 3.12.3",
        ),
        tool_surface_sha256="3" * 64,
        tool_count=17,
        credential_modes=("token",),
        oauth_configured=False,
    )
    monkeypatch.setattr(mcp_module, "compute_attestation", lambda *_a, **_k: attestation)
    manifest.unlink()
    _add_health_routes(server, tmp_path, HttpConfig())
    readyz = next(
        route.endpoint for route in server.streamable_http_app().routes if route.path == "/readyz"
    )

    unavailable = asyncio.run(readyz(None))
    manifest.write_bytes(manifest_bytes)
    recovered = asyncio.run(readyz(None))
    unavailable_payload = json.loads(unavailable.body)
    recovered_payload = json.loads(recovered.body)

    assert unavailable.status_code == 503
    assert unavailable_payload["status"] == "unavailable"
    assert unavailable_payload["ready"] is False
    assert recovered.status_code == 200
    assert recovered_payload["status"] == "ready"
    assert recovered_payload["ready"] is True
    assert {k: v for k, v in unavailable_payload.items() if k not in {"status", "ready"}} == {
        k: v for k, v in recovered_payload.items() if k not in {"status", "ready"}
    }


def test_readyz_attests_oauth_exactly_when_the_authkit_pair_is_configured(
    tmp_path: Path,
) -> None:
    """``credential_modes`` and ``oauth_configured`` are the process's own claim
    about the pair it started with — and the pair's URLs never reach the payload."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    creds = tmp_path / "credentials.json"
    write_credential_file(creds, [])
    config = HttpConfig(
        credentials_path=creds, authkit_domain=_AUTHKIT_DOMAIN, public_url=_PUBLIC_URL
    )
    server = build_server(tmp_path, http=config)
    _add_health_routes(server, tmp_path, config)

    response = TestClient(server.streamable_http_app()).get("/readyz")

    payload = response.json()
    assert payload["credential_modes"] == ["token", "oauth"]
    assert payload["oauth_configured"] is True
    assert payload == {
        "status": "ready",
        **compute_attestation(
            tmp_path, oauth_configured=True, server_factory=lambda _: server
        ).model_dump(mode="json"),
    }
    assert _AUTHKIT_DOMAIN not in response.text
    assert _PUBLIC_URL not in response.text
    assert str(creds) not in response.text


def test_readyz_attestation_is_computed_once_at_startup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Once, when the routes attach — never per request: the identity hashes
    the installed tree and enumerates the environment, and a probe loop must
    not pay for that on every poll (ADR-0014 Decision 4)."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    server = build_server(tmp_path, http=HttpConfig())
    calls: list[dict[str, object]] = []
    real = compute_attestation

    def counting(corpus_path: Path, **kwargs: object) -> object:
        calls.append({"corpus_path": corpus_path, **kwargs})
        return real(corpus_path, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(mcp_module, "compute_attestation", counting)

    _add_health_routes(server, tmp_path, HttpConfig())
    assert len(calls) == 1
    assert calls[0]["corpus_path"] == tmp_path
    assert calls[0]["oauth_configured"] is False
    # The seam hands back this very server: no second server is built to hash.
    factory = calls[0]["server_factory"]
    assert callable(factory)
    assert factory(tmp_path) is server

    client = TestClient(server.streamable_http_app())
    first = client.get("/readyz").json()
    second = client.get("/readyz").json()

    assert len(calls) == 1
    assert first == second


def test_serve_http_loads_dotenv_then_serves_over_streamable_http(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Same .env ordering contract as serve(), plus the bind address has to
    reach build_server so FastMCP configures its transport security for it."""
    calls: list[str] = []
    captured: dict[str, object] = {}
    monkeypatch.setattr(mcp_module, "load_env", lambda: calls.append("load_env"))

    class _FakeServer:
        def run(self, transport: str) -> None:
            calls.append(f"run:{transport}")

    built = _FakeServer()

    def fake_build(
        path: Path, *, http: HttpConfig | None = None, usage: UsageRecorder | None = None
    ) -> _FakeServer:
        captured["path"] = path
        captured["http"] = http
        captured["usage"] = usage
        calls.append("build")
        return built

    def fake_health(server: object, corpus_path: Path, http: HttpConfig) -> None:
        # Exact positional contract: the health routes attest the SERVED
        # instance against THIS corpus under THIS bind config — a swapped,
        # dropped or None argument would attest something else.
        captured["health"] = (server, corpus_path, http)
        calls.append("health")

    monkeypatch.setattr(mcp_module, "build_server", fake_build)
    monkeypatch.setattr(mcp_module, "_add_health_routes", fake_health)

    config = HttpConfig(host="127.0.0.1", port=9001, credentials_path=tmp_path / "creds.json")
    mcp_module.serve_http(tmp_path, config)

    assert calls == ["load_env", "build", "health", "run:streamable-http"]
    assert captured["path"] == tmp_path
    assert captured["http"] == config
    assert captured["health"] == (built, tmp_path, config)
    assert captured["health"][0] is built
    # Hosted mode counts usage for the operator (#479): a recorder reaches
    # the server it serves.
    assert isinstance(captured["usage"], UsageRecorder)


def test_serve_http_refuses_to_start_without_authentication(tmp_path: Path) -> None:
    """An unauthenticated server hands the whole tool surface to anyone who can
    reach the port. That must not be one forgotten flag away."""
    with pytest.raises(ConfigError) as excinfo:
        mcp_module.serve_http(tmp_path, HttpConfig())
    # Whole string: the refusal names both recovery routes, and an operator who
    # loses either one is pushed toward the insecure flag by omission.
    assert str(excinfo.value) == (
        "refusing to serve HTTP without authentication. Issue a credential "
        "with `lovspor tokens issue --label ...`, or pass --insecure-no-auth "
        "for a local development run."
    )


def test_serve_http_allows_no_auth_only_when_explicitly_asked_and_says_so(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stderr = _FlushSpy()
    monkeypatch.setattr(mcp_module, "load_env", lambda: None)
    monkeypatch.setattr(mcp_module.sys, "stderr", stderr)

    class _FakeServer:
        def run(self, transport: str) -> None:
            pass

    monkeypatch.setattr(mcp_module, "build_server", lambda *_a, **_k: _FakeServer())
    monkeypatch.setattr(mcp_module, "_add_health_routes", lambda *_: None)

    mcp_module.serve_http(tmp_path, HttpConfig(allow_insecure=True))

    # Whole string: this banner is the only thing standing between an
    # unauthenticated port and an operator who thinks it is protected.
    assert stderr.getvalue() == (
        "access: SERVING WITHOUT AUTHENTICATION (--insecure-no-auth). Every "
        "tool is open to anyone who can reach this port. Development only.\n"
    )
    assert stderr.flush_calls == 1


def test_http_mode_without_credentials_registers_no_auth(tmp_path: Path) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})

    server = build_server(tmp_path, http=HttpConfig(allow_insecure=True))

    assert server.settings.auth is None


def test_http_mode_with_credentials_installs_the_store_as_token_verifier(
    tmp_path: Path,
) -> None:
    """A bare token_verifier is a resource-server-only config: no authorization
    server, no /token, no /authorize, no discovery routes get mounted."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    creds = tmp_path / "credentials.json"
    write_credential_file(creds, [])

    server = build_server(tmp_path, http=HttpConfig(credentials_path=creds))

    assert isinstance(server._token_verifier, CredentialStore)
    assert server.settings.auth is not None
    # None keeps /.well-known/oauth-protected-resource off the app entirely.
    assert server.settings.auth.resource_server_url is None
    paths = {route.path for route in server.streamable_http_app().routes}
    assert not any(p.startswith("/.well-known") or p in {"/token", "/authorize"} for p in paths)


@pytest.mark.parametrize(
    "partial",
    [
        {"authkit_domain": _AUTHKIT_DOMAIN},
        {"public_url": _PUBLIC_URL},
    ],
)
def test_half_configured_hosted_oauth_is_rejected(partial: dict[str, str]) -> None:
    """Half a pair used to boot into the legacy opaque-token mode with discovery
    off and WorkOS JWTs never verified — a broken auth boundary that looks healthy."""
    with pytest.raises(ConfigError) as excinfo:
        HttpConfig(credentials_path=Path("creds.json"), **partial)
    # Whole string: "Pass both ... or neither" is the part that stops an
    # operator half-fixing this into the broken-but-healthy-looking mode.
    assert str(excinfo.value) == (
        "hosted OAuth needs --authkit-domain and --public-url together "
        "(LOVSPOR_AUTHKIT_DOMAIN / LOVSPOR_PUBLIC_URL). Pass both to enable "
        "self-service connectors, or neither for opaque-token mode."
    )


def test_http_config_binds_localhost_by_default() -> None:
    """The bind address is a deployment invariant, not a tuning knob: the
    droplet runs `lovspor mcp-http` behind Caddy, which terminates TLS and
    proxies to 127.0.0.1:8000, and the systemd unit relies on the process
    never reaching a public interface on its own. A default that drifted to
    0.0.0.0 would expose the whole corpus surface, bypassing the proxy, with
    nothing in the suite objecting."""
    config = HttpConfig()
    assert config.host == "127.0.0.1"
    assert config.port == 8000


def _half_pair_by_assignment() -> HttpConfig:
    config = HttpConfig()
    config.authkit_domain = _AUTHKIT_DOMAIN  # plain assignment runs no validator
    return config


@pytest.mark.parametrize(
    "make_bypassed",
    [
        pytest.param(
            lambda: HttpConfig().model_copy(update={"authkit_domain": _AUTHKIT_DOMAIN}),
            id="model_copy",
        ),
        pytest.param(
            lambda: HttpConfig.model_construct(authkit_domain=_AUTHKIT_DOMAIN),
            id="model_construct",
        ),
        pytest.param(_half_pair_by_assignment, id="assignment"),
    ],
)
def test_half_configured_oauth_is_refused_through_pydantic_escape_hatches(
    make_bypassed: Callable[[], HttpConfig],
    tmp_path: Path,
) -> None:
    """``model_construct``, ``model_copy(update=...)`` and attribute assignment all
    skip validators by design, so the constructor guard alone is not the invariant.
    Re-checking where the mode is decided is what stops a half pair reaching the auth
    wiring and silently selecting opaque-token mode."""
    bypassed = make_bypassed()
    creds = tmp_path / "credentials.json"
    write_credential_file(creds, [])
    store = CredentialStore(creds)

    with pytest.raises(ConfigError, match="together"):
        bypassed.oauth_pair()
    with pytest.raises(ConfigError, match="together"):
        mcp_module._auth_kwargs(bypassed, store)
    with pytest.raises(ConfigError, match="together"):
        mcp_module._build_verifier(bypassed, store)


@pytest.mark.parametrize(
    "wire",
    [
        pytest.param(lambda config: mcp_module._auth_kwargs(config, None), id="auth_kwargs"),
        pytest.param(lambda config: mcp_module._build_verifier(config, None), id="build_verifier"),
    ],
)
def test_half_configured_oauth_is_refused_with_authentication_disabled(
    wire: Callable[[HttpConfig], object],
) -> None:
    """``--insecure-no-auth`` means "no auth at all", not "skip the config checks".

    Both wiring functions return early when there is no verifier, so a half pair
    that reached them through an escape hatch used to slip past unexamined. The
    pair is checked before that early return, so a broken config reads the same
    whether or not authentication happens to be switched on."""
    bypassed = HttpConfig.model_construct(authkit_domain=_AUTHKIT_DOMAIN)

    with pytest.raises(ConfigError, match="together"):
        wire(bypassed)


def test_hosted_oauth_installs_workos_verification_and_turns_discovery_on(
    tmp_path: Path,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    creds = tmp_path / "credentials.json"
    write_credential_file(creds, [])

    server = build_server(
        tmp_path,
        http=HttpConfig(
            credentials_path=creds,
            authkit_domain=_AUTHKIT_DOMAIN,
            public_url=_PUBLIC_URL,
        ),
    )

    assert isinstance(server._token_verifier, CompositeVerifier)
    assert server.settings.auth is not None
    # WorkOS is advertised as the authorization server, lovspor as the RFC 8707
    # resource — that pair is what makes a ChatGPT/Claude connector able to log in.
    assert str(server.settings.auth.issuer_url).rstrip("/") == _AUTHKIT_DOMAIN
    assert str(server.settings.auth.resource_server_url).rstrip("/") == _PUBLIC_URL
    paths = {route.path for route in server.streamable_http_app().routes}
    assert "/.well-known/oauth-protected-resource/mcp" in paths


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Basic abc"},
        {"Authorization": "Bearer nope"},
    ],
)
def test_http_mode_rejects_missing_and_malformed_bearers_before_reaching_mcp(
    tmp_path: Path,
    headers: dict[str, str],
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    creds = tmp_path / "credentials.json"
    write_credential_file(creds, [])
    server = build_server(tmp_path, http=HttpConfig(credentials_path=creds))

    response = TestClient(
        server.streamable_http_app(),
        raise_server_exceptions=False,
    ).post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {}},
        headers=headers,
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"].startswith("Bearer ")
    assert response.json() == {
        "error": "invalid_token",
        "error_description": "Authentication required",
    }


def test_http_mode_rejects_an_expired_bearer_before_reaching_mcp(
    tmp_path: Path,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    creds = tmp_path / "credentials.json"
    token = "lsp_expired_test_token"
    write_credential_file(
        creds,
        [
            Credential(
                credential_id="beta-001",
                label="expired tester",
                token_sha256=hash_token(token),
                expires_at=datetime.now(UTC) - timedelta(days=1),
            ),
        ],
    )
    server = build_server(tmp_path, http=HttpConfig(credentials_path=creds))

    response = TestClient(
        server.streamable_http_app(),
        raise_server_exceptions=False,
    ).post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {}},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"].startswith("Bearer ")
    assert response.json() == {
        "error": "invalid_token",
        "error_description": "Authentication required",
    }


# ---------------------------------------------------------------------------
# Sprint 8 PR-D: EU / EEA cross-reference tools
# ---------------------------------------------------------------------------


def test_get_eu_basis_returns_celex_list_for_known_slug(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-pol": _record(
                slug="personopplysningsloven",
                title="Personopplysningsloven",
                eu_basis=["32016R0679"],
            ),
        },
    )
    result = CorpusReader(tmp_path).get_eu_basis("personopplysningsloven")
    assert result == {
        "slug": "personopplysningsloven",
        "doc_id": "nl-pol",
        "title": "Personopplysningsloven",
        "dataset": "lover",
        "eu_basis": ["32016R0679"],
    }


def test_get_eu_basis_returns_empty_list_for_act_without_eu_links(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="straffeloven", title="Straffeloven", eu_basis=[])},
    )
    result = CorpusReader(tmp_path).get_eu_basis("straffeloven")
    assert result["eu_basis"] == []


def test_get_eu_basis_unknown_slug_raises(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="known", title="Known", eu_basis=[])},
    )
    with pytest.raises(CorpusNotFoundError) as excinfo:
        CorpusReader(tmp_path).get_eu_basis("ghost")
    assert str(excinfo.value) == (
        "no current law with slug 'ghost'; use search_laws or list_recent_changes to discover slugs"
    )


def test_get_eu_basis_pre_sprint8_record_raises_corpus_stale(tmp_path: Path) -> None:
    """A manifest record with eu_basis=None signals the corpus predates
    Sprint 8 PR-D — return a remediation message instead of returning
    an empty list (which would be a silent lie)."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="legacy", title="Legacy", eu_basis=None)},
    )
    with pytest.raises(CorpusNotFoundError) as excinfo:
        CorpusReader(tmp_path).get_eu_basis("legacy")
    # Pinned whole: this is a "do not treat empty as absence" remediation,
    # the same class of message as the other anti-hallucination notices.
    assert str(excinfo.value) == (
        "eu_basis is unknown for 'legacy'; corpus predates Sprint 8 PR-D. "
        "Run 'git pull' in the corpus to refresh."
    )


def test_get_eu_basis_skips_tombstone(tmp_path: Path) -> None:
    """A removed record is not 'current' — get_eu_basis should treat
    the slug as unknown (same as other lookup tools)."""
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(
                slug="oldlaw",
                title="Oldlaw",
                eu_basis=["32016R0679"],
                status="removed",
            ),
        },
        write_files=False,
    )
    with pytest.raises(CorpusNotFoundError, match="no current law with slug 'oldlaw'"):
        CorpusReader(tmp_path).get_eu_basis("oldlaw")


def test_search_eu_implementations_finds_matching_acts(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-pol": _record(
                slug="personopplysningsloven",
                title="Personopplysningsloven",
                eu_basis=["32016R0679"],
            ),
            "nl-other": _record(
                slug="ekomloven",
                title="Ekomloven",
                eu_basis=["32016R0679", "32018L1972"],
            ),
            "nl-unrelated": _record(
                slug="straffeloven",
                title="Straffeloven",
                eu_basis=[],
            ),
        },
    )
    result = CorpusReader(tmp_path).search_eu_implementations("32016R0679")
    assert [hit["slug"] for hit in result] == ["ekomloven", "personopplysningsloven"]
    assert result[0] == {
        "slug": "ekomloven",
        "doc_id": "nl-other",
        "title": "Ekomloven",
        "dataset": "lover",
    }


def test_search_eu_implementations_is_case_insensitive(tmp_path: Path) -> None:
    """Lovdata stores CELEX lowercase; lovspor normalizes to uppercase
    at extraction time. The MCP tool accepts either form from callers."""
    _seed_corpus(
        tmp_path,
        {
            "nl-pol": _record(
                slug="personopplysningsloven",
                title="Personopplysningsloven",
                eu_basis=["32016R0679"],
            ),
        },
    )
    reader = CorpusReader(tmp_path)
    assert len(reader.search_eu_implementations("32016r0679")) == 1
    assert len(reader.search_eu_implementations("32016R0679")) == 1
    assert len(reader.search_eu_implementations("  32016R0679  ")) == 1


def test_search_eu_implementations_empty_query_returns_empty_list(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="x", title="X", eu_basis=["32016R0679"]),
        },
    )
    assert CorpusReader(tmp_path).search_eu_implementations("") == []
    assert CorpusReader(tmp_path).search_eu_implementations("   ") == []


def test_search_eu_implementations_no_matches_returns_empty_list(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="x", title="X", eu_basis=["32016R0679"]),
        },
    )
    assert CorpusReader(tmp_path).search_eu_implementations("32099Z9999") == []


def test_search_eu_implementations_skips_tombstones(tmp_path: Path) -> None:
    """A removed Norwegian act no longer 'implements' anything, so it
    must not appear in current EU-implementation results."""
    _seed_corpus(
        tmp_path,
        {
            "nl-current": _record(
                slug="alive",
                title="Alive",
                eu_basis=["32016R0679"],
            ),
            "nl-old": _record(
                slug="dead",
                title="Dead",
                eu_basis=["32016R0679"],
                status="removed",
            ),
        },
        write_files=False,
    )
    result = CorpusReader(tmp_path).search_eu_implementations("32016R0679")
    assert [hit["slug"] for hit in result] == ["alive"]


def test_search_eu_implementations_skips_pre_sprint8_records(tmp_path: Path) -> None:
    """Records with eu_basis=None (legacy schema) are silently skipped
    rather than raising. The migration will populate them on the
    next sync; in the meantime the reverse-lookup answer is partial
    but not wrong (we return the records we have authoritative
    answers for)."""
    _seed_corpus(
        tmp_path,
        {
            "nl-known": _record(
                slug="known",
                title="Known",
                eu_basis=["32016R0679"],
            ),
            "nl-legacy": _record(
                slug="legacy",
                title="Legacy",
                eu_basis=None,
            ),
        },
    )
    result = CorpusReader(tmp_path).search_eu_implementations("32016R0679")
    assert [hit["slug"] for hit in result] == ["known"]


# --- _diff_section_maps: pure section-map diff core (B2 diff tool) ---


def _sec(heading: str, body: str, chapter: str = "") -> dict[str, str]:
    """Build one parsed-section entry in the shape _parse_sections emits."""
    return {"heading": heading, "parent_chapter": chapter, "body": body}


def _secs(mapping: dict[str, dict[str, str]]) -> list[ParsedSection]:
    """Adapt the ``{id: section}`` maps these tests are written in to the ordered
    list _parse_sections now returns. Every id here is unique by construction, so
    occurrence is always 1; duplicate-id diffing has its own test below."""
    return [
        ParsedSection(
            section_id=sid,
            occurrence=1,
            heading=data["heading"],
            parent_chapter=data["parent_chapter"],
            body=data["body"],
        )
        for sid, data in mapping.items()
    ]


def test_diff_section_maps_identical_maps_is_empty() -> None:
    sections = {"1": _sec("§ 1. Formål", "Loven gjelder skatt.")}
    result = _diff_section_maps(_secs(sections), _secs(sections))
    assert result["summary"] == {
        "sections_added": 0,
        "sections_removed": 0,
        "sections_changed": 0,
    }
    assert result["sections"] == []


def test_diff_section_maps_added_section() -> None:
    before: dict[str, dict[str, str]] = {}
    after = {"2": _sec("§ 2. Virkeområde", "Ny paragraf.")}
    result = _diff_section_maps(_secs(before), _secs(after))
    assert result["summary"]["sections_added"] == 1
    [entry] = result["sections"]
    assert entry["section_id"] == "2"
    assert entry["change_type"] == "added"
    assert entry["heading"] == "§ 2. Virkeområde"
    assert "+Ny paragraf." in entry["unified_diff"]


def test_diff_section_maps_removed_section() -> None:
    before = {"3": _sec("§ 3. Opphevet", "Gammel tekst.")}
    after: dict[str, dict[str, str]] = {}
    result = _diff_section_maps(_secs(before), _secs(after))
    assert result["summary"]["sections_removed"] == 1
    [entry] = result["sections"]
    assert entry["change_type"] == "removed"
    assert "-Gammel tekst." in entry["unified_diff"]


def test_diff_section_maps_changed_body() -> None:
    before = {"1": _sec("§ 1. Formål", "Gammel setning.")}
    after = {"1": _sec("§ 1. Formål", "Ny setning.")}
    result = _diff_section_maps(_secs(before), _secs(after))
    assert result["summary"]["sections_changed"] == 1
    [entry] = result["sections"]
    assert entry["change_type"] == "changed"
    assert "-Gammel setning." in entry["unified_diff"]
    assert "+Ny setning." in entry["unified_diff"]


def test_diff_section_maps_retitle_with_identical_body_is_a_change() -> None:
    """A section keeps its id and body but the title changes — a real legal
    edit that a body-only diff would miss. The heading line is part of the
    diffed text so the retitle surfaces."""
    before = {"1": _sec("§ 1. Gammelt navn", "Samme tekst.")}
    after = {"1": _sec("§ 1. Nytt navn", "Samme tekst.")}
    result = _diff_section_maps(_secs(before), _secs(after))
    assert result["summary"]["sections_changed"] == 1
    diff = result["sections"][0]["unified_diff"]
    assert "-§ 1. Gammelt navn" in diff
    assert "+§ 1. Nytt navn" in diff


def test_diff_section_maps_emits_sections_in_natural_order() -> None:
    before: dict[str, dict[str, str]] = {}
    after = {
        "5-10": _sec("§ 5-10. Ti", "x"),
        "1": _sec("§ 1. En", "x"),
        "5-2": _sec("§ 5-2. To", "x"),
    }
    result = _diff_section_maps(_secs(before), _secs(after))
    assert [e["section_id"] for e in result["sections"]] == ["1", "5-2", "5-10"]


def test_diff_section_maps_mixed_add_remove_change() -> None:
    before = {
        "1": _sec("§ 1. Formål", "Uendret."),
        "2": _sec("§ 2. Fjernes", "Borte snart."),
        "3": _sec("§ 3. Endres", "Før."),
    }
    after = {
        "1": _sec("§ 1. Formål", "Uendret."),
        "3": _sec("§ 3. Endres", "Etter."),
        "4": _sec("§ 4. Ny", "Lagt til."),
    }
    result = _diff_section_maps(_secs(before), _secs(after))
    assert result["summary"] == {
        "sections_added": 1,
        "sections_removed": 1,
        "sections_changed": 1,
    }
    by_id = {e["section_id"]: e["change_type"] for e in result["sections"]}
    assert by_id == {"2": "removed", "3": "changed", "4": "added"}


def test_diff_section_maps_is_deterministic() -> None:
    before = {"1": _sec("§ 1. A", "gammel")}
    after = {"1": _sec("§ 1. A", "ny"), "2": _sec("§ 2. B", "ny b")}
    once = _diff_section_maps(_secs(before), _secs(after))
    twice = _diff_section_maps(_secs(before), _secs(after))
    assert once == twice


def test_diff_section_maps_uses_natural_order_and_omits_unchanged() -> None:
    before = {
        "1": _sec("§ 1. Uendret", "samme"),
        "5-10": _sec("§ 5-10. Ti", "gammel ti"),
        "5-2": _sec("§ 5-2. To", "gammel to"),
    }
    after = {
        "1": _sec("§ 1. Uendret", "samme"),
        "5-2": _sec("§ 5-2. To", "ny to"),
        "5-10": _sec("§ 5-10. Ti", "ny ti"),
    }

    result = _diff_section_maps(_secs(before), _secs(after))

    assert [entry["section_id"] for entry in result["sections"]] == ["5-2", "5-10"]
    assert all(entry["section_id"] != "1" for entry in result["sections"])
    assert json.dumps(result, sort_keys=True, ensure_ascii=False) == json.dumps(
        _diff_section_maps(_secs(before), _secs(after)),
        sort_keys=True,
        ensure_ascii=False,
    )


def test_diff_section_maps_marks_retitle_as_changed() -> None:
    before = {"1-1": _sec("§ 1-1. Gammelt navn", "Uendret brødtekst.")}
    after = {"1-1": _sec("§ 1-1. Nytt navn", "Uendret brødtekst.")}

    result = _diff_section_maps(_secs(before), _secs(after))

    assert result["summary"] == {
        "sections_added": 0,
        "sections_removed": 0,
        "sections_changed": 1,
    }
    assert result["sections"][0]["change_type"] == "changed"
    assert "-§ 1-1. Gammelt navn" in result["sections"][0]["unified_diff"]
    assert "+§ 1-1. Nytt navn" in result["sections"][0]["unified_diff"]


def test_diff_section_maps_marks_empty_body_retitle_as_changed() -> None:
    before = {"1-1": _sec("§ 1-1. Gammelt navn", "")}
    after = {"1-1": _sec("§ 1-1. Nytt navn", "")}

    result = _diff_section_maps(_secs(before), _secs(after))

    assert result["summary"]["sections_changed"] == 1
    assert result["sections"][0]["unified_diff"] == "\n".join(
        [
            "--- before",
            "+++ after",
            "@@ -1 +1 @@",
            "-§ 1-1. Gammelt navn",
            "+§ 1-1. Nytt navn",
        ],
    )


# --- CorpusReader.diff_law_versions: version-to-version section diff ---


def _law_md(sections: list[tuple[str, str, str]]) -> str:
    """Render a minimal lovspor-shaped Markdown doc (frontmatter + H1 +
    one chapter) from ``(section_id, title, body)`` triples."""
    lines = [
        "---",
        "id: nl-1",
        "title: Skatteloven",
        "---",
        "",
        "# Skatteloven",
        "",
        "## Kapittel 1. Alminnelige bestemmelser",
        "",
    ]
    for sid, title, body in sections:
        lines += [f"### § {sid}. {title}", "", body, ""]
    return "\n".join(lines)


def _rev(content: str, sha: str) -> RevisionResult:
    return RevisionResult(
        content=content,
        sha=sha,
        commit_date=datetime(2026, 1, 1, tzinfo=UTC),
    )


def test_diff_law_versions_reports_added_removed_changed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    before = _law_md(
        [
            ("1", "Formål", "Loven gjelder skatt."),
            ("2", "Virkeområde", "Gjelder hele landet."),
            ("3", "Opphevet", "Skal oppheves."),
        ],
    )
    after = _law_md(
        [
            ("1", "Formål", "Loven gjelder skatt."),
            ("2", "Virkeområde", "Gjelder hele riket."),
            ("4", "Ny", "Ny paragraf."),
        ],
    )
    revs = {
        date(2020, 1, 1): _rev(before, "sha-a"),
        date(2024, 1, 1): _rev(after, "sha-b"),
    }

    def fake_resolve(
        _repo_path: Path,
        _current_path: str,
        target_date: date,
    ) -> RevisionResult:
        return revs[target_date]

    monkeypatch.setattr("lovspor.mcp.resolve_law_at_revision", fake_resolve)

    result = CorpusReader(tmp_path).diff_law_versions(
        "skatteloven",
        "2020-01-01",
        "2024-01-01",
    )

    assert result["slug"] == "skatteloven"
    assert result["date_a"] == "2020-01-01"
    assert result["date_b"] == "2024-01-01"
    assert result["resolved_commit_a"] == "sha-a"
    assert result["resolved_commit_b"] == "sha-b"
    assert result["summary"] == {
        "sections_added": 1,
        "sections_removed": 1,
        "sections_changed": 1,
    }
    by_id = {e["section_id"]: e["change_type"] for e in result["sections"]}
    assert by_id == {"2": "changed", "3": "removed", "4": "added"}
    added = next(e for e in result["sections"] if e["section_id"] == "4")
    assert added["unified_diff"] == "\n".join(
        [
            "--- before",
            "+++ after",
            "@@ -0,0 +1,2 @@",
            "+§ 4. Ny",
            "+Ny paragraf.",
        ],
    )
    removed = next(e for e in result["sections"] if e["section_id"] == "3")
    assert removed["unified_diff"] == "\n".join(
        [
            "--- before",
            "+++ after",
            "@@ -1,2 +0,0 @@",
            "-§ 3. Opphevet",
            "-Skal oppheves.",
        ],
    )


def test_diff_law_versions_counts_multiple_changed_sections(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    before = _law_md(
        [
            ("1", "Formål", "Gammel formålstekst."),
            ("2", "Virkeområde", "Gammelt virkeområde."),
        ],
    )
    after = _law_md(
        [
            ("1", "Formål", "Ny formålstekst."),
            ("2", "Virkeområde", "Nytt virkeområde."),
        ],
    )

    def fake_resolve(
        _repo_path: Path,
        _current_path: str,
        target_date: date,
    ) -> RevisionResult:
        return _rev(before, "sha-a") if target_date == date(2020, 1, 1) else _rev(after, "sha-b")

    monkeypatch.setattr("lovspor.mcp.resolve_law_at_revision", fake_resolve)

    result = CorpusReader(tmp_path).diff_law_versions(
        "skatteloven",
        "2020-01-01",
        "2024-01-01",
    )

    assert result["summary"] == {
        "sections_added": 0,
        "sections_removed": 0,
        "sections_changed": 2,
    }
    assert [entry["section_id"] for entry in result["sections"]] == ["1", "2"]


def test_diff_law_versions_same_content_yields_empty_diff_but_reports_commits(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Identical content on both dates → no section entries, yet the response
    still reports which two commits were compared."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    md = _law_md([("1", "Formål", "Loven gjelder skatt.")])

    def fake_resolve(
        _repo_path: Path,
        _current_path: str,
        target_date: date,
    ) -> RevisionResult:
        return _rev(md, "sha-x" if target_date == date(2020, 1, 1) else "sha-y")

    monkeypatch.setattr("lovspor.mcp.resolve_law_at_revision", fake_resolve)

    result = CorpusReader(tmp_path).diff_law_versions(
        "skatteloven",
        "2020-01-01",
        "2024-01-01",
    )
    assert result["sections"] == []
    assert result["summary"] == {
        "sections_added": 0,
        "sections_removed": 0,
        "sections_changed": 0,
    }
    assert result["resolved_commit_a"] == "sha-x"
    assert result["resolved_commit_b"] == "sha-y"


def test_diff_law_versions_carries_adr_0002_temporal_markers(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The response restates the ADR-0002 contract machine-readably: both
    sides are corpus states at end-of-day UTC and the tool never determines
    legal validity. Values pinned exactly — a renamed key or a silently
    flipped value must show up as a red test, and ``is False`` guards
    against a falsy-but-wrong substitute (0, None, "")."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    md = _law_md([("1", "Formål", "Loven gjelder skatt.")])

    def fake_resolve(
        _repo_path: Path,
        _current_path: str,
        target_date: date,
    ) -> RevisionResult:
        return _rev(md, "sha-x" if target_date == date(2020, 1, 1) else "sha-y")

    monkeypatch.setattr("lovspor.mcp.resolve_law_at_revision", fake_resolve)

    result = CorpusReader(tmp_path).diff_law_versions(
        "skatteloven",
        "2020-01-01",
        "2024-01-01",
    )

    assert result["temporal_basis"] == "corpus_history"
    assert result["cutoff_timezone"] == "UTC"
    assert result["legal_validity_determined"] is False


def test_diff_law_versions_ignores_frontmatter_metadata_churn(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    body = "\n".join(
        [
            "# Skatteloven",
            "",
            "## Kapittel 1. Alminnelige bestemmelser",
            "",
            "### § 1. Formål",
            "",
            "Loven gjelder skatt.",
            "",
        ],
    )
    before = (
        "---\n"
        "id: nl-1\n"
        "title: Skatteloven\n"
        "retrieved_at: 2020-01-01T00:00:00Z\n"
        f"xml_hash: {'a' * 64}\n"
        "---\n\n"
        f"{body}"
    )
    after = (
        "---\n"
        "id: nl-1\n"
        "title: Skatteloven\n"
        "retrieved_at: 2024-01-01T00:00:00Z\n"
        f"xml_hash: {'b' * 64}\n"
        "---\n\n"
        f"{body}"
    )

    def fake_resolve(
        _repo_path: Path,
        _current_path: str,
        target_date: date,
    ) -> RevisionResult:
        return _rev(before, "sha-a") if target_date == date(2020, 1, 1) else _rev(after, "sha-b")

    monkeypatch.setattr("lovspor.mcp.resolve_law_at_revision", fake_resolve)

    result = CorpusReader(tmp_path).diff_law_versions(
        "skatteloven",
        "2020-01-01",
        "2024-01-01",
    )

    assert result["sections"] == []
    assert result["summary"] == {
        "sections_added": 0,
        "sections_removed": 0,
        "sections_changed": 0,
    }
    serialized = json.dumps(result, sort_keys=True)
    assert "retrieved_at" not in serialized
    assert "xml_hash" not in serialized


def test_diff_law_versions_rejects_manifest_path_escaping_corpus_root(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    evil = _record(slug="evil", title="Evil").model_copy(
        update={"markdown_path": "../../../../etc/passwd"},
    )
    _seed_corpus(tmp_path, {"nl-1": evil}, write_files=False)

    def fail_if_called(*_args: object) -> RevisionResult:
        raise AssertionError("timetravel must not run for an escaping path")

    monkeypatch.setattr("lovspor.mcp.resolve_law_at_revision", fail_if_called)

    with pytest.raises(CorpusNotFoundError, match="escapes corpus root"):
        CorpusReader(tmp_path).diff_law_versions("evil", "2020-01-01", "2024-01-01")


def test_diff_law_versions_rejects_non_iso_date_a(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})

    def fail_if_called(*_args: object) -> RevisionResult:
        raise AssertionError("timetravel lookup should not run")

    monkeypatch.setattr("lovspor.mcp.resolve_law_at_revision", fail_if_called)

    with pytest.raises(
        ValueError,
        match=r"^date_a must be ISO date YYYY-MM-DD, got '01-01-2020'$",
    ):
        CorpusReader(tmp_path).diff_law_versions("skatteloven", "01-01-2020", "2024-01-01")


def test_diff_law_versions_rejects_non_iso_date_b_before_timetravel(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})

    def fail_if_called(*_args: object) -> RevisionResult:
        raise AssertionError("timetravel lookup should not run")

    monkeypatch.setattr("lovspor.mcp.resolve_law_at_revision", fail_if_called)

    with pytest.raises(
        ValueError,
        match=r"^date_b must be ISO date YYYY-MM-DD, got '01-01-2024'$",
    ):
        CorpusReader(tmp_path).diff_law_versions("skatteloven", "2020-01-01", "01-01-2024")


@pytest.mark.parametrize("value", _WIDER_THAN_YYYY_MM_DD)
@pytest.mark.parametrize("field", ["date_a", "date_b"])
def test_diff_law_versions_refuses_wider_iso_forms_than_the_contract(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    field: str,
    value: str,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})

    def fail_if_called(*_args: object) -> RevisionResult:
        raise AssertionError("timetravel lookup should not run")

    monkeypatch.setattr("lovspor.mcp.resolve_law_at_revision", fail_if_called)
    dates = {"date_a": "2020-01-01", "date_b": "2024-01-01", field: value}

    with pytest.raises(ValueError) as exc_info:
        CorpusReader(tmp_path).diff_law_versions("skatteloven", dates["date_a"], dates["date_b"])
    assert str(exc_info.value) == f"{field} must be ISO date YYYY-MM-DD, got {value!r}"


def test_diff_law_versions_allows_todays_utc_date(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    today = datetime.now(UTC).date()
    seen: list[date] = []
    md = _law_md([("1", "Formål", "Loven gjelder skatt.")])

    def fake_resolve(
        _repo_path: Path,
        _current_path: str,
        target_date: date,
    ) -> RevisionResult:
        seen.append(target_date)
        return _rev(md, f"sha-{len(seen)}")

    monkeypatch.setattr("lovspor.mcp.resolve_law_at_revision", fake_resolve)

    result = CorpusReader(tmp_path).diff_law_versions(
        "skatteloven",
        today.isoformat(),
        today.isoformat(),
    )

    assert seen == [today, today]
    assert result["date_a"] == today.isoformat()
    assert result["date_b"] == today.isoformat()


def test_diff_law_versions_rejects_future_date_b(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})

    def fail_if_called(*_args: object) -> RevisionResult:
        raise AssertionError("timetravel lookup should not run")

    monkeypatch.setattr("lovspor.mcp.resolve_law_at_revision", fail_if_called)

    today = datetime.now(UTC).date()
    with pytest.raises(
        ValueError,
        match=rf"^date_b 2999-01-01 is in the future \(today is {today.isoformat()}\)$",
    ):
        CorpusReader(tmp_path).diff_law_versions("skatteloven", "2020-01-01", "2999-01-01")


def test_diff_law_versions_translates_missing_revision_to_corpus_not_found(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _git_init_corpus(tmp_path)
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    _commit_corpus_at(tmp_path, "add(lov): skatteloven", "2026-01-01T12:00:00+00:00")

    def fake_resolve(*_args: object) -> RevisionResult:
        raise RevisionNotFoundError("too early")

    monkeypatch.setattr("lovspor.mcp.resolve_law_at_revision", fake_resolve)

    with pytest.raises(
        CorpusNotFoundError,
        match=(
            r"^law 'skatteloven' did not exist in the corpus on 2018-01-01; "
            r"call get_law_history\('skatteloven'\) to see when it first appeared$"
        ),
    ):
        CorpusReader(tmp_path).diff_law_versions("skatteloven", "2018-01-01", "2024-01-01")


# --- diff_law_versions over a real git corpus (end-to-end, no monkeypatch) ---


def _law_body(title: str, sections: list[tuple[str, str, str]]) -> str:
    """Body portion (H1 + one chapter + sections) that _seed_corpus / _write_doc
    wrap in frontmatter. _strip_frontmatter_and_h1 removes the frontmatter and
    the H1, leaving the chapter + sections the diff parses."""
    lines = [f"# {title}", "", "## Kapittel 1. Alminnelige bestemmelser", ""]
    for sid, sec_title, sec_body in sections:
        lines += [f"### § {sid}. {sec_title}", "", sec_body, ""]
    return "\n".join(lines)


def _write_doc(path: Path, title: str, body: str) -> None:
    path.write_text(f"---\nid: nl-1\ntitle: {title}\n---\n\n{body}", encoding="utf-8")


def _commit_corpus_at(repo: Path, message: str, when: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", message],
        cwd=repo,
        check=True,
        capture_output=True,
        env=env,
    )
    return subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def test_diff_law_versions_end_to_end_over_real_git(tmp_path: Path) -> None:
    """Full path with no monkeypatch: two committed versions at two dates,
    diffed via git-follow. Uses an æøå slug so the core.quotePath handling in
    timetravel is exercised end-to-end."""
    repo = tmp_path / "lovverk"
    _git_init_corpus(repo)
    slug = "arbeidsmiljøloven-aml"
    title = "Arbeidsmiljøloven"
    v1 = _law_body(
        title,
        [
            ("1-1", "Formål", "Sikre et godt arbeidsmiljø."),
            ("1-2", "Virkeområde", "Gjelder norsk landterritorium."),
        ],
    )
    _seed_corpus(
        repo,
        {"nl-1": _record(slug=slug, title=title)},
        body_for={slug: v1},
    )
    sha_a = _commit_corpus_at(repo, "add(lov): aml", "2020-01-01T12:00:00+00:00")

    v2 = _law_body(
        title,
        [
            ("1-1", "Formål", "Sikre et godt arbeidsmiljø."),
            ("1-2", "Virkeområde", "Gjelder også Svalbard."),
            ("1-3", "Ny bestemmelse", "Trer i kraft 2024."),
        ],
    )
    _write_doc(repo / "lover" / f"{slug}.md", title, v2)
    sha_b = _commit_corpus_at(repo, "update(lov): aml", "2024-01-01T12:00:00+00:00")

    result = CorpusReader(repo).diff_law_versions(slug, "2020-06-01", "2024-06-01")

    assert result["summary"] == {
        "sections_added": 1,
        "sections_removed": 0,
        "sections_changed": 1,
    }
    by_id = {e["section_id"]: e["change_type"] for e in result["sections"]}
    assert by_id == {"1-2": "changed", "1-3": "added"}
    assert result["resolved_commit_a"] == sha_a
    assert result["resolved_commit_b"] == sha_b
    changed = next(e for e in result["sections"] if e["section_id"] == "1-2")
    assert "-Gjelder norsk landterritorium." in changed["unified_diff"]
    assert "+Gjelder også Svalbard." in changed["unified_diff"]


# --- flat (chapterless) laws: sections render as ## § N., not ### § N. ---


@pytest.mark.parametrize(
    ("line", "section_id", "title"),
    [
        ("## § 1. Formål", "1", "Formål"),
        ("## § 14.", "14", None),
        ("## § 13. (Opphevet)", "13", "(Opphevet)"),
        ("### § 5-12. Title", "5-12", "Title"),
        ("### § 5", "5", None),
    ],
)
def test_section_heading_regex_matches_real_heading_shapes(
    line: str,
    section_id: str,
    title: str | None,
) -> None:
    match = _SECTION_HEADING.match(line)

    assert match is not None
    assert match.group(1) == section_id
    assert match.group(2) == title


def test_section_heading_regex_does_not_match_chapter_heading() -> None:
    assert _SECTION_HEADING.match("## Kapittel 1.") is None


def test_parse_sections_recognizes_h2_flat_law_sections() -> None:
    """Flat laws with no chapter level render paragraphs as ``## § N.`` (H2).
    _parse_sections must treat those as sections, not chapters. Regression for
    vrakloven and ~18% of multi-version laws that parsed to zero sections."""
    body = (
        "## § 1. Formål\n\nLoven gjelder berging.\n\n## § 2. Virkeområde\n\nGjelder hele landet.\n"
    )
    sections = _parse_sections(body)
    assert [s["section_id"] for s in sections] == ["1", "2"]
    assert sections[0]["heading"] == "§ 1. Formål"
    assert sections[0]["parent_chapter"] == ""
    assert sections[0]["body"] == "Loven gjelder berging."


def test_parse_sections_h2_titleless_section_with_trailing_dot() -> None:
    """``## § 14.`` (H2, trailing dot, no title) is how flat laws render a
    titleless paragraph — it must still parse as section 14."""
    body = "## § 13. (Opphevet)\n\nx\n\n## § 14.\n\nInnhold.\n"
    sections = _parse_sections(body)
    assert [s["section_id"] for s in sections] == ["13", "14"]
    assert sections[0]["heading"] == "§ 13. (Opphevet)"
    assert sections[1]["heading"] == "§ 14"
    assert sections[1]["body"] == "Innhold."


def test_parse_sections_still_handles_chaptered_h3_sections() -> None:
    """Regression: chaptered laws keep working — ``## Kapittel`` is a chapter,
    ``### § N-M`` is the section under it."""
    body = "## Kapittel 1. Alminnelig\n\n### § 1-1. Start\n\nBody.\n"
    sections = _parse_sections(body)
    assert [s["section_id"] for s in sections] == ["1-1"]
    assert sections[0]["parent_chapter"] == "Kapittel 1. Alminnelig"
    assert sections[0]["body"] == "Body."


def test_parse_sections_letter_led_id_under_a_roman_chapter() -> None:
    """Real corpus shape (forskrift-om-kulturhistoriske-eiendommer): the act
    numbers its closing chapter ``Kapittel X`` and its one section ``§ x-1``.
    The digit-led grammar dropped it — the last class B
    ``unparsed_section_heading`` audit finding — so the provision was
    unreachable by ``get_section`` and unlisted by ``list_sections``."""
    body = (
        "### § 9-1. Omfang\n\nEldre del.\n\n"
        "## Kapittel X. Ikraftsetting\n\n"
        "### § x-1. Ikraftsetting\n\n"
        "Forskriften trer i kraft straks.\n"
    )
    sections = _parse_sections(body)
    assert [s["section_id"] for s in sections] == ["9-1", "x-1"]
    assert sections[1]["heading"] == "§ x-1. Ikraftsetting"
    assert sections[1]["parent_chapter"] == "Kapittel X. Ikraftsetting"
    assert sections[1]["body"] == "Forskriften trer i kraft straks."


def test_parse_sections_mixed_h2_section_and_h2_chapter() -> None:
    """``## §`` is a section; ``## Kapittel`` (no ``§``) is still a chapter."""
    body = "## Kapittel 1.\n\n### § 1-1. A\n\nx\n\n## § 2. B\n\ny\n"
    sections = _parse_sections(body)
    assert [s["section_id"] for s in sections] == ["1-1", "2"]
    assert sections[0]["parent_chapter"] == "Kapittel 1."
    assert sections[1]["parent_chapter"] == "Kapittel 1."


def test_list_and_get_section_work_on_flat_h2_law(tmp_path: Path) -> None:
    """End-to-end via the public tools: a flat law is now navigable."""
    flat = "# Vrakloven\n\n## § 1. Formål\n\nLoven gjelder berging.\n\n## § 2.\n\nMer.\n"
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="vrakloven", title="Vrakloven")},
        body_for={"vrakloven": flat},
    )
    reader = CorpusReader(tmp_path)
    assert [s["section_id"] for s in reader.list_sections("vrakloven")] == ["1", "2"]
    section = reader.get_section("vrakloven", "1")
    assert section["heading"] == "§ 1. Formål"
    assert section["parent_chapter"] == ""
    assert section["body"] == "Loven gjelder berging."


def test_flat_h2_law_section_cross_references_and_search_body_work(tmp_path: Path) -> None:
    flat = (
        "# Flat lov\n\n"
        "## § 1. Formål\n\n"
        "Se § 2. søkeord-flat.\n\n"
        "## § 2. Definisjoner\n\n"
        "Definisjonstekst.\n"
    )
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="flat-lov", title="Flat lov")},
        body_for={"flat-lov": flat},
    )

    reader = CorpusReader(tmp_path)
    section = reader.get_section("flat-lov", "1")

    assert section["cross_references"] == [
        {
            "text": "§ 2",
            "target_slug": "flat-lov",
            "target_section_id": "2",
            "valid": True,
            "reason": None,
        },
    ]
    assert [hit["slug"] for hit in reader.search_body("søkeord-flat")] == ["flat-lov"]


def test_diff_law_versions_diffs_flat_h2_law_sections(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="vrakloven", title="Vrakloven")})
    before = "\n".join(
        [
            "---",
            "id: nl-1",
            "title: Vrakloven",
            "---",
            "",
            "# Vrakloven",
            "",
            "## § 1. Formål",
            "",
            "Gammel tekst.",
            "",
            "## § 2.",
            "",
            "Uendret.",
            "",
        ],
    )
    after = "\n".join(
        [
            "---",
            "id: nl-1",
            "title: Vrakloven",
            "---",
            "",
            "# Vrakloven",
            "",
            "## § 1. Formål",
            "",
            "Ny tekst.",
            "",
            "## § 2.",
            "",
            "Uendret.",
            "",
            "## § 3. Ny",
            "",
            "Ny paragraf.",
            "",
        ],
    )

    def fake_resolve(
        _repo_path: Path,
        _current_path: str,
        target_date: date,
    ) -> RevisionResult:
        return _rev(before, "sha-a") if target_date == date(2020, 1, 1) else _rev(after, "sha-b")

    monkeypatch.setattr("lovspor.mcp.resolve_law_at_revision", fake_resolve)

    result = CorpusReader(tmp_path).diff_law_versions(
        "vrakloven",
        "2020-01-01",
        "2024-01-01",
    )

    assert result["summary"] == {
        "sections_added": 1,
        "sections_removed": 0,
        "sections_changed": 1,
    }
    assert [(entry["section_id"], entry["change_type"]) for entry in result["sections"]] == [
        ("1", "changed"),
        ("3", "added"),
    ]


# --- duplicate § ids: section ids are NOT unique within a document ---
#
# Two real shapes from the corpus (lovverk @ 1cac8a60, 7 documents affected):
#   betalingssystemloven  — a `§ 6-2` in Kapittel 6 and another in Kapittel 7
#   førerkortforskriften  — Vedlegg 1 and Vedlegg 2 each restart at `§ 1`
# Before this fix `_parse_sections` keyed a dict by section_id and assigned
# last-wins, so `§ 6-2. Forskrifter` was unreachable via get_section, absent
# from list_sections, and invisible to diff_law_versions.

_DUPLICATE_ID_BODY = (
    "## Kapittel 6. Øvrige bestemmelser\n\n"
    "### § 6-1. Tilsyn\n\nNoregs Bank fører tilsyn.\n\n"
    "### § 6-2. Forskrifter\n\nKongen kan gi forskrifter.\n\n"
    "### § 6-2. Endringer i andre lover\n\nFra den tid loven trer i kraft.\n"
)

_APPENDIX_BODY = (
    "## Kapittel 1. Alminnelige bestemmelser\n\n"
    "### § 1. Definisjoner\n\nHoveddelens definisjoner.\n\n"
    "## Vedlegg 1 – Helsekrav\n\n"  # noqa: RUF001 — en dash is verbatim Lovdata text
    "### Kapittel 1. Definisjoner\n\n"
    "### § 1. Definisjoner\n\nVedleggets definisjoner.\n"
)


def test_parse_sections_preserves_both_occurrences_of_a_duplicate_id() -> None:
    """Two `§ 6-2` headings in one act are two sections, not one.

    Regression for betalingssystemloven: the dict-keyed parser dropped
    `§ 6-2. Forskrifter` entirely.
    """
    sections = _parse_sections(_DUPLICATE_ID_BODY)
    dupes = [s for s in sections if s["section_id"] == "6-2"]
    assert [s["heading"] for s in dupes] == [
        "§ 6-2. Forskrifter",
        "§ 6-2. Endringer i andre lover",
    ]
    assert [s["occurrence"] for s in dupes] == [1, 2]
    assert dupes[0]["body"] == "Kongen kan gi forskrifter."


def test_parse_sections_keeps_appendix_sections_separate_from_the_main_body() -> None:
    """An appendix restarts § numbering; its § 1 must not shadow the body's § 1."""
    sections = _parse_sections(_APPENDIX_BODY)
    ones = [s for s in sections if s["section_id"] == "1"]
    assert len(ones) == 2
    assert ones[0]["parent_chapter"] == "Kapittel 1. Alminnelige bestemmelser"
    assert ones[0]["body"] == "Hoveddelens definisjoner."
    assert ones[1]["parent_chapter"] == "Vedlegg 1 – Helsekrav"  # noqa: RUF001
    assert ones[1]["body"] == "Vedleggets definisjoner."


def test_parse_sections_numbers_occurrences_per_id_not_globally() -> None:
    """`occurrence` counts within one section_id — a unique id is always 1."""
    sections = _parse_sections(_DUPLICATE_ID_BODY)
    by_id = {(s["section_id"], s["occurrence"]) for s in sections}
    assert by_id == {("6-1", 1), ("6-2", 1), ("6-2", 2)}


def test_list_sections_lists_every_occurrence_of_a_duplicate_id(tmp_path: Path) -> None:
    """The TOC must not silently omit a section that shares an id with another."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="betalingssystemloven", title="Betalingssystemloven")},
        body_for={"betalingssystemloven": _DUPLICATE_ID_BODY},
    )
    rows = CorpusReader(tmp_path).list_sections("betalingssystemloven")
    assert [(r["section_id"], r["heading"]) for r in rows] == [
        ("6-1", "§ 6-1. Tilsyn"),
        ("6-2", "§ 6-2. Forskrifter"),
        ("6-2", "§ 6-2. Endringer i andre lover"),
    ]
    assert [r["occurrence"] for r in rows] == [1, 1, 2]


def test_get_section_refuses_to_guess_on_an_ambiguous_id(tmp_path: Path) -> None:
    """Silently returning one of two `§ 6-2` is a hallucination vector: the AI
    would quote 'Endringer i andre lover' when asked about § 6-2. Raise, and
    name both occurrences so the caller can recover in one round trip."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="betalingssystemloven", title="Betalingssystemloven")},
        body_for={"betalingssystemloven": _DUPLICATE_ID_BODY},
    )
    reader = CorpusReader(tmp_path)
    with pytest.raises(CorpusAmbiguousSectionError) as excinfo:
        reader.get_section("betalingssystemloven", "6-2")
    # Pinned whole: this message is the recovery path — it must name BOTH
    # occurrences with their chapter, or the AI cannot re-ask correctly and is
    # left to guess which § 6-2 it was shown.
    assert str(excinfo.value) == (
        "section '6-2' is ambiguous in 'betalingssystemloven': 2 sections "
        "share that id — "
        "occurrence=1: § 6-2. Forskrifter [Kapittel 6. Øvrige bestemmelser]; "
        "occurrence=2: § 6-2. Endringer i andre lover [Kapittel 6. Øvrige bestemmelser]. "
        "Re-call with occurrence=N to choose one."
    )


def test_ambiguity_message_omits_the_chapter_when_the_sections_have_none(
    tmp_path: Path,
) -> None:
    """Duplicate ids in an act with no chapter headings: each candidate is
    listed bare, with no empty ``[]`` bracket. The chapter suffix is the only
    part of the recovery message that is conditional, and nothing exercised its
    absent-chapter branch — so a mutation there could not be caught."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="chapterless", title="Chapterless")},
        body_for={
            "chapterless": (
                "### § 6-2. Forskrifter\n\nKongen kan gi forskrifter.\n\n"
                "### § 6-2. Endringer i andre lover\n\nFra den tid loven trer i kraft.\n"
            ),
        },
    )

    with pytest.raises(CorpusAmbiguousSectionError) as excinfo:
        CorpusReader(tmp_path).get_section("chapterless", "6-2")

    assert str(excinfo.value) == (
        "section '6-2' is ambiguous in 'chapterless': 2 sections share that id — "
        "occurrence=1: § 6-2. Forskrifter; "
        "occurrence=2: § 6-2. Endringer i andre lover. "
        "Re-call with occurrence=N to choose one."
    )


def test_get_section_returns_the_requested_occurrence(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="betalingssystemloven", title="Betalingssystemloven")},
        body_for={"betalingssystemloven": _DUPLICATE_ID_BODY},
    )
    reader = CorpusReader(tmp_path)
    first = reader.get_section("betalingssystemloven", "6-2", occurrence=1)
    second = reader.get_section("betalingssystemloven", "6-2", occurrence=2)
    assert first["heading"] == "§ 6-2. Forskrifter"
    assert first["body"] == "Kongen kan gi forskrifter."
    assert first["occurrence"] == 1
    assert second["heading"] == "§ 6-2. Endringer i andre lover"
    assert second["occurrence"] == 2


def test_get_section_rejects_an_out_of_range_occurrence(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="betalingssystemloven", title="Betalingssystemloven")},
        body_for={"betalingssystemloven": _DUPLICATE_ID_BODY},
    )
    reader = CorpusReader(tmp_path)
    with pytest.raises(CorpusNotFoundError) as excinfo:
        reader.get_section("betalingssystemloven", "6-2", occurrence=3)
    # The valid range is the whole point of the message — pin it.
    assert str(excinfo.value) == (
        "occurrence 3 of section '6-2' not found in 'betalingssystemloven'; it has 2 (valid: 1-2)"
    )


def test_get_section_unique_id_is_unaffected_by_the_occurrence_machinery(
    tmp_path: Path,
) -> None:
    """Regression: the 99.9% case must behave exactly as before — no occurrence
    argument needed, no error, and the response still reports occurrence 1."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="betalingssystemloven", title="Betalingssystemloven")},
        body_for={"betalingssystemloven": _DUPLICATE_ID_BODY},
    )
    section = CorpusReader(tmp_path).get_section("betalingssystemloven", "6-1")
    assert section["heading"] == "§ 6-1. Tilsyn"
    assert section["occurrence"] == 1


def test_diff_section_maps_diffs_each_occurrence_of_a_duplicate_id() -> None:
    """Keying the diff by section_id alone collapsed an act's two `§ 6-2` into
    one, so a change to the FIRST was invisible — diff_law_versions would report
    'no change' on a section that had in fact been rewritten."""
    before = [
        ParsedSection(
            section_id="6-2",
            occurrence=1,
            heading="§ 6-2. Forskrifter",
            parent_chapter="Kapittel 6.",
            body="Gammel forskriftshjemmel.",
        ),
        ParsedSection(
            section_id="6-2",
            occurrence=2,
            heading="§ 6-2. Endringer i andre lover",
            parent_chapter="Kapittel 6.",
            body="Uendret.",
        ),
    ]
    after = [
        {**before[0], "body": "Ny forskriftshjemmel."},
        before[1],
    ]
    result = _diff_section_maps(before, after)  # type: ignore[arg-type]

    assert result["summary"] == {
        "sections_added": 0,
        "sections_removed": 0,
        "sections_changed": 1,
    }
    [entry] = result["sections"]
    assert entry["section_id"] == "6-2"
    assert entry["occurrence"] == 1
    assert entry["heading"] == "§ 6-2. Forskrifter"
    assert "+Ny forskriftshjemmel." in entry["unified_diff"]


def test_diff_section_maps_reports_occurrence_of_the_changed_second_duplicate() -> None:
    """A change to the SECOND § 6-2 must report occurrence=2, not a constant 1.
    Pins the ``source is not None`` guard on the occurrence field: collapsing it
    makes every entry claim occurrence 1, silently mislabelling which duplicate
    of a repeated section-id was rewritten. Also pins the entry's key set."""
    before = [
        ParsedSection(
            section_id="6-2",
            occurrence=1,
            heading="§ 6-2. Forskrifter",
            parent_chapter="Kapittel 6.",
            body="Uendret.",
        ),
        ParsedSection(
            section_id="6-2",
            occurrence=2,
            heading="§ 6-2. Endringer i andre lover",
            parent_chapter="Kapittel 6.",
            body="Gammel tekst.",
        ),
    ]
    after = [before[0], {**before[1], "body": "Ny tekst."}]

    result = _diff_section_maps(before, after)  # type: ignore[arg-type]

    assert set(result) == {"summary", "sections"}
    [entry] = result["sections"]
    assert entry["change_type"] == "changed"
    assert entry["occurrence"] == 2
    assert set(entry) == {"section_id", "occurrence", "heading", "change_type", "unified_diff"}


def test_diff_section_maps_does_not_misclassify_the_survivor_when_a_duplicate_id_disappears() -> (
    None
):
    """From Codex review of PR #135.

    `occurrence` is a POSITION, not an identity. If an act had two `§ 6-2` and
    now has one, the survivor renumbers from 2 to 1 — and pairing on the number
    alone diffs it against the DELETED section's text, reporting a bogus
    changed+removed instead of a single removal.
    """
    before = [
        ParsedSection(
            section_id="6-2",
            occurrence=1,
            heading="§ 6-2. Forskrifter",
            parent_chapter="Kapittel 6.",
            body="Samme tekst.",
        ),
        ParsedSection(
            section_id="6-2",
            occurrence=2,
            heading="§ 6-2. Endringer i andre lover",
            parent_chapter="Kapittel 6.",
            body="Samme tekst.",
        ),
    ]
    after = [
        ParsedSection(
            section_id="6-2",
            occurrence=1,
            heading="§ 6-2. Endringer i andre lover",
            parent_chapter="Kapittel 6.",
            body="Samme tekst.",
        ),
    ]

    result = _diff_section_maps(before, after)

    assert result["summary"] == {
        "sections_added": 0,
        "sections_removed": 1,
        "sections_changed": 0,
    }
    assert [(e["section_id"], e["change_type"], e["heading"]) for e in result["sections"]] == [
        ("6-2", "removed", "§ 6-2. Forskrifter"),
    ]


def test_semantic_hit_on_an_ambiguous_id_withholds_the_heading_instead_of_guessing(
    tmp_path: Path,
) -> None:
    """From Codex review of PR #135: grounding a repeated-id hit to the first
    occurrence is a false answer path — the vector may have matched the second.

    Codex proposed grounding by row ordinal instead. That is unsafe: a long
    section is chunked into SEVERAL vectors under the same section_id
    (embeddings/model.py), so the ordinal cannot distinguish 'chunk 2 of § 5-12'
    from 'occurrence 2 of § 6-2'. The store simply does not know which § matched.

    So withhold what cannot be known. Report the score and the id, flag the
    ambiguity, and let the caller resolve it via get_section(occurrence=N).
    """
    slug = "betalingssystemloven"
    body = (
        "## Kapittel 6. Øvrige bestemmelser\n\n"
        "### § 6-2. Forskrifter\n\nFørste forekomst.\n\n"
        "### § 6-2. Endringer i andre lover\n\nAndre forekomst.\n"
    )
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug=slug, title="Betalingssystemloven")},
        body_for={slug: body},
    )
    _write_embedding_file(tmp_path, "lover", slug, [("6-2", [1, 0]), ("6-2", [0, 1])])

    reader = CorpusReader(tmp_path, embedder=_FakeEmbedder([0.0, 1.0]))
    [hit] = reader.semantic_search("beta", limit=1)["results"]

    assert hit["section_id"] == "6-2"
    assert hit["ambiguous_section"] is True
    assert hit["heading"] is None
    assert hit["snippet"] is None
    assert hit["occurrence"] is None
    assert hit["citation_hint"] == "§ 6-2 betalingssystemloven"


def test_semantic_hit_on_a_chunked_section_still_grounds_normally(tmp_path: Path) -> None:
    """The regression guarding the fix above: a long section embeds as several
    vectors under ONE section_id. That must NOT be mistaken for a repeated id —
    the section is unambiguous and its heading and snippet must still be served.
    """
    slug = "skatteloven"
    body = "## Kapittel 5. Inntekt\n\n### § 5-12. Boligsparing\n\nLang tekst om sparing.\n"
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug=slug, title="Skatteloven")},
        body_for={slug: body},
    )
    # Two chunk vectors, same section_id — one section, not two.
    _write_embedding_file(tmp_path, "lover", slug, [("5-12", [1, 0]), ("5-12", [0, 1])])

    reader = CorpusReader(tmp_path, embedder=_FakeEmbedder([0.0, 1.0]))
    [hit] = reader.semantic_search("sparing", limit=1)["results"]

    assert hit["ambiguous_section"] is False
    assert hit["heading"] == "§ 5-12. Boligsparing"
    assert hit["occurrence"] == 1
    assert "Lang tekst" in hit["snippet"]


def _dup(occurrence: int, title: str, body: str) -> ParsedSection:
    """One occurrence of the repeated id § 6-2."""
    return ParsedSection(
        section_id="6-2",
        occurrence=occurrence,
        heading=f"§ 6-2. {title}",
        parent_chapter="Kapittel 6.",
        body=body,
    )


def test_pair_occurrences_matches_identical_sections_before_matching_on_heading() -> None:
    """Two `§ 6-2` can share a heading and differ only in body — Lovdata reuses
    titles like 'Forskrifter'. If the FIRST is repealed, matching on heading
    alone pairs the survivor against the deleted section's body and reports a
    bogus change on top of the removal.

    Pairing exact (heading + body) matches FIRST is what prevents that.
    """
    before = [_dup(1, "Forskrifter", "Gammel hjemmel."), _dup(2, "Forskrifter", "Uendret.")]
    after = [_dup(1, "Forskrifter", "Uendret.")]

    result = _diff_section_maps(before, after)

    assert result["summary"] == {
        "sections_added": 0,
        "sections_removed": 1,
        "sections_changed": 0,
    }
    [entry] = result["sections"]
    assert entry["change_type"] == "removed"
    assert "-Gammel hjemmel." in entry["unified_diff"]


def test_pair_occurrences_matches_on_heading_before_falling_back_to_position() -> None:
    """When several occurrences of one id are reordered AND edited, position is a
    lie: the section that moved must still be diffed against ITS OWN earlier text,
    not against whatever now sits at its old index.

    Without the heading pass the leftovers are paired positionally, and each
    section's diff is computed against a different section's body — a confidently
    wrong account of what the law changed, with the right summary counts to hide it.
    """
    before = [
        _dup(1, "Alfa", "alfa-gammel"),
        _dup(2, "Beta", "beta-gammel"),
        _dup(3, "Gamma", "uendret"),
    ]
    after = [_dup(1, "Gamma", "uendret"), _dup(2, "Beta", "beta-ny"), _dup(3, "Alfa", "alfa-ny")]

    result = _diff_section_maps(before, after)

    assert result["summary"]["sections_changed"] == 2
    diffs = {e["heading"]: e["unified_diff"] for e in result["sections"]}
    # Each section is diffed against its own prior text, not its neighbour's.
    assert "-alfa-gammel" in diffs["§ 6-2. Alfa"]
    assert "+alfa-ny" in diffs["§ 6-2. Alfa"]
    assert "beta" not in diffs["§ 6-2. Alfa"]
    assert "-beta-gammel" in diffs["§ 6-2. Beta"]
    assert "+beta-ny" in diffs["§ 6-2. Beta"]
    assert "alfa" not in diffs["§ 6-2. Beta"]


def _authed_call(server: FastMCP, credential_id: str, name: str, args: dict[str, object]) -> object:
    """Invoke a registered tool as `credential_id` would, through the real
    contextvar AuthContextMiddleware sets on an authenticated request."""

    async def run() -> object:
        user = AuthenticatedUser(AccessToken(token="t", client_id=credential_id, scopes=[]))
        reset = auth_context_var.set(user)
        try:
            return await server._tool_manager.call_tool(
                name, args, context=None, convert_result=False
            )
        finally:
            auth_context_var.reset(reset)

    return asyncio.run(run())


def _quota_corpus(tmp_path: Path, limits: Limits) -> Path:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    creds = tmp_path / "credentials.json"
    write_credential_file(
        creds,
        [
            Credential(
                credential_id="beta-001",
                label="tester",
                token_sha256=hash_token("lsp_x"),
                limits=limits,
            )
        ],
    )
    return creds


def _sse_payload(response: Response) -> dict[str, object]:
    data = next(
        line.removeprefix("data: ")
        for line in response.text.splitlines()
        if line.startswith("data: ")
    )
    payload = json.loads(data)
    assert isinstance(payload, dict)
    return payload


def _initialize_mcp_session(
    client: TestClient,
    token: str,
) -> dict[str, str]:
    base_headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json, text/event-stream",
    }
    response = client.post(
        "/mcp",
        headers=base_headers,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "quota-test", "version": "1"},
            },
        },
    )
    assert response.status_code == 200
    session_headers = {
        **base_headers,
        "Mcp-Session-Id": response.headers["mcp-session-id"],
        "MCP-Protocol-Version": "2025-06-18",
    }
    initialized = client.post(
        "/mcp",
        headers=session_headers,
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
    )
    assert initialized.status_code == 202
    return session_headers


def _call_mcp_tool(
    client: TestClient,
    headers: dict[str, str],
    name: str,
    arguments: dict[str, object],
    *,
    request_id: int = 2,
) -> dict[str, object]:
    response = client.post(
        "/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
    )
    assert response.status_code == 200
    return _sse_payload(response)


def test_hosted_tools_are_metered_against_the_callers_credential(tmp_path: Path) -> None:
    creds = _quota_corpus(tmp_path, Limits(daily_quota=1, max_in_flight=9, rate_burst=9))
    server = build_server(tmp_path, http=HttpConfig(credentials_path=creds))

    _authed_call(server, "beta-001", "get_law", {"slug": "skatteloven"})

    with pytest.raises(ToolError, match="daily quota"):
        _authed_call(server, "beta-001", "get_law", {"slug": "skatteloven"})


def test_no_tool_is_marked_paid_at_admission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    creds = _quota_corpus(tmp_path, Limits())
    registrations: list[tuple[str, bool]] = []
    real_with_quota = mcp_module._with_quota

    def recording_with_quota(
        fn: Callable[..., object],
        enforcer: QuotaEnforcer,
        *,
        paid: bool = False,
    ) -> Callable[..., object]:
        registrations.append((fn.__name__, paid))
        return real_with_quota(fn, enforcer, paid=paid)

    monkeypatch.setattr(mcp_module, "_with_quota", recording_with_quota)
    build_server(tmp_path, http=HttpConfig(credentials_path=creds))

    # The paid counter is charged at the spend (the embedder's single-flight
    # leader), never at admission — a paid admission mark would re-open the
    # metering/execution race charge-at-spend closes.
    assert {name for name, paid in registrations if paid} == set()
    assert all(not paid for name, paid in registrations if name == "get_law")


def test_semantic_search_noop_does_not_consume_paid_quota(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The paid counter tracks provider spend, not calls that return before
    embedding. An empty query is explicitly a no-op and must not exhaust the
    caller's next real semantic search before any provider request is made."""
    creds = _quota_corpus(
        tmp_path,
        Limits(daily_quota=10, paid_daily_quota=1, max_in_flight=9, rate_burst=9),
    )
    embedder = _FakeEmbedder([1.0, 0.0])
    monkeypatch.setattr(mcp_module, "_build_embedder", lambda: embedder)
    server = build_server(tmp_path, http=HttpConfig(credentials_path=creds))

    first = _authed_call(server, "beta-001", "semantic_search", {"query": ""})
    second = _authed_call(server, "beta-001", "semantic_search", {"query": ""})

    assert (
        first
        == second
        == {
            "results": [],
            "notice": "query is empty; nothing was searched.",
        }
    )
    assert embedder.queries == []


def test_semantic_search_zero_limit_noop_does_not_consume_paid_quota(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The zero-limit no-op is the empty-query rule's twin: both return
    before any provider request, so neither may spend the paid counter."""
    creds = _quota_corpus(
        tmp_path,
        Limits(daily_quota=10, paid_daily_quota=1, max_in_flight=9, rate_burst=9),
    )
    embedder = _FakeEmbedder([1.0, 0.0])
    monkeypatch.setattr(mcp_module, "_build_embedder", lambda: embedder)
    server = build_server(tmp_path, http=HttpConfig(credentials_path=creds))

    first = _authed_call(server, "beta-001", "semantic_search", {"query": "husleie", "limit": 0})
    second = _authed_call(server, "beta-001", "semantic_search", {"query": "husleie", "limit": 0})

    assert (
        first
        == second
        == {
            "results": [],
            "notice": "limit is 0; nothing was searched.",
        }
    )
    assert embedder.queries == []


def test_cached_semantic_search_does_not_consume_paid_quota_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The query cache is a spend control: once a query vector is cached, an
    identical search does not reach the paid provider and must not consume
    the caller's final paid allowance a second time: the spend-side charge
    only fires when the single-flight leader actually places a provider
    call, and a cache hit never elects a leader."""
    creds = _quota_corpus(
        tmp_path,
        Limits(daily_quota=10, paid_daily_quota=1, max_in_flight=9, rate_burst=9),
    )
    _write_embedding_file(tmp_path, "lover", "skatteloven", [("1", [10, 0])])
    embedder = _FakeEmbedder([1.0, 0.0])
    monkeypatch.setattr(mcp_module, "_build_embedder", lambda: embedder)
    server = build_server(tmp_path, http=HttpConfig(credentials_path=creds))

    first = _authed_call(server, "beta-001", "semantic_search", {"query": "skatt"})
    second = _authed_call(server, "beta-001", "semantic_search", {"query": "skatt"})

    assert embedder.queries == ["skatt"]
    assert first == second
    assert first["results"]


def test_metering_is_per_credential_not_global(tmp_path: Path) -> None:
    """One tester burning their quota must not brake everyone else."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    creds = tmp_path / "credentials.json"
    write_credential_file(
        creds,
        [
            Credential(
                credential_id=cid,
                label=cid,
                token_sha256=hash_token(f"lsp_{cid}"),
                limits=Limits(daily_quota=1, max_in_flight=9, rate_burst=9),
            )
            for cid in ("beta-001", "beta-002")
        ],
    )
    server = build_server(tmp_path, http=HttpConfig(credentials_path=creds))

    _authed_call(server, "beta-001", "get_law", {"slug": "skatteloven"})
    with pytest.raises(ToolError, match="daily quota"):
        _authed_call(server, "beta-001", "get_law", {"slug": "skatteloven"})

    _authed_call(server, "beta-002", "get_law", {"slug": "skatteloven"})  # unaffected


def test_streamable_http_tool_body_keeps_session_identity_through_thread_hop(
    tmp_path: Path,
) -> None:
    """Re-derive the mcp 1.28.1 premise at the real transport boundary.

    The session task inherits the token from initialize. A later request
    authenticates again, but its refreshed token does not replace the context
    visible to the session task or the asyncio.to_thread worker.
    """
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    credentials_path = tmp_path / "credentials.json"
    token = "lsp_session_identity"

    def write(scopes: list[str]) -> None:
        write_credential_file(
            credentials_path,
            [
                Credential(
                    credential_id="beta-001",
                    label="tester",
                    token_sha256=hash_token(token),
                    scopes=scopes,
                    limits=Limits(),
                )
            ],
        )

    write(["session-creating-scope"])
    server = build_server(tmp_path, http=HttpConfig(credentials_path=credentials_path))

    def session_identity() -> str:
        access = get_access_token()
        assert access is not None
        return f"{access.client_id}|{','.join(access.scopes)}"

    server.add_tool(_offload_to_thread(session_identity))

    with TestClient(
        server.streamable_http_app(),
        base_url="http://127.0.0.1:8000",
    ) as client:
        headers = _initialize_mcp_session(client, token)
        write(["later-request-scope"])
        _bump_mtime(credentials_path)

        payload = _call_mcp_tool(client, headers, "session_identity", {})

    result = payload["result"]
    assert isinstance(result, dict)
    assert result["isError"] is False
    assert "beta-001|session-creating-scope" in str(result["content"])
    assert "later-request-scope" not in str(result["content"])


def test_streamable_http_quota_reads_tightened_limits_from_store(
    tmp_path: Path,
) -> None:
    """The token identity stays pinned, but mutable limits must not."""
    credentials_path = _quota_corpus(
        tmp_path,
        Limits(daily_quota=2, max_in_flight=10, rate_burst=10),
    )
    server = build_server(tmp_path, http=HttpConfig(credentials_path=credentials_path))
    token = "lsp_x"

    with TestClient(
        server.streamable_http_app(),
        base_url="http://127.0.0.1:8000",
    ) as client:
        headers = _initialize_mcp_session(client, token)
        first = _call_mcp_tool(
            client,
            headers,
            "get_law",
            {"slug": "skatteloven"},
        )
        write_credential_file(
            credentials_path,
            [
                Credential(
                    credential_id="beta-001",
                    label="tester",
                    token_sha256=hash_token(token),
                    limits=Limits(daily_quota=1, max_in_flight=10, rate_burst=10),
                )
            ],
        )
        _bump_mtime(credentials_path)

        second = _call_mcp_tool(
            client,
            headers,
            "get_law",
            {"slug": "skatteloven"},
            request_id=3,
        )

    first_result = first["result"]
    second_result = second["result"]
    assert isinstance(first_result, dict)
    assert isinstance(second_result, dict)
    assert first_result["isError"] is False
    assert second_result["isError"] is True
    assert "daily quota of 1 calls is exhausted" in str(second_result["content"])


def test_quota_guard_holds_slot_before_thread_hop_under_concurrency(
    tmp_path: Path,
) -> None:
    credentials_path = _quota_corpus(
        tmp_path,
        Limits(daily_quota=10, max_in_flight=1, rate_burst=10),
    )
    enforcer = QuotaEnforcer(CredentialStore(credentials_path))
    entered = threading.Event()
    release = threading.Event()
    calls: list[tuple[str, str]] = []

    def blocking_tool(value: str) -> str:
        calls.append((value, threading.current_thread().name))
        entered.set()
        assert release.wait(timeout=5)
        return value

    wrapped = _with_quota(_offload_to_thread(blocking_tool), enforcer, paid=False)

    async def run() -> str:
        user = AuthenticatedUser(
            AccessToken(token="t", client_id="beta-001", scopes=[]),
        )
        reset = auth_context_var.set(user)
        first = asyncio.create_task(wrapped(value="accepted"))
        try:
            assert await asyncio.to_thread(entered.wait, 2)
            with pytest.raises(QuotaExceededError, match="in flight"):
                await wrapped(value="refused")
        finally:
            release.set()
            auth_context_var.reset(reset)
        return await first

    assert asyncio.run(run()) == "accepted"
    assert [value for value, _thread_name in calls] == ["accepted"]
    assert calls[0][1] != threading.current_thread().name
    assert enforcer.daily_used("beta-001") == 1


def test_hosted_tools_refuse_a_call_that_carries_no_credential(tmp_path: Path) -> None:
    """RequireAuthMiddleware should make this unreachable. If it ever is
    reachable, an unidentifiable caller must not be served unmetered."""
    creds = _quota_corpus(tmp_path, Limits())
    server = build_server(tmp_path, http=HttpConfig(credentials_path=creds))

    async def run() -> object:
        return await server._tool_manager.call_tool(
            "get_law", {"slug": "skatteloven"}, context=None, convert_result=False
        )

    with pytest.raises(ToolError, match="no identified credential"):
        asyncio.run(run())


def test_insecure_hosted_mode_meters_nothing(tmp_path: Path) -> None:
    """--allow-insecure has no credential to meter; the brakes must not fire
    on an anonymous caller and lock the server out of its own tools."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    server = build_server(tmp_path, http=HttpConfig(allow_insecure=True))

    async def run() -> object:
        return await server._tool_manager.call_tool(
            "get_law", {"slug": "skatteloven"}, context=None, convert_result=False
        )

    for _ in range(3):
        asyncio.run(run())  # no raise


def test_quota_wrapper_preserves_the_tool_argument_schema(tmp_path: Path) -> None:
    """The wrapper stack has to keep __wrapped__ intact or FastMCP derives every
    tool's schema from (**kwargs) and the whole surface breaks silently."""
    creds = _quota_corpus(tmp_path, Limits())
    metered = build_server(tmp_path, http=HttpConfig(credentials_path=creds))
    plain = build_server(tmp_path)

    metered_tools = metered._tool_manager._tools
    plain_tools = plain._tool_manager._tools
    assert set(metered_tools) == set(plain_tools)
    for name in plain_tools:
        assert (
            metered._tool_manager.get_tool(name).parameters
            == plain._tool_manager.get_tool(name).parameters
        )


def test_cross_reference_is_unverifiable_when_the_target_index_is_incomplete() -> None:
    """`valid: false` from a lossy index is the worst output this server can
    produce. Missing data is visible to whoever reads it; a wrong denial reads
    as verified and gets acted on. 1 585 same-act references were reported
    invalid that way, against sections present in the file being read."""
    record = _record(slug="folketrygdloven", title="Folketrygdloven")
    refs = _extract_cross_references(
        "Se § 8-9.",
        "folketrygdloven",
        KnownActs({"folketrygdloven": ("nl-19970228-019", record)}),
        lambda _slug: SectionIndex(ids={"8-7"}, complete=False),
    )

    assert refs[0]["valid"] is None
    # Asserted whole, not by substring. A loose `in` check let mutants 1005/1007
    # survive: wrapping the message in marker text leaves the searched fragment
    # intact, so the assertion passed against a corrupted reason.
    assert refs[0]["reason"] == (
        "§ 8-9 is not in the parsed section index of 'folketrygdloven', "
        "and that index is incomplete — the act contains at least one heading "
        "this parser cannot read, so absence here is not evidence of absence"
    )


def test_cross_reference_is_invalid_when_the_target_index_is_complete() -> None:
    """The degradation is narrow on purpose: a complete index still yields a
    firm `false`, or the field would stop carrying information. It takes a
    link: only that says for certain which act is meant."""
    record = _record(slug="folketrygdloven", title="Folketrygdloven")
    refs = _extract_cross_references(
        "Se [§ 9-99](lov/1997-02-28-19/§9-99).",
        "folketrygdloven",
        KnownActs({"folketrygdloven": ("nl-19970228-019", record)}),
        lambda _slug: SectionIndex(ids={"8-7"}, complete=True),
    )

    assert refs[0]["valid"] is False
    assert refs[0]["reason"] == "§ 9-99 not found in 'folketrygdloven'"


def test_get_section_marks_a_reference_unverifiable_on_an_unparsable_heading(
    tmp_path: Path,
) -> None:
    # § y-z: looks like a section heading (## § prefix) but the grammar
    # rejects letter-dash-letter. § x-1 no longer works as the example here —
    # it parses since the class B repair of 2026-08-02.
    body = (
        "## Kapittel 1.\n\n"
        "### § 1-1. Main\n\n"
        "Se § 1-2 for definisjonen.\n\n"
        "### § y-z. Uleselig overskrift\n\n"
        "Target body.\n"
    )
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="egen-lov", title="Egen lov")},
        body_for={"egen-lov": body},
    )

    section = CorpusReader(tmp_path).get_section("egen-lov", "1-1")

    assert section["cross_references"][0]["valid"] is None


def test_snippet_returns_the_whole_row_when_the_match_is_inside_a_table() -> None:
    """The takstforskriften failure: `jobbmestring` matched the description
    column of the 2j row and the 50-char window stopped 550 characters before
    the fee. A hit that carries none of the payload reads as coverage and
    prompts no follow-up call."""
    body = (
        "# Forskrift\n\n"
        "| 2j | Helserelatert samtale om arbeid og jobbmestring for pasient "
        "som ikke blir sykmeldt. Ugyldig takstkombinasjon, 1, 2ak, 2ck, 2e | 50,- | 50,- |\n"
    )
    snippet = _snippet(body, body.index("jobbmestring"), len("jobbmestring"))

    assert snippet.startswith("| 2j |")
    assert "50,-" in snippet


def test_snippet_keeps_the_windowed_form_outside_tables() -> None:
    body = "x" * 200 + "NEEDLE" + "y" * 200
    snippet = _snippet(body, 200, len("NEEDLE"))

    assert snippet.startswith("...")
    assert snippet.endswith("...")
    assert len(snippet) < 120


def test_snippet_caps_a_pathologically_long_table_row() -> None:
    body = "| kode | " + "z" * 5000 + " NEEDLE |\n"
    snippet = _snippet(body, body.index("NEEDLE"), len("NEEDLE"))

    assert len(snippet) == _TABLE_ROW_SNIPPET_CHARS


def test_no_strong_match_notice_states_what_the_corpus_does_not_cover() -> None:
    """An empty result invites "there is no such rule". The corpus cannot
    support that claim: the fees a GP is paid for a sykmelding are set by
    L-takster in a NAV rundskriv under folketrygdloven § 21-4 — binding, in
    force, and in no dataset this server ingests.

    Pinned whole, not by substring: the wording is a safety instruction, and a
    substring check stays green against a message mutated around the fragment
    (mutants 7 in this function). The scope-note tail is asserted here via the
    constant and pinned to a literal in
    ``test_corpus_scope_note_is_pinned_verbatim``.
    """
    assert _no_strong_match_notice(0.25, 0.11) == (
        "no sections scored >= 0.25 for this query (best candidate scored 0.11). "
        "The corpus has no strong match — do NOT cite a law from memory. "
        "Tell the user no strong match was found, or retry with different "
        "wording, use search_body for exact keywords, or lower min_score. " + CORPUS_SCOPE_NOTE
    )
    # The best-is-None branch has its own phrasing that must stay pinned too.
    assert _no_strong_match_notice(0.30, None) == (
        "no sections scored >= 0.30 for this query (no candidates were scored). "
        "The corpus has no strong match — do NOT cite a law from memory. "
        "Tell the user no strong match was found, or retry with different "
        "wording, use search_body for exact keywords, or lower min_score. " + CORPUS_SCOPE_NOTE
    )


def test_corpus_status_reports_scope_alongside_freshness(tmp_path: Path) -> None:
    """Freshness and coverage are different questions, and confirming the first
    reads as confirming the second."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})

    status = CorpusReader(tmp_path).corpus_status()

    assert status["scope"] == CORPUS_SCOPE_NOTE
    assert status["notice"] != status["scope"]


def test_corpus_scope_note_is_pinned_verbatim() -> None:
    # The scope note is the anti-hallucination disclaimer on every empty
    # result. Asserting a runtime value == CORPUS_SCOPE_NOTE cannot catch a
    # mutation of the constant (both sides move together, so mutants 14-18
    # survive); pin it against an independent literal.
    assert CORPUS_SCOPE_NOTE == (
        "Corpus scope: by default, acts (lover) and central regulations "
        "(forskrifter) from Lovdata's public data. Municipal and county "
        "regulations are not in the default scope: an incomplete set of local "
        "regulations, observed on the authorities' websites and not asserted to "
        'be in force (asserted: false), is only in the opt-in dataset "lokale-forskrifter", '
        "which search_body and semantic_search do not cover. Neither contains agency "
        "circulars (NAV/Helsedirektoratet rundskriv), Trygderetten or court decisions, or "
        "forarbeider: published forarbeider (preparatory works, not enacted law) are served "
        "only by list_forarbeider, get_forarbeider and search_forarbeider, and cover only what "
        "has been published. A rule can be binding and absent here — an empty result is not "
        "evidence that no such rule exists."
    )


def test_prose_heading_becomes_a_block_not_a_fabricated_section() -> None:
    """Codex review of PR #144. The false positive had two victims: it invented a
    § 5 that no act contains, and it swallowed the content block that heading
    actually names. Both halves are asserted here."""
    body = "### § 5 og andre bestemmelser\n\nInnhold under overskriften.\n"

    sections = _parse_sections(body)

    assert [s["section_id"] for s in sections] == ["#5-og-andre-bestemmelser"]
    assert sections[0]["heading"] == "§ 5 og andre bestemmelser"
    assert "Innhold under overskriften." in sections[0]["body"]


def test_prose_heading_does_not_validate_a_citation_to_a_nonexistent_section(
    tmp_path: Path,
) -> None:
    """The consequence that matters: before the fix, the fabricated § 5 made a
    reference to a paragraph nobody wrote come back `valid: True`.

    It now comes back `None`, not `False`, and that is the two guards composing
    correctly rather than a weaker result. `### § 5 og andre bestemmelser` still
    LOOKS like a section heading to the completeness check, so this act's index
    is flagged incomplete and the validator refuses to assert absence either
    way. Declining to answer is the honest verdict when a §-shaped line in the
    act cannot be read; only the false claim was ever the bug."""
    body = (
        "## Kapittel 1.\n\n### § 1-1. Ekte\n\nSe § 5 for mer.\n\n"
        "### § 5 og andre bestemmelser\n\nTekst.\n"
    )
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="egen-lov", title="Egen lov")},
        body_for={"egen-lov": body},
    )

    section = CorpusReader(tmp_path).get_section("egen-lov", "1-1")

    assert section["cross_references"][0]["target_section_id"] == "5"
    assert section["cross_references"][0]["valid"] is None


def test_snippet_treats_a_pipe_line_inside_a_fence_as_a_table_row() -> None:
    """Codex flagged this edge case. Pinned rather than handled, with the reason:
    the corpus contains zero fenced code blocks and the renderer emits none — a
    line starting with `|` is a table row by construction. Returning the whole
    line would be a reasonable snippet either way; this test exists so the
    assumption fails loudly if the renderer ever learns to emit fences."""
    body = "```\n| not really a table NEEDLE |\n```\n"

    snippet = _snippet(body, body.index("NEEDLE"), len("NEEDLE"))

    assert snippet == "| not really a table NEEDLE |"


def test_semantic_search_hit_on_a_block_is_not_offered_as_a_paragraph_citation(
    tmp_path: Path,
) -> None:
    """Mutation survivor 480: nothing pinned the citation_hint for a content
    block, which is the one field standing between a caller and citing a takst
    table as a paragraph of law. `§ #takster-fra-1-juli-2026 <slug>` would be a
    paste-ready citation to a § that does not exist."""
    body = "## Kapittel II. Takster\n\n### Takster fra 1. juli 2026\n\n| 2j | Samtale | 50 |\n"
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="takstforskriften", title="Takstforskriften")},
        body_for={"takstforskriften": body},
    )
    _write_embedding_file(
        tmp_path,
        "lover",
        "takstforskriften",
        [("#takster-fra-1-juli-2026", [10, 0, 0])],
    )

    out = CorpusReader(tmp_path, embedder=_FakeEmbedder([1.0, 0.0, 0.0])).semantic_search("takst")

    hit = out["results"][0]
    assert hit["citation_hint"] == "takstforskriften > takster-fra-1-juli-2026"
    assert "§" not in hit["citation_hint"]
    assert hit["heading"] == "Takster fra 1. juli 2026"


def test_grounded_hit_on_an_act_that_left_the_manifest_degrades_to_bare_fields(
    tmp_path: Path,
) -> None:
    """Mutation survivors 449-454: the fallbacks in _grounded_hit for a hit whose
    slug no longer resolves — a stale embedding index pointing at an act that has
    since been repealed and dropped from the manifest.

    Driven directly rather than through semantic_search, because the index only
    loads .bin files for slugs the manifest still lists: the mismatch is a race
    between an index load and a corpus refresh, not a state semantic_search can
    be walked into. The fallbacks exist for that race, and until now nothing
    pinned what they fall back TO."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="levende-lov", title="Levende lov")})
    reader = CorpusReader(tmp_path)

    hit = reader._grounded_hit(SearchHit(slug="opphevet-lov", section_id="1-1", score=0.9), {})

    assert hit["slug"] == "opphevet-lov"
    assert hit["score"] == 0.9
    assert hit["citation_hint"] == "§ 1-1 opphevet-lov"
    assert hit["dataset"] == ""
    assert hit["title"] is None
    assert hit["heading"] is None
    assert hit["snippet"] is None
    assert hit["occurrence"] is None
    assert hit["ambiguous_section"] is False
    assert hit["last_changed"] is None


def test_snippet_returns_the_row_when_a_table_starts_the_document() -> None:
    """Mutation survivor 947: the row-start scan bounded rfind at index 0. Move
    that bound and a table opening the body is no longer recognised as a row —
    the caller silently gets a truncated window instead."""
    row = "| 2j | " + "x" * 300 + " NEEDLE | 50,- |"
    body = "\n" + row + "\n"

    snippet = _snippet(body, body.index("NEEDLE"), len("NEEDLE"))

    # The row must come back whole. A window would stop ~50 chars either side and
    # lose the fee — the exact failure the table branch exists to prevent.
    assert snippet == row
    assert not snippet.startswith("...")


def test_snippet_omits_the_ellipsis_when_the_window_covers_the_whole_body() -> None:
    """Mutants 961, 970, 972, 975, 976: the `...` markers tell the caller the
    snippet is a fragment. Nothing pinned the case where it is not one, so the
    boundary conditions and both else-branches were free to change."""
    body = "kort tekst NEEDLE her"

    snippet = _snippet(body, body.index("NEEDLE"), len("NEEDLE"))

    assert snippet == "kort tekst NEEDLE her"
    assert not snippet.startswith("...")
    assert not snippet.endswith("...")


def test_snippet_marks_a_fragment_that_starts_one_character_in() -> None:
    """Mutant 971: `start > 0` and `start > 1` differ only at start == 1."""
    body = "a" + "b" * _SNIPPET_CONTEXT_CHARS + "NEEDLE" + "c" * 200

    snippet = _snippet(body, body.index("NEEDLE"), len("NEEDLE"))

    assert snippet.startswith("...")


def test_snippet_collapses_whitespace_with_single_spaces() -> None:
    """Mutant 967: the join separator was unpinned because the existing window
    test had no whitespace in it to join."""
    body = "x" * 200 + "  to   ord NEEDLE fire\nord  " + "y" * 200

    snippet = _snippet(body, body.index("NEEDLE"), len("NEEDLE"))

    assert "  " not in snippet.strip(".")
    assert "to ord NEEDLE fire ord" in snippet


def test_grounded_hit_leaves_dataset_blank_when_the_manifest_key_is_unknown(
    tmp_path: Path,
) -> None:
    """Mutants 457/458: the fallback for a manifest record carrying a
    source_dataset this build does not know — a corpus written by a newer engine.
    The hit must still ground, with the dataset field empty rather than guessed."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="rar-lov", title="Rar lov", source_dataset="fremtidig-datasett")},
        body_for={"rar-lov": "### § 1-1. Tittel\n\nTekst.\n"},
    )
    reader = CorpusReader(tmp_path)

    hit = reader._grounded_hit(SearchHit(slug="rar-lov", section_id="1-1", score=0.8), {})

    assert hit["dataset"] == ""
    assert hit["title"] == "Rar lov"
    assert hit["heading"] == "§ 1-1. Tittel"


def test_list_sections_seeds_the_cross_reference_cache_under_the_act_slug(
    tmp_path: Path,
) -> None:
    """Mutants 142/143: list_sections documents the section-id set as "seeded
    into the cross-reference cache as a free by-product", but nothing checked
    the key it lands under. Seeded under the wrong key the cache silently never
    hits — same answers, every act re-parsed, and no test would notice."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven", title="Skatteloven")},
        body_for={"skatteloven": _SAMPLE_BODY_WITH_SECTIONS},
    )
    reader = CorpusReader(tmp_path)

    reader.list_sections("skatteloven")

    assert set(reader._section_ids_cache) == {"skatteloven"}
    assert "1-1" in reader._section_ids_cache["skatteloven"]


def test_verify_quote_accepts_a_quote_the_footnote_marker_interrupts(
    tmp_path: Path,
) -> None:
    """The failure this guard must never have: rejecting real statutory text.

    Renderer 5 emits a footnote marker as "[^1]" so it stops fusing into the
    word it annotates. That fixes the word but plants the marker mid-sentence,
    and nobody quoting the law reproduces it. Measured on the live corpus
    before this change, with the marker still fused: verify_quote answered
    `verified: false` for the faithful quote of § 8 of the 1894 Embedsværk act
    and `true` only for "Amtskasserere1 og Politimestre" — telling the AI that
    the statute's own words were a hallucination and that the mangled form was
    the real one.
    """
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="embedsverk", title="Embedsværk")},
        body_for={
            "embedsverk": (
                "## Kapittel 1.\n\n### § 8. Oppebørsel\n\n"
                "Amtskasserere[^1] og Politimestre samt Amtskassereres Betjente.\n"
            ),
        },
    )

    result = CorpusReader(tmp_path).verify_quote(
        "embedsverk",
        "8",
        "Amtskasserere og Politimestre samt Amtskassereres Betjente.",
    )

    assert result["verified"] is True
    assert result["reason"] is None


def test_verify_quote_still_accepts_a_quote_that_carries_the_marker(
    tmp_path: Path,
) -> None:
    """An AI that copied the rendered text verbatim, marker and all, is not
    hallucinating either."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="embedsverk", title="Embedsværk")},
        body_for={
            "embedsverk": (
                "## Kapittel 1.\n\n### § 8. Oppebørsel\n\nAmtskasserere[^1] og Politimestre.\n"
            ),
        },
    )

    result = CorpusReader(tmp_path).verify_quote(
        "embedsverk",
        "8",
        "Amtskasserere[^1] og Politimestre.",
    )

    assert result["verified"] is True


def test_verify_quote_still_rejects_invented_text_around_a_marker(
    tmp_path: Path,
) -> None:
    """Dropping the marker must not widen what counts as verified."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="embedsverk", title="Embedsværk")},
        body_for={
            "embedsverk": (
                "## Kapittel 1.\n\n### § 8. Oppebørsel\n\nAmtskasserere[^1] og Politimestre.\n"
            ),
        },
    )
    reader = CorpusReader(tmp_path)

    assert (
        reader.verify_quote("embedsverk", "8", "Sorenskrivere og Politimestre.")["verified"]
        is False
    )
    assert reader.verify_quote("embedsverk", "8", "Amtskasserere og Lensmenn.")["verified"] is False


def test_normalize_for_quote_match_does_not_eat_real_bracketed_text() -> None:
    """The pattern is bounded and whitespace-free so it cannot swallow a span
    of statute between two unrelated brackets — the corpus renders elided text
    as "[...]" and repealed wording in square brackets."""
    assert (
        _normalize_for_quote_match("[under samme Straf] skal det") == "[under samme straf] skal det"
    )
    assert _normalize_for_quote_match("tekst [...] mer") == "tekst [...] mer"
    # A marker-shaped run of text that is genuinely long is left alone.
    assert _normalize_for_quote_match("[^" + "x" * 40 + "]") == "[^" + "x" * 40 + "]"


# ---------- no record-skipping loop may truncate the corpus ----------
#
# The defect class #155/#156 closed in _load_embedding_index and #164 closed in
# _load_body_index and search_body runs through this whole module: every loop
# that walks the manifest skips records with `continue`, and every one of those
# is a keystroke from `break`. A `break` drops every LATER document while the
# suite stays green — on a corpus of ~5,900 acts that is most of the answer.
#
# The mutation run over mcp.py on 2026-07-28 (1187 mutants, every survivor
# re-checked against the full unit suite) left ten such mutants alive. Five are
# closed on the search_body branch; these are the other five, in the four loops
# nothing had pinned. Each test puts the record that must be skipped BEFORE the
# one that must still be found — the only arrangement a `break` can fail.


def test_list_recent_changes_skips_a_tombstone_and_keeps_later_records(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(
                slug="gone",
                title="Gone",
                status="removed",
                last_changed="2026-04-27",
            ),
            "nl-2": _record(slug="alive", title="Alive", last_changed="2026-04-26"),
        },
    )
    rows = CorpusReader(tmp_path).list_recent_changes()

    assert [row["slug"] for row in rows] == ["alive"]


def test_search_laws_skips_a_tombstone_and_keeps_later_records(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="skatteloven-gammel", title="Skatteloven", status="removed"),
            "nl-2": _record(slug="skatteloven-sktl", title="Skatteloven"),
        },
    )
    rows = CorpusReader(tmp_path).search_laws("skatteloven")

    assert [row["slug"] for row in rows] == ["skatteloven-sktl"]


def test_search_eu_implementations_skips_a_tombstone_and_keeps_later_records(
    tmp_path: Path,
) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(
                slug="opphevet",
                title="Opphevet",
                status="removed",
                eu_basis=["32016R0679"],
            ),
            "nl-2": _record(
                slug="personopplysningsloven",
                title="Personopplysningsloven",
                eu_basis=["32016R0679"],
            ),
        },
    )
    rows = CorpusReader(tmp_path).search_eu_implementations("32016R0679")

    assert [row["slug"] for row in rows] == ["personopplysningsloven"]


def test_search_eu_implementations_skips_an_unbackfilled_record_and_keeps_later_ones(
    tmp_path: Path,
) -> None:
    """``eu_basis is None`` marks a record the Sprint 8 backfill has not
    reached. That is the ordinary state of a stale corpus, not an error, and it
    must not end the walk — the acts after it still implement the directive."""
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="ikke-backfilt", title="Ikke backfilt", eu_basis=None),
            "nl-2": _record(
                slug="personopplysningsloven",
                title="Personopplysningsloven",
                eu_basis=["32016R0679"],
            ),
        },
    )
    rows = CorpusReader(tmp_path).search_eu_implementations("32016R0679")

    assert [row["slug"] for row in rows] == ["personopplysningsloven"]


def test_citation_suggestion_hint_skips_a_short_token_and_keeps_looking(
    tmp_path: Path,
) -> None:
    """Tokens under _MIN_SUGGESTION_TOKEN_CHARS are filler ('jf', 'i') and are
    skipped so they never query. A citation opens with that filler far more
    often than not, so ending the walk there would silence the suggestion for
    the act name that follows it."""
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug="skatteloven-sktl", title="Skatteloven")},
    )
    hint = CorpusReader(tmp_path)._citation_suggestion_hint("jf skatteloven")

    assert hint == "; did you mean skatteloven-sktl? Use search_laws for canonical slugs"


# ---------- ADR-0005 Stage 2: sidecar-carried identity ----------


def test_semantic_search_accepts_a_v2_sidecar_matching_the_manifest(tmp_path: Path) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    _write_embedding_file(
        tmp_path, "lover", "skatteloven", [("1", [10, 0, 0])], esi=LEGACY_SPACE_ID
    )

    rows = CorpusReader(
        tmp_path,
        embedder=_FakeEmbedder([1.0, 0.0, 0.0]),
    ).semantic_search("query")["results"]

    assert [r["slug"] for r in rows] == ["skatteloven"]


def test_semantic_search_refuses_a_v2_sidecar_disagreeing_with_the_manifest(
    tmp_path: Path,
) -> None:
    """The substituted-file hole Stage 2 closes: a v2 sidecar whose header
    identity contradicts the manifest is tamper evidence, and the whole call
    refuses rather than silently shrinking the searched corpus."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    _write_embedding_file(tmp_path, "lover", "skatteloven", [("1", [10, 0, 0])], esi="0" * 32)

    with pytest.raises(CorpusStateError, match="does not match the manifest"):
        CorpusReader(tmp_path, embedder=_FakeEmbedder([1.0, 0.0, 0.0])).semantic_search("query")


def test_semantic_search_fails_loudly_on_an_unsupported_future_version(
    tmp_path: Path,
) -> None:
    """ADR-0005 §3: an unsupported format version means the READER is behind
    the corpus. Folding it into the per-file corrupt skip would silently
    shrink recall — it must propagate instead."""
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    _write_embedding_file(tmp_path, "lover", "skatteloven", [("1", [10, 0, 0])])
    bin_path = tmp_path / "lover" / "embeddings" / "skatteloven.bin"
    raw = bytearray(bin_path.read_bytes())
    raw[4] = 3
    bin_path.write_bytes(bytes(raw))

    with pytest.raises(UnsupportedSidecarVersionError, match="version 3"):
        CorpusReader(tmp_path, embedder=_FakeEmbedder([1.0, 0.0, 0.0])).semantic_search("query")


def test_cache_eviction_between_calls_still_charges_at_the_spend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cache hit is free only while its vector remains cached. With a
    one-entry cache the second query evicts the first, so asking the first
    again reaches for the provider — and the spend-side charge refuses it
    once the paid ceiling is spent, with the provider never called for the
    refused attempt. The bill is written where the money would leave."""
    creds = _quota_corpus(
        tmp_path,
        Limits(daily_quota=10, paid_daily_quota=2, max_in_flight=9, rate_burst=9),
    )
    _write_embedding_file(tmp_path, "lover", "skatteloven", [("1", [10, 0])])
    embedder = _FakeEmbedder([1.0, 0.0])
    monkeypatch.setenv("LOVSPOR_SEMANTIC_QUERY_CACHE_ENTRIES", "1")
    monkeypatch.setattr(mcp_module, "_build_embedder", lambda: embedder)
    server = build_server(tmp_path, http=HttpConfig(credentials_path=creds))

    _authed_call(server, "beta-001", "semantic_search", {"query": "skatt"})
    _authed_call(server, "beta-001", "semantic_search", {"query": "annet"})
    with pytest.raises(ToolError, match="daily limit of 2 semantic searches"):
        _authed_call(server, "beta-001", "semantic_search", {"query": "skatt"})
    assert embedder.queries == ["skatt", "annet"]


def test_the_spend_charger_bills_the_caller_and_refuses_an_unidentified_one(
    tmp_path: Path,
) -> None:
    """The wired before_spend resolves the caller at the spend itself: an
    authenticated request is billed to its own credential, and with no
    request context there is nobody to bill — an unbillable spend is
    refused with the exact message and immediate-retry hint."""
    creds = _quota_corpus(tmp_path, Limits())
    reader = CorpusReader(tmp_path, embedder=_FakeEmbedder([1.0, 0.0]))
    enforcer = mcp_module._enforcer_with_spend_charger(
        HttpConfig(credentials_path=creds), CredentialStore(creds), reader
    )
    assert enforcer is not None
    assert reader._query_embedder is not None
    charge = reader._query_embedder.before_spend
    assert charge is not None

    with pytest.raises(QuotaExceededError) as excinfo:
        charge()
    assert str(excinfo.value) == "request carries no identified credential"
    assert excinfo.value.retry_after_seconds == 1

    user = AuthenticatedUser(AccessToken(token="t", client_id="beta-001", scopes=[]))
    reset = auth_context_var.set(user)
    try:
        charge()
    finally:
        auth_context_var.reset(reset)
    assert enforcer.paid_daily_used("beta-001") == 1


def _pin_zone_off_utc() -> None:
    """Point TZ at a zone whose calendar date differs from UTC's right now.

    UTC+14 and UTC-12 are 26 hours apart, so at every instant at least one
    of them is on a different calendar day from UTC."""
    for zone in ("Etc/GMT-14", "Etc/GMT+12"):
        os.environ["TZ"] = zone
        time.tzset()
        if datetime.now().date() != datetime.now(UTC).date():
            return
    pytest.fail("no zone whose local date differs from UTC")


@pytest.fixture
def local_date_off_utc() -> Iterator[date]:
    saved = os.environ.get("TZ")
    _pin_zone_off_utc()
    yield datetime.now().date()
    if saved is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = saved
    time.tzset()


def _future_probe(local_today: date) -> tuple[date, bool]:
    """``(date to pass, whether the UTC calendar calls it future)``, chosen so
    a clock read in local time would give the opposite verdict."""
    utc_today = datetime.now(UTC).date()
    if local_today > utc_today:
        return local_today, True
    return utc_today, False


def test_get_law_at_judges_the_future_by_the_utc_calendar(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    local_date_off_utc: date,
) -> None:
    _seed_corpus(tmp_path, {"nl-1": _record(slug="skatteloven", title="Skatteloven")})
    monkeypatch.setattr("lovspor.mcp.get_law_at_revision", lambda *_: "markdown")
    target, is_future = _future_probe(local_date_off_utc)
    reader = CorpusReader(tmp_path)
    if is_future:
        with pytest.raises(ValueError, match="is in the future"):
            reader.get_law_at("skatteloven", target.isoformat())
    else:
        assert reader.get_law_at("skatteloven", target.isoformat()) == "markdown"


def test_diff_dates_are_judged_by_the_utc_calendar(local_date_off_utc: date) -> None:
    target, is_future = _future_probe(local_date_off_utc)
    if is_future:
        with pytest.raises(ValueError, match="is in the future"):
            CorpusReader._parse_diff_date("date_b", target.isoformat())
    else:
        assert CorpusReader._parse_diff_date("date_b", target.isoformat()) == target


def test_parse_recorded_at_names_its_field_on_a_malformed_value() -> None:
    with pytest.raises(
        ValueError,
        match=r"^recorded_at must be ISO date YYYY-MM-DD, got '05/01/2026'$",
    ):
        mcp_module._parse_recorded_at("05/01/2026")


def _usage_lines() -> tuple[UsageRecorder, list[str]]:
    lines: list[str] = []
    return UsageRecorder(emit=lines.append), lines


def test_hosted_calls_are_counted_with_their_outcome_and_refusal_reason(tmp_path: Path) -> None:
    """Issue #479: the operator's hourly line counts admitted and refused calls,
    and names the brake — here the caller's own daily quota."""
    creds = _quota_corpus(tmp_path, Limits(daily_quota=1, max_in_flight=9, rate_burst=9))
    usage, lines = _usage_lines()
    server = build_server(tmp_path, http=HttpConfig(credentials_path=creds), usage=usage)

    _authed_call(server, "beta-001", "get_law", {"slug": "skatteloven"})
    with pytest.raises(ToolError, match="daily quota"):
        _authed_call(server, "beta-001", "get_law", {"slug": "skatteloven"})
    usage.flush()

    payload = json.loads(lines[0].removeprefix(f"{METRICS_TAG} "))
    assert (payload["calls"], payload["ok"], payload["refused"]) == (2, 1, {"daily": 1})
    assert payload["by_tool"] == {"get_law": 2}
    assert payload["active_credentials"] == 1
    assert "beta-001" not in lines[0]


def test_a_failing_hosted_call_is_counted_as_an_error(tmp_path: Path) -> None:
    creds = _quota_corpus(tmp_path, Limits())
    usage, lines = _usage_lines()
    server = build_server(tmp_path, http=HttpConfig(credentials_path=creds), usage=usage)

    with pytest.raises(ToolError):
        _authed_call(server, "beta-001", "get_law", {"slug": "no-such-law"})
    usage.flush()

    payload = json.loads(lines[0].removeprefix(f"{METRICS_TAG} "))
    assert (payload["calls"], payload["errors"], payload["refused"]) == (1, 1, {})


def test_serve_http_writes_the_open_hour_to_stderr_on_shutdown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A restart must not lose the hour in progress: the recorder is flushed
    when the server stops, to the stderr the unit's journal collects."""
    monkeypatch.setattr(mcp_module, "load_env", lambda: None)
    monkeypatch.setattr(mcp_module, "_add_health_routes", lambda *_: None)
    recorders: list[UsageRecorder] = []

    class _FakeServer:
        def run(self, transport: str) -> None:
            recorders[0].record(ToolCall("get_law", "ok", 5.0, "beta-001"))

    def fake_build(
        path: Path, *, http: HttpConfig | None = None, usage: UsageRecorder | None = None
    ) -> _FakeServer:
        assert usage is not None
        recorders.append(usage)
        return _FakeServer()

    monkeypatch.setattr(mcp_module, "build_server", fake_build)

    mcp_module.serve_http(tmp_path, HttpConfig(credentials_path=tmp_path / "creds.json"))

    metric_lines = [
        line for line in capsys.readouterr().err.splitlines() if line.startswith(METRICS_TAG)
    ]
    assert len(metric_lines) == 1
    assert '"by_tool":{"get_law":1}' in metric_lines[0]


# --- every slug-taking tool resolves the same short names (#585) ---------------


@pytest.mark.parametrize("name", ["skatteloven", "sktl."])
def test_rejected_quote_with_short_name_reports_the_canonical_act(
    tmp_path: Path, name: str
) -> None:
    """The canonical response slug also applies when a resolved section rejects a quote."""
    reader = _seed_for_citation(tmp_path)
    expected = reader.verify_quote("skatteloven-sktl", "5-12", "Hallusinert sitat.")

    assert expected["verified"] is False
    assert expected["slug"] == "skatteloven-sktl"
    assert "Call get_section('skatteloven-sktl', '5-12')" in expected["reason"]
    assert reader.verify_quote(name, "5-12", "Hallusinert sitat.") == expected


@pytest.mark.parametrize(
    ("name", "added_slug"),
    [("skatteloven", "skatteloven-2"), ("sktl.", "annenloven-sktl")],
)
def test_short_name_becomes_ambiguous_after_manifest_refresh(
    tmp_path: Path, name: str, added_slug: str
) -> None:
    """A cached successful lookup must not hide a second act claiming the name."""
    reader = _seed_for_citation(tmp_path)
    assert reader.get_section(name, "5-12")["slug"] == "skatteloven-sktl"
    assert reader.validate_citation(f"{name} § 5-12")["valid"] is True

    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="skatteloven-sktl", title="Skatteloven"),
            "nl-2": _record(slug=added_slug, title="Another act"),
        },
    )
    _bump_mtime(tmp_path / "manifest.json")

    with pytest.raises(CorpusNotFoundError, match="names 2 laws") as exc_info:
        reader.get_section(name, "5-12")
    assert "skatteloven-sktl" in str(exc_info.value)
    assert added_slug in str(exc_info.value)
    verdict = reader.validate_citation(f"{name} § 5-12")
    assert verdict["valid"] is False
    assert verdict["slug"] is None
    assert verdict["section_id"] == "5-12"
    assert "names 2 acts" in verdict["reason"]
    assert "skatteloven-sktl" in verdict["reason"]
    assert added_slug in verdict["reason"]


@pytest.mark.parametrize("name", ["skatteloven", "sktl."])
def test_every_current_state_tool_resolves_the_same_short_names(tmp_path: Path, name: str) -> None:
    """One resolver behind every slug parameter: a name `get_law` takes,
    `get_eu_basis` takes too (Codex round 1 on #585 found it bypassing)."""
    slug = "skatteloven-sktl"
    _seed_corpus(
        tmp_path,
        {"nl-1": _record(slug=slug, title="Skatteloven", eu_basis=["32016R0679"])},
        body_for={slug: "## Kapittel 5.\n\n### § 5-12. Boligsparing\nContent.\n"},
        write_history_for=[slug],
    )
    reader = CorpusReader(tmp_path)

    assert reader.get_law(name) == reader.get_law(slug)
    assert reader.list_sections(name) == reader.list_sections(slug)
    assert reader.get_section(name, "5-12") == reader.get_section(slug, "5-12")
    assert reader.verify_quote(name, "5-12", "Content.") == reader.verify_quote(
        slug, "5-12", "Content."
    )
    assert reader.get_eu_basis(name) == reader.get_eu_basis(slug)
    assert reader.get_law_history(name) == reader.get_law_history(slug)
    assert reader.list_law_versions(name) == reader.list_law_versions(slug)


@pytest.mark.parametrize("name", ["skatteloven", "sktl."])
def test_every_history_tool_resolves_the_same_short_names(tmp_path: Path, name: str) -> None:
    repo = tmp_path / "lovverk"
    _git_init_corpus(repo)
    slug = "skatteloven-sktl"
    body = _law_body("Skatteloven", [("5-12", "Boligsparing", "Content.")])
    _seed_corpus(repo, {"nl-1": _record(slug=slug, title="Skatteloven")}, body_for={slug: body})
    _commit_corpus_at(repo, "add(lov): sktl", "2020-01-01T12:00:00+00:00")
    reader = CorpusReader(repo)

    assert reader.get_law_at(name, "2020-06-01") == reader.get_law_at(slug, "2020-06-01")
    assert reader.diff_law_versions(name, "2020-06-01", "2020-06-02") == (
        reader.diff_law_versions(slug, "2020-06-01", "2020-06-02")
    )
    at = reader.at_state("2020-06-01")
    assert at.get_section(name, "5-12")["mapped_from_slug"] == name
    assert "mapped_from_slug" not in at.get_section(slug, "5-12")


# --- a short name never hides a slug several records claim (#585, #243) --------


def _seed_duplicate_claimants(root: Path) -> CorpusReader:
    """``testloven-abc`` is claimed by two current records (an ambiguous slug,
    #243) beside ``testloven-2``, a second act with the same kortform."""
    _seed_corpus(
        root,
        {
            "nl-1": _record(slug="testloven-abc", title="First"),
            "nl-2": _record(
                slug="testloven-abc",
                title="Second",
                source_dataset="gjeldende-sentrale-forskrifter",
            ),
            "nl-3": _record(slug="testloven-2", title="Third"),
        },
    )
    return CorpusReader(root)


def test_short_name_lookup_lists_a_claimed_slug_among_its_candidates(tmp_path: Path) -> None:
    with pytest.raises(CorpusNotFoundError) as exc_info:
        _seed_duplicate_claimants(tmp_path).get_law("testloven")
    assert str(exc_info.value) == (
        "short name 'testloven' names 2 laws: testloven-2, testloven-abc; cite the canonical slug"
    )


def test_short_name_citation_lists_a_claimed_slug_among_its_candidates(tmp_path: Path) -> None:
    result = _seed_duplicate_claimants(tmp_path).validate_citation("testloven § 1")
    assert result["valid"] is False
    assert result["slug"] is None
    assert result["reason"] == (
        "ambiguous citation: 'testloven' names 2 acts: testloven-2, testloven-abc; "
        "cite the canonical slug"
    )


def test_short_name_naming_only_a_claimed_slug_is_refused_as_that_collision(
    tmp_path: Path,
) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="testloven-abc", title="First"),
            "nl-2": _record(
                slug="testloven-abc",
                title="Second",
                source_dataset="gjeldende-sentrale-forskrifter",
            ),
        },
    )
    reader = CorpusReader(tmp_path)
    with pytest.raises(AmbiguousSlugError, match="slug 'testloven-abc' names 2 current documents"):
        reader.get_law("testloven")
    result = reader.validate_citation("testloven")
    assert result == {
        "valid": False,
        "slug": None,
        "section_id": None,
        "heading": None,
        "reason": (
            "ambiguous citation: 'testloven' names 'testloven-abc', a slug several current "
            "documents claim; search_laws lists them with their doc_id"
        ),
    }


def test_two_names_of_one_claimed_slug_are_one_collision_not_a_crash(tmp_path: Path) -> None:
    """Codex round 3 on #585: the kortform and the dotted abbreviation of one
    claimed slug in one citation unpacked as 'exactly one name' and raised."""
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="testloven-abc", title="First"),
            "nl-2": _record(
                slug="testloven-abc",
                title="Second",
                source_dataset="gjeldende-sentrale-forskrifter",
            ),
        },
    )
    result = CorpusReader(tmp_path).validate_citation("testloven (abc.) § 1")
    assert result == {
        "valid": False,
        "slug": None,
        "section_id": "1",
        "heading": None,
        "reason": (
            "ambiguous citation: 'testloven' and 'abc.' name 'testloven-abc', a slug several "
            "current documents claim; search_laws lists them with their doc_id"
        ),
    }


def test_two_names_naming_overlapping_acts_list_every_act_per_name(tmp_path: Path) -> None:
    _seed_corpus(
        tmp_path,
        {
            "nl-1": _record(slug="skatteloven-sktl", title="Skatteloven"),
            "nl-2": _record(slug="skatteloven-2", title="Skatteloven (gammel)"),
            "nl-3": _record(slug="delegering-etter-sktl", title="Delegering etter skatteloven"),
        },
    )
    result = CorpusReader(tmp_path).validate_citation("skatteloven (sktl.) § 5-12")
    assert result["valid"] is False
    assert result["slug"] is None
    assert result["reason"] == (
        "ambiguous citation: 'skatteloven' names skatteloven-sktl, skatteloven-2; "
        "'sktl.' names skatteloven-sktl, delegering-etter-sktl; cite the canonical slug"
    )
