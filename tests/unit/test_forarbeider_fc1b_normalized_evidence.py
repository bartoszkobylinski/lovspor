"""FC1b review finding P1: a recorded normalized digest is never trusted, it is recomputed.

A fetch run record carries ``normalized_sha256`` beside each stored HTML page.
FC1a only checked that it is present. Since FC1b uses it to clear, a record
whose stored bytes re-hash to their raw digest but whose normalized digest was
written to match an earlier page must not clear. Clearance therefore recomputes
the normalized digest from the verified stored bytes:

- a terms page whose recorded normalized digest is not its bytes' refuses the proof;
- a fetched chapter page whose recorded normalized digest is not its bytes'
  refuses the proof;
- a fetched chapter page whose stored bytes are missing or not the recorded
  ones never establishes normalized equality.

This is the record's consistency, not proof of what regjeringen.no served: the
owner-only staging directory stays the trust boundary.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from pytest_httpx import HTTPXMock

from lovspor.forarbeider import release_commands
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_source import read_source_run
from lovspor.regjeringen_fetch.normalize import normalized_sha256
from tests.unit.cli_output import said
from tests.unit.test_forarbeider_policy_source import (
    CH1,
    _desk_bound_to,
    _published,
    _show,
)

CHAPTER = b"<html>page</html>"


@pytest.fixture(autouse=True)
def _terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(release_commands, "_interactive", lambda: True)


def _terms(nonce: bytes, body: bytes = b"synthetic terms") -> bytes:
    return (
        b'<html><head><meta name="csp-nonce" content="'
        + nonce
        + b'"></head><body>'
        + body
        + b"</body></html>"
    )


def _private(path: Path, body: bytes) -> None:
    path.write_bytes(body)
    path.chmod(0o600)


def _rewrite(run_file: Path, change: Any) -> None:
    data = json.loads(run_file.read_bytes())
    change(data)
    run_file.chmod(0o600)
    run_file.write_text(json.dumps(data), encoding="utf-8")


def _forged_terms(run_file: Path, body: bytes, normalized: str) -> None:
    """New terms bytes, recorded with a correct raw digest and a chosen normalized one."""
    raw = hashlib.sha256(body).hexdigest()
    _private(run_file.parent / f"terms-{raw}.html", body)

    def change(data: dict[str, Any]) -> None:
        data["terms"] |= {"sha256": raw, "size": len(body), "normalized_sha256": normalized}

    _rewrite(run_file, change)


def test_a_terms_page_whose_normalized_digest_is_not_its_bytes_refuses(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    signed = _terms(b"AbCd")
    signed_run = _published(httpx_mock, tmp_path / "signed", signed)
    desk = _desk_bound_to(tmp_path, signed_run)
    sha = desk.signed()
    later = _published(httpx_mock, tmp_path / "later", _terms(b"AbCd"))
    _forged_terms(later, _terms(b"AbCd", b"changed terms"), normalized_sha256(signed))

    result = _show(desk, sha, later)

    assert result.exit_code != 0
    assert said("release_record_corrupt", result.output)
    assert not said("automatic clearance allowed", result.output)


def test_a_consistent_nonce_only_terms_change_still_matches(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    signed_run = _published(httpx_mock, tmp_path / "signed", _terms(b"AbCd"))
    desk = _desk_bound_to(tmp_path, signed_run)
    sha = desk.signed()
    later = _published(httpx_mock, tmp_path / "later", _terms(b"ZzYy"))

    assert said("automatic clearance allowed", _show(desk, sha, later).output)


def _chapter_record(data: dict[str, Any]) -> dict[str, Any]:
    (record,) = [item for item in data["records"] if item["url"] == CH1]
    return record


def test_a_chapter_page_whose_normalized_digest_is_not_its_bytes_refuses(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    run_file = _published(httpx_mock, tmp_path / "fetch")
    changed = b"<html>another page</html>"
    raw = hashlib.sha256(changed).hexdigest()
    _private(run_file.parent / f"{raw}.html", changed)

    def change(data: dict[str, Any]) -> None:
        _chapter_record(data).update(
            sha256=raw, size=len(changed), normalized_sha256=normalized_sha256(CHAPTER)
        )

    _rewrite(run_file, change)

    with pytest.raises(ForarbeiderRefusedError, match="release_record_corrupt"):
        read_source_run(run_file)


def test_a_missing_chapter_page_never_establishes_normalized_equality(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    run_file = _published(httpx_mock, tmp_path / "fetch")
    raw = hashlib.sha256(CHAPTER).hexdigest()
    (run_file.parent / f"{raw}.html").unlink()

    run = read_source_run(run_file)

    assert (CH1, raw) in run.fetched  # the raw list is the record's, as before
    assert run.fetched_normalized == frozenset()


def test_tampered_chapter_bytes_never_establish_normalized_equality(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    run_file = _published(httpx_mock, tmp_path / "fetch")
    stored = run_file.parent / f"{hashlib.sha256(CHAPTER).hexdigest()}.html"
    stored.chmod(0o600)
    stored.write_bytes(b"<html>tampered</html>")

    assert read_source_run(run_file).fetched_normalized == frozenset()


def test_a_world_readable_chapter_page_never_establishes_normalized_equality(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    run_file = _published(httpx_mock, tmp_path / "fetch")
    (run_file.parent / f"{hashlib.sha256(CHAPTER).hexdigest()}.html").chmod(0o644)

    assert read_source_run(run_file).fetched_normalized == frozenset()


def test_a_chapter_with_incorrect_recorded_size_has_no_normalized_entry(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    run_file = _published(httpx_mock, tmp_path / "fetch")
    _rewrite(run_file, lambda data: _chapter_record(data).update(size=len(CHAPTER) + 1))

    assert read_source_run(run_file).fetched_normalized == frozenset()


def test_a_symlinked_chapter_page_has_no_normalized_entry(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    run_file = _published(httpx_mock, tmp_path / "fetch")
    stored = run_file.parent / f"{hashlib.sha256(CHAPTER).hexdigest()}.html"
    target = run_file.parent / "chapter-copy.html"
    stored.rename(target)
    stored.symlink_to(target)

    assert read_source_run(run_file).fetched_normalized == frozenset()


def test_a_consistent_chapter_page_is_listed_by_its_recomputed_digest(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    run_file = _published(httpx_mock, tmp_path / "fetch")

    assert read_source_run(run_file).fetched_normalized == frozenset(
        {(CH1, normalized_sha256(CHAPTER))}
    )
