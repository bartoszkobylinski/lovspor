"""Tool-level tests for ``get_temporal_events`` (ADR-0012 slice C).

Exercises the MCP wiring on a real two-commit git corpus: state and
section resolution, the two-axis composition (``recorded_at`` selects
which events exist, ``valid_at`` is only ever the evaluation date), the
knowledge horizon of each serving state, the reconciliation field backed
by the slice-B attestation registry, and the outcome taxonomy. The pure
composition rules live in ``test_temporal_events.py``.
"""

import asyncio
import contextlib
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from mcp.server.fastmcp.exceptions import ToolError

import lovspor.mcp as mcp_module
import lovspor.temporal_events as temporal_events_module
from lovspor.errors import TemporalDerivationError
from lovspor.mcp import CorpusNotFoundError, CorpusReader, TemporalScopeError, build_server
from lovspor.temporal import TEMPORAL_PARSER_VERSION
from lovspor.temporal_attestation import (
    ATTESTATION_NOTES_REF,
    EPOCH_NOTES_REF,
    AttestationError,
    TemporalAttestation,
    TemporalGateEpoch,
    fetch_attestations,
    write_attestation,
    write_gate_epoch,
)
from lovspor.temporal_events import derive_served_layer
from lovspor.temporal_gate import UnattestedGateStateError
from tests.unit.commencement_support import tell
from tests.unit.test_mcp_recorded_at import _commit_all, _doc, _manifest, _record, _run_git


def _forskrift_record(slug: str, xml_hash: str) -> dict[str, object]:
    """A central-regulation record — outside ADR-0012's measured scope."""
    return {
        **_record(slug, xml_hash),
        "doc_type": "forskrift",
        "source_dataset": "gjeldende-sentrale-forskrifter",
        "markdown_path": f"forskrifter/{slug}.md",
    }


PENDING_NOTE = (
    "> **Vert endra** ved lov [19 juni 2026 nr. 48](lov/2026-06-19-48) "
    "(i kraft frå den tid Kongen bestemmer).\n"
)

DATED_NOTE = (
    "> Endret ved [lov 19 juni 2026 nr. 48](lov/2026-06-19-48) "
    "(ikr. 5 mai 2026 iflg. [res. 5 mai 2026 nr. 100](forskrift/2026-05-05-100)).\n"
)

UNRECOGNISED_NOTE = (
    "> Endres ved lov [1 jan 2027 nr. 1](lov/2027-01-01-1) (i kraft når departementet bestemmer).\n"
)

TESTLOVEN_STATE_1 = (
    "## Kapittel 1. Innleiande føresegner\n\n"
    f"{PENDING_NOTE}\n"
    "### § 1-1. Formål\n\n"
    "Lovtekst v1.\n\n"
    f"{PENDING_NOTE}\n"
    "### § 8-7 a. Særskilde reglar\n\n"
    "Paragrafen er ikke satt i kraft.\n"
)

TESTLOVEN_STATE_2 = (
    "## Kapittel 1. Innleiande føresegner\n\n"
    f"{PENDING_NOTE}\n"
    "### § 1-1. Formål\n\n"
    "Lovtekst v2.\n\n"
    f"{DATED_NOTE}\n"
    "### § 8-7 a. Særskilde reglar\n\n"
    "Paragrafen er ikke satt i kraft.\n"
)

TOMLOVEN = "## Kapittel 9.\n\n### § 9-9. Regel\n\nIngen endringsnotar.\n"

FEILLOVEN = f"### § 1. Regel\n\nLovtekst.\n\n{UNRECOGNISED_NOTE}"


