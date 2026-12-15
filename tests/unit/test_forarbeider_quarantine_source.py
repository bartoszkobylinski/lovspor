"""AR5 gate and AR7b-2: a valid but foreign quarantine chain never governs a publication (#1037).

Two quarantine chains, Q1 and Q2, both canonical and anchored on the same
witness under the same repository and trust root. Q1 is the publication's and
quarantines a document of the batch; Q2 is anchored independently, under
another ledger id, and quarantines nothing.

Repository, domain and policy cannot tell the two chains apart (an empty chain
names no policy), and the AR5 witness anchors either. Until AR7b-2 the
caller's source decided, at planning, preparation, authorization and the send
(#1037, reproduced against ``0490f73c``). AR7b-2 decides it instead: the chain
must be the one the engine-selected witness log includes at its pinned
checkpoint (:mod:`~lovspor.forarbeider.publication_source`). Production never
sends through either: it has no adapter.

The legitimate configurations (one workspace; a second workspace sharing the
ledger, on its own witness or on the same one) are pinned on both paths: the
publication's own chain governs every one of them.
"""

import shutil
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import publication_anchors, publication_ledger
from lovspor.forarbeider.control_plane_witness import OfflineAnchorWitness
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_trust import (
    ANCHOR_NAMESPACE,
    CHECKPOINT_NAMESPACE,
    LOG_NAMESPACE,
)
from lovspor.forarbeider.publication_execute import Production, execute
from lovspor.forarbeider.publication_quarantine import (
    WitnessedSource,
    Witnessing,
    prepare_witnessed,
)
from lovspor.forarbeider.publication_remote_recovery import recover
from lovspor.forarbeider.publication_source import plan_selected, prepare_selected
from lovspor.forarbeider.quarantine_succession import (
    QuarantineStore,
    SuccessionRequest,
    append_successor,
    initialize_quarantine,
    policies_of,
    read_quarantine,
)
from lovspor.forarbeider.quarantine_succession_models import document_sha256
from lovspor.forarbeider.release_quarantine import EMPTY_LEDGER, merge
from lovspor.forarbeider.release_quarantine_run import ExceptionMaterial
from tests.unit.forarbeider_authorization_support import BOT_NAMESPACES, signer_line
from tests.unit.forarbeider_authorization_support import trust_root as make_root
from tests.unit.forarbeider_execution_support import NOW, KeySigner, Rig, make_rig
from tests.unit.forarbeider_quarantine_support import OWNER_QUARANTINE
from tests.unit.forarbeider_release_control_support import BOT, CHECKED_AT, OWNER, policy_bytes
from tests.unit.forarbeider_source_support import logged, make_source_log
from tests.unit.test_forarbeider_quarantine_integration import (
    anchored,
    batch_finding,
    bootstrapped,
    chain,
    chain_keys,
    chain_witness,
    environment_of,
    plan,
    planner,
    preparation_of,
    quarantined_two,
    reasons_of,
    remote_unchanged,
    request_of,
    source_of,
)
from tests.unit.test_forarbeider_quarantine_succession import REPOSITORY, WITNESS
from tests.unit.test_forarbeider_quarantine_succession import Rig as ChainRig
from tests.unit.test_forarbeider_release_quarantine import render_failure

#: AR7c-6: these tests need a send; the pre-mutation recheck is the gate file's subject.
pytestmark = pytest.mark.usefixtures("pre_mutation_recheck_passes")

__all__ = ["chain", "chain_keys", "chain_witness", "planner"]

FOREIGN_ID = "synthetic-quarantine-foreign"


def foreign(root: Path, repository: str, authority: Any) -> WitnessedSource:
    """Q2: another chain, anchored empty on the same witness under the same root."""
    store = QuarantineStore(root / "foreign-quarantine", FOREIGN_ID)
    assert initialize_quarantine(store, repository, authority).status == "verified"
    return WitnessedSource(store, (policy_bytes(),))


def authority_of(chosen: Rig) -> Any:
    """Where the publication's chain is anchored: the ledger's witness (AR5d-3)."""
    authority = publication_anchors.attempts_authority_of(chosen.request())
    assert authority is not None
    return authority


def foreign_of(chosen: Rig) -> WitnessedSource:
    return foreign(chosen.tmp, chosen.inputs.settings.repository, authority_of(chosen))


def blocked(chosen: Rig, log: bool = True) -> None:
    """Q1, the publication's own chain, quarantines a document X of the batch."""
    assert chosen.quarantine is not None
    wanted = SuccessionRequest(
        repository=chosen.inputs.settings.repository,
        expected_predecessor_sha256=document_sha256(EMPTY_LEDGER),
        successor=merge(EMPTY_LEDGER, [batch_finding(chosen)], NOW),
        exceptions=ExceptionMaterial(),
        policy=None,
        at=NOW,
    )
    outcome = append_successor(chosen.quarantine.store, wanted, authority_of(chosen))
    assert outcome.status == "appended"
    if log:  # the writer logs it in the selected log
        assert chosen.log_source().status == "logged"


