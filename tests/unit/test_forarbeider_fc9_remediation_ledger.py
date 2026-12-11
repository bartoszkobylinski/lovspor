"""FC9 withdrawal v2, slice 2 (L2): the ledger's ``remediation`` entry (#738; decision D-D).

A published withdrawal is accounted once, on the owner's single-use remediation
authorization, apart from every ordinary budget. Releases, reservations and the
withheld halt read the ledger exactly as before, and a ledger holding a
remediation still seals and succeeds.
"""

from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import publication_ledger
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.publication_ledger import BudgetLedger, LedgerOutcome
from lovspor.forarbeider.publication_models import (
    CATALOGUE_FILE,
    INDEX_FILE,
    REGISTER_FILE,
    WithdrawalFile,
    WithdrawalTransaction,
    WithdrawalTransactionContent,
    document_file,
    remediation_counts_of,
)
from lovspor.forarbeider.release_contract_models import BudgetUsage, LimitsEvidence
from lovspor.forarbeider.release_ledger import entry_bytes, plan_entry
from lovspor.forarbeider.release_ledger_models import (
    RemediationEntry,
    RemediationOperation,
    entry_from_json,
)
from lovspor.forarbeider.remediation_ledger import remediation_of, remediations
from lovspor.forarbeider.version_release_models import digest_of
from tests.unit.forarbeider_execution_support import (
    LEDGER_ID,
    Rig,
    batch_usage,
    make_rig,
    reserve,
    seeded_ledger,
)
from tests.unit.forarbeider_succession_support import (
    LATER,
    books,
    checked_status,
    evidence_of,
    new_material,
    newcomer,
    on_successor,
    operations_of,
    record_on,
    stored,
    succeeded,
    successor_of,
)
from tests.unit.test_forarbeider_withheld_accounting import account, instruction, signed, withheld

#: AR7c-6: the withheld rigs need a send; the pre-mutation recheck is the gate file's subject.
pytestmark = [
    pytest.mark.filterwarnings("ignore::DeprecationWarning"),
    pytest.mark.usefixtures("pre_mutation_recheck_passes"),
]

AUTHORIZATION = "a1" * 32
OTHER_AUTHORIZATION = "a2" * 32
INSTRUCTION = "b1" * 32
MANIFEST = "c1" * 32
_ZERO = BudgetUsage(documents=0, files=0, bytes=0, commits=0)


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return make_rig(tmp_path / "a", "A")


def _file(path: str, role: str, size: int | None, tag: str) -> WithdrawalFile:
    written = None if size is None else sha256(f"{tag}-new".encode()).hexdigest()
    previous = None if role == "withdrawal_manifest" else sha256(tag.encode()).hexdigest()
    if role == "withdrawal_manifest":
        written = MANIFEST
    return WithdrawalFile.model_validate(
        {
            "path": path,
            "role": role,
            "sha256": written,
            "size_bytes": size,
            "previous_sha256": previous,
        }
    )


def withdrawal(rig: Rig, document: str = "regjeringen-1", **changes: Any) -> WithdrawalTransaction:
    """A hand-built withdrawal transaction: one removed version, the tree files and the manifest."""
    manifest = f"withdrawals/{MANIFEST}.json"
    files = (
        _file(CATALOGUE_FILE, "catalogue", 20, "catalogue"),
        _file(INDEX_FILE, "index", 10, "index"),
        _file(document_file(document), "document", None, document),
        _file(REGISTER_FILE, "register", 30, "register"),
        _file(manifest, "withdrawal_manifest", 40, "manifest"),
    )
    ordered = tuple(sorted(files, key=lambda item: item.path))
    fields: dict[str, Any] = {
        "publication": rig.transaction.content.publication,
        "document_id": document,
        "instruction_sha256": INSTRUCTION,
        "instruction_signature_sha256": "e1" * 32,
        "remediation_sha256": AUTHORIZATION,
        "withdrawal_manifest_path": manifest,
        "withdrawal_manifest_sha256": MANIFEST,
        "files": ordered,
        "counts": remediation_counts_of(ordered),
    }
    content = WithdrawalTransactionContent.model_validate(fields | changes)
    return WithdrawalTransaction(transaction_id=digest_of(content), content=content)


