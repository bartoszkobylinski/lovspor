"""M14 slice 1: ledger schema v2 ``consume`` in the pure replay (#738; owner decision 4).

A ``consume`` closes one open reservation of a publication whose authorization
was not proved, on the owner's instruction. The ledger alone must tell it apart
from a settlement, keep counting its usage, and never let it reopen budget.
v1 entries keep their exact bytes: nothing here rewrites history.
"""

from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from lovspor.forarbeider.control_plane_chains import ledger_chain
from lovspor.forarbeider.policy_trust import TrustRoot
from lovspor.forarbeider.release_contract_models import LimitsEvidence
from lovspor.forarbeider.release_ledger import (
    LedgerRequest,
    entry_bytes,
    plan_entry,
    verify_ledger,
)
from lovspor.forarbeider.release_ledger_models import (
    ConsumeEntry,
    ConsumeOperation,
    LedgerEntry,
    entry_from_json,
)
from lovspor.forarbeider.release_limits import LimitsMaterial, LimitsRequest, verify_limits
from lovspor.forarbeider.release_limits_models import ReleaseConstraints
from tests.unit.forarbeider_release_control_support import (
    CHECKED_AT,
    DAY,
    LIMITS_NAMESPACE,
    RELEASE_A,
    RELEASE_B,
    Keys,
    constraints,
    limits,
    make_keys,
    operation,
    policy_bytes,
    root_of,
    signed_by,
    usage,
)

COMMIT = "c" * 40
RECEIPT = "d" * 64
INSTRUCTION = "e" * 64


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> Keys:
    return make_keys(tmp_path_factory.mktemp("keys"))


@pytest.fixture
def root(tmp_path: Path, keys: Keys) -> TrustRoot:
    return root_of(tmp_path / "root", keys)


def sealed(root: TrustRoot, keys: Keys, caps: ReleaseConstraints | None = None) -> LimitsEvidence:
    offered = signed_by(limits(constraints=caps or constraints()), keys.owner, LIMITS_NAMESPACE)
    material = LimitsMaterial(records=(offered,), revocations=())
    return verify_limits(LimitsRequest(policy_bytes(), material, CHECKED_AT), root)


def consume(release: str = RELEASE_A, **changes: Any) -> ConsumeOperation:
    fields: dict[str, Any] = {
        "ledger_id": "synthetic-ledger",
        "day": DAY,
        "release_id": release,
        "batch_id": "batch-001",
        "amounts": usage(),
        "recorded_at": CHECKED_AT + timedelta(minutes=5),
        "commit": COMMIT,
        "receipt_sha256": RECEIPT,
        "receipt_classification": "published_authorization_unknown",
        "instruction_sha256": INSTRUCTION,
    }
    return ConsumeOperation.model_validate(fields | changes)


def chained(limited: LimitsEvidence, *operations: Any) -> tuple[bytes, ...]:
    held: tuple[bytes, ...] = ()
    for item in operations:
        plan = plan_entry(held, item, limited)
        assert plan.outcome == "append", plan.reasons
        assert plan.entry is not None
        held = (*held, entry_bytes(plan.entry))
    return held


def refused(held: tuple[bytes, ...], item: Any, limited: LimitsEvidence) -> tuple[str, ...]:
    plan = plan_entry(held, item, limited)
    assert plan.outcome == "refused", plan
    return plan.reasons


def later(minutes: int = 10, **changes: Any) -> Any:
    return operation(**({"recorded_at": CHECKED_AT + timedelta(minutes=minutes)} | changes))


# --- the schema ------------------------------------------------------------------------------


def test_a_v1_entry_keeps_schema_one_and_cannot_carry_a_consume(
    root: TrustRoot, keys: Keys
) -> None:
    [raw] = chained(sealed(root, keys), operation("reserve"))
    assert b'"schema_version": 1' in raw
    assert isinstance(entry_from_json(raw), LedgerEntry)
    with pytest.raises(ValidationError):
        operation("consume")


def test_a_consume_entry_is_schema_two_and_names_the_owner_exception(
    root: TrustRoot, keys: Keys
) -> None:
    held = chained(sealed(root, keys), operation("reserve"), consume())
    entry = entry_from_json(held[-1])
    assert isinstance(entry, ConsumeEntry)
    assert entry.schema_version == 2
    assert entry.basis == "owner_exception"
    assert (entry.receipt_sha256, entry.instruction_sha256, entry.commit) == (
        RECEIPT,
        INSTRUCTION,
        COMMIT,
    )
    assert entry.receipt_classification == "published_authorization_unknown"


