"""#1373, owner decision 2026-12-19: a signed privacy clearance of specific hits of one version.

Innst. 4 L (2016-2017) is real Storting XML whose committee remarks hit the
``special_category_term`` detector on union dues in tax law: a false alarm.
The D10 record, the clearance, the keys and the trust root are made up
(throwaway keys, a synthetic root pinned for one test, as
``test_forarbeider_simple_d10`` does); nothing here is signed by a real key.
The detector itself is unchanged: every hit still refuses without a clearance
that lists it exactly.
"""

import hashlib
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import privacy_clearance_commands
from lovspor.forarbeider.document_extract import extract_document
from lovspor.forarbeider.document_models import Span
from lovspor.forarbeider.errors import RefusalReason
from lovspor.forarbeider.legal_assessment import assessment_digest
from lovspor.forarbeider.legal_assessment_models import LegalAssessment
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_trust import TrustRoot
from lovspor.forarbeider.privacy_clearance import (
    ClearanceOffer,
    ClearedHit,
    PrivacyClearance,
    VerifiedClearance,
    clearance_text,
    verify_clearance,
)
from lovspor.forarbeider.release_contract_models import LEGAL_QUESTIONS
from lovspor.forarbeider.simple_publish import check_publishable, privacy_subject, render
from lovspor.forarbeider.simple_publish_commands import (
    PRIVACY_CLEARANCE,
    document_path,
    publish_impl,
)
from lovspor.forarbeider.span_assessment import assess_document_v2
from lovspor.forarbeider.span_assessment_innst import assess_innstilling_v2
from lovspor.forarbeider.span_privacy import matched_terms
from lovspor.forarbeider.version_manifest import innstilling_extraction
from tests.unit.forarbeider_authorization_support import (
    CHECKED_AT,
    OWNER_NAMESPACES,
    SIGNED_AT,
    VALID_FROM,
    VALID_UNTIL,
    Key,
    new_key,
    sign,
    signed,
    signer_line,
    trust_root,
)
from tests.unit.forarbeider_policy_support import PolicyDesk
from tests.unit.forarbeider_release_support import private, said_digest
from tests.unit.test_forarbeider_innst_l_fc6 import given
from tests.unit.test_forarbeider_innst_l_publish import front, innst_policy, innst_staged
from tests.unit.test_forarbeider_simple_d10 import lovverk, offer, pinned, root_of, write_staged
from tests.unit.test_forarbeider_simple_publish import (
    RECORD,
    binding,
    clean_evidence,
    fake,
    refused_with,
    staged,
)

ID = "inns-201617-004l"
DOCUMENT = f"stortinget-{ID}"
SOURCE = given(ID)
FIXTURES = (
    "inns-201617-004l",
    "inns-201617-257l",
    "inns-201920-296l",
    "inns-202425-106l",
    "inns-202425-142l",
    "inns-202526-037l",
)
REASON = "Union dues in tax law: no person's membership is stated."


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Key]:
    directory = tmp_path_factory.mktemp("throwaway-keys")
    return {name: new_key(directory, name) for name in ("owner", "stranger")}


