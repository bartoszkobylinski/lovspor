"""The site generator: git guard, migrated pages, scans and the ledger (ADR-0014).

Built against throwaway repositories: a lovspor-shaped checkout whose HEAD
is the ``lovspor_commit`` the capability document names, and a one-document
lovverk corpus whose ``emit_site`` output supplies ``site-manifest.json``.
The developer's own repository is never a build input here.
"""

import ast
import hashlib
import html.parser
import json
import re
import shutil
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from pydantic import ValidationError

import lovspor
import lovspor.site.build as site_build
from lovspor.publish.emit import emit_site
from lovspor.publish.pages import SITE_ORIGIN
from lovspor.site.build import (
    SiteBuildReport,
    SiteInputs,
    build_site,
    discover_checkout,
    require_clean_work_tree,
)
from lovspor.site.capabilities import (
    Checkout,
    Observation,
    State,
    derive_comparisons,
    derive_hosted_state,
    derive_state,
    state_sha256,
)
from lovspor.site.coverage import COVERAGE_JSON_NAME, SCHEDULE_ARTIFACTS
from lovspor.site.errors import CapabilityDocumentError, SiteBuildError
from lovspor.site.facts import KindMismatchError
from lovspor.site.fingerprint import release_content_id, toolchain_fingerprint
from lovspor.site.llms import LLMS_PAGE
from lovspor.site.not_found import NOT_FOUND_NAME, NOT_FOUND_PATH, render_not_found
from lovspor.site.routes import emitted_pages
from lovspor.site.scan import check_links, scan_page
from lovspor.site.templates import TEMPLATES_DIR
from lovspor.tool_surface import ToolSurfaceDescriptor, describe_tool_surface
from tests.unit.site_fixtures import (
    ENVIRONMENT,
    INTERPRETER,
    OBSERVED_AT,
    PUBLICATION_FIXTURE,
    TREE,
    add_publication,
    available_observation,
    checkout_for,
    commit_all,
    document_for,
    readyz_503,
    run_git,
    throwaway_checkout,
    throwaway_corpus,
    unobserved_authenticated,
    unobserved_process,
    unobserved_transport,
    with_surface,
)

_REPO = Path(__file__).resolve().parents[2]
_REGISTRY = "src/lovspor/site/routes.py"
# The hand-written pages the site generator replaced, kept as fixtures when
# `deploy/digitalocean/site/` was retired in the first-migration PR: these
# comparisons are the ADR-0014 guarantee that the migration changed no copy.
_PRE_ENVELOPE = Path(__file__).resolve().parent / "fixtures" / "site" / "pre-envelope"
_GOLDEN_OBSERVATORY = _PRE_ENVELOPE / "observatory" / "index.html"
_ROOT_FILES = {
    "site-facts.json",
    "sitemap-site.xml",
    "deployment-capabilities.json",
    "llms.txt",
    "corpus-coverage.json",
}
_LIVE_CLAIMS = re.compile(r"\b(up now|live now|available now|oppe nå|tilgjengelig nå)\b", re.I)
_CONTACT = "kontakt@lovspor.no"
_VOID_ELEMENTS = frozenset({"br", "hr", "img", "meta", "link", "input"})


class World(NamedTuple):
    checkout: Path
    lovspor_commit: str
    corpus: Path
    corpus_commit: str
    corpus_site: Path
    descriptor: ToolSurfaceDescriptor

    def observation(self, base: dict[str, Any] | None = None) -> dict[str, Any]:
        return with_surface(
            base if base is not None else available_observation(), self.descriptor.schema_sha256
        )

    def document(self, observation: dict[str, Any] | None = None) -> dict[str, Any]:
        """A document for this checkout; ``observation`` is taken as given."""
        checkout = checkout_for(self.lovspor_commit, self.descriptor.schema_sha256)
        payload = observation if observation is not None else self.observation()
        return document_for(payload, checkout)

    def inputs(self, out: Path, document: dict[str, Any] | bytes | None = None) -> SiteInputs:
        capabilities = out.parent / f"{out.name}-capabilities.json"
        payload = document if document is not None else self.document()
        if isinstance(payload, bytes):
            capabilities.write_bytes(payload)
        else:
            capabilities.write_text(json.dumps(payload), encoding="utf-8")
        return SiteInputs(
            checkout=self.checkout,
            corpus=self.corpus,
            corpus_manifest=self.corpus_site / "site-manifest.json",
            capabilities=capabilities,
            out=out,
        )

    def build(self, out: Path, observation: dict[str, Any] | None = None) -> SiteBuildReport:
        document = self.document(observation) if observation is not None else None
        return build_site(self.inputs(out, document))


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> World:
    root = tmp_path_factory.mktemp("world")
    checkout, _ = throwaway_checkout(root / "lovspor")
    lovspor_commit = add_publication(checkout)
    corpus, corpus_commit = throwaway_corpus(root / "lovverk")
    corpus_site = root / "corpus-site"
    emit_site(corpus, corpus_commit, corpus_site)
    return World(
        checkout, lovspor_commit, corpus, corpus_commit, corpus_site, describe_tool_surface(corpus)
    )


@pytest.fixture(scope="module")
def built(world: World, tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, SiteBuildReport]:
    """One build shared by the read-only assertions on the tree."""
    out = tmp_path_factory.mktemp("built") / "site"
    return out, world.build(out)


@pytest.fixture
def fresh_build(world: World, tmp_path: Path) -> tuple[Path, SiteBuildReport]:
    """A build of this test's own. The mutation run attributes code executed
    inside a module-scoped fixture to the first test that requested it, so an
    assertion on ``site-facts.json`` that should fail a mutated builder must
    build for itself, or it is never run against the mutant."""
    out = tmp_path / "site"
    return out, world.build(out)


def _files(root: Path) -> set[str]:
    return {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}


def _page(out: Path, path: str) -> str:
    return (out / path.lstrip("/") / "index.html").read_text(encoding="utf-8")


def _facts(out: Path) -> dict[str, Any]:
    payload: dict[str, Any] = json.loads((out / "site-facts.json").read_text(encoding="utf-8"))
    return payload