@pytest.mark.parametrize(
    "change",
    [
        {"receipt_classification": "published_authorized"},
        {"receipt_classification": "halted_integrity_failed"},
        {"receipt_classification": "halted_foreign_commit"},
        {"basis": "settled"},
        {"commit": None},
        {"receipt_sha256": None},
        {"instruction_sha256": None},
        {"operation": "commit"},
    ],
)
def test_a_consume_never_relabels_or_drops_its_evidence(change: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        consume(**change)


def test_a_v2_entry_offered_as_v1_or_a_v1_entry_as_v2_is_malformed(
    root: TrustRoot, keys: Keys
) -> None:
    limited = sealed(root, keys)
    reserve, consumed = chained(limited, operation("reserve"), consume())
    as_v1 = consumed.replace(b'"schema_version": 2', b'"schema_version": 1')
    as_v2 = reserve.replace(b'"schema_version": 1', b'"schema_version": 2')
    for forged in ((reserve, as_v1), (as_v2,)):
        found = verify_ledger(LedgerRequest(forged, limited, DAY, RELEASE_A))
        assert found.status == "invalid"
        assert "ledger_entry_malformed" in found.reasons


# --- replay ----------------------------------------------------------------------------------


def test_consume_closes_the_reservation_apart_from_settled_usage(
    root: TrustRoot, keys: Keys
) -> None:
    limited = sealed(root, keys)
    held = chained(limited, operation("reserve"), consume())

    found = verify_ledger(LedgerRequest(held, limited, DAY, RELEASE_A))

    assert found.status == "verified", found.reasons
    assert found.release_state == "consumed"
    assert found.consumed == usage()
    assert found.committed == usage(0, 0, 0, 0)
    assert found.reserved == usage(0, 0, 0, 0)
    assert found.release_reserved is None


def test_consumed_usage_keeps_counting_against_the_day(root: TrustRoot, keys: Keys) -> None:
    limited = sealed(root, keys, constraints(max_documents_per_day=3))
    held = chained(limited, operation("reserve"), consume())

    reasons = refused(held, later(kind="reserve", release=RELEASE_B, batch_id="batch-002"), limited)

    assert "budget_documents_exceeded" in reasons


def test_an_exact_retry_of_a_consume_is_already_applied(root: TrustRoot, keys: Keys) -> None:
    limited = sealed(root, keys)
    held = chained(limited, operation("reserve"), consume())

    assert plan_entry(held, consume(), limited).outcome == "already_applied"


def test_a_second_consume_under_another_instruction_is_refused(root: TrustRoot, keys: Keys) -> None:
    limited = sealed(root, keys)
    held = chained(limited, operation("reserve"), consume())

    for change in ({"instruction_sha256": "f" * 64}, {"receipt_sha256": "f" * 64}):
        assert "ledger_duplicate_consumption" in refused(held, consume(**change), limited)


def test_a_duplicated_consume_entry_invalidates_the_chain(root: TrustRoot, keys: Keys) -> None:
    limited = sealed(root, keys)
    held = chained(limited, operation("reserve"), consume())
    copy = ConsumeEntry.model_validate_json(held[-1]).model_copy(
        update={
            "sequence": 3,
            "previous_sha256": sha256(held[-1]).hexdigest(),
            "recorded_at": CHECKED_AT + timedelta(minutes=6),
        }
    )

    found = verify_ledger(LedgerRequest((*held, entry_bytes(copy)), limited, DAY, RELEASE_A))

    assert found.status == "invalid"
    assert "ledger_duplicate_consumption" in found.reasons


@pytest.mark.parametrize(
    ("history", "code"),
    [
        ((), "ledger_consume_without_reservation"),
        (("reserve", "commit"), "ledger_consume_after_settlement"),
    ],
)
def test_a_consume_needs_an_open_reservation(
    root: TrustRoot, keys: Keys, history: tuple[str, ...], code: str
) -> None:
    limited = sealed(root, keys)
    held = chained(limited, *(operation(kind) for kind in history))

    assert code in refused(held, consume(), limited)


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"amounts": usage(documents=1)}, "ledger_consumption_not_the_reservation"),
        ({"amounts": usage(documents=3)}, "ledger_consumption_not_the_reservation"),
        ({"batch_id": "batch-009"}, "ledger_conflicting_reservation"),
        ({"day": DAY + timedelta(days=1)}, "ledger_day_mismatch"),
    ],
)
def test_a_consume_is_exactly_the_reservation(
    root: TrustRoot, keys: Keys, change: dict[str, Any], code: str
) -> None:
    limited = sealed(root, keys)
    held = chained(limited, operation("reserve"))
    if "day" in change:
        change["recorded_at"] = CHECKED_AT + timedelta(days=1)

    assert code in refused(held, consume(**change), limited)


