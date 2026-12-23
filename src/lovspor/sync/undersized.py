"""Find documents with fewer vectors than sections, and flag them for the next sync."""

from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from lovspor.embeddings.inputs import build_embedding_inputs
from lovspor.embeddings.sections import strip_frontmatter
from lovspor.embeddings.store import read_embeddings
from lovspor.identity import replace_manifest
from lovspor.settings import Settings
from lovspor.storage.manifest import Manifest, read_manifest
from lovspor.sync.document_io import embeddings_path
from lovspor.sync.git_commit import add as git_add
from lovspor.sync.git_commit import commit as git_commit_msg

_MANIFEST_FILENAME = "manifest.json"


def _expected_section_id_counts(body: str) -> Counter[str]:
    """Section-id multiset the embedder writes for ``body`` — one entry per
    chunk, derived through the ONE canonical input path (ADR-0006 §2) so this
    heuristic can never disagree with what the writer actually embeds.

    A section longer than the model's input window is embedded as several
    vectors under one id, and an act may legitimately repeat an id. So a plain
    section count cannot tell an over-chunked doc (more vectors than sections)
    from one genuinely missing a section; a per-id count can.
    """
    return Counter(item.section_id for item in build_embedding_inputs(body))


def _stored_section_id_counts(embed_path: Path) -> Counter[str]:
    """Section-id multiset stored in a ``.bin`` (empty if absent or corrupt).

    A sidecar the reader rejects counts as empty so the caller rebuilds it
    rather than trusting a file it cannot parse.
    """
    if not embed_path.exists():
        return Counter()
    try:
        stored = read_embeddings(embed_path).sections
    except ValueError:
        return Counter()
    return Counter(section_id for section_id, _vector in stored)


def _find_undersized_embeddings(repo: Path, prior: Manifest) -> set[str]:
    """``doc_id``s of current docs missing a vector for some section the
    current parser finds.

    The staleness signal ``embedding_hash`` cannot give: a flat ``## §`` act
    embedded before the parser fix has ``embedding_hash == xml_hash`` and a
    present-but-empty ``.bin``, so ``_embedding_is_stale`` reports it fresh.
    Comparing the per-section-id vector multiset catches exactly those, while
    a section legitimately split into several chunks (more vectors than
    sections) is left alone — a plain count comparison flagged it forever.
    """
    undersized: set[str] = set()
    for doc_id, record in prior.documents.items():
        if record.status != "current" or record.slug is None:
            continue
        markdown_path = repo / record.markdown_path
        if not markdown_path.exists():
            continue
        body = strip_frontmatter(markdown_path.read_text(encoding="utf-8"))
        embed_path = embeddings_path(repo, record.source_dataset, record.slug)
        if _expected_section_id_counts(body) - _stored_section_id_counts(embed_path):
            undersized.add(doc_id)
    return undersized


def mark_undersized_embeddings_stale(settings: Settings) -> int:
    """Flag current docs whose embeddings under-count their sections so the next
    ``sync``'s Sprint 9 backfill re-embeds them; return how many were flagged.

    One-time repair for corpora embedded before a section-parser fix (flat
    ``## §`` acts produced zero vectors). Clears each flagged record's
    ``embedding_hash`` and commits the manifest — committing keeps the tree
    clean so the follow-up ``sync``, which aborts on a dirty tree, can run.
    """
    repo = settings.lovverk_repo_path
    manifest_path = repo / _MANIFEST_FILENAME
    if not manifest_path.exists():
        return 0
    prior = read_manifest(manifest_path)
    flagged = _find_undersized_embeddings(repo, prior)
    if not flagged:
        return 0
    new_records = dict(prior.documents)
    for doc_id in flagged:
        new_records[doc_id] = new_records[doc_id].model_copy(update={"embedding_hash": None})
    replace_manifest(Manifest(generated_at=datetime.now(UTC), documents=new_records), manifest_path)
    git_add(repo, [manifest_path])
    git_commit_msg(repo, f"migration: flag {len(flagged)} under-embedded documents for re-embed")
    return len(flagged)
