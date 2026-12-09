"""FC9 withdrawal v2: a forward-only withdrawal from an owner-signed instruction (#738; §3.6, §9.7).

Synthetic only: the invented FC6 fixture proposition, published by the AR4a
preparation into a temporary Git repository (the test's own stand-in for a
publication), a synthetic owner key made here, and no network. Nothing here
publishes; the withdrawal is prepared as exact bytes and, to test what follows
it, committed by the test the same way.
"""

import os
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider.batch_records import WithdrawalReason
from lovspor.forarbeider.document_extract import extract_document
from lovspor.forarbeider.document_models import Span, text_digest
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_trust import CONTROL_NAMESPACE, POLICY_NAMESPACE
from lovspor.forarbeider.publication_models import (
    CATALOGUE_FILE,
    INDEX_FILE,
    REGISTER_FILE,
    Catalogue,
    ReleaseManifestFile,
    document_file,
    publication_for,
    role_of,
)
from lovspor.forarbeider.publication_stage import base_files
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.withdrawal_models import (
    AttachmentScope,
    PartScope,
    SpanScope,
    TombstoneRegister,
    VersionScope,
    WithdrawalInstruction,
    WithdrawalManifestFile,
    WithdrawalRevocation,
    WithdrawalScope,
    scope_key,
)
from lovspor.forarbeider.withdrawal_proposal import (
    WithdrawalProposal,
    WithdrawalRequest,
    prepare_withdrawal,
)
from lovspor.forarbeider.withdrawal_register import read_register
from tests.unit.forarbeider_authorization_support import (
    BOT_NAMESPACES,
    Key,
    new_key,
    signer_line,
    trust_root,
)
from tests.unit.forarbeider_authorization_support import sign as ssh_sign
from tests.unit.forarbeider_publication_support import commit_files, git, source_pages
from tests.unit.forarbeider_release_control_support import CHECKED_AT
from tests.unit.forarbeider_release_plan_support import document, policy_reference
from tests.unit.forarbeider_version_support import PDF, PDF_URL, capture
from tests.unit.test_forarbeider_publication_prepare import Bench, files_of, halt_codes

SIGNED = CHECKED_AT - timedelta(hours=1)
LINKED = f'<p>Se <a href="{PDF_URL.removeprefix("https://www.regjeringen.no")}">vedlegg</a> .</p>'


def _tree(repository: Path) -> dict[str, bytes]:
    """Every publication file at the repository's ``HEAD`` (its working tree is clean)."""
    found = {}
    for root, _, files in os.walk(repository):
        if ".git" in Path(root).parts:
            continue
        for name in files:
            path = (Path(root) / name).relative_to(repository).as_posix()
            if role_of(path) is not None:
                found[path] = (repository / path).read_bytes()
    return found


