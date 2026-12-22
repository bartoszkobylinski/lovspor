"""Quotation sources read through one name index per corpus commit (#1414).

The index and the batched reads must give the bytes the per-file ``git show``
path gave (#1391): the reference below is that path, kept here as it was.
"""

import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from lovspor.forarbeider import quotation_corpus
from lovspor.forarbeider.document_models import DocumentExtraction
from lovspor.forarbeider.quotation_corpus import (
    FORARBEIDER,
    LAWS,
    _citation,
    _names,
    document_text,
    front_matter,
    gather_sources,
    name_index,
    statute_version,
    wanted,
)
from lovspor.forarbeider.quotation_models import (
    OfficialDocument,
    QuotationSources,
    StatuteVersion,
    sources_text,
)
from lovspor.timetravel import (
    MissingObjectError,
    RevisionResult,
    committed_blobs,
    committed_files,
    read_committed,
    read_objects,
    resolve_commit,
)
from tests.unit.test_forarbeider_innst_l_fc5 import extract
from tests.unit.test_forarbeider_innst_l_quotations import LAW, _git, checkout, markdown

INNST = (
    "inns-201617-004l",
    "inns-201617-257l",
    "inns-201920-296l",
    "inns-202425-106l",
    "inns-202425-142l",
    "inns-202526-037l",
)
SHARED = "lover/naturmangfoldloven-sambygging.md"
RENAMED = "lover/naturmangfoldloven-nml-ny.md"


def _show(repo: Path, name: str) -> str:
    return subprocess.run(
        ["git", "show", name], cwd=repo, capture_output=True, text=True, check=True
    ).stdout


