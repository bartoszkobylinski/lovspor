"""``publish-check`` for the envelope (ADR-0014 Decision 6 steps 2 and 5; Validation).

Two entry points, both on a directory that is *not yet* served:

* :func:`check_structure` — step 2, the part that does not depend on
  the id: both trees present, the site's root files present, the
  capability document valid under its closed schema (its ``state``
  recomputes by construction), and the cross-tree assertions —
  ``site/site-facts.json`` names the corpus commit and the manifest hash
  of ``corpus/site-manifest.json`` beside it, and the capability hash of
  the document it carries.
* :func:`check_envelope` — step 5, the final check: the structure again,
  ADR-0013's ``check_release`` on ``corpus/``, the site tree's route
  closure re-scanned from disk, and the id: ``release_content_id``
  recomputed over both trees equals ``site-facts.json``'s, equals
  ``release.json``'s, equals the id in ``release.caddy``'s ``vars``
  directive, whose every path names the directory the envelope will
  occupy under that id.

Every refusal is one named line. A directory under an id name whose
id-carrying files are absent is an incomplete envelope, never a pass.
"""

import hashlib
import json
import posixpath
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from pydantic import BaseModel, ConfigDict, ValidationError

from lovspor.publish.check import ReleaseReport, check_continuity, check_release
from lovspor.publish.inventory import PublishError
from lovspor.release.envelope import (
    CORPUS_DIR,
    RECORD_NAME,
    SITE_DIR,
    CorpusSummary,
    ReleaseRecord,
    fragment_paths,
    fragment_release_id,
    fragment_text,
    is_complete,
    is_release_id,
    missing_parts,
    read_fragment,
    read_record,
)
from lovspor.release.errors import EnvelopeError, IncompleteEnvelopeError
from lovspor.site.build import CAPABILITIES_NAME, FACTS_NAME, SITEMAP_NAME
from lovspor.site.capabilities import CapabilityDocument, load_capabilities, state_sha256
from lovspor.site.errors import SiteBuildError
from lovspor.site.fingerprint import Known, ReleaseKey, release_content_id
from lovspor.site.llms import LLMS_NAME
from lovspor.site.not_found import NOT_FOUND_NAME, NOT_FOUND_PATH
from lovspor.site.routes import emitted_pages
from lovspor.site.scan import check_links, scan_page
from lovspor.site.sitemap import sitemap_site_xml
from lovspor.site.sources import CorpusManifest

MANIFEST_NAME = "site-manifest.json"


class Structure(NamedTuple):
    """What the structural check read, for the steps that follow it."""

    facts: dict[str, object]
    manifest: CorpusManifest
    document: CapabilityDocument
    release_key: ReleaseKey


class EnvelopeReport(BaseModel):
    """What the envelope contained when it passed."""

    model_config = ConfigDict(frozen=True)

    release_content_id: str
    corpus: ReleaseReport
    site_pages: int

    def summary(self) -> str:
        return (
            f"envelope ok: release {self.release_content_id[:12]}, {self.corpus.summary()}, "
            f"{self.site_pages} site pages"
        )


def _inside(path: str, root: str) -> bool:
    """``path`` is a strict descendant of ``root`` after lexical normalisation.

    A textual prefix test lets ``<root>/../elsewhere`` through; ``..`` and ``.``
    segments are refused outright (a fragment names immutable absolute paths,
    never relative steps), and the normalised path must still start under root.
    """
    # Raw segments: PurePosixPath drops "." while parsing, and a fragment names
    # canonical absolute paths, so any dot segment is refused as written.
    if not path.startswith("/") or any(part in {"..", "."} for part in path.split("/")):
        return False
    return PurePosixPath(posixpath.normpath(path)).is_relative_to(root) and path != root


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _read(root: Path, relative: str) -> bytes:
    path = root / relative
    try:
        return path.read_bytes()
    except OSError as error:
        raise EnvelopeError(f"{relative} is unreadable: {error}") from error


def _facts(root: Path) -> dict[str, object]:
    try:
        facts = json.loads(_read(root, f"{SITE_DIR}/{FACTS_NAME}"))
    except ValueError as error:
        raise EnvelopeError(f"{SITE_DIR}/{FACTS_NAME} is not JSON: {error}") from error
    if not isinstance(facts, dict):
        raise EnvelopeError(f"{SITE_DIR}/{FACTS_NAME} is not a JSON object")
    return facts


def _fact(facts: dict[str, object], key: str) -> str:
    value = facts.get(key)
    if not isinstance(value, str):
        raise EnvelopeError(f"{SITE_DIR}/{FACTS_NAME} carries no {key}")
    return value