def remedy(
    rig: Rig,
    ledger: BudgetLedger | None = None,
    at: datetime = LATER,
    transaction: WithdrawalTransaction | None = None,
) -> RemediationOperation:
    held = ledger or rig.ledger
    chosen = transaction or withdrawal(rig)
    return remediation_of(chosen, AUTHORIZATION, held.ledger_id, at)


def limits_of(rig: Rig) -> LimitsEvidence:
    return evidence_of(rig, rig.inputs.limits)


def remediate(
    rig: Rig, operation: RemediationOperation, ledger: BudgetLedger | None = None
) -> LedgerOutcome:
    anchoring = (rig.anchoring(), rig.inputs.settings.repository)
    held = ledger or rig.ledger
    return publication_ledger.remediate(held, operation, limits_of(rig), anchoring)


def refused(action: Any) -> str:
    with pytest.raises(ForarbeiderRefusedError) as raised:
        action()
    return raised.value.detail


def full_ledger(rig: Rig) -> BudgetLedger:
    """Another anchored ledger whose one reservation spends the day's every commit."""
    spent = BudgetUsage(documents=2, files=4, bytes=20_000, commits=3)
    entries = reserve(limits_of(rig), rig.transaction, spent, f"{LEDGER_ID}-full")
    return seeded_ledger(rig, "full", entries)


def linked(entry: RemediationEntry, previous: bytes, **changes: Any) -> bytes:
    """A remediation entry hand-linked after ``previous``: what a forged chain would hold."""
    fields = {"sequence": entry.sequence + 1, "previous_sha256": sha256(previous).hexdigest()}
    return entry_bytes(entry.model_copy(update=fields | changes))


def withheld_and_consumed(rig: Rig) -> str:
    """The rig's publication withheld and consumed on the owner's instruction (M14)."""
    elsewhere, _ = withheld(rig)
    assert account(rig, elsewhere, signed(rig, instruction(rig, elsewhere))).status == "consumed"
    return rig.transaction.transaction_id


# --- the entry and the operation ---------------------------------------------------------


def test_a_remediation_is_built_from_the_withdrawal_and_its_authorization(rig: Rig) -> None:
    transaction = withdrawal(rig)

    operation = remedy(rig, transaction=transaction)

    assert operation.operation == "remediation"
    assert operation.transaction_id == transaction.transaction_id
    assert operation.authorization_sha256 == AUTHORIZATION
    assert operation.instruction_sha256 == INSTRUCTION
    assert operation.amounts == BudgetUsage(documents=0, files=5, bytes=100, commits=1)
    assert operation.day == LATER.date()


def test_a_remediation_names_only_the_authorization_its_transaction_binds(rig: Rig) -> None:
    transaction = withdrawal(rig)

    detail = refused(lambda: remediation_of(transaction, OTHER_AUTHORIZATION, LEDGER_ID, LATER))

    assert detail == "ledger:remediation_not_this_transaction"


@pytest.mark.parametrize(
    "amounts",
    [
        BudgetUsage(documents=1, files=5, bytes=100, commits=1),
        BudgetUsage(documents=0, files=5, bytes=100, commits=2),
        BudgetUsage(documents=0, files=5, bytes=100, commits=0),
    ],
)
def test_a_remediation_publishes_no_document_in_exactly_one_commit(
    rig: Rig, amounts: BudgetUsage
) -> None:
    fields = remedy(rig).model_dump()

    with pytest.raises(ValueError, match="no document, in one commit"):
        RemediationOperation.model_validate(fields | {"amounts": amounts})


def test_a_remediation_entry_is_schema_two_and_parses_as_itself(rig: Rig) -> None:
    planned = plan_entry(stored(rig.ledger), remedy(rig), limits_of(rig))

    assert planned.outcome == "append" and planned.entry is not None
    raw = entry_bytes(planned.entry)
    parsed = entry_from_json(raw)
    assert isinstance(parsed, RemediationEntry)
    assert b'"schema_version": 2' in raw and b'"operation": "remediation"' in raw
    assert parsed.sequence == 2
    assert parsed.previous_sha256 == sha256(stored(rig.ledger)[0]).hexdigest()
    assert parsed.limits_sha256 == limits_of(rig).limits_sha256


