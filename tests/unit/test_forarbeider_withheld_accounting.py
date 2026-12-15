"""M14 slice 1: the owner's ``account_withheld`` closes a withheld reservation (#738).

The rig publishes from one workspace and recovers from another anchored
identity, whose receipt is ``published_authorization_unknown``: the
reservation is withheld and that workspace's latch is set. The owner's signed
instruction may then close the reservation with a v2 ``consume``. These tests
hold the four facts apart: the receipt (what happened), its classification
(authorization, never relabelled), the ledger (budget) and the latch (further
publication), which accounting never clears.
"""

from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import control_plane_anchor, publication_attempts, publication_ledger
from lovspor.forarbeider.control_plane_anchor import verify, workspace_scope
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_trust import CONTROL_NAMESPACE, POLICY_NAMESPACE
from lovspor.forarbeider.publication_execute import Simulation, execute
from lovspor.forarbeider.publication_ledger import BudgetLedger
from lovspor.forarbeider.publication_receipts import chain as receipt_chain
from lovspor.forarbeider.publication_remote_recovery import recover
from lovspor.forarbeider.publication_sandbox import SimulatedCrash, SimulatedGitHub
from lovspor.forarbeider.publication_stop_resume import resume
from lovspor.forarbeider.publication_withheld import account_withheld
from lovspor.forarbeider.publication_withheld_models import WithheldAccounting
from lovspor.forarbeider.release_ledger import LedgerRequest, verify_ledger
from lovspor.forarbeider.release_ledger_models import ConsumeOperation, entry_from_json
from lovspor.forarbeider.release_limits import LimitsRequest, verify_limits
from tests.unit.forarbeider_authorization_support import new_key
from tests.unit.forarbeider_execution_support import (
    APP,
    NOW,
    Rig,
    _root,
    batch_usage,
    identified_workspace,
    ledger_bytes,
    ledger_query,
    make_rig,
)
from tests.unit.forarbeider_release_control_support import OWNER, control, signed_by

#: AR7c-6: these tests need a send; the pre-mutation recheck is the gate file's subject.
pytestmark = [
    pytest.mark.filterwarnings("ignore::DeprecationWarning"),
    pytest.mark.usefixtures("pre_mutation_recheck_passes"),
]

LATER = NOW + timedelta(minutes=1)


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return make_rig(tmp_path / "a", "A")


def endpoint(rig: Rig) -> SimulatedGitHub:
    return SimulatedGitHub(head_oid=rig.base, identity=APP, now=NOW)


def sim(github: SimulatedGitHub, at: datetime = NOW) -> Simulation:
    return Simulation(clock=lambda: at, transport=github)


def withheld(rig: Rig) -> tuple[Path, SimulatedGitHub]:
    """Published from the rig's workspace, recovered from another identity: withheld."""
    github = endpoint(rig)
    assert execute(rig.request(), sim(github)).status == "published"
    elsewhere = identified_workspace(rig, "elsewhere")
    outcome = recover(rig.request(workspace=elsewhere), sim(github))
    assert outcome.classification == "published_authorization_unknown"
    assert outcome.settlement is not None and outcome.settlement.status == "withheld"
    return elsewhere, github


def receipt_of(workspace: Path) -> tuple[Any, bytes]:
    [(receipt, raw)] = receipt_chain(workspace)
    return receipt, raw


def reservation_bytes(rig: Rig) -> bytes:
    return next(
        raw
        for raw in ledger_bytes(rig)
        if (entry := entry_from_json(raw)).operation == "reserve"
        and entry.release_id == rig.transaction.transaction_id
    )


