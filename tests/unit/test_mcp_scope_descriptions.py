"""The served descriptions explain the opt-in local corpus (#1238)."""

import asyncio
from pathlib import Path

from lovspor.mcp import build_server
from tests.unit.local_dataset_fixtures import build_central


def test_served_scope_descriptions_describe_local_coverage(tmp_path: Path) -> None:
    build_central(tmp_path)
    tools = asyncio.run(build_server(tmp_path).list_tools())
    descriptions = {tool.name: " ".join((tool.description or "").split()) for tool in tools}

    search = descriptions["search_body"]
    assert "This tool scans acts and central regulations only" in search
    assert 'search_laws(dataset="lokale-forskrifter")' in search
    assert "incomplete, not asserted to be in force" in search
    assert "An empty result does not mean the rule does not exist" in search
    for excluded in ("rundskriv", "Trygderetten", "forarbeider"):
        assert excluded in search

    status = descriptions["corpus_status"]
    assert "scope" in status
    assert "default central corpus" in status
    assert "opt-in local dataset" in status
    assert "observed on the authorities' websites" in status
    assert "not asserted to be in force" in status
    assert "coverage is not completeness" in status
    assert "An empty result is not evidence that no binding rule exists" in status