# --- the legitimate configurations, paths A and B -----------------------------------------------

CONFIGURATIONS = ["one_workspace", "shared_ledger_own_witness", "shared_ledger_one_witness"]


@pytest.fixture(params=[(c, p) for c in CONFIGURATIONS for p in ("A", "B")], ids=str)
def publisher(request: pytest.FixtureRequest, tmp_path: Path) -> Rig:
    configuration, path = request.param
    first = make_rig(tmp_path / "first", path)
    if configuration == "one_workspace":
        return first
    one_witness = configuration == "shared_ledger_one_witness"
    shared = make_rig(tmp_path / "shared", path, share=first, one_witness=one_witness)
    environment, _ = environment_of(first)
    assert execute(first.request(), environment).status == "published"
    assert recover(first.request(), environment).settlement.status == "settled"
    assert publication_ledger.reserve(shared.request(), NOW).status == "appended"
    return shared


def test_the_publications_own_empty_chain_reaches_the_send(publisher: Rig) -> None:
    environment, _ = environment_of(publisher)

    outcome = execute(publisher.request(), environment)

    assert outcome.status == "published"
    assert reasons_of(outcome, "ar5_quarantine_anchor") == ()


def test_a_document_the_publications_own_chain_quarantines_is_never_sent(publisher: Rig) -> None:
    blocked(publisher)
    environment, github = environment_of(publisher)

    outcome = execute(publisher.request(), environment)

    assert outcome.status == "denied"
    assert reasons_of(outcome, "ar5_quarantine_anchor") == ("quarantine_not_the_anchored_head",)
    assert remote_unchanged(publisher, github)


def test_a_publication_with_no_chain_is_never_sent(publisher: Rig) -> None:
    environment, github = environment_of(publisher)

    outcome = execute(publisher.request(quarantine=None), environment)

    assert outcome.status == "denied"
    assert reasons_of(outcome, "ar5_quarantine_anchor") == ("quarantine_source_missing",)
    assert remote_unchanged(publisher, github)


def test_a_foreign_chain_that_quarantines_nothing_never_sends(publisher: Rig) -> None:
    blocked(publisher)
    substitute = foreign_of(publisher)
    environment, github = environment_of(publisher)

    outcome = execute(publisher.request(quarantine=substitute), environment)

    assert outcome.status == "denied"
    assert reasons_of(outcome, "ar5_quarantine_anchor") == ()  # AR5 verifies Q2 completely
    assert reasons_of(outcome, "ar7_quarantine_source") == ("quarantine_ledger_not_the_bootstraps",)
    assert remote_unchanged(publisher, github)


def test_production_never_sends_through_a_foreign_chain(publisher: Rig) -> None:
    """The open #1037 substitution is simulation-only: production has no adapter to send through."""
    blocked(publisher)
    substitute = foreign_of(publisher)
    _, github = environment_of(publisher)

    outcome = execute(publisher.request(quarantine=substitute), Production())

    assert outcome.status == "denied"
    assert reasons_of(outcome, "ar5_quarantine_anchor") == (
        "quarantine_anchor_production_witness_ar7_pending",
    )
    assert reasons_of(outcome, "ar7_quarantine_source") == (
        "quarantine_source_production_ar7_pending",
    )
    assert remote_unchanged(publisher, github)


# --- preparation, paths A and B ------------------------------------------------------------------


@pytest.fixture(params=["A", "B"])
def sender(request: pytest.FixtureRequest, tmp_path: Path) -> Rig:
    return make_rig(tmp_path / request.param.lower(), request.param)


def test_a_batch_is_never_prepared_from_a_foreign_chain(sender: Rig) -> None:
    blocked(sender)
    substitute = foreign_of(sender)
    repository = sender.inputs.settings.repository
    witnessing = Witnessing(substitute, authority_of(sender), repository, NOW)
    work = sender.tmp / "work-again"
    work.mkdir(mode=0o700)

    with pytest.raises(ForarbeiderRefusedError) as raised:
        prepare_selected(
            preparation_of(sender), witnessing, sender.source_log, (sender.source, work)
        )

    assert raised.value.detail == "quarantine_source:quarantine_ledger_not_the_bootstraps"
    assert list(work.iterdir()) == []