def _old_revisions(repo: Path, path: str, at: str) -> list[RevisionResult]:
    follow = ["log", "--follow", "--format=%x00%H %aI", "--name-only", at, "--", path]
    log = subprocess.run(
        ["git", "-c", "core.quotePath=false", *follow],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    blocks = [block.split() for block in log.split("\0") if block.strip()]
    return [
        RevisionResult(_show(repo, f"{sha}:{named}"), sha, datetime.fromisoformat(iso))
        for sha, iso, named in blocks
    ]


def _old_document(repo: Path, at: str, path: str, citations: frozenset[str]) -> object:
    revisions = _old_revisions(repo, path, at) if citations else []
    fields = front_matter(revisions[0].content) if revisions else {}
    citation = _citation(fields)
    if citation is None or citation not in citations:
        return None
    return OfficialDocument(
        document_id=str(fields.get("document_id")),
        citation=citation,
        corpus_commit=revisions[0].sha,
        path=path,
        version_id=str(fields.get("version_id")),
        text=document_text(revisions[0].content),
    )


def reference(extraction: DocumentExtraction, repo: Path) -> QuotationSources:
    """The #1391 path: one ``git show`` per file and per version, nothing kept."""
    asked, at = wanted(extraction), resolve_commit(repo)
    laws = [
        path
        for path in committed_files(repo, at, LAWS)
        if path.endswith(".md") and _names(front_matter(_show(repo, f"{at}:{path}"))) & asked.acts
    ]
    found = (
        statute_version(r, p, asked.sections) for p in laws for r in _old_revisions(repo, p, at)
    )
    paths = committed_files(repo, at, "/".join(FORARBEIDER))
    documents = (_old_document(repo, at, p, asked.citations) for p in paths if p.endswith(".md"))
    return QuotationSources(
        document_id=extraction.document_id,
        statutes=tuple(v for v in found if isinstance(v, StatuteVersion)),
        documents=tuple(d for d in documents if isinstance(d, OfficialDocument)),
    )


def corpus(root: Path) -> Path:
    """The #1391 checkout, then a rename, an act sharing the name, and CR line ends."""
    repo = checkout(root)
    (repo / "lover" / "uncommitted-naturmangfoldloven.md").unlink()
    _git(repo, "mv", LAW, RENAMED)
    _git(repo, "commit", "-q", "-m", "rename", when="2026-08-01T12:00:00+00:00")
    shared = markdown("nml-2017.md").replace("nl-20090619-100", "nl-20090619-200")
    (repo / SHARED).write_text(shared.replace("\n", "\r\n"), encoding="utf-8", newline="")
    (repo / "lover" / "andre-\u00e6\u00f8\u00e5 lov.md").write_text(
        "a\rb\r\nc\n", encoding="utf-8", newline=""
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "shared", when="2026-09-01T12:00:00+00:00")
    return repo


@pytest.fixture(scope="module")
def repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return corpus(tmp_path_factory.mktemp("index") / "lovverk")


@pytest.mark.parametrize("publication_id", INNST)
def test_the_index_gives_the_bytes_the_per_file_path_gave(repo: Path, publication_id: str) -> None:
    extraction = extract(publication_id)
    expected = sources_text(reference(extraction, repo)).encode()
    assert sources_text(gather_sources(extraction, repo)).encode() == expected


def test_the_constructed_corpus_reaches_every_branch(repo: Path) -> None:
    gathered = gather_sources(extract("inns-201617-257l"), repo)
    assert {v.path for v in gathered.statutes} == {RENAMED, SHARED}
    assert {v.act_id for v in gathered.statutes} == {"nl-20090619-100", "nl-20090619-200"}
    assert len(gathered.documents) == 1


def test_a_document_naming_nothing_reads_no_checkout(tmp_path: Path) -> None:
    extraction = extract("inns-202425-142l")
    assert not any(wanted(extraction))
    gathered = gather_sources(extraction, tmp_path / "no-checkout-here")
    assert gathered == QuotationSources(
        document_id=extraction.document_id, statutes=(), documents=()
    )


def test_an_index_kept_for_one_commit_is_not_used_for_the_next(tmp_path: Path) -> None:
    repo = corpus(tmp_path / "lovverk")
    first = resolve_commit(repo)
    before = gather_sources(extract("inns-201617-257l"), repo)
    renamed = markdown("nml-2017.md").replace("naturmangfoldloven", "naturlova")
    (repo / RENAMED).write_text(
        renamed.replace("Naturmangfoldloven", "Naturlova"), encoding="utf-8"
    )
    _git(repo, "commit", "-q", "-am", "names", when="2026-10-01T12:00:00+00:00")
    after = gather_sources(extract("inns-201617-257l"), repo)
    assert {v.path for v in before.statutes} == {RENAMED, SHARED}
    assert {v.path for v in after.statutes} == {SHARED}
    assert sources_text(after) == sources_text(reference(extract("inns-201617-257l"), repo))
    assert "naturmangfoldloven" in dict(name_index(repo, first))[RENAMED]
    assert "naturmangfoldloven" not in dict(name_index(repo, resolve_commit(repo)))[RENAMED]


def test_a_new_commit_reads_only_the_blobs_it_changed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = corpus(tmp_path / "lovverk")
    name_index(repo, resolve_commit(repo))
    (repo / SHARED).write_text(markdown("nml-2016.md"), encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "one", when="2026-10-01T12:00:00+00:00")
    asked: list[list[str]] = []

    def counted(at: Path, names: list[str]) -> list[str]:
        asked.append(names)
        return read_objects(at, names)

    monkeypatch.setattr(quotation_corpus, "read_objects", counted)
    head = resolve_commit(repo)
    index = name_index(repo, head)
    assert asked == [[dict(committed_blobs(repo, head, LAWS))[SHARED]]]
    assert dict(index)[SHARED] == _names(front_matter(markdown("nml-2016.md")))


def test_the_index_ignores_the_working_tree(repo: Path) -> None:
    head = resolve_commit(repo)
    (repo / "lover" / "stray-naturmangfoldloven.md").write_text(markdown("nml-2017.md"), "utf-8")
    try:
        assert [path for path, _ in name_index(repo, head)] == committed_files(repo, head, LAWS)
    finally:
        (repo / "lover" / "stray-naturmangfoldloven.md").unlink()


def test_batched_reads_give_what_git_show_gives(repo: Path) -> None:
    head = resolve_commit(repo)
    paths = committed_files(repo, head, LAWS)
    names = [f"{head}:{path}" for path in paths] + [f"{head}:{paths[0]}"]
    assert read_objects(repo, names) == [read_committed(repo, head, p) for p in [*paths, paths[0]]]
    assert "\r" not in "".join(read_objects(repo, names))


def test_committed_blobs_name_each_file_by_its_blob(repo: Path) -> None:
    head = resolve_commit(repo)
    blobs = committed_blobs(repo, head, LAWS)
    assert [path for path, _ in blobs] == committed_files(repo, head, LAWS)
    for path, blob in blobs:
        assert _show(repo, blob) == read_committed(repo, head, path)


@pytest.mark.parametrize("name", ["0" * 40, "HEAD:lover/none.md", "HEAD:lover", "HEAD"])
def test_a_name_that_answers_no_blob_is_refused(repo: Path, name: str) -> None:
    with pytest.raises(MissingObjectError, match="no blob answers"):
        read_objects(repo, [f"HEAD:{LAWS}/{Path(RENAMED).name}", name])


def test_no_names_start_no_process(tmp_path: Path) -> None:
    assert read_objects(tmp_path / "missing", []) == []


def test_revision_cache_is_scoped_to_commit_and_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = corpus(tmp_path / "lovverk")
    first = resolve_commit(repo)
    calls: list[tuple[str, str]] = []
    original = quotation_corpus.list_revisions

    def counted(at: Path, path: str, commit: str) -> list[RevisionResult]:
        calls.append((commit, path))
        return original(at, path, commit)

    monkeypatch.setattr(quotation_corpus, "list_revisions", counted)
    before = quotation_corpus._revisions(repo, first, RENAMED)
    assert before
    assert quotation_corpus._revisions(repo, first, RENAMED) == before
    other = quotation_corpus._revisions(repo, first, SHARED)
    assert other
    assert calls == [(first, RENAMED), (first, SHARED)]

    (repo / RENAMED).write_text(markdown("nml-2016.md"), encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "new revision", when="2026-10-01T12:00:00+00:00")
    second = resolve_commit(repo)
    after = quotation_corpus._revisions(repo, second, RENAMED)
    assert calls == [(first, RENAMED), (first, SHARED), (second, RENAMED)]
    assert after[0].sha == second
    assert after[0].content == markdown("nml-2016.md")
    assert after[1:] == before
    assert quotation_corpus._revisions(repo, first, RENAMED) == before