def _manifest(root: Path) -> tuple[CorpusManifest, bytes]:
    raw = _read(root, f"{CORPUS_DIR}/{MANIFEST_NAME}")
    try:
        return CorpusManifest.model_validate_json(raw), raw
    except ValidationError as error:
        raise EnvelopeError(f"{CORPUS_DIR}/{MANIFEST_NAME} is not a release manifest") from error


def _require_trees(root: Path) -> None:
    if not (root / CORPUS_DIR).is_dir() or not (root / SITE_DIR).is_dir():
        raise IncompleteEnvelopeError(f"{root.name}: missing {', '.join(missing_parts(root)[:2])}")
    for name in (FACTS_NAME, SITEMAP_NAME, CAPABILITIES_NAME, LLMS_NAME):
        if not (root / SITE_DIR / name).is_file():
            raise EnvelopeError(f"{SITE_DIR}/{name} is missing")


def _document(root: Path, facts: dict[str, object]) -> CapabilityDocument:
    path = root / SITE_DIR / CAPABILITIES_NAME
    try:
        document = load_capabilities(path)
    except SiteBuildError as error:
        raise EnvelopeError(f"{SITE_DIR}/{CAPABILITIES_NAME}: {error}") from error
    recorded = _fact(facts, "capability_sha256")
    actual = _sha256(_read(root, f"{SITE_DIR}/{CAPABILITIES_NAME}"))
    if recorded != actual:
        raise EnvelopeError(
            f"{SITE_DIR}/{FACTS_NAME} records capability_sha256 {recorded}, "
            f"{CAPABILITIES_NAME} hashes to {actual}"
        )
    return document


def _release_key(facts: dict[str, object], document: CapabilityDocument) -> ReleaseKey:
    try:
        key = ReleaseKey.model_validate(facts.get("release_key"))
    except ValidationError as error:
        raise EnvelopeError(f"{SITE_DIR}/{FACTS_NAME} carries no release_key") from error
    if key.state_sha256 != state_sha256(document.state):
        raise EnvelopeError("release_key.state_sha256 is not the capability document's state")
    if key.lovspor_commit != document.state.checkout.lovspor_commit:
        raise EnvelopeError("release_key.lovspor_commit is not the capability document's checkout")
    return key


def check_structure(root: Path) -> Structure:
    """Step 2: trees, root files, the document and the cross-tree assertions; no id."""
    _require_trees(root)
    facts = _facts(root)
    manifest, manifest_bytes = _manifest(root)
    if _fact(facts, "corpus_commit") != manifest.corpus_commit:
        raise EnvelopeError(
            f"{SITE_DIR}/{FACTS_NAME} describes corpus {_fact(facts, 'corpus_commit')[:12]}, "
            f"{CORPUS_DIR}/ is {manifest.corpus_commit[:12]}"
        )
    if _fact(facts, "site_manifest_sha256") != _sha256(manifest_bytes):
        raise EnvelopeError(f"{SITE_DIR}/{FACTS_NAME} records another {MANIFEST_NAME} hash")
    document = _document(root, facts)
    key = _release_key(facts, document)
    if key.corpus_commit != manifest.corpus_commit:
        raise EnvelopeError("release_key.corpus_commit is not the corpus tree's commit")
    return Structure(facts, manifest, document, key)


def _page_markup(site: Path, route: str) -> str:
    """One emitted page's text; a codec error is a named refusal, not a traceback."""
    path = site / route.lstrip("/") / "index.html"
    return _markup(path, route)


def _markup(path: Path, route: str) -> str:
    if not path.is_file():
        raise EnvelopeError(f"{SITE_DIR}/: page {route} is not in the tree")
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        raise EnvelopeError(f"{SITE_DIR}/: page {route} is not UTF-8: {error}") from error


def _check_site_tree(site: Path) -> int:
    """The route closure and the not-found page, re-scanned from the bytes on disk."""
    pages = {page.path: _page_markup(site, page.path) for page in emitted_pages()}
    scanned = pages | {NOT_FOUND_PATH: _markup(site / NOT_FOUND_NAME, NOT_FOUND_PATH)}
    try:
        for name, markup in scanned.items():
            scan_page(name, markup)
        check_links(scanned)
    except SiteBuildError as error:
        raise EnvelopeError(f"{SITE_DIR}/: {error}") from error
    if (site / SITEMAP_NAME).read_bytes() != sitemap_site_xml(emitted_pages()):
        raise EnvelopeError(f"{SITE_DIR}/{SITEMAP_NAME} does not list the emitted page set")
    return len(pages)


def _check_summary(summary: CorpusSummary, manifest: CorpusManifest) -> None:
    """Every field of the record's corpus summary, not only the commit."""
    if summary.corpus_commit != manifest.corpus_commit:
        raise EnvelopeError("release.json corpus summary names another corpus commit")
    expected = CorpusSummary.model_validate(manifest.model_dump()).model_dump()
    differing = [name for name, value in summary.model_dump().items() if value != expected[name]]
    if differing:
        raise EnvelopeError(
            f"release.json corpus summary differs from {CORPUS_DIR}/{MANIFEST_NAME} "
            f"on {', '.join(differing)}"
        )


