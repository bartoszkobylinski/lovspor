"""The final check reads each served file once, and still trusts nothing but the disk (#1261)."""

import hashlib
import json
import os
import shutil
import uuid
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import pytest

from lovspor.publish.check import check_release
from lovspor.release import check as release_check
from lovspor.release.check import check_envelope
from lovspor.release.envelope import BUILD_PREFIX
from lovspor.release.errors import EnvelopeError
from lovspor.site.fingerprint import Known, release_content_id
from tests.unit.release_fixtures import build, make_world


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("read-once")
    releases = root / "releases"
    return releases / build(make_world(root / "world"), releases).release_content_id


@pytest.fixture
def envelope(built: Path) -> Iterator[Path]:
    """A copy beside the built one, because the fragment names that root."""
    copy = built.parent / f"{BUILD_PREFIX}{uuid.uuid4().hex}"
    shutil.copytree(built, copy)
    yield copy
    shutil.rmtree(copy)


def _served(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*")
        if path.is_file()
    }


def _a_page(envelope: Path) -> Path:
    return next(iter(sorted((envelope / "corpus" / "lov").rglob("paragraf/*/index.html"))))


def test_the_digests_handed_on_are_those_of_the_bytes_on_the_disk(envelope: Path) -> None:
    corpus = envelope / "corpus"
    read: dict[str, Known] = {}
    check_release(corpus, read)

    served = _served(corpus)
    judged = {n for n in served if n.count("/") > 1 and n.endswith(("index.html", "index.json"))}
    assert judged
    assert {name: known.sha256 for name, known in read.items()} == {n: served[n] for n in judged}
    assert release_content_id(corpus, envelope / "site", read) == release_content_id(
        corpus, envelope / "site"
    )


def test_no_page_and_no_twin_is_read_twice(envelope: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages = set((envelope / "corpus").rglob("index.*"))
    reads: Counter[Path] = Counter()
    real = Path.read_bytes

    def counted(self: Path) -> bytes:
        reads[self] += 1
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", counted)
    check_envelope(envelope)

    assert pages
    assert {path: reads[path] for path in pages} == dict.fromkeys(pages, 1)


def test_a_change_that_every_judgement_accepts_is_still_refused_by_the_id(envelope: Path) -> None:
    """Page and twin agree and show the text; only the id knows they are not what was built."""
    page = _a_page(envelope)
    page.write_bytes(page.read_bytes().replace(b"<body", b'<body data-x="1"', 1))
    twin = page.with_name("index.json")
    data = json.loads(twin.read_bytes())
    data["provenance"]["representation_hash"] = hashlib.sha256(page.read_bytes()).hexdigest()
    twin.write_text(json.dumps(data), encoding="utf-8")
    check_release(envelope / "corpus")

    with pytest.raises(EnvelopeError, match="the trees hash to"):
        check_envelope(envelope)


@pytest.mark.parametrize("name", ["corpus/lov/extra.txt", "corpus/lov/testloven/stray.html"])
def test_a_file_no_judgement_looks_at_is_refused_by_the_id(envelope: Path, name: str) -> None:
    target = envelope / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"not built")

    with pytest.raises(EnvelopeError, match="the trees hash to"):
        check_envelope(envelope)


def test_a_file_outside_the_pages_that_changed_is_refused_by_the_id(envelope: Path) -> None:
    robots = envelope / "corpus" / "robots.txt"
    robots.write_bytes(robots.read_bytes() + b"\n")

    with pytest.raises(EnvelopeError, match="the trees hash to"):
        check_envelope(envelope)


def test_a_digest_of_a_file_that_is_not_there_adds_nothing(envelope: Path) -> None:
    trees = (envelope / "corpus", envelope / "site")
    gone = {"lov/gone/index.html": Known("0" * 64, None)}

    assert release_content_id(*trees, gone) == release_content_id(*trees)


@pytest.mark.parametrize("name", ["index.html", "index.json"])
def test_a_file_changed_after_it_was_judged_is_refused(
    envelope: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """Between the judgement and the id, keeping the size and setting the time back."""
    target = _a_page(envelope).with_name(name)
    judge_site = release_check._check_site_tree

    def change_then_judge(site: Path) -> int:
        before = target.stat()
        target.write_bytes(target.read_bytes().replace(b"e", b"x", 1))
        os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns))
        return judge_site(site)

    monkeypatch.setattr(release_check, "_check_site_tree", change_then_judge)
    with pytest.raises(EnvelopeError, match="the trees hash to"):
        check_envelope(envelope)


def test_a_folder_that_cannot_be_read_is_a_named_refusal(envelope: Path) -> None:
    locked = envelope / "corpus" / "locked"
    locked.mkdir()
    (locked / "stray").write_bytes(b"not built")
    locked.chmod(0)
    try:
        with pytest.raises(EnvelopeError, match="cannot be read whole"):
            check_envelope(envelope)
    finally:
        locked.chmod(0o755)


def test_cached_corpus_digest_does_not_apply_to_same_site_path(tmp_path: Path) -> None:
    corpus, site = tmp_path / "corpus", tmp_path / "site"
    corpus.mkdir()
    site.mkdir()
    (corpus / "shared.txt").write_bytes(b"corpus")
    (site / "shared.txt").write_bytes(b"site")
    cached = {"shared.txt": Known(hashlib.sha256(b"corpus").hexdigest(), None)}

    assert release_content_id(corpus, site, cached) == release_content_id(corpus, site)
    (site / "shared.txt").write_bytes(b"changed site")
    assert release_content_id(corpus, site, cached) == release_content_id(corpus, site)


def test_replaced_file_invalidates_cached_digest(tmp_path: Path) -> None:
    from lovspor.site.fingerprint import stamp_of  # noqa: PLC0415

    corpus, site = tmp_path / "corpus", tmp_path / "site"
    corpus.mkdir()
    site.mkdir()
    target = corpus / "page.html"
    target.write_bytes(b"original")
    cached = {"page.html": Known(hashlib.sha256(b"original").hexdigest(), stamp_of(target))}
    original_id = release_content_id(corpus, site, cached)
    replacement = corpus / "replacement"
    replacement.write_bytes(b"replaced")
    replacement.replace(target)

    assert release_content_id(corpus, site, cached) == release_content_id(corpus, site)
    assert release_content_id(corpus, site, cached) != original_id


def test_fingerprint_ignores_file_and_directory_symlinks(tmp_path: Path) -> None:
    corpus, site = tmp_path / "corpus", tmp_path / "site"
    corpus.mkdir()
    site.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "file.txt").write_bytes(b"outside")
    baseline = release_content_id(corpus, site)
    (corpus / "file-link").symlink_to(outside / "file.txt")
    (corpus / "dir-link").symlink_to(outside, target_is_directory=True)
    (site / "broken-link").symlink_to(outside / "missing")

    assert release_content_id(corpus, site) == baseline