class Desk:
    """One published batch, a synthetic owner key and the instructions it signs."""

    def __init__(self, tmp_path: Path, bench: Bench) -> None:
        self.tmp = tmp_path
        self.bench = bench
        self.owner = new_key(tmp_path / "keys", "owner")
        self.bot = new_key(tmp_path / "keys", "bot")
        self.root = trust_root(
            tmp_path / "trust",
            [
                signer_line("owner", self.owner, POLICY_NAMESPACE),
                signer_line("runner-bot", self.bot, BOT_NAMESPACES),
            ],
        )
        outcome = bench.prepare()
        assert outcome.transaction is not None, outcome
        self.release = outcome.transaction.content.release_manifest_sha256
        self.commit(files_of(outcome), (), "release")

    def commit(self, files: dict[str, bytes], removed: tuple[str, ...], message: str) -> None:
        for path in removed:
            (self.bench.source / path).unlink()
        self.bench.base = commit_files(self.bench.source, files, message)

    @property
    def base(self) -> dict[str, bytes]:
        return _tree(self.bench.source)

    def published(self, number: int) -> bytes:
        return self.base[document_file(document(number))]

    def manifest_sha(self, number: int) -> str:
        release = ReleaseManifestFile.model_validate_json(
            self.base[f"releases/{self.release}.json"]
        )
        found = next(i for i in release.documents if i.document_id == document(number))
        return found.manifest_sha256

    def instruction(self, number: int, *scopes: WithdrawalScope, **changes: Any) -> bytes:
        published = sha256(self.published(number)).hexdigest() if self._has(number) else "0" * 64
        fields: dict[str, Any] = {
            "instruction_id": "synthetic-withdrawal-1",
            "repository": "bartoszkobylinski/lovverk-forarbeider",
            "document_id": document(number),
            "version_id": self.bench.rows[number].selection.version_id,
            "published_sha256": published,
            "release_manifest_sha256": self.release,
            "manifest_sha256": self.manifest_sha(number),
            "policy": policy_reference(),
            "scopes": sorted(scopes or (VersionScope(),), key=_key),
            "reason": WithdrawalReason.PRIVACY,
            "signer_principal": "owner",
            "signed_at": SIGNED,
            "valid_until": SIGNED + timedelta(days=1),
        }
        record = WithdrawalInstruction.model_validate(fields | changes)
        return canonical_text(record).encode()

    def _has(self, number: int) -> bool:
        return document_file(document(number)) in self.base

    def request(
        self,
        record: bytes,
        key: Key | None = None,
        namespace: str = POLICY_NAMESPACE,
        **changes: Any,
    ) -> WithdrawalRequest:
        signed = SignedRecord(record, ssh_sign(key or self.owner, record, namespace))
        fields: dict[str, Any] = {
            "root": self.root,
            "instruction": signed,
            "revocations": (),
            "checked_at": CHECKED_AT,
            "base": self.base,
            "artifacts": dict(self.bench.store.artifacts),
            "path": "A",
            "base_commit": self.bench.base,
        }
        return WithdrawalRequest(**(fields | changes))

    def withdraw(self, record: bytes, **changes: Any) -> WithdrawalProposal:
        return prepare_withdrawal(self.request(record, **changes))

    def apply(self, proposal: WithdrawalProposal) -> None:
        """The test's stand-in for publishing the withdrawal: one more commit."""
        assert proposal.status == "prepared"
        self.commit(proposal.payloads, proposal.removed, "withdrawal")


def _key(scope: WithdrawalScope) -> str:
    return scope_key(scope)


def _parts(number: int) -> dict[str, Any]:
    return {part.id: part for part in extract_document(source_pages(number)).parts}


def _span(number: int, part_id: str, index: int = 1) -> SpanScope:
    part = _parts(number)[part_id]
    span = [entry for entry in part.entries if isinstance(entry, Span)][index]
    return SpanScope(part_id=part_id, span_id=span.id, text_sha256=text_digest(span.text))


def _part(number: int, chapter: int) -> PartScope:
    part = _parts(number)[f"{document(number)}-ch{chapter}"]
    return PartScope(part_id=part.id, source_sha256=part.source_sha256)


def _refusal(detail: str) -> Any:
    return pytest.raises(ForarbeiderRefusedError, match=f"withdrawal_refused: {detail}")


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    bench = Bench(tmp_path)
    bench.add(1)
    bench.add(2)
    return Desk(tmp_path, bench)


# --- the four scopes ----------------------------------------------------------------------------


def test_a_version_withdrawal_removes_the_file_and_leaves_a_tombstone(desk: Desk) -> None:
    before = desk.base
    proposal = desk.withdraw(desk.instruction(1))

    assert proposal.status == "prepared"
    assert proposal.removed == (document_file(document(1)),)
    catalogue = Catalogue.model_validate_json(proposal.payloads[CATALOGUE_FILE])
    assert [item.document_id for item in catalogue.documents] == [document(2)]
    register = TombstoneRegister.model_validate_json(proposal.payloads[REGISTER_FILE])
    (tombstone,) = register.tombstones
    content = tombstone.content
    assert content.scope == VersionScope()
    assert content.previous_sha256 == sha256(before[document_file(document(1))]).hexdigest()
    assert content.release_manifest_sha256 == desk.release
    assert (content.history_erased, content.prior_copies) == (False, "retained_outside_control")
    assert content.text_sha256s and content.source_sha256s
    index = proposal.payloads[INDEX_FILE].decode()
    assert "## Withdrawn versions" in index and document(1) in index
    assert f"documents/{document(1)}.md" not in index