def instruction(rig: Rig, workspace: Path, **changes: Any) -> WithheldAccounting:
    """The owner's accounting of the rig's withheld publication, naming what is on record."""
    receipt, raw = receipt_of(workspace)
    repository = rig.inputs.settings.repository
    content = rig.transaction.content
    fields: dict[str, Any] = {
        "instruction_id": "synthetic-withheld-1",
        "repository": repository,
        "ledger_id": rig.ledger.ledger_id,
        "transaction_id": rig.transaction.transaction_id,
        "batch_id": content.batch_id,
        "path": content.publication.path,
        "base_commit": content.publication.base_commit,
        "reservation_sha256": sha256(reservation_bytes(rig)).hexdigest(),
        "ledger_head_sha256": sha256(ledger_bytes(rig)[-1]).hexdigest(),
        "receipt_sha256": sha256(raw).hexdigest(),
        "receipt_classification": receipt.classification,
        "commit": receipt.commit,
        "workspace_scope": workspace_scope(
            workspace, repository, rig.anchoring(workspace=workspace)
        ),
        "reason": "synthetic: the owner accounts a publication whose authorization is unknown",
        "signer_principal": OWNER,
        "signed_at": NOW - timedelta(minutes=1),
        "valid_until": NOW + timedelta(hours=1),
    }
    return WithheldAccounting.model_validate(fields | changes)


def signed(
    rig: Rig, record: Any, key: Any = None, namespace: str = CONTROL_NAMESPACE
) -> SignedRecord:
    return signed_by(record, key or rig.owner, namespace)


def account(rig: Rig, workspace: Path, offered: SignedRecord, **request: Any) -> Any:
    return account_withheld(rig.request(workspace=workspace, **request), offered, LATER)


def refused(action: Any) -> str:
    with pytest.raises(ForarbeiderRefusedError) as raised:
        action()
    detail = raised.value.detail
    assert detail.startswith("withheld:"), detail
    return detail


def operations(rig: Rig) -> list[str]:
    return [entry_from_json(raw).operation for raw in ledger_bytes(rig)]


def ledger_status(rig: Rig) -> str:
    return verify(ledger_query(rig), rig.anchoring(workspace=rig.ledger.root)).status


def unchanged(rig: Rig, before: tuple[bytes, ...]) -> None:
    assert ledger_bytes(rig) == before
    assert ledger_status(rig) == "verified"


# --- the accounting itself -----------------------------------------------------------------------


def test_one_signed_instruction_consumes_a_withheld_publication(rig: Rig) -> None:
    elsewhere, _ = withheld(rig)
    receipt_before = receipt_of(elsewhere)
    offered = signed(rig, instruction(rig, elsewhere))

    outcome = account(rig, elsewhere, offered)

    assert outcome.status == "consumed"
    assert operations(rig) == ["reserve", "consume"]
    assert ledger_status(rig) == "verified"
    assert publication_ledger.outstanding(ledger_bytes(rig), None) == ()
    entry = outcome.entry
    assert entry.basis == "owner_exception"
    assert entry.instruction_sha256 == sha256(offered.record).hexdigest()
    assert entry.receipt_sha256 == sha256(receipt_before[1]).hexdigest()
    assert entry.receipt_classification == "published_authorization_unknown"
    assert entry.amounts == batch_usage(rig.transaction)
    # A: the receipt and B: its classification are exactly as they were.
    assert receipt_of(elsewhere) == receipt_before


def test_verify_ledger_reports_consumed_usage_apart_from_settled(rig: Rig) -> None:
    elsewhere, _ = withheld(rig)
    account(rig, elsewhere, signed(rig, instruction(rig, elsewhere)))
    limits = verify_limits(
        LimitsRequest(rig.inputs.policy.policy, rig.inputs.limits, LATER), rig.root
    )

    found = verify_ledger(
        LedgerRequest(ledger_bytes(rig), limits, NOW.date(), rig.transaction.transaction_id)
    )

    assert found.status == "verified", found.reasons
    assert found.release_state == "consumed"
    assert found.consumed == batch_usage(rig.transaction)
    assert found.committed is not None and found.committed.commits == 0
    assert found.reserved is not None and found.reserved.commits == 0


def resume_refusal(rig: Rig, workspace: Path) -> str:
    """What an owner RESUME of ``workspace``'s latch is refused with, now."""
    initial = rig.inputs.control[0]
    record = control(
        "resume",
        2,
        initial,
        resumes_control_sha256=None,
        signed_at=LATER,
        valid_until=LATER + timedelta(hours=1),
    )
    owner_resume = signed_by(record, rig.owner, CONTROL_NAMESPACE)
    inputs = rig.inputs._replace(control=(initial, owner_resume))
    with pytest.raises(ForarbeiderRefusedError) as raised:
        resume(rig.request(inputs=inputs, workspace=workspace), LATER + timedelta(minutes=1))
    return raised.value.detail


