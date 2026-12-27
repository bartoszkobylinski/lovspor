"""Stage 6 treatment tool surface: server config, tool list, schema hash."""

import hashlib
import json
import re
import sys
import sysconfig
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from lovspor.llhb import mcp_surface
from lovspor.llhb.mcp_surface import (
    ToolSurfaceError,
    allowed_tools,
    server_config,
    server_config_json,
    tool_config,
    tool_surface,
    verify_server_command,
)
from tests.unit.llhb_fixtures import build_corpus

CORPUS_DOCS = {"testloven": ("Testloven", "### § 1. Formål\n\nLoven gjelder.\n")}

# The interpreter the LLHB apparatus runs on. Lives here, not in the anchor
# document: if the anchor's own `python` field decided when the hash guard
# runs, editing the anchor to a version no CI leg has would switch the guard
# off — the anchor would opt out of its own verification. The CI matrix must
# keep a leg on this version (.github/workflows/test.yml).
APPARATUS_PYTHON = "3.12"


@pytest.fixture
def corpus(tmp_path: Path) -> Path:
    build_corpus(tmp_path, CORPUS_DOCS)
    return tmp_path


class TestApparatusCiLeg:
    def test_the_ci_matrix_keeps_the_apparatus_interpreter(self) -> None:
        """The hash guard runs only on APPARATUS_PYTHON, so a matrix that
        drops that leg stays green on every remaining leg while no leg
        checks the hash. The comment in test.yml is advice; this is the
        enforcement, and it fails on whatever legs remain. The check is
        on the legs GitHub will actually run — an axis entry cancelled by
        ``exclude`` is not a leg, so listing "3.12" while excluding it
        must fail here too."""
        workflow = yaml.safe_load(
            (Path(__file__).resolve().parents[2] / ".github" / "workflows" / "test.yml").read_text(
                encoding="utf-8"
            )
        )

        legs = _effective_matrix_versions(workflow["jobs"]["test"]["strategy"]["matrix"])

        assert APPARATUS_PYTHON in legs


def _effective_matrix_versions(matrix: dict[str, Any]) -> set[str]:
    """The python versions GitHub will actually spawn jobs for.

    Axis entries minus ``exclude`` matches plus ``include`` additions —
    the three ways test.yml can decide the set of legs. str() guards the
    YAML float trap: an unquoted 3.12 loads as a number, and the leg
    would count as missing on a quoting change.
    """
    versions = {str(version) for version in matrix["python-version"]}
    for entry in matrix.get("exclude") or []:
        versions.discard(str(entry.get("python-version")))
    for entry in matrix.get("include") or []:
        if "python-version" in entry:
            versions.add(str(entry["python-version"]))
    return versions


