"""One pinned corpus commit in, one site tree out (ADR-0013 Decisions 3, 8).

The emitter reads everything through :class:`CorpusSnapshot` at an
explicit commit — never the working tree — and writes a complete site
directory: document and provision pages, their JSON twins, and
``site-manifest.json`` carrying the snapshot-closure proof plus the
machine-readable exclusion list for duplicate-pid documents. No
wall-clock value is written anywhere; the timestamp role is played by
the pinned commit's committer time.
"""

import hashlib
import shutil
import subprocess
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from functools import partial
from pathlib import Path

import lovspor
from lovspor.publish.browse import BROWSE_ROUTES, browse_index_html
from lovspor.publish.companion import (
    SCHEMA_VERSION,
    companion_json_bytes,
    document_companion,
    provision_companion,
)
from lovspor.publish.coverage import coverage_block
from lovspor.publish.html import LinkResolver
from lovspor.publish.inventory import (
    DocumentPlan,
    PublishError,
    PublishInventory,
    body_lines,
    build_inventory,
    normalise_pid,
)
from lovspor.publish.pages import (
    COMPANION_NAME,
    PageProvenance,
    document_page_html,
    document_url,
    provision_page_html,
    provision_url,
    section_slices,
)
from lovspor.publish.redirects import build_redirect_map, caddy_snippet, redirect_map_json
from lovspor.publish.sitemaps import SourceRevision, robots_txt, sitemap_files
from lovspor.publish.tree import Tree
from lovspor.site.fingerprint import Known
from lovspor.snapshot import BatchReader, CorpusSnapshot, StateIntegrityError


@contextmanager
def _unreadable_corpus_refused() -> Iterator[None]:
    """A corpus git cannot read is a refusal like any other: named, and the build removed."""
    try:
        yield
    except (StateIntegrityError, subprocess.CalledProcessError) as error:
        raise PublishError(f"the corpus cannot be read whole: {error}") from error


@_unreadable_corpus_refused()
def emit_site(corpus: Path, sha: str, out: Path, live: Path | None = None) -> dict[str, Known]:
    """Build the whole site for the corpus state at ``sha`` into ``out``.

    Files that ``live``, the served tree of the live release, holds with the same bytes
    are linked to it. Returns the SHA-256 of every file as it was made, by its name.
    """
    tree = Tree(out, live)
    snapshot = CorpusSnapshot(corpus, sha)
    with snapshot.batch() as files:
        inventory = build_inventory(snapshot.manifest, files.read_text)
        revisions = _source_revisions(corpus, sha)
        redirect_map = build_redirect_map(corpus, sha, inventory, snapshot.manifest)
        resolve = _resolver(inventory)
        _clear_previous_build(out)
        for plan in inventory.documents:
            _emit_document(plan, (files, revisions), tree, resolve)
    _emit_listings(tree, inventory, revisions)
    tree.write("robots.txt", robots_txt())
    tree.write("redirect-map.json", redirect_map_json(redirect_map))
    tree.write("redirects.caddy", caddy_snippet(redirect_map))
    tree.write(
        "site-manifest.json",
        _site_manifest_bytes(corpus, sha, inventory, coverage_block(corpus, sha, snapshot)),
    )
    return tree.digests


def _emit_listings(
    tree: Tree, inventory: PublishInventory, revisions: dict[str, SourceRevision]
) -> None:
    for route in BROWSE_ROUTES:
        tree.write(f"{route}/index.html", browse_index_html(route, inventory).encode("utf-8"))
    for name, data in sitemap_files(inventory, revisions).items():
        tree.write(name, data)


def _emit_document(
    plan: DocumentPlan,
    context: tuple[BatchReader, dict[str, SourceRevision]],
    tree: Tree,
    resolve: LinkResolver,
) -> None:
    files, revisions = context
    body = files.read_text(plan.markdown_path)
    if body is None:
        raise StateIntegrityError(f"{plan.markdown_path} is in the inventory, not in the commit")
    lines = body_lines(body)
    provenance = _provenance_of(plan, revisions)
    html = document_page_html(plan, lines, provenance, resolve)
    _write_page(
        tree,
        f"{plan.route}/{plan.slug}",
        html,
        partial(document_companion, plan, "\n".join(lines), provenance),
    )
    if not plan.duplicate_pids:
        _emit_provisions(plan, (lines, provenance), tree, resolve)


def _emit_provisions(
    plan: DocumentPlan,
    context: tuple[list[str], PageProvenance],
    tree: Tree,
    resolve: LinkResolver,
) -> None:
    lines, provenance = context
    slices = section_slices(lines)
    for provision in plan.provisions:
        section = slices[provision.pid]
        html = provision_page_html(plan, provision, provenance, section, resolve)
        _write_page(
            tree,
            f"{plan.route}/{plan.slug}/paragraf/{provision.pid}",
            html,
            partial(
                provision_companion,
                (plan, provision),
                "\n".join(section),
                provenance,
            ),
        )


