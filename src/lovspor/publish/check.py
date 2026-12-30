"""Pre-serve validation of one emitted release tree (ADR-0013 Decision 8).

This is the gate the release script runs between "the tree is on disk" and
"the symlink moves". It answers one question: *are the bytes about to be
served a complete, self-consistent release?* — the question a partial build,
a wrong ``--out``, an rsync that stopped halfway, or a hard-link that landed
on the wrong inode would leave open.

It is deliberately not the ADR-0013 validation suite (#242). That suite
proves the *generator's* contracts — determinism across machines, churn
bounds, closure of ``source_revision`` under the pinned commit — on fixtures,
in CI, before a build exists. This runs on the production tree, every
release, and checks only what can be checked from the tree alone. The two
overlap on nothing except the representation hash, which is cheap here and
is exactly the check that catches a corrupted copy.

The one question about the content is whether a page shows its own text
(:mod:`lovspor.publish.shown`): the Markdown in the twin, read apart from the
code that made the page.

The machine-readable set is checked the same way as the pages (#340): the
companion sitemaps and the emitted ``index.json`` twins must name each
other in both directions, so a half-copied tree cannot advertise a twin it
does not serve, nor serve one no crawler is told about.

Every failure is a :class:`~lovspor.publish.inventory.PublishError` with the
first offending path named, so the operator reads one line rather than a
diff of ninety thousand files.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from lxml import etree

from lovspor.parsing.xml_normalizer import safe_parser
from lovspor.publish.companion import SCHEMA_VERSION
from lovspor.publish.inventory import PublishError
from lovspor.publish.pages import COMPANION_NAME, SITE_ORIGIN
from lovspor.publish.shown import difference
from lovspor.publish.sitemaps import COMPANION_INDEX
from lovspor.site.fingerprint import Known, stamp_of

# The corpus namespaces the generator owns (emit._clear_previous_build). Anything
# else under the root — the landing page, /observatory — is not this release's.
_ROUTES = ("lov", "forskrift")

# fullmatch + \Z: `$` also matches before a trailing newline (#288).
_SHA = re.compile(r"[0-9a-f]{40}\Z")
# The generator writes every <loc> under the sitemaps.org namespace; the check
# accepts <loc> in any namespace or none, because a crawler would too and the
# question here is whether what would be crawled is served.
_LOC_LOCALNAME = "loc"
# The two line shapes redirects.caddy_snippet emits. Anything else in the
# file is a comment or the 410 `respond`, which carries no path of its own.
_REDIR = re.compile(r"^redir (\S+) (\S+) 301$")
_GONE = re.compile(r"^@lovspor_gone path (.+)$")
_GONE_RESPOND = re.compile(r"^respond @lovspor_gone 410$")

# A document page is ``<route>/<slug>/index.html``: exactly three path parts
# below the root. Provision pages sit deeper (``.../paragraf/<pid>/index.html``).
_DOCUMENT_DEPTH = 3


@dataclass(frozen=True)
class ReleaseReport:
    """What a release tree contained when it passed."""

    corpus_commit: str
    documents: int
    pages: int
    sitemap_urls: int
    redirects: int

    def summary(self) -> str:
        return (
            f"release ok: corpus {self.corpus_commit[:12]}, {self.documents} documents, "
            f"{self.pages} pages, {self.sitemap_urls} sitemap URLs, "
            f"{self.redirects} redirects"
        )


def check_release(root: Path, read: dict[str, Known] | None = None) -> ReleaseReport:
    """Validate the release tree at ``root``; raise :class:`PublishError` on the
    first inconsistency, return a :class:`ReleaseReport` otherwise.

    ``read`` receives the SHA-256 of every page and twin, of the bytes that were read
    from the disk and judged here, by path below ``root``: whoever hashes the tree next
    then hashes what was judged and does not read it again.
    """
    read = {} if read is None else read
    corpus_commit, promised = _manifest(root)
    _require(root, "robots.txt")
    _require(root, "sitemap.xml")
    pages = _pages(root)
    documents = _document_pages(root, pages, promised)
    for page in pages:
        _check_page(root, page, read)
    sitemap_urls = _check_sitemaps(root, pages)
    _check_companions(root, pages)
    redirects = _check_redirects(root)
    _check_caddy_map(root)
    _check_no_shadow(root, pages)
    return ReleaseReport(
        corpus_commit=corpus_commit,
        documents=len(documents),
        pages=len(pages),
        sitemap_urls=sitemap_urls,
        redirects=redirects,
    )


def _document_pages(root: Path, pages: list[Path], promised: int) -> list[Path]:
    """The document pages among ``pages``, refused unless the manifest agrees.

    A count that disagrees with ``site-manifest.json`` is a partial build or
    a copy that stopped, which is the question this gate exists to answer.
    """
    documents = [page for page in pages if len(page.relative_to(root).parts) == _DOCUMENT_DEPTH]
    if len(documents) != promised:
        raise PublishError(
            f"site-manifest.json promises {promised} documents, "
            f"the tree has {len(documents)} document pages"
        )
    return documents


def _read_bytes(root: Path, path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as exc:
        raise PublishError(f"{path.relative_to(root)} is unreadable: {exc}") from exc


def _decoded(root: Path, path: Path, data: bytes) -> str:
    """``data`` as UTF-8 text, or a :class:`PublishError` naming ``path``.

    Every artifact the generator writes is UTF-8; a byte that is not is a
    corrupted copy, and the check's contract is one named refusal, never a
    traceback from inside the codec.
    """
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PublishError(f"{path.relative_to(root)} is unreadable: {exc}") from exc


def _read_text(root: Path, path: Path) -> str:
    return _decoded(root, path, _read_bytes(root, path))


def _object(root: Path, path: Path, data: bytes) -> dict[str, object]:
    """``data`` parsed as a JSON object, or a :class:`PublishError` naming ``path``."""
    try:
        parsed = json.loads(_decoded(root, path, data))
    except ValueError as exc:
        raise PublishError(f"{path.relative_to(root)} is unreadable: {exc}") from exc
    if not isinstance(parsed, dict):
        raise PublishError(f"{path.relative_to(root)} is not a JSON object")
    return parsed


def _read_object(root: Path, path: Path) -> dict[str, object]:
    return _object(root, path, _read_bytes(root, path))


def _manifest(root: Path) -> tuple[str, int]:
    """``(corpus_commit, documents)`` from a manifest this engine can serve."""
    path = root / "site-manifest.json"
    if not path.is_file():
        raise PublishError(f"{path} is missing: not a release tree")
    data = _read_object(root, path)
    if data.get("site_schema_version") != SCHEMA_VERSION:
        raise PublishError(
            f"{path} has site_schema_version {data.get('site_schema_version')!r}; "
            f"this engine serves {SCHEMA_VERSION!r}"
        )
    commit = data.get("corpus_commit")
    if not isinstance(commit, str) or not _SHA.fullmatch(commit):
        raise PublishError(f"{path} names no full corpus commit: {commit!r}")
    documents = data.get("documents")
    # bool is a subclass of int, so `True` would pass an isinstance check and
    # then equal a one-document tree. A release size is not a truth value.
    if isinstance(documents, bool) or not isinstance(documents, int) or documents < 0:
        raise PublishError(f"{path} has no document count: {documents!r}")
    return commit, documents


def _require(root: Path, name: str) -> None:
    if not (root / name).is_file():
        raise PublishError(f"{root / name} is missing")


def _pages(root: Path) -> list[Path]:
    """Every emitted page under the corpus namespaces, browse indexes excluded.

    A page is a directory's ``index.html``. ``lov/index.html`` is the A-to-Å browse
    page, not a document, so only paths at least two levels below a route count.
    """
    found: list[Path] = []
    for route in _ROUTES:
        base = root / route
        if not base.is_dir():
            continue
        for page in sorted(base.rglob("index.html")):
            if page.parent != base:
                found.append(page)
    if not found:
        raise PublishError(f"{root} contains no document pages under {'/'.join(_ROUTES)}")
    return found


def _check_page(root: Path, page: Path, read: dict[str, Known]) -> None:
    """A page and its twin, each read once: the hash between them, then the text."""
    twin = page.with_name(COMPANION_NAME)
    if not twin.is_file():
        raise PublishError(f"{page.relative_to(root)} has no index.json twin")
    stamps = stamp_of(page), stamp_of(twin)
    page_bytes, twin_bytes = _read_bytes(root, page), _read_bytes(root, twin)
    data = _object(root, twin, twin_bytes)
    actual = hashlib.sha256(page_bytes).hexdigest()
    _check_twin(root, page, data, actual)
    _check_text(root, page, data.get("text"), page_bytes)
    read[page.relative_to(root).as_posix()] = Known(actual, stamps[0])
    twin_digest = hashlib.sha256(twin_bytes).hexdigest()
    read[twin.relative_to(root).as_posix()] = Known(twin_digest, stamps[1])


def _check_twin(root: Path, page: Path, data: dict[str, object], actual: str) -> None:
    """The JSON twin must record the hash of *these* HTML bytes.

    This is the one check shared with the CI suite, kept because it is the
    check that a copy error trips: a twin from one release beside HTML from
    another is exactly the mixed snapshot the atomic switch exists to prevent.
    """
    provenance = data.get("provenance")
    recorded = provenance.get("representation_hash") if isinstance(provenance, dict) else None
    if recorded != actual:
        raise PublishError(
            f"{page.relative_to(root)}: twin records representation_hash {recorded!r}, "
            f"the HTML hashes to {actual}"
        )


def _check_text(root: Path, page: Path, text: object, page_bytes: bytes) -> None:
    """The page must show the words, lists and tables of the text in its twin.

    The generator renders that text itself, and an error of its reader stands
    alike in every copy: the pages agreed with each other while 1,368 acts
    were shown otherwise than their text. The hash cannot see that, because it
    is made from the page.
    """
    if not isinstance(text, str) or not text:
        raise PublishError(f"{page.with_name(COMPANION_NAME).relative_to(root)} carries no text")
    found = difference(text, _decoded(root, page, page_bytes))
    if found is not None:
        raise PublishError(f"{page.relative_to(root)} {found}")


def _path_for(url: str) -> str | None:
    """Map a canonical URL to the tree-relative file that serves it, or ``None``
    if the URL is foreign."""
    if not url.startswith(SITE_ORIGIN + "/"):
        return None
    return _relative_file(url[len(SITE_ORIGIN) :])


def _relative_file(site_path: str) -> str:
    """The file Caddy would serve for a site-relative path."""
    if site_path.endswith("/"):
        return site_path.lstrip("/") + "index.html"
    return site_path.lstrip("/")


def _served_file(root: Path, relative: str | None) -> Path | None:
    """The file inside ``root`` that ``relative`` names, or ``None`` when it does
    not exist *within the tree*.

    A path that resolves outside the release — ``/../outside/`` — is refused
    even when something exists there. The sitemap and the redirect map are
    inputs to Caddy; a release must not be able to point crawlers or clients
    at a file it does not own, and the check must not be satisfiable by a file
    that merely happens to sit beside the tree. Found by the CI test author on
    PR #257.
    """
    base = root.resolve()
    name = _served_name(base, relative)
    return None if name is None else base / name


def _served_name(base: Path, relative: str | None) -> str | None:
    """:func:`_served_file` as a name below ``base``, the resolved root.

    A release has 190,000 of these; as text they take a fraction of what paths do.
    """
    if relative is None:
        return None
    return _name_below(str(base), os.path.join(base, relative))  # noqa: PTH118 — hot path


def _name_below(base: str, path: str) -> str | None:
    """Where ``path`` really is, when that is a file inside ``base``."""
    found = os.path.realpath(path)
    if not found.startswith(base + "/") or not os.path.isfile(found):  # noqa: PTH113 — hot path
        return None
    return found[len(base) + 1 :]


def _locs(root: Path, path: Path) -> list[str]:
    """Every ``<loc>`` in a sitemap document, parsed as XML.

    Parsed rather than pattern-matched so a truncated file fails as malformed
    XML instead of passing on whichever ``<loc>`` elements survived the cut —
    a partial copy can end after a complete element. The project's hardened
    parser is used: a sitemap is release data, not trusted input.
    """
    try:
        tree = etree.fromstring(path.read_bytes(), parser=safe_parser())
    except (OSError, etree.XMLSyntaxError) as exc:
        raise PublishError(f"{path.relative_to(root)} is unreadable: {exc}") from exc
    return [
        (element.text or "").strip()
        for element in tree.iter()
        if isinstance(element.tag, str) and etree.QName(element).localname == _LOC_LOCALNAME
    ]


def _check_sitemaps(root: Path, pages: list[Path]) -> int:
    """The sitemaps and the tree must name the same pages — in both directions.

    Listed-but-absent is the crawler-facing form of a mixed snapshot; emitted-
    but-unlisted is a sitemap from a smaller build beside pages from a larger
    one, which a listed-only check would bless as long as every surviving URL
    still resolved. The sitemap is the artifact search engines read first, so
    it is compared as a set against every page under the corpus namespaces,
    browse indexes included.
    """
    listed = _locs(root, root / "sitemap.xml")
    if not listed:
        raise PublishError("sitemap.xml lists no sitemaps")
    base = root.resolve()
    advertised: set[str] = set()
    for sitemap_url in listed:
        sitemap = _served_file(root, _path_for(sitemap_url))
        if sitemap is None:
            raise PublishError(f"sitemap.xml lists {sitemap_url}, which is not in the tree")
        name = sitemap.relative_to(base)
        for url in _locs(root, sitemap):
            served = _served_name(base, _path_for(url))
            if served is None:
                raise PublishError(f"{name} lists {url}, which is not in the tree")
            advertised.add(served)
    emitted = _real_names(base, pages)
    emitted.update(f"{route}/index.html" for route in _ROUTES if (base / route).is_dir())
    unlisted = sorted(emitted - advertised)
    if unlisted:
        raise PublishError(
            f"{len(unlisted)} emitted page(s) appear in no sitemap, first: {unlisted[0]}"
        )
    return len(advertised)


def _real_names(base: Path, files: Iterable[Path]) -> set[str]:
    """Where each of ``files`` really is, below ``base``; elsewhere, its whole path."""
    prefix = f"{base}/"
    return {os.path.realpath(file).removeprefix(prefix) for file in files}


def _companion_locs(root: Path, index: Path) -> set[str]:
    """Every twin the companion index advertises, as files inside the tree."""
    base = root.resolve()
    found: set[str] = set()
    for sitemap_url in _locs(root, index):
        sitemap = _served_file(root, _path_for(sitemap_url))
        if sitemap is None:
            raise PublishError(f"{COMPANION_INDEX} lists {sitemap_url}, which is not in the tree")
        name = sitemap.relative_to(base)
        for url in _locs(root, sitemap):
            served = _served_name(base, _path_for(url))
            if served is None:
                raise PublishError(f"{name} lists {url}, which is not in the tree")
            found.add(served)
    return found


def _check_companions(root: Path, pages: list[Path]) -> None:
    """The twins and the tree must name each other, in both directions (#340).

    ``_check_twin`` already proves every page has an ``index.json`` beside
    it and that it hashes to those HTML bytes. This proves the other half —
    that a crawler can find them: every twin advertised is served, and every
    twin served is advertised. Without it the companion sitemaps would be
    the one release artifact nothing validates.
    """
    index = root / COMPANION_INDEX
    if not index.is_file():
        raise PublishError(f"{index} is missing: no sitemap advertises the JSON twins")
    listed = _companion_locs(root, index)
    served = _real_names(root.resolve(), (page.with_name(COMPANION_NAME) for page in pages))
    unlisted = sorted(served - listed)
    if unlisted:
        raise PublishError(
            f"{len(unlisted)} companion(s) appear in no sitemap, first: {unlisted[0]}"
        )
    # The other direction, and the reason it is not covered by _companion_locs:
    # that function only proves a loc resolves to a file inside the tree. A JSON
    # that exists but is no page's twin — one beside a browse index, which is
    # written without a companion on purpose — would pass it and be advertised.
    foreign = sorted(listed - served)
    if foreign:
        raise PublishError(f"{COMPANION_INDEX} advertises {foreign[0]}, which is not a page's twin")


def _redirect_map(root: Path) -> tuple[set[tuple[str, str]], set[str]]:
    """``(redirects, gone)`` from ``redirect-map.json``, fully shape-checked.

    Every field is untrusted release data. The shape is validated here, once,
    so that neither consumer below can meet a malformed entry as a KeyError or
    an unhashable value — each such escape on this PR was one more field the
    consumers had been trusting.
    """
    path = root / "redirect-map.json"
    if not path.is_file():
        raise PublishError(f"{path} is missing")
    data = _read_object(root, path)
    entries = data.get("redirects", [])
    gone = data.get("gone", [])
    if not isinstance(entries, list) or not isinstance(gone, list):
        raise PublishError("redirect-map.json: 'redirects' and 'gone' must be lists")
    redirects: set[tuple[str, str]] = set()
    for entry in entries:
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("from"), str)
            or not isinstance(entry.get("to"), str)
        ):
            raise PublishError(
                f"redirect-map.json: redirect entry is not {{from: str, to: str}}: {entry!r}"
            )
        redirects.add((entry["from"], entry["to"]))
    for prefix in gone:
        if not isinstance(prefix, str):
            raise PublishError(f"redirect-map.json: gone prefix is not a string: {prefix!r}")
    return redirects, set(gone)


def _check_redirects(root: Path) -> int:
    """Every 301 must land on a page this release serves.

    Redirect targets are derived from lineage at build time, so a dangling one
    means the map and the pages came from different builds.
    """
    redirects, _ = _redirect_map(root)
    for _source, target in sorted(redirects):
        if not target.startswith("/"):
            raise PublishError(f"redirect target {target!r} is not a site-relative path")
        if _served_file(root, _relative_file(target)) is None:
            raise PublishError(f"redirect target {target} is not in the tree")
    return len(redirects)


def _check_caddy_map(root: Path) -> None:
    """``redirects.caddy`` must exist and say what ``redirect-map.json`` says.

    Caddy imports the snippet; the JSON is what the checks above read. Blessing
    the JSON while the snippet is absent or differs would validate an artifact
    Caddy never sees and serve pages from one build under redirects from
    another — the mixed snapshot the switch exists to prevent. Found by the CI
    test author on PR #257.
    """
    snippet = root / "redirects.caddy"
    if not snippet.is_file():
        raise PublishError(f"{snippet} is missing: Caddy would serve no redirects")
    served_redirects: set[tuple[str, str]] = set()
    served_gone: set[str] = set()
    for number, raw in enumerate(_read_text(root, snippet).splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if match := _REDIR.match(line):
            served_redirects.add((match.group(1), match.group(2)))
        elif match := _GONE.match(line):
            # "prefix prefix*" pairs; the bare prefix is the namespace.
            served_gone.update(p for p in match.group(1).split() if not p.endswith("*"))
        elif not _GONE_RESPOND.match(line):
            # Caddy `import`s this file, so any directive in it runs with Caddy's
            # authority. The generator writes exactly three shapes; a fourth is
            # not a redirect map any more, whatever `caddy validate` says of it.
            raise PublishError(
                f"redirects.caddy line {number} is not a redirect-map directive: {line!r}"
            )
    expected_redirects, expected_gone = _redirect_map(root)
    if served_redirects != expected_redirects or served_gone != expected_gone:
        raise PublishError(
            "redirects.caddy disagrees with redirect-map.json: "
            f"{len(served_redirects)} vs {len(expected_redirects)} redirects, "
            f"{len(served_gone)} vs {len(expected_gone)} gone prefixes"
        )


def _site_path(root: Path, page: Path) -> str:
    """``root/lov/x/index.html`` -> ``/lov/x/``."""
    return "/" + page.parent.relative_to(root).as_posix() + "/"


def _slash_prefixes(url: str) -> list[str]:
    """Every ``/``-terminated prefix of ``url``: the shapes a gone entry takes."""
    return [url[: index + 1] for index, char in enumerate(url) if char == "/"]


def _check_no_shadow(root: Path, pages: list[Path]) -> None:
    """No redirect source or 410 prefix may cover a page or twin the tree serves.

    Caddy runs ``redir`` and ``respond`` before the file server, so such a
    rule hides a live page behind a 301 or a 410 (#747).
    """
    redirects, gone = _redirect_map(root)
    sources = {source for source, _ in redirects}
    for page in pages:
        url = _site_path(root, page)
        for served in (url, url + COMPANION_NAME):
            if served in sources or not gone.isdisjoint(_slash_prefixes(served)):
                raise PublishError(f"{served} is served, but the redirect map answers it too")


@dataclass(frozen=True)
class ContinuityReport:
    """How the current release answers every URL the previous one served."""

    live: int
    moved: int
    gone: int

    def summary(self) -> str:
        return (
            f"continuity ok: of the previous release's URLs, {self.live} live, "
            f"{self.moved} moved (301), {self.gone} gone (410), none missing"
        )


@dataclass(frozen=True)
class _Answers:
    """The current release as Caddy would answer it, in its resolved ``root``."""

    root: Path
    redirects: dict[str, str]
    gone: set[str]

    def fate(self, url: str) -> tuple[str, str | None] | None:
        """``("moved", target)``, ``("gone", None)``, ``("live", None)`` or None (404)."""
        if url in self.redirects:
            return "moved", self.redirects[url]
        if not self.gone.isdisjoint(_slash_prefixes(url)):
            return "gone", None
        if _served_name(self.root, _relative_file(url)) is not None:
            return "live", None
        return None


def check_continuity(previous: Path, current: Path) -> ContinuityReport:
    """Every URL ``previous`` served stays live, 301s or answers 410 in ``current``.

    Both arguments are bare corpus release trees, each already passed by
    :func:`check_release`. A URL is each page, its JSON twin and each redirect
    source of the previous release; a page and its twin must share one fate.
    A 410 says the URL is retired, never that its text is archived anywhere.
    """
    redirects, gone = _redirect_map(current)
    answers = _Answers(current.resolve(), dict(redirects), gone)
    counts = {"live": 0, "moved": 0, "gone": 0}
    for url in sorted({_site_path(previous, page) for page in _pages(previous)}):
        for kind in _page_fates(answers, url):
            counts[kind] += 1
    for kind in _previous_redirect_fates(answers, previous):
        counts[kind] += 1
    return ContinuityReport(live=counts["live"], moved=counts["moved"], gone=counts["gone"])


def _previous_redirect_fates(answers: _Answers, previous: Path) -> list[str]:
    """Fates of the previous release's redirect sources, a page source and
    its twin source judged as one pair, so an HTML 301 can never survive
    while its JSON twin silently drops to 410 (#747)."""
    previous_redirects, _ = _redirect_map(previous)
    sources = {source for source, _target in previous_redirects}
    kinds: list[str] = []
    for source in sorted(sources):
        if source.endswith("/"):
            kinds.extend(_page_fates(answers, source))
        elif not (
            source.endswith(COMPANION_NAME) and source.removesuffix(COMPANION_NAME) in sources
        ):
            kinds.append(_required_fate(answers, source)[0])
    return kinds


def _required_fate(answers: _Answers, url: str) -> tuple[str, str | None]:
    fate = answers.fate(url)
    if fate is None:
        raise PublishError(
            f"{url} was served by the previous release and is neither live, "
            f"a 301 nor a 410 in this one: it would answer 404"
        )
    if fate[0] == "moved" and answers.fate(fate[1] or "") != ("live", None):
        raise PublishError(f"{url} moves to {fate[1]}, which is not a live page")
    return fate


def _page_fates(answers: _Answers, url: str) -> tuple[str, str]:
    """The fates of a page and its twin, refused unless they agree."""
    page = _required_fate(answers, url)
    twin = _required_fate(answers, url + COMPANION_NAME)
    expected = (page[0], None if page[1] is None else page[1] + COMPANION_NAME)
    if twin != expected:
        raise PublishError(
            f"{url} answers {page[0]} but its JSON twin answers {twin[0]}: "
            f"HTML and JSON name one entity and must share one fate"
        )
    return page[0], twin[0]
