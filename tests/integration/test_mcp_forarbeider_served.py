"""#1311: a lovverk checkout with a published forarbeid, served by the real MCP server.

The file is written where and as ``lovspor ops forarbeider-publish`` writes it
(``document_path``, ``write_document``, the simple path's ``render``) and
committed by the operator, beside a central corpus. The stdio and the hosted
server read the checkout as a ``git pull`` leaves it; neither needs anything
but the folder. The central tools answer exactly as they do without it.
"""

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from mcp.server.fastmcp import FastMCP

from lovspor.forarbeider.simple_publish_commands import document_path, write_document
from lovspor.mcp import HttpConfig, build_server
from tests.unit.forarbeider_mcp_fixtures import FIRST, published
from tests.unit.local_dataset_fixtures import build_central, wire

CENTRAL_CALLS: tuple[tuple[str, dict[str, Any]], ...] = (
    ("search_laws", {"query": "lov"}),
    ("search_body", {"query": "lov"}),
    ("list_recent_changes", {}),
)


def _git(root: Path, *args: str) -> None:
    command = ["git", "-c", "user.name=Operator", "-c", "user.email=op@example.invalid", *args]
    subprocess.run(command, cwd=root, check=True, capture_output=True)


def _checkout(root: Path, *, with_forarbeid: bool) -> Path:
    build_central(root)
    if with_forarbeid:
        write_document(root / document_path(FIRST), published(document_id=FIRST))
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "corpus")
    return root


def _answer(server: FastMCP, name: str, arguments: dict[str, Any]) -> Any:
    result = wire(server, name, arguments)
    assert "error" not in result, result
    return json.loads(result["content"][0]["text"])


@pytest.mark.parametrize("hosted", [False, True])
def test_a_published_forarbeid_is_listed_read_and_found(tmp_path: Path, hosted: bool) -> None:
    root = _checkout(tmp_path / "lovverk", with_forarbeid=True)
    http = HttpConfig(host="127.0.0.1", port=9999) if hosted else None
    server = build_server(root, http=http)
    listing = _answer(server, "list_forarbeider", {})
    assert [row["document_id"] for row in listing["documents"]] == [FIRST]
    served = _answer(server, "get_forarbeider", {"document_id": FIRST, "part": 1})
    assert served["basis"] == served["front_matter"]["basis"] == "åndsverkloven § 14"
    assert served["front_matter"]["source_license"] is None
    assert "Tekst i kapittel 1." in served["body"]
    found = _answer(server, "search_forarbeider", {"query": "kapittel 3"})
    assert [hit["part"] for hit in found["results"]] == [3]
    assert "NLOD" not in json.dumps([listing, served, found])


def test_today_s_corpus_without_the_folder_degrades_to_empty(tmp_path: Path) -> None:
    server = build_server(_checkout(tmp_path / "lovverk", with_forarbeid=False))
    assert _answer(server, "list_forarbeider", {})["documents"] == []
    assert _answer(server, "search_forarbeider", {"query": "lov"})["results"] == []
    missing = wire(server, "get_forarbeider", {"document_id": FIRST})
    assert "no forarbeid is published" in missing["error"]


def test_the_central_tools_answer_as_without_the_folder(tmp_path: Path) -> None:
    plain = build_server(_checkout(tmp_path / "plain", with_forarbeid=False))
    with_it = build_server(_checkout(tmp_path / "with", with_forarbeid=True))
    for name, arguments in CENTRAL_CALLS:
        assert wire(with_it, name, arguments) == wire(plain, name, arguments), name
