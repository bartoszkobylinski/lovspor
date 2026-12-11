"""FC9 withdrawal v2, slice 2 (L1): a withdrawal written through the AR4a journal (#738; §9.3).

Synthetic only: the slice 1 ``Desk`` (one batch published by the AR4a
preparation into a temporary Git repository, a synthetic owner key), the
owner's remediation authorization signed here with the same synthetic key, and
no network. Nothing here authorizes, commits in a clone, pushes or publishes.
"""

from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from lovspor.forarbeider import publication_stage
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_trust import POLICY_NAMESPACE
from lovspor.forarbeider.publication_clone import work_directory
from lovspor.forarbeider.publication_models import (
    JournalOperation,
    PreparationJournal,
    PublicationTransaction,
    WithdrawalTransaction,
    WithdrawalTransactionContent,
    document_file,
    instruction_signature_path,
    release_signature_path,
    withdrawal_signature_path,
)
from lovspor.forarbeider.publication_prepare import recover_preparation
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.withdrawal_publication import (
    INSTRUCTION_SIGNATURES,
    WithdrawalPreparation,
    WithdrawalPublicationRequest,
    held_instruction_signature,
    prepare_withdrawal_publication,
    withdrawal_clone_path,
)
from lovspor.forarbeider.withdrawal_remediation import RemediationAuthorization
from tests.unit.forarbeider_authorization_support import Key
from tests.unit.forarbeider_authorization_support import sign as ssh_sign
from tests.unit.forarbeider_publication_support import git
from tests.unit.forarbeider_release_plan_support import document
from tests.unit.test_forarbeider_fc9_withdrawal_v2 import SIGNED, Desk, _span
from tests.unit.test_forarbeider_publication_prepare import Bench
from tests.unit.test_forarbeider_publication_recovery import Crash, crash_on, crash_on_state

#: A release journal and transaction of the ``Bench`` batch, as they were before slice 2.
RELEASE_TRANSACTION_ID = "d6d64c25b2b503cf445d7efd8c088a8e7c272fd1ada159bd44946abd11d35c55"
RELEASE_TRANSACTION_SHA256 = "cfa7c0fb966ec5435677762cd74aef1fbdd20d6378f4d520e1957bce388a279a"
RELEASE_JOURNAL_SHA256 = "9cac629955d71d25cec0ea21b7096d76c89fa05ab7717e22208ff1245868840c"
DOCUMENT = document_file(document(1))


class Room:
    """One published batch, the owner's instructions and the owner's remediations."""

    def __init__(self, tmp_path: Path) -> None:
        bench = Bench(tmp_path)
        bench.add(1)
        bench.add(2)
        self.tmp = tmp_path
        self.desk = Desk(tmp_path, bench)
        self.runs = 0

    def remediation(self, record: bytes, key: Key | None = None, **changes: Any) -> SignedRecord:
        fields: dict[str, Any] = {
            "authorization_id": "synthetic-remediation-1",
            "repository": "bartoszkobylinski/lovverk-forarbeider",
            "instruction_sha256": sha256(record).hexdigest(),
            "max_files": 16,
            "max_bytes": 4 * 1024 * 1024,
            "signer_principal": "owner",
            "signed_at": SIGNED,
            "valid_until": SIGNED + timedelta(days=1),
        }
        raw = canonical_text(RemediationAuthorization.model_validate(fields | changes)).encode()
        return SignedRecord(raw, ssh_sign(key or self.desk.owner, raw, POLICY_NAMESPACE))

    def request(
        self, record: bytes, remediation: SignedRecord | None = None, **changes: Any
    ) -> WithdrawalPublicationRequest:
        withdrawal = self.desk.request(record, **changes)
        signature = withdrawal.instruction.signature
        assert signature is not None
        return WithdrawalPublicationRequest(
            withdrawal, signature, remediation or self.remediation(record)
        )

    def work(self, fresh: bool = True) -> Path:
        if fresh:
            self.runs += 1
        work = self.tmp / f"withdrawal-work-{self.runs}"
        if not work.exists():
            work.mkdir(mode=0o700)
        return work

    def prepare(
        self, request: WithdrawalPublicationRequest, fresh: bool = True
    ) -> WithdrawalPreparation:
        return prepare_withdrawal_publication(request, self.desk.bench.source, self.work(fresh))

    def clone(self, request: WithdrawalPublicationRequest) -> Path:
        """The clone the current work directory holds for ``request``."""
        return withdrawal_clone_path(
            work_directory(self.work(False), self.desk.bench.source), request
        )


