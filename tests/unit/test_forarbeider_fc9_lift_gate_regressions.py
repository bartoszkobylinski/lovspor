"""Release gate regressions for published and carried tombstone lifts."""

from hashlib import sha256

import pytest
from pydantic import ValidationError

from lovspor.forarbeider.publication_models import TransactionContent, counts_of
from lovspor.forarbeider.withdrawal_lift import lift_path, lift_signature_path
from tests.unit.test_forarbeider_fc9_tombstone_lift import Lifted
from tests.unit.test_forarbeider_fc9_tombstone_lift_gate import _offered, _prepare
from tests.unit.test_forarbeider_fc9_tombstone_lift_gate import lifted as lifted  # noqa: PLC0414
from tests.unit.test_forarbeider_publication_prepare import halt_codes


def test_published_lift_without_lifting_context_still_blocks(lifted: Lifted) -> None:
    record = lifted.lift()
    offered = _offered(lifted, record)
    digest = sha256(record).hexdigest()
    lifted.desk.commit(
        {lift_path(digest): record, lift_signature_path(digest): offered.signature or b""},
        (),
        "lift",
    )
    bench = lifted.desk.bench
    bench.rows.pop(2, None)

    outcome = bench.prepare(bench.request())

    assert outcome.transaction is None
    assert "prepare:withdrawn_material" in halt_codes(outcome)


def test_invalid_published_lift_halts_preparation(lifted: Lifted) -> None:
    record = lifted.lift()
    digest = sha256(record).hexdigest()
    lifted.desk.commit({lift_path(digest): record}, (), "unsigned lift")

    outcome = _prepare(lifted)

    assert outcome.transaction is None
    assert halt_codes(outcome) == {"prepare:base_tree_inconsistent"}


def test_different_lift_of_published_tombstone_is_repeated(lifted: Lifted) -> None:
    record = lifted.lift()
    published = _offered(lifted, record)
    digest = sha256(record).hexdigest()
    lifted.desk.commit(
        {lift_path(digest): record, lift_signature_path(digest): published.signature or b""},
        (),
        "lift",
    )

    outcome = _prepare(lifted, _offered(lifted, lifted.lift(reason="basis_resolved")))

    assert outcome.transaction is None
    assert halt_codes(outcome) == {"prepare:lift_repeated"}


@pytest.mark.parametrize("missing_role", ["tombstone_lift", "tombstone_lift_signature"])
def test_transaction_rejects_unpaired_lift(lifted: Lifted, missing_role: str) -> None:
    outcome = _prepare(lifted, _offered(lifted, lifted.lift()))
    assert outcome.transaction is not None, halt_codes(outcome)
    content = outcome.transaction.content
    files = tuple(item for item in content.files if item.role != missing_role)
    data = content.model_dump() | {
        "files": files,
        "counts": counts_of(files, len(content.documents)),
    }

    with pytest.raises(ValidationError, match="each carried lift with its signature"):
        TransactionContent.model_validate(data)
