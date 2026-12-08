"""FC1b: HTML evidence is compared by its nonce-normalized digest (#738, D4; architecture §3.3).

regjeringen.no serves a fresh CSP nonce in every page, so the raw SHA-256 of an
unchanged terms page or chapter page differs between any two fetches. FC1a
records a normalized digest beside the raw one; FC1b compares it:

- the terms page a policy signed against the terms page a current fetch run read;
- a staged chapter's source page against the page the proof run fetched.

A nonce-only change matches. Any other byte change, or a nonce outside the
rule's grammar, denies. robots.txt is always compared raw. A run record that
predates schema 3 (no normalized digest) is compared raw, as before. Storage
and file names stay keyed by the raw digest.
"""

import json
from pathlib import Path

import pytest
from pytest_httpx import HTTPXMock

from lovspor.forarbeider import release_commands
from lovspor.forarbeider.batch_clearance import PolicyVerdict
from lovspor.forarbeider.batch_models import BatchReason
from lovspor.forarbeider.policy_source import read_source_run
from lovspor.regjeringen_fetch.models import FetchRun, evidence_file_name
from lovspor.regjeringen_fetch.normalize import normalized_sha256
from tests.unit.cli_output import said
from tests.unit.forarbeider_batch_support import BatchDesk
from tests.unit.forarbeider_release_support import at_a_terminal  # noqa: F401
from tests.unit.test_forarbeider_batch_clearance import (
    _chapter,
    _evidence,
    _observed,
    _verdict,
)
from tests.unit.test_forarbeider_policy_source import (
    CH1,
    ROBOTS_BODY,
    TERMS_BODY,
    _desk_bound_to,
    _fetch,
    _published,
    _show,
)

pytestmark = pytest.mark.usefixtures("_terminal", "at_a_terminal")


@pytest.fixture
def _terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(release_commands, "_interactive", lambda: True)


@pytest.fixture
def batch(tmp_path: Path) -> BatchDesk:
    return BatchDesk(tmp_path)


def _terms(nonce: bytes, body: bytes = b"synthetic terms") -> bytes:
    return (
        b'<html><head><meta name="csp-nonce" content="' + nonce + b'">'
        b'<script nonce="'
        + nonce
        + b'">var x = 1;</script></head><body>'
        + body
        + b"</body></html>"
    )


def _signed_then_later(
    httpx_mock: HTTPXMock, tmp_path: Path, signed: bytes, later: bytes
) -> tuple[str, Path, object]:
    signed_run = _published(httpx_mock, tmp_path / "signed", signed)
    desk = _desk_bound_to(tmp_path, signed_run)
    sha = desk.signed()
    return sha, _published(httpx_mock, tmp_path / "later", later), desk


