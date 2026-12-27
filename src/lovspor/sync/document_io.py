"""Thin helpers composing renderer + frontmatter + filesystem IO.

Each function here is a single composed step in the per-document sync
loop. The orchestrator ties them together; keeping them separate makes
the pipeline easy to test in isolation.
"""

import logging
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from lovspor.atomic_io import atomic_write_text
from lovspor.corpus_readme import README_NAME, ReadmeOutcome, refresh_readme
from lovspor.identity.registry import update_slug_registry
from lovspor.rendering.document import (
    FrontmatterContext,
    build_frontmatter,
)
from lovspor.rendering.frontmatter import serialize_frontmatter
from lovspor.rendering.markdown_renderer import render_markdown
from lovspor.storage.manifest import Manifest

logger = logging.getLogger(__name__)


class _IndexFrontMatter(BaseModel):
    """Minimal NLOD 2.0 attribution front matter for a dataset ``INDEX.md``.

    The corpus contract requires every output Markdown file to carry NLOD
    attribution. No timestamp field, so regeneration stays byte-identical.
    """

    model_config = ConfigDict(frozen=True)

    type: str = "index"
    dataset: str
    source_provider: str = "Lovdata"
    source_license: str = "NLOD 2.0"


_DATASET_TO_TYPE = {
    "gjeldende-lover": "lov",
    "gjeldende-sentrale-forskrifter": "forskrift",
}
_DATASET_TO_SUBDIR = {
    "gjeldende-lover": "lover",
    "gjeldende-sentrale-forskrifter": "forskrifter",
}
_DATASET_TO_LABEL = {
    "gjeldende-lover": "Lover",
    "gjeldende-sentrale-forskrifter": "Sentrale forskrifter",
}
INDEX_FILENAME = "INDEX.md"


def doc_type_for_dataset(source_dataset: str) -> str:
    """Return the document type label ('lov' | 'forskrift') for a dataset."""
    try:
        return _DATASET_TO_TYPE[source_dataset]
    except KeyError as exc:
        raise ValueError(
            f"unknown source_dataset: {source_dataset!r}",
        ) from exc


def dataset_dir(corpus_root: Path, source_dataset: str) -> Path:
    """Return the dataset's on-disk subdirectory (``corpus/lover``,
    ``corpus/forskrifter``). Used by callers that need to write
    siblings of the per-act files (history/, INDEX.md)."""
    try:
        subdir = _DATASET_TO_SUBDIR[source_dataset]
    except KeyError as exc:
        raise ValueError(
            f"unknown source_dataset: {source_dataset!r}",
        ) from exc
    return corpus_root / subdir


def document_path(
    corpus_root: Path,
    source_dataset: str,
    slug: str,
) -> Path:
    """Resolve the on-disk Markdown path for a document in the corpus.

    The basename is the document's ``slug`` (human-readable kortform of
    the law, e.g. ``skatteloven``). The Lovdata stable identifier
    (e.g. ``nl-19990326-014``) lives in the manifest and the rendered
    file's frontmatter, not the filename.
    """
    try:
        subdir = _DATASET_TO_SUBDIR[source_dataset]
    except KeyError as exc:
        raise ValueError(
            f"unknown source_dataset: {source_dataset!r}",
        ) from exc
    return corpus_root / subdir / f"{slug}.md"


def embeddings_path(corpus_root: Path, source_dataset: str, slug: str) -> Path:
    """Resolve the on-disk ``.bin`` sidecar path for a document's embeddings."""
    return dataset_dir(corpus_root, source_dataset) / "embeddings" / f"{slug}.bin"


class SourceDocument(Protocol):
    """One document of a night's source, under the slug the run gives it."""

    @property
    def doc_id(self) -> str: ...
    @property
    def slug(self) -> str: ...
    @property
    def source_dataset(self) -> str: ...
    @property
    def xml_bytes(self) -> bytes: ...
    @property
    def xml_hash(self) -> str: ...