@pytest.fixture
def room(tmp_path: Path) -> Room:
    return Room(tmp_path)


def status_of(clone: Path) -> list[str]:
    raw = git(clone, "status", "--porcelain=v1", "--untracked-files=all", "--ignored")
    return sorted(raw.splitlines())


def prepared(outcome: WithdrawalPreparation) -> WithdrawalTransaction:
    assert outcome.status == "prepared" and outcome.transaction is not None, outcome
    return outcome.transaction


def untouched(clone: Path) -> bool:
    """Nothing written: no journal, no staging, a clean tree."""
    return (
        not (clone / publication_stage.JOURNAL).exists()
        and not (clone / publication_stage.STAGING).exists()
        and status_of(clone) == []
    )


def _refusal(detail: str) -> Any:
    return pytest.raises(ForarbeiderRefusedError, match=f"withdrawal_refused: {detail}")


# --- the write ---------------------------------------------------------------------------------


def test_a_version_withdrawal_removes_the_file_and_the_read_back_passes(room: Room) -> None:
    request = room.request(room.desk.instruction(1))
    outcome = room.prepare(request)

    transaction = prepared(outcome)
    clone = outcome.clone
    assert not (clone / DOCUMENT).exists()
    assert f" D {DOCUMENT}" in status_of(clone)
    publication_stage.verify_proposal(clone, transaction)
    journal = publication_stage.pending_journal(clone)
    assert journal is not None and journal.state == "prepared"
    assert isinstance(journal.transaction, WithdrawalTransaction)
    removal = next(item for item in journal.operations if item.path == DOCUMENT)
    assert removal.sha256 is None
    assert removal.previous_sha256 == sha256(room.desk.published(1)).hexdigest()
    content = transaction.content
    assert content.publication.base_commit == room.desk.bench.base
    assert content.publication.path == "A"
    assert [item.role for item in content.files].count("document") == 1
    assert content.counts.files == 5


def test_a_span_withdrawal_rewrites_the_document(room: Room) -> None:
    record = room.desk.instruction(1, _span(1, f"{document(1)}-ch2"))
    expected = room.desk.withdraw(record).payloads[DOCUMENT]

    outcome = room.prepare(room.request(record))

    transaction = prepared(outcome)
    assert (outcome.clone / DOCUMENT).read_bytes() == expected
    assert f" M {DOCUMENT}" in status_of(outcome.clone)
    found = next(item for item in transaction.content.files if item.path == DOCUMENT)
    assert found.sha256 == sha256(expected).hexdigest()
    assert found.previous_sha256 == sha256(room.desk.published(1)).hexdigest()


def test_the_transaction_is_deterministic_and_a_rerun_is_unchanged(room: Room) -> None:
    request = room.request(room.desk.instruction(1))
    first = prepared(room.prepare(request))
    second = prepared(room.prepare(request))

    assert first == second
    assert canonical_text(first) == canonical_text(second)
    assert room.prepare(request, fresh=False).status == "unchanged"


def test_the_owner_instruction_signature_is_kept_create_only(room: Room) -> None:
    request = room.request(room.desk.instruction(1))
    outcome = room.prepare(request)

    content = prepared(outcome).content
    held = held_instruction_signature(outcome.clone, content.instruction_sha256)
    assert held == request.instruction_signature
    assert sha256(held).hexdigest() == content.instruction_signature_sha256
    record = outcome.clone / INSTRUCTION_SIGNATURES / f"{content.instruction_sha256}.sig"
    record.write_bytes(b"other bytes")
    with _refusal("instruction_signature_exists"):
        room.prepare(request, fresh=False)


def test_a_published_withdrawal_is_already_withdrawn(room: Room) -> None:
    record = room.desk.instruction(1)
    room.desk.apply(room.desk.withdraw(record))

    outcome = room.prepare(room.request(record))

    assert (outcome.status, outcome.transaction) == ("already_withdrawn", None)
    assert untouched(outcome.clone)


# --- crashes, rollback and reconstruction -------------------------------------------------------


