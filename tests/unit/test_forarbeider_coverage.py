"""Published forarbeider as a corpus coverage fact (#1311, #1237).

The count is the documents ``list_forarbeider`` serves, read from the pinned
lovverk commit by the MCP module's own predicate; every fixture is
``render_published``'s bytes (``forarbeider_mcp_fixtures``). Units first —
the shared predicate against the MCP listing, the manifest block at a
commit, the facts of an old and a new block — then two real builds: the
status twins, ``corpus-coverage.json`` and ``site-facts.json`` state one
value with one status.
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from lovspor.mcp_forarbeider import ForarbeiderDataset, ServedCount, count_served
from lovspor.publish.coverage import coverage_block, forarbeider_coverage
from lovspor.publish.emit import emit_site
from lovspor.site.build import SiteInputs, build_site
from lovspor.site.coverage import COVERAGE_JSON_NAME, ManifestCoverage, corpus_coverage_facts
from lovspor.snapshot import CorpusSnapshot
from lovspor.tool_surface import describe_tool_surface
from tests.unit.forarbeider_mcp_fixtures import DOCUMENTS, published, published_with, write
from tests.unit.site_fixtures import (
    add_publication,
    available_observation,
    checkout_for,
    commit_all,
    document_for,
    run_git,
    throwaway_checkout,
    throwaway_corpus,
    with_surface,
)

PUBLISHED = "corpus.coverage.forarbeider.published"
INNST = "corpus.coverage.forarbeider.by_type.innst-l"
PROP_L = "corpus.coverage.forarbeider.by_type.prop-l"
UNREADABLE = "corpus.coverage.forarbeider.unreadable"
_STATUS_PAGES = ("/status/", "/en/status/", "/pl/status/")
_COUNT_LABEL_ENDINGS = {
    "/status/": ("search_forarbeider</code>", "publiseringsformatet"),
    "/en/status/": ("search_forarbeider</code>", "publication format"),
    "/pl/status/": ("search_forarbeider</code>", "formatu publikacji"),
}


def _types(**counts: int) -> dict[str, int]:
    """Served documents per ``document_type``: each family the server knows, zero included."""
    return {"prop-l": 0, "prop-ls": 0, "otprp": 0, "innst-l": 0, **counts}


def _counted(published: int, unreadable: int) -> dict[str, object]:
    """The manifest block of ``published`` Prop. L files and ``unreadable`` refused ones."""
    by_type = _types(**{"prop-l": published})
    return {"published": published, "unreadable": unreadable, "by_document_type": by_type}


def _publish(corpus: Path, *document_ids: str) -> None:
    for document_id in document_ids:
        write(corpus, document_id, published(document_id=document_id))


def _malformed(corpus: Path) -> None:
    """A truncated file, and a published file under another document's name."""
    write(corpus, "regjeringen-7", published(document_id="regjeringen-7")[:40])
    write(corpus, "regjeringen-8", published(document_id="regjeringen-9"))


def _folder(corpus: Path) -> list[tuple[str, bytes | None]]:
    folder = corpus / DOCUMENTS
    return [
        (path.name, None if path.is_symlink() else path.read_bytes())
        for path in sorted(folder.iterdir())
    ]


class TestSharedPredicate:
    def test_the_count_is_what_the_listing_serves_and_names_unreadable(
        self, tmp_path: Path
    ) -> None:
        _publish(tmp_path, "regjeringen-1", "regjeringen-2")
        _malformed(tmp_path)
        (tmp_path / DOCUMENTS / "notes.txt").write_text("not a document", encoding="utf-8")
        (tmp_path / DOCUMENTS / "regjeringen-3.md").symlink_to(tmp_path / DOCUMENTS / "notes.txt")
        listing = ForarbeiderDataset(tmp_path).list_forarbeider()

        count = count_served(_folder(tmp_path))

        assert (count.served, count.unreadable) == (
            len(listing["documents"]),
            len(listing["unreadable"]),
        )
        assert count == ServedCount(
            served=2, unreadable=3, by_document_type=_types(**{"prop-l": 2})
        )

    def test_nothing_is_a_zero(self) -> None:
        assert count_served([]) == ServedCount(served=0, unreadable=0, by_document_type=_types())

    def test_each_served_document_is_counted_under_its_own_type(self) -> None:
        files = [
            ("regjeringen-1.md", published(document_id="regjeringen-1")),
            ("regjeringen-2.md", published(document_id="regjeringen-2", document_type="otprp")),
            ("regjeringen-3.md", published(document_id="regjeringen-3", document_type="prop-ls")),
        ]
        count = count_served(files)
        assert count.by_document_type == _types(**{"prop-l": 1, "otprp": 1, "prop-ls": 1})
        assert sum(count.by_document_type.values()) == count.served == 3