def _write_page(
    tree: Tree,
    directory: str,
    html: str,
    companion: Callable[[str], dict[str, object]],
) -> None:
    """Write ``index.html`` and its twin; the twin gets the HTML's digest."""
    html_bytes = html.encode("utf-8")
    digest = hashlib.sha256(html_bytes).hexdigest()
    tree.write(f"{directory}/index.html", html_bytes)
    tree.write(f"{directory}/{COMPANION_NAME}", companion_json_bytes(companion(digest)))


def _provenance_of(
    plan: DocumentPlan,
    revisions: dict[str, SourceRevision],
) -> PageProvenance:
    return PageProvenance(
        source_revision=revisions[plan.markdown_path].sha,
        xml_hash=plan.xml_hash,
        renderer_version=plan.renderer_version,
    )


def _resolver(inventory: PublishInventory) -> LinkResolver:
    """Map body link targets to emitted canonical paths.

    ``lov/<id>`` and ``forskrift/<id>`` refs resolve by the target's
    ``ref_id``; a ``/§N`` deep part resolves to the provision page when
    the target emits one, else to the target's document page. Everything
    unresolvable returns ``None`` and renders as text.
    """
    by_ref = {plan.ref_id: plan for plan in inventory.documents}

    def resolve(target: str) -> str | None:
        parts = target.split("/")
        plan = by_ref.get("/".join(parts[:2]))
        if plan is None:
            return None
        rest = parts[2:]
        if not rest:
            return document_url(plan)
        return _deep_url(plan, rest[0])

    return resolve


def _deep_url(plan: DocumentPlan, deep: str) -> str:
    """A ``§N`` deep part → provision page when emitted, else the document."""
    if deep.startswith("§") and not plan.duplicate_pids:
        pid = normalise_pid(deep[1:])
        if any(provision.pid == pid for provision in plan.provisions):
            return provision_url(plan, pid)
    return document_url(plan)


def _source_revisions(corpus: Path, sha: str) -> dict[str, SourceRevision]:
    """``path -> its last commit (sha + committer time)`` in one log walk.

    The committer time feeds sitemap ``lastmod`` and is normalised
    through datetime for the same cross-machine reason as
    :func:`_committer_time`.
    """
    # core.quotePath=false: without it git octal-escapes non-ASCII paths
    # (lover/forbud-paa-vimpel-føring.md) and the manifest lookup misses.
    result = subprocess.run(  # noqa: S603
        [  # noqa: S607
            "git",
            "-c",
            "core.quotePath=false",
            "log",
            "--format=%x00%H %cI",
            "--name-only",
            sha,
        ],
        cwd=corpus,
        capture_output=True,
        text=True,
        check=True,
    )
    return _parse_revision_log(result.stdout)


def _parse_revision_log(stdout: str) -> dict[str, SourceRevision]:
    """Newest-first walk: the first commit naming a path is its last."""
    revisions: dict[str, SourceRevision] = {}
    current: SourceRevision | None = None
    for line in stdout.splitlines():
        if line.startswith("\x00"):
            commit_sha, _, iso = line[1:].partition(" ")
            committed = datetime.fromisoformat(iso).isoformat()
            current = SourceRevision(sha=commit_sha, committed_at=committed)
        elif line and current is not None:
            revisions.setdefault(line, current)
    return revisions


def _site_manifest_bytes(
    corpus: Path, sha: str, inventory: PublishInventory, coverage: dict[str, object]
) -> bytes:
    manifest = {
        "corpus_commit": sha,
        "corpus_commit_time": _committer_time(corpus, sha),
        "engine_version": lovspor.__version__,
        "site_schema_version": SCHEMA_VERSION,
        "documents": len(inventory.documents),
        "exclusions": [
            {
                "doc_id": plan.doc_id,
                "slug": plan.slug,
                "duplicate_pids": plan.duplicate_pids,
            }
            for plan in inventory.documents
            if plan.duplicate_pids
        ],
        "coverage": coverage,
    }
    return companion_json_bytes(manifest)


def _clear_previous_build(out: Path) -> None:
    """Drop the corpus namespaces of any earlier build in ``out``.

    A rebuild must not leave artifacts of documents the new snapshot no
    longer publishes — a stale page would serve retired content as
    current. Only this generator's own namespaces are touched.
    """
    for name in ("lov", "forskrift"):
        target = out / name
        if target.exists():
            shutil.rmtree(target)
    sitemaps = out / "sitemaps"
    if sitemaps.exists():
        shutil.rmtree(sitemaps)
    for artifact in (
        "site-manifest.json",
        "sitemap.xml",
        "robots.txt",
        "redirect-map.json",
        "redirects.caddy",
    ):
        target = out / artifact
        if target.exists():
            target.unlink()


def _committer_time(corpus: Path, sha: str) -> str:
    """The pinned commit's committer time, normalised through datetime.

    git's %cI spelling of UTC differs between versions (Z vs +00:00);
    passing it through fromisoformat/isoformat makes the emitted value
    identical on every machine — the ADR's cross-machine byte-identity
    depends on it.
    """
    result = subprocess.run(  # noqa: S603
        ["git", "show", "-s", "--format=%cI", sha],  # noqa: S607
        cwd=corpus,
        capture_output=True,
        text=True,
        check=True,
    )
    return datetime.fromisoformat(result.stdout.strip()).isoformat()