@pytest.mark.parametrize(
    ("kind", "code"),
    [
        ("commit", "ledger_settlement_after_consumption"),
        ("reserve", "ledger_reservation_after_consumption"),
        ("cancel", "ledger_cancel_without_reservation"),
    ],
)
def test_nothing_reopens_or_resettles_a_consumed_release(
    root: TrustRoot, keys: Keys, kind: str, code: str
) -> None:
    limited = sealed(root, keys)
    held = chained(limited, operation("reserve"), consume())

    assert code in refused(held, later(kind=kind), limited)


def test_a_consume_after_new_limits_is_refused(root: TrustRoot, keys: Keys) -> None:
    held = chained(sealed(root, keys), operation("reserve"))
    newer = sealed(root, keys, constraints(max_documents_per_day=19))

    assert "ledger_limits_mismatch" in refused(held, consume(), newer)


# --- what the witness sees -------------------------------------------------------------------


def test_the_witness_chain_takes_mixed_entries_and_refuses_a_tampered_one(
    root: TrustRoot, keys: Keys
) -> None:
    held = chained(sealed(root, keys), operation("reserve"), consume())
    assert ledger_chain(held, "synthetic-ledger").reasons == ()

    relabelled = held[-1].replace(b"published_authorization_unknown", b"published_authorized")
    padded = held[-1] + b" "
    assert ledger_chain((held[0], relabelled), "synthetic-ledger").reasons
    assert ledger_chain((held[0], padded), "synthetic-ledger").reasons
    assert ledger_chain(held, "another-ledger").reasons


# --- the release gates -------------------------------------------------------------------------


def test_the_constraints_gate_counts_consumed_usage_against_the_day() -> None:
    from lovspor.forarbeider.release_contract_models import BudgetUsage  # noqa: PLC0415
    from tests.unit.test_forarbeider_release_gates import (  # noqa: PLC0415
        codes,
        evaluated,
        ledger_evidence,
    )

    used = BudgetUsage(documents=499, files=1_999, bytes=199_990_000, commits=20)
    settled_only = evaluated(ledger=ledger_evidence(committed=used))
    consumed_only = evaluated(ledger=ledger_evidence(consumed=used))
    nothing = evaluated(ledger=ledger_evidence())

    exceeded = {
        "budget_documents_exceeded",
        "budget_files_exceeded",
        "budget_bytes_exceeded",
        "budget_commits_exceeded",
    }
    assert exceeded <= codes(settled_only, "constraints")
    assert exceeded <= codes(consumed_only, "constraints")
    assert not exceeded & codes(nothing, "constraints")


def test_the_constraints_gate_adds_committed_and_consumed_usage() -> None:
    from lovspor.forarbeider.release_contract_models import BudgetUsage  # noqa: PLC0415
    from tests.unit.test_forarbeider_release_gates import (  # noqa: PLC0415
        codes,
        evaluated,
        ledger_evidence,
    )

    half = BudgetUsage(documents=250, files=1_000, bytes=100_000_000, commits=10)
    exceeded = {
        "budget_documents_exceeded",
        "budget_files_exceeded",
        "budget_bytes_exceeded",
        "budget_commits_exceeded",
    }
    committed = evaluated(ledger=ledger_evidence(committed=half))
    consumed = evaluated(ledger=ledger_evidence(consumed=half))
    combined = evaluated(ledger=ledger_evidence(committed=half, consumed=half))

    assert not exceeded & codes(committed, "constraints")
    assert not exceeded & codes(consumed, "constraints")
    assert exceeded <= codes(combined, "constraints")


def test_a_consumed_release_is_never_released_again() -> None:
    from tests.unit.test_forarbeider_release_gates import (  # noqa: PLC0415
        codes,
        evaluated,
        ledger_evidence,
    )

    verdict = evaluated(ledger=ledger_evidence(release_state="consumed"))

    assert "release_already_settled" in codes(verdict, "constraints")
    assert verdict.status == "refused"