@pytest.fixture
def corpus(tmp_path: Path) -> Path:
    root, _ = throwaway_corpus(tmp_path / "lovverk")
    return root


def _block_at(corpus: Path) -> dict[str, Any]:
    sha = commit_all(corpus, "forarbeider")
    return coverage_block(corpus, sha, CorpusSnapshot(corpus, sha))


class TestManifestBlock:
    def test_a_commit_without_the_folder_is_a_measured_zero(self, corpus: Path) -> None:
        assert forarbeider_coverage(corpus, _head(corpus)) == _counted(0, 0)

    def test_one_published_document_is_counted(self, corpus: Path) -> None:
        _publish(corpus, "regjeringen-1")

        assert _block_at(corpus)["forarbeider"] == _counted(1, 0)

    def test_several_are_counted_and_malformed_files_are_excluded(self, corpus: Path) -> None:
        _publish(corpus, "regjeringen-1", "regjeringen-2", "regjeringen-3")
        _malformed(corpus)

        assert _block_at(corpus)["forarbeider"] == _counted(3, 2)

    def test_a_committed_symlink_is_not_served(self, corpus: Path) -> None:
        _publish(corpus, "regjeringen-1")
        (corpus / DOCUMENTS / "regjeringen-2.md").symlink_to("regjeringen-1.md")

        assert _block_at(corpus)["forarbeider"] == _counted(1, 1)

    def test_git_count_matches_listing_for_invalid_files_and_document_named_directory(
        self, corpus: Path
    ) -> None:
        _publish(corpus, "regjeringen-1")
        write(corpus, "regjeringen-2", b"\xff")
        write(
            corpus,
            "regjeringen-3",
            published_with({"manifest_sha256": None}, document_id="regjeringen-3"),
        )
        directory = corpus / DOCUMENTS / "regjeringen-4.md"
        directory.mkdir()
        (directory / "nested.md").write_bytes(published(document_id="regjeringen-5"))
        (corpus / DOCUMENTS / "ignored.txt").write_bytes(b"\xff")
        sha = commit_all(corpus, "invalid forarbeider entries")

        listing = ForarbeiderDataset(corpus).list_forarbeider()

        assert len(listing["documents"]) == 1
        assert len(listing["unreadable"]) == 3
        assert forarbeider_coverage(corpus, sha) == _counted(
            len(listing["documents"]), len(listing["unreadable"])
        )

    def test_the_pinned_commit_is_read_not_the_working_tree(self, corpus: Path) -> None:
        _publish(corpus, "regjeringen-1")
        sha = commit_all(corpus, "one forarbeid")
        _publish(corpus, "regjeringen-2")
        (corpus / DOCUMENTS / "regjeringen-1.md").unlink()

        assert forarbeider_coverage(corpus, sha) == _counted(1, 0)

    def test_no_central_or_local_total_moves(self, corpus: Path) -> None:
        before = coverage_block(corpus, _head(corpus), CorpusSnapshot(corpus, _head(corpus)))
        _publish(corpus, "regjeringen-1", "regjeringen-2")
        after = _block_at(corpus)

        assert after["central"] == before["central"]
        assert after["lokale_forskrifter"] == before["lokale_forskrifter"]
        assert after["schema_version"] == before["schema_version"] == "1"


def _head(corpus: Path) -> str:
    return run_git(corpus, "rev-parse", "HEAD")


def _block(**forarbeider: Any) -> dict[str, Any]:
    return {
        "schema_version": "1",
        "central": {"manifest_generated_at": None},
        "lokale_forskrifter": None,
        "history": {"first_manifest_commit": None, "first_recorded_at": None, "reason": "shallow"},
        **forarbeider,
    }


def _facts(block: dict[str, Any] | None) -> dict[str, Any]:
    coverage = None if block is None else ManifestCoverage.model_validate(block)
    return {source.id: source for source in corpus_coverage_facts(coverage)}


