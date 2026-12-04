"""#1134 proposal: identity-only evidence for a pre-2001 act (straffeprosessloven, 1981).

Owner ruling (#1134): an original Norsk Lovtidend promulgation scan may be identity-only
evidence for a pre-2001 act. The engine may use it only to bind that act's short title in the
strict D6 title check, only when a named human has reviewed the record and its continuity
covers promulgation through the decision date (2001 on: the pinned retitle check). The
committed record is unreviewed, so it binds nothing: replay output does not change. That the
owner's review WOULD bind "straffeprosessloven" is shown on a reviewed copy in ``tmp_path``;
the committed record is never flipped here.
"""

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from lovspor.legaltime import historical_identity as hi
from lovspor.legaltime import run
from lovspor.legaltime.archive import ArchiveIndex, MemberRecord, collect, pinned_span
from lovspor.legaltime.scopes import ORPHAN
from lovspor.legaltime.titles import NO_MEMBER, ShortTitle
from tests.unit.test_legaltime_861_act_named_lists import REST, STRL, STRPL
from tests.unit.test_legaltime_1134_amended_act_titles import (
    STRPL_LIST,
    THREE,
    _archive,
    _decision,
    _law,
    _members,
    _timings,
)

COMMITTED = hi.RECORDS / "LOV-1981-05-22-25.json"
SPAN = hi.PinnedSpan(first=date(2001, 1, 2), horizon=date(2026, 11, 30))
DECISION_DATE = date(2020, 12, 4)  # FOR-2020-12-04-2592
BESL_O = {
    "LOV-1987-06-12-53", "LOV-1987-12-18-97", "LOV-1988-07-08-70", "LOV-1989-06-16-64",
    "LOV-1989-06-16-68", "LOV-1992-11-27-113", "LOV-1999-12-03-82",
}  # fmt: skip


def _raw() -> dict[str, Any]:
    raw: dict[str, Any] = json.loads(COMMITTED.read_text(encoding="utf-8"))
    return raw


def _reviewed_raw() -> dict[str, Any]:
    raw = _raw()
    raw["review"] = {
        "status": "reviewed", "reviewer": "A. Named Reviewer", "reviewed_at": "2026-12-05",
        "note": "test copy only: the owner gate, never committed",
    }  # fmt: skip
    return raw


def _record(raw: dict[str, Any]) -> hi.IdentityRecord:
    return hi.parse_record(json.dumps(raw).encode(), "test.json")


def _write(directory: Path, raw: dict[str, Any]) -> Path:
    path = directory / COMMITTED.name
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    return path


def _untitled(act: str = STRPL) -> ShortTitle:
    return ShortTitle(act=act, refusal=NO_MEMBER)


def test_the_committed_record_pins_the_promulgation_page_and_is_unreviewed() -> None:
    record = hi.load_record(COMMITTED)
    assert (record.lov_id, record.act, record.scope, record.via) == (
        "LOV-1981-05-22-25", STRPL, "identity-only", "manual-unverified",
    )  # fmt: skip
    assert (record.review.status, record.review.reviewer, record.review.reviewed_at) == (
        "unreviewed", None, None,
    )  # fmt: skip
    assert record.title.verbatim == "Lov om rettergangsmåten i straffesaker (Straffeprosessloven)."
    assert (record.title.short_title_printed, record.title.short_title) == (
        "Straffeprosessloven", "straffeprosessloven",
    )  # fmt: skip
    source = record.source
    assert (source.year, source.issue, source.issue_date, source.printed_page) == (
        1981, 15, date(1981, 6, 15), 356,
    )  # fmt: skip
    assert source.urn == "URN:NBN:no-nb_digitidsskrift_2025092580001_016"
    assert source.page_id == source.urn + "_0014"
    assert (source.image.bytes, source.image.sha256) == (
        610352, "dbc8f58ae5639209d5a89d6b081a2a771b30799c69d0149d4d2f674e7c179f7d",
    )  # fmt: skip
    assert {r.sha256 for r in source.image_rechecks} == {source.image.sha256}
    assert source.masthead.sha256.startswith("a9a31cab")
    assert record.rights.access_info.is_public_domain is True
    assert record.rights.nb_api_terms == "(unknown)"