@pytest.fixture
def corpus(tmp_path: Path) -> tuple[Path, str, str]:
    """State 1 (2026-05-01): testloven § 1-1 pending, tomloven fact-free.
    State 2 (2026-05-10): the § 1-1 note is now dated 2026-05-05 and
    feilloven (unrecognised marker) enters the corpus."""
    repo = tmp_path / "corpus"
    (repo / "lover").mkdir(parents=True)
    _run_git(repo, "init", "-b", "main")
    _run_git(repo, "config", "user.email", "test@example.com")
    _run_git(repo, "config", "user.name", "Test")
    _run_git(repo, "config", "commit.gpgsign", "false")
    (repo / "lover" / "testloven.md").write_text(_doc("Testloven", TESTLOVEN_STATE_1))
    (repo / "lover" / "tomloven.md").write_text(_doc("Tomloven", TOMLOVEN))
    (repo / "manifest.json").write_text(
        _manifest(
            {
                "doc-a": _record("testloven", "hash-t1"),
                "doc-b": _record("tomloven", "hash-o1"),
            },
        ),
    )
    sha1 = _commit_all(repo, "sync 1", "2026-05-01T12:00:00Z")
    (repo / "lover" / "testloven.md").write_text(_doc("Testloven", TESTLOVEN_STATE_2))
    (repo / "lover" / "feilloven.md").write_text(_doc("Feilloven", FEILLOVEN))
    (repo / "forskrifter").mkdir()
    (repo / "forskrifter" / "testforskriften.md").write_text(_doc("Testforskriften", TOMLOVEN))
    (repo / "manifest.json").write_text(
        _manifest(
            {
                "doc-a": _record("testloven", "hash-t2"),
                "doc-b": _record("tomloven", "hash-o1"),
                "doc-c": _record("feilloven", "hash-f1"),
                "doc-d": _forskrift_record("testforskriften", "hash-fs1"),
            },
        ),
    )
    sha2 = _commit_all(repo, "sync 2", "2026-05-10T12:00:00Z")
    _record_epoch(repo, sha2, GATE_EPOCH)
    return repo, sha1, sha2


GATE_EPOCH = datetime(2026, 5, 20, 6, 0, tzinfo=UTC)
"""After both fixture states: they predate the gate, the 2b exception."""


def _record_epoch(repo: Path, boundary: str, epoch_at: datetime) -> None:
    write_gate_epoch(
        repo,
        TemporalGateEpoch(
            parser_version=TEMPORAL_PARSER_VERSION,
            epoch_at=epoch_at,
            boundary_commit=boundary,
            recorded_at=epoch_at,
            source="sync-run",
            evidence="lovspor sync run 1",
        ),
    )


def _tool_fn(repo, name="get_temporal_events"):  # type: ignore[no-untyped-def]
    return build_server(repo)._tool_manager._tools[name].fn


def _attest(repo: Path, sha: str) -> None:
    write_attestation(
        repo,
        TemporalAttestation(
            corpus_commit=sha,
            parser_version=TEMPORAL_PARSER_VERSION,
            documents_reconciled=2,
            notes_total=2,
            events_total=2,
            attested_at=datetime(2026, 5, 10, 13, 0, tzinfo=UTC),
        ),
    )


def _pending_events(result: dict) -> list[dict]:  # type: ignore[type-arg]
    return [e for e in result["events"] if e["marker_class"] == "pending_indeterminate"]


# ---------- live serving ----------


def test_live_serves_events_markers_and_reconciliation(corpus: tuple[Path, str, str]) -> None:
    repo, _sha1, sha2 = corpus
    result = _tool_fn(repo)(slug="testloven")

    assert result["corpus_commit"] == sha2
    assert result["xml_hash"] == "hash-t2"

    assert result["slug"] == "testloven"
    assert result["temporal_parser_version"] == TEMPORAL_PARSER_VERSION
    assert {event["provision"] for event in result["events"]} == {
        "Kapittel 1. Innleiande føresegner",
        "§ 1-1",
    }
    assert [marker["provision"] for marker in result["never_in_force"]] == ["§ 8-7 a"]
    assert result["reconciliation"] == "unattested"
    assert "recorded_at" not in result


def test_attested_head_serves_attested(corpus: tuple[Path, str, str]) -> None:
    repo, _sha1, sha2 = corpus
    _attest(repo, sha2)

    assert _tool_fn(repo)(slug="testloven")["reconciliation"] == "attested"


def test_attestation_covers_exactly_its_own_state(corpus: tuple[Path, str, str]) -> None:
    """ADR-0012 point 2: attested when a recorded attestation covers the
    SERVED corpus_commit — a historical state's proof never leaks to the
    live head, nor the other way around."""
    repo, sha1, _sha2 = corpus
    _attest(repo, sha1)
    fn = _tool_fn(repo)

    historical = fn(slug="testloven", recorded_at="2026-05-05")
    assert historical["reconciliation"] == "attested"
    assert fn(slug="testloven")["reconciliation"] == "unattested"


def test_corrupt_registry_is_a_typed_failure_not_unattested(
    corpus: tuple[Path, str, str],
) -> None:
    repo, _sha1, sha2 = corpus
    _run_git(repo, "notes", "--ref", ATTESTATION_NOTES_REF, "add", "-m", "not json", sha2)

    with pytest.raises(AttestationError):
        _tool_fn(repo)(slug="testloven")