def test_accounting_never_clears_the_latch_or_changes_what_resume_refuses(rig: Rig) -> None:
    """D: the latch stays set, and RESUME refuses exactly as it did before the consume."""
    elsewhere, _ = withheld(rig)
    before = resume_refusal(rig, elsewhere)
    latch_before = publication_attempts.latch_events(elsewhere)

    account(rig, elsewhere, signed(rig, instruction(rig, elsewhere)))

    assert before.startswith("unresolved:")
    assert resume_refusal(rig, elsewhere) == before
    assert publication_attempts.latched(elsewhere)
    assert publication_attempts.latch_events(elsewhere) == latch_before


def test_the_ledger_record_path_refuses_a_consume(rig: Rig) -> None:
    elsewhere, _ = withheld(rig)
    before = ledger_bytes(rig)
    entry = entry_from_json(reservation_bytes(rig))
    receipt, raw = receipt_of(elsewhere)
    operation = ConsumeOperation(
        ledger_id=entry.ledger_id,
        day=entry.day,
        release_id=entry.release_id,
        batch_id=entry.batch_id,
        amounts=entry.amounts,
        recorded_at=LATER,
        commit=receipt.commit,
        receipt_sha256=sha256(raw).hexdigest(),
        receipt_classification="published_authorization_unknown",
        instruction_sha256="e" * 64,
    )
    limits = verify_limits(
        LimitsRequest(rig.inputs.policy.policy, rig.inputs.limits, LATER), rig.root
    )

    with pytest.raises(ForarbeiderRefusedError) as raised:
        publication_ledger.record(
            rig.ledger, operation, limits, (rig.anchoring(), rig.inputs.settings.repository)
        )

    assert raised.value.detail == "ledger:consume_needs_owner_instruction"
    unchanged(rig, before)


# --- duplicates and replays ---------------------------------------------------------------------


def test_the_same_instruction_again_is_already_consumed(rig: Rig) -> None:
    elsewhere, _ = withheld(rig)
    offered = signed(rig, instruction(rig, elsewhere))
    account(rig, elsewhere, offered)
    before = ledger_bytes(rig)

    again = account(rig, elsewhere, offered)

    assert again.status == "already_consumed"
    unchanged(rig, before)


def test_a_second_instruction_for_a_consumed_reservation_is_refused(rig: Rig) -> None:
    elsewhere, _ = withheld(rig)
    first = instruction(rig, elsewhere)
    account(rig, elsewhere, signed(rig, first))
    before = ledger_bytes(rig)
    second = first.model_copy(
        update={
            "instruction_id": "synthetic-withheld-2",
            "ledger_head_sha256": sha256(before[-1]).hexdigest(),
        }
    )

    detail = refused(lambda: account(rig, elsewhere, signed(rig, second)))

    assert "already_consumed_by_another_instruction" in detail
    unchanged(rig, before)


# --- the instruction -----------------------------------------------------------------------------


def test_a_forged_instruction_is_refused(rig: Rig) -> None:
    elsewhere, _ = withheld(rig)
    good = signed(rig, instruction(rig, elsewhere))
    other = instruction(rig, elsewhere, reason="synthetic: a different reason")
    forged = SignedRecord(signed(rig, other).record, good.signature)
    before = ledger_bytes(rig)

    assert "instruction:" in refused(lambda: account(rig, elsewhere, forged))
    unchanged(rig, before)


@pytest.mark.parametrize("signer", ["bot", "stranger", "unlisted"])
def test_an_instruction_the_owner_did_not_sign_is_refused(
    rig: Rig, tmp_path: Path, signer: str
) -> None:
    elsewhere, _ = withheld(rig)
    keys = {"bot": rig.bot, "stranger": rig.stranger, "unlisted": new_key(tmp_path, "unlisted")}
    offered = signed(rig, instruction(rig, elsewhere), key=keys[signer])
    before = ledger_bytes(rig)

    assert "instruction:" in refused(lambda: account(rig, elsewhere, offered))
    unchanged(rig, before)


