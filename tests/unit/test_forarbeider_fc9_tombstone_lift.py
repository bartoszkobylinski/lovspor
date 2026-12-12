"""FC9 slice 3c-2a (#738): the owner-signed record that lifts one tombstone.

Owner decision 2026-12-11 (option A). This slice checks the record only: no
release gate reads a lift yet.
"""

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.publication_models import REPOSITORY
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.withdrawal_lift import (
    LIFT_FILE,
    LiftCheck,
    TombstoneLift,
    lift_path,
    lift_signature_path,
    verify_lift,
)
from lovspor.forarbeider.withdrawal_models import TombstoneRegister
from lovspor.forarbeider.withdrawal_register import read_register
from tests.unit.forarbeider_authorization_support import Key
from tests.unit.forarbeider_authorization_support import sign as ssh_sign
from tests.unit.forarbeider_release_control_support import CHECKED_AT
from tests.unit.test_forarbeider_fc9_withdrawal_v2 import SIGNED, Desk
from tests.unit.test_forarbeider_publication_prepare import Bench


class Lifted:
    """One published version withdrawal and the register holding its tombstone."""

    def __init__(self, desk: Desk) -> None:
        self.desk = desk
        proposal = desk.withdraw(desk.instruction(1))
        desk.apply(proposal)
        register = read_register(desk.base)
        assert register is not None
        self.register: TombstoneRegister = register
        (self.tombstone,) = proposal.tombstones

    def lift(self, **changes: Any) -> bytes:
        content = self.tombstone.content
        fields: dict[str, Any] = {
            "repository": REPOSITORY,
            "document_id": content.document_id,
            "tombstone_id": self.tombstone.tombstone_id,
            "instruction_sha256": content.instruction_sha256,
            "reason": "withdrawn_in_error",
            "signer_principal": "owner",
            "signed_at": SIGNED,
            "valid_until": SIGNED + timedelta(days=1),
        }
        return canonical_text(TombstoneLift(**(fields | changes))).encode()

    def offered(self, record: bytes, key: Key | None = None) -> SignedRecord:
        return SignedRecord(record, ssh_sign(key or self.desk.owner, record))

    def check(self, record: bytes, **changes: Any) -> LiftCheck:
        fields: dict[str, Any] = {
            "root": self.desk.root,
            "offered": self.offered(record),
            "register": self.register,
            "at": CHECKED_AT,
        }
        return verify_lift(**(fields | changes))


@pytest.fixture
def lifted(tmp_path: Path) -> Lifted:
    bench = Bench(tmp_path)
    bench.add(1)
    bench.add(2)
    return Lifted(Desk(tmp_path, bench))


def test_the_owners_lift_of_a_listed_tombstone_holds(lifted: Lifted) -> None:
    record = lifted.lift()

    check = lifted.check(record)

    assert check.reasons == ()
    assert isinstance(check.lift, TombstoneLift)
    assert check.lift.tombstone_id == lifted.tombstone.tombstone_id
    assert check.lift_sha256 is not None
    assert LIFT_FILE.fullmatch(lift_path(check.lift_sha256))
    assert lift_signature_path(check.lift_sha256).endswith(f"{check.lift_sha256}.sig")


def test_a_lift_another_key_signed_does_not_hold(lifted: Lifted) -> None:
    record = lifted.lift()

    check = lifted.check(record, offered=lifted.offered(record, lifted.desk.bot))

    assert (check.lift, check.lift_sha256) == (None, None)
    assert check.reasons[0].startswith("lift_invalid:")


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"repository": "someone/else"}, "lift_foreign"),
        ({"tombstone_id": "0" * 64}, "lift_names_no_tombstone"),
        ({"instruction_sha256": "0" * 64}, "lift_names_no_tombstone"),
        ({"document_id": "regjeringen-999"}, "lift_names_no_tombstone"),
    ],
)
def test_a_lift_that_does_not_name_this_tombstone_does_not_hold(
    lifted: Lifted, changes: dict[str, Any], reason: str
) -> None:
    check = lifted.check(lifted.lift(**changes))

    assert check.lift is None
    assert reason in check.reasons


def test_an_expired_lift_does_not_hold(lifted: Lifted) -> None:
    record = lifted.lift()
    after = SIGNED + timedelta(days=1)

    assert "lift_expired" in lifted.check(record, at=after).reasons


def test_a_lift_against_no_register_does_not_hold(lifted: Lifted) -> None:
    assert lifted.check(lifted.lift(), register=None).reasons == ("lift_names_no_tombstone",)


def test_a_lift_holds_at_most_seven_days() -> None:
    fields: dict[str, Any] = {
        "repository": REPOSITORY,
        "document_id": "regjeringen-1",
        "tombstone_id": "a" * 64,
        "instruction_sha256": "b" * 64,
        "reason": "basis_resolved",
        "signer_principal": "owner",
        "signed_at": SIGNED,
    }
    with pytest.raises(ValidationError, match="seven days"):
        TombstoneLift(**fields, valid_until=SIGNED + timedelta(days=7, seconds=1))
    with pytest.raises(ValidationError, match="after it is signed"):
        TombstoneLift(**fields, valid_until=SIGNED)


def test_lift_validity_boundaries_and_digest(lifted: Lifted) -> None:
    from hashlib import sha256  # noqa: PLC0415

    record = lifted.lift(valid_until=SIGNED + timedelta(days=7))
    at_signing = lifted.check(record, at=SIGNED)
    before_expiry = lifted.check(record, at=SIGNED + timedelta(days=7, microseconds=-1))
    at_expiry = lifted.check(record, at=SIGNED + timedelta(days=7))

    assert at_signing.lift is not None
    assert at_signing.lift_sha256 == sha256(record).hexdigest()
    assert before_expiry.lift is not None
    assert at_expiry == LiftCheck(None, None, ("lift_expired",))


def test_lift_signed_after_check_time_does_not_hold(lifted: Lifted) -> None:
    check = lifted.check(lifted.lift(), at=SIGNED - timedelta(microseconds=1))

    assert (check.lift, check.lift_sha256) == (None, None)
    assert check.reasons[0].startswith("lift_invalid:")


def test_lift_signature_does_not_authenticate_changed_bytes(lifted: Lifted) -> None:
    original = lifted.lift()
    changed = lifted.lift(reason="basis_resolved")
    signature = lifted.offered(original).signature

    check = lifted.check(changed, offered=SignedRecord(changed, signature))

    assert (check.lift, check.lift_sha256) == (None, None)
    assert check.reasons[0].startswith("lift_invalid:")
