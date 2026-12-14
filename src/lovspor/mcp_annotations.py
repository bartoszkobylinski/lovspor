"""The title and behaviour hints every served tool carries (MCP ``ToolAnnotations``).

Anthropic's Connectors Directory requires that every tool include a ``title``
and the applicable ``readOnlyHint`` or ``destructiveHint``; a client may let a
read-only tool run without asking the user each time. Every lovverk tool reads
the corpus and nothing else: none writes to the corpus, the caller's account or
any other system the caller can see, so all are read-only, non-destructive and
idempotent. The hosted server's own bookkeeping (quota counters, usage counts)
is the server's, not an effect of the tool on the caller's environment.

``openWorldHint`` is true for ``semantic_search`` alone: it sends the query
text to the OpenAI embeddings API, an external service, before it ranks the
corpus. Its answers still come only from the corpus; the hint says that the
call leaves the server. Every other tool's domain is the closed corpus.

A sibling module rather than a section of ``mcp.py``: mutation testing of
``mcp.py`` does not fit a PR budget (issue #102). A tool registered without a
title here is refused when the server is built, so no tool reaches a client
unannotated.
"""

from collections.abc import Mapping

from mcp.types import ToolAnnotations

from lovspor.errors import ConfigError

TOOL_TITLES: Mapping[str, str] = {
    "get_law": "Get law text",
    "get_section": "Get section",
    "list_sections": "List sections",
    "get_law_history": "Get law change history",
    "get_temporal_events": "Get temporal events",
    "get_law_at": "Get law text at a date",
    "list_law_versions": "List law versions",
    "diff_law_versions": "Compare law versions",
    "list_recent_changes": "List recent changes",
    "search_body": "Search law text",
    "semantic_search": "Semantic search",
    "validate_citation": "Validate citation",
    "verify_quote": "Verify quote",
    "get_eu_basis": "Get EU/EEA basis",
    "search_eu_implementations": "Find implementations of an EU act",
    "search_laws": "Search laws by title",
    "corpus_status": "Get corpus status",
    "get_observation_history": "Get local regulation observation history",
    "list_forarbeider": "List preparatory works (forarbeider)",
    "get_forarbeider": "Get preparatory work (forarbeid)",
    "search_forarbeider": "Search preparatory works (forarbeider)",
}
"""The human-readable title of each served tool, by tool name."""

OPEN_WORLD_TOOLS = frozenset({"semantic_search"})
"""Tools whose call reaches a service outside the server: the embeddings API."""


def tool_annotations(name: str) -> ToolAnnotations:
    """The annotations the tool ``name`` is served with.

    Raises ``ConfigError`` for a tool with no title here: a new tool is
    annotated when it is added, never served without its hints.
    """
    title = TOOL_TITLES.get(name)
    if title is None:
        raise ConfigError(f"MCP tool {name!r} has no title in lovspor.mcp_annotations")
    return ToolAnnotations(
        title=title,
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=name in OPEN_WORLD_TOOLS,
    )