# --- recording it durably ----------------------------------------------------------------


def test_the_ordinary_record_path_refuses_a_remediation(rig: Rig) -> None:
    before = stored(rig.ledger)
    anchoring = (rig.anchoring(), rig.inputs.settings.repository)

    detail = refused(
        lambda: publication_ledger.record(rig.ledger, remedy(rig), limits_of(rig), anchoring)
    )

    assert detail == "ledger:remediation_needs_owner_authorization"
    assert stored(rig.ledger) == before


def test_a_remediation_is_appended_under_an_exhausted_ordinary_budget(rig: Rig) -> None:
    ledger = full_ledger(rig)
    [reservation] = stored(ledger)
    evidence = limits_of(rig)
    tid = rig.transaction.transaction_id
    other = newcomer(ledger)
    assert "budget_commits_exceeded" in plan_entry(stored(ledger), other, evidence).reasons
    before = books(stored(ledger), evidence, tid)

    outcome = remediate(rig, remedy(rig, ledger), ledger)

    after = books(stored(ledger), evidence, tid)
    assert outcome.status == "appended"
    assert operations_of(ledger) == ["reserve", "remediation"]
    assert stored(ledger)[0] == reservation
    assert checked_status(rig, ledger) == "verified"
    assert after.status == before.status == "verified"
    assert (after.committed, after.consumed, after.reserved) == (
        before.committed,
        before.consumed,
        before.reserved,
    )
    assert (after.release_state, after.release_reserved) == ("reserved", before.release_reserved)
    assert "budget_commits_exceeded" in plan_entry(stored(ledger), other, evidence).reasons


def test_ordinary_usage_is_unchanged_after_a_remediation(rig: Rig) -> None:
    evidence = limits_of(rig)
    tid = rig.transaction.transaction_id
    reservation = stored(rig.ledger)[0]
    before = books(stored(rig.ledger), evidence, tid)

    remediate(rig, remedy(rig))

    after = books(stored(rig.ledger), evidence, tid)
    assert stored(rig.ledger)[0] == reservation
    assert after.reserved == before.reserved == batch_usage(rig.transaction)
    assert after.committed == before.committed == _ZERO
    assert after.consumed == before.consumed == _ZERO
    assert after.entries == before.entries + 1
    assert publication_ledger.outstanding(stored(rig.ledger), None) == (tid,)
    assert publication_ledger.withheld_unresolved(stored(rig.ledger)) == ()


def test_an_exact_retry_is_already_applied(rig: Rig) -> None:
    first = remediate(rig, remedy(rig))
    held = stored(rig.ledger)

    again = remediate(rig, remedy(rig, at=LATER + timedelta(hours=1)))

    assert first.status == "appended"
    assert again.status == "already_applied"
    assert again.entry == first.entry
    assert stored(rig.ledger) == held
    assert remediations(held) == {AUTHORIZATION: frozenset({withdrawal(rig).transaction_id})}


def test_a_second_transaction_under_a_spent_authorization_is_refused(rig: Rig) -> None:
    remediate(rig, remedy(rig))
    held = stored(rig.ledger)
    another = withdrawal(rig, document="regjeringen-2")

    detail = refused(lambda: remediate(rig, remedy(rig, transaction=another)))
    planned = plan_entry(held, remedy(rig, transaction=another), limits_of(rig))

    assert detail == "ledger:remediation_authorization_spent"
    assert planned.outcome == "refused"
    assert planned.reasons == ("remediation_authorization_spent",)
    assert stored(rig.ledger) == held