def test_the_status_of_an_amendment_does_not_pass_for_that_of_an_act(
    corpus: tuple[Path, str, str],
) -> None:
    """One key, two subjects: a status of an act has its subject beside it, and this has none.

    The server knows the words about the start of this act, and no part of the answer has them.
    """
    repo, _sha1, _sha2 = corpus
    tell(repo, {"testloven": "2026-05-01"})

    answer = _tool_fn(repo)(slug="testloven", valid_at="2026-05-09")
    served = [*answer["events"], *answer["never_in_force"]]

    assert served
    assert all("commencement_status" in told for told in served)
    of_an_act = {"about", "commencement_about", "act_commencement"}
    assert not any(of_an_act & told.keys() for told in [answer, *served])


def test_live_horizon_is_the_head_author_date(corpus: tuple[Path, str, str]) -> None:
    repo, _sha1, _sha2 = corpus
    fn = _tool_fn(repo)

    within = fn(slug="testloven", valid_at="2026-05-09")
    past = fn(slug="testloven", valid_at="2026-06-01")

    assert within["knowledge_horizon"] == "2026-05-10"
    assert _pending_events(within)[0]["commencement_status"] == "not_in_effect"
    assert _pending_events(past)[0]["commencement_status"] == "indeterminate"
    assert _pending_events(past)[0]["status_reason"] == "beyond_knowledge_horizon"


def test_future_valid_at_is_legal(corpus: tuple[Path, str, str]) -> None:
    """Past the horizon is a bounded answer, not a typo to refuse."""
    repo, _sha1, _sha2 = corpus
    result = _tool_fn(repo)(slug="testloven", valid_at="2031-01-01")

    assert result["valid_at"] == "2031-01-01"
    assert _pending_events(result)[0]["status_reason"] == "beyond_knowledge_horizon"


@pytest.mark.parametrize(
    "value",
    [
        "20260501",
        "2026-W18-5",
        "2026-05-01T00:00",
        "2026-5-1",
        "2026-05-01\n",
        "01.05.2026",
    ],
)
def test_valid_at_rejects_non_canonical_iso_forms(
    corpus: tuple[Path, str, str], value: str
) -> None:
    """The tool contract names exactly YYYY-MM-DD, not every form accepted
    by date.fromisoformat or a prefix ending before a trailing newline."""
    repo, _sha1, _sha2 = corpus

    with pytest.raises(ValueError) as exc_info:
        _tool_fn(repo)(slug="testloven", valid_at=value)
    assert str(exc_info.value) == f"valid_at must be ISO date YYYY-MM-DD, got {value!r}"


# ---------- outcome taxonomy (ADR-0012 point 6) ----------


def test_zero_temporal_facts_is_a_successful_empty_answer(
    corpus: tuple[Path, str, str],
) -> None:
    repo, _sha1, _sha2 = corpus
    result = _tool_fn(repo)(slug="tomloven")

    assert result["events"] == []
    assert result["never_in_force"] == []
    assert result["problems"] == []
    assert result["reconciliation"] == "unattested"


def test_derivation_failure_is_typed_never_partial(corpus: tuple[Path, str, str]) -> None:
    repo, _sha1, _sha2 = corpus

    with pytest.raises(TemporalDerivationError, match="unrecognised_marker"):
        _tool_fn(repo)(slug="feilloven")


def test_unknown_section_lists_the_acts_available_ids(corpus: tuple[Path, str, str]) -> None:
    repo, _sha1, _sha2 = corpus

    with pytest.raises(CorpusNotFoundError, match=r"available: § 1-1, § 8-7a"):
        _tool_fn(repo)(slug="testloven", section_id="5-12")


def test_unknown_slug_at_a_state_names_date_and_commit(
    corpus: tuple[Path, str, str],
) -> None:
    repo, sha1, _sha2 = corpus

    with pytest.raises(CorpusNotFoundError, match=f"2026-05-05.*{sha1}"):
        _tool_fn(repo)(slug="finnesikke", recorded_at="2026-05-05")


# ---------- mechanical narrowing at the tool level ----------


def test_section_narrowing_filters_and_never_expands_scopes(
    corpus: tuple[Path, str, str],
) -> None:
    repo, _sha1, _sha2 = corpus
    result = _tool_fn(repo)(slug="testloven", section_id="1-1")

    assert result["section_id"] == "1-1"
    assert [event["provision"] for event in result["events"]] == ["§ 1-1"]

    assert result["never_in_force"] == []


