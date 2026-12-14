"""FC9 slice 3c-2b-ii (#738): a lift re-admits withdrawn material to a release.

Owner decision 2026-12-11: a tombstone stops halting a release
(``prepare:withdrawn_material``) only for the owner's lift, either already
published in the base tree or offered to this preparation and carried by it.
"""

import base64
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.publication_path_a import payload_of
from lovspor.forarbeider.release_lifts import Lifting
from lovspor.forarbeider.withdrawal_lift import lift_path, lift_signature_path
from tests.unit.forarbeider_authorization_support import Key
from tests.unit.forarbeider_authorization_support import sign as ssh_sign
from tests.unit.forarbeider_execution_support import settings_for
from tests.unit.forarbeider_release_control_support import CHECKED_AT
from tests.unit.test_forarbeider_fc9_tombstone_lift import Lifted
from tests.unit.test_forarbeider_fc9_withdrawal_v2 import SIGNED, Desk
from tests.unit.test_forarbeider_publication_prepare import Bench, files_of, halt_codes


@pytest.fixture
def lifted(tmp_path: Path) -> Lifted:
    bench = Bench(tmp_path)
    bench.add(1)
    bench.add(2)
    return Lifted(Desk(tmp_path, bench))


def _offered(lifted: Lifted, record: bytes, key: Key | None = None) -> SignedRecord:
    return SignedRecord(record, ssh_sign(key or lifted.desk.owner, record))


def _prepare(lifted: Lifted, *offered: SignedRecord, **changes: Any) -> Any:
    lifting = Lifting(lifted.desk.root, changes.pop("at", CHECKED_AT), offered)
    bench = lifted.desk.bench
    bench.rows.pop(2, None)  # version 2 stays published; only the withdrawn version 1 returns
    return bench.prepare(bench.request(lifting=lifting, **changes))


def test_without_a_lift_the_withdrawn_version_still_halts(lifted: Lifted) -> None:
    outcome = _prepare(lifted)

    assert outcome.transaction is None
    assert "prepare:withdrawn_material" in halt_codes(outcome)


def test_the_owners_offered_lift_readmits_the_version_and_is_carried(lifted: Lifted) -> None:
    record = lifted.lift()
    offered = _offered(lifted, record)

    outcome = _prepare(lifted, offered)

    assert outcome.transaction is not None, halt_codes(outcome)
    sha = sha256(record).hexdigest()
    files = {item.path: item for item in outcome.transaction.content.files}
    assert files[lift_path(sha)].role == "tombstone_lift"
    assert files[lift_path(sha)].sha256 == sha
    assert files[lift_signature_path(sha)].role == "tombstone_lift_signature"
    assert files[lift_signature_path(sha)].sha256 == sha256(offered.signature or b"").hexdigest()
    assert files[lift_path(sha)].previous_sha256 is None


def test_a_published_lift_readmits_the_version_without_being_carried_again(
    lifted: Lifted,
) -> None:
    record = lifted.lift()
    offered = _offered(lifted, record)
    sha = sha256(record).hexdigest()
    lifted.desk.commit(
        {lift_path(sha): record, lift_signature_path(sha): offered.signature or b""}, (), "lift"
    )

    outcome = _prepare(lifted)

    assert outcome.transaction is not None, halt_codes(outcome)
    paths = {item.path for item in outcome.transaction.content.files}
    assert lift_path(sha) not in paths


def test_a_lift_another_key_signed_halts(lifted: Lifted) -> None:
    outcome = _prepare(lifted, _offered(lifted, lifted.lift(), lifted.desk.bot))

    assert halt_codes(outcome) == {"prepare:lift_invalid"}


def test_an_expired_lift_halts(lifted: Lifted) -> None:
    record = lifted.lift(valid_until=SIGNED + timedelta(minutes=1))

    outcome = _prepare(lifted, _offered(lifted, record))

    assert halt_codes(outcome) == {"prepare:lift_invalid"}


def test_a_lift_offered_twice_halts(lifted: Lifted) -> None:
    first = _offered(lifted, lifted.lift())
    second = _offered(lifted, lifted.lift(reason="basis_resolved"))

    outcome = _prepare(lifted, first, second)

    assert halt_codes(outcome) == {"prepare:lift_repeated"}


def test_a_lift_already_published_cannot_be_offered_again(lifted: Lifted) -> None:
    record = lifted.lift()
    offered = _offered(lifted, record)
    sha = sha256(record).hexdigest()
    lifted.desk.commit(
        {lift_path(sha): record, lift_signature_path(sha): offered.signature or b""}, (), "lift"
    )

    assert halt_codes(_prepare(lifted, offered)) == {"prepare:lift_repeated"}


def test_a_lift_the_release_does_not_need_halts(lifted: Lifted) -> None:
    bench = lifted.desk.bench
    bench.rows.pop(1)
    bench.add(2, "<p>Ny tekst i kapittel 2.</p>")
    lifting = Lifting(lifted.desk.root, CHECKED_AT, (_offered(lifted, lifted.lift()),))

    outcome = bench.prepare(bench.request(lifting=lifting))

    assert halt_codes(outcome) == {"prepare:lift_unused"}


def test_path_a_sends_the_carried_lift_with_the_release(lifted: Lifted) -> None:
    record = lifted.lift()
    offered = _offered(lifted, record)
    outcome = _prepare(lifted, offered)
    assert outcome.transaction is not None, halt_codes(outcome)

    payload = payload_of(outcome.transaction, files_of(outcome), settings_for("A"), b"sig\n")

    added = {
        item["path"]: base64.b64decode(item["contents"])
        for item in payload["variables"]["input"]["fileChanges"]["additions"]
    }
    sha = sha256(record).hexdigest()
    assert added[lift_path(sha)] == record
    assert added[lift_signature_path(sha)] == offered.signature