class TestFacts:
    def test_a_block_from_before_the_field_is_unknown_never_zero(self) -> None:
        facts = _facts(_block())

        for fact_id in (PUBLISHED, UNREADABLE):
            assert facts[fact_id].value is None
            assert facts[fact_id].unknown == "not_in_manifest"

    def test_a_manifest_without_any_block_is_unknown(self) -> None:
        assert _facts(None)[PUBLISHED].unknown == "not_in_manifest"

    def test_a_measured_zero_is_a_zero(self) -> None:
        facts = _facts(_block(forarbeider={"published": 0, "unreadable": 0}))

        assert facts[PUBLISHED].value == 0
        assert facts[PUBLISHED].unknown is None
        assert facts[PUBLISHED].field == "coverage.forarbeider.published"

    def test_the_measured_count_is_the_block_s(self) -> None:
        facts = _facts(_block(forarbeider={"published": 4, "unreadable": 1}))

        assert (facts[PUBLISHED].value, facts[UNREADABLE].value) == (4, 1)

    def test_a_block_from_before_the_split_reads_unknown_per_type(self) -> None:
        facts = _facts(_block(forarbeider={"published": 4, "unreadable": 1}))

        for fact_id in (INNST, PROP_L):
            assert (facts[fact_id].value, facts[fact_id].unknown) == (None, "not_in_manifest")

    def test_the_split_is_the_block_s_and_a_missing_type_is_a_measured_zero(self) -> None:
        block = {"published": 3, "unreadable": 0, "by_document_type": {"innst-l": 1, "prop-l": 2}}
        facts = _facts(_block(forarbeider=block))

        assert (facts[INNST].value, facts[PROP_L].value) == (1, 2)
        assert facts["corpus.coverage.forarbeider.by_type.otprp"].value == 0
        assert facts[INNST].field == "coverage.forarbeider.by_document_type.innst-l"


def _build(root: Path, prepare: Any = None) -> Path:
    checkout, _ = throwaway_checkout(root / "lovspor")
    lovspor_commit = add_publication(checkout)
    corpus, corpus_commit = throwaway_corpus(root / "lovverk")
    if prepare is not None:
        prepare(corpus)
        corpus_commit = commit_all(corpus, "forarbeider")
    emit_site(corpus, corpus_commit, root / "corpus-site")
    manifest = root / "corpus-site" / "site-manifest.json"
    descriptor = describe_tool_surface(corpus)
    observation = with_surface(available_observation(), descriptor.schema_sha256)
    document = document_for(observation, checkout_for(lovspor_commit, descriptor.schema_sha256))
    capabilities = root / "capabilities.json"
    capabilities.write_text(json.dumps(document), encoding="utf-8")
    out = root / "site"
    inputs = SiteInputs(
        checkout=checkout,
        corpus=corpus,
        corpus_manifest=manifest,
        capabilities=capabilities,
        out=out,
    )
    build_site(inputs)
    return out


def _with_documents(corpus: Path) -> None:
    _publish(corpus, "regjeringen-1", "regjeringen-2")
    _malformed(corpus)


def _rendered(out: Path, path: str, fact_id: str) -> list[str]:
    markup = (out / path.lstrip("/") / "index.html").read_text(encoding="utf-8")
    return re.findall(
        rf'<span data-fact="{re.escape(fact_id)}" data-kind="\w+">([^<]*)</span>', markup
    )


def _assert_labelled_counts(out: Path, path: str) -> None:
    markup = (out / path.lstrip("/") / "index.html").read_text(encoding="utf-8")
    section = markup.split('id="coverage-forarbeider"', 1)[1].split("</p>", 1)[0]
    for fact_id, label_end in zip((PUBLISHED, UNREADABLE), _COUNT_LABEL_ENDINGS[path], strict=True):
        assert re.search(
            rf'{re.escape(label_end)}: <span data-fact="{re.escape(fact_id)}" '
            r'data-kind="corpus">[^<]+</span>\.',
            section,
        )