def test_historical_renamed_slug_uses_and_reports_the_state_slug(
    corpus: tuple[Path, str, str],
) -> None:
    """A current alias resolves section text and events in the old state."""
    repo, _sha1, _sha2 = corpus
    _run_git(repo, "mv", "lover/testloven.md", "lover/testloven-tl.md")
    manifest = json.loads((repo / "manifest.json").read_text())
    manifest["documents"]["doc-a"]["slug"] = "testloven-tl"
    manifest["documents"]["doc-a"]["markdown_path"] = "lover/testloven-tl.md"
    (repo / "manifest.json").write_text(json.dumps(manifest))
    _commit_all(repo, "rename testloven", "2026-05-20T12:00:00Z")

    result = _tool_fn(repo)(
        slug="testloven-tl",
        section_id="1-1",
        recorded_at="2026-05-05",
    )

    assert result["slug"] == "testloven"
    assert result["mapped_from_slug"] == "testloven-tl"
    assert result["section_id"] == "1-1"
    assert [event["provision"] for event in result["events"]] == ["§ 1-1"]

    with pytest.raises(CorpusNotFoundError, match="section '5-12' not found in 'testloven'"):
        _tool_fn(repo)(
            slug="testloven-tl",
            section_id="5-12",
            recorded_at="2026-05-05",
        )


# ---------- the two axes (ADR-0012 point 8) ----------


def test_recorded_at_serves_the_states_own_events_with_evidence(
    corpus: tuple[Path, str, str],
) -> None:
    repo, sha1, _sha2 = corpus
    fn = _tool_fn(repo)

    result = fn(slug="testloven", recorded_at="2026-05-05")

    assert result["recorded_at"] == "2026-05-05"
    assert result["corpus_commit"] == sha1
    assert result["xml_hash"] == "hash-t1"
    section_events = [e for e in result["events"] if e["provision"] == "§ 1-1"]
    assert section_events[0]["marker_class"] == "pending_indeterminate"
    repeat = fn(slug="testloven", recorded_at="2026-05-05")
    assert json.dumps(result, sort_keys=True) == json.dumps(repeat, sort_keys=True)


def test_two_state_acceptance_fixture(corpus: tuple[Path, str, str]) -> None:
    """The named ADR-0012 Validation criterion: a pending marker at R1
    that is dated at R2, queried on both sides of each horizon."""
    repo, _sha1, _sha2 = corpus
    fn = _tool_fn(repo)

    def section_event(recorded_at: str, valid_at: str) -> dict:  # type: ignore[type-arg]
        result = fn(slug="testloven", recorded_at=recorded_at, valid_at=valid_at)
        (event,) = [e for e in result["events"] if e["provision"] == "§ 1-1"]
        return event

    at_r1_within = section_event("2026-05-01", "2026-04-30")
    assert at_r1_within["commencement_status"] == "not_in_effect"

    at_r1_past = section_event("2026-05-01", "2026-06-01")
    assert at_r1_past["commencement_status"] == "indeterminate"
    assert at_r1_past["status_reason"] == "beyond_knowledge_horizon"

    at_r2_same_v = section_event("2026-05-10", "2026-06-01")
    assert at_r2_same_v["commencement_status"] == "in_effect"
    assert at_r2_same_v["status_reason"] is None

    at_r2_before_date = section_event("2026-05-10", "2026-05-04")
    assert at_r2_before_date["commencement_status"] == "not_in_effect"


def test_historical_response_echoes_its_own_horizon(corpus: tuple[Path, str, str]) -> None:
    repo, _sha1, _sha2 = corpus
    result = _tool_fn(repo)(slug="testloven", recorded_at="2026-05-05", valid_at="2026-06-01")

    assert result["knowledge_horizon"] == "2026-05-01"


# ---------- no clock, correct dates reach evaluation ----------