def _check_observation(record: ReleaseRecord, document: CapabilityDocument) -> None:
    """The observation's instant and its observer, both from the document."""
    process = document.observation.process
    if record.observed_at != process.observed_at:
        raise EnvelopeError("release.json observed_at is not the capability document's")
    if record.observer != process.observer:
        raise EnvelopeError("release.json observer is not the capability document's")


def _check_record(record: ReleaseRecord, structure: Structure) -> None:
    facts, manifest, document, key = structure
    if record.release_key != key:
        raise EnvelopeError("release.json release_key differs from site-facts.json")
    if record.capability_sha256 != _fact(facts, "capability_sha256"):
        raise EnvelopeError("release.json capability_sha256 differs from site-facts.json")
    if record.site_manifest_sha256 != _fact(facts, "site_manifest_sha256"):
        raise EnvelopeError("release.json site_manifest_sha256 differs from site-facts.json")
    _check_summary(record.corpus, manifest)
    _check_observation(record, document)


def _check_ids(root: Path, record: ReleaseRecord, recomputed: str, recorded_id: object) -> str:
    """Recomputed id == site-facts.json == release.json == release.caddy; paths and name."""
    fragment = read_fragment(root)
    recorded = {
        f"{SITE_DIR}/{FACTS_NAME}": recorded_id,
        "release.json": record.release_content_id,
        "release.caddy": fragment_release_id(fragment),
    }
    for name, value in recorded.items():
        if value != recomputed:
            raise EnvelopeError(
                f"{name} records release_content_id {value!r}, the trees hash to {recomputed}"
            )
    expected_root = (root.resolve().parent / recomputed).as_posix()
    for path in fragment_paths(fragment):
        if not _inside(path, expected_root):
            raise EnvelopeError(f"release.caddy names {path}, outside {expected_root}/")
    # The fragment is a pure function of (release root, id): both roots, the
    # redirect-map import and the vars line, nothing else. Anything but that
    # text serves something other than this envelope.
    expected_fragment = fragment_text(Path(expected_root), recomputed)
    if fragment != expected_fragment:
        raise EnvelopeError(
            f"release.caddy is not the fragment for release {recomputed} at {expected_root}/"
        )
    if is_release_id(root.name) and root.name != recomputed:
        raise EnvelopeError(f"directory {root.name} holds release {recomputed}")
    return recomputed


def _recomputed_id(root: Path, read: dict[str, Known]) -> str:
    """Over the bytes just read from the disk and judged, and every other file, read now.

    A file that changed after it was judged is read again, so the id is of the tree as
    it is at the end of the check. Nothing here comes from the build.
    """
    try:
        return release_content_id(root / CORPUS_DIR, root / SITE_DIR, read)
    except OSError as error:
        raise EnvelopeError(f"the trees cannot be read whole: {error}") from error


def check_envelope(root: Path) -> EnvelopeReport:
    """Step 5, the final check; every defect is one :class:`EnvelopeError`."""
    structure = check_structure(root)
    if not is_complete(root):
        raise IncompleteEnvelopeError(f"{root.name}: missing {', '.join(missing_parts(root))}")
    read: dict[str, Known] = {}
    try:
        corpus = check_release(root / CORPUS_DIR, read)
    except PublishError as error:
        raise EnvelopeError(f"{CORPUS_DIR}/: {error}") from error
    site_pages = _check_site_tree(root / SITE_DIR)
    record = read_record(root)
    _check_record(record, structure)
    recomputed = _recomputed_id(root, read)
    content_id = _check_ids(root, record, recomputed, structure.facts.get("release_content_id"))
    return EnvelopeReport(release_content_id=content_id, corpus=corpus, site_pages=site_pages)


def is_envelope(release: Path) -> bool:
    """An envelope has ``corpus/`` and ``site/``; a bare corpus tree has ``lov/`` at its root."""
    return any((release / name).exists() for name in (CORPUS_DIR, SITE_DIR, RECORD_NAME))


def publish_check_summary(release: Path, previous: Path | None) -> str:
    """``publish-check``: the envelope or bare-tree check, then, given the
    release now served, the URL continuity check of the corpus trees (#747)."""
    summary = (
        check_envelope(release).summary()
        if is_envelope(release)
        else check_release(release).summary()
    )
    if previous is None:
        return summary
    corpus_trees = [
        root / CORPUS_DIR if is_envelope(root) else root for root in (previous, release)
    ]
    return summary + "\n" + check_continuity(*corpus_trees).summary()