def _json(out: Path, name: str) -> dict[str, Any]:
    return json.loads((out / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _build(tmp_path_factory.mktemp("forarbeider-site"), _with_documents)


class TestBuild:
    def test_the_json_states_the_count_measured_at_the_release_commit(self, site: Path) -> None:
        coverage = _json(site, COVERAGE_JSON_NAME)
        facts = {fact["id"]: fact for fact in coverage["facts"]}
        manifest = _json(site.parent / "corpus-site", "site-manifest.json")

        assert facts[PUBLISHED]["status"] == "measured"
        assert facts[PUBLISHED]["value"] == 2
        assert facts[PUBLISHED]["unit"] == "published documents"
        assert facts[UNREADABLE]["value"] == 2
        assert coverage["release"]["corpus_commit"] == manifest["corpus_commit"]
        assert manifest["coverage"]["forarbeider"] == _counted(2, 2)
        assert facts[PROP_L]["value"] == 2
        assert (facts[INNST]["status"], facts[INNST]["value"]) == ("measured", 0)

    def test_the_central_counts_do_not_include_forarbeider(self, site: Path) -> None:
        manifest = _json(site.parent / "corpus-site", "site-manifest.json")

        assert manifest["documents"] == 1
        assert manifest["coverage"]["central"]["lover"] == {"current": 1, "removed": 0}

    @pytest.mark.parametrize("fact_id", [PUBLISHED, UNREADABLE])
    def test_pages_json_and_ledger_state_one_value(self, site: Path, fact_id: str) -> None:
        json_value = {f["id"]: f for f in _json(site, COVERAGE_JSON_NAME)["facts"]}[fact_id]
        field = f"coverage.forarbeider.{fact_id.rsplit('.', 1)[1]}"
        ledger = [e for e in _json(site, "site-facts.json")["facts"] if e["field"] == field]
        rendered = {text for path in _STATUS_PAGES for text in _rendered(site, path, fact_id)}

        assert rendered == {str(json_value["value"])}
        assert {entry["value"] for entry in ledger} == {json_value["value"]}
        assert {entry["page"] for entry in ledger} == {*_STATUS_PAGES, f"/{COVERAGE_JSON_NAME}"}
        assert all("unknown" not in entry for entry in ledger)

    @pytest.mark.parametrize("path", _STATUS_PAGES)
    def test_each_twin_states_the_basis_and_the_incompleteness(self, site: Path, path: str) -> None:
        markup = (site / path.lstrip("/") / "index.html").read_text(encoding="utf-8")
        section = markup.split('id="coverage-forarbeider"', 1)[1].split("<h3", 1)[0]

        assert "åndsverkloven § 14" in section
        assert "NLOD" in section
        assert _rendered(site, path, "corpus.commit")

    @pytest.mark.parametrize("path", _STATUS_PAGES)
    def test_counts_follow_labels_on_each_twin(self, site: Path, path: str) -> None:
        _assert_labelled_counts(site, path)


def test_an_older_manifest_without_the_field_reads_unknown_everywhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A site manifest emitted before the field: unknown on every twin and in both JSONs."""
    original = coverage_block

    def without_forarbeider(*args: Any) -> dict[str, object]:
        block = original(*args)
        del block["forarbeider"]
        return block

    monkeypatch.setattr("lovspor.publish.emit.coverage_block", without_forarbeider)
    out = _build(tmp_path, _with_documents)

    fact = {f["id"]: f for f in _json(out, COVERAGE_JSON_NAME)["facts"]}[PUBLISHED]
    ledger = [
        e
        for e in _json(out, "site-facts.json")["facts"]
        if e["field"] == "coverage.forarbeider.published"
    ]
    assert (fact["status"], fact["value"], fact["reason"]) == ("unknown", None, "not_in_manifest")
    assert {entry["unknown"] for entry in ledger} == {"not_in_manifest"}
    assert {entry["value"] for entry in ledger} == {None}
    for path, word in zip(_STATUS_PAGES, ("ukjent", "unknown", "nieznane"), strict=True):
        (text,) = set(_rendered(out, path, PUBLISHED))
        assert word in text and "not_in_manifest" in text
        _assert_labelled_counts(out, path)


def test_an_empty_corpus_reads_a_measured_zero_everywhere(tmp_path: Path) -> None:
    out = _build(tmp_path)

    fact = {f["id"]: f for f in _json(out, COVERAGE_JSON_NAME)["facts"]}[PUBLISHED]
    assert (fact["status"], fact["value"]) == ("measured", 0)
    assert {text for path in _STATUS_PAGES for text in _rendered(out, path, PUBLISHED)} == {"0"}
    for path in _STATUS_PAGES:
        _assert_labelled_counts(out, path)
