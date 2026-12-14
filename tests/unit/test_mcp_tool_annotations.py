"""Every served tool carries the annotations the Connectors Directory requires.

Anthropic's directory submission requires that "every tool includes a
``title`` and the applicable ``readOnlyHint`` or ``destructiveHint``"; the
portal flags a tool without them. These tests read the tools as a client lists
them, from the real ``build_server``, for stdio and for the hosted server, so a
tool registered tomorrow without annotations fails here.
"""

import asyncio
from pathlib import Path

import pytest
from mcp.types import Tool

import lovspor.mcp_annotations as annotations_module
from lovspor.errors import LovsporError
from lovspor.mcp import HttpConfig, build_server
from lovspor.mcp_annotations import OPEN_WORLD_TOOLS, TOOL_TITLES, tool_annotations
from tests.unit.local_dataset_fixtures import build_central


@pytest.fixture(params=["stdio", "hosted"])
def listed(request: pytest.FixtureRequest, tmp_path: Path) -> list[Tool]:
    build_central(tmp_path)
    http = HttpConfig() if request.param == "hosted" else None
    return asyncio.run(build_server(tmp_path, http=http).list_tools())


def test_every_tool_has_a_title_and_a_safety_hint(listed: list[Tool]) -> None:
    missing = [
        tool.name
        for tool in listed
        if not tool.title
        or tool.annotations is None
        or not tool.annotations.title
        or (tool.annotations.readOnlyHint is None and tool.annotations.destructiveHint is None)
    ]
    assert missing == []


def test_every_tool_is_read_only_and_non_destructive(listed: list[Tool]) -> None:
    hints = {
        tool.name: (
            tool.annotations and tool.annotations.readOnlyHint,
            tool.annotations and tool.annotations.destructiveHint,
            tool.annotations and tool.annotations.idempotentHint,
        )
        for tool in listed
    }
    assert hints == dict.fromkeys(hints, (True, False, True))


def test_only_semantic_search_reaches_outside_the_corpus(listed: list[Tool]) -> None:
    open_world = {
        tool.name for tool in listed if tool.annotations and tool.annotations.openWorldHint
    }
    closed = {
        tool.name for tool in listed if tool.annotations and tool.annotations.openWorldHint is False
    }
    assert open_world == {"semantic_search"} == OPEN_WORLD_TOOLS
    assert closed == {tool.name for tool in listed} - open_world


def test_the_listed_title_is_the_registered_one(listed: list[Tool]) -> None:
    titles = {
        tool.name: (tool.title, tool.annotations and tool.annotations.title) for tool in listed
    }
    assert titles == {name: (title, title) for name, title in TOOL_TITLES.items()}


def test_a_tool_without_a_title_is_refused_at_registration() -> None:
    with pytest.raises(LovsporError, match="no_such_tool"):
        tool_annotations("no_such_tool")


@pytest.mark.parametrize("hosted", [False, True])
def test_build_server_refuses_a_registered_tool_without_a_title(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, hosted: bool
) -> None:
    build_central(tmp_path)
    titles = dict(TOOL_TITLES)
    del titles["get_law"]
    monkeypatch.setattr(annotations_module, "TOOL_TITLES", titles)

    with pytest.raises(LovsporError, match="get_law.*no title"):
        build_server(tmp_path, http=HttpConfig() if hosted else None)