def frontmatter_context(document: SourceDocument, retrieved_at: datetime) -> FrontmatterContext:
    """What the published header says of ``document`` that its XML cannot supply."""
    return FrontmatterContext(
        doc_id=document.doc_id,
        slug=document.slug,
        doc_type=doc_type_for_dataset(document.source_dataset),
        xml_hash=document.xml_hash,
        source_dataset=document.source_dataset,
        retrieved_at=retrieved_at,
    )


def render_full_document(
    xml_bytes: bytes,
    context: FrontmatterContext,
) -> str:
    """Render the full Markdown file content: frontmatter + body.

    Deterministic end-to-end: same (xml_bytes, context) -> byte-identical
    string out.
    """
    frontmatter = build_frontmatter(xml_bytes, context)
    fm_text = serialize_frontmatter(frontmatter)
    body = render_markdown(xml_bytes)
    return fm_text + "\n" + body


def write_document(path: Path, content: str) -> None:
    """Write ``content`` to ``path`` as UTF-8 atomically, creating parent dirs."""
    atomic_write_text(path, content)


def delete_document(path: Path) -> None:
    """Remove a document file if it exists. No-op if absent."""
    path.unlink(missing_ok=True)


def generate_index(
    corpus_root: Path,
    source_dataset: str,
    manifest: Manifest,
) -> Path:
    """Write a sorted human-readable INDEX.md for the dataset's subdirectory.

    Lists every record in ``manifest`` whose ``source_dataset`` matches and
    whose status is ``current`` (tombstones excluded). Output is sorted
    alphabetically by slug for deterministic byte-identical regeneration:
    same manifest input -> same INDEX output regardless of dict iteration
    order.
    """
    try:
        subdir = _DATASET_TO_SUBDIR[source_dataset]
        label = _DATASET_TO_LABEL[source_dataset]
    except KeyError as exc:
        raise ValueError(
            f"unknown source_dataset: {source_dataset!r}",
        ) from exc
    index_path = corpus_root / subdir / INDEX_FILENAME
    matching = sorted(
        (
            rec
            for rec in manifest.documents.values()
            if rec.source_dataset == source_dataset and rec.status == "current"
        ),
        key=lambda r: r.slug or r.markdown_path,
    )
    lines = [
        f"# {label}",
        "",
        f"_{len(matching)} current documents_",
        "",
    ]
    for rec in matching:
        slug = rec.slug or Path(rec.markdown_path).stem
        title = rec.title or "(no title)"
        lines.append(f"- [{slug}]({slug}.md) — {title}")
    lines.append("")
    front = serialize_frontmatter(_IndexFrontMatter(dataset=source_dataset))
    write_document(index_path, front + "\n" + "\n".join(lines))
    return index_path


def write_derived_views(
    corpus_root: Path,
    manifest: Manifest,
    datasets: Sequence[str],
) -> list[Path]:
    """Every dataset's INDEX.md, the README's corpus-status block and the slug
    registry; the paths to stage.

    The README block is read from the manifests on disk, so ``manifest`` must
    already be written. The README is staged only when its block changed; a
    README whose markers are broken is left alone and logged, because a
    hand-edit gone wrong in a derived view must not stop the corpus sync.

    ``slugs.json`` is not a view but append-only state; it rides here because
    every sync commit that writes the manifest stages these paths. An existing
    registry is extended with the manifest's new slugs, and a current record on
    a slug another document owns raises ``SlugOwnershipError`` before the
    commit (#871, guard 5b). A corpus without a registry gets none.
    """
    paths = [generate_index(corpus_root, dataset, manifest) for dataset in datasets]
    paths.extend(update_slug_registry(corpus_root, manifest))
    outcome = refresh_readme(corpus_root)
    if outcome is ReadmeOutcome.MALFORMED:
        logger.warning("%s: corpus-status markers are broken; left unchanged", README_NAME)
    if outcome is ReadmeOutcome.WRITTEN:
        paths.append(corpus_root / README_NAME)
    return paths