def test_a_chain_holding_one_authorization_twice_is_invalid(rig: Rig) -> None:
    remediate(rig, remedy(rig))
    held = stored(rig.ledger)
    first = entry_from_json(held[-1])
    assert isinstance(first, RemediationEntry)
    other = withdrawal(rig, document="regjeringen-2").transaction_id

    for duplicate in (linked(first, held[-1]), linked(first, held[-1], transaction_id=other)):
        found = books((*held, duplicate), limits_of(rig), rig.transaction.transaction_id)
        assert found.status == "invalid"
        assert found.reasons == ("ledger_duplicate_remediation",)
    spends = remediations((*held, linked(first, held[-1], transaction_id=other)))
    assert spends == {AUTHORIZATION: frozenset({first.transaction_id, other})}  # none hidden


def test_another_authorization_is_accounted_on_its_own(rig: Rig) -> None:
    remediate(rig, remedy(rig))
    another = withdrawal(rig, document="regjeringen-2", remediation_sha256=OTHER_AUTHORIZATION)
    operation = remediation_of(another, OTHER_AUTHORIZATION, LEDGER_ID, LATER)

    outcome = remediate(rig, operation)

    assert outcome.status == "appended"
    assert operations_of(rig.ledger) == ["reserve", "remediation", "remediation"]
    assert books(stored(rig.ledger), limits_of(rig), "f" * 64).status == "verified"


# --- releases stay halted ----------------------------------------------------------------


def test_releases_stay_refused_under_a_withheld_halt_after_a_remediation(rig: Rig) -> None:
    tid = withheld_and_consumed(rig)
    at = LATER + timedelta(minutes=1)

    outcome = remediate(rig, remedy(rig, at=at))

    detail = refused(lambda: record_on(rig, rig.ledger, newcomer(rig.ledger, at), limits_of(rig)))
    assert outcome.status == "appended"
    assert operations_of(rig.ledger) == ["reserve", "consume", "remediation"]
    assert publication_ledger.withheld_unresolved(stored(rig.ledger)) == (tid,)
    assert f"ledger_withheld_unresolved:{tid}" in detail
    assert f"ledger_withheld_unresolved:{tid}" in publication_ledger.reservation_reasons(
        rig.request(), at
    )


# --- succession (M14) --------------------------------------------------------------------


def test_a_ledger_holding_a_remediation_seals_and_succeeds(rig: Rig) -> None:
    reservation = stored(rig.ledger)[0]
    remediate(rig, remedy(rig))
    material = new_material(rig)

    outcome = succeeded(rig, material, at=LATER + timedelta(minutes=1))

    successor = successor_of(rig)
    genesis = outcome.genesis
    assert outcome.status == "succeeded"
    assert operations_of(rig.ledger) == ["reserve", "remediation", "seal"]
    assert operations_of(successor) == ["genesis"]
    assert checked_status(rig, successor) == "verified"
    assert [entry_bytes(item) for item in genesis.reservations] == [reservation]
    assert genesis.usage == () and genesis.closed == () and genesis.withheld_unresolved == ()
    assert remediations(stored(successor)) == {}
    assert publication_ledger.outstanding(stored(successor), None) == (
        rig.transaction.transaction_id,
    )


def test_a_withheld_halt_carries_over_unaffected_by_a_remediation(rig: Rig) -> None:
    tid = withheld_and_consumed(rig)
    remediate(rig, remedy(rig, at=LATER + timedelta(minutes=1)))
    material = new_material(rig)

    outcome = succeeded(rig, material, at=LATER + timedelta(minutes=2))

    successor = successor_of(rig)
    found = books(stored(successor), evidence_of(rig, material), tid)
    detail = refused(
        lambda: record_on(rig, successor, newcomer(successor), evidence_of(rig, material))
    )
    assert outcome.genesis.withheld_unresolved == (tid,)
    assert [(day.committed, day.consumed) for day in outcome.genesis.usage] == [
        (_ZERO, batch_usage(rig.transaction))
    ]
    assert found.release_state == "consumed" and found.consumed == batch_usage(rig.transaction)
    assert f"ledger_withheld_unresolved:{tid}" in detail
    assert f"ledger_withheld_unresolved:{tid}" in publication_ledger.reservation_reasons(
        on_successor(rig, material), LATER
    )