def test_a_span_withdrawal_rerenders_the_document_with_a_marker(desk: Desk) -> None:
    scope = _span(1, f"{document(1)}-ch2")
    proposal = desk.withdraw(desk.instruction(1, scope))

    assert proposal.removed == ()
    rendered = proposal.payloads[document_file(document(1))].decode()
    assert "Tekst i kapittel 2." not in rendered
    assert "Tekst i kapittel 1." in rendered and "Tekst i kapittel 3." in rendered
    (tombstone,) = proposal.tombstones
    assert f"Withdrawn span, reason privacy, tombstone {tombstone.tombstone_id}." in rendered
    assert "withdrawals: 1" in rendered
    assert tombstone.content.text_sha256s == (scope.text_sha256,)
    catalogue = Catalogue.model_validate_json(proposal.payloads[CATALOGUE_FILE])
    entry = next(i for i in catalogue.documents if i.document_id == document(1))
    assert entry.sha256 == sha256(rendered.encode()).hexdigest()
    assert entry.version_id == desk.bench.rows[1].selection.version_id


def test_a_part_withdrawal_replaces_the_whole_part(desk: Desk) -> None:
    proposal = desk.withdraw(desk.instruction(1, _part(1, 3)))

    rendered = proposal.payloads[document_file(document(1))].decode()
    assert "Tilråding" not in rendered and "Tekst i kapittel 3." not in rendered
    assert "Withdrawn part, reason privacy" in rendered
    (tombstone,) = proposal.tombstones
    assert len(tombstone.content.text_sha256s) == 2