@pytest.fixture
def root(keys: dict[str, Key], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TrustRoot:
    return pinned(monkeypatch, root_of(tmp_path / "root", keys["owner"]))


def family_d10() -> LegalAssessment:
    pairs = sorted(
        {(e.rights.value, e.evidence.value) for e in assess_innstilling_v2(SOURCE).entries}
    )
    scope = {
        "kind": "family",
        "source_provider": "data.stortinget.no",
        "document_types": ["innst-l"],
        "covers": [{"rights_class": r, "evidence": e} for r, e in pairs],
    }
    return LegalAssessment.model_validate(
        {
            "assessment_id": "synthetic-innst-family",
            "assessment_text_sha256": "e" * 64,
            "decided_on": date(2026, 11, 14),
            "scope": scope,
            "answers": [{"question": q, "answer": "answered"} for q in LEGAL_QUESTIONS],
            "signed_at": SIGNED_AT,
            "valid_from": VALID_FROM,
            "valid_until": VALID_UNTIL,
        }
    )


def subject_hits() -> tuple[ClearedHit, ...]:
    return privacy_subject(innst_staged(SOURCE, None)).hits


def clearance(**changes: Any) -> PrivacyClearance:
    subject = privacy_subject(innst_staged(SOURCE, None))
    fields = {
        **subject._asdict(),
        "reason": REASON,
        "decided_on": date(2026, 11, 14),
        "signed_at": SIGNED_AT,
    }
    return PrivacyClearance.model_validate({**fields, **changes})


def stage(directory: Path, d10: SignedRecord, cleared: SignedRecord | None) -> Path:
    policy = innst_policy(legal_assessment_sha256=assessment_digest(d10.record))
    write_staged(directory, innst_staged(SOURCE, None, policy))
    if cleared is not None:
        private(directory / PRIVACY_CLEARANCE, cleared.record)
        if cleared.signature is not None:
            private(directory / f"{PRIVACY_CLEARANCE}.sig", cleared.signature)
    return directory


def publish(tmp_path: Path, owner: Key, root: TrustRoot, cleared: SignedRecord | None) -> str:
    d10 = signed(family_d10(), owner)
    corpus = lovverk(tmp_path / "lovverk")
    publish_impl(stage(tmp_path / "staged", d10, cleared), corpus, offer(d10, root))
    return (corpus / document_path(DOCUMENT)).read_text(encoding="utf-8")


def refused_detail(tmp_path: Path, owner: Key, root: TrustRoot, cleared: SignedRecord) -> str:
    with refused_with(RefusalReason.NOT_PUBLISHABLE) as raised:
        publish(tmp_path, owner, root, cleared)
    assert not (tmp_path / "lovverk" / "forarbeider").exists()
    return str(raised.value.detail)


# --- the detector, unchanged ------------------------------------------------------------


@pytest.mark.parametrize("publication_id", FIXTURES)
def test_matched_terms_name_exactly_the_detectors_fc5_reports(publication_id: str) -> None:
    source = given(publication_id)
    texts = {
        entry.id: entry.text
        for part in innstilling_extraction(source).parts
        for entry in part.entries
    }
    for item in assess_innstilling_v2(source).entries:
        named = tuple(name for name, _ in matched_terms(texts.get(item.entry_id) or ""))
        expected = tuple(r for r in item.privacy_reasons if r not in ("in_quotation",))
        hit = item.privacy.value == "review_required"
        assert named == (expected if hit else ()), item.entry_id


def test_matched_terms_on_a_proposition_name_its_detectors() -> None:
    source = clean_evidence()
    spans = {
        e.id: e.text
        for part in extract_document(source.pages).parts
        for e in part.entries
        if isinstance(e, Span)
    }
    for item in assess_document_v2(source).entries:
        if item.entry_id in spans:
            expected = item.privacy_reasons if item.privacy.value == "review_required" else ()
            assert tuple(n for n, _ in matched_terms(spans[item.entry_id])) == expected


def test_matched_terms_report_the_exact_substrings() -> None:
    text = "Fagforeningskontingent og genetiske data; skriv til a@b.no eller tlf. 22 33 44 55."
    assert matched_terms(text) == (
        ("email_address", ("a@b.no",)),
        ("phone_number", ("tlf. 22 33 44 55",)),
        ("special_category_term", ("Fagforening", "genetisk")),
    )
    assert matched_terms("biometrisk risiko") == ()


def test_innst_4_l_hits_are_union_dues_in_its_committee_remarks() -> None:
    hits = subject_hits()
    assert hits and {hit.detector for hit in hits} == {"special_category_term"}
    assert {term for hit in hits for term in hit.terms} == {"fagforening", "sykdom"}
    assert all(hit.entry_id.startswith(DOCUMENT) for hit in hits)


# --- the publish command ------------------------------------------------------------------


def test_without_a_clearance_innst_4_l_is_refused(
    keys: dict[str, Key], root: TrustRoot, tmp_path: Path
) -> None:
    d10 = signed(family_d10(), keys["owner"])
    corpus = lovverk(tmp_path / "lovverk")
    with refused_with(RefusalReason.NOT_PUBLISHABLE) as raised:
        publish_impl(stage(tmp_path / "staged", d10, None), corpus, offer(d10, root))
    assert raised.value.detail == "privacy"


def test_a_signed_exact_clearance_publishes_innst_4_l_with_its_digest(
    keys: dict[str, Key], root: TrustRoot, tmp_path: Path
) -> None:
    cleared = signed(clearance(), keys["owner"])
    text = publish(tmp_path, keys["owner"], root, cleared)
    digest = hashlib.sha256(cleared.record).hexdigest()
    assert f'privacy_clearance_sha256: "{digest}"' in text
    body = text.split("\n---\n", 1)[1]
    assert "fagforening" in body.lower() and "sykdom" in body.lower()
    omitted = {o["location"] for o in front(text)["completeness"]["omissions"]}
    assert not omitted & {hit.entry_id for hit in subject_hits()}


@pytest.mark.parametrize(
    ("changes", "check"),
    [
        ({"hits": "some"}, "hits"),
        ({"version_id": "d" * 64}, "version"),
        ({"document_id": "stortinget-inns-201617-005l"}, "document"),
        ({"hits": "term"}, "hits"),
        ({"hits": "digest"}, "hits"),
        ({"hits": "extra"}, "hits"),
    ],
    ids=["partial", "other-version", "other-document", "term", "text-digest", "extra-hit"],
)
def test_a_clearance_that_is_not_exact_is_refused(
    changes: dict[str, str], check: str, keys: dict[str, Key], root: TrustRoot, tmp_path: Path
) -> None:
    record = clearance(**_changed(changes))
    detail = refused_detail(tmp_path, keys["owner"], root, signed(record, keys["owner"]))
    assert detail == f"privacy_clearance:{check}"


def _changed(changes: dict[str, str]) -> dict[str, Any]:
    hits = subject_hits()
    first = hits[0].model_dump()
    edited = {
        "some": hits[1:],
        "term": ({**first, "terms": ["fagforeningx"]}, *hits[1:]),
        "digest": ({**first, "text_sha256": "0" * 64}, *hits[1:]),
        "extra": (*hits, {**hits[-1].model_dump(), "entry_id": f"{DOCUMENT}-zz"}),
    }
    return {key: edited.get(value, value) for key, value in changes.items()}


def test_a_stranger_signature_is_refused(
    keys: dict[str, Key], root: TrustRoot, tmp_path: Path
) -> None:
    cleared = signed(clearance(), keys["stranger"])
    detail = refused_detail(tmp_path, keys["owner"], root, cleared)
    assert detail == "privacy_clearance:signer_not_in_trust_root"


def test_a_signature_over_other_bytes_is_refused(
    keys: dict[str, Key], root: TrustRoot, tmp_path: Path
) -> None:
    other = signed(clearance(reason="another reason"), keys["owner"])
    cleared = SignedRecord(signed(clearance(), keys["owner"]).record, other.signature)
    detail = refused_detail(tmp_path, keys["owner"], root, cleared)
    assert detail == "privacy_clearance:signature_invalid"


def test_an_unsigned_clearance_is_refused(
    keys: dict[str, Key], root: TrustRoot, tmp_path: Path
) -> None:
    unsigned = SignedRecord(clearance_text(clearance()).encode(), None)
    with refused_with(RefusalReason.INPUT_UNREADABLE):
        publish(tmp_path, keys["owner"], root, unsigned)


@pytest.mark.parametrize(
    ("window", "revoked", "check"),
    [
        (("20260101000000Z", "20261114110000Z"), False, "signer_key_outside_validity"),
        (("20261114110000Z", "20300101000000Z"), False, "signer_key_outside_validity"),
        (None, True, "signer_key_revoked"),
    ],
    ids=["expired-at-check", "not-yet-valid-at-signing", "revoked"],
)
def test_an_expired_or_revoked_owner_key_is_refused(
    window: tuple[str, str] | None,
    revoked: bool,
    check: str,
    keys: dict[str, Key],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = keys["owner"]
    line = signer_line("test-owner", owner, OWNER_NAMESPACES, window)
    chosen = pinned(monkeypatch, trust_root(tmp_path / "r", [line], (owner,) if revoked else ()))
    record = signed(clearance(), owner)
    with refused_with(RefusalReason.NOT_PUBLISHABLE) as raised:
        verify_clearance(ClearanceOffer(record, chosen, CHECKED_AT))
    assert raised.value.detail == f"privacy_clearance:{check}"


@pytest.mark.parametrize(
    ("at", "check"),
    [
        (datetime(2026, 11, 14, 9, tzinfo=UTC), "signed_after_check_time"),
        (CHECKED_AT, "trust_root_not_engine_pinned"),
    ],
)
def test_an_early_check_or_an_unpinned_root_is_refused(
    at: datetime, check: str, keys: dict[str, Key], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = root_of(tmp_path / "root", keys["owner"])
    if check == "signed_after_check_time":
        root = pinned(monkeypatch, root)
    record = signed(clearance(), keys["owner"])
    with refused_with(RefusalReason.NOT_PUBLISHABLE) as raised:
        verify_clearance(ClearanceOffer(record, root, at))
    assert raised.value.detail == f"privacy_clearance:{check}"


@pytest.mark.parametrize("raw", [b"{}", clearance_text(clearance()).encode().replace(b"  ", b" ")])
def test_a_malformed_or_noncanonical_record_is_refused(
    raw: bytes, keys: dict[str, Key], root: TrustRoot
) -> None:
    record = SignedRecord(raw, sign(keys["owner"], raw))
    with refused_with(RefusalReason.NOT_PUBLISHABLE) as raised:
        verify_clearance(ClearanceOffer(record, root, CHECKED_AT))
    assert raised.value.detail.startswith("privacy_clearance:record_")


def test_a_clearance_must_list_hits_once_and_sorted() -> None:
    hits = subject_hits()
    for wrong in ((*hits, hits[0]), tuple(reversed(hits)), ()):
        with pytest.raises(ValueError, match="hits"):
            clearance(hits=wrong)
    with pytest.raises(ValueError, match="terms"):
        ClearedHit.model_validate({**hits[0].model_dump(), "terms": ["b", "a"]})


# --- a proposition is unchanged -------------------------------------------------------------


def test_a_proposition_without_hits_renders_no_clearance_and_refuses_one() -> None:
    source = clean_evidence()
    given_staged = staged(source)
    text = render(check_publishable(given_staged, RECORD, fake(binding(source)))).decode()
    assert "privacy_clearance" not in text
    subject = privacy_subject(given_staged)
    assert subject.hits == ()
    record = clearance(document_id=subject.document_id, version_id=subject.version_id)
    offered = VerifiedClearance("a" * 64, record, None)  # type: ignore[arg-type]
    with refused_with(RefusalReason.NOT_PUBLISHABLE) as raised:
        check_publishable(given_staged, RECORD, fake(binding(source)), offered)
    assert raised.value.detail == "privacy_clearance:hits"


# --- the owner's commands -----------------------------------------------------------------


def _prepare(desk: PolicyDesk, document: Path) -> Any:
    args = ["privacy-clearance-prepare", "--document", str(document), "--reason", REASON]
    return desk.invoke([*args, "--signed-at", "2026-11-14T10:00:00+00:00"])


def test_prepare_stores_the_unsigned_record_of_the_current_hits(
    keys: dict[str, Key], tmp_path: Path
) -> None:
    desk = PolicyDesk(tmp_path / "desk")
    staged_dir = stage(tmp_path / "staged", signed(family_d10(), keys["owner"]), None)
    result = _prepare(desk, staged_dir)
    assert result.exit_code == 0, result.output
    digest = said_digest(result.output, "privacy_clearance")
    stored = desk.workspace / "privacy_clearances" / f"{digest}.json"
    record = PrivacyClearance.model_validate_json(stored.read_bytes())
    assert record.hits == subject_hits() and record.document_id == DOCUMENT
    assert record.reason == REASON and record.signed_at == SIGNED_AT
    assert clearance_text(record).encode() == stored.read_bytes()
    assert "ssh-keygen -Y sign" in result.output and "lovspor-forarbeider-policy" in result.output
    assert "agforening" not in result.output
    assert not stored.with_name(f"{digest}.json.sig").exists()


def test_prepare_refuses_a_version_without_hits(keys: dict[str, Key], tmp_path: Path) -> None:
    desk = PolicyDesk(tmp_path / "desk")
    clean = tmp_path / "clean"
    write_staged(clean, innst_staged(given("inns-202425-142l"), None))
    result = _prepare(desk, clean)
    assert result.exit_code == 1 and "no_privacy_hit" in result.output
    assert not (desk.workspace / "privacy_clearances").exists()


def test_verify_reads_the_signed_record_against_the_engine_root(
    keys: dict[str, Key], root: TrustRoot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(privacy_clearance_commands, "load_trust_root", lambda: root)
    desk = PolicyDesk(tmp_path / "desk")
    staged_dir = stage(tmp_path / "staged", signed(family_d10(), keys["owner"]), None)
    digest = said_digest(_prepare(desk, staged_dir).output, "privacy_clearance")
    stored = desk.workspace / "privacy_clearances" / f"{digest}.json"
    args = ["privacy-clearance-verify", "--record", digest, "--at", "2026-11-14T12:00:00+00:00"]
    assert "invalid (privacy_clearance:signature_missing)" in desk.invoke(args).output
    private(stored.with_name(f"{digest}.json.sig"), sign(keys["owner"], stored.read_bytes()))
    result = desk.invoke(args)
    assert f"privacy_clearance {digest}: verified; signer test-owner" in result.output
    assert "not a publication" in result.output


def test_verify_takes_only_a_digest(tmp_path: Path) -> None:
    desk = PolicyDesk(tmp_path / "desk")
    args = ["privacy-clearance-verify", "--record", str(tmp_path / "x"), "--at", "2026-11-14"]
    result = desk.invoke(args)
    assert result.exit_code != 0 and "release_invalid" in result.output