def test_a_terms_page_differing_only_by_its_nonces_still_matches(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    sha, later, desk = _signed_then_later(
        httpx_mock, tmp_path, _terms(b"AbCd1234+/=="), _terms(b"ZzYy9876&#x2B;q=")
    )

    result = _show(desk, sha, later)  # type: ignore[arg-type]

    assert result.exit_code == 0, result.output
    assert said("source matches", result.output)
    assert said("automatic clearance allowed", result.output)


@pytest.mark.parametrize(
    "later",
    [
        _terms(b"ZzYy9876", b"synthetic Terms"),  # nonce and one other byte
        _terms(b"AbCd1234+/==", b"synthetic terms!"),  # same nonce, other byte
        _terms(b"AbCd1234+/==").replace(b"</html>", b"</html>\n"),  # trailing byte
        _terms(b"AbCd1234+/==").replace(b'nonce="AbCd1234+/=="', b"nonce='AbCd1234'"),
        _terms(b"bad*nonce"),  # outside the base64 grammar
    ],
)
def test_any_other_change_or_a_nonce_outside_the_grammar_denies(
    httpx_mock: HTTPXMock, tmp_path: Path, later: bytes
) -> None:
    sha, proof, desk = _signed_then_later(httpx_mock, tmp_path, _terms(b"AbCd1234+/=="), later)

    result = _show(desk, sha, proof)  # type: ignore[arg-type]

    assert said("source faults terms_changed", result.output)
    assert said("automatic clearance denied", result.output)


def test_robots_txt_is_compared_raw(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    """A robots.txt differing only by a nonce-shaped value denies: robots is never normalized."""
    robots = b'User-agent: *\nDisallow: /sok\n# <script nonce="AAAA">\n'
    signed_run = _fetch(
        httpx_mock, tmp_path / "signed", {"content": robots}, {"content": TERMS_BODY}
    )
    desk = _desk_bound_to(tmp_path, signed_run)
    sha = desk.signed()
    changed = robots.replace(b"AAAA", b"BBBB")
    later = _fetch(httpx_mock, tmp_path / "later", {"content": changed}, {"content": TERMS_BODY})

    result = _show(desk, sha, later)

    assert said("source faults robots_changed", result.output)


def _as_schema_2(run_file: Path) -> None:
    """Rewrite a run record as FC1a's predecessor wrote it: no normalized digests."""
    data = json.loads(run_file.read_bytes())
    data["schema_version"] = 2
    for page in [data["robots"], data["terms"], *data["records"]]:
        if page is not None:
            page.pop("normalized_sha256", None)
            page.pop("normalization_rule", None)
    run_file.write_text(json.dumps(data), encoding="utf-8")


def test_a_schema_2_proof_is_compared_raw(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    """Backward compatible: identical bytes still match; a nonce-only change still denies."""
    sha, later, desk = _signed_then_later(
        httpx_mock, tmp_path, _terms(b"AbCd1234"), _terms(b"ZzYy9876")
    )
    _as_schema_2(later)
    assert said("source faults terms_changed", _show(desk, sha, later).output)  # type: ignore[arg-type]

    same = _published(httpx_mock, tmp_path / "same", _terms(b"AbCd1234"))
    _as_schema_2(same)
    assert said("source matches", _show(desk, sha, same).output)  # type: ignore[arg-type]


def test_a_changed_signed_copy_never_matches_by_normalized_digest(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    """The normalized digest is taken only from signed bytes that still hash to the policy."""
    sha, later, desk = _signed_then_later(
        httpx_mock, tmp_path, _terms(b"AbCd1234"), _terms(b"ZzYy9876")
    )
    signed_copy = desk.evidence["terms_page"]  # type: ignore[attr-defined]
    signed_copy.write_bytes(_terms(b"QqQq1111"))

    result = _show(desk, sha, later)  # type: ignore[arg-type]

    assert said("policy_evidence_changed", result.output)
    assert said("automatic clearance denied", result.output)


def test_storage_and_the_record_stay_keyed_by_the_raw_digest(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    run_file = _published(httpx_mock, tmp_path / "fetch", _terms(b"AbCd1234"))
    run = FetchRun.model_validate_json(run_file.read_bytes())
    assert run.terms is not None and run.terms.sha256 is not None
    stored = run_file.parent / str(evidence_file_name(run.terms))
    assert stored.name == f"terms-{run.terms.sha256}.html"
    assert run.terms.normalized_sha256 == normalized_sha256(_terms(b"AbCd1234"))
    assert run.terms.normalized_sha256 != run.terms.sha256


# --- a staged chapter's page against the proof run ---


def test_the_source_run_lists_normalized_digests_of_fetched_pages(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    run_file = _published(httpx_mock, tmp_path / "fetch")

    run = read_source_run(run_file)

    assert run.fetched_normalized == frozenset({(CH1, normalized_sha256(b"<html>page</html>"))})
    _as_schema_2(run_file)
    assert read_source_run(run_file).fetched_normalized == frozenset()


NONCED = '<p nonce="Zz99==">Tekst.</p>'


def test_a_chapter_page_refetched_with_new_nonces_is_fetched(batch: BatchDesk) -> None:
    desk = batch.add(1, extras={2: NONCED})
    evidence = _evidence(desk)
    result = _observed(evidence, 2).result
    page = desk.pages[2].read_bytes()
    assert b'nonce="Zz99=="' in page
    refetched = page.replace(b"Zz99==", b"Aa11==")
    verdict = _verdict(
        desk,
        fetched=frozenset({(result.source_page_url, "f" * 64)}),
        fetched_normalized=frozenset({(result.source_page_url, normalized_sha256(refetched))}),
    )

    chapter = _chapter(evidence, verdict, 2)

    assert chapter.reasons == ()


@pytest.mark.parametrize("change", ["other_bytes", "other_url", "none"])
def test_a_chapter_page_differing_beyond_nonces_is_not_fetched(
    batch: BatchDesk, change: str
) -> None:
    desk = batch.add(1)
    evidence = _evidence(desk)
    result = _observed(evidence, 2).result
    page = desk.pages[2].read_bytes()
    url = result.source_page_url
    normalized = {
        "other_bytes": frozenset({(url, normalized_sha256(page + b"<!-- x -->"))}),
        "other_url": frozenset({(url + "&x=1", normalized_sha256(page))}),
        "none": frozenset(),
    }[change]
    verdict = _verdict(desk, fetched=frozenset({(url, "f" * 64)}), fetched_normalized=normalized)

    chapter = _chapter(evidence, verdict, 2)

    assert chapter.reasons == (BatchReason.PAGE_NOT_FETCHED,)


def test_the_verdict_defaults_to_no_normalized_pages() -> None:
    """Existing callers that name only raw pages keep their behaviour."""
    assert "fetched_normalized" in PolicyVerdict._fields
    assert PolicyVerdict._field_defaults["fetched_normalized"] == frozenset()


def test_robots_body_constant_is_untouched() -> None:
    assert normalized_sha256(ROBOTS_BODY)  # the rule never errs on non-HTML bytes