def test_no_t0_notice_and_no_clock_on_any_path(
    corpus: tuple[Path, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The tool never routes through the T0 notice machinery: neither
    ``build_notice`` nor ``evaluation_date_today`` may run — evaluation is
    driven by the explicit ``valid_at`` and the state's horizon only."""
    repo, _sha1, _sha2 = corpus

    def forbidden(*args: object, **kwargs: object) -> object:
        raise AssertionError("T0 notice machinery reached from get_temporal_events")

    monkeypatch.setattr(mcp_module, "build_notice", forbidden)
    monkeypatch.setattr(mcp_module, "evaluation_date_today", forbidden)
    fn = _tool_fn(repo)

    fn(slug="testloven")
    fn(slug="testloven", valid_at="2026-05-09")
    fn(slug="testloven", recorded_at="2026-05-05", valid_at="2026-05-09")


def test_evaluation_receives_valid_at_and_the_states_horizon(
    corpus: tuple[Path, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, _sha1, _sha2 = corpus
    calls: list[tuple[date, date]] = []
    original = temporal_events_module.evaluate_event

    def spy(event, valid_at, horizon):  # type: ignore[no-untyped-def]
        calls.append((valid_at, horizon))
        return original(event, valid_at, horizon)

    monkeypatch.setattr(temporal_events_module, "evaluate_event", spy)
    fn = _tool_fn(repo)

    fn(slug="testloven", valid_at="2026-05-20")
    assert calls and all(args == (date(2026, 5, 20), date(2026, 5, 10)) for args in calls)

    calls.clear()
    fn(slug="testloven", recorded_at="2026-05-05", valid_at="2026-05-20")
    assert calls and all(args == (date(2026, 5, 20), date(2026, 5, 1)) for args in calls)

    calls.clear()
    fn(slug="testloven")
    assert calls == []


# ---------- review #230: state identity, provenance, scope, transport ----------


def test_live_serves_the_committed_state_not_the_worktree(
    corpus: tuple[Path, str, str],
) -> None:
    """Blocker 2 reproducer: a dirty worktree must not leak into an answer
    whose reconciliation speaks for the committed HEAD."""
    repo, _sha1, sha2 = corpus
    dirty = _doc("Testloven", TESTLOVEN_STATE_2 + f"\n### § 9-1. Ny\n\nTekst.\n\n{DATED_NOTE}")
    (repo / "lover" / "testloven.md").write_text(dirty)

    result = _tool_fn(repo)(slug="testloven")

    assert result["corpus_commit"] == sha2
    assert all(event["provision"] != "§ 9-1" for event in result["events"])


def test_live_missing_worktree_file_still_serves_the_committed_facts(
    corpus: tuple[Path, str, str],
) -> None:
    """The worse variant from the review: a deleted worktree file must not
    become a successful empty answer under an attested HEAD."""
    repo, _sha1, _sha2 = corpus
    (repo / "lover" / "testloven.md").unlink()

    result = _tool_fn(repo)(slug="testloven")

    assert {event["provision"] for event in result["events"]} == {
        "Kapittel 1. Innleiande føresegner",
        "§ 1-1",
    }


def test_source_line_is_the_committed_file_line(corpus: tuple[Path, str, str]) -> None:
    """Blocker 3: derivation reads the raw committed Markdown, so the served
    source_line provenance is a line of the corpus file — frontmatter and
    H1 included — and matches direct derivation from the raw blob."""
    repo, _sha1, _sha2 = corpus
    raw = _doc("Testloven", TESTLOVEN_STATE_2)
    dated_line = raw.splitlines().index(DATED_NOTE.rstrip("\n")) + 1

    result = _tool_fn(repo)(slug="testloven", section_id="1-1")

    assert [event["source_line"] for event in result["events"]] == [dated_line]
    direct = derive_served_layer(raw, "testloven")
    assert [e.source_line for e in direct.events if e.provision == "§ 1-1"] == [dated_line]


def test_forskrift_is_a_loud_unsupported_scope_outcome(
    corpus: tuple[Path, str, str],
) -> None:
    """Blocker 4: T5 is unmeasured — a regulation must be refused with the
    scope stated, on both axes, never silently served."""
    repo, _sha1, _sha2 = corpus
    fn = _tool_fn(repo)

    with pytest.raises(TemporalScopeError, match="T5"):
        fn(slug="testforskriften")
    with pytest.raises(TemporalScopeError, match="gjeldende-lover"):
        fn(slug="testforskriften", recorded_at="2026-05-10")


def test_unsynchronised_clone_fails_closed_not_unattested(
    corpus: tuple[Path, str, str],
    tmp_path: Path,
) -> None:
    """Blocker 1, serving side: a plain clone of an attested origin must not
    read the remote proof as a false local absence."""
    repo, _sha1, sha2 = corpus
    _attest(repo, sha2)
    clone = tmp_path / "plain-clone"
    _run_git(tmp_path, "clone", str(repo), str(clone))

    with pytest.raises(AttestationError, match="not synchronised"):
        _tool_fn(clone)(slug="testloven")

    fetch_attestations(clone)
    assert _tool_fn(clone)(slug="testloven")["reconciliation"] == "attested"


def test_derivation_runs_once_per_document_per_state(
    corpus: tuple[Path, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M1 (review major 5): parse cost is first touch per document per
    state — repeat calls, on either axis, hit the per-state cache."""
    repo, _sha1, _sha2 = corpus
    calls: list[str | None] = []
    original = mcp_module.derive_served_layer

    def spy(body: str, document_ref: str | None = None):  # type: ignore[no-untyped-def]
        calls.append(document_ref)
        return original(body, document_ref)

    monkeypatch.setattr(mcp_module, "derive_served_layer", spy)
    fn = _tool_fn(repo)

    fn(slug="testloven")
    fn(slug="testloven", valid_at="2026-05-09")
    fn(slug="testloven", recorded_at="2026-05-10", valid_at="2026-05-09")

    assert calls == ["testloven"]


def test_concurrent_first_touch_derives_document_once_per_state(
    corpus: tuple[Path, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M1 also holds for concurrent HTTP workers racing on a cold cache."""
    repo, _sha1, _sha2 = corpus
    calls = 0
    calls_lock = threading.Lock()
    simultaneous_misses = threading.Barrier(2)
    original = mcp_module.derive_served_layer

    def spy(body: str, document_ref: str | None = None):  # type: ignore[no-untyped-def]
        nonlocal calls
        with calls_lock:
            calls += 1
        # A correctly serialised cache admits only one derivation, so no
        # second worker reaches this rendezvous.
        with contextlib.suppress(threading.BrokenBarrierError):
            simultaneous_misses.wait(timeout=0.25)
        return original(body, document_ref)

    monkeypatch.setattr(mcp_module, "derive_served_layer", spy)
    reader = CorpusReader(repo)

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(reader.get_temporal_events, ["testloven"] * 2))

    assert results[0] == results[1]
    assert calls == 1


def test_derivation_cache_is_keyed_by_document_slug(
    corpus: tuple[Path, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, _sha1, _sha2 = corpus
    calls: list[str | None] = []
    original = mcp_module.derive_served_layer

    def spy(body: str, document_ref: str | None = None):  # type: ignore[no-untyped-def]
        calls.append(document_ref)
        return original(body, document_ref)

    monkeypatch.setattr(mcp_module, "derive_served_layer", spy)
    fn = _tool_fn(repo)

    testloven = fn(slug="testloven")
    tomloven = fn(slug="tomloven")
    repeated = fn(slug="testloven")

    assert calls == ["testloven", "tomloven"]
    assert testloven["events"]
    assert tomloven["events"] == []
    assert repeated["events"] == testloven["events"]


def test_temporal_events_missing_committed_body_reports_state_damage(
    corpus: tuple[Path, str, str],
) -> None:
    repo, _sha1, _sha2 = corpus
    _run_git(repo, "rm", "lover/testloven.md")
    damaged_sha = _commit_all(repo, "remove manifest body", "2026-05-20T12:00:00Z")

    with pytest.raises(mcp_module.StateIntegrityError) as exc_info:
        _tool_fn(repo)(slug="testloven")

    message = str(exc_info.value)
    assert damaged_sha in message
    assert "'testloven' as current" in message
    assert "'lover/testloven.md' is not in the commit's tree" in message
    assert "repository damage, not historical absence" in message


def test_valid_at_rejects_invalid_calendar_date(corpus: tuple[Path, str, str]) -> None:
    repo, _sha1, _sha2 = corpus

    with pytest.raises(ValueError, match="valid_at must be ISO date"):
        _tool_fn(repo)(slug="testloven", valid_at="2026-02-30")


def test_malformed_live_head_metadata_is_a_typed_evidence_failure(
    corpus: tuple[Path, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A successful git invocation with an invalid wire shape is still an
    unreadable serving-state identity, never an implementation exception."""
    repo, _sha1, _sha2 = corpus

    class MalformedGitResult:
        stdout = "sha-without-author-date\n"

    monkeypatch.setattr(mcp_module.subprocess, "run", lambda *args, **kwargs: MalformedGitResult())

    with pytest.raises(AttestationError, match="identity and knowledge horizon are unreadable"):
        _tool_fn(repo)(slug="testloven")


@pytest.mark.parametrize(
    "stdout",
    [
        "deadbeef 2026-05-10T12:00:00+00:00\n",
        "deadbeef\nunexpected-third-line\n2026-05-10T12:00:00+00:00\n",
    ],
)
def test_live_head_rejects_non_two_line_git_wire_format(
    corpus: tuple[Path, str, str],
    monkeypatch: pytest.MonkeyPatch,
    stdout: str,
) -> None:
    repo, _sha1, _sha2 = corpus

    class MalformedGitResult:
        pass

    result = MalformedGitResult()
    result.stdout = stdout
    monkeypatch.setattr(mcp_module.subprocess, "run", lambda *args, **kwargs: result)

    with pytest.raises(AttestationError, match="identity and knowledge horizon are unreadable"):
        _tool_fn(repo)(slug="testloven")


def test_live_head_rejects_timezone_naive_author_date(
    corpus: tuple[Path, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The UTC knowledge horizon must not depend on the server's timezone."""
    repo, _sha1, _sha2 = corpus

    class NaiveDateGitResult:
        stdout = f"{'a' * 40}\n2026-05-10T23:30:00\n"

    monkeypatch.setattr(
        mcp_module.subprocess,
        "run",
        lambda *args, **kwargs: NaiveDateGitResult(),
    )

    with pytest.raises(
        AttestationError,
        match="identity and knowledge horizon are unreadable",
    ) as exc_info:
        CorpusReader(repo)._head_ref()

    assert isinstance(exc_info.value.__cause__, ValueError)
    assert str(exc_info.value.__cause__) == "author date lacks a UTC offset"


def test_live_head_git_failure_is_a_typed_evidence_failure(
    corpus: tuple[Path, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Resolving HEAD must ask subprocess to raise on a non-zero git exit."""
    repo, _sha1, _sha2 = corpus

    def failed_git(*args: object, **kwargs: object):  # type: ignore[no-untyped-def]
        assert kwargs["check"] is True
        raise mcp_module.subprocess.CalledProcessError(128, args[0])

    monkeypatch.setattr(mcp_module.subprocess, "run", failed_git)

    with pytest.raises(AttestationError, match="identity and knowledge horizon are unreadable"):
        _tool_fn(repo)(slug="testloven")


def test_live_unknown_slug_names_the_current_head(
    corpus: tuple[Path, str, str],
) -> None:
    repo, _sha1, sha2 = corpus

    with pytest.raises(CorpusNotFoundError) as exc_info:
        _tool_fn(repo)(slug="finnesikke")

    assert f"at the current head (corpus_commit {sha2})" in str(exc_info.value)


def test_temporal_section_missing_state_body_names_requested_slug(
    corpus: tuple[Path, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An inconsistent resolved namespace reports the caller's slug."""
    repo, _sha1, _sha2 = corpus
    state = CorpusReader(repo).at_state("2026-05-05")
    monkeypatch.setattr(state, "_body_for_slug", lambda _slug: None)

    with pytest.raises(CorpusNotFoundError) as exc_info:
        state.get_temporal_events("testloven", section_id="1-1")

    message = str(exc_info.value)
    assert "no law with slug 'testloven'" in message
    assert "get_law_history('testloven')" in message


def test_head_ref_takes_the_sha_verbatim_from_the_wire(
    corpus: tuple[Path, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The serving-state identity is the wire's first line as-is: the sha
    keys the attestation lookup, so no character trimming may mangle it
    (mutation survivor, PR #230)."""
    repo, _sha1, _sha2 = corpus

    class FakeGitResult:
        stdout = "XdeadbeefX\n2026-09-02T12:00:00+00:00\n"

    monkeypatch.setattr(mcp_module.subprocess, "run", lambda *args, **kwargs: FakeGitResult())
    ref = CorpusReader(repo)._head_ref()

    assert ref.sha == "XdeadbeefX"
    assert ref.commit_date == datetime(2026, 9, 2, 12, 0, tzinfo=UTC)


def test_assumption_git_head_wire_is_bare_sha_and_iso_date(
    corpus: tuple[Path, str, str],
) -> None:
    """Pins the wire shape the strip(None) equivalent entry argues from
    (mutation-equivalents/, _head_ref): `git log -1 --format=%H%n%aI`
    emits a bare 40-hex sha and a tz-aware ISO date with no padding."""
    repo, _sha1, sha2 = corpus
    ref = CorpusReader(repo)._head_ref()

    assert ref.sha == sha2
    assert re.fullmatch(r"[0-9a-f]{40}", ref.sha)
    assert ref.commit_date.tzinfo is not None


# ---------- the gate epoch (ADR-0012 Amendment 1) ----------


def _gate_era_commit(repo: Path, iso_date: str) -> str:
    (repo / "lover" / "tomloven.md").write_text(_doc("Tomloven", f"{TOMLOVEN}\nNy {iso_date}.\n"))
    return _commit_all(repo, "sync 3", iso_date)


def test_gate_era_unattested_head_fails_closed_with_its_own_type(
    corpus: tuple[Path, str, str],
) -> None:
    repo, _sha1, _sha2 = corpus
    sha3 = _gate_era_commit(repo, "2026-05-25T12:00:00Z")

    with pytest.raises(UnattestedGateStateError) as caught:
        _tool_fn(repo)(slug="testloven")

    assert not isinstance(caught.value, AttestationError)
    assert caught.value.corpus_commit == sha3
    assert caught.value.parser_version == TEMPORAL_PARSER_VERSION
    assert caught.value.epoch_at == GATE_EPOCH
    message = str(caught.value)
    assert sha3 in message
    assert f"version {TEMPORAL_PARSER_VERSION}" in message
    assert GATE_EPOCH.isoformat() in message


def test_the_epoch_instant_itself_is_gate_era(corpus: tuple[Path, str, str]) -> None:
    """Pinned on both sides of the instant: one second before is the 2b
    exception, the instant itself is not."""
    repo, _sha1, _sha2 = corpus
    _gate_era_commit(repo, "2026-05-20T05:59:59Z")
    assert _tool_fn(repo)(slug="testloven")["reconciliation"] == "unattested"

    _gate_era_commit(repo, "2026-05-20T06:00:00Z")
    with pytest.raises(UnattestedGateStateError):
        _tool_fn(repo)(slug="testloven")


def test_recorded_at_compares_the_resolved_states_author_date(
    corpus: tuple[Path, str, str],
) -> None:
    repo, _sha1, _sha2 = corpus
    _gate_era_commit(repo, "2026-05-25T12:00:00Z")
    fn = _tool_fn(repo)

    assert fn(slug="testloven", recorded_at="2026-05-19")["reconciliation"] == "unattested"
    with pytest.raises(UnattestedGateStateError):
        fn(slug="testloven", recorded_at="2026-05-25")


def test_attested_serves_attested_on_both_sides_of_the_epoch(
    corpus: tuple[Path, str, str],
) -> None:
    repo, sha1, _sha2 = corpus
    sha3 = _gate_era_commit(repo, "2026-05-25T12:00:00Z")
    _attest(repo, sha1)
    _attest(repo, sha3)
    fn = _tool_fn(repo)

    assert fn(slug="testloven")["reconciliation"] == "attested"
    assert fn(slug="testloven", recorded_at="2026-05-05")["reconciliation"] == "attested"


def test_no_epoch_record_is_an_attestation_error_never_unattested(
    corpus: tuple[Path, str, str],
) -> None:
    repo, _sha1, _sha2 = corpus
    _run_git(repo, "update-ref", "-d", EPOCH_NOTES_REF)

    with pytest.raises(AttestationError, match="no gate-epoch record.*temporal-epoch"):
        _tool_fn(repo)(slug="testloven")


def test_no_epoch_record_still_serves_an_attested_state(corpus: tuple[Path, str, str]) -> None:
    """Outcome 2 precedes outcome 3: a proof needs no epoch."""
    repo, _sha1, sha2 = corpus
    _run_git(repo, "update-ref", "-d", EPOCH_NOTES_REF)
    _attest(repo, sha2)

    assert _tool_fn(repo)(slug="testloven")["reconciliation"] == "attested"


def test_corrupt_epoch_record_fails_closed_even_for_an_attested_state(
    corpus: tuple[Path, str, str],
) -> None:
    """Outcome 1 precedes outcome 2: a corrupt channel is never read past."""
    repo, sha1, sha2 = corpus
    _attest(repo, sha2)
    _run_git(repo, "notes", f"--ref={EPOCH_NOTES_REF}", "add", "-m", "not json", sha1)

    with pytest.raises(AttestationError, match="unparseable"):
        _tool_fn(repo)(slug="testloven")


def test_epoch_for_another_parser_version_does_not_bound_this_one(
    corpus: tuple[Path, str, str],
) -> None:
    repo, sha1, _sha2 = corpus
    _run_git(repo, "update-ref", "-d", EPOCH_NOTES_REF)
    write_gate_epoch(
        repo,
        TemporalGateEpoch(
            parser_version=TEMPORAL_PARSER_VERSION + 1,
            epoch_at=GATE_EPOCH,
            boundary_commit=sha1,
            recorded_at=GATE_EPOCH,
            source="sync-run",
            evidence="lovspor sync run 2",
        ),
    )

    with pytest.raises(AttestationError, match="no gate-epoch record"):
        _tool_fn(repo)(slug="testloven")


def test_gate_era_error_has_a_shape_no_other_outcome_shares(
    corpus: tuple[Path, str, str],
) -> None:
    """Through the MCP tool manager, the served non-success outcome is
    named as what it is — not an attestation-channel failure, not a
    successful answer."""
    repo, _sha1, _sha2 = corpus
    _gate_era_commit(repo, "2026-05-25T12:00:00Z")
    server = build_server(repo)

    async def call() -> object:
        return await server._tool_manager.call_tool(
            "get_temporal_events", {"slug": "testloven"}, context=None, convert_result=False
        )

    with pytest.raises(ToolError, match="unattested gate-era state") as caught:
        asyncio.run(call())
    assert "not synchronised" not in str(caught.value)
    assert "no gate-epoch record" not in str(caught.value)
