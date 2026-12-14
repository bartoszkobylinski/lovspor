"""FC2: `terms_basis: none_identified`, the terms search record and the terms locus (#738, D4).

Architecture §3.2:
- a policy may clear on a documented absence of text-reuse terms only with an
  owner-confirmed `terms_search_record`;
- the record lists the pages searched with their read dates, the method and
  the finding, and expires at most 30 days after the search; up to 90 days
  only with its own recorded owner decision, and never after the policy's
  `valid_until`;
- the policy names a terms locus that every current proof reads; a changed
  locus denies (`terms_locus_changed`);
- the absence of terms is never a licence: the record says so.

Missing, expired, contradictory or invalid evidence fails closed. Policies stay
`terms_basis: page` by default, and their records are byte for byte as before.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from pytest_httpx import HTTPXMock

from lovspor.forarbeider import release_commands
from lovspor.regjeringen_fetch.models import FetchRun, evidence_file_name
from tests.unit import test_forarbeider_policy_source as source
from tests.unit.cli_output import said
from tests.unit.forarbeider_policy_support import (
    DECIDED,
    OWNER,
    VALID,
    PolicyDesk,
    evidence_options,
    shown_phrase,
)
from tests.unit.forarbeider_release_support import said_digest
from tests.unit.test_forarbeider_policy_source import ROBOTS_BODY, _fetch, _show

LOCUS = "https://www.regjeringen.no/no/om-nettstedet/"
REUSE = "https://www.regjeringen.no/no/om-nettstedet/id2715005/"
SEARCHED = "2100-04-03T12:00:00Z"
EXPIRES = "2100-05-03T12:00:00Z"  # exactly 30 days


@pytest.fixture(autouse=True)
def _terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(release_commands, "_interactive", lambda: True)


def _locus(nonce: bytes = b"AbCd", body: bytes = b"om nettstedet") -> bytes:
    return (
        b'<html><head><meta name="csp-nonce" content="'
        + nonce
        + b'"></head><body>'
        + body
        + b"</body></html>"
    )


def _locus_run(httpx_mock: HTTPXMock, out: Path, page: bytes) -> Path:
    """An offline fetch run whose terms page is the locus."""
    original = source.TERMS
    source.TERMS = LOCUS
    try:
        return _fetch(httpx_mock, out, {"content": ROBOTS_BODY}, {"content": page})
    finally:
        source.TERMS = original


def _desk(tmp_path: Path, run_file: Path) -> PolicyDesk:
    run = FetchRun.model_validate_json(run_file.read_bytes())
    desk = PolicyDesk(tmp_path / "desk")
    assert run.terms is not None
    desk.evidence["robots_txt"] = run_file.parent / str(evidence_file_name(run.robots))
    desk.evidence["terms_page"] = run_file.parent / str(evidence_file_name(run.terms))
    desk.terms_url = LOCUS
    return desk


def _request(desk: PolicyDesk, pages: list[str] | None, **changes: Any) -> Path:
    """The owner's private request file for ``policy terms-search``."""
    listed = pages if pages is not None else [f"{LOCUS}@{SEARCHED}", f"{REUSE}@{SEARCHED}"]
    fields: dict[str, Any] = {
        "locus_url": LOCUS,
        "locus_copy": str(desk.evidence["terms_page"]),
        "pages": [_page(item) for item in listed],
        "method": "read the locus and every page it links to on reuse; site search for vilkar",
        "expires_at": EXPIRES,
    } | changes
    path = desk.root / "requests" / f"search-{len(list(desk.root.glob('requests/*')))}.json"
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_text(json.dumps({k: v for k, v in fields.items() if v is not None}))
    path.chmod(0o600)
    return path


def _page(item: str) -> dict[str, str]:
    url, _, moment = item.rpartition("@")
    return {"url": url or item, "read_at": moment} if url else {"url": item}


def _record(desk: PolicyDesk, pages: list[str] | None = None, **changes: Any) -> Any:
    args = ["terms-search", "--request", str(_request(desk, pages, **changes))]
    args += ["--decided", f"{OWNER}@{SEARCHED}"]
    phrase = shown_phrase(desk.invoke(args, "\n").output) + "\n"
    return desk.invoke(args, phrase)