def test_the_committed_continuity_lists_every_1981_2000_amender_and_none_retitles() -> None:
    continuity = hi.load_record(COMMITTED).continuity
    assert (continuity.covers_from, continuity.through) == (date(1981, 5, 22), date(2000, 12, 31))
    assert len(continuity.amenders) == 60
    assert {a.law for a in continuity.amenders if a.source_kind == "besl-o"} == BESL_O
    assert {a.verdict for a in continuity.amenders} == {"no-retitle"}
    assert "LOV-1998-06-26-53" in {a.law for a in continuity.amenders}


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("source", "image", "sha256"), None),
        (("source", "image", "sha256"), "dbc8f58a"),
        (("source", "masthead", "sha256"), None),
        (("scope",), "identity-and-text"),
        (("via",), "cli"),
        (("title", "short_title"), "straffeloven"),
        (("title", "short_title_printed"), "Straffeloven"),
        (("rights", "access_info", "isPublicDomain"), False),
        (("continuity", "from"), "1981-06-15"),
        (("review", "reviewer"), "Someone"),
        (("review", "status"), "reviewed"),
        (("lov_id",), "LOV-1981-05-22-26"),
        (("not_authorised",), []),
    ],
)
def test_a_record_that_does_not_validate_is_refused(path: tuple[str, ...], value: Any) -> None:
    raw = _raw()
    target = raw
    for key in path[:-1]:
        target = target[key]
    if value is None:
        del target[path[-1]]
    else:
        target[path[-1]] = value
    with pytest.raises(hi.IdentityEvidenceError):
        _record(raw)


def test_an_amender_outside_the_continuity_span_is_refused() -> None:
    raw = _raw()
    raw["continuity"]["amenders"][0]["law"] = "LOV-2001-01-05-1"
    with pytest.raises(hi.IdentityEvidenceError, match="outside the continuity span"):
        _record(raw)


def test_an_unreadable_record_is_refused(tmp_path: Path) -> None:
    with pytest.raises(hi.IdentityEvidenceError, match="unreadable"):
        hi.load_record(tmp_path / "LOV-1981-05-22-25.json")


def test_a_reviewed_record_binds_at_the_decision_date() -> None:
    assert hi.refusal(_record(_reviewed_raw()), DECISION_DATE, SPAN) is None


@pytest.mark.parametrize(
    ("change", "decision", "span", "expected"),
    [
        ({}, DECISION_DATE, SPAN, hi.UNREVIEWED),
        ({"through": "1999-12-31"}, DECISION_DATE, SPAN, hi.GAP),
        ({}, DECISION_DATE, hi.PinnedSpan(first=date(2002, 1, 4), horizon=SPAN.horizon), hi.GAP),
        ({}, date(2026, 12, 1), SPAN, hi.OUTSIDE),
        ({}, date(1981, 5, 21), SPAN, hi.OUTSIDE),
        ({"retitles": True}, DECISION_DATE, SPAN, hi.RECORD_RETITLES),
    ],
)
def test_a_record_binds_nothing_unless_reviewed_and_covered(
    change: dict[str, Any], decision: date, span: hi.PinnedSpan, expected: str
) -> None:
    raw = _raw() if expected == hi.UNREVIEWED else _reviewed_raw()
    if "through" in change:  # a record that stops at 1999: a year the pins do not cover
        continuity = raw["continuity"]
        continuity["through"] = change["through"]
        continuity["amenders"] = [a for a in continuity["amenders"] if a["law"] < "LOV-2000"]
    if "retitles" in change:
        raw["continuity"]["amenders"][3]["verdict"] = "retitles"
    assert hi.refusal(_record(raw), decision, span) == expected


def test_the_pinned_retitle_check_and_the_member_refusal_still_govern() -> None:
    record = _record(_reviewed_raw())
    assert hi.bound_name(_untitled(), record, [], SPAN) == "straffeprosessloven"
    assert hi.bound_name(_untitled(), record, ["lti/2010/nl-20100611-001.xml"], SPAN) is None
    assert hi.bound_name(_untitled(), record, [], None) is None
    assert hi.bound_name(_untitled(STRL), record, [], SPAN) is None
    several = ShortTitle(act=STRPL, refusal="several pinned Lovtidend members claim the act")
    assert hi.bound_name(several, record, [], SPAN) is None


