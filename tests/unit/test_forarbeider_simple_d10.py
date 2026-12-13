"""#1311 on A3 (#1257): the simple path's D10 verifier and the publish command.

Throwaway SSH keys and a synthetic trust root only, as A3's own tests use
them: no production key, no change to the shipped root. A synthetic root is
"unpinned"; :func:`pinned` makes the engine pin it for one test, which is
the step an owner-merged change takes for the real root. The command writes
files and prints git commands; it never runs git.
"""

import hashlib
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from lovspor.cli import app
from lovspor.forarbeider import policy_trust
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.legal_assessment import assessment_digest
from lovspor.forarbeider.legal_assessment_models import LegalAssessment
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_trust import TrustRoot, load_trust_root
from lovspor.forarbeider.release_contract_models import LEGAL_QUESTIONS
from lovspor.forarbeider.simple_d10 import D10Offer, record_digest
from lovspor.forarbeider.simple_historical import marking_text
from lovspor.forarbeider.simple_publish import StagedDocument
from lovspor.forarbeider.simple_publish_commands import (
    SEALED_MAIN,
    document_path,
    publish_impl,
    read_staged,
)
from lovspor.forarbeider.span_assessment import assess_document_v2, assessment_text
from tests.unit.forarbeider_authorization_support import (
    CHECKED_AT,
    OWNER_NAMESPACES,
    SIGNED_AT,
    VALID_FROM,
    VALID_UNTIL,
    Key,
    new_key,
    revocation,
    signed,
    signer_line,
    trust_root,
)
from tests.unit.test_forarbeider_policy_v2 import policy_v2
from tests.unit.test_forarbeider_simple_historical import LABEL, SUPPORT, marking
from tests.unit.test_forarbeider_simple_publish import DOCUMENT, clean_evidence, staged

SOURCE = clean_evidence()


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Key]:
    directory = tmp_path_factory.mktemp("throwaway-keys")
    return {name: new_key(directory, name) for name in ("owner", "stranger")}


def root_of(directory: Path, owner: Key, revoked: tuple[Key, ...] = ()) -> TrustRoot:
    return trust_root(directory, [signer_line("test-owner", owner, OWNER_NAMESPACES)], revoked)


def pinned(monkeypatch: pytest.MonkeyPatch, root: TrustRoot) -> TrustRoot:
    """Make the engine pin ``root``, as an owner-merged change does for the shipped one."""
    monkeypatch.setattr(policy_trust, "ENGINE_TRUST_ROOT_SHA256", root.sha256)
    return root


def assessment(**scope_changes: Any) -> LegalAssessment:
    assessed = assess_document_v2(SOURCE)
    pairs = sorted({(e.rights.value, e.evidence.value) for e in assessed.entries})
    version = {
        "document_id": assessed.document_id,
        "version_id": assessed.version_id,
        "assessment_sha256": assessment_digest(assessment_text(assessed).encode()),
    }
    scope = {
        "kind": "documents",
        "document_types": ["prop-l"],
        "covers": [{"rights_class": r, "evidence": e} for r, e in pairs],
        "documents": [version],
    }
    return LegalAssessment.model_validate(
        {
            "assessment_id": "synthetic-assessment-1",
            "assessment_text_sha256": "e" * 64,
            "decided_on": date(2026, 11, 14),
            "scope": {**scope, **scope_changes},
            "answers": [{"question": q, "answer": "answered"} for q in LEGAL_QUESTIONS],
            "signed_at": SIGNED_AT,
            "valid_from": VALID_FROM,
            "valid_until": VALID_UNTIL,
        }
    )


def offer(record: SignedRecord, root: TrustRoot, *revocations: SignedRecord) -> D10Offer:
    return D10Offer(record, revocations, root, CHECKED_AT)


def bound(record: SignedRecord) -> StagedDocument:
    """The staged document whose policy names this exact signed record."""
    return staged(SOURCE, policy_v2(legal_assessment_sha256=assessment_digest(record.record)))


def write_staged(directory: Path, given: StagedDocument) -> Path:
    (directory / "pages").mkdir(parents=True)
    named = (("manifest.json", given.manifest), ("policy.json", given.policy))
    for name, raw in (*named, ("decision.json", given.decision)):
        _private(directory / name, raw)
    for digest, raw in given.sources.items():
        _private(directory / "pages" / f"{digest}.html", raw)
    return directory