def test_an_instruction_under_another_namespace_is_refused(rig: Rig) -> None:
    elsewhere, _ = withheld(rig)
    offered = signed(rig, instruction(rig, elsewhere), namespace=POLICY_NAMESPACE)
    before = ledger_bytes(rig)

    assert "instruction:" in refused(lambda: account(rig, elsewhere, offered))
    unchanged(rig, before)


def test_an_instruction_under_a_revoked_owner_key_is_refused(rig: Rig) -> None:
    elsewhere, _ = withheld(rig)
    offered = signed(rig, instruction(rig, elsewhere))
    revoked = _root(rig.tmp / "revoked-root", rig.owner, rig.bot, rig.witness_key, (rig.owner,))
    before = ledger_bytes(rig)

    refused(lambda: account(rig, elsewhere, offered, root=revoked))
    unchanged(rig, before)


def test_an_expired_instruction_is_refused(rig: Rig) -> None:
    elsewhere, _ = withheld(rig)
    offered = signed(rig, instruction(rig, elsewhere, valid_until=NOW))
    before = ledger_bytes(rig)

    assert "instruction:" in refused(lambda: account(rig, elsewhere, offered))
    unchanged(rig, before)


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"repository": "someone/else"}, "instruction_repository_mismatch"),
        ({"ledger_id": "another-ledger"}, "instruction_ledger_id_mismatch"),
        ({"transaction_id": "f" * 64}, "instruction_transaction_id_mismatch"),
        ({"batch_id": "batch-" + "f" * 56}, "instruction_batch_id_mismatch"),
        ({"base_commit": "f" * 40}, "instruction_base_commit_mismatch"),
        ({"workspace_scope": "workspace:" + "f" * 64}, "instruction_workspace_scope_mismatch"),
    ],
)
def test_an_instruction_bound_elsewhere_is_refused(
    rig: Rig, change: dict[str, Any], code: str
) -> None:
    elsewhere, _ = withheld(rig)
    offered = signed(rig, instruction(rig, elsewhere, **change))
    before = ledger_bytes(rig)

    assert code in refused(lambda: account(rig, elsewhere, offered))
    unchanged(rig, before)


# --- the receipt and the reservation -------------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"receipt_sha256": "f" * 64}, "receipt_not_in_anchored_chain"),
        ({"receipt_classification": "published_unauthorized"}, "instruction_classification"),
        ({"commit": "f" * 40}, "instruction_commit_mismatch"),
        ({"reservation_sha256": "f" * 64}, "instruction_reservation_mismatch"),
        ({"ledger_head_sha256": "f" * 64}, "instruction_stale:ledger_head"),
    ],
)
def test_a_wrong_receipt_or_reservation_is_refused(
    rig: Rig, change: dict[str, Any], code: str
) -> None:
    elsewhere, _ = withheld(rig)
    offered = signed(rig, instruction(rig, elsewhere, **change))
    before = ledger_bytes(rig)

    assert code in refused(lambda: account(rig, elsewhere, offered))
    unchanged(rig, before)


def test_an_authorized_publication_is_settled_never_consumed(rig: Rig) -> None:
    github = endpoint(rig)
    assert execute(rig.request(), sim(github)).status == "published"
    assert recover(rig.request(ledger=None), sim(github)).classification == "published_authorized"
    receipt, _ = receipt_of(rig.workspace)
    record = instruction(
        rig,
        rig.workspace,
        receipt_classification="published_authorization_unknown",
    )
    before = ledger_bytes(rig)

    detail = refused(lambda: account(rig, rig.workspace, signed(rig, record)))

    assert "instruction_classification" in detail or "receipt_authorized" in detail
    assert receipt.classification == "published_authorized"
    unchanged(rig, before)


