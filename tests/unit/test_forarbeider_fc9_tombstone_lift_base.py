"""FC9 slice 3c-2b-i (#738): published tombstone lifts in the base tree.

A lift and its owner signature are publication files. The base tree reads
them (``publication_stage.base_files``) and :func:`read_lifts` holds each one
as of its own ``signed_at``, or refuses the base. No release gate reads a lift
yet (3c-2b-ii).
"""

from datetime import timedelta
from hashlib import sha256
from pathlib import Path

import pytest

from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_trust import POLICY_NAMESPACE
from lovspor.forarbeider.publication_models import role_of
from lovspor.forarbeider.publication_stage import base_files
from lovspor.forarbeider.withdrawal_lift import lift_path, lift_signature_path, read_lifts
from tests.unit.forarbeider_authorization_support import Key, signer_line, trust_root
from tests.unit.forarbeider_authorization_support import sign as ssh_sign
from tests.unit.forarbeider_release_control_support import CHECKED_AT
from tests.unit.test_forarbeider_fc9_tombstone_lift import Lifted
from tests.unit.test_forarbeider_fc9_withdrawal_v2 import SIGNED, Desk
from tests.unit.test_forarbeider_publication_prepare import Bench


@pytest.fixture
def lifted(tmp_path: Path) -> Lifted:
    bench = Bench(tmp_path)
    bench.add(1)
    bench.add(2)
    return Lifted(Desk(tmp_path, bench))


def _files(lifted: Lifted, record: bytes, key: Key | None = None) -> dict[str, bytes]:
    sha = sha256(record).hexdigest()
    signature = ssh_sign(key or lifted.desk.owner, record)
    return {lift_path(sha): record, lift_signature_path(sha): signature}


def _published(lifted: Lifted, files: dict[str, bytes]) -> dict[str, bytes]:
    lifted.desk.commit(files, (), "lift")
    return base_files(lifted.desk.bench.source, None)


def _refusal(detail: str) -> pytest.RaisesExc[ForarbeiderRefusedError]:
    return pytest.raises(ForarbeiderRefusedError, match=f"withdrawal_refused: {detail}")


def test_a_lift_and_its_signature_are_publication_files() -> None:
    sha = "a" * 64
    assert role_of(lift_path(sha)) == "tombstone_lift"
    assert role_of(lift_signature_path(sha)) == "tombstone_lift_signature"
    assert role_of("withdrawals/lifts/other.txt") is None


def test_a_published_lift_is_read_from_the_base_tree(lifted: Lifted) -> None:
    record = lifted.lift()
    files = _files(lifted, record)

    base = _published(lifted, files)

    assert {path: base[path] for path in files} == files
    found = read_lifts(base, lifted.register, lifted.desk.root, CHECKED_AT)
    assert found == {lifted.tombstone.tombstone_id: sha256(record).hexdigest()}


def test_a_published_lift_whose_key_was_revoked_since_refuses_the_base(
    lifted: Lifted, tmp_path: Path
) -> None:
    owner = lifted.desk.owner
    revoked = trust_root(
        tmp_path / "revoked", [signer_line("owner", owner, POLICY_NAMESPACE)], (owner,)
    )
    base = _published(lifted, _files(lifted, lifted.lift()))

    with _refusal("lift_invalid:.*:lift_signature"):
        read_lifts(base, lifted.register, revoked, CHECKED_AT)


def test_a_published_lift_holds_after_its_validity_ended(lifted: Lifted) -> None:
    record = lifted.lift(valid_until=SIGNED + timedelta(minutes=1))

    base = _published(lifted, _files(lifted, record))

    assert lifted.tombstone.tombstone_id in read_lifts(
        base, lifted.register, lifted.desk.root, CHECKED_AT
    )


def test_a_base_without_lifts_lifts_nothing(lifted: Lifted) -> None:
    assert read_lifts(lifted.desk.base, lifted.register, lifted.desk.root, CHECKED_AT) == {}


def test_a_lift_another_key_signed_refuses_the_base(lifted: Lifted) -> None:
    files = _files(lifted, lifted.lift(), lifted.desk.bot)

    with _refusal("lift_invalid:.*:lift_signature"):
        read_lifts(_published(lifted, files), lifted.register, lifted.desk.root, CHECKED_AT)


def test_a_lift_naming_no_tombstone_refuses_the_base(lifted: Lifted) -> None:
    files = _files(lifted, lifted.lift(tombstone_id="0" * 64))

    with _refusal("lift_invalid:.*:lift_names_no_tombstone"):
        read_lifts(_published(lifted, files), lifted.register, lifted.desk.root, CHECKED_AT)


def test_a_lift_without_its_signature_refuses_the_base(lifted: Lifted) -> None:
    record = lifted.lift()
    files = {lift_path(sha256(record).hexdigest()): record}

    with _refusal("lift_invalid:.*:lift_signature_missing"):
        read_lifts(_published(lifted, files), lifted.register, lifted.desk.root, CHECKED_AT)


def test_a_lift_under_another_name_refuses_the_base(lifted: Lifted) -> None:
    record = lifted.lift()
    sha = "b" * 64
    files = {lift_path(sha): record, lift_signature_path(sha): ssh_sign(lifted.desk.owner, record)}

    with _refusal("lift_invalid:.*:lift_digest_mismatch"):
        read_lifts(_published(lifted, files), lifted.register, lifted.desk.root, CHECKED_AT)


def test_a_signature_without_its_lift_refuses_the_base(lifted: Lifted) -> None:
    files = {lift_signature_path("c" * 64): b"signature\n"}

    with _refusal("lift_orphan_signature"):
        read_lifts(_published(lifted, files), lifted.register, lifted.desk.root, CHECKED_AT)


def test_two_lifts_of_one_tombstone_refuse_the_base(lifted: Lifted) -> None:
    first = lifted.lift()
    second = lifted.lift(reason="basis_resolved")
    files = _files(lifted, first) | _files(lifted, second)

    with _refusal("lift_repeated"):
        read_lifts(_published(lifted, files), lifted.register, lifted.desk.root, CHECKED_AT)


def test_a_symlinked_lift_folder_is_refused(lifted: Lifted, tmp_path: Path) -> None:
    source = lifted.desk.bench.source
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (source / "withdrawals" / "lifts").symlink_to(elsewhere)

    with pytest.raises(ForarbeiderRefusedError, match="unsafe_output_path"):
        base_files(source, None)