class TestToolSurface:
    def test_lists_the_served_tools_sorted(self, corpus: Path) -> None:
        surface = tool_surface(corpus)

        assert "get_section" in surface.names
        assert "semantic_search" in surface.names
        assert "get_temporal_events" in surface.names
        assert "get_observation_history" in surface.names
        assert "get_forarbeider" in surface.names
        assert list(surface.names) == sorted(surface.names)
        assert len(surface.names) == 21

    def test_schema_hash_is_hex_and_reproducible(self, corpus: Path) -> None:
        first = tool_surface(corpus)
        second = tool_surface(corpus)

        assert len(first.schema_sha256) == 64
        assert set(first.schema_sha256) <= set("0123456789abcdef")
        assert first.schema_sha256 == second.schema_sha256

    def test_hash_does_not_depend_on_the_openai_key(
        self, corpus: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A key only enables semantic_search's backend, not the surface.

        If the recorded hash moved with the ambient environment, two runs
        of the same pinned corpus would disagree about what the model was
        shown — the metadata would be describing the machine, not the run.
        """
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        without_key = tool_surface(corpus)
        monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-a-real-key")

        assert tool_surface(corpus).schema_sha256 == without_key.schema_sha256

    def test_schema_hash_pins_the_canonical_form(
        self, corpus: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Key order, separators, non-ASCII escaping and the omission of
        empty fields are all part of what the hash means. Against a stub
        surface the expected digest is computable by hand, so a change to
        any of them stops matching instead of quietly renaming the hash."""

        class _Tool:
            def model_dump(self, **kwargs: object) -> dict[str, object]:
                # The dump contract is part of what the hash covers, so the
                # stub holds the caller to it instead of ignoring it.
                assert kwargs["mode"] == "json"
                document: dict[str, object] = {"name": "b", "title": None, "description": "æ"}
                if kwargs["exclude_none"]:
                    return {key: value for key, value in document.items() if value is not None}
                return document

        class _StubServer:
            async def list_tools(self) -> list[object]:
                return [_Tool(), _Tool()]

        monkeypatch.setattr(mcp_surface, "build_server", lambda _path: _StubServer())

        canonical = '[{"description":"æ","name":"b"},{"description":"æ","name":"b"}]'
        expected = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        assert tool_surface(corpus).schema_sha256 == expected

    def test_the_surface_cannot_be_edited_after_it_is_read(self, corpus: Path) -> None:
        """The recorded surface is evidence; a caller must not be able to
        adjust it between reading the server and writing the metadata."""
        surface = tool_surface(corpus)

        with pytest.raises(ValidationError):
            surface.names = ()

    def test_rejects_a_server_that_exposes_nothing(
        self, corpus: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An empty surface would record a treatment arm with no treatment."""

        class _ToollessServer:
            async def list_tools(self) -> list[object]:
                return []

        monkeypatch.setattr(mcp_surface, "build_server", lambda _path: _ToollessServer())

        with pytest.raises(ToolSurfaceError, match="exposes no tools"):
            tool_surface(corpus)


class TestVerifyServerCommand:
    def test_accepts_this_environment_s_entry_point(self) -> None:
        verify_server_command(Path(sysconfig.get_path("scripts")) / "lovspor")

    def test_rejects_another_executable_in_the_same_directory(self) -> None:
        """Living in the right venv is not the same as being the server.
        Any other entry point there may expose a different tool set."""
        with pytest.raises(ToolSurfaceError, match="is not"):
            verify_server_command(Path(sysconfig.get_path("scripts")) / "python")

    def test_rejects_a_command_from_another_environment(self, tmp_path: Path) -> None:
        """The surface is read in-process; launching a different install
        would record a server the run never spoke to."""
        stranger = tmp_path / "bin" / "lovspor"
        stranger.parent.mkdir()
        stranger.write_text("#!/bin/sh\n", encoding="utf-8")

        with pytest.raises(ToolSurfaceError, match="is not"):
            verify_server_command(stranger)

    def test_rejects_a_missing_command(self, tmp_path: Path) -> None:
        with pytest.raises(ToolSurfaceError, match="no lovspor executable"):
            verify_server_command(tmp_path / "nowhere" / "lovspor")


class TestServerConfig:
    def test_binds_the_stdio_server_to_the_pinned_corpus(self, tmp_path: Path) -> None:
        config = server_config(tmp_path / "bin" / "lovspor", tmp_path / "pin")

        server = config["mcpServers"]["lovverk"]
        assert server["command"] == str(tmp_path / "bin" / "lovspor")
        assert server["args"] == ["mcp", "--corpus-path", str(tmp_path / "pin")]

    def test_rejects_a_relative_server_command(self, tmp_path: Path) -> None:
        with pytest.raises(ToolSurfaceError, match="server command"):
            server_config(Path(".venv/bin/lovspor"), tmp_path / "pin")

    def test_rejects_a_relative_corpus_path(self, tmp_path: Path) -> None:
        with pytest.raises(ToolSurfaceError, match="corpus path"):
            server_config(tmp_path / "bin" / "lovspor", Path("../lovverk"))

    def test_json_pins_the_exact_bytes_on_the_argv(self, tmp_path: Path) -> None:
        """This string is passed to the CLI verbatim and is part of what a
        rerun has to reproduce, so key order, separators and non-ASCII
        escaping are pinned rather than merely round-tripped. The corpus
        path carries a Norwegian letter on purpose: an ASCII-only path
        cannot tell an escaping change from a no-op."""
        corpus = tmp_path / "lovverk-æøå"
        rendered = server_config_json(tmp_path / "bin" / "lovspor", corpus)

        expected = (
            '{"mcpServers":{"lovverk":{"args":["mcp","--corpus-path","'
            + str(corpus)
            + '"],"command":"'
            + str(tmp_path / "bin" / "lovspor")
            + '"}}}'
        )
        assert rendered == expected
        assert "æ" in rendered
        assert json.loads(rendered) == server_config(tmp_path / "bin" / "lovspor", corpus)


class TestToolConfig:
    def test_namespaces_tools_and_records_the_backend(self, corpus: Path) -> None:
        surface = tool_surface(corpus)

        config = tool_config(surface, "6ec7059d53d25ddae99d8a64bf5157a90c4c166c")

        assert config["transport"] == "native-mcp"
        assert config["tool_schema_sha256"] == surface.schema_sha256
        assert config["tools"] == allowed_tools(surface)
        assert config["tools"][0].startswith("mcp__lovverk__")
        assert "6ec7059d53d25ddae99d8a64bf5157a90c4c166c" in config["backend"]

    def test_every_served_tool_passes_the_run_metadata_schema(self, corpus: Path) -> None:
        """The gate refuses a declared tool that does not name the lovverk
        server. The surface this module produces is what a real run
        declares, so the producer has to satisfy the pattern that grades
        it — for every tool served, not just the first."""
        pattern = json.loads(
            (
                Path(__file__).resolve().parents[2]
                / "benchmarks"
                / "llhb"
                / "schema"
                / "run_metadata.schema.json"
            ).read_text(encoding="utf-8")
        )["properties"]["tool_config"]["properties"]["tools"]["items"]["pattern"]

        names = tool_config(tool_surface(corpus), "6" * 40)["tools"]

        assert names and all(re.match(pattern, name) for name in names)

    def test_the_frozen_surface_document_is_what_the_code_serves(self, tmp_path: Path) -> None:
        """tool-surface-v15.json is the expectation check_fairness compares a
        run's declaration against, so it must be the code's own account,
        re-derived here on every run. Two corpora with disjoint content are
        the witness that the surface comes from build_server, not from the
        documents. Sampling cannot rule out deliberately corpus-conditional
        tool registration — but it does not have to: a real run's declared
        tool_config is computed from the pinned corpus (run_arm.py), so a
        surface that diverged there would disagree with this anchor and fail
        the fairness gate. This test is the early warning; the gate is the
        enforcement. If this fails, the served surface changed: regenerating
        the document is an apparatus decision to make explicitly, not a
        fixture to patch.

        The hash is compared only on the apparatus interpreter: tool
        descriptions come from docstrings, and CPython 3.13 dedents
        docstrings at compile time, so each interpreter serves genuinely
        different description bytes. The names are interpreter-stable and
        checked everywhere; a run made on a different interpreter records
        a different hash and fails the fairness gate on its own. Which
        interpreter is the apparatus is this test's constant, asserted
        against the anchor on every interpreter — read from the anchor
        alone, an anchor edited to a version no CI leg runs would switch
        its own hash guard off.

        v1 -> v2 (2026-08-14): the ADR-0009 T0 serving notice changed the
        get_law/get_section descriptions, an explicit apparatus decision
        made after the LLHB v1 runs completed.

        v2 -> v3 (2026-08-18): get_eu_basis and search_eu_implementations
        now state that an empty result is recorded-absence, not evidence
        that no EU law is implemented — no forskrift in the corpus carries
        an eu_basis, so the old wording invited the model to conclude the
        opposite about 87% of the corpus. Tool NAMES are unchanged; two
        descriptions are, and descriptions are served surface. Taken before
        the ruling-#30 confirmatory run starts, so no run spans the change;
        ANALYSIS-PLAN-fable5-v1.md binds the treatment arm to "the committed
        apparatus document current at run time", which v3 now is.

        v3 -> v4 (2026-08-31): ADR-0011 recorded_at — get_section,
        search_body, validate_citation and verify_quote accept an optional
        transaction-time parameter; four input schemas and four
        descriptions change, tool NAMES do not. Taken before the
        prereserved claude-fable-5 confirmatory pair starts, so no run
        spans the change.

        v4 -> v5 (2026-09-02): ADR-0012 slice C — get_temporal_events is
        added, the first tool-NAME change since v1 (sixteen tools become
        seventeen). No existing tool's name, schema or description
        changes; the addition is the only delta. Taken with the slice C
        implementation itself, before any benchmark run that would
        straddle the surface change (ADR-0012 point 11).

        v5 -> v6 (2026-10-04): ADR-0016 slice S5 — get_law, get_section
        and search_laws serve the local-regulations dataset opt-in (a
        <authority_id>/<slug> or lf-/lk- address, dataset
        "lokale-forskrifter"). Three descriptions change for that, and the
        get_temporal_events description gains its gate-era outcome
        (UnattestedGateStateError), queued for this bump by owner decision
        2026-09-27 (#440); no tool name and no input or output schema
        changes, and existing calls answer byte-identically
        (test_mcp_existing_calls.py). Taken with the S5 implementation.

        v6 -> v7 (2026-10-07): ADR-0016 slice S7 — get_observation_history
        is added (seventeen tools become eighteen), and get_section's
        description says recorded_at now works for a local regulation
        (#569) instead of being refused. No existing tool's name or schema
        changes; existing calls answer byte-identically. Taken with the S7
        implementation.

        v7 -> v8 (2026-10-07): ADR-0016 slice S10b — search_laws gains
        ``authority`` (a KLASS code, only with dataset="lokale-forskrifter")
        and corpus_status gains ``dataset`` (only "lokale-forskrifter", which
        adds local counts per authority); both descriptions change. No tool
        name changes; with the new parameters omitted existing calls answer
        byte-identically. Taken with the S10b implementation.

        v8 -> v9 (2026-10-08): issue #570 — every input schema gains
        ``additionalProperties: false``, and the server refuses at call time
        any call its listed schema does not admit (unknown tool, undeclared
        argument, wrong JSON type, null where none is allowed, missing
        required argument; lovspor.mcp_contract). No tool name, description
        or output schema changes; supported calls answer byte-identically.
        The call-time refusal is behaviour the hash cannot see, so the bump
        is taken between runs.

        v9 -> v10 (2026-12-10): issue #1238 — the search_body and
        corpus_status descriptions stop saying the corpus holds no municipal
        regulations and name the opt-in, observed, unasserted local dataset
        instead. No tool name or schema changes; taken between runs.

        v10 -> v11 (2026-12-13): issue #1311 — list_forarbeider,
        get_forarbeider and search_forarbeider are added (eighteen tools
        become twenty-one); they serve the forarbeider published into
        lovverk's forarbeider/ folder. No existing tool's name, schema or
        description changes; existing calls answer byte-identically. Taken
        with the implementation, between runs.

        v11 -> v12 (2026-12-14): issue #1311 — get_forarbeider returns
        ``historical_label``, the published historical label line, also with
        a ``part``, whose slice starts after the document-level notices; its
        description names the field. No tool name or input schema changes;
        taken between runs.

        v12 -> v13 (2026-12-14): Connectors Directory submission — every
        tool gains a ``title`` and ToolAnnotations (read-only, non-destructive,
        idempotent; openWorldHint true for semantic_search alone, which calls
        the embeddings API). No tool name, description or schema changes;
        taken between runs.

        v13 -> v14 (2026-12-17): issue #1363 — list_forarbeider,
        get_forarbeider and search_forarbeider each state the document's
        status label as ``historical_label`` before its text, a ``part``'s
        body opens with it, and the three descriptions tell the client to
        repeat it. No tool name or input schema changes; taken between runs.

        v14 -> v15 (2026-12-19): issue #1373 — the forarbeider tools serve
        a second family, Innst. L from data.stortinget.no. The notice and the
        three descriptions name both families and the document_type values,
        an Innst. L's status_notice, adoption, source_terms and
        stortinget_page_url, and the snippet rule. No tool name or input
        schema changes; taken between runs.

        v1 through v14 stay committed untouched so the runs that recorded
        their hashes remain verifiable (check_fairness --surface-path);
        this test guards the CURRENT apparatus, which v15 describes."""
        committed = json.loads(
            (
                Path(__file__).resolve().parents[2]
                / "benchmarks"
                / "llhb"
                / "runner"
                / "tool-surface-v15.json"
            ).read_text(encoding="utf-8")
        )
        corpora = (
            ("first", CORPUS_DOCS),
            ("second", {"annenloven": ("Annen loven", "### § 2. Virkeområde\n\nAnnet innhold.\n")}),
        )
        apparatus_interpreter = f"{sys.version_info[0]}.{sys.version_info[1]}" == APPARATUS_PYTHON

        assert committed["python"] == APPARATUS_PYTHON
        assert committed["server"] == mcp_surface.SERVER_NAME
        for name, docs in corpora:
            root = tmp_path / name
            build_corpus(root, docs)
            surface = tool_surface(root)
            assert committed["tools"] == allowed_tools(surface), name
            if apparatus_interpreter:
                assert committed["tool_schema_sha256"] == surface.schema_sha256, name

    def test_the_backend_names_the_commit_not_the_machine(self, corpus: Path) -> None:
        """Published metadata identifies the corpus by commit. A checkout
        path identifies whoever ran it, and leaks their filesystem."""
        config = tool_config(tool_surface(corpus), "6" * 40)

        assert str(corpus) not in config["backend"]
        assert str(Path.home()) not in config["backend"]
