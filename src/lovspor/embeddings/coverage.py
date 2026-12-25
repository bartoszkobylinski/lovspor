"""What a semantic search does not cover, said in the answer itself.

A search that quietly covers less of the corpus than the caller believes is the
failure the embedding identity exists to prevent, and a stderr line inside a
stdio subprocess is not a signal any MCP client sees.
"""

from collections.abc import Mapping, Set

from lovspor.storage.manifest import Manifest

# Each reason carries its own remedy. A blanket "run sync" would be wrong for
# the unknown-space case, which sync deliberately leaves alone, and pointing an
# operator at an action that cannot fix the state is worse than saying nothing.
_REASONS = {
    "missing": (
        "have no embedding sidecar yet — 'lovspor sync' with the configured provider embeds them"
    ),
    "unknown_dataset": (
        "belong to a dataset this build does not recognise — the corpus may have "
        "been written by a newer lovspor; upgrade it"
    ),
    "unsafe_path": "resolve to a path outside the corpus and were not read",
    "unknown_space": (
        "have no recorded embedding space — written keyless or by an embedder "
        "that declared no identity; a keyed 'lovspor sync' stamps the ones "
        "whose content is stale, and deliberately leaves up-to-date records "
        "excluded (absent identity alone is never staleness)"
    ),
    "different_space": (
        "were built by a different embedding model — 'lovspor sync' with the "
        "configured provider re-embeds them"
    ),
    "corrupt": "could not be read — 'lovspor sync' regenerates them",
    "wrong_dimension": ("have a different vector dimension — 'lovspor sync' regenerates them"),
}


def coverage_notice(
    excluded: Mapping[str, int], manifest: Manifest, indexed: Set[str]
) -> str | None:
    """Documents left out of the index or ranked by an earlier text; ``None`` when none are."""
    return " ".join(_left_out(excluded) + _earlier_text(manifest, indexed)) or None


def _left_out(excluded: Mapping[str, int]) -> list[str]:
    parts = [
        f"{count} document(s) {_REASONS[reason]}"
        for reason, count in sorted(excluded.items())
        if reason in _REASONS
    ]
    if not excluded:
        return []
    return [
        "coverage is incomplete — these results do not cover the whole corpus: "
        + "; ".join(parts)
        + "."
    ]


def _earlier_text(manifest: Manifest, indexed: Set[str]) -> list[str]:
    """Their law was published on a night the vectors could not be bought."""
    count = sum(
        record.status == "current"
        and record.slug in indexed
        and record.embedding_hash != record.xml_hash
        for record in manifest.documents.values()
    )
    if not count:
        return []
    return [
        f"{count} document(s) are ranked by vectors of an earlier text: a provision changed "
        "since then can be missing here or ranked by its old wording. get_section and "
        "search_body read the current text."
    ]
