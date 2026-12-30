"""The emitter: one pinned corpus commit in, one site tree out (ADR-0013).

Exercised against a real throwaway git corpus, because source_revision
and snapshot closure are git facts. The contracts under test: every
artifact set comes from the single pinned commit, source_revision is the
document's own last-touching commit (not HEAD), representation_hash in
each companion matches the emitted HTML bytes, duplicate-pid documents
publish no provision pages and land in the manifest's exclusions, and
two builds of the same snapshot are byte-identical.
"""

import hashlib
import json
import os
import re
import subprocess
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

import pytest

import lovspor.publish.emit as publish_emit
from lovspor.publish.emit import _committer_time, _deep_url, _resolver, _source_revisions, emit_site
from lovspor.publish.inventory import PublishError, PublishInventory, build_inventory
from lovspor.publish.pages import SITE_ORIGIN
from lovspor.publish.sitemaps import SourceRevision
from lovspor.publish.tree import Tree
from lovspor.site.routes import emitted_pages
from lovspor.snapshot import BatchReader, CorpusSnapshot, StateIntegrityError

DOC = """---
title: "Testloven"
language: "nb"
ref_id: "lov/2020-01-01-1"
retrieved_at: "2026-01-01T00:00:00+00:00"
---

# Testloven

## Kapittel 1. Innledning

### § 1. Formål

Se [forskriften § 2](forskrift/2021-02-02-2/§2) og [direktivet](eu/32006L0123).

### § 2. Virkeområde

Tekst to.
"""

REGULATION = """---
title: "Testforskriften"
language: "nn"
ref_id: "forskrift/2021-02-02-2"
retrieved_at: "2026-01-02T00:00:00+00:00"
---

# Testforskriften

### § 2. Krav

Krav her.
"""

DUP = """---
title: "Dobbeltloven"
language: "nb"
ref_id: "lov/2022-03-03-3"
retrieved_at: "2026-01-03T00:00:00+00:00"
---

# Dobbeltloven

### § 1. En

A.

### § 1. To

B.
"""


def _run_git(repo: Path, *args: str) -> None:
    stamp = {
        "GIT_AUTHOR_DATE": "2026-02-01T00:00:00Z",
        "GIT_COMMITTER_DATE": "2026-02-01T00:00:00Z",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t",
    }
    subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        env={**os.environ, **stamp},
    )


def _record(doc_type: str, path: str, slug: str, ref: str) -> dict[str, object]:
    return {
        "doc_type": doc_type,
        "xml_hash": "a" * 64,
        "markdown_path": path,
        "source_dataset": "gjeldende-lover",
        "status": "current",
        "slug": slug,
        "title": ref,
        "renderer_version": 8,
        "last_seen": "2026-01-01T00:00:00Z",
    }