@pytest.mark.parametrize(
    "state",
    ["staged", "documents_written", "index_written", "manifest_written", "reading_back"],
)
def test_a_crash_at_every_phase_rolls_back_and_restores_the_removed_file(
    room: Room, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    request = room.request(room.desk.instruction(1))
    crash_on_state(monkeypatch, state)
    with pytest.raises(Crash):
        room.prepare(request)
    monkeypatch.undo()
    clone = room.clone(request)

    assert recover_preparation(clone, None).status == "rolled_back"
    assert (clone / DOCUMENT).read_bytes() == room.desk.published(1)
    assert untouched(clone)


def test_a_crash_in_the_removal_itself_rolls_back(
    room: Room, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = room.request(room.desk.instruction(1))
    monkeypatch.setattr(
        publication_stage, "unlink", crash_on(lambda _path: True, publication_stage.unlink)
    )
    with pytest.raises(Crash):
        room.prepare(request)
    monkeypatch.undo()
    clone = room.clone(request)
    with pytest.raises(ForarbeiderRefusedError, match="checkout_pending_change"):
        room.prepare(request, fresh=False)

    assert recover_preparation(clone, None).status == "rolled_back"
    assert (clone / DOCUMENT).read_bytes() == room.desk.published(1)
    assert untouched(clone)


def test_a_crash_after_every_write_is_reconstructed(
    room: Room, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = room.request(room.desk.instruction(1))
    expected = prepared(room.prepare(request))
    crash_on_state(monkeypatch, "prepared")
    with pytest.raises(Crash):
        room.prepare(request)
    monkeypatch.undo()
    clone = room.clone(request)

    found = recover_preparation(clone, expected)

    assert (found.status, found.transaction_id) == ("reconstructed", expected.transaction_id)
    assert not (clone / DOCUMENT).exists()
    assert room.prepare(request, fresh=False).status == "unchanged"


def test_a_crash_with_a_base_tree_read_through_staging(
    room: Room, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = room.request(room.desk.instruction(1))
    crash_on_state(monkeypatch, "reading_back")
    with pytest.raises(Crash):
        room.prepare(request)
    monkeypatch.undo()
    clone = room.clone(request)
    journal = publication_stage.pending_journal(clone)

    base = publication_stage.base_files(clone, journal)

    assert base[DOCUMENT] == room.desk.published(1)
    assert base == room.desk.base


# --- no addition disguised as a withdrawal ------------------------------------------------------


def _hand_built(transaction: WithdrawalTransaction, *extra: dict[str, Any]) -> dict[str, Any]:
    data = transaction.content.model_dump(mode="json")
    files = sorted([*data["files"], *extra], key=lambda item: item["path"])
    written = sum(item["size_bytes"] or 0 for item in files)
    return data | {"files": files, "counts": {"files": len(files), "bytes": written}}


def _added(path: str, role: str) -> dict[str, Any]:
    return {
        "path": path,
        "role": role,
        "sha256": "a" * 64,
        "size_bytes": 9,
        "previous_sha256": None,
    }


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (_added(document_file(document(2)), "document"), "files are exactly one document"),
        (_added(f"releases/{'b' * 64}.json", "release_manifest"), "never a release manifest"),
        (_added(f"withdrawals/{'c' * 64}.json", "withdrawal_manifest"), "exactly one document"),
    ],
)
def test_a_hand_built_addition_is_not_a_withdrawal(
    room: Room, extra: dict[str, Any], message: str
) -> None:
    transaction = prepared(room.prepare(room.request(room.desk.instruction(1))))
    WithdrawalTransactionContent.model_validate(_hand_built(transaction))

    with pytest.raises(ValidationError, match=message):
        WithdrawalTransactionContent.model_validate(_hand_built(transaction, extra))


def test_a_withdrawal_of_another_document_than_named_is_refused(room: Room) -> None:
    transaction = prepared(room.prepare(room.request(room.desk.instruction(1))))
    data = transaction.content.model_dump(mode="json")

    with pytest.raises(ValidationError, match="the withdrawn document's"):
        WithdrawalTransactionContent.model_validate(data | {"document_id": document(2)})


def test_a_manifest_replacing_an_earlier_one_is_refused(room: Room) -> None:
    transaction = prepared(room.prepare(room.request(room.desk.instruction(1))))
    data = transaction.content.model_dump(mode="json")
    for item in data["files"]:
        if item["role"] == "withdrawal_manifest":
            item["previous_sha256"] = "d" * 64

    with pytest.raises(ValidationError, match="the named manifest, and new"):
        WithdrawalTransactionContent.model_validate(data)


def test_an_operation_removes_only_a_file_that_was_there() -> None:
    with pytest.raises(ValidationError, match="only a file that was there"):
        JournalOperation(path=DOCUMENT, sha256=None, previous_sha256=None)


# --- the remediation authorization --------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "detail"),
    [
        ({"repository": "someone/else"}, "remediation_foreign"),
        ({"valid_until": SIGNED + timedelta(minutes=30)}, "remediation_expired"),
        ({"instruction_sha256": "f" * 64}, "remediation_not_this_instruction"),
    ],
)
def test_a_remediation_not_for_this_withdrawal_is_refused(
    room: Room, changes: dict[str, Any], detail: str
) -> None:
    record = room.desk.instruction(1)
    request = room.request(record, room.remediation(record, **changes))

    with _refusal(detail):
        room.prepare(request)
    assert untouched(room.clone(request))


def test_a_forged_remediation_is_refused(room: Room) -> None:
    record = room.desk.instruction(1)
    request = room.request(record, room.remediation(record, key=room.desk.bot))

    with _refusal("remediation_invalid:"):
        room.prepare(request)
    assert untouched(room.clone(request))


def test_an_instruction_offered_as_a_remediation_is_refused(room: Room) -> None:
    record = room.desk.instruction(1)
    request = room.request(record, room.desk.request(record).instruction)

    with _refusal("remediation_invalid:record_malformed"):
        room.prepare(request)


@pytest.mark.parametrize("changes", [{"max_files": 4}, {"max_bytes": 1}])
def test_a_withdrawal_over_the_remediation_limits_is_refused(
    room: Room, changes: dict[str, Any]
) -> None:
    record = room.desk.instruction(1)
    request = room.request(record, room.remediation(record, **changes))

    with _refusal("remediation_limits_exceeded"):
        room.prepare(request)
    assert untouched(room.clone(request))


def test_path_b_is_not_a_remediation_route(room: Room) -> None:
    request = room.request(room.desk.instruction(1), path="B")

    with _refusal("withdrawal_path_b_not_a_remediation_route"):
        room.prepare(request)


def test_the_offered_signature_is_the_verified_one(room: Room) -> None:
    request = room.request(room.desk.instruction(1))

    with _refusal("instruction_signature_mismatch"):
        room.prepare(request._replace(instruction_signature=b"other"))


# --- releases unchanged -------------------------------------------------------------------------


def test_a_release_journal_and_transaction_keep_their_bytes(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    bench.add(1)
    bench.add(2)
    outcome = bench.prepare()
    raw = (outcome.clone / publication_stage.JOURNAL).read_bytes()

    assert outcome.transaction.transaction_id == RELEASE_TRANSACTION_ID
    assert sha256(canonical_text(outcome.transaction).encode()).hexdigest() == (
        RELEASE_TRANSACTION_SHA256
    )
    assert sha256(raw).hexdigest() == RELEASE_JOURNAL_SHA256
    parsed = PreparationJournal.model_validate_json(raw)
    assert isinstance(parsed.transaction, PublicationTransaction)
    assert canonical_text(parsed).encode() == raw


def test_a_base_tree_skips_every_published_signature_companion(room: Room) -> None:
    source = room.desk.bench.source
    digest = "e" * 64
    for path in (
        release_signature_path(digest),
        withdrawal_signature_path(digest),
        instruction_signature_path(digest),
    ):
        (source / path).parent.mkdir(exist_ok=True)
        (source / path).write_bytes(b"signature")

    assert publication_stage.base_files(source, None) == room.desk.base
    (source / "withdrawals" / "stray.txt").write_bytes(b"x")
    with pytest.raises(ForarbeiderRefusedError, match="base_tree"):
        publication_stage.base_files(source, None)


def test_a_prepared_journal_of_another_transaction_is_pending(room: Room) -> None:
    record = room.desk.instruction(1)
    prepared(room.prepare(room.request(record)))
    other = room.request(record, room.remediation(record, authorization_id="synthetic-other"))

    with pytest.raises(ForarbeiderRefusedError, match="checkout_pending_change"):
        room.prepare(other, fresh=False)