def test_an_unknown_publication_without_a_receipt_is_refused(rig: Rig) -> None:
    elsewhere, _ = withheld(rig)
    bare = identified_workspace(rig, "bare")
    offered = signed(rig, instruction(rig, elsewhere))
    record = WithheldAccounting.model_validate_json(offered.record).model_copy(
        update={
            "workspace_scope": workspace_scope(
                bare, rig.inputs.settings.repository, rig.anchoring(workspace=bare)
            )
        }
    )
    before = ledger_bytes(rig)

    detail = refused(lambda: account(rig, bare, signed(rig, record)))

    assert "receipt_not_in_anchored_chain" in detail
    unchanged(rig, before)


def test_a_rolled_back_receipt_chain_is_refused(rig: Rig) -> None:
    elsewhere, _ = withheld(rig)
    offered = signed(rig, instruction(rig, elsewhere))
    for item in (elsewhere / "receipts").rglob("*.json"):
        item.unlink()
    before = ledger_bytes(rig)

    assert "anchor:recovery_receipts" in refused(lambda: account(rig, elsewhere, offered))
    unchanged(rig, before)


def test_a_substituted_ledger_is_refused(rig: Rig) -> None:
    elsewhere, _ = withheld(rig)
    offered = signed(rig, instruction(rig, elsewhere))
    copy = BudgetLedger(rig.tmp / "copied-ledgers", rig.ledger.ledger_id, rig.ledger.witness)
    (copy.root / copy.ledger_id).mkdir(parents=True)
    for index, raw in enumerate(ledger_bytes(rig), start=1):
        (copy.root / copy.ledger_id / f"{index:06d}.json").write_bytes(raw)
    (copy.root / copy.ledger_id / "000002.json").write_bytes(b"{}")

    refused(lambda: account(rig, elsewhere, offered, ledger=copy))
    assert operations(rig) == ["reserve"]


# --- crash and retry -----------------------------------------------------------------------------


def test_a_crash_before_the_anchor_is_completed_by_the_same_instruction(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    elsewhere, _ = withheld(rig)
    offered = signed(rig, instruction(rig, elsewhere))

    def crash(*_: Any, **__: Any) -> Any:
        raise SimulatedCrash

    with monkeypatch.context() as patched:
        patched.setattr(publication_ledger, "anchor_pending", crash)
        with pytest.raises(SimulatedCrash):
            account(rig, elsewhere, offered)
    assert operations(rig) == ["reserve", "consume"]
    assert ledger_status(rig) == "pending_anchor"

    outcome = account(rig, elsewhere, offered)

    assert outcome.status == "consumed"
    assert operations(rig) == ["reserve", "consume"]
    assert ledger_status(rig) == "verified"


def test_a_crash_leaves_no_other_instruction_able_to_complete_it(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    elsewhere, _ = withheld(rig)
    first = instruction(rig, elsewhere)

    def crash(*_: Any, **__: Any) -> Any:
        raise SimulatedCrash

    with monkeypatch.context() as patched:
        patched.setattr(publication_ledger, "anchor_pending", crash)
        with pytest.raises(SimulatedCrash):
            account(rig, elsewhere, signed(rig, first))
    other = first.model_copy(update={"instruction_id": "synthetic-withheld-2"})

    detail = refused(lambda: account(rig, elsewhere, signed(rig, other)))

    assert "already_consumed_by_another_instruction" in detail
    assert ledger_status(rig) == "pending_anchor"
    assert control_plane_anchor  # the anchor module stays the one write path


def test_a_retry_after_expiry_fails_closed_and_leaves_the_consume_pending(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    elsewhere, _ = withheld(rig)
    offered = signed(rig, instruction(rig, elsewhere))

    def crash(*_: Any, **__: Any) -> Any:
        raise SimulatedCrash

    with monkeypatch.context() as patched:
        patched.setattr(publication_ledger, "anchor_pending", crash)
        with pytest.raises(SimulatedCrash):
            account(rig, elsewhere, offered)

    late = NOW + timedelta(hours=2)

    detail = refused(lambda: account_withheld(rig.request(workspace=elsewhere), offered, late))

    # A pending entry's time is not authenticated: the instruction is judged now.
    assert "instruction:expired" in detail
    assert operations(rig) == ["reserve", "consume"]
    assert ledger_status(rig) == "pending_anchor"