def test_the_raw_ar5_preparation_still_trusts_its_caller(sender: Rig) -> None:
    """Kept for independent AR4a/AR5 use, and no publication authority: what it prepares from
    a foreign chain is denied at authorization and at the send (``ar7_quarantine_source``)."""
    blocked(sender)
    substitute = foreign_of(sender)
    repository = sender.inputs.settings.repository
    witnessing = Witnessing(substitute, authority_of(sender), repository, NOW)
    work = sender.tmp / "work-raw"
    work.mkdir(mode=0o700)

    prepared = prepare_witnessed(preparation_of(sender), witnessing, sender.source, work)
    environment, github = environment_of(sender)
    outcome = execute(sender.request(quarantine=substitute), environment)

    assert prepared.status == "halted"  # past the AR5 quarantine claim; no rows to prepare
    assert outcome.status == "denied"
    assert reasons_of(outcome, "ar7_quarantine_source") == ("quarantine_ledger_not_the_bootstraps",)
    assert remote_unchanged(sender, github)


# --- planning ------------------------------------------------------------------------------------


def selected_planning(chain: ChainRig) -> tuple[Any, Any]:
    """The chain's engine-selected source log, under a root holding the log and checkpoint keys."""
    lines = [
        signer_line(OWNER, chain.keys.owner, f"{OWNER_QUARANTINE},{LOG_NAMESPACE}"),
        signer_line(BOT, chain.keys.bot, BOT_NAMESPACES),
        signer_line(WITNESS, chain.witness_key, f"{ANCHOR_NAMESPACE},{CHECKPOINT_NAMESPACE}"),
    ]
    root = make_root(chain.tmp / "selected-root", lines, ())
    authority = chain.authority(root=root)
    keys = (chain.keys.owner, chain.witness_key)
    source_log = make_source_log(chain.tmp, root, keys, REPOSITORY, ledger_id=chain.store.ledger_id)
    return authority, source_log


def test_a_foreign_chain_never_plans_what_the_publications_chain_quarantines(
    chain: ChainRig, planner: Any
) -> None:
    store, rows = planner
    quarantined_two(chain, store, rows)
    authority, source_log = selected_planning(chain)
    held = (REPOSITORY, authority)
    assert logged(source_log, chain.witness_key, source_of(chain), held).status == "logged"
    substitute = foreign(chain.tmp, REPOSITORY, chain.authority())

    own = plan_selected(request_of(store), source_of(chain), held, source_log)
    with pytest.raises(ForarbeiderRefusedError) as raised:
        plan_selected(request_of(store), substitute, held, source_log)

    assert own.status == "planned"
    assert raised.value.detail == "quarantine_source:quarantine_ledger_not_the_bootstraps"


# --- why a binding of identifiers alone would be a sham guard (#1037) ----------------------------


def test_a_chain_id_alone_never_identifies_the_source(chain: ChainRig, planner: Any) -> None:
    """The same ledger id, witness key and root on another store verify with other content.

    So an owner-signed binding that names only the ledger and quarantine ids
    could be satisfied by a second store under the publication's own ids. The
    binding needs one designated anchor authority (the bootstrap contract in
    §9.9, #1037) before any guard is built on it.
    """
    store, rows = planner
    quarantined_two(chain, store, rows)
    directory = chain.tmp / "another-witness-store"
    directory.mkdir(mode=0o700)
    another = chain.authority(
        witness=OfflineAnchorWitness(directory, KeySigner(WITNESS, chain.witness_key))
    )
    same_id = QuarantineStore(chain.tmp / "quarantine-again", chain.store.ledger_id)
    assert initialize_quarantine(same_id, REPOSITORY, another).status == "verified"
    policies = policies_of(policy_bytes())

    own = read_quarantine(chain.store, REPOSITORY, chain.authority(), policies)
    other = read_quarantine(same_id, REPOSITORY, another, policies)

    assert same_id.ledger_id == chain.store.ledger_id
    assert len(own.ledger.records) == 1
    assert other.ledger.records == ()


def test_a_witness_and_store_rolled_back_together_read_the_old_head_as_verified(
    chain: ChainRig, planner: Any
) -> None:
    """The offline witness cannot prove it was not rolled back (AR5a); no independent pin exists.

    Whoever holds both directories restores an older copy, and the newer
    quarantine disappears with nothing to refuse it. The binding authority
    needs a pin independent of the request and of the store, which AR5 has
    not got: the missing AR7 contract in §9.9 (#1037).
    """
    store, rows = planner
    bootstrapped(chain)
    witness_dir, chain_dir = chain.tmp / "witness", chain.store.root
    kept = chain.tmp / "kept"
    shutil.copytree(witness_dir, kept / "witness")
    shutil.copytree(chain_dir, kept / "quarantine")
    anchored(chain, plan(chain, store, reported=(render_failure(rows, 2),)), CHECKED_AT)
    policies = policies_of(policy_bytes())
    assert len(read_quarantine(chain.store, REPOSITORY, chain.authority(), policies).ledger.records)

    for live, copy in ((witness_dir, kept / "witness"), (chain_dir, kept / "quarantine")):
        shutil.rmtree(live)
        shutil.copytree(copy, live)

    rolled_back = read_quarantine(chain.store, REPOSITORY, chain.authority(), policies)
    assert rolled_back.ledger.records == ()