def test_the_committed_unreviewed_record_leaves_the_title_unchanged() -> None:
    title = _untitled()
    assert hi.with_identity(title, [], SPAN) is title


def test_a_reviewed_record_binds_with_its_own_provenance(tmp_path: Path) -> None:
    path = _write(tmp_path, _reviewed_raw())
    found = hi.with_identity(_untitled(), [], SPAN, tmp_path)
    assert (found.name, found.refusal, found.member, found.archive) == (
        "straffeprosessloven", None, None, None,
    )  # fmt: skip
    assert found.identity is not None
    assert found.identity.record == "LOV-1981-05-22-25.json"
    assert found.identity.record_sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert found.identity.reviewer == "A. Named Reviewer"


def _strpl_archive(tmp_path: Path) -> Path:
    members = _members(
        *THREE, law=_law(with_strpl=True), decision=_decision(f"{STRPL_LIST} {REST}")
    )
    return _archive(tmp_path / "lovtidend-avd1-2001-2025.tar.bz2", members)


def test_with_the_committed_record_the_list_stays_unread_and_the_report_unchanged(
    tmp_path: Path,
) -> None:
    evidence = collect(STRL, [_strpl_archive(tmp_path)])
    assert run.decisions_for(evidence).short_titles == THREE
    assert {t[2] for t in _timings(evidence).values()} == {ORPHAN}
    record = next(r for r in run._sources(evidence)["short_titles"] if r["act"] == STRPL)
    assert record == {
        "act": STRPL, "name": None, "member": None, "member_sha256": None, "archive": None,
        "archive_sha256": None, "refusal": NO_MEMBER,
    }  # fmt: skip