def _private(path: Path, raw: bytes) -> None:
    path.write_bytes(raw)
    path.chmod(0o600)


def lovverk(directory: Path) -> Path:
    (directory / ".git").mkdir(parents=True)
    (directory / "lover").mkdir()
    return directory


def refused_with(reason: RefusalReason) -> Any:
    return pytest.raises(ForarbeiderRefusedError, match=reason.value)


@pytest.fixture
def owner_root(keys: dict[str, Key], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TrustRoot:
    return pinned(monkeypatch, root_of(tmp_path / "root", keys["owner"]))


def publish(tmp_path: Path, record: SignedRecord, chosen: D10Offer) -> tuple[str, Path]:
    corpus = tmp_path / "lovverk"
    if not corpus.exists():
        lovverk(corpus)
    given = tmp_path / "staged"
    if not given.exists():
        write_staged(given, bound(record))
    return publish_impl(given, corpus, chosen), corpus


# --- the verifier -----------------------------------------------------------------


def test_a_signed_covering_assessment_publishes_with_its_digest(
    keys: dict[str, Key], owner_root: TrustRoot, tmp_path: Path
) -> None:
    record = signed(assessment(), keys["owner"])
    report, corpus = publish(tmp_path, record, offer(record, owner_root))
    text = (corpus / document_path(DOCUMENT)).read_text(encoding="utf-8")
    digest = hashlib.sha256(record.record).hexdigest()
    assert record_digest(offer(record, owner_root)) == digest
    assert f'd10_record_sha256: "{digest}"' in text
    assert f'd10_assessment_text_sha256: "{"e" * 64}"' in text
    assert "d10_assessment_sha256" not in text
    assert report.splitlines()[0] == f"wrote forarbeider/documents/{DOCUMENT}.md"


def test_the_shipped_trust_root_refuses_a_key_it_does_not_hold(
    keys: dict[str, Key], tmp_path: Path
) -> None:
    record = signed(assessment(), keys["owner"])
    with refused_with(RefusalReason.D10_UNVERIFIED) as raised:
        publish(tmp_path, record, offer(record, load_trust_root()))
    assert raised.value.detail == "invalid: signer_not_in_trust_root"
    assert not (tmp_path / "lovverk" / "forarbeider").exists()


def test_an_unpinned_root_is_refused_even_with_a_good_signature(
    keys: dict[str, Key], tmp_path: Path
) -> None:
    record = signed(assessment(), keys["owner"])
    root = root_of(tmp_path / "root", keys["owner"])
    with refused_with(RefusalReason.D10_UNVERIFIED) as raised:
        publish(tmp_path, record, offer(record, root))
    assert "trust_root_not_engine_pinned" in raised.value.detail


def test_a_key_outside_the_root_is_refused(
    keys: dict[str, Key], owner_root: TrustRoot, tmp_path: Path
) -> None:
    record = signed(assessment(), keys["stranger"])
    with refused_with(RefusalReason.D10_UNVERIFIED) as raised:
        publish(tmp_path, record, offer(record, owner_root))
    assert raised.value.detail == "invalid: signer_not_in_trust_root"


def test_a_revoked_owner_key_is_refused(
    keys: dict[str, Key], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = pinned(monkeypatch, root_of(tmp_path / "root", keys["owner"], (keys["owner"],)))
    record = signed(assessment(), keys["owner"])
    with refused_with(RefusalReason.D10_UNVERIFIED) as raised:
        publish(tmp_path, record, offer(record, root))
    assert raised.value.detail == "invalid: signer_key_revoked"


def test_a_revoked_assessment_record_is_refused(
    keys: dict[str, Key], owner_root: TrustRoot, tmp_path: Path
) -> None:
    record = signed(assessment(), keys["owner"])
    withdrawn = signed(revocation("synthetic-assessment-1"), keys["owner"])
    with refused_with(RefusalReason.D10_UNVERIFIED) as raised:
        publish(tmp_path, record, offer(record, owner_root, withdrawn))
    assert "legal_assessment_invalid" in raised.value.detail


def test_a_version_the_assessment_does_not_name_is_out_of_scope(
    keys: dict[str, Key], owner_root: TrustRoot, tmp_path: Path
) -> None:
    other = {"document_id": DOCUMENT, "version_id": "d" * 64, "assessment_sha256": None}
    record = signed(assessment(documents=[other]), keys["owner"])
    with refused_with(RefusalReason.D10_OUT_OF_SCOPE) as raised:
        publish(tmp_path, record, offer(record, owner_root))
    assert raised.value.detail == "legal_assessment_out_of_scope"


def test_a_policy_bound_to_another_assessment_is_refused(
    keys: dict[str, Key], owner_root: TrustRoot, tmp_path: Path
) -> None:
    record = signed(assessment(), keys["owner"])
    write_staged(tmp_path / "staged", staged(SOURCE, policy_v2(legal_assessment_sha256="c" * 64)))
    with refused_with(RefusalReason.D10_UNVERIFIED) as raised:
        publish(tmp_path, record, offer(record, owner_root))
    assert "legal_assessment_policy_mismatch" in raised.value.detail


# --- the command ------------------------------------------------------------------


def test_the_command_writes_one_file_and_prints_the_operator_commands(
    keys: dict[str, Key], owner_root: TrustRoot, tmp_path: Path
) -> None:
    record = signed(assessment(), keys["owner"])
    report, corpus = publish(tmp_path, record, offer(record, owner_root))
    target = corpus / document_path(DOCUMENT)
    assert oct(target.stat().st_mode & 0o777) == "0o644"
    found = sorted(p.relative_to(corpus).as_posix() for p in corpus.rglob("*.md"))
    assert found == [f"forarbeider/documents/{DOCUMENT}.md"]
    lines = report.splitlines()
    assert lines[1] == "next, by the operator:"
    assert lines[2] == f"git -C {corpus} add -- forarbeider/documents/{DOCUMENT}.md"
    assert lines[3].startswith(f"git -C {corpus} commit -m 'forarbeider: publish {DOCUMENT} ")
    assert lines[-1] == SEALED_MAIN
    assert "forarbeider/" in SEALED_MAIN and "lokale-forskrifter/" not in SEALED_MAIN


def test_the_same_input_twice_writes_identical_bytes_once(
    keys: dict[str, Key], owner_root: TrustRoot, tmp_path: Path
) -> None:
    record = signed(assessment(), keys["owner"])
    chosen = offer(record, owner_root)
    _, corpus = publish(tmp_path, record, chosen)
    other = lovverk(tmp_path / "other")
    publish_impl(tmp_path / "staged", other, chosen)
    again, _ = publish(tmp_path, record, chosen)
    assert again.splitlines()[0].startswith("unchanged ")
    path = document_path(DOCUMENT)
    assert (corpus / path).read_bytes() == (other / path).read_bytes()


def test_unchanged_publication_does_not_replace_the_existing_file(
    keys: dict[str, Key], owner_root: TrustRoot, tmp_path: Path
) -> None:
    record = signed(assessment(), keys["owner"])
    chosen = offer(record, owner_root)
    _, corpus = publish(tmp_path, record, chosen)
    target = corpus / document_path(DOCUMENT)
    target.chmod(0o600)
    before = target.stat()

    report, _ = publish(tmp_path, record, chosen)

    after = target.stat()
    assert report.splitlines()[0].startswith("unchanged ")
    assert after.st_ino == before.st_ino
    assert after.st_mtime_ns == before.st_mtime_ns
    assert after.st_mode & 0o777 == 0o600


def test_modified_staged_source_is_refused_without_writing(
    keys: dict[str, Key], owner_root: TrustRoot, tmp_path: Path
) -> None:
    record = signed(assessment(), keys["owner"])
    given = write_staged(tmp_path / "staged", bound(record))
    source = next((given / "pages").iterdir())
    source.write_bytes(source.read_bytes() + b" tampered")
    corpus = lovverk(tmp_path / "lovverk")

    with refused_with(RefusalReason.INPUT_UNREADABLE):
        publish_impl(given, corpus, offer(record, owner_root))
    assert not (corpus / "forarbeider").exists()


def test_staging_rejects_more_than_512_source_files(tmp_path: Path) -> None:
    given = write_staged(tmp_path / "staged", staged(SOURCE))
    pages_dir = given / "pages"
    for index in range(513 - len(list(pages_dir.iterdir()))):
        _private(pages_dir / f"extra-{index}", b"extra")

    with refused_with(RefusalReason.INPUT_TOO_LARGE):
        read_staged(given)


def test_a_directory_that_is_not_a_lovverk_checkout_is_refused(
    keys: dict[str, Key], owner_root: TrustRoot, tmp_path: Path
) -> None:
    record = signed(assessment(), keys["owner"])
    given = write_staged(tmp_path / "staged", bound(record))
    plain = tmp_path / "plain"
    plain.mkdir()
    linked = lovverk(tmp_path / "linked")
    (tmp_path / "elsewhere").mkdir()
    (linked / "forarbeider").symlink_to(tmp_path / "elsewhere")
    for corpus in (plain, linked):
        with refused_with(RefusalReason.CHECKOUT_UNSAFE):
            publish_impl(given, corpus, offer(record, owner_root))
    assert list((tmp_path / "elsewhere").iterdir()) == []


def test_a_shared_staged_file_is_refused(tmp_path: Path) -> None:
    given = write_staged(tmp_path / "staged", staged(SOURCE))
    (given / "decision.json").chmod(0o644)
    with pytest.raises(ForarbeiderRefusedError):
        read_staged(given)


def test_the_cli_verifies_against_the_shipped_root_and_refuses(
    keys: dict[str, Key], tmp_path: Path
) -> None:
    record = signed(assessment(), keys["owner"])
    given = write_staged(tmp_path / "staged", bound(record))
    corpus = lovverk(tmp_path / "lovverk")
    _private(tmp_path / "d10.json", record.record)
    _private(tmp_path / "d10.json.sig", record.signature or b"")
    arguments = ["ops", "forarbeider-publish", "--staged", str(given), "--lovverk", str(corpus)]
    result = CliRunner().invoke(app, [*arguments, "--d10-record", str(tmp_path / "d10.json")])
    assert result.exit_code == 1
    assert "refused: d10_unverified" in result.output
    assert not (corpus / "forarbeider").exists()


def test_the_cli_refuses_a_record_without_its_signature(tmp_path: Path) -> None:
    given = write_staged(tmp_path / "staged", staged(SOURCE))
    corpus = lovverk(tmp_path / "lovverk")
    _private(tmp_path / "d10.json", b"{}\n")
    arguments = ["ops", "forarbeider-publish", "--staged", str(given), "--lovverk", str(corpus)]
    result = CliRunner().invoke(app, [*arguments, "--d10-record", str(tmp_path / "d10.json")])
    assert result.exit_code == 1
    assert "refused: input_unreadable" in result.output


# --- the historical marking -------------------------------------------------------


def test_staging_reads_the_historical_marking_and_its_source_together(tmp_path: Path) -> None:
    given = write_staged(tmp_path / "staged", staged(SOURCE))
    assert read_staged(given).historical is None
    _private(given / "historical.json", b"marking")
    with refused_with(RefusalReason.INPUT_UNREADABLE):
        read_staged(given)
    _private(given / "historical-source", b"source")
    assert read_staged(given).historical == (b"marking", b"source")


def test_staging_refuses_a_historical_source_without_a_marking(tmp_path: Path) -> None:
    given = write_staged(tmp_path / "staged", staged(SOURCE))
    _private(given / "historical-source", SUPPORT)
    with refused_with(RefusalReason.INPUT_UNREADABLE):
        read_staged(given)


def test_a_marking_citing_the_signed_d10_text_is_labelled(
    keys: dict[str, Key], owner_root: TrustRoot, tmp_path: Path
) -> None:
    record = signed(assessment(), keys["owner"])
    given = write_staged(tmp_path / "staged", bound(record))
    _private(given / "historical.json", marking_text(marking()).encode())
    _private(given / "historical-source", SUPPORT)
    _, corpus = publish(tmp_path, record, offer(record, owner_root))
    assert f"\n{LABEL}\n" in (corpus / document_path(DOCUMENT)).read_text(encoding="utf-8")


def test_a_marking_citing_another_d10_text_is_refused_by_the_signed_record(
    keys: dict[str, Key], owner_root: TrustRoot, tmp_path: Path
) -> None:
    other = assessment().model_copy(update={"assessment_text_sha256": "d" * 64})
    record = signed(other, keys["owner"])
    given = write_staged(tmp_path / "staged", bound(record))
    _private(given / "historical.json", marking_text(marking()).encode())
    _private(given / "historical-source", SUPPORT)
    with refused_with(RefusalReason.D10_MISMATCH):
        publish(tmp_path, record, offer(record, owner_root))