@pytest.fixture
def corpus(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "lovverk"
    (repo / "lover").mkdir(parents=True)
    (repo / "forskrifter").mkdir()
    _run_git(repo, "init", "-q")
    (repo / "lover/testloven.md").write_text(DOC, encoding="utf-8")
    manifest = {
        "version": 1,
        "generated_at": "2026-01-01T00:00:00Z",
        "documents": {
            "doc-1": _record("lov", "lover/testloven.md", "testloven", "Testloven"),
        },
    }
    (repo / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    _run_git(repo, "add", "-A")
    _run_git(repo, "commit", "-q", "-m", "one")
    (repo / "forskrifter/testforskriften.md").write_text(REGULATION, encoding="utf-8")
    nn_doc = DOC.replace('"Testloven"', '"Vimpelføringloven"').replace(
        "lov/2020-01-01-1",
        "lov/1933-04-04-4",
    )
    (repo / "lover/vimpel-føring.md").write_text(nn_doc, encoding="utf-8")
    (repo / "lover/dobbeltloven.md").write_text(DUP, encoding="utf-8")
    manifest["documents"] = {
        "doc-1": _record("lov", "lover/testloven.md", "testloven", "Testloven"),
        "doc-2": _record(
            "forskrift",
            "forskrifter/testforskriften.md",
            "testforskriften",
            "Testforskriften",
        ),
        "doc-3": _record("lov", "lover/dobbeltloven.md", "dobbeltloven", "Dobbelt"),
        "doc-4": _record("lov", "lover/vimpel-føring.md", "vimpel-føring", "Vimpel"),
    }
    (repo / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    _run_git(repo, "add", "-A")
    _run_git(repo, "commit", "-q", "-m", "two")
    sha = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return repo, sha


def test_assumption_git_config_keys_are_case_insensitive(
    corpus: tuple[Path, str],
) -> None:
    """Pins the git behaviour two equivalents entries argue from: config
    section and key names are case-insensitive and boolean values case-fold,
    so -c core.quotepath=false and -c CORE.QUOTEPATH=FALSE select the same
    behaviour as core.quotePath=false. If git ever changed this, these
    asserts go red instead of the register waiving a real quoting change."""
    repo, sha = corpus
    outputs = []
    for spelling in ("core.quotePath=false", "core.quotepath=false", "CORE.QUOTEPATH=FALSE"):
        result = subprocess.run(
            ["git", "-c", spelling, "log", "--format=%H", "--name-only", sha],
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
        )
        outputs.append(result.stdout)
    assert outputs[0] == outputs[1] == outputs[2]
    assert "vimpel-føring" in outputs[0]


def test_assumption_fromisoformat_parses_gits_ci_format() -> None:
    """Pins the stdlib behaviour the %cI equivalents entry argues from:
    datetime.fromisoformat (3.11+) parses git's %ci spelling
    ('YYYY-MM-DD HH:MM:SS +0000') and isoformat() normalises it to the
    exact string %cI would have produced after the same round-trip."""
    ci = datetime.fromisoformat("2026-02-01 00:00:00 +0000")
    c_i = datetime.fromisoformat("2026-02-01T00:00:00+00:00")
    assert ci.isoformat() == c_i.isoformat() == "2026-02-01T00:00:00+00:00"


class TestEmitSite:
    def test_empty_snapshot_body_is_emitted_as_empty_text(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        repo, sha = corpus
        snapshot = CorpusSnapshot(repo, sha)
        plan = build_inventory(snapshot.manifest, snapshot.read_text).documents[0]
        emitted_html: list[str] = []

        class EmptySnapshot:
            @staticmethod
            def read_text(_path: str) -> str:
                return ""

        monkeypatch.setattr(
            publish_emit,
            "document_page_html",
            lambda _plan, lines, _provenance, _resolve: "\n".join(lines),
        )
        monkeypatch.setattr(
            publish_emit,
            "_write_page",
            lambda _tree, _directory, html, _companion: emitted_html.append(html),
        )
        monkeypatch.setattr(publish_emit, "_emit_provisions", lambda *_args: None)

        publish_emit._emit_document(
            plan,
            (
                EmptySnapshot(),
                {
                    plan.markdown_path: SourceRevision(
                        sha=sha, committed_at="2026-02-01T00:00:00+00:00"
                    )
                },
            ),  # type: ignore[arg-type]
            Tree(tmp_path),
            lambda _target: None,
        )

        assert emitted_html == [""]

    def test_a_document_the_commit_no_longer_gives_is_no_empty_page(
        self, corpus: tuple[Path, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo, sha = corpus
        read = BatchReader.read_text
        asked: list[str] = []

        def once(self: BatchReader, path: str) -> str | None:
            asked.append(path)
            return read(self, path) if asked.count(path) == 1 else None

        monkeypatch.setattr(BatchReader, "read_text", once)
        with pytest.raises(StateIntegrityError, match="not in the commit"):
            emit_site(repo, sha, tmp_path / "site")

    def test_emits_document_and_provision_pages_with_twins(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, sha = corpus
        out = tmp_path / "site"
        emit_site(repo, sha, out)

        assert (out / "lov/testloven/index.html").is_file()
        assert (out / "lov/testloven/index.json").is_file()
        assert (out / "lov/testloven/paragraf/1/index.html").is_file()
        assert (out / "forskrift/testforskriften/paragraf/2/index.json").is_file()

    def test_non_ascii_markdown_path_gets_its_source_revision(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        # git octal-escapes non-ASCII paths in --name-only output unless
        # core.quotePath=false; a quoted path never matches the manifest
        # and the whole build dies on the lookup.
        repo, sha = corpus
        out = tmp_path / "site"
        emit_site(repo, sha, out)

        doc = json.loads((out / "lov/vimpel-føring/index.json").read_text())
        assert doc["provenance"]["source_revision"] == sha

    def test_duplicate_pid_document_publishes_no_provision_pages(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, sha = corpus
        out = tmp_path / "site"
        emit_site(repo, sha, out)

        assert (out / "lov/dobbeltloven/index.html").is_file()
        assert not (out / "lov/dobbeltloven/paragraf").exists()
        manifest = json.loads((out / "site-manifest.json").read_text())
        assert manifest["exclusions"] == [
            {"doc_id": "doc-3", "slug": "dobbeltloven", "duplicate_pids": {"1": 2}},
        ]

    def test_source_revision_is_the_documents_own_commit(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, sha = corpus
        out = tmp_path / "site"
        emit_site(repo, sha, out)

        doc = json.loads((out / "lov/testloven/index.json").read_text())
        reg = json.loads((out / "forskrift/testforskriften/index.json").read_text())
        assert reg["provenance"]["source_revision"] == sha
        assert doc["provenance"]["source_revision"] != sha
        assert "corpus_commit" not in doc["provenance"]

    def test_site_manifest_carries_the_closure_proof(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, sha = corpus
        out = tmp_path / "site"
        emit_site(repo, sha, out)

        manifest = json.loads((out / "site-manifest.json").read_text())
        assert manifest["corpus_commit"] == sha
        assert manifest["corpus_commit_time"] == "2026-02-01T00:00:00+00:00"
        assert manifest["site_schema_version"] == "1"
        assert manifest["engine_version"]
        assert manifest["documents"] == 4
        assert set(manifest) == {
            "corpus_commit",
            "corpus_commit_time",
            "engine_version",
            "site_schema_version",
            "documents",
            "exclusions",
            "coverage",
        }
        assert "build_timestamp" not in manifest
        coverage = manifest["coverage"]
        assert coverage["schema_version"] == "1"
        assert coverage["central"]["lover"] == {"current": 4, "removed": 0}
        assert coverage["central"]["forskrifter"] == {"current": 0, "removed": 0}
        assert coverage["lokale_forskrifter"] is None
        assert coverage["history"]["reason"] is None

    def test_representation_hash_matches_emitted_html_bytes(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, sha = corpus
        out = tmp_path / "site"
        emit_site(repo, sha, out)

        for json_path in sorted(out.rglob("index.json")):
            html_path = json_path.with_name("index.html")
            envelope = json.loads(json_path.read_text())
            digest = hashlib.sha256(html_path.read_bytes()).hexdigest()
            assert envelope["provenance"]["representation_hash"] == digest

    def test_cross_reference_resolves_to_the_target_provision(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, sha = corpus
        out = tmp_path / "site"
        emit_site(repo, sha, out)

        html = (out / "lov/testloven/index.html").read_text()
        assert '<a href="/forskrift/testforskriften/paragraf/2/">' in html
        assert "direktivet" in html
        assert 'href="eu/' not in html

    def test_resolver_uses_document_for_base_and_non_section_deep_links(
        self, corpus: tuple[Path, str]
    ) -> None:
        repo, sha = corpus
        snapshot = CorpusSnapshot(repo, sha)
        plan = build_inventory(snapshot.manifest, snapshot.read_text).documents[0]
        resolve = _resolver(PublishInventory(documents=(plan,)))
        assert resolve(plan.ref_id) == "/lov/testloven/"
        assert _deep_url(plan, "x1") == "/lov/testloven/"
        assert _deep_url(plan, "§999") == "/lov/testloven/"

    def test_rebuild_drops_artifacts_of_retired_documents(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, sha = corpus
        out = tmp_path / "site"
        stale = out / "lov" / "opphevet-lov" / "index.html"
        stale.parent.mkdir(parents=True)
        stale.write_text("gammel", encoding="utf-8")
        stale_regulation = out / "forskrift" / "opphevet" / "index.html"
        stale_regulation.parent.mkdir(parents=True)
        stale_regulation.write_text("gammel", encoding="utf-8")
        stale_manifest = out / "site-manifest.json"
        stale_manifest.write_text("gammel", encoding="utf-8")
        emit_site(repo, sha, out)

        assert not stale.exists()
        assert not stale_regulation.exists()
        assert stale_manifest.read_text(encoding="utf-8") != "gammel"
        assert (out / "lov/testloven/index.html").is_file()

    def test_clear_previous_build_removes_site_manifest(self, tmp_path: Path) -> None:
        manifest = tmp_path / "site-manifest.json"
        manifest.write_text("stale", encoding="utf-8")

        publish_emit._clear_previous_build(tmp_path)

        assert not manifest.exists()

    @pytest.mark.parametrize(
        "artifact",
        ("sitemap.xml", "robots.txt", "redirect-map.json", "redirects.caddy"),
    )
    def test_clear_previous_build_removes_each_root_artifact(
        self, tmp_path: Path, artifact: str
    ) -> None:
        target = tmp_path / artifact
        target.write_text("stale", encoding="utf-8")

        publish_emit._clear_previous_build(tmp_path)

        assert not target.exists()

    def test_revision_parser_does_not_create_entries_for_separator_lines(self) -> None:
        revisions = publish_emit._parse_revision_log(
            "\x00abc 2026-02-01T00:00:00+00:00\n\nlover/a.md\n"
        )
        assert set(revisions) == {"lover/a.md"}

    def test_companions_preserve_exact_document_and_section_text(
        self, corpus: tuple[Path, str], tmp_path: Path
    ) -> None:
        repo, sha = corpus
        out = tmp_path / "site"
        emit_site(repo, sha, out)
        document = json.loads((out / "lov/testloven/index.json").read_text())
        section = json.loads((out / "lov/testloven/paragraf/1/index.json").read_text())
        assert "### § 1. Formål\n\nSe [forskriften" in document["text"]
        assert section["text"].startswith("### § 1. Formål\n\nSe [forskriften")
        assert "XX\nXX" not in document["text"] + section["text"]
        assert document["provenance"]["renderer_version"] == 8

    def test_invalid_git_revision_fails_loudly(self, corpus: tuple[Path, str]) -> None:
        repo, _ = corpus
        with pytest.raises(subprocess.CalledProcessError):
            _source_revisions(repo, "not-a-revision")
        with pytest.raises(subprocess.CalledProcessError):
            _committer_time(repo, "not-a-revision")

    def test_rebuild_preserves_assets_outside_generated_namespaces(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, sha = corpus
        out = tmp_path / "site"
        asset = out / "assets" / "site.css"
        asset.parent.mkdir(parents=True)
        asset.write_text("body { color: black; }", encoding="utf-8")

        emit_site(repo, sha, out)

        assert asset.read_text(encoding="utf-8") == "body { color: black; }"

    def test_invalid_snapshot_does_not_erase_the_last_good_build(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, good_sha = corpus
        out = tmp_path / "site"
        emit_site(repo, good_sha, out)
        before = {
            path.relative_to(out): path.read_bytes() for path in out.rglob("*") if path.is_file()
        }

        manifest = json.loads((repo / "manifest.json").read_text(encoding="utf-8"))
        manifest["documents"]["doc-1"]["slug"] = "../outside"
        (repo / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        _run_git(repo, "add", "manifest.json")
        _run_git(repo, "commit", "-q", "-m", "invalid snapshot")
        bad_sha = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

        with pytest.raises(PublishError, match="canonical URL segment"):
            emit_site(repo, bad_sha, out)

        after = {
            path.relative_to(out): path.read_bytes() for path in out.rglob("*") if path.is_file()
        }
        assert after == before

    def test_two_builds_are_byte_identical(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, sha = corpus
        first = tmp_path / "one"
        second = tmp_path / "two"
        emit_site(repo, sha, first)
        emit_site(repo, sha, second)

        first_files = sorted(p.relative_to(first) for p in first.rglob("*") if p.is_file())
        second_files = sorted(p.relative_to(second) for p in second.rglob("*") if p.is_file())
        assert first_files == second_files
        for rel in first_files:
            assert (first / rel).read_bytes() == (second / rel).read_bytes()

    def test_pinned_build_ignores_working_tree_changes(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, sha = corpus
        clean = tmp_path / "clean"
        dirty = tmp_path / "dirty"
        emit_site(repo, sha, clean)

        (repo / "lover/testloven.md").write_text(
            DOC.replace("Tekst to.", "UREGISTRERT ENDRING"),
            encoding="utf-8",
        )
        emit_site(repo, sha, dirty)

        clean_files = {
            path.relative_to(clean): path.read_bytes()
            for path in clean.rglob("*")
            if path.is_file()
        }
        dirty_files = {
            path.relative_to(dirty): path.read_bytes()
            for path in dirty.rglob("*")
            if path.is_file()
        }
        assert dirty_files == clean_files
        assert b"UREGISTRERT ENDRING" not in b"".join(dirty_files.values())

    def test_pinned_build_ignores_later_committed_changes(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, pinned_sha = corpus
        (repo / "lover/testloven.md").write_text(
            DOC.replace("Tekst to.", "SENERE COMMIT"),
            encoding="utf-8",
        )
        _run_git(repo, "add", "lover/testloven.md")
        _run_git(repo, "commit", "-q", "-m", "later corpus state")
        later_sha = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        out = tmp_path / "site"

        emit_site(repo, pinned_sha, out)

        html = (out / "lov/testloven/index.html").read_text(encoding="utf-8")
        companion = json.loads(
            (out / "lov/testloven/index.json").read_text(encoding="utf-8"),
        )
        manifest = json.loads((out / "site-manifest.json").read_text(encoding="utf-8"))
        assert "Tekst to." in html
        assert "SENERE COMMIT" not in html
        assert companion["provenance"]["source_revision"] != later_sha
        assert manifest["corpus_commit"] == pinned_sha


def _named_revisions(node: object) -> list[str]:
    """Every ``source_revision`` value at any depth of a companion document."""
    if isinstance(node, dict):
        found = [v for k, v in node.items() if k == "source_revision" and isinstance(v, str)]
        return found + [r for v in node.values() for r in _named_revisions(v)]
    if isinstance(node, list):
        return [r for item in node for r in _named_revisions(item)]
    return []


def _is_ancestor(repo: Path, revision: str, commit: str) -> bool:
    probe = subprocess.run(
        ["git", "merge-base", "--is-ancestor", revision, commit],
        cwd=repo,
        check=False,
        capture_output=True,
    )
    return probe.returncode == 0


class TestClosure:
    """ADR-0013 Validation, closure test: across the whole output tree, not one page."""

    def test_every_named_source_revision_is_an_ancestor_of_the_pinned_commit(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, pinned_sha = corpus
        for path in ("lover/testloven.md", "forskrifter/testforskriften.md"):
            (repo / path).write_text((repo / path).read_text() + "\nSENERE.\n", encoding="utf-8")
        _run_git(repo, "commit", "-q", "-am", "later corpus state")
        out = tmp_path / "site"

        emit_site(repo, pinned_sha, out)

        manifest = json.loads((out / "site-manifest.json").read_text(encoding="utf-8"))
        named = {
            revision
            for path in out.rglob("*.json")
            for revision in _named_revisions(json.loads(path.read_text(encoding="utf-8")))
        }
        assert manifest["corpus_commit"] == pinned_sha
        # Both fixture commits are named, so the ancestry check below is not vacuous.
        assert len(named) == 2
        assert all(_is_ancestor(repo, revision, pinned_sha) for revision in named)

    def test_the_ancestry_probe_refuses_a_later_commit(self, corpus: tuple[Path, str]) -> None:
        repo, pinned_sha = corpus
        _run_git(repo, "commit", "-q", "--allow-empty", "-m", "later")
        later = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True
        ).stdout.strip()

        assert _is_ancestor(repo, pinned_sha, later)
        assert not _is_ancestor(repo, later, pinned_sha)


class TestBrowseIndexes:
    def test_emit_writes_one_browse_index_per_route(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, sha = corpus
        out = tmp_path / "site"
        emit_site(repo, sha, out)
        lov = (out / "lov" / "index.html").read_text(encoding="utf-8")
        forskrift = (out / "forskrift" / "index.html").read_text(encoding="utf-8")
        assert '<a href="/lov/testloven/">Testloven</a>' in lov
        assert lov.count("<li>") == 3
        assert '<a href="/forskrift/testforskriften/">Testforskriften</a>' in forskrift
        assert forskrift.count("<li>") == 1


class TestSitemapArtifacts:
    def test_sitemap_set_equals_the_emitted_indexable_page_set(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, sha = corpus
        out = tmp_path / "site"
        emit_site(repo, sha, out)
        loc = re.compile(r"<loc>https://lovspor\.no(/[^<]+)</loc>")
        shards = loc.findall((out / "sitemap.xml").read_text(encoding="utf-8"))
        locs: set[str] = set()
        for shard in shards:
            locs.update(loc.findall((out / shard.lstrip("/")).read_text(encoding="utf-8")))
        emitted = {
            f"/{page.parent.relative_to(out).as_posix()}/" for page in out.rglob("index.html")
        }
        assert locs == emitted

    def test_the_companion_sitemaps_list_exactly_the_emitted_twins(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        """The mirror of the page equality above, for the machine-readable
        set (#340): every ``index.json`` the emitter wrote is listed, and
        nothing is listed that it did not write."""
        repo, sha = corpus
        out = tmp_path / "site"
        emit_site(repo, sha, out)
        loc = re.compile(r"<loc>https://lovspor\.no(/[^<]+)</loc>")
        shards = loc.findall((out / "sitemaps" / "companions.xml").read_text(encoding="utf-8"))
        listed: set[str] = set()
        for shard in shards:
            listed.update(loc.findall((out / shard.lstrip("/")).read_text(encoding="utf-8")))
        emitted = {f"/{path.relative_to(out).as_posix()}" for path in out.rglob("index.json")}
        assert listed == emitted

    def test_document_lastmod_is_corpus_commit_time_not_build_time(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, sha = corpus
        out = tmp_path / "site"
        emit_site(repo, sha, out)
        lover = (out / "sitemaps" / "lover-1.xml").read_text(encoding="utf-8")
        assert lover.count("<lastmod>2026-02-01T00:00:00+00:00</lastmod>") == 3
        paragrafer = (out / "sitemaps" / "paragrafer-1.xml").read_text(encoding="utf-8")
        assert "<lastmod>" not in paragrafer

    def test_robots_txt_lands_at_the_site_root(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, sha = corpus
        out = tmp_path / "site"
        emit_site(repo, sha, out)
        robots = (out / "robots.txt").read_text(encoding="utf-8")
        assert robots.startswith("User-agent: *\n")
        assert "Disallow: /mcp\n" in robots
        assert "Sitemap: https://lovspor.no/sitemap.xml\n" in robots
        assert "Sitemap: https://lovspor.no/sitemaps/companions.xml\n" in robots

    def test_rebuild_clears_stale_sitemap_and_robots_artifacts(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, sha = corpus
        out = tmp_path / "site"
        stale_shard = out / "sitemaps" / "lover-9.xml"
        stale_shard.parent.mkdir(parents=True)
        stale_shard.write_text("gammel", encoding="utf-8")
        (out / "sitemap.xml").write_text("gammel", encoding="utf-8")
        (out / "robots.txt").write_text("gammel", encoding="utf-8")
        emit_site(repo, sha, out)
        assert not stale_shard.exists()
        assert "gammel" not in (out / "sitemap.xml").read_text(encoding="utf-8")
        assert "gammel" not in (out / "robots.txt").read_text(encoding="utf-8")


class TestRedirectArtifacts:
    def test_redirect_artifacts_land_at_the_site_root(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, sha = corpus
        out = tmp_path / "site"
        emit_site(repo, sha, out)
        payload = json.loads((out / "redirect-map.json").read_text(encoding="utf-8"))
        assert payload == {"schema_version": "1", "redirects": [], "gone": []}
        snippet = (out / "redirects.caddy").read_text(encoding="utf-8")
        assert snippet.startswith("# Generated by lovspor publish-site")

    def test_rebuild_clears_stale_redirect_artifacts(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, sha = corpus
        out = tmp_path / "site"
        out.mkdir()
        (out / "redirect-map.json").write_text("gammel", encoding="utf-8")
        (out / "redirects.caddy").write_text("gammel", encoding="utf-8")
        emit_site(repo, sha, out)
        assert "gammel" not in (out / "redirect-map.json").read_text(encoding="utf-8")
        assert "gammel" not in (out / "redirects.caddy").read_text(encoding="utf-8")


class _Hrefs(HTMLParser):
    """Every href/src of one page, and every id it carries (fragment targets)."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []
        self.ids: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del tag
        for name, value in attrs:
            if value is not None and name in ("href", "src"):
                self.links.append(value)
            if value is not None and name == "id":
                self.ids.add(value)


def _parsed(page: Path) -> _Hrefs:
    parser = _Hrefs()
    parser.feed(page.read_text(encoding="utf-8"))
    return parser


def _companion_urls(value: object) -> list[str]:
    """Every string in a companion that names a page on this site."""
    if isinstance(value, dict):
        return [url for item in value.values() for url in _companion_urls(item)]
    if isinstance(value, list):
        return [url for item in value for url in _companion_urls(item)]
    return [value] if isinstance(value, str) and value.startswith(SITE_ORIGIN + "/") else []


def _site_path(link: str, page: str) -> str | None:
    """The site path a link points at, or None for an external https link.

    The closed href policy (ADR-0013 §2) admits site-relative canonical paths,
    absolute URLs under the site origin, and approved https source links; a
    bare fragment means the page itself. Anything else — a relative path, a
    foreign scheme — cannot be shown to land on an emitted URL, so it is
    returned as-is and fails the lookup.
    """
    if link.startswith("#"):
        return page + link
    if link.startswith(SITE_ORIGIN + "/"):
        return link[len(SITE_ORIGIN) :]
    if link.startswith("https://") and not link.startswith(SITE_ORIGIN):
        return None
    return link


def _dead_links(out: Path) -> list[str]:
    """``<page>: <link>`` for every internal link that lands on nothing emitted."""
    site_pages = {page.path for page in emitted_pages()}
    ids = {"/" + str(p.parent.relative_to(out)) + "/": _parsed(p).ids for p in out.rglob("*.html")}
    sources = [(p, _parsed(p).links) for p in out.rglob("*.html")]
    sources += [(p, _companion_urls(json.loads(p.read_bytes()))) for p in out.rglob("index.json")]
    dead = []
    for source, links in sources:
        page = "/" + str(source.parent.relative_to(out)) + "/"
        for link in links:
            target = _site_path(link, page)
            if target is not None and not _lands(out, target, (site_pages, ids)):
                dead.append(f"{source.relative_to(out)}: {link}")
    return dead


def _lands(out: Path, target: str, emitted: tuple[set[str], dict[str, set[str]]]) -> bool:
    """A corpus target must be an emitted file; any other path a site page."""
    site_pages, ids = emitted
    path, _, fragment = target.partition("#")
    if not path.startswith("/"):
        return False
    if path.split("/")[1] not in ("lov", "forskrift"):
        return path in site_pages and not fragment
    served = out / path.lstrip("/") / "index.html" if path.endswith("/") else out / path[1:]
    return served.is_file() and (not fragment or fragment in ids.get(path, set()))


class TestInternalLinks:
    """ADR-0013 Decision 8: no internal link in the built site points at a
    non-emitted URL — walked over every emitted page and companion, not just
    the one cross-reference the resolver test follows."""

    def test_every_internal_link_lands_on_an_emitted_url(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, sha = corpus
        out = tmp_path / "site"
        emit_site(repo, sha, out)
        assert _dead_links(out) == []

    def test_the_walk_sees_links_from_every_source_kind(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        """Guards the check itself: an empty walk would pass vacuously."""
        repo, sha = corpus
        out = tmp_path / "site"
        emit_site(repo, sha, out)
        page_links = _parsed(out / "lov/testloven/paragraf/1/index.html").links
        assert "/forskrift/testforskriften/paragraf/2/" in page_links
        assert "/observatory/" in page_links
        parent = _companion_urls(
            json.loads((out / "lov/testloven/paragraf/1/index.json").read_bytes())
        )
        assert f"{SITE_ORIGIN}/lov/testloven/" in parent

    def test_a_link_to_a_retired_page_is_reported(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, sha = corpus
        out = tmp_path / "site"
        emit_site(repo, sha, out)
        target = out / "forskrift/testforskriften/paragraf/2"
        for artifact in target.iterdir():
            artifact.unlink()
        target.rmdir()
        dead = _dead_links(out)
        assert "lov/testloven/paragraf/1/index.html: /forskrift/testforskriften/paragraf/2/" in dead

    def test_a_dangling_companion_url_is_reported(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, sha = corpus
        out = tmp_path / "site"
        emit_site(repo, sha, out)
        companion = out / "lov/testloven/paragraf/1/index.json"
        data = json.loads(companion.read_bytes())
        data["links"]["parent"] = f"{SITE_ORIGIN}/lov/ukjent/"
        companion.write_text(json.dumps(data), encoding="utf-8")
        assert _dead_links(out) == [
            f"lov/testloven/paragraf/1/index.json: {SITE_ORIGIN}/lov/ukjent/"
        ]

    def test_a_dangling_src_is_reported(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
    ) -> None:
        repo, sha = corpus
        out = tmp_path / "site"
        emit_site(repo, sha, out)
        page = out / "lov/testloven/index.html"
        html = page.read_text(encoding="utf-8")
        page.write_text(
            html.replace("</body>", '<img src="/ukjent-side/"></body>'),
            encoding="utf-8",
        )
        assert _dead_links(out) == ["lov/testloven/index.html: /ukjent-side/"]

    @pytest.mark.parametrize(
        "link",
        [
            "/lov/ukjent/",
            "/ukjent-side/",
            "lov/testloven/",
            "javascript:alert(1)",
            f"{SITE_ORIGIN}/lov/testloven/#ingen-slik-id",
            "/observatory/#fragment",
        ],
    )
    def test_links_that_land_on_nothing_emitted_are_refused(
        self,
        corpus: tuple[Path, str],
        tmp_path: Path,
        link: str,
    ) -> None:
        repo, sha = corpus
        out = tmp_path / "site"
        emit_site(repo, sha, out)
        page = out / "lov/testloven/index.html"
        html = page.read_text(encoding="utf-8")
        page.write_text(html.replace("</body>", f'<a href="{link}">x</a></body>'), encoding="utf-8")
        assert _dead_links(out) == [f"lov/testloven/index.html: {link}"]


class TestRevisionLogParser:
    def test_a_path_line_before_any_commit_header_is_dropped(self) -> None:
        """A path with no preceding commit header has no attributable
        revision; it must vanish rather than carry a fabricated one."""
        stdout = "orphan.md\n\x00abc 2026-02-01T00:00:00+00:00\nlover/a.md"
        revisions = publish_emit._parse_revision_log(stdout)
        assert "orphan.md" not in revisions
        assert revisions["lover/a.md"].sha == "abc"

    def test_the_sha_is_everything_before_the_first_space(self) -> None:
        """fromisoformat accepts a space date-time separator, so only a
        first-space split keeps the sha and the timestamp apart."""
        stdout = "\x00abc 2026-02-01 00:00:00+00:00\nlover/a.md"
        revisions = publish_emit._parse_revision_log(stdout)
        assert revisions["lover/a.md"].sha == "abc"
        assert revisions["lover/a.md"].committed_at == "2026-02-01T00:00:00+00:00"