def _sha(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


class _Text(html.parser.HTMLParser):
    """Visible text of one element subtree, ``data-literal`` spans included as text."""

    def __init__(self, element: str) -> None:
        super().__init__(convert_charrefs=True)
        self._element = element
        self._depth = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _VOID_ELEMENTS:
            return
        if tag == self._element or self._depth:
            self._depth += 1

    def handle_endtag(self, tag: str) -> None:
        if self._depth:
            self._depth -= 1

    def handle_data(self, data: str) -> None:
        if self._depth:
            self.parts.append(data)


def _text(markup: str, element: str = "main") -> str:
    parser = _Text(element)
    parser.feed(markup)
    return re.sub(r"\s+", " ", "".join(parser.parts)).strip()


def _fact_values(markup: str, fact_id: str) -> list[str]:
    pattern = re.compile(
        rf'<span data-fact="{re.escape(fact_id)}" data-kind="[a-z]+">(.*?)</span>', re.S
    )
    return pattern.findall(markup)


class TestGitGuard:
    def test_git_os_error_keeps_actionable_detail(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def unavailable(*args: object, **kwargs: object) -> None:
            raise OSError("executable missing")

        monkeypatch.setattr(site_build.subprocess, "run", unavailable)

        with pytest.raises(SiteBuildError, match="git is not available: executable missing"):
            site_build._git(tmp_path, "status")

    def test_outside_a_git_work_tree_is_refused(self, tmp_path: Path) -> None:
        with pytest.raises(SiteBuildError, match="not a git work tree"):
            require_clean_work_tree(tmp_path)

    def test_a_missing_directory_is_refused(self, tmp_path: Path) -> None:
        with pytest.raises(SiteBuildError, match="not a git work tree"):
            require_clean_work_tree(tmp_path / "absent")

    def test_an_untracked_file_is_dirty(self, tmp_path: Path) -> None:
        root, _ = throwaway_checkout(tmp_path)
        (root / "scratch.txt").write_text("x", encoding="utf-8")

        with pytest.raises(
            SiteBuildError, match=rf"^dirty work tree at {re.escape(str(root))}: \?\? scratch\.txt$"
        ):
            require_clean_work_tree(root)

    def test_a_staged_change_is_dirty(self, tmp_path: Path) -> None:
        root, _ = throwaway_checkout(tmp_path)
        (root / "uv.lock").write_text("version = 2\n", encoding="utf-8")
        run_git(root, "add", "uv.lock")

        with pytest.raises(SiteBuildError, match="dirty"):
            require_clean_work_tree(root)

    def test_a_clean_tree_yields_its_head(self, tmp_path: Path) -> None:
        root, head = throwaway_checkout(tmp_path)

        assert require_clean_work_tree(root) == head
        assert re.fullmatch(r"[0-9a-f]{40}", head)

    def test_a_repository_without_a_commit_is_refused(self, tmp_path: Path) -> None:
        run_git(tmp_path, "init", "-q")

        with pytest.raises(
            SiteBuildError, match=rf"^no commit at HEAD in {re.escape(str(tmp_path))}$"
        ):
            require_clean_work_tree(tmp_path)

    def test_a_work_tree_whose_status_cannot_be_read_is_refused(self, tmp_path: Path) -> None:
        """Inside a work tree, yet ``git status`` fails — a corrupt index —
        is not a clean tree; the guard does not read past the failure."""
        root, _ = throwaway_checkout(tmp_path)
        (root / ".git" / "index").write_bytes(b"garbage")

        with pytest.raises(SiteBuildError, match=rf"^not a git work tree: {re.escape(str(root))}$"):
            require_clean_work_tree(root)

    def test_git_missing_is_a_build_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        root, _ = throwaway_checkout(tmp_path)
        monkeypatch.setenv("PATH", str(tmp_path / "no-git-here"))

        with pytest.raises(SiteBuildError, match=r"^git is not available: \[Errno 2\] .*'git'$"):
            require_clean_work_tree(root)

    def test_a_dirty_checkout_fails_the_build_before_it_writes(
        self, world: World, tmp_path: Path
    ) -> None:
        checkout, commit = throwaway_checkout(tmp_path / "dirty")
        (checkout / "note.txt").write_text("x", encoding="utf-8")
        out = tmp_path / "site"
        document = document_for(
            world.observation(), checkout_for(commit, world.descriptor.schema_sha256)
        )
        inputs = world.inputs(out, document).model_copy(update={"checkout": checkout})

        with pytest.raises(SiteBuildError, match="dirty"):
            build_site(inputs)
        assert not out.exists() or not _files(out)


class TestDiscoverCheckout:
    def test_the_checkout_is_discovered_from_the_imported_package(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``git rev-parse --show-toplevel`` from the package directory, and
        that top's ``src/lovspor`` is the package that was imported. Exercised
        on a throwaway checkout: where *this* test process imported lovspor
        from is an environment fact (a mutation run imports it from a copy),
        not the behaviour under test."""
        root, _ = throwaway_checkout(tmp_path / "checkout")
        monkeypatch.setattr(site_build, "_PACKAGE_DIR", (root / "src" / "lovspor").resolve())

        assert discover_checkout() == root.resolve()

    def test_a_package_that_is_not_the_checkouts_own_is_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A package inside a work tree but not at ``<top>/src/lovspor`` — a
        wheel installed into a venv under some repository, or a mutation
        harness's copy — is refused: its provenance would be that repository's
        HEAD without being that repository's code (ADR-0014 Decision 1)."""
        root, _ = throwaway_checkout(tmp_path / "checkout")
        copy = root / "mutants" / "src" / "lovspor"
        copy.mkdir(parents=True)
        monkeypatch.setattr(site_build, "_PACKAGE_DIR", copy.resolve())

        with pytest.raises(SiteBuildError, match="refusing to attest"):
            discover_checkout()

    def test_a_package_outside_a_work_tree_is_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An installed wheel has no HEAD to record (ADR-0014 Decision 1)."""
        package = tmp_path / "site-packages" / "lovspor"
        package.mkdir(parents=True)
        monkeypatch.setattr(site_build, "_PACKAGE_DIR", package)

        with pytest.raises(
            SiteBuildError,
            match="^not a git work tree: the imported lovspor package has no HEAD$",
        ):
            discover_checkout()

    def test_a_wheel_inside_a_foreign_repository_is_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A work tree whose ``src/lovspor`` is not the imported package would
        record a commit the output was not built from."""
        root, _ = throwaway_checkout(tmp_path)
        package = root / ".venv" / "lib" / "lovspor"
        package.mkdir(parents=True)
        monkeypatch.setattr(site_build, "_PACKAGE_DIR", package)

        with pytest.raises(SiteBuildError, match="src/lovspor"):
            discover_checkout()


class TestBuildInputs:
    def test_inputs_are_frozen_paths(self, tmp_path: Path) -> None:
        inputs = SiteInputs(
            checkout=tmp_path,
            corpus=tmp_path,
            corpus_manifest=tmp_path / "m.json",
            capabilities=tmp_path / "c.json",
            out=tmp_path / "out",
        )

        with pytest.raises(ValidationError, match="frozen"):
            inputs.out = tmp_path  # type: ignore[misc]

    def test_refuses_a_non_empty_output_directory(self, world: World, tmp_path: Path) -> None:
        out = tmp_path / "site"
        out.mkdir()
        (out / "stale.html").write_text("x", encoding="utf-8")

        with pytest.raises(SiteBuildError, match="not empty"):
            world.build(out)
        assert _files(out) == {"stale.html"}

    def test_an_absent_document_fails(self, world: World, tmp_path: Path) -> None:
        inputs = world.inputs(tmp_path / "site")
        inputs.capabilities.unlink()

        with pytest.raises(CapabilityDocumentError, match="cannot read"):
            build_site(inputs)

    def test_an_unknown_key_in_the_document_fails(self, world: World, tmp_path: Path) -> None:
        document = world.document()
        document["observation"]["process"]["hostname"] = "droplet"

        with pytest.raises(CapabilityDocumentError, match="hostname"):
            build_site(world.inputs(tmp_path / "site", document))

    def test_a_document_naming_a_foreign_commit_fails(self, world: World, tmp_path: Path) -> None:
        document = document_for(
            world.observation(), checkout_for("f" * 40, world.descriptor.schema_sha256)
        )

        with pytest.raises(
            SiteBuildError,
            match=(
                f"^capability document names a foreign commit {'f' * 12}, "
                f"the work tree is at {world.lovspor_commit[:12]}$"
            ),
        ):
            build_site(world.inputs(tmp_path / "site", document))

    def test_a_document_expecting_another_tool_surface_fails(
        self, world: World, tmp_path: Path
    ) -> None:
        """The checkout descriptor is recomputed by the build and must be
        the one the document's checkout part names (plan F.3)."""
        document = document_for(world.observation(), checkout_for(world.lovspor_commit, "e" * 64))

        with pytest.raises(
            SiteBuildError,
            match="^capability document expects another tool surface than the checkout describes$",
        ):
            build_site(world.inputs(tmp_path / "site", document))

    def test_a_manifest_without_the_fields_the_site_reads_fails(
        self, world: World, tmp_path: Path
    ) -> None:
        manifest = tmp_path / "site-manifest.json"
        manifest.write_text('{"corpus_commit": "x"}', encoding="utf-8")
        inputs = world.inputs(tmp_path / "site").model_copy(update={"corpus_manifest": manifest})

        with pytest.raises(SiteBuildError, match="site-manifest.json"):
            build_site(inputs)

    def test_an_unreadable_manifest_fails(self, world: World, tmp_path: Path) -> None:
        inputs = world.inputs(tmp_path / "site").model_copy(
            update={"corpus_manifest": tmp_path / "absent.json"}
        )

        with pytest.raises(SiteBuildError, match="site-manifest.json"):
            build_site(inputs)

    def test_a_manifest_with_unknown_keys_is_tolerated(self, world: World, tmp_path: Path) -> None:
        """The file is ADR-0013's; a corpus-side schema bump adding a field the
        site never reads must not fail the site build."""
        payload = json.loads((world.corpus_site / "site-manifest.json").read_text(encoding="utf-8"))
        payload["per_route"] = {"lov": 1}
        manifest = tmp_path / "site-manifest.json"
        manifest.write_text(json.dumps(payload), encoding="utf-8")
        inputs = world.inputs(tmp_path / "site").model_copy(update={"corpus_manifest": manifest})

        assert build_site(inputs).corpus_commit == world.corpus_commit


class TestTree:
    def test_the_tree_is_written_under_missing_parents_and_into_an_existing_empty_dir(
        self, world: World, tmp_path: Path
    ) -> None:
        """``out`` may be a path whose parents do not exist yet, or an empty
        directory the operator made; a page's directory chain is created
        whether or not a page above it was emitted first."""
        inputs = world.inputs(tmp_path / "site")
        deep = tmp_path / "a" / "b" / "site"
        pages = {"/deep/nested/": "<p>x</p>", "/": "<p>root</p>"}
        rendered = site_build.Rendered(
            pages=pages, llms=b"llms", coverage=b"{}", ledger=site_build.FactLedger()
        )
        site_build._write_tree(inputs.model_copy(update={"out": deep}), rendered, {"v": "1"})

        assert (deep / "deep" / "nested" / "index.html").read_bytes() == b"<p>x</p>"
        assert (deep / "index.html").read_bytes() == b"<p>root</p>"
        assert _files(deep) >= {"deep/nested/index.html", "index.html", *_ROOT_FILES}

        empty = tmp_path / "empty"
        empty.mkdir()
        site_build._write_tree(inputs.model_copy(update={"out": empty}), rendered, {"v": "1"})

        assert (empty / "deep" / "nested" / "index.html").read_bytes() == b"<p>x</p>"

    def test_report_names_the_commit_the_pages_and_the_key(
        self, world: World, built: tuple[Path, SiteBuildReport]
    ) -> None:
        _, report = built

        assert report.lovspor_commit == world.lovspor_commit
        assert report.corpus_commit == world.corpus_commit
        assert report.pages == tuple(page.path for page in emitted_pages())
        assert report.hosted_state == "available"
        assert report.release_key.lovspor_commit == world.lovspor_commit

    def test_route_closure(self, built: tuple[Path, SiteBuildReport]) -> None:
        """Every Decision-2 route in all three languages where the mirror rule
        applies, one guide per registered client, nothing outside the route
        set plus the root files."""
        out, _ = built
        expected = {f"{page.path.lstrip('/')}index.html" for page in emitted_pages()}

        assert _files(out) == expected | _ROOT_FILES | {NOT_FOUND_NAME}
        assert {
            name for name in _files(out) if name.startswith("connect/") and name.count("/") > 1
        } == {"connect/claude/index.html", "connect/chatgpt/index.html"}

    def test_the_not_found_page_is_written_but_is_not_a_route(
        self, built: tuple[Path, SiteBuildReport]
    ) -> None:
        """Caddy serves ``404.html`` for every 404 (#662): in the tree, rendered as
        ``render_not_found`` renders it, never in the report's pages or the sitemap."""
        out, report = built
        emitted = {page.path: "" for page in emitted_pages()}

        assert (out / NOT_FOUND_NAME).read_text(encoding="utf-8") == render_not_found(emitted)
        assert NOT_FOUND_PATH not in report.pages
        assert "404" not in (out / "sitemap-site.xml").read_text(encoding="utf-8")

    def test_sitemap_lists_exactly_the_emitted_pages(
        self, built: tuple[Path, SiteBuildReport]
    ) -> None:
        out, _ = built
        sitemap = (out / "sitemap-site.xml").read_text(encoding="utf-8")

        assert re.findall(r"<loc>(.*?)</loc>", sitemap) == [
            f"{SITE_ORIGIN}{page.path}" for page in emitted_pages()
        ]

    def test_capability_document_is_copied_byte_for_byte(
        self, built: tuple[Path, SiteBuildReport], world: World, tmp_path: Path
    ) -> None:
        out, _ = built
        source = out.parent / "site-capabilities.json"

        assert (out / "deployment-capabilities.json").read_bytes() == source.read_bytes()

    def test_every_page_has_one_h1_a_title_a_description_and_self_canonical(
        self, built: tuple[Path, SiteBuildReport]
    ) -> None:
        out, _ = built
        for page in emitted_pages():
            markup = _page(out, page.path)

            assert markup.count("<h1>") == 1, page.path
            assert f'<html lang="{page.lang}">' in markup
            assert "<title>" in markup and 'name="description"' in markup
            assert f'<link rel="canonical" href="{SITE_ORIGIN}{page.path}">' in markup

    def test_hreflang_pairs_are_reciprocal(self, built: tuple[Path, SiteBuildReport]) -> None:
        out, _ = built
        for page in emitted_pages():
            markup = _page(out, page.path)
            alternates = dict(
                re.findall(r'<link rel="alternate" hreflang="(\w+)" href="([^"]+)">', markup)
            )
            if not page.route.twin:
                assert alternates == {}, page.path
                continue
            assert alternates[page.lang] == f"{SITE_ORIGIN}{page.path}"
            assert set(alternates) == {"nb", "en", "pl"}, page.path
            for other in {"nb", "en", "pl"} - {page.lang}:
                twin = alternates[other].removeprefix(SITE_ORIGIN)
                twin_alternates = dict(
                    re.findall(
                        r'<link rel="alternate" hreflang="(\w+)" href="([^"]+)">', _page(out, twin)
                    )
                )
                assert twin_alternates == alternates, (page.path, twin)

    def test_no_script_no_handler_no_external_asset_on_any_page(
        self, built: tuple[Path, SiteBuildReport]
    ) -> None:
        out, _ = built
        for page in emitted_pages():
            markup = _page(out, page.path)

            assert "<script" not in markup, page.path
            assert not re.search(r"\son\w+=", markup), page.path
            assert not re.search(r"(?:href|src)=\"(?:javascript|data):", markup, re.I), page.path
            assert "<img" not in markup, page.path
            for tag in re.findall(r"<link[^>]+>", markup):
                assert 'rel="canonical"' in tag or 'rel="alternate"' in tag, (page.path, tag)
            assert "@import" not in markup

    def test_internal_links_resolve_to_emitted_pages_or_the_corpus_allowlist(
        self, built: tuple[Path, SiteBuildReport]
    ) -> None:
        out, _ = built
        emitted = {page.path for page in emitted_pages()}
        for page in emitted_pages():
            for href in re.findall(r'href="(/[^"#]*)', _page(out, page.path)):
                assert (
                    href in emitted
                    or href.startswith(("/lov/", "/forskrift/"))
                    or href in {"/site-manifest.json", "/corpus-coverage.json"}
                ), (page.path, href)

    def test_no_page_names_a_private_address(self, built: tuple[Path, SiteBuildReport]) -> None:
        """Owner decision 2026-10-07: the public contact is kontakt@lovspor.no;
        the owner's private mailbox appears on no built page."""
        out, _ = built
        for page in emitted_pages():
            assert "gmail.com" not in _page(out, page.path), page.path
        for name in _ROOT_FILES:
            assert "gmail.com" not in (out / name).read_text(encoding="utf-8"), name

    def test_no_page_says_that_every_act_of_the_corpus_is_in_force(
        self, built: tuple[Path, SiteBuildReport]
    ) -> None:
        """Lovdata's ``gjeldende-*`` datasets also hold acts that are passed and have not
        started: 253 of 6,129 on 2026-12-24."""
        out, _ = built
        claim = re.compile(
            r"currently in force|(?:legislation|regulations) in force, (?:from|with|the)"
            r"|>In force, with|gjeldende (?:lover og|nasjonalt|regelverk)|>Gjeldende rett, med"
            r"|obowiązując\w+ (?:norweskie |prawo )?(?:ustaw|krajowe)|>Prawo obowiązujące, z"
            r"|z obowiązującymi przepisami"
        )
        for page in emitted_pages():
            assert claim.findall(_page(out, page.path)) == [], page.path

    def test_placeholder_pages_carry_the_status_vocabulary(
        self, built: tuple[Path, SiteBuildReport]
    ) -> None:
        out, _ = built
        for page in emitted_pages():
            markup = _page(out, page.path)
            badges = set(re.findall(r'data-status="(\w+)"', markup))

            assert badges <= {"current", "planned", "research", "early_access"}, page.path
            if page.route.template == "placeholder":
                assert page.route.status in badges, page.path


_QUOTE = (
    "«For å få rett til sykepenger fra arbeidsgiveren må arbeidstakeren ha vært ansatt hos "
    "arbeidsgiveren i minst fire uker (opptjeningstid).»"
)
_SECTIONS = {
    "/": [
        "Et spørsmål du kan stille",
        "Koble til",
        "Hvor godt virker det?",
        "Kilder",
        "Hva det dekker — ærlig",
        "Åpen kildekode",
    ],
    "/en/": [
        "A question you can ask",
        "Connect",
        "How well does it work?",
        "Sources",
        "What it covers — honestly",
        "Open source",
    ],
    "/pl/": [
        "Pytanie, które możesz zadać",
        "Połącz",
        "Jak dobrze to działa?",
        "Źródła",
        "Co obejmuje — uczciwie",
        "Otwarty kod",
    ],
}


def _h2s(markup: str) -> list[str]:
    return [" ".join(part.split()) for part in re.findall(r"<h2>(.*?)</h2>", markup, re.S)]


def _rebased(world: World, root: Path, publication: bool, extra: dict[str, str]) -> World:
    """The same world, built from a fresh checkout carrying ``extra`` files."""
    checkout, commit = throwaway_checkout(root / "lovspor")
    for relative, text in extra.items():
        (checkout / relative).parent.mkdir(parents=True, exist_ok=True)
        (checkout / relative).write_text(text, encoding="utf-8")
    if extra:
        commit = commit_all(checkout, "extra")
    if publication:
        commit = add_publication(checkout)
    return world._replace(checkout=checkout, lovspor_commit=commit)


class TestLanding:
    """One page, six sections (owner decision 2026-10-07)."""

    @pytest.mark.parametrize("path", ["/", "/en/", "/pl/"])
    def test_the_sections_are_the_six_in_order(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        markup = _page(built[0], path)

        assert _h2s(markup) == _SECTIONS[path]
        assert markup.count("<h1>") == 1

    @pytest.mark.parametrize("path", ["/", "/en/", "/pl/"])
    def test_reads_the_two_counts_as_facts(
        self, built: tuple[Path, SiteBuildReport], world: World, path: str
    ) -> None:
        markup = _page(built[0], path)

        assert _fact_values(markup, "corpus.documents") == ["1"]
        assert _fact_values(markup, "code.tool_surface.tool_count") == [
            str(world.descriptor.tool_count)
        ]
        assert "<span data-literal>AGPL-3.0</span>" in markup
        assert "<span data-literal>NLOD 2.0</span>" in markup

    @pytest.mark.parametrize("path", ["/", "/en/", "/pl/"])
    def test_the_example_quotes_section_8_18_and_links_its_page(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        markup = _page(built[0], path)

        assert f"<blockquote><p>{_QUOTE}</p></blockquote>" in markup
        assert '<a href="/lov/folketrygdloven-ftrl/paragraf/8-18/">' in markup
        assert "<span data-literal>folketrygdloven § 8-99</span>" in markup
        assert "<span data-literal>§ 8-7</span>" in markup

    @pytest.mark.parametrize(
        ("path", "claim"),
        [
            ("/", "Som connector i Claude.ai og ChatGPT virker det i dag"),
            ("/en/", "As a connector in Claude.ai and ChatGPT it works today"),
            ("/pl/", "Jako konektor w Claude.ai i ChatGPT działa już dziś"),
        ],
    )
    def test_the_connector_works_today_when_the_release_attests_oauth(
        self, built: tuple[Path, SiteBuildReport], path: str, claim: str
    ) -> None:
        markup = _page(built[0], path)

        assert claim in markup
        assert "https://lovspor.no/mcp" in markup
        assert "Register automatically" in markup
        assert "claude mcp add lovverk -- uvx lovspor mcp" in markup
        assert 'data-status="planned"' not in markup
        assert "Privat beta" not in markup and "Private beta" not in markup
        assert not re.search(r'class="cta"[^>]*href="mailto:', markup)

    @pytest.mark.parametrize(
        ("path", "claim", "caveat"),
        [
            ("/", "virker det i dag", "ved denne utgivelsen er innloggingen ikke bekreftet"),
            ("/en/", "it works today", "at this release the sign-in is not attested"),
            ("/pl/", "działa już dziś", "w tym wydaniu logowanie nie zostało potwierdzone"),
        ],
    )
    def test_the_connector_claim_follows_the_oauth_comparison(
        self, world: World, tmp_path: Path, path: str, claim: str, caveat: str
    ) -> None:
        """The claim reads ``oauth_discovery_consistent``: a release whose
        probe did not see OAuth stops saying it works."""
        out = tmp_path / "site"
        world.build(out, world.observation(unobserved_transport("timeout")))
        markup = _page(out, path)

        assert claim not in markup
        assert caveat in markup
        assert _fact_values(markup, "hosted.comparisons.oauth_discovery_consistent") == ["unknown"]

    def test_the_oauth_reading_is_ledgered_for_the_landing(
        self, fresh_build: tuple[Path, SiteBuildReport]
    ) -> None:
        entries = [entry for entry in _facts(fresh_build[0])["facts"] if entry["page"] == "/"]

        assert {
            "page": "/",
            "artifact": "deployment-capabilities.json",
            "field": "state.comparisons.oauth_discovery_consistent",
            "kind": "hosted",
            "value": "true",
            "unobserved": None,
        } in entries

    def test_the_tool_count_is_a_code_fact_never_the_hosted_count(
        self, world: World, tmp_path: Path
    ) -> None:
        """Owner decision (2026-09-09): the landing renders the checkout
        descriptor's count. A served count that differs must not leak in."""
        observation = world.observation()
        observation["transport"]["authenticated"]["served_tool_count"] = 3
        observation["transport"]["authenticated"]["served_tool_surface_sha256"] = "e" * 64
        out = tmp_path / "site"
        world.build(out, observation)

        assert _fact_values(_page(out, "/"), "code.tool_surface.tool_count") == ["21"]
        assert "served_tool_count" not in _page(out, "/")


class TestLandingBenchmark:
    """LLHB values reach the landing only through ``PUBLICATION.json`` (ADR:706)."""

    @pytest.mark.parametrize(
        ("path", "control", "treatment"),
        [("/", "19,5", "12,0"), ("/en/", "19.5", "12.0")],
    )
    def test_the_values_are_facts_read_from_the_manifest(
        self, built: tuple[Path, SiteBuildReport], path: str, control: str, treatment: str
    ) -> None:
        markup = _page(built[0], path)
        rate = "llhb.citation_hallucination_rate"

        assert _fact_values(markup, f"{rate}.control_numerator") == ["42"]
        assert _fact_values(markup, f"{rate}.control_denominator") == ["215"]
        assert _fact_values(markup, f"{rate}.treatment_numerator") == ["30"]
        assert _fact_values(markup, f"{rate}.treatment_denominator") == ["249"]
        assert _fact_values(markup, f"{rate}.control_percent") == [control, control]
        assert _fact_values(markup, f"{rate}.treatment_percent") == [treatment, treatment]
        assert _fact_values(markup, "llhb.citation_accuracy.treatment_numerator") == ["431"]
        assert _fact_values(markup, "llhb.model.model") == ["claude-opus-5"]
        assert _fact_values(markup, "llhb.pair.cases") == ["250"]

    @pytest.mark.parametrize(
        ("path", "label", "resolved"),
        [
            ("/", "post hoc-diagnostisk resultat, ikke et bekreftende", "avgjorte tilfeller"),
            ("/en/", "post-hoc diagnostic result, not a confirmatory one", "resolved-case"),
        ],
    )
    def test_the_label_and_the_caveats_are_shown(
        self, built: tuple[Path, SiteBuildReport], path: str, label: str, resolved: str
    ) -> None:
        markup = _page(built[0], path)

        assert f'<span class="tag">{label}</span>' in markup
        assert resolved in markup
        assert _fact_values(markup, "llhb.no_invention_rate.treatment_denominator") == ["11"]
        assert _fact_values(markup, "llhb.c2_hallucination.treatment_numerator") == ["8"]
        assert _fact_values(markup, "llhb.stability.repeats") == ["5"]

    @pytest.mark.parametrize("path", ["/", "/en/"])
    def test_the_comparison_links_every_external_figure(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        markup = _page(built[0], path)

        for href in (
            "https://doi.org/10.1093/jla/laae003",
            "https://doi.org/10.1111/jels.12413",
            "https://arxiv.org/abs/2401.01301",
            "https://arxiv.org/abs/2405.20362",
        ):
            assert f'href="{href}"' in markup, href

    def test_every_named_file_is_hashed_into_site_facts(
        self, fresh_build: tuple[Path, SiteBuildReport]
    ) -> None:
        artifacts = {entry["id"]: entry["sha256"] for entry in _facts(fresh_build[0])["artifacts"]}
        manifest = PUBLICATION_FIXTURE.read_bytes()
        assert artifacts["benchmarks/llhb/PUBLICATION.json"] == _sha(manifest)

        for relative in {entry["source"] for entry in json.loads(manifest)["entries"]}:
            assert artifacts[relative] == _sha((_REPO / relative).read_bytes()), relative

    def test_without_a_manifest_the_section_is_absent(self, world: World, tmp_path: Path) -> None:
        out = tmp_path / "site"
        _rebased(world, tmp_path, publication=False, extra={}).build(out)

        assert "Hvor godt virker det?" not in _page(out, "/")
        assert "How well does it work?" not in _page(out, "/en/")
        assert "Jak dobrze to działa?" not in _page(out, "/pl/")
        assert not [e for e in _facts(out)["artifacts"] if e["id"].startswith("benchmarks/")]
        assert _h2s(_page(out, "/en/")) == [
            heading for heading in _SECTIONS["/en/"] if heading != "How well does it work?"
        ]

    @pytest.mark.parametrize(
        ("path", "limit"),
        [
            ("/", "Det fjerner ikke hallusinasjoner og garanterer ikke juridisk riktige svar."),
            ("/en/", "It does not eliminate hallucinations or guarantee legally correct answers."),
            (
                "/pl/",
                "Nie eliminuje halucynacji i nie gwarantuje prawnie poprawnych odpowiedzi.",
            ),
        ],
    )
    def test_the_limit_of_the_headline_does_not_depend_on_a_benchmark(
        self, world: World, tmp_path: Path, path: str, limit: str
    ) -> None:
        """The section used to carry it alone, under a headline that needs it."""
        out = tmp_path / "site"
        _rebased(world, tmp_path, publication=False, extra={}).build(out)

        assert limit in _page(out, path)

    def test_an_unlisted_report_changes_no_page(
        self, world: World, built: tuple[Path, SiteBuildReport], tmp_path: Path
    ) -> None:
        stray = {"benchmarks/llhb/results/reports/unlisted.json": '{"metrics": "not read"}'}
        out = tmp_path / "site"
        rebased = _rebased(world, tmp_path, publication=True, extra=stray)
        rebased.build(out)

        for page in emitted_pages():
            moved = _page(out, page.path).replace(rebased.lovspor_commit, world.lovspor_commit)
            assert moved == _page(built[0], page.path), page.path
        assert "unlisted" not in (out / "site-facts.json").read_text(encoding="utf-8")


_CHOOSERS = ("/connect/", "/en/connect/", "/pl/connect/")
_CLAUDE = ("/connect/claude/", "/en/connect/claude/", "/pl/connect/claude/")
_CHATGPT = ("/connect/chatgpt/", "/en/connect/chatgpt/", "/pl/connect/chatgpt/")
_GUIDES = (*_CLAUDE, *_CHATGPT)
_QUESTION = "«Hvor lenge må jeg ha jobbet for å få sykepenger fra arbeidsgiveren?»"


_CONNECT_SECTIONS = ("claude", "chatgpt", "claude-code", "vscode", "other", "start", "help")
_WALKED = {"claude": "2026-09-30", "chatgpt": "2026-09-30"}
_SECTION_WALKS = ("CLAUDE_CODE_HOSTED_WALKED_ON", "VSCODE_HOSTED_WALKED_ON")


def _section(markup: str, anchor: str) -> str:
    """The markup from ``<h2 id="anchor">`` up to the next ``<h2``."""
    return markup.split(f'<h2 id="{anchor}">', 1)[1].split("<h2", 1)[0]


class TestConnectPage:
    """/connect/ is one guide for every client (#648, owner request 2026-10-20):
    jump links, a section per client, three first questions and help. A
    section ships steps only for a procedure this repository records as run
    against the hosted service, and names when it was run; every other path
    is marked as not yet tested and offers no one-click link."""

    @pytest.mark.parametrize("path", _CHOOSERS)
    def test_carries_one_section_per_client_and_jump_links_to_each(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        markup = _page(built[0], path)
        jump = markup.split('<nav class="jump"', 1)[1].split("</nav>", 1)[0]

        for anchor in _CONNECT_SECTIONS:
            assert f'<h2 id="{anchor}">' in markup, (path, anchor)
            assert f'href="#{anchor}"' in jump, (path, anchor)
        assert markup.count("<h2") == len(_CONNECT_SECTIONS)

    @pytest.mark.parametrize("path", _CHOOSERS)
    def test_links_the_full_guide_of_each_registered_client(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        markup = _page(built[0], path)
        prefix = path.removesuffix("connect/")

        for slug in ("claude", "chatgpt"):
            assert f'href="{prefix}connect/{slug}/"' in _section(markup, slug), (path, slug)

    @pytest.mark.parametrize("path", _CHOOSERS)
    @pytest.mark.parametrize("slug", ["claude", "chatgpt"])
    def test_a_tested_section_carries_its_steps_and_its_walk_date_as_a_fact(
        self, built: tuple[Path, SiteBuildReport], path: str, slug: str
    ) -> None:
        section = _section(_page(built[0], path), slug)
        steps = section.split('<ol class="steps">', 1)[1].split("</ol>", 1)[0]

        assert "<code" in steps and "https://lovspor.no/mcp</code>" in steps
        assert steps.count("<li>") >= 3
        assert _fact_values(section, f"code.connect.{slug}.walked_on") == [_WALKED[slug]]

    def test_the_walk_dates_are_ledgered_against_the_hashed_client_registry(
        self, fresh_build: tuple[Path, SiteBuildReport]
    ) -> None:
        facts = _facts(fresh_build[0])
        entries = [
            entry
            for entry in facts["facts"]
            if entry["page"] in _CHOOSERS and entry["field"].startswith("CLIENT_REGISTRY.")
        ]

        assert {(e["page"], e["field"], e["value"]) for e in entries} == {
            (page, f"CLIENT_REGISTRY.{slug}.walked_on", walked)
            for page in _CHOOSERS
            for slug, walked in _WALKED.items()
        }
        assert {(e["kind"], e["artifact"]) for e in entries} == {
            ("code", "src/lovspor/site/routes.py")
        }
        artifacts = {entry["id"]: entry["sha256"] for entry in facts["artifacts"]}
        routes = _REPO / "src" / "lovspor" / "site" / "routes.py"
        assert artifacts["src/lovspor/site/routes.py"] == _sha(routes.read_bytes())

    @pytest.mark.parametrize("path", _CHOOSERS)
    def test_the_hosted_claude_code_section_carries_its_steps_and_walk_date(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        section = _section(_page(built[0], path), "claude-code")
        hosted = section.split('<h3 id="claude-code-hosted">', 1)[1]
        steps = hosted.split('<ol class="steps">', 1)[1].split("</ol>", 1)[0]

        assert "data-pending" not in hosted
        assert _fact_values(hosted, "code.connect.claude-code.walked_on") == ["2026-10-30"]
        assert "<code>/mcp</code>" in steps and "Authentication successful" in steps
        assert steps.count("<li>") == 4
        assert "claude mcp add --transport http lovverk https://lovspor.no/mcp" in hosted
        assert "claude mcp add lovverk -- uvx lovspor mcp" in section

    @pytest.mark.parametrize("path", _CHOOSERS)
    def test_the_vscode_section_carries_its_steps_walk_date_and_the_unreached_warning(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        section = _section(_page(built[0], path), "vscode")
        steps = section.split('<ol class="steps">', 1)[1].split("</ol>", 1)[0]

        assert "MCP: Add Server" in steps and "<strong>Agent</strong>" in steps
        assert "https://lovspor.no/mcp</code>" in steps and steps.count("<li>") == 5
        assert _fact_values(section, "code.connect.vscode.walked_on") == ["2026-10-30"]
        assert "data-pending" not in section
        assert section.rsplit("</ol>", 1)[1].count("lovverk") >= 2

    @pytest.mark.parametrize(
        ("path", "tool_check", "unreached", "retry"),
        [
            (
                "/connect/",
                "Sjekk at svaret viser et verktøysteg.",
                "svarte likevel uten å kalle lovverk",
                "logg inn på nytt og spør igjen",
            ),
            (
                "/en/connect/",
                "Check that the answer shows a tool step.",
                "answered anyway, without calling lovverk",
                "sign in again and ask again",
            ),
            (
                "/pl/connect/",
                "Sprawdź, czy odpowiedź pokazuje krok z narzędziem.",
                "odpowiedział bez wywołania lovverk",
                "zaloguj się ponownie i zapytaj jeszcze raz",
            ),
        ],
    )
    def test_vscode_warns_about_answers_without_tool_calls_and_gives_recovery(
        self,
        built: tuple[Path, SiteBuildReport],
        path: str,
        tool_check: str,
        unreached: str,
        retry: str,
    ) -> None:
        """docs/mcp.md records a plausible answer despite no CallToolRequest (#729)."""
        markup = _page(built[0], path)
        warning = _section(markup, "vscode").split("</ol>", 1)[1]

        assert tool_check in warning
        assert unreached in warning
        assert retry in warning
        assert "VS Code" not in _section(markup, "other")

    @pytest.mark.parametrize("path", _CHOOSERS)
    def test_offers_no_one_click_link_and_no_client_config_it_has_not_run(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        markup = _page(built[0], path)
        hrefs = re.findall(r'href="([^"]*)"', markup)

        for href in hrefs:
            assert not href.startswith(("cursor:", "vscode:", "vscode-insiders:")), href
            assert "claude.ai/" not in href and "chatgpt.com" not in href, href
        for config in ("mcp.json", "settings.json", "config.toml"):
            assert config not in markup, (path, config)

    @pytest.mark.parametrize("path", _CHOOSERS)
    def test_every_address_and_command_is_selectable_in_one_click(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        """The site runs no script (ADR-0014), so a copy button is not possible
        here; a block that selects whole on one click is the no-script half."""
        markup = _page(built[0], path)

        assert markup.count("<pre") == markup.count('<pre class="copyable">')
        assert markup.count('<pre class="copyable">') == 2
        assert '<code class="copyable">https://lovspor.no/mcp</code>' in markup

    def test_an_unverified_client_is_named_untested_rather_than_given_steps(
        self, built: tuple[Path, SiteBuildReport]
    ) -> None:
        """Cursor and Codex have no procedure in this repository. The
        page says so; it does not write one down (CLAUDE.md, a claim carries
        its evidence)."""
        out, _ = built
        for path, wording in (
            ("/connect/", "Ingen testet framgangsmåte"),
            ("/en/connect/", "No tested procedure"),
            ("/pl/connect/", "Brak sprawdzonej procedury"),
        ):
            section = _section(_page(out, path), "other")

            assert wording in section, path
            assert '<ol class="steps">' not in section, path
            for client in ("Cursor", "Codex"):
                assert client in section, (path, client)

    @pytest.mark.parametrize("path", _CHOOSERS)
    def test_starts_with_three_questions_that_link_the_text_they_rest_on(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        section = _section(_page(built[0], path), "start")

        assert section.count('<p class="panel">') == 3
        assert '<a href="/lov/folketrygdloven-ftrl/paragraf/8-18/">' in section
        assert '<a href="/forskrift/byggteknisk-forskrift-tek17/paragraf/12-7/">' in section
        assert "<span data-literal>folketrygdloven § 8-99</span>" in section

    @pytest.mark.parametrize("path", _CHOOSERS)
    def test_help_points_to_status_the_docs_and_the_contact(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        section = _section(_page(built[0], path), "help")
        prefix = path.removesuffix("/connect/")

        assert f'href="{prefix}/status/"' in section
        assert f'href="{prefix}/docs/"' in section
        assert "Authorization failed" in section
        assert '<a href="mailto:kontakt@lovspor.no">kontakt@lovspor.no</a>' in section

    @pytest.mark.parametrize("path", _CHOOSERS)
    def test_states_no_plan_or_tier_the_sources_do_not_state(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        text = _text(_page(built[0], path))

        for plan in ("Pro", "Plus", "Team", "Enterprise", "Max", "Free"):
            assert not re.search(rf"\b{plan}\b", text), (path, plan)

    @pytest.mark.parametrize("path", (*_CHOOSERS, *_GUIDES))
    def test_makes_no_hosted_claim_and_names_the_contact_address(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        """A procedure page states no observation of the running service:
        the hosted reading lives on /status/ and nowhere else."""
        markup = _page(built[0], path)

        assert 'data-kind="hosted"' not in markup
        assert '<a href="mailto:kontakt@lovspor.no">kontakt@lovspor.no</a>' in markup
        assert '<span class="tag" data-status="current">' in markup

    @pytest.mark.parametrize("stem", ["/connect/", "/connect/claude/", "/connect/chatgpt/"])
    def test_all_three_languages_carry_the_same_sections(
        self, built: tuple[Path, SiteBuildReport], stem: str
    ) -> None:
        """The English and Polish pages are full translations, not summaries."""
        out, _ = built
        shapes = {
            tuple(re.findall(r"<h[23][^>]*>", _page(out, f"{prefix}{stem}")))
            for prefix in ("", "/en", "/pl")
        }

        assert len(shapes) == 1, stem


class TestConnectGuides:
    """``/connect/claude/`` and ``/connect/chatgpt/``: what the connector is,
    numbered steps with the exact address, the sign-in screen, a first
    question, troubleshooting. Every step is one this repository records as
    run on 2026-09-30 (docs/mcp.md); no menu path is written that the
    sources do not state."""

    @pytest.mark.parametrize("path", _GUIDES)
    def test_numbered_steps_carry_the_exact_server_address(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        markup = _page(built[0], path)
        steps = markup.split('<ol class="steps">', 1)[1].split("</ol>", 1)[0]

        assert "<code>https://lovspor.no/mcp</code>" in steps
        assert steps.count("<li>") >= 3

    @pytest.mark.parametrize("path", _CLAUDE)
    def test_the_claude_guide_carries_the_choices_that_decided_success(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        steps = _page(built[0], path).split('<ol class="steps">', 1)[1].split("</ol>", 1)[0]

        assert "Sign in now" in steps
        assert "Register automatically" in steps
        assert "Use Claude's published identity" in _page(built[0], path)

    @pytest.mark.parametrize("path", _CHATGPT)
    def test_the_chatgpt_guide_turns_on_developer_mode_first_and_picks_oauth(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        steps = _page(built[0], path).split('<ol class="steps">', 1)[1].split("</ol>", 1)[0]

        assert "developer mode" in steps
        assert "<strong>OAuth</strong>" in steps
        assert steps.index("developer mode") < steps.index("https://lovspor.no/mcp")
        assert "Register automatically" not in steps

    @pytest.mark.parametrize("path", _GUIDES)
    def test_says_what_the_sign_in_screen_is_and_asks_for_no_secret(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        markup = _page(built[0], path)
        prefix = path.split("/connect/", 1)[0]

        assert "WorkOS" in markup
        assert f'href="{prefix}/privacy/"' in markup
        assert "token" not in _text(markup).lower()

    @pytest.mark.parametrize("path", _GUIDES)
    def test_the_first_question_is_the_section_8_18_example(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        markup = _page(built[0], path)

        assert _QUESTION in markup
        assert '<a href="/lov/folketrygdloven-ftrl/paragraf/8-18/">' in markup
        assert "<span data-literal>folketrygdloven § 8-99</span>" in markup

    @pytest.mark.parametrize("path", _GUIDES)
    def test_troubleshooting_points_to_status_and_to_the_contact(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        markup = _page(built[0], path)
        prefix = path.split("/connect/", 1)[0]

        assert f'href="{prefix}/status/"' in markup
        assert "Authorization failed" in markup

    @pytest.mark.parametrize("path", _CLAUDE)
    def test_the_local_copy_stays_on_the_claude_guide(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        markup = _page(built[0], path)

        assert "uvx lovspor fetch-corpus" in markup
        assert "claude mcp add lovverk -- uvx lovspor mcp" in markup
        assert "claude_desktop_config.json" in markup

    @pytest.mark.parametrize("path", _CHATGPT)
    def test_the_chatgpt_guide_offers_no_local_recipe_of_its_own(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        markup = _page(built[0], path)
        prefix = path.split("/connect/", 1)[0]

        assert "<pre>" not in markup
        assert f'href="{prefix}/connect/claude/"' in markup

    @pytest.mark.parametrize("path", _GUIDES)
    def test_states_no_plan_or_tier_the_sources_do_not_state(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        """No document in this repository says which Claude or ChatGPT plan a
        custom connector needs, so a guide names none."""
        text = _text(_page(built[0], path))

        for plan in ("Pro", "Plus", "Team", "Enterprise", "Max"):
            assert not re.search(rf"\b{plan}\b", text), (path, plan)

    @pytest.mark.parametrize(
        ("path", "guides"),
        [
            ("/", ('href="/connect/claude/"', 'href="/connect/chatgpt/"')),
            ("/en/", ('href="/en/connect/claude/"', 'href="/en/connect/chatgpt/"')),
            ("/pl/", ('href="/pl/connect/claude/"', 'href="/pl/connect/chatgpt/"')),
        ],
    )
    def test_the_landing_links_both_guides(
        self, built: tuple[Path, SiteBuildReport], path: str, guides: tuple[str, ...]
    ) -> None:
        markup = _page(built[0], path)

        for href in guides:
            assert href in markup, (path, href)


class TestNoTokenAccess:
    """Owner decision 2026-10-07: the hosted service is reached through a
    connector with OAuth sign-in only. No page that tells a reader how to get
    in offers a token, a bearer header or a request for one. Owner decision
    2026-10-08: the privacy and terms pages say nothing of tokens either."""

    _ACCESS_PAGES = (
        "/",
        "/en/",
        "/connect/",
        "/en/connect/",
        "/docs/",
        "/en/docs/",
        "/privacy/",
        "/en/privacy/",
        "/terms/",
        "/en/terms/",
        "/pl/",
        "/pl/connect/",
        "/pl/docs/",
        "/pl/privacy/",
        "/pl/terms/",
        *_GUIDES,
    )

    @pytest.mark.parametrize("path", _ACCESS_PAGES)
    def test_no_access_page_mentions_a_token_or_a_bearer_header(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        text = _text(_page(built[0], path)).lower()

        assert "token" not in text, path
        assert "bearer" not in text, path
        assert "--header" not in text, path

    def test_no_page_offers_a_token_or_asks_for_access_by_email(
        self, built: tuple[Path, SiteBuildReport]
    ) -> None:
        for page in emitted_pages():
            markup = _page(built[0], page.path)
            assert "YOUR_TOKEN" not in markup, page.path
            assert "beta-token" not in markup and "beta token" not in markup, page.path
            assert "subject=lovspor%20tilgang" not in markup, page.path
            assert "subject=lovspor%20access" not in markup, page.path

    @pytest.mark.parametrize(
        ("path", "wording"),
        [
            ("/", "Den driftede connectoren er ikke tilgjengelig akkurat nå"),
            ("/en/", "The hosted connector is unavailable right now"),
            ("/pl/", "Hostowany konektor jest teraz niedostępny"),
        ],
    )
    def test_an_unattested_release_points_to_running_it_locally(
        self, world: World, tmp_path: Path, path: str, wording: str
    ) -> None:
        out = tmp_path / "site"
        world.build(out, world.observation(unobserved_transport("timeout")))
        markup = _page(out, path)

        assert wording in markup
        assert "claude mcp add lovverk -- uvx lovspor mcp" in markup
        assert "token" not in _text(markup).lower()


class TestAboutPage:
    """/about/ is the first URL a stranger guesses after an announcement; a
    published "not yet" placeholder there read as an unfinished product (site
    audit 2026-10-22, B1). It is a written page in every language, gathering
    only what the other pages already state: the operator, both repositories,
    every licence, the contact address — and no number outside a literal."""

    @pytest.mark.parametrize("path", ["/about/", "/en/about/", "/pl/about/"])
    def test_is_a_current_page_naming_the_operator_the_repos_and_the_licences(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        markup = _page(built[0], path)

        assert '<span class="tag" data-status="current">' in markup
        assert 'data-status="planned"' not in markup
        assert "ikke publisert ennå" not in markup
        assert "not published yet" not in markup
        assert "Bartosz Kobyliński" in markup
        assert '<a href="mailto:kontakt@lovspor.no">kontakt@lovspor.no</a>' in markup
        for repo in ("lovspor", "lovverk"):
            assert f'<a href="https://github.com/bartoszkobylinski/{repo}">' in markup
        for licence in ("NLOD 2.0", "åndsverkloven § 14", "AGPL-3.0", "CC0 1.0"):
            assert f"<span data-literal>{licence}</span>" in markup

    def test_is_linked_from_the_site_footer_in_every_language(
        self, built: tuple[Path, SiteBuildReport]
    ) -> None:
        for path, href in (("/", "/about/"), ("/en/", "/en/about/"), ("/pl/", "/pl/about/")):
            assert f'<a href="{href}">' in _page(built[0], path), path


class TestLegalPages:
    """/privacy/ and /terms/ back the OAuth consent screen: they are written
    pages in both languages, name the operator's contact address, and each
    processing party the code sends data to (owner decision 2026-09-30)."""

    _PATHS = (
        "/privacy/",
        "/en/privacy/",
        "/pl/privacy/",
        "/terms/",
        "/en/terms/",
        "/pl/terms/",
    )

    @pytest.mark.parametrize("path", _PATHS)
    def test_no_token_revision_updates_the_visible_date(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        """The 2026-10-08 owner decision updates both legal pages and twins."""
        date = {"/en/": "8 October 2026", "/pl/": "8 października 2026"}.get(
            path[:4], "8. oktober 2026"
        )
        markup = _page(built[0], path)

        assert f"<span data-literal>{date}</span>" in markup
        assert date in _text(markup)

    @pytest.mark.parametrize(
        ("path", "phrases"),
        [
            (
                "/privacy/",
                (
                    "krever innlogging med konto",
                    "logger du inn hos WorkOS",
                    "et signert tilgangsbevis fra WorkOS",
                    "bruker bare brukeridentifikatoren i det, ikke navn eller e-post",
                    "Bruken telles per bruker for å håndheve kvotene",
                    "Vil du slette kontoen din, skriv til kontakt@lovspor.no",
                ),
            ),
            (
                "/en/privacy/",
                (
                    "requires signing in with an account",
                    "you sign in with WorkOS",
                    "a signed access credential from WorkOS",
                    "uses only the user identifier in it, not your name or email",
                    "Usage is counted per user to enforce the quotas",
                    "To delete your account, write to kontakt@lovspor.no",
                ),
            ),
            (
                "/pl/privacy/",
                (
                    "wymaga logowania na konto",
                    "logujesz się przez WorkOS",
                    "podpisane poświadczenie dostępu",
                    "używa z niego tylko identyfikatora użytkownika, a nie imienia",
                    "Użycie jest liczone per użytkownik, żeby egzekwować limity",
                    "Aby usunąć konto, napisz na kontakt@lovspor.no",
                ),
            ),
        ],
    )
    def test_privacy_describes_the_remaining_account_sign_in(
        self, built: tuple[Path, SiteBuildReport], path: str, phrases: tuple[str, ...]
    ) -> None:
        """Removing issued credentials must preserve the WorkOS-only disclosure."""
        text = _text(_page(built[0], path))

        for phrase in phrases:
            assert phrase in text, (path, phrase)

    @pytest.mark.parametrize(
        ("path", "phrases", "docs_path"),
        [
            (
                "/terms/",
                (
                    "Konto og rimelig bruk",
                    "Innloggingen din er personlig; ikke del den med andre",
                    "Hver bruker har kvoter",
                    "Kontoer som misbrukes eller truer driften, kan bli stengt",
                ),
                "/docs/",
            ),
            (
                "/en/terms/",
                (
                    "Accounts and fair use",
                    "Your sign-in is personal; do not share it",
                    "Every user has quotas",
                    "Accounts that are misused or threaten the operation of the service "
                    "may be suspended",
                ),
                "/en/docs/",
            ),
            (
                "/pl/terms/",
                (
                    "Konta i uczciwe korzystanie",
                    "Twoje logowanie jest osobiste; nie udostępniaj go innym",
                    "Każdy użytkownik ma limity",
                    "Konta, które są nadużywane lub zagrażają działaniu usługi, mogą zostać "
                    "zawieszone",
                ),
                "/pl/docs/",
            ),
        ],
    )
    def test_terms_preserve_account_fair_use_after_token_removal(
        self,
        built: tuple[Path, SiteBuildReport],
        path: str,
        phrases: tuple[str, ...],
        docs_path: str,
    ) -> None:
        markup = _page(built[0], path)
        text = _text(markup)

        for phrase in phrases:
            assert phrase in text, (path, phrase)
        assert f'href="{docs_path}"' in markup

    @pytest.mark.parametrize("path", _PATHS)
    def test_is_a_current_page_with_the_contact_address(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        out, _ = built
        markup = _page(out, path)

        assert '<span class="tag" data-status="current">' in markup
        assert 'data-status="planned"' not in markup
        assert "ikke publisert ennå" not in markup
        assert '<a href="mailto:kontakt@lovspor.no">kontakt@lovspor.no</a>' in markup

    @pytest.mark.parametrize("path", ["/privacy/", "/en/privacy/", "/pl/privacy/"])
    def test_privacy_names_every_party_the_code_sends_data_to(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        text = _text(_page(built[0], path))

        for party in ("WorkOS", "OpenAI", "DigitalOcean", "Cloudflare", "Datatilsynet"):
            assert party in text, (path, party)
        assert "semantic_search" in text
        assert 'href="/lov/personopplysningsloven/"' in _page(built[0], path)

    @pytest.mark.parametrize(
        ("path", "phrase"),
        [
            ("/privacy/", "ingen søketekst, ingen brukeridentifikatorer og ingen IP-adresser"),
            ("/en/privacy/", "no query text, no user identifiers and no IP addresses"),
            (
                "/pl/privacy/",
                "nie zawiera treści zapytań, identyfikatorów użytkowników ani adresów IP",
            ),
        ],
    )
    def test_privacy_says_the_hourly_usage_summary_is_aggregate_only(
        self, built: tuple[Path, SiteBuildReport], path: str, phrase: str
    ) -> None:
        """lovspor.usage_metrics writes an hourly summary to the journal (#479);
        the page must say so, and say what it cannot contain."""
        assert phrase in _text(_page(built[0], path))

    @pytest.mark.parametrize("path", ["/terms/", "/en/terms/", "/pl/terms/"])
    def test_terms_carry_the_licences_and_the_not_legal_advice_line(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        text = _text(_page(built[0], path))

        for phrase in ("NLOD 2.0", "Lovdata", "AGPL-3.0"):
            assert phrase in text, (path, phrase)

    def test_both_languages_carry_the_same_sections(
        self, built: tuple[Path, SiteBuildReport]
    ) -> None:
        out, _ = built
        for path in ("/privacy/", "/terms/"):
            assert _page(out, path).count("<h2>") == _page(out, f"/en{path}").count("<h2>")
            assert _page(out, path).count("<h2>") == _page(out, f"/pl{path}").count("<h2>")

    def test_the_sitemap_lists_both_pages_in_both_languages(
        self, built: tuple[Path, SiteBuildReport]
    ) -> None:
        out, _ = built
        sitemap = (out / "sitemap-site.xml").read_text(encoding="utf-8")

        for path in self._PATHS:
            assert f"<loc>{SITE_ORIGIN}{path}</loc>" in sitemap, path

    @pytest.mark.parametrize("prefix", ["", "/en", "/pl"])
    def test_the_site_footer_links_both_pages_in_the_page_language(
        self, built: tuple[Path, SiteBuildReport], prefix: str
    ) -> None:
        footer = _page(built[0], f"{prefix}/").split("<footer>", 1)[1]

        assert f'href="{prefix}/privacy/"' in footer
        assert f'href="{prefix}/terms/"' in footer


class TestObservatory:
    def test_main_text_is_the_hand_written_page_verbatim(
        self, built: tuple[Path, SiteBuildReport]
    ) -> None:
        out, _ = built
        golden = _text(_GOLDEN_OBSERVATORY.read_text(encoding="utf-8"))
        # The one substitution since the migration (owner decision 2026-10-07):
        # the public contact address replaced the owner's private one.
        golden = golden.replace("bartosz.kobylinski@gmail.com", _CONTACT)

        assert _text(_page(out, "/observatory/")) == golden
        assert f'href="mailto:{_CONTACT}?subject=lovspor-observatory"' in _page(
            out, "/observatory/"
        )

    def test_has_no_twin_and_carries_the_norwegian_chrome(
        self, built: tuple[Path, SiteBuildReport]
    ) -> None:
        out, _ = built
        markup = _page(out, "/observatory/")

        assert not (out / "en" / "observatory").exists()
        assert "hreflang" not in markup
        assert "Om roboten vår" in markup


class TestStatusPage:
    def test_site_facts_preserve_the_companion_schema(
        self, built: tuple[Path, SiteBuildReport]
    ) -> None:
        out, _ = built
        facts = _facts(out)

        assert set(facts) == {
            "schema_version",
            "engine_version",
            "corpus_commit",
            "corpus_commit_time",
            "lovspor_commit",
            "site_manifest_sha256",
            "toolchain",
            "release_key",
            "release_content_id",
            "capability_sha256",
            "capability",
            "artifacts",
            "facts",
        }
        assert all(set(artifact) == {"id", "sha256"} for artifact in facts["artifacts"])
        capability = facts["capability"]
        assert set(capability) == {
            "expected_runtime_identity",
            "observed_runtime_identity",
            "comparisons",
            "hosted_state",
            "process",
            "transport",
        }
        assert set(capability["process"]) == {"status", "reason", "observed_at"}
        assert set(capability["transport"]) == {
            "status",
            "reason",
            "observed_at",
            "authenticated",
        }
        assert set(capability["transport"]["authenticated"]) == {"status", "reason"}

    def test_shows_corpus_facts_hosted_state_and_the_five_comparisons_verbatim(
        self, built: tuple[Path, SiteBuildReport], world: World
    ) -> None:
        out, _ = built
        for path in ("/status/", "/en/status/"):
            markup = _page(out, path)

            assert _fact_values(markup, "corpus.commit") == [world.corpus_commit]
            assert _fact_values(markup, "corpus.commit_time") == ["2026-02-01T00:00:00+00:00"]
            assert _fact_values(markup, "corpus.documents") == ["1"]
            assert _fact_values(markup, "code.lovspor_commit") == [world.lovspor_commit]
            assert _fact_values(markup, "hosted.state") == ["available"]
            for name in (
                "runtime_tree_match",
                "environment_match",
                "tool_surface_match",
                "transport_surface_match",
                "oauth_discovery_consistent",
            ):
                assert _fact_values(markup, f"hosted.comparisons.{name}") == ["true"], name
            assert _fact_values(markup, "hosted.process.status") == ["observed"]
            assert _fact_values(markup, "hosted.transport.status") == ["observed"]
            assert _fact_values(markup, "hosted.process.observed_at") == [OBSERVED_AT]
            assert _fact_values(markup, "hosted.transport.observed_at") == [OBSERVED_AT]

    def test_shows_the_three_tool_counts_under_their_kinds(
        self, built: tuple[Path, SiteBuildReport]
    ) -> None:
        out, _ = built
        markup = _page(out, "/status/")

        assert (
            '<span data-fact="hosted.transport.authenticated.served_tool_count" '
            'data-kind="hosted">17</span>'
        ) in markup
        assert '<span data-fact="hosted.process.tool_count" data-kind="hosted">17</span>' in markup
        assert '<span data-fact="code.tool_surface.tool_count" data-kind="code">21</span>' in markup

    def test_manifest_hash_is_shown_and_not_linked(
        self, built: tuple[Path, SiteBuildReport], world: World
    ) -> None:
        out, _ = built
        markup = _page(out, "/status/")
        manifest_sha = _sha((world.corpus_site / "site-manifest.json").read_bytes())

        assert _fact_values(markup, "corpus.manifest_sha256") == [manifest_sha]
        assert "/site-manifest.json" not in markup

    def test_served_and_process_counts_differ_and_both_are_shown(
        self, world: World, tmp_path: Path
    ) -> None:
        observation = world.observation()
        observation["transport"]["authenticated"]["served_tool_count"] = 16
        observation["transport"]["authenticated"]["served_tool_surface_sha256"] = "e" * 64
        out = tmp_path / "site"

        report = world.build(out, observation)

        markup = _page(out, "/status/")
        assert report.hosted_state == "unavailable"
        assert _fact_values(markup, "hosted.transport.authenticated.served_tool_count") == ["16"]
        assert _fact_values(markup, "hosted.process.tool_count") == ["17"]
        assert _fact_values(markup, "code.tool_surface.tool_count") == ["21"]
        assert _fact_values(markup, "hosted.comparisons.transport_surface_match") == ["false"]
        assert _fact_values(markup, "hosted.state") == ["unavailable"]

    def test_process_and_checkout_surfaces_differ(self, world: World, tmp_path: Path) -> None:
        observation = world.observation()
        observation["process"]["tool_surface_sha256"] = "e" * 64
        observation["process"]["tool_count"] = 16
        observation["transport"]["authenticated"]["served_tool_surface_sha256"] = "e" * 64
        observation["transport"]["authenticated"]["served_tool_count"] = 16
        out = tmp_path / "site"
        world.build(out, observation)
        markup = _page(out, "/status/")

        assert _fact_values(markup, "hosted.comparisons.tool_surface_match") == ["false"]
        assert _fact_values(markup, "hosted.comparisons.transport_surface_match") == ["true"]
        assert _fact_values(markup, "hosted.process.tool_count") == ["16"]
        assert _fact_values(markup, "code.tool_surface.tool_count") == ["21"]


class TestDocsPage:
    """The written /docs/ page: counts through the ledger, tool names pinned
    to the checkout's own descriptor, and no hosted claim."""

    @pytest.mark.parametrize("path", ["/docs/", "/en/docs/", "/pl/docs/"])
    def test_local_regulations_document_the_opt_in_and_observed_status(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        """The audit correction names the separate dataset and its limits."""
        markup = _page(built[0], path)

        assert "<code>lokale-forskrifter</code>" in markup
        assert '<code>dataset="lokale-forskrifter"</code>' in markup
        assert "<code>asserted: false</code>" in markup
        assert "<span data-literal>åndsverkloven § 14</span>" in markup

    @pytest.mark.parametrize("path", ["/docs/", "/en/docs/", "/pl/docs/"])
    def test_the_counts_are_facts_never_typed_numbers(
        self, built: tuple[Path, SiteBuildReport], world: World, path: str
    ) -> None:
        out, _ = built
        markup = _page(out, path)

        assert _fact_values(markup, "code.tool_surface.tool_count") == [
            str(world.descriptor.tool_count)
        ]
        assert _fact_values(markup, "corpus.documents") == ["1"]

    @pytest.mark.parametrize("path", ["/docs/", "/en/docs/", "/pl/docs/"])
    def test_every_tool_it_names_is_a_tool_the_checkout_serves(
        self, built: tuple[Path, SiteBuildReport], world: World, path: str
    ) -> None:
        """The prose names the tools; the descriptor decides which exist. The
        count is ledgered but a name is not, so a tool added, removed or
        renamed has to turn this red rather than leave the page quietly
        wrong."""
        out, _ = built
        named = set(re.findall(r"<code>([a-z][a-z_]*)</code>", _page(out, path)))

        assert named == set(world.descriptor.names)

    @pytest.mark.parametrize("path", ["/docs/", "/en/docs/", "/pl/docs/"])
    def test_makes_no_hosted_claim_and_sends_the_reader_to_status(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        """This page describes the surface; /status/ reports the observation
        of it. Keeping hosted facts off it is exactly what makes it invariant
        under a changed observation (TestDegradation)."""
        out, _ = built
        markup = _page(out, path)

        assert 'data-kind="hosted"' not in markup
        assert '<span class="tag" data-status="current">' in markup
        assert "/status/" in markup

    def test_states_what_it_will_not_answer_in_both_languages(
        self, built: tuple[Path, SiteBuildReport]
    ) -> None:
        """The English page is a full translation, not a summary."""
        out, _ = built
        nb, en, pl = _page(out, "/docs/"), _page(out, "/en/docs/"), _page(out, "/pl/docs/")

        assert "Ikke juridisk rådgivning" in nb
        assert "Not legal advice" in en
        assert "To nie porada prawna" in pl
        assert nb.count("<h2>") == en.count("<h2>") == pl.count("<h2>")


_DEGRADED = {
    "process unobserved": (unobserved_process("timeout"), "timeout", "unknown"),
    "transport unobserved": (unobserved_transport("network"), "network", "unknown"),
    "credential rejected": (
        unobserved_authenticated("probe_credential_rejected"),
        "probe_credential_rejected",
        "unknown",
    ),
    "readyz 503": (readyz_503(), "not_ready", "unavailable"),
}


class TestDegradation:
    @pytest.mark.parametrize("case", sorted(_DEGRADED))
    def test_unobserved_hosted_values_degrade_with_reason_and_time(
        self, world: World, tmp_path: Path, case: str
    ) -> None:
        base, reason, hosted_state = _DEGRADED[case]
        out = tmp_path / "site"

        report = world.build(out, world.observation(base))

        assert report.hosted_state == hosted_state
        for path, wording in (
            ("/status/", "ikke attestert ved denne utgivelsen — uobservert"),
            ("/en/status/", "not attested at this release — unobserved"),
            ("/pl/status/", "niepotwierdzone w tym wydaniu — brak obserwacji"),
        ):
            markup = _page(out, path)
            assert _fact_values(markup, "hosted.state") == [hosted_state]
            degraded = [
                value
                for value in re.findall(r'data-kind="hosted">(.*?)</span>', markup)
                if wording in value
            ]
            assert degraded, (case, path)
            assert all(f"({reason})" in value and OBSERVED_AT in value for value in degraded)
            assert not _LIVE_CLAIMS.search(markup), (case, path)
            # A hosted value never degrades to a zero. Corpus zeros (#1237: the
            # throwaway corpus holds no regulation) are measured, not degraded.
            assert 'data-kind="hosted">0</span>' not in markup
            assert 'data-kind="hosted"></span>' not in markup

    def test_a_missing_credential_is_unknown_never_unavailable(
        self, world: World, tmp_path: Path
    ) -> None:
        out = tmp_path / "site"
        observation = world.observation(unobserved_authenticated("probe_credential_missing"))
        report = world.build(out, observation)

        assert report.hosted_state == "unknown"
        assert _fact_values(
            _page(out, "/status/"), "hosted.comparisons.transport_surface_match"
        ) == ["unknown"]

    def test_pages_without_hosted_facts_do_not_move_with_the_observation(
        self, world: World, tmp_path: Path
    ) -> None:
        one, two = tmp_path / "one", tmp_path / "two"
        world.build(one)
        world.build(two, world.observation(unobserved_transport("timeout")))

        for path in (
            "/observatory/",
            "/connect/",
            "/en/connect/",
            "/docs/",
            "/en/docs/",
            "/pl/connect/",
            "/pl/docs/",
            *_GUIDES,
        ):
            assert _page(one, path) == _page(two, path), path
        assert _page(one, "/status/") != _page(two, "/status/")
        assert _page(one, "/") != _page(two, "/")


class TestDeterminism:
    def test_two_builds_of_the_same_inputs_are_byte_identical(
        self, world: World, tmp_path: Path
    ) -> None:
        one, two = tmp_path / "one", tmp_path / "two"
        report_one = world.build(one)
        report_two = world.build(two)

        assert report_one.release_key == report_two.release_key
        assert _files(one) == _files(two)
        for name in sorted(_files(one)):
            assert (one / name).read_bytes() == (two / name).read_bytes(), name
        assert release_content_id(world.corpus_site, one) == release_content_id(
            world.corpus_site, two
        )

    def test_an_observed_at_only_change_moves_the_bytes_but_not_the_key(
        self, world: World, tmp_path: Path
    ) -> None:
        """The two identifiers answer different questions (ADR:2329-2340)."""
        one, two = tmp_path / "one", tmp_path / "two"
        observation = world.observation()
        observation["process"]["observed_at"] = "2026-01-02T00:00:00Z"
        report_one = world.build(one)
        report_two = world.build(two, observation)

        assert report_one.release_key == report_two.release_key
        assert _page(one, "/status/") != _page(two, "/status/")
        assert release_content_id(world.corpus_site, one) != release_content_id(
            world.corpus_site, two
        )
        assert _facts(one)["release_key"] == _facts(two)["release_key"]

    def test_the_fingerprint_is_recomputable_and_recorded_with_its_components(
        self, world: World, fresh_build: tuple[Path, SiteBuildReport]
    ) -> None:
        out, _ = fresh_build
        toolchain = toolchain_fingerprint(world.checkout)
        recorded = _facts(out)["toolchain"]

        assert recorded["fingerprint"] == toolchain.fingerprint
        assert recorded["interpreter"] == toolchain.interpreter.model_dump()
        assert recorded["jinja2_version"] == toolchain.jinja2_version
        assert recorded["uv_lock_sha256"] == _sha((world.checkout / "uv.lock").read_bytes())


class TestSiteFacts:
    def test_provenance_is_complete(
        self, world: World, fresh_build: tuple[Path, SiteBuildReport]
    ) -> None:
        out, report = fresh_build
        facts = _facts(out)
        document = json.loads((out / "deployment-capabilities.json").read_text(encoding="utf-8"))
        observation = Observation.model_validate(document["observation"])
        comparisons = derive_comparisons(
            observation, Checkout.model_validate(document["state"]["checkout"])
        )

        assert facts["schema_version"] == "1"
        assert facts["lovspor_commit"] == world.lovspor_commit
        assert facts["engine_version"] == lovspor.__version__
        assert facts["corpus_commit"] == world.corpus_commit
        assert facts["corpus_commit_time"] == "2026-02-01T00:00:00+00:00"
        assert facts["site_manifest_sha256"] == _sha(
            (world.corpus_site / "site-manifest.json").read_bytes()
        )
        assert facts["release_content_id"] is None
        assert facts["capability_sha256"] == _sha(
            (out / "deployment-capabilities.json").read_bytes()
        )
        assert facts["release_key"] == report.release_key.model_dump()
        assert facts["release_key"]["state_sha256"] == state_sha256(_state_of(document))
        assert facts["capability"]["comparisons"] == comparisons.model_dump()
        assert facts["capability"]["comparisons"] == document["state"]["comparisons"]
        assert facts["capability"]["hosted_state"] == derive_hosted_state(observation, comparisons)
        assert facts["capability"]["hosted_state"] == document["state"]["hosted_state"]
        assert (
            facts["capability"]["expected_runtime_identity"]
            == document["state"]["checkout"]["expected_runtime_identity"]
        )
        assert (
            facts["capability"]["observed_runtime_identity"]
            == document["observation"]["process"]["runtime_identity"]
        )
        assert facts["capability"]["process"] == {
            "status": "observed",
            "reason": None,
            "observed_at": OBSERVED_AT,
        }
        assert facts["capability"]["transport"] == {
            "status": "observed",
            "reason": None,
            "observed_at": OBSERVED_AT,
            "authenticated": {"status": "observed", "reason": None},
        }

    def test_site_facts_carries_exactly_the_schema_keys(
        self, fresh_build: tuple[Path, SiteBuildReport]
    ) -> None:
        """Schema version 1, key for key: a consumer reads these names, so a
        renamed or dropped key is a broken file, not a cosmetic change."""
        out, _ = fresh_build
        facts = _facts(out)
        document = json.loads((out / "deployment-capabilities.json").read_text(encoding="utf-8"))

        assert set(facts) == {
            "schema_version",
            "lovspor_commit",
            "engine_version",
            "corpus_commit",
            "corpus_commit_time",
            "site_manifest_sha256",
            "toolchain",
            "release_key",
            "release_content_id",
            "capability_sha256",
            "capability",
            "artifacts",
            "facts",
        }
        assert set(facts["capability"]) == {
            "expected_runtime_identity",
            "observed_runtime_identity",
            "comparisons",
            "hosted_state",
            "process",
            "transport",
        }
        assert set(facts["toolchain"]) == {
            "fingerprint",
            "interpreter",
            "jinja2_version",
            "uv_lock_sha256",
        }
        assert set(facts["release_key"]) == {
            "corpus_commit",
            "lovspor_commit",
            "state_sha256",
            "toolchain_fingerprint",
        }
        identity = {
            "tree_sha256": TREE,
            "environment_sha256": ENVIRONMENT,
            "interpreter": INTERPRETER,
        }
        assert facts["capability"]["expected_runtime_identity"] == identity
        assert facts["capability"]["observed_runtime_identity"] == identity
        assert document["observation"]["process"]["runtime_identity"] == identity
        assert all(set(entry) == {"id", "sha256"} for entry in facts["artifacts"])
        assert len(facts["artifacts"]) == 4 + len(SCHEDULE_ARTIFACTS) + len(_publication_files())
        keys = {"page", "artifact", "field", "kind", "value", "unobserved"}
        # An entry carries ``unknown`` only when its value is unknown (#1237),
        # so every entry with a value keeps schema 1's exact keys.
        assert all(
            set(entry) == (keys if entry.get("unknown") is None else keys | {"unknown"})
            for entry in facts["facts"]
        )
        assert all("unknown" not in entry for entry in facts["facts"] if entry["value"] is not None)

    def test_artifacts_are_named_by_logical_identity_and_hash(
        self, world: World, fresh_build: tuple[Path, SiteBuildReport]
    ) -> None:
        out, _ = fresh_build
        artifacts = {entry["id"]: entry["sha256"] for entry in _facts(out)["artifacts"]}

        assert artifacts == {
            "corpus/site-manifest.json": _sha(
                (world.corpus_site / "site-manifest.json").read_bytes()
            ),
            "deployment-capabilities.json": _sha(
                (out / "deployment-capabilities.json").read_bytes()
            ),
            f"tool-surface@{world.lovspor_commit}": world.descriptor.schema_sha256,
            _REGISTRY: _sha((world.checkout / _REGISTRY).read_bytes()),
        } | {
            relative: _sha((world.checkout / relative).read_bytes())
            for relative in SCHEDULE_ARTIFACTS
        } | {
            relative: _sha((world.checkout / relative).read_bytes())
            for relative in _publication_files()
        }

    def test_no_string_is_an_absolute_path_or_a_hostname(
        self, built: tuple[Path, SiteBuildReport]
    ) -> None:
        out, _ = built
        pages = {page.path for page in emitted_pages()} | {LLMS_PAGE, f"/{COVERAGE_JSON_NAME}"}
        strings = [
            value
            for value in _strings(_facts(out))
            if value not in pages and not re.fullmatch(r"[0-9a-f]{40,64}", value)
        ]

        for value in strings:
            assert not value.startswith(("/", "\\", "~")), value
            assert not re.search(r"://|\b[a-z0-9-]+\.(?:no|com|org|net|io|local)\b", value), value
            assert ":\\" not in value and "/Users/" not in value and "/home/" not in value, value

    def test_the_ledger_is_proven_against_the_artifacts(
        self, world: World, built: tuple[Path, SiteBuildReport]
    ) -> None:
        """Every entry's field, read back from its artifact, equals the recorded
        value — the ledger is proven, not populated (ADR:2412-2420)."""
        out, _ = built
        facts = _facts(out)
        document = json.loads((out / "deployment-capabilities.json").read_text(encoding="utf-8"))
        manifest_bytes = (world.corpus_site / "site-manifest.json").read_bytes()

        assert facts["facts"]
        for entry in facts["facts"]:
            resolved = _resolve(entry, world, document, manifest_bytes)
            if entry.get("unknown") is not None:
                assert resolved is None, entry
                assert entry["value"] is None
            elif entry["unobserved"] is None:
                assert entry["value"] == resolved, entry
            else:
                assert resolved is None, entry
                assert entry["value"] is None

    def test_every_hosted_entry_names_the_document_and_every_code_entry_the_checkout(
        self, world: World, built: tuple[Path, SiteBuildReport]
    ) -> None:
        out, _ = built
        for entry in _facts(out)["facts"]:
            if entry["kind"] == "hosted":
                assert entry["artifact"] == "deployment-capabilities.json", entry
            elif entry["kind"] == "corpus":
                assert entry["artifact"] == "corpus/site-manifest.json", entry
            elif entry["artifact"].startswith("benchmarks/"):
                assert entry["artifact"] in _publication_files(), entry
            elif entry["artifact"] == _REGISTRY:
                assert entry["field"].startswith(("CLIENT_REGISTRY.", *_SECTION_WALKS)), entry
            elif entry["artifact"] in SCHEDULE_ARTIFACTS:
                assert entry["field"] in {"on.schedule.cron", "Timer.OnCalendar"}, entry
            else:
                assert entry["artifact"] == f"tool-surface@{world.lovspor_commit}", entry

    def test_every_page_that_renders_a_fact_is_in_the_ledger(
        self, built: tuple[Path, SiteBuildReport]
    ) -> None:
        out, _ = built
        pages = {entry["page"] for entry in _facts(out)["facts"]}

        assert pages == {
            "/",
            "/en/",
            *_CHOOSERS,
            "/docs/",
            "/en/docs/",
            "/status/",
            "/en/status/",
            "/pl/",
            "/pl/docs/",
            "/pl/status/",
            LLMS_PAGE,
            f"/{COVERAGE_JSON_NAME}",
        }

    def test_facts_json_is_companion_bytes(self, built: tuple[Path, SiteBuildReport]) -> None:
        out, _ = built
        raw = (out / "site-facts.json").read_bytes()

        assert raw == (
            json.dumps(json.loads(raw), sort_keys=True, ensure_ascii=False, indent=1) + "\n"
        ).encode("utf-8")


def _state_of(document: dict[str, Any]) -> State:
    return derive_state(
        Observation.model_validate(document["observation"]),
        Checkout.model_validate(document["state"]["checkout"]),
    )


def _strings(node: object) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        return [s for key, value in node.items() for s in (_strings(key) + _strings(value))]
    if isinstance(node, list):
        return [s for value in node for s in _strings(value)]
    return []


def _publication_files() -> set[str]:
    manifest = "benchmarks/llhb/PUBLICATION.json"
    entries = json.loads(PUBLICATION_FIXTURE.read_text(encoding="utf-8"))["entries"]
    return {manifest} | {entry["source"] for entry in entries}


def _resolve_benchmark(artifact: str, field: str, checkout: Path) -> object:
    """Read the field back from the checkout and apply the manifest's
    documented format: ``count`` as an int, ``percent`` as the rate times 100,
    rounded half-up to one decimal, ``text`` verbatim."""
    manifest = json.loads((checkout / "benchmarks/llhb/PUBLICATION.json").read_text())
    (value_format,) = {
        spec["format"]
        for entry in manifest["entries"]
        if entry["source"] == artifact
        for spec in entry["values"].values()
        if spec["field"] == field
    }
    node: Any = json.loads((checkout / artifact).read_text(encoding="utf-8"))
    for part in field.split("."):
        node = node[part]
    if value_format == "count":
        return int(node)
    if value_format == "percent":
        return float((Decimal(str(node)) * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
    return node


def _resolve_checkout_file(artifact: str, field: str, checkout: Path) -> object:
    if artifact == _REGISTRY:
        return _resolve_registry(field, checkout)
    return _resolve_benchmark(artifact, field, checkout)


def _assigned_date(tree: ast.Module, name: str) -> str:
    """The ``date(...)`` a module-level constant is assigned, read from its source."""
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == name:
            assert isinstance(node.value, ast.Call)
            return date(*(ast.literal_eval(arg) for arg in node.value.args)).isoformat()
    raise AssertionError(f"no {name} in the registry")


def _resolve_registry(field: str, checkout: Path) -> str:
    """A walk date read back from the checkout's registry source, not from the import."""
    tree = ast.parse((checkout / _REGISTRY).read_text(encoding="utf-8"))
    if field in _SECTION_WALKS:
        return _assigned_date(tree, field)
    _, slug, name = field.split(".")
    for call in ast.walk(tree):
        if not (isinstance(call, ast.Call) and getattr(call.func, "id", "") == "ConnectClient"):
            continue
        keywords = {keyword.arg: keyword.value for keyword in call.keywords}
        if ast.literal_eval(keywords["slug"]) == slug:
            when = keywords[name]
            assert isinstance(when, ast.Call)
            return date(*(ast.literal_eval(arg) for arg in when.args)).isoformat()
    raise AssertionError(f"no {slug} in the registry")


def _resolve_manifest(field: str, manifest_bytes: bytes) -> object:
    """A dotted path into ``site-manifest.json``; ``None`` where the path ends early."""
    if field == "sha256":
        return _sha(manifest_bytes)
    node: Any = json.loads(manifest_bytes)
    for part in field.split("."):
        node = None if node is None else node.get(part)
    return node


def _resolve_schedule(artifact: str, checkout: Path) -> str:
    """The one schedule line of a checkout file, read independently of the builder."""
    key = "cron:" if artifact.endswith(".yml") else "OnCalendar="
    (line,) = [
        line
        for line in (checkout / artifact).read_text(encoding="utf-8").splitlines()
        if line.strip().lstrip("- ").startswith(key)
    ]
    return line.split(key, 1)[1].strip().strip('"')


def _resolve(
    entry: dict[str, Any], world: World, document: dict[str, Any], manifest_bytes: bytes
) -> object:
    artifact, field = entry["artifact"], entry["field"]
    if artifact == "corpus/site-manifest.json":
        return _resolve_manifest(field, manifest_bytes)
    if artifact in SCHEDULE_ARTIFACTS:
        return _resolve_schedule(artifact, world.checkout)
    if artifact == "deployment-capabilities.json":
        node: Any = document
        for part in field.split("."):
            node = node[part]
        return node
    if artifact.startswith("benchmarks/") or artifact == _REGISTRY:
        return _resolve_checkout_file(artifact, field, world.checkout)
    commit = artifact.removeprefix("tool-surface@")
    assert commit == world.lovspor_commit
    if field == "lovspor_commit":
        return commit
    return getattr(world.descriptor, field)


class TestScans:
    """The post-render scans, on hand-made pages (plan C.3)."""

    def _page(self, body: str, head: str = "") -> str:
        return (
            f'<!doctype html>\n<html lang="nb"><head><title>T</title>'
            f'<meta name="description" content="d"><link rel="canonical" href="{SITE_ORIGIN}/x/">'
            f"<style>.a{{width:10px}}</style>{head}</head><body>{body}</body></html>"
        )

    def test_a_typed_numeral_fails_naming_the_page_and_the_text(self) -> None:
        with pytest.raises(SiteBuildError, match=r"/x/.*17 tools"):
            scan_page("/x/", self._page("<p>17 tools</p>"))

    def test_a_numeral_in_the_title_or_description_fails(self) -> None:
        with pytest.raises(SiteBuildError, match="numeral"):
            scan_page(
                "/x/", self._page("<p>ok</p>").replace("<title>T</title>", "<title>T 2</title>")
            )
        with pytest.raises(SiteBuildError, match="numeral"):
            scan_page("/x/", self._page("<p>ok</p>").replace('content="d"', 'content="d 2"'))

    def test_every_description_is_scanned_for_a_typed_numeral(self) -> None:
        markup = self._page("<p>ok</p>").replace(
            '<meta name="description" content="d">',
            '<meta name="description" content="unledgered 2"><meta name="description" content="d">',
        )

        with pytest.raises(SiteBuildError, match=r"numeral.*unledgered 2"):
            scan_page("/x/", markup)

    def test_a_numeral_in_code_or_pre_is_not_exempt(self) -> None:
        with pytest.raises(SiteBuildError, match="numeral"):
            scan_page("/x/", self._page("<pre>x 1</pre>"))
        with pytest.raises(SiteBuildError, match="numeral"):
            scan_page("/x/", self._page("<code>v2</code>"))

    def test_a_marked_literal_a_fact_and_the_stylesheet_pass(self) -> None:
        scan_page(
            "/x/",
            self._page(
                "<p><span data-literal>§ 8-18</span> and "
                '<span data-fact="corpus.documents" data-kind="corpus">5 900</span>'
                "<code><span data-literal>v0.1<br>x2</span></code></p>"
            ),
        )

    def test_attributes_are_not_scanned(self) -> None:
        scan_page("/x/", self._page('<a href="/lov/2020-01-01-1/" title="a1">act</a>'))

    @pytest.mark.parametrize(
        "body",
        [
            "<script>1</script>",
            '<p onclick="x()">a</p>',
            '<a href="javascript:void(0)">a</a>',
            '<a href="data:text/html,x">a</a>',
            '<img src="https://example.com/a.png">',
            '<img src="/local.png" srcset="https://example.com/a.png 2x">',
            '<picture><source srcset="/a.png 1x, //cdn.example.com/a.png 2x"></picture>',
            '<video poster="https://example.com/p.jpg"></video>',
            '<object data="https://example.com/x.svg"></object>',
            '<iframe src="/x/"></iframe>',
        ],
    )
    def test_script_handlers_and_external_assets_fail(self, body: str) -> None:
        with pytest.raises(SiteBuildError):
            scan_page("/x/", self._page(body))

    @pytest.mark.parametrize(
        ("body", "attribute"),
        [
            ('<audio src="https://example.com/a.mp3"></audio>', "src"),
            ('<source srcset="/a.webp 1x, https://example.com/a.webp 2x">', "srcset"),
            ('<input imagesrcset="https://example.com/a.png 2x">', "imagesrcset"),
            ('<div data="https://example.com/a.bin"></div>', "data"),
            ('<video poster="https://example.com/a.jpg"></video>', "poster"),
        ],
    )
    def test_each_fetching_attribute_refuses_an_external_asset(
        self, body: str, attribute: str
    ) -> None:
        """Exercise the attribute scan itself, including elements that are otherwise allowed."""
        with pytest.raises(SiteBuildError, match=rf"external {attribute}="):
            scan_page("/x/", self._page(body))

    def test_svg_image_href_refuses_an_external_asset(self) -> None:
        body = '<svg><image href="https://example.com/a.svg"></image></svg>'

        with pytest.raises(SiteBuildError, match=r"external href="):
            scan_page("/x/", self._page(body))

    @pytest.mark.parametrize(
        "body",
        [
            '<svg><use xlink:href="https://example.com/s.svg#i"></use></svg>',
            '<svg><filter><feImage href="//cdn.example.com/f.png"></feImage></filter></svg>',
        ],
    )
    def test_svg_use_and_feimage_refuse_an_external_asset(self, body: str) -> None:
        with pytest.raises(SiteBuildError, match=r"external (?:xlink:)?href="):
            scan_page("/x/", self._page(body))

    @pytest.mark.parametrize(
        ("body", "attribute"),
        [
            ('<audio src="data:audio/wav;base64,eA=="></audio>', "src"),
            ('<source srcset="/a.webp 1x, javascript:void(0) 2x">', "srcset"),
            ('<input imagesrcset="data:image/png;base64,eA== 1x">', "imagesrcset"),
            ('<div data="javascript:void(0)"></div>', "data"),
            ('<video poster="data:image/png;base64,eA=="></video>', "poster"),
            ('<svg><image href="data:image/svg+xml,x"></image></svg>', "href"),
            ('<svg><use xlink:href="javascript:void(0)"></use></svg>', "xlink:href"),
        ],
    )
    def test_every_fetching_attribute_refuses_a_forbidden_scheme(
        self, body: str, attribute: str
    ) -> None:
        """The no-script rule covers newer image and SVG fetching attributes too."""
        with pytest.raises(SiteBuildError, match=rf"{attribute}=.*(?:data|javascript):"):
            scan_page("/x/", self._page(body))

    def test_a_page_has_exactly_one_meta_description(self) -> None:
        doubled = self._page("<p>ok</p>").replace(
            '<meta name="description" content="d">',
            '<meta name="description" content="d"><meta name="description" content="e">',
        )
        with pytest.raises(SiteBuildError, match="meta descriptions"):
            scan_page("/x/", doubled)
        with pytest.raises(SiteBuildError, match="meta descriptions"):
            scan_page(
                "/x/", self._page("<p>ok</p>").replace('<meta name="description" content="d">', "")
            )

    def test_an_external_stylesheet_or_import_fails(self) -> None:
        with pytest.raises(SiteBuildError, match="link"):
            scan_page(
                "/x/", self._page("<p>a</p>", '<link rel="stylesheet" href="https://x.no/a.css">')
            )
        with pytest.raises(SiteBuildError, match="@import"):
            scan_page(
                "/x/",
                self._page("<p>a</p>").replace("<style>", '<style>@import url("https://x.no");'),
            )

    def test_an_external_asset_in_a_style_attribute_fails(self) -> None:
        with pytest.raises(SiteBuildError, match="external|url"):
            scan_page(
                "/x/",
                self._page('<p style="background-image:url(https://example.com/a.png)">a</p>'),
            )

    @pytest.mark.parametrize(
        "style",
        [
            "background:url('//cdn.example.com/a.png')",
            "background:url(HTTPS://example.com/a.png)",
            "@import url(https://example.com/a.css)",
        ],
    )
    def test_style_attribute_variants_fail(self, style: str) -> None:
        with pytest.raises(SiteBuildError, match="style attribute"):
            scan_page("/x/", self._page(f'<p style="{style}">a</p>'))

    def test_a_local_url_in_a_style_attribute_passes(self) -> None:
        scan_page("/x/", self._page('<p style="background:url(/a.png)">a</p>'))

    def test_canonical_must_be_the_page_itself(self) -> None:
        with pytest.raises(SiteBuildError, match="canonical"):
            scan_page("/y/", self._page("<p>a</p>"))

    def test_every_canonical_must_name_the_page_itself(self) -> None:
        canonical = f'<link rel="canonical" href="{SITE_ORIGIN}/x/">'
        markup = self._page("<p>a</p>").replace(
            canonical,
            f'<link rel="canonical" href="https://example.com/foreign/">{canonical}',
        )

        with pytest.raises(SiteBuildError, match="canonical"):
            scan_page("/x/", markup)

    def test_links_must_resolve_to_emitted_pages_or_the_allowlist(self) -> None:
        pages = {
            "/x/": self._page(
                '<a href="/y/">y</a><a href="/lov/a/">a</a><a href="/site-manifest.json">m</a>'
                '<a href="https://example.com/">e</a><a href="mailto:a@b">m</a>'
            ),
            "/y/": self._page("<p>a</p>").replace(f"{SITE_ORIGIN}/x/", f"{SITE_ORIGIN}/y/"),
        }
        check_links(pages)

        pages["/y/"] = pages["/y/"].replace("<p>a</p>", '<a href="/z/">z</a>')
        with pytest.raises(SiteBuildError, match="/z/"):
            check_links(pages)
        pages["/y/"] = pages["/y/"].replace('href="/z/"', 'href="relative.html"')
        with pytest.raises(SiteBuildError, match="relative.html"):
            check_links(pages)

    def test_hreflang_pairs_must_be_reciprocal(self) -> None:
        pages = {
            "/x/": self._page(
                "<p>a</p>",
                f'<link rel="alternate" hreflang="nb" href="{SITE_ORIGIN}/x/">'
                f'<link rel="alternate" hreflang="en" href="{SITE_ORIGIN}/en/x/">',
            ),
            "/en/x/": self._page(
                "<p>a</p>",
                f'<link rel="alternate" hreflang="nb" href="{SITE_ORIGIN}/x/">'
                f'<link rel="alternate" hreflang="en" href="{SITE_ORIGIN}/en/x/">',
            ).replace(
                f'canonical" href="{SITE_ORIGIN}/x/"', f'canonical" href="{SITE_ORIGIN}/en/x/"'
            ),
        }
        check_links(pages)

        pages["/en/x/"] = pages["/en/x/"].replace(
            f'hreflang="nb" href="{SITE_ORIGIN}/x/"', f'hreflang="nb" href="{SITE_ORIGIN}/"'
        )
        with pytest.raises(SiteBuildError, match="hreflang"):
            check_links(pages)

    def test_hreflang_must_name_the_page_itself_exactly_once(self) -> None:
        pages = {
            "/x/": self._page(
                "<p>a</p>",
                f'<link rel="alternate" hreflang="nb" href="{SITE_ORIGIN}/x/">'
                f'<link rel="alternate" hreflang="nb" href="{SITE_ORIGIN}/x/">'
                f'<link rel="alternate" hreflang="en" href="{SITE_ORIGIN}/en/x/">',
            ),
            "/en/x/": self._page(
                "<p>a</p>",
                f'<link rel="alternate" hreflang="nb" href="{SITE_ORIGIN}/x/">'
                f'<link rel="alternate" hreflang="en" href="{SITE_ORIGIN}/en/x/">',
            ).replace(
                f'canonical" href="{SITE_ORIGIN}/x/"', f'canonical" href="{SITE_ORIGIN}/en/x/"'
            ),
        }

        with pytest.raises(SiteBuildError, match="hreflang.*once"):
            check_links(pages)


class TestTemplateContract:
    """A template outside the fact contract fails the build."""

    @pytest.fixture
    def templates(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        copy = tmp_path / "templates"
        shutil.copytree(TEMPLATES_DIR, copy)
        monkeypatch.setattr("lovspor.site.templates.TEMPLATES_DIR", copy)
        return copy

    def _placeholder(self, templates: Path, extra: str) -> None:
        page = templates / "pages" / "placeholder.nb.html"
        page.write_text(
            page.read_text(encoding="utf-8").replace(
                "{% endblock %}", f"<p>{extra}</p>\n{{% endblock %}}"
            ),
            encoding="utf-8",
        )

    def test_a_typed_numeral_fails_the_build(
        self, world: World, tmp_path: Path, templates: Path
    ) -> None:
        self._placeholder(templates, "Seksten verktøy, 16 stykker")

        with pytest.raises(SiteBuildError, match=r"/infrastructure/.*16 stykker"):
            world.build(tmp_path / "site")

    def test_a_marked_literal_passes(self, world: World, tmp_path: Path, templates: Path) -> None:
        self._placeholder(templates, "<span data-literal>§ 8-18</span>")

        assert world.build(tmp_path / "site").pages

    def test_a_fact_passes_and_is_ledgered(
        self, world: World, tmp_path: Path, templates: Path
    ) -> None:
        self._placeholder(templates, '{{ fact("corpus.documents", kind="corpus") }}')
        out = tmp_path / "site"

        world.build(out)

        assert "/infrastructure/" in {entry["page"] for entry in _facts(out)["facts"]}

    def test_a_kind_mismatch_fails_the_build(
        self, world: World, tmp_path: Path, templates: Path
    ) -> None:
        self._placeholder(templates, '{{ fact("corpus.documents", kind="hosted") }}')

        with pytest.raises(KindMismatchError, match="corpus.documents"):
            world.build(tmp_path / "site")

    def test_an_unknown_fact_fails_the_build(
        self, world: World, tmp_path: Path, templates: Path
    ) -> None:
        self._placeholder(templates, '{{ fact("hosted.made_up", kind="hosted") }}')

        with pytest.raises(SiteBuildError, match="hosted.made_up"):
            world.build(tmp_path / "site")

    def test_a_script_in_a_template_fails_the_build(
        self, world: World, tmp_path: Path, templates: Path
    ) -> None:
        self._placeholder(templates, "<script>x()</script>")

        with pytest.raises(SiteBuildError, match="script"):
            world.build(tmp_path / "site")


class TestLayering:
    @pytest.mark.structural
    def test_the_site_build_imports_no_benchmark_module(self) -> None:
        """Production publication never imports ``lovspor.llhb.*`` (ADR:725-727)."""
        sources = [
            *sorted((_REPO / "src" / "lovspor" / "site").rglob("*.py")),
            _REPO / "src" / "lovspor" / "runtime_identity.py",
            _REPO / "src" / "lovspor" / "tool_surface.py",
        ]
        offenders = [
            (path.name, module)
            for path in sources
            for module in _imported_modules(ast.parse(path.read_text(encoding="utf-8")))
            if module == "lovspor.llhb" or module.startswith("lovspor.llhb.")
        ]

        assert offenders == []

    def test_the_build_opens_only_its_declared_inputs(
        self, world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Source-checkout boundary: every file the builder reads is under the
        checkout, the corpus, the manifest or the capability document."""
        opened: list[Path] = []
        original = Path.read_bytes

        def spy(self: Path) -> bytes:
            opened.append(self.resolve())
            return original(self)

        monkeypatch.setattr(Path, "read_bytes", spy)
        inputs = world.inputs(tmp_path / "site")

        build_site(inputs)

        allowed = (
            world.checkout.resolve(),
            world.corpus.resolve(),
            inputs.corpus_manifest.resolve(),
            inputs.capabilities.resolve(),
            (tmp_path / "site").resolve(),
        )
        assert opened
        for path in opened:
            assert any(path == root or root in path.parents for root in allowed), path


def _imported_modules(tree: ast.AST) -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            modules.add(node.module or "")
    return modules


class TestCommitAllHelper:
    def test_fixture_commit_is_pinned(self, tmp_path: Path) -> None:
        run_git(tmp_path, "init", "-q")
        (tmp_path / "a").write_text("a", encoding="utf-8")

        first = commit_all(tmp_path)

        assert re.fullmatch(r"[0-9a-f]{40}", first)


@pytest.mark.parametrize(
    ("path", "label", "wording"),
    [
        ("/", "post hoc-diagnostisk resultat, ikke et bekreftende", "avgjorte tilfeller"),
        ("/en/", "post-hoc diagnostic result, not a confirmatory one", "resolved-case"),
    ],
)
def test_fresh_build_publishes_benchmark_in_page_language(
    fresh_build: tuple[Path, SiteBuildReport], path: str, label: str, wording: str
) -> None:
    markup = _page(fresh_build[0], path)

    assert f'<span class="tag">{label}</span>' in markup
    assert wording in markup
    assert _fact_values(markup, "llhb.pair.cases") == ["250"]


_EU_LAW_REFERENCE = re.compile(
    r"GDPR|RODO|personvernforordningen|2016/679|\bart(?:ykuł|ikkel|icle)?\.?\s*\d", re.I
)


def _with_polish_wording(world: World, root: Path) -> World:
    """The same world, with a manifest whose every entry also carries Polish wording.

    Stands in for the benchmark owner adding approved Polish copy to
    ``PUBLICATION.json``: the build must then render the full section on
    ``/pl/``, from the same facts as the other two languages.
    """
    rebased = _rebased(world, root, publication=True, extra={})
    manifest_path = rebased.checkout / "benchmarks" / "llhb" / "PUBLICATION.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for entry in manifest["entries"]:
        for key in ("label", "wording"):
            entry[key]["pl"] = f"PL {entry[key]['en']}"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return rebased._replace(lovspor_commit=commit_all(rebased.checkout, "polish wording"))


class TestPolishLocale:
    """``/pl/`` beside nb and en (owner decision 2026-10-10): every page with an
    English twin has a Polish one, said in Polish, with the same sections and
    the same guarantees."""

    def test_every_english_page_has_a_polish_twin_with_the_same_sections(
        self, built: tuple[Path, SiteBuildReport]
    ) -> None:
        out, _ = built
        english = [page for page in emitted_pages() if page.lang == "en"]

        assert english
        for page in english:
            polish = f"/pl{page.route.path}"
            markup = _page(out, polish)
            assert '<html lang="pl">' in markup, polish
            assert markup.count("<h2>") == _page(out, page.path).count("<h2>"), polish

    @pytest.mark.parametrize("path", ["/pl/privacy/", "/pl/terms/"])
    def test_the_polish_legal_pages_say_the_norwegian_text_governs(
        self, built: tuple[Path, SiteBuildReport], path: str
    ) -> None:
        markup = _page(built[0], path)

        assert "w razie rozbieżności rozstrzyga tekst norweski" in _text(markup)
        assert f'href="{path.removeprefix("/pl")}" hreflang="nb"' in markup

    def test_no_page_cites_an_eu_regulation_instead_of_personopplysningsloven(
        self, built: tuple[Path, SiteBuildReport]
    ) -> None:
        for page in emitted_pages():
            text = _text(_page(built[0], page.path))
            assert not _EU_LAW_REFERENCE.search(text), (page.path, _EU_LAW_REFERENCE.search(text))
        assert "personopplysningsloven (norweską ustawą o ochronie danych osobowych)" in _text(
            _page(built[0], "/pl/privacy/")
        )

    def test_norwegian_legal_terms_stay_norwegian_with_a_polish_gloss(
        self, built: tuple[Path, SiteBuildReport]
    ) -> None:
        text = _text(_page(built[0], "/pl/"))

        assert "åndsverkloven § 14 (norweska ustawa o prawie autorskim" in text
        assert "ustaw (lover)" in text
        assert "rozporządzeń (forskrifter)" in text
        assert "oznaczone jako zaobserwowane, bez twierdzenia, że obowiązują" in text

    def test_the_polish_number_format_is_the_norwegian_one(
        self, world: World, tmp_path: Path
    ) -> None:
        out = tmp_path / "site"
        _with_polish_wording(world, tmp_path).build(out)
        markup = _page(out, "/pl/")
        rate = "llhb.citation_hallucination_rate"

        assert _fact_values(markup, f"{rate}.control_percent") == ["19,5", "19,5"]

    def test_without_polish_wording_the_benchmark_is_pointed_to_not_translated(
        self, built: tuple[Path, SiteBuildReport]
    ) -> None:
        """The manifest's approved wording is nb and en only: the Polish page
        names the section and links the approved figures, renders none of
        them, and does not fall back to the English wording."""
        markup = _page(built[0], "/pl/")

        assert "Jak dobrze to działa?" in _h2s(markup)
        assert '<a href="/en/" hreflang="en" lang="en">Results in English</a>' in markup
        assert 'data-fact="llhb.' not in markup
        assert "post-hoc diagnostic" not in markup
        assert "llhb" not in json.dumps(
            [e for e in _facts(built[0])["facts"] if e["page"] == "/pl/"]
        )

    def test_with_polish_wording_the_full_section_renders_from_the_same_facts(
        self, world: World, tmp_path: Path
    ) -> None:
        out = tmp_path / "site"
        _with_polish_wording(world, tmp_path).build(out)
        markup = _page(out, "/pl/")

        assert '<span class="tag">PL post-hoc diagnostic result, not a confirmatory one</span>' in (
            markup
        )
        assert _fact_values(markup, "llhb.pair.cases") == ["250"]
        assert _fact_values(markup, "llhb.model.model") == ["claude-opus-5"]
        assert "Results in English" not in markup
        assert _h2s(markup) == _SECTIONS["/pl/"]