def test_an_attachment_withdrawal_records_a_tombstone(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    bench.add(1, LINKED, captures=(capture(PDF_URL, PDF),))
    desk = Desk(tmp_path, bench)
    digest = sha256(PDF).hexdigest()

    proposal = desk.withdraw(desk.instruction(1, AttachmentScope(attachment_sha256=digest)))

    (tombstone,) = proposal.tombstones
    assert tombstone.content.attachment_sha256s == (digest,)
    assert "withdrawals: 1" in proposal.payloads[document_file(document(1))].decode()


def test_unrelated_documents_are_untouched(desk: Desk) -> None:
    other = desk.published(2)
    proposal = desk.withdraw(desk.instruction(1))

    assert document_file(document(2)) not in proposal.payloads
    assert document_file(document(2)) not in proposal.removed
    desk.apply(proposal)
    assert desk.published(2) == other


def test_the_proposal_is_deterministic_and_carries_the_instruction(desk: Desk) -> None:
    record = desk.instruction(1, _span(1, f"{document(1)}-ch2"))
    first, second = desk.withdraw(record), desk.withdraw(record)

    assert first.payloads == second.payloads
    assert first.manifest is not None
    assert canonical_text(first.manifest.instruction).encode() == record
    assert first.instruction_sha256 == sha256(record).hexdigest()
    names = [path for path in first.payloads if path.startswith("withdrawals/")]
    (name,) = names
    assert name == f"withdrawals/{sha256(first.payloads[name]).hexdigest()}.json"
    assert all(role_of(path) for path in first.payloads)
    assert first.manifest.history_erased is False


def test_a_second_withdrawal_of_the_same_version_builds_on_the_first(desk: Desk) -> None:
    desk.apply(desk.withdraw(desk.instruction(1, _span(1, f"{document(1)}-ch2"))))
    record = desk.instruction(1, _part(1, 3), instruction_id="synthetic-withdrawal-2")

    proposal = desk.withdraw(record)

    rendered = proposal.payloads[document_file(document(1))].decode()
    assert "withdrawals: 2" in rendered
    assert rendered.count("Withdrawn ") == 2
    register = TombstoneRegister.model_validate_json(proposal.payloads[REGISTER_FILE])
    assert len(register.tombstones) == 2


# --- idempotency ------------------------------------------------------------------------------


def test_a_withdrawal_already_published_is_reported_and_proposes_nothing(desk: Desk) -> None:
    record = desk.instruction(1, _span(1, f"{document(1)}-ch2"))
    first = desk.withdraw(record)
    desk.apply(first)

    again = desk.withdraw(record)

    assert again.status == "already_withdrawn"
    assert (again.payloads, again.removed, again.manifest) == ({}, (), None)
    assert again.tombstones == first.tombstones


def test_a_version_withdrawal_already_published_is_reported(desk: Desk) -> None:
    record = desk.instruction(1)
    desk.apply(desk.withdraw(record))

    assert desk.withdraw(record).status == "already_withdrawn"


def test_a_scope_another_instruction_withdrew_is_refused(desk: Desk) -> None:
    desk.apply(desk.withdraw(desk.instruction(1, _part(1, 2))))
    inside = desk.instruction(
        1, _span(1, f"{document(1)}-ch2"), instruction_id="synthetic-withdrawal-2"
    )

    with _refusal("scope_already_withdrawn"):
        desk.withdraw(inside)


# --- forged, foreign, expired, revoked, mis-scoped ---------------------------------------------


def test_an_unsigned_or_bot_signed_or_wrong_namespace_instruction_is_refused(desk: Desk) -> None:
    record = desk.instruction(1)
    unsigned = desk.request(record)._replace(instruction=SignedRecord(record, None))
    with _refusal("instruction_invalid:signature_missing"):
        prepare_withdrawal(unsigned)
    with _refusal("instruction_invalid"):
        desk.withdraw(record, key=desk.bot)
    with _refusal("instruction_invalid"):
        desk.withdraw(record, namespace=CONTROL_NAMESPACE)


def test_a_tampered_instruction_does_not_verify(desk: Desk) -> None:
    record = desk.instruction(1)
    request = desk.request(record)
    forged = record.replace(b'"privacy"', b'"rights"')
    assert forged != record
    with _refusal("instruction_invalid"):
        prepare_withdrawal(
            request._replace(instruction=request.instruction._replace(record=forged))
        )


def test_an_expired_or_future_instruction_is_refused(desk: Desk) -> None:
    record = desk.instruction(1)
    with _refusal("instruction_expired"):
        desk.withdraw(record, checked_at=SIGNED + timedelta(days=1))
    with _refusal("instruction_invalid:signed_after_check_time"):
        desk.withdraw(record, checked_at=SIGNED - timedelta(seconds=1))


def test_an_instruction_for_another_repository_is_refused(desk: Desk) -> None:
    with _refusal("instruction_foreign"):
        desk.withdraw(desk.instruction(1, repository="someone/else"))


def test_a_revoked_instruction_is_refused(desk: Desk) -> None:
    record = desk.instruction(1)
    revocation = canonical_text(
        WithdrawalRevocation(
            instruction_sha256=sha256(record).hexdigest(),
            signer_principal="owner",
            signed_at=SIGNED,
        )
    ).encode()
    signed = SignedRecord(revocation, ssh_sign(desk.owner, revocation))
    with _refusal("instruction_revoked"):
        desk.withdraw(record, revocations=(signed,))
    forged = SignedRecord(revocation, ssh_sign(desk.bot, revocation))
    with _refusal("revocation_invalid"):
        desk.withdraw(record, revocations=(forged,))


@pytest.mark.parametrize(
    ("changes", "detail"),
    [
        ({"version_id": "e" * 64}, "material_mismatch:release"),
        ({"manifest_sha256": "e" * 64}, "material_mismatch:release"),
        ({"release_manifest_sha256": "e" * 64}, "material_mismatch:release"),
        ({"published_sha256": "e" * 64}, "material_mismatch:published"),
        ({"document_id": "regjeringen-9999999"}, "material_mismatch:release"),
    ],
)
def test_an_instruction_not_bound_to_the_published_material_is_refused(
    desk: Desk, changes: dict[str, Any], detail: str
) -> None:
    with _refusal(detail):
        desk.withdraw(desk.instruction(1, **changes))


def test_an_instruction_under_another_policy_is_refused(desk: Desk) -> None:
    other = policy_reference().model_copy(update={"policy_version": 99})
    with _refusal("material_mismatch:release"):
        desk.withdraw(desk.instruction(1, policy=other))


def test_missing_or_altered_private_evidence_is_refused(desk: Desk) -> None:
    record = desk.instruction(1)
    artifacts = dict(desk.bench.store.artifacts)
    artifacts.pop(desk.manifest_sha(1))
    with _refusal("material_mismatch:evidence"):
        desk.withdraw(record, artifacts=artifacts)


def test_a_published_file_that_is_not_the_versions_rendering_is_refused(desk: Desk) -> None:
    path = document_file(document(1))
    altered = desk.published(1) + b"\nAppended by hand.\n"
    desk.commit({path: altered}, (), "hand edit")
    catalogue = Catalogue.model_validate_json(desk.base[CATALOGUE_FILE])
    entries = tuple(
        item.model_copy(update={"sha256": sha256(altered).hexdigest(), "size_bytes": len(altered)})
        if item.document_id == document(1)
        else item
        for item in catalogue.documents
    )
    desk.commit({CATALOGUE_FILE: canonical_text(Catalogue(documents=entries)).encode()}, (), "c")

    with _refusal("material_mismatch:rendering"):
        desk.withdraw(desk.instruction(1))


@pytest.mark.parametrize(
    "scope",
    [
        PartScope(part_id="regjeringen-9000001-ch9", source_sha256="a" * 64),
        PartScope(part_id="regjeringen-9000001-ch2", source_sha256="a" * 64),
        SpanScope(part_id="regjeringen-9000001-ch2", span_id="nope", text_sha256="a" * 64),
        AttachmentScope(attachment_sha256="a" * 64),
    ],
)
def test_a_scope_naming_content_the_version_lacks_is_refused(
    desk: Desk, scope: WithdrawalScope
) -> None:
    with _refusal("scope_invalid"):
        desk.withdraw(desk.instruction(1, scope))


def test_a_span_with_another_text_digest_or_an_annex_part_is_refused(desk: Desk) -> None:
    real = _span(1, f"{document(1)}-ch2")
    with _refusal("scope_invalid"):
        desk.withdraw(desk.instruction(1, real.model_copy(update={"text_sha256": "b" * 64})))
    with _refusal("scope_invalid"):
        desk.withdraw(desk.instruction(1, _part(1, 4)))  # ch4 is an annex, never published


def test_an_instruction_scoped_inconsistently_does_not_parse() -> None:
    span = SpanScope(part_id="p", span_id="s", text_sha256="a" * 64)
    part = PartScope(part_id="p", source_sha256="a" * 64)
    for scopes in ([VersionScope(), part], [part, span], [span, span]):
        with pytest.raises(ValueError, match="scope|span"):
            WithdrawalInstruction.model_validate(
                {
                    "instruction_id": "synthetic-withdrawal-1",
                    "repository": "bartoszkobylinski/lovverk-forarbeider",
                    "document_id": "regjeringen-9000001",
                    "version_id": "a" * 64,
                    "published_sha256": "a" * 64,
                    "release_manifest_sha256": "a" * 64,
                    "manifest_sha256": "a" * 64,
                    "policy": policy_reference(),
                    "scopes": sorted(scopes, key=_key),
                    "reason": "privacy",
                    "signer_principal": "owner",
                    "signed_at": SIGNED,
                    "valid_until": SIGNED + timedelta(days=1),
                }
            )


def test_an_instruction_valid_longer_than_seven_days_does_not_parse(desk: Desk) -> None:
    with pytest.raises(ValueError, match="seven days"):
        desk.instruction(1, valid_until=SIGNED + timedelta(days=8))


# --- no silent reappearance ---------------------------------------------------------------------


def test_a_withdrawn_version_is_never_republished_by_a_later_release(desk: Desk) -> None:
    desk.apply(desk.withdraw(desk.instruction(1)))

    outcome = desk.bench.prepare()

    assert outcome.transaction is None
    assert "prepare:withdrawn_material" in halt_codes(outcome)


def test_a_new_version_carrying_a_withdrawn_span_is_halted(desk: Desk) -> None:
    scope = _span(1, f"{document(1)}-ch1")  # "Tekst i kapittel 1.", kept by the new version
    desk.apply(desk.withdraw(desk.instruction(1, scope)))
    desk.bench.rows.pop(2)
    desk.bench.add(1, "<p>Ny tekst i kapittel 2.</p>")

    outcome = desk.bench.prepare()

    assert "prepare:withdrawn_material" in halt_codes(outcome)


def test_a_new_version_carrying_a_withdrawn_attachment_is_halted(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    bench.add(1, LINKED, captures=(capture(PDF_URL, PDF),))
    desk = Desk(tmp_path, bench)
    scope = AttachmentScope(attachment_sha256=sha256(PDF).hexdigest())
    desk.apply(desk.withdraw(desk.instruction(1, scope)))
    bench.add(1, LINKED + "<p>Ny tekst.</p>", captures=(capture(PDF_URL, PDF),))

    outcome = bench.prepare()

    assert outcome.transaction is None
    assert "prepare:withdrawn_material" in halt_codes(outcome)


def test_a_new_version_without_withdrawn_material_is_still_released(desk: Desk) -> None:
    scope = _span(1, f"{document(1)}-ch2")  # "Tekst i kapittel 2.", gone from the new version
    desk.apply(desk.withdraw(desk.instruction(1, scope)))
    desk.bench.rows.pop(2)
    desk.bench.add(1, "<p>Ny tekst i kapittel 2.</p>")

    outcome = desk.bench.prepare()

    assert outcome.transaction is not None, halt_codes(outcome)
    files = files_of(outcome)
    assert REGISTER_FILE not in files  # the register is carried, never rewritten by a release
    assert "## Withdrawn versions" not in files[INDEX_FILE].decode()


def test_a_release_after_a_withdrawal_keeps_the_index_listing_it(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    bench.add(1)
    desk = Desk(tmp_path, bench)
    desk.apply(desk.withdraw(desk.instruction(1)))
    bench.rows.clear()
    bench.add(2)

    outcome = bench.prepare()

    assert outcome.transaction is not None, halt_codes(outcome)
    index = files_of(outcome)[INDEX_FILE].decode()
    assert "## Withdrawn versions" in index and document(1) in index


def test_the_base_tree_reads_the_register_and_withdrawal_manifests(desk: Desk) -> None:
    desk.apply(desk.withdraw(desk.instruction(1)))

    found = base_files(desk.bench.source, None)

    assert REGISTER_FILE in found
    assert any(path.startswith("withdrawals/") for path in found)


def test_a_hand_edited_register_halts_a_later_release(desk: Desk) -> None:
    desk.apply(desk.withdraw(desk.instruction(1)))
    desk.commit({REGISTER_FILE: desk.base[REGISTER_FILE] + b" "}, (), "hand edit")

    outcome = desk.bench.prepare()

    assert "prepare:base_tree_inconsistent" in halt_codes(outcome)


# --- the register agrees with the withdrawal manifests -------------------------------------------


def _withdrawn_twice(desk: Desk) -> None:
    desk.apply(desk.withdraw(desk.instruction(1, _span(1, f"{document(1)}-ch2"))))
    second = desk.instruction(1, _part(1, 3), instruction_id="synthetic-withdrawal-2")
    desk.apply(desk.withdraw(second))


def _manifests(base: dict[str, bytes]) -> list[str]:
    return sorted(path for path in base if path.startswith("withdrawals/"))


def _short(register: bytes, keep: int) -> bytes:
    found = TombstoneRegister.model_validate_json(register)
    return canonical_text(TombstoneRegister(tombstones=found.tombstones[:keep])).encode()


def test_a_removed_register_beside_its_manifest_halts_the_release(desk: Desk) -> None:
    """P1 reproduction: without the check the withdrawn version would be released again."""
    desk.apply(desk.withdraw(desk.instruction(1)))
    desk.commit({}, (REGISTER_FILE,), "register removed, manifest kept")

    outcome = desk.bench.prepare()

    assert outcome.transaction is None
    assert halt_codes(outcome) == {"prepare:base_tree_inconsistent"}


def test_an_empty_canonical_register_beside_a_manifest_halts_the_release(desk: Desk) -> None:
    desk.apply(desk.withdraw(desk.instruction(1)))
    desk.commit({REGISTER_FILE: _short(desk.base[REGISTER_FILE], 0)}, (), "register emptied")

    outcome = desk.bench.prepare()

    assert outcome.transaction is None
    assert halt_codes(outcome) == {"prepare:base_tree_inconsistent"}


def test_a_register_missing_one_of_several_tombstones_is_refused(desk: Desk) -> None:
    _withdrawn_twice(desk)
    for keep in (0, 1):
        base = desk.base | {REGISTER_FILE: _short(desk.base[REGISTER_FILE], keep)}
        with _refusal("register_inconsistent"):
            read_register(base)
    desk.commit({REGISTER_FILE: _short(desk.base[REGISTER_FILE], 1)}, (), "one tombstone lost")

    assert halt_codes(desk.bench.prepare()) == {"prepare:base_tree_inconsistent"}
    record = desk.instruction(2, instruction_id="synthetic-withdrawal-3")
    with _refusal("base_tree_inconsistent"):
        desk.withdraw(record)


def test_a_register_holding_a_tombstone_no_manifest_holds_is_refused(desk: Desk) -> None:
    _withdrawn_twice(desk)
    base = desk.base
    for path in _manifests(base):
        with _refusal("register_inconsistent"):
            read_register({key: value for key, value in base.items() if key != path})
    alone = {key: value for key, value in base.items() if not key.startswith("withdrawals/")}
    with _refusal("register_inconsistent"):
        read_register(alone)


def test_a_manifest_not_at_its_digest_or_not_canonical_is_refused(desk: Desk) -> None:
    desk.apply(desk.withdraw(desk.instruction(1)))
    base = desk.base
    (path,) = _manifests(base)
    raw = base.pop(path)
    for moved, data in (
        (f"withdrawals/{'0' * 64}.json", raw),
        (f"withdrawals/{sha256(raw + b' ').hexdigest()}.json", raw + b" "),
    ):
        with _refusal("manifest_invalid"):
            read_register(base | {moved: data})


def test_a_manifest_contradicting_its_instruction_is_refused(desk: Desk) -> None:
    desk.apply(desk.withdraw(desk.instruction(1)))
    base = desk.base
    (path,) = _manifests(base)
    manifest = WithdrawalManifestFile.model_validate_json(base.pop(path))
    other = desk.instruction(1, instruction_id="synthetic-withdrawal-9")
    changes: list[dict[str, Any]] = [
        {"instruction_sha256": "0" * 64},
        {"instruction": WithdrawalInstruction.model_validate_json(other)},
        {  # its own digest is right, but the tombstones are another instruction's
            "instruction": WithdrawalInstruction.model_validate_json(other),
            "instruction_sha256": sha256(other).hexdigest(),
        },
    ]
    for change in changes:
        data = canonical_text(manifest.model_copy(update=change)).encode()
        with _refusal("manifest_invalid"):
            read_register(base | {f"withdrawals/{sha256(data).hexdigest()}.json": data})


def test_a_tombstone_in_two_manifests_is_refused(desk: Desk) -> None:
    desk.apply(desk.withdraw(desk.instruction(1)))
    base = desk.base
    (path,) = _manifests(base)
    manifest = WithdrawalManifestFile.model_validate_json(base[path])
    twin = manifest.model_copy(update={"publication": publication_for("B", desk.bench.base)})
    data = canonical_text(twin).encode()
    with _refusal("register_inconsistent"):
        read_register(base | {f"withdrawals/{sha256(data).hexdigest()}.json": data})


def test_a_consistent_register_and_a_tree_never_withdrawn_both_read(desk: Desk) -> None:
    assert read_register(desk.base) is None  # a genuine pre-withdrawal tree: no register
    _withdrawn_twice(desk)

    register = read_register(desk.base)

    assert register is not None and len(register.tombstones) == 2
    assert len(_manifests(desk.base)) == 2


def test_history_keeps_the_withdrawn_bytes(desk: Desk) -> None:
    """Forward only: the earlier commit still holds the file; nothing is rewritten."""
    released = desk.bench.base
    before = desk.published(1)
    desk.apply(desk.withdraw(desk.instruction(1)))

    kept = git(desk.bench.source, "show", f"{released}:{document_file(document(1))}")

    assert kept.encode() == before.rstrip(b"\n")
    assert git(desk.bench.source, "rev-list", "--count", "HEAD") == "3"