def _recorded(desk: PolicyDesk, pages: list[str] | None = None, **changes: Any) -> str:
    result = _record(desk, pages, **changes)
    assert result.exit_code == 0, result.output
    return said_digest(result.output, "terms_search")


def _none_identified(desk: PolicyDesk, search: str, valid: str = VALID) -> Any:
    evidence = [f"{kind}={path}" for kind, path in desk.evidence.items()]
    args = ["sign-none-identified", *evidence_options(evidence), "--terms-search", search]
    args += ["--decided", f"{OWNER}@{DECIDED}", "--valid", valid]
    phrase = shown_phrase(desk.invoke(args, "\n").output) + "\n"
    return desk.invoke(args, phrase)


def _signed(desk: PolicyDesk, search: str) -> str:
    result = _none_identified(desk, search)
    assert result.exit_code == 0, result.output
    return said_digest(result.output, "policy")


VALID_TO_MAY = "2100-04-04T12:00:00Z/2100-05-10T00:00:00Z"


def test_a_documented_absence_of_terms_clears_against_the_locus(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    signed_run = _locus_run(httpx_mock, tmp_path / "signed", _locus())
    desk = _desk(tmp_path, signed_run)
    sha = _signed(desk, _recorded(desk))
    proof = _locus_run(httpx_mock, tmp_path / "later", _locus(b"ZzYy"))

    result = _show(desk, sha, proof, "2100-04-05T18:00:00Z")

    assert result.exit_code == 0, result.output
    assert said("terms_basis none_identified", result.output)
    assert said("source matches", result.output)
    assert said("automatic clearance allowed", result.output)


def test_the_record_says_the_absence_of_terms_is_no_licence(tmp_path: Path) -> None:
    desk = PolicyDesk(tmp_path / "desk")
    sha = _recorded(desk)

    record = json.loads((desk.workspace / "terms_searches" / f"{sha}.json").read_text())

    assert record["finding"] == "no_text_reuse_terms_identified"
    assert record["grants_licence"] is False
    assert record["rights_basis"] == "åndsverkloven § 14"
    assert [page["url"] for page in record["pages"]] == [LOCUS, REUSE]


def test_a_changed_locus_denies(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    signed_run = _locus_run(httpx_mock, tmp_path / "signed", _locus())
    desk = _desk(tmp_path, signed_run)
    sha = _signed(desk, _recorded(desk))
    proof = _locus_run(httpx_mock, tmp_path / "later", _locus(body=b"nye vilkar for gjenbruk"))

    result = _show(desk, sha, proof, "2100-04-05T18:00:00Z")

    assert said("source faults terms_locus_changed", result.output)
    assert said("automatic clearance denied", result.output)


def test_an_expired_search_denies(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    signed_run = _locus_run(httpx_mock, tmp_path / "signed", _locus())
    desk = _desk(tmp_path, signed_run)
    sha = _signed(desk, _recorded(desk))
    proof = _locus_run(httpx_mock, tmp_path / "later", _locus())

    result = _show(desk, sha, proof, EXPIRES)

    assert said("terms_search_expired", result.output)
    assert said("automatic clearance denied", result.output)


@pytest.mark.parametrize(
    ("expires", "decision", "ok"),
    [
        ("2100-05-03T12:00:01Z", None, False),  # 30 days and a second
        ("2100-06-02T12:00:00Z", "owner decision 2100-04-03: 60 days", True),
        ("2100-07-02T12:00:00Z", "owner decision 2100-04-03: 90 days", True),
        ("2100-07-02T12:00:01Z", "owner decision 2100-04-03: 90 days", False),
        ("2100-04-03T12:00:00Z", None, False),  # not after the search
    ],
)
def test_validity_is_30_days_or_up_to_90_with_its_own_decision(
    tmp_path: Path, expires: str, decision: str | None, ok: bool
) -> None:
    desk = PolicyDesk(tmp_path / "desk")
    result = _record(desk, expires_at=expires, extended_validity_decision=decision)
    assert (result.exit_code == 0) is ok, result.output


@pytest.mark.parametrize(
    "pages",
    [
        [f"{REUSE}@{SEARCHED}"],  # the locus was not read
        [f"{LOCUS}@2100-04-03T12:00:01Z"],  # read after the search was decided
        [f"{LOCUS}"],  # no read date
        [f"https://example.org/terms/@{SEARCHED}"],  # not regjeringen.no
    ],
)
def test_an_invalid_search_record_is_refused(tmp_path: Path, pages: list[str]) -> None:
    desk = PolicyDesk(tmp_path / "desk")
    assert _record(desk, pages=pages).exit_code != 0


def test_a_search_without_a_method_is_refused(tmp_path: Path) -> None:
    desk = PolicyDesk(tmp_path / "desk")
    assert _record(desk, method="").exit_code != 0


def test_sign_none_identified_refuses_without_a_search(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    desk = _desk(tmp_path, _locus_run(httpx_mock, tmp_path / "signed", _locus()))
    evidence = [f"{kind}={path}" for kind, path in desk.evidence.items()]
    args = ["sign-none-identified", *evidence_options(evidence)]
    args += ["--decided", f"{OWNER}@{DECIDED}", "--valid", VALID]

    result = desk.invoke(args, "\n")

    assert result.exit_code != 0
    assert not (desk.workspace / "policies").exists()


def test_the_page_basis_sign_takes_no_search(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    desk = _desk(tmp_path, _locus_run(httpx_mock, tmp_path / "signed", _locus()))
    search = _recorded(desk)

    result = desk.sign(
        options=[
            *evidence_options([f"{k}={v}" for k, v in desk.evidence.items()]),
            "--terms-search",
            search,
        ]
    )

    assert result.exit_code != 0
    assert not (desk.workspace / "policies").exists()


def test_a_naive_or_missing_expiry_is_refused(tmp_path: Path) -> None:
    desk = PolicyDesk(tmp_path / "desk")
    assert _record(desk, expires_at="2100-05-01T12:00:00").exit_code != 0
    assert _record(desk, expires_at=None).exit_code != 0


def test_sign_refuses_an_unknown_search(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    desk = _desk(tmp_path, _locus_run(httpx_mock, tmp_path / "signed", _locus()))

    assert _none_identified(desk, "e" * 64).exit_code != 0


def test_sign_refuses_a_search_that_outlives_the_policy(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    desk = _desk(tmp_path, _locus_run(httpx_mock, tmp_path / "signed", _locus()))
    search = _recorded(desk)
    short = "2100-04-04T12:00:00Z/2100-04-20T00:00:00Z"

    assert _none_identified(desk, search, short).exit_code != 0
    assert _none_identified(desk, search, VALID_TO_MAY).exit_code == 0


def test_sign_refuses_a_search_of_another_locus_copy(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    """The policy's terms_page evidence must be the very locus copy the search hashed."""
    desk = _desk(tmp_path, _locus_run(httpx_mock, tmp_path / "signed", _locus()))
    other_copy_file = desk.root / "evidence" / "other-locus.html"
    other_copy_file.write_bytes(_locus(body=b"another copy"))
    other_copy_file.chmod(0o600)
    other_copy = _recorded(desk, locus_copy=str(other_copy_file))

    result = _none_identified(desk, other_copy)

    assert result.exit_code != 0
    assert said("terms_search_copy_mismatch", result.output)


def test_the_policy_takes_its_terms_locus_from_the_search(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    desk = _desk(tmp_path, _locus_run(httpx_mock, tmp_path / "signed", _locus()))
    search = _recorded(desk, [f"{REUSE}@{SEARCHED}"], locus_url=REUSE)

    record = desk.record(_signed(desk, search))

    assert record["terms_url"] == REUSE


def test_a_tampered_search_record_refuses(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    signed_run = _locus_run(httpx_mock, tmp_path / "signed", _locus())
    desk = _desk(tmp_path, signed_run)
    search = _recorded(desk)
    sha = _signed(desk, search)
    stored = desk.workspace / "terms_searches" / f"{search}.json"
    stored.chmod(0o600)
    stored.write_text(stored.read_text().replace("2100-05-03", "2100-06-03"))
    proof = _locus_run(httpx_mock, tmp_path / "later", _locus())

    result = _show(desk, sha, proof, "2100-04-05T18:00:00Z")

    assert result.exit_code != 0
    assert said("release_record_corrupt", result.output)


def test_a_page_basis_policy_is_recorded_exactly_as_before(tmp_path: Path) -> None:
    """Backward compatible: no new key in a page-basis record, schema 1."""
    desk = PolicyDesk(tmp_path / "desk")
    sha = desk.signed(decided=DECIDED)

    record = desk.record(sha)

    assert record["schema_version"] == 1
    assert "terms_basis" not in record
    assert "terms_search_sha256" not in record


def test_a_none_identified_policy_is_schema_2_and_binds_its_search(
    httpx_mock: HTTPXMock, tmp_path: Path
) -> None:
    desk = _desk(tmp_path, _locus_run(httpx_mock, tmp_path / "signed", _locus()))
    search = _recorded(desk)
    record = desk.record(_signed(desk, search))

    assert record["schema_version"] == 2
    assert record["terms_basis"] == "none_identified"
    assert record["terms_search_sha256"] == search
    assert record["terms_url"] == LOCUS


def test_a_missing_search_record_refuses(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    signed_run = _locus_run(httpx_mock, tmp_path / "signed", _locus())
    desk = _desk(tmp_path, signed_run)
    search = _recorded(desk)
    sha = _signed(desk, search)
    (desk.workspace / "terms_searches" / f"{search}.json").unlink()
    proof = _locus_run(httpx_mock, tmp_path / "later", _locus())

    result = _show(desk, sha, proof, "2100-04-05T18:00:00Z")

    assert result.exit_code != 0
    assert said("release_record_missing", result.output)


def test_the_owner_types_a_short_phrase_that_names_the_record(tmp_path: Path) -> None:
    """#1278: the expiry is printed, not retyped; the phrase is the act and the record."""
    desk = PolicyDesk(tmp_path / "desk")
    args = ["terms-search", "--request", str(_request(desk, None))]
    args += ["--decided", f"{OWNER}@{SEARCHED}"]
    shown = desk.invoke(args, "\n").output
    phrase = shown_phrase(shown)

    assert phrase.startswith("record terms search ") and len(phrase) <= 32
    assert "until" in shown  # the expiry is still on the screen before the prompt
    assert not list((desk.workspace / "terms_searches").glob("*.json"))


def test_short_confirmation_matches_the_displayed_and_stored_record(tmp_path: Path) -> None:
    desk = PolicyDesk(tmp_path / "desk")
    args = ["terms-search", "--request", str(_request(desk, None))]
    args += ["--decided", f"{OWNER}@{SEARCHED}"]
    preview = desk.invoke(args, "\n")
    phrase = shown_phrase(preview.output)

    result = desk.invoke(args, phrase + "\n")

    assert preview.exit_code != 0
    assert result.exit_code == 0, result.output
    sha = said_digest(result.output, "terms_search")
    assert phrase == f"record terms search {sha[:12]}"
    assert (
        f"terms_search {sha[:12]} locus {LOCUS} until 2100-05-03T12:00:00+00:00"
        in (preview.output.split("Type to confirm:")[0])
    )
    assert (desk.workspace / "terms_searches" / f"{sha}.json").is_file()


def test_old_long_confirmation_does_not_record_the_search(tmp_path: Path) -> None:
    desk = PolicyDesk(tmp_path / "desk")
    args = ["terms-search", "--request", str(_request(desk, None))]
    args += ["--decided", f"{OWNER}@{SEARCHED}"]
    phrase = shown_phrase(desk.invoke(args, "\n").output)

    result = desk.invoke(args, phrase + " until 2100-05-03T12:00:00+00:00\n")

    assert result.exit_code != 0
    assert not list((desk.workspace / "terms_searches").glob("*.json"))