def test_the_owner_gate_a_reviewed_record_would_read_for_2020_12_04_2592(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FOR-2020-12-04-2592's shape with a reviewed copy of the record: straffeprosessloven is
    bound, so every act the law amends has a title and the list reads in the replay."""
    records = tmp_path / "records"
    records.mkdir()
    _write(records, _reviewed_raw())
    monkeypatch.setattr(hi, "RECORDS", records)
    evidence = collect(STRL, [_strpl_archive(tmp_path)])
    assert run.decisions_for(evidence).short_titles == {**THREE, STRPL: "straffeprosessloven"}
    assert ORPHAN not in {t[2] for t in _timings(evidence).values()}
    assert {t[0] for t in _timings(evidence).values()} == {"dated"}
    record = next(r for r in run._sources(evidence)["short_titles"] if r["act"] == STRPL)
    assert record["identity"]["reviewer"] == "A. Named Reviewer"


def _member(name: str, published: str | None, refid: str = "lov/2001-01-05-1") -> MemberRecord:
    return MemberRecord(
        name=name, sha256="0" * 64, refid=refid, title="Lov om noe (noeloven).",
        date_in_force=published[:10] if published else "", published_at=published,
        changes_to_documents=(), retitles=False,
    )  # fmt: skip


def _indexed(*members: MemberRecord) -> list[tuple[Path, ArchiveIndex]]:
    index = ArchiveIndex(
        archive="lovtidend-avd1-2001-2025.tar.bz2", sha256="1" * 64, index_version="test",
        members=members,
    )  # fmt: skip
    return [(Path(index.archive), index)]


def test_the_pinned_span_runs_from_the_first_lovtidend_law_to_the_newest_member() -> None:
    indexed = _indexed(
        _member("lti/2001/nl-20010105-001.xml", "2001-01-05T12:00:00"),
        _member("lti/2026/sf-20261130-2559.xml", "2026-11-30T15:30:00", "forskrift/2026-11-30-1"),
        _member("nl/nl-19810522-025.xml", "1981-05-22T00:00:00", STRPL),
        _member("lti/2003/nl-20030101-001.xml", None),
    )
    assert pinned_span(indexed) == hi.PinnedSpan(first=date(2001, 1, 5), horizon=date(2026, 11, 30))
    assert pinned_span(_indexed(_member("nl/nl-19810522-025.xml", "1981-05-22", STRPL))) is None


@pytest.mark.parametrize(
    "reviewer",
    [
        "", "   ", "\u00a0", "\u200b", "\u200b\u2060\ufeff", "(unknown)", "unknown", "null", "None",
        "n/a", "-", "???", "the AI agent session", "Claude", "an automated check", "model",
        "Agent Smith", "LLM review",
    ],
)  # fmt: skip
def test_a_review_by_a_placeholder_or_a_machine_is_refused(reviewer: str) -> None:
    raw = _reviewed_raw()
    raw["review"]["reviewer"] = reviewer
    with pytest.raises(hi.IdentityEvidenceError, match="reviewer"):
        _record(raw)


@pytest.mark.parametrize("reviewed_at", ["1900-01-01", "2026-12-03", "1981-05-22"])
def test_a_review_dated_before_the_latest_retrieval_is_refused(reviewed_at: str) -> None:
    raw = _reviewed_raw()
    raw["review"]["reviewed_at"] = reviewed_at
    with pytest.raises(hi.IdentityEvidenceError, match="retrieval"):
        _record(raw)


def test_a_review_on_the_day_of_the_latest_retrieval_is_accepted() -> None:
    raw = _reviewed_raw()
    raw["review"]["reviewed_at"] = "2026-12-04"
    assert _record(raw).review.reviewer == "A. Named Reviewer"


@pytest.mark.parametrize(
    ("field", "value"), [("year", 1999), ("year", 1980), ("issue_date", "1981-05-21")]
)
def test_a_source_that_cannot_be_the_promulgation_is_refused(field: str, value: Any) -> None:
    raw = _reviewed_raw()
    raw["source"][field] = value
    with pytest.raises(hi.IdentityEvidenceError, match="promulgat"):
        _record(raw)


@pytest.mark.parametrize("body", [b"{not json", b"{}", json.dumps({"schema": "x"}).encode()])
def test_a_malformed_record_file_leaves_the_title_unbound_with_the_reason(
    tmp_path: Path, body: bytes
) -> None:
    (tmp_path / COMMITTED.name).write_bytes(body)
    found = hi.with_identity(_untitled(), [], SPAN, tmp_path)
    assert (found.name, found.identity) == (None, None)
    assert found.refusal == f"{NO_MEMBER}; identity record {COMMITTED.name} refused"


def test_an_unreadable_record_file_leaves_the_title_unbound(tmp_path: Path) -> None:
    path = _write(tmp_path, _reviewed_raw())
    path.chmod(0)
    try:
        found = hi.with_identity(_untitled(), [], SPAN, tmp_path)
    finally:
        path.chmod(0o600)
    assert found.name is None
    assert found.refusal == f"{NO_MEMBER}; identity record {COMMITTED.name} refused"


def test_an_amender_urn_is_a_single_nb_urn_or_null() -> None:
    amenders = hi.load_record(COMMITTED).continuity.amenders
    without = {a.law for a in amenders if a.urn is None}
    assert without == {
        "LOV-1987-12-18-97", "LOV-1989-06-16-64", "LOV-1989-06-16-68", "LOV-1992-11-27-113",
        "LOV-1999-12-03-82",
    }  # fmt: skip
    raw = _raw()
    raw["continuity"]["amenders"][0]["urn"] = "item 4cac3139 p23-28"
    with pytest.raises(hi.IdentityEvidenceError):
        _record(raw)


def test_the_completeness_statement_names_the_holes_the_reviewer_attests() -> None:
    completeness = hi.load_record(COMMITTED).continuity.completeness
    for hole in ("1982", "1984", "1987", "1989", "1986/87", "1992/93", "1999/00", "change notes"):
        assert hole in completeness


def test_every_committed_record_is_unreviewed_at_this_replay_version() -> None:
    """Flipping a record to reviewed changes replay output, so it must bump REPLAY_VERSION."""
    assert run.REPLAY_VERSION == "legaltime-replay-14"
    records = sorted(hi.RECORDS.glob("*.json"))
    assert records
    assert {hi.load_record(path).review.status for path in records} == {"unreviewed"}
