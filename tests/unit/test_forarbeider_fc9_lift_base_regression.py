"""Regression cases for live validation of published tombstone lifts."""

from datetime import timedelta
from hashlib import sha256
from pathlib import Path

import pytest

from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_trust import POLICY_NAMESPACE
from lovspor.forarbeider.withdrawal_lift import lift_path, lift_signature_path, read_lifts
from tests.unit.forarbeider_authorization_support import sign as ssh_sign
from tests.unit.forarbeider_authorization_support import signer_line, trust_root
from tests.unit.forarbeider_release_control_support import CHECKED_AT
from tests.unit.test_forarbeider_fc9_tombstone_lift import Lifted
from tests.unit.test_forarbeider_fc9_withdrawal_v2 import Desk
from tests.unit.test_forarbeider_publication_prepare import Bench


@pytest.fixture
def lifted(tmp_path: Path) -> Lifted:
    bench = Bench(tmp_path)
    bench.add(1)
    bench.add(2)
    return Lifted(Desk(tmp_path, bench))


def _files(lifted: Lifted, record: bytes) -> dict[str, bytes]:
    digest = sha256(record).hexdigest()
    return {
        lift_path(digest): record,
        lift_signature_path(digest): ssh_sign(lifted.desk.owner, record),
    }


def test_published_lift_stops_when_signing_key_expires(lifted: Lifted, tmp_path: Path) -> None:
    owner = lifted.desk.owner
    root = trust_root(
        tmp_path / "expiry",
        [signer_line("owner", owner, POLICY_NAMESPACE, ("20260101000000Z", "20261114120000Z"))],
    )
    record = lifted.lift()
    files = _files(lifted, record)

    assert read_lifts(files, lifted.register, root, CHECKED_AT - timedelta(seconds=1)) == {
        lifted.tombstone.tombstone_id: sha256(record).hexdigest()
    }
    with pytest.raises(ForarbeiderRefusedError, match="lift_invalid:.*:lift_signature"):
        read_lifts(files, lifted.register, root, CHECKED_AT)


@pytest.mark.parametrize(
    ("changes", "register_present", "reason"),
    [
        ({"repository": "someone/else"}, True, "lift_foreign"),
        ({"document_id": "regjeringen-999"}, True, "lift_names_no_tombstone"),
        ({"instruction_sha256": "0" * 64}, True, "lift_names_no_tombstone"),
        ({}, False, "lift_names_no_tombstone"),
    ],
)
def test_published_lift_must_belong_to_repository_and_register(
    lifted: Lifted, changes: dict[str, str], register_present: bool, reason: str
) -> None:
    files = _files(lifted, lifted.lift(**changes))
    register = lifted.register if register_present else None

    with pytest.raises(ForarbeiderRefusedError, match=f"lift_invalid:.*:{reason}"):
        read_lifts(files, register, lifted.desk.root, CHECKED_AT)


def test_signed_noncanonical_published_lift_refuses_base(lifted: Lifted) -> None:
    record = lifted.lift() + b" "

    with pytest.raises(ForarbeiderRefusedError, match="lift_invalid:.*:lift_signature"):
        read_lifts(_files(lifted, record), lifted.register, lifted.desk.root, CHECKED_AT)
