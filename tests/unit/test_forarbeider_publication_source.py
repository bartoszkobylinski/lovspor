"""AR7b-2: a publication's quarantine source is the engine-selected log's (#738, #1037).

Every chain is a real AR5d-4 chain anchored by a real ``ssh-keygen`` witness;
every source log is a real AR7a log whose owner-signed bootstrap the simulated
engine build selects, with a real bare Git authority; every send is a real
simulated send (path A) or a real push to a disposable bare remote (path B).
Nothing a verifier judges is mocked. A crash is injected by failing one write.

Q1 is the publication's own chain: it quarantines a document X of the batch,
and that record is logged in the selected log, as the writer does. Each attack
offers a validly signed substitute and must be denied with nothing sent.
"""

import shutil
from pathlib import Path
from typing import Any

import pytest

from lovspor import git_checkpoint
from lovspor.forarbeider import (
    publication_attempts,
    publication_execute,
    publication_source,
    witness_checkpoint,
)
from lovspor.forarbeider.control_plane_anchor import AnchorAuthority
from lovspor.forarbeider.control_plane_witness import OfflineAnchorWitness
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.publication_authorize import (
    authorize,
)
from lovspor.forarbeider.publication_execute import (
    Production,
    execute,
    publish_authorized,
)
from lovspor.forarbeider.publication_quarantine import WitnessedSource
from lovspor.forarbeider.publication_remote_recovery import recover
from lovspor.forarbeider.publication_source import (
    EVIDENCE_FOLDER,
    SourceClaim,
    bind_source,
    sealed_binding,
    source_authority,
)
from lovspor.forarbeider.publication_source_models import (
    SOURCE_PURPOSE,
    PublicationSourceBinding,
    SourceEntry,
    entry_sha256,
    root_over,
    source_entries,
)
from lovspor.forarbeider.quarantine_succession import (
    QuarantineStore,
    SuccessionRequest,
    append_successor,
)
from lovspor.forarbeider.quarantine_succession_models import document_sha256
from lovspor.forarbeider.release_quarantine import EMPTY_LEDGER, merge
from lovspor.forarbeider.release_quarantine_run import ExceptionMaterial
from lovspor.forarbeider.witness_checkpoint import CheckpointStore, Witnessing
from lovspor.forarbeider.witness_checkpoint_models import (
    LogBootstrap,
    LogBootstrapV2,
    log_id_of,
    parse_bootstrap,
)
from lovspor.forarbeider.witness_log_registry import require_selected
from tests.unit.forarbeider_execution_support import (
    NOW,
    WITNESS,
    KeySigner,
    Rig,
    _root,
    make_rig,
)
from tests.unit.forarbeider_release_control_support import policy_bytes
from tests.unit.forarbeider_source_support import (
    engine_selects,
    source_bootstrap,
    trusted,
)
from tests.unit.test_forarbeider_quarantine_integration import (
    batch_finding,
    environment_of,
    reasons_of,
    remote_unchanged,
)
from tests.unit.test_forarbeider_quarantine_source import authority_of, blocked, foreign_of

#: AR7c-6: these tests need a send; the pre-mutation recheck is the gate file's subject.
pytestmark = pytest.mark.usefixtures("pre_mutation_recheck_passes")

SOURCE = "ar7_quarantine_source"


@pytest.fixture(params=["A", "B"])
def rig(request: pytest.FixtureRequest, tmp_path: Path) -> Rig:
    return make_rig(tmp_path / request.param.lower(), request.param)


def guarded(chosen: Rig) -> None:
    """Q1 quarantines X, and the writer logs that record in the selected log."""
    blocked(chosen)


def denied(chosen: Rig, reason: str, **changes: Any) -> Any:
    environment, github = environment_of(chosen)
    outcome = execute(chosen.request(**changes), environment)
    assert outcome.status == "denied"
    assert reasons_of(outcome, SOURCE) == (reason,)
    assert remote_unchanged(chosen, github)
    return outcome


def junk(chosen: Rig) -> None:
    """The witness key holder advances the source log past the chain, outside the writer."""
    assert chosen.source_log is not None
    signer = KeySigner(WITNESS, chosen.witness_key)
    witness_checkpoint.advance(chosen.source_log, signer, "e" * 64)


def another_log(chosen: Rig, name: str, **fields: str) -> Witnessing:
    """A second log the owner genuinely approved, by default for the same repository and purpose."""
    repository = fields.get("repository", chosen.inputs.settings.repository)
    purpose = fields.get("purpose", SOURCE_PURPOSE)
    approved = source_bootstrap(chosen.tmp, repository, chosen.witness_key, name, purpose)
    store = chosen.tmp / f"{name}-store"
    store.mkdir(mode=0o700)
    found = Witnessing(trusted(approved, chosen.owner, chosen.root), CheckpointStore(store), NOW)
    signer = KeySigner(WITNESS, chosen.witness_key)
    assert witness_checkpoint.bootstrap(found, signer).status == "bootstrapped"
    return found


def _bootstrap(witnessing: Witnessing) -> LogBootstrap | LogBootstrapV2:
    return parse_bootstrap(witnessing.log.bootstrap)


def authorized(chosen: Rig, environment: Any) -> Any:
    """The engine's own authorization of the next attempt, without sending it."""
    request = chosen.request()
    step = publication_execute._step(request)
    evidence = authorize(publication_execute._context(request, environment, step))
    assert evidence.decision == "simulation_only", evidence.denied_by
    return evidence


def refused(call: Any) -> ForarbeiderRefusedError:
    with pytest.raises(ForarbeiderRefusedError) as raised:
        call()
    return raised.value


# --- the selected source publishes, bound exactly -------------------------------------------------


def test_the_selected_source_publishes_and_the_evidence_binds_it(rig: Rig) -> None:
    environment, _ = environment_of(rig)

    outcome = execute(rig.request(), environment)

    assert outcome.status == "published"
    assert reasons_of(outcome, SOURCE) == ()
    binding = outcome.evidence.quarantine_source
    assert binding is not None and rig.source_log is not None and rig.quarantine is not None
    selected = require_selected(rig.source_log)
    assert (binding.log_id, binding.checkpoint_sequence) == (selected.log_id, 1)
    assert binding.registry_sha256 == selected.registry_sha256
    assert binding.quarantine_ledger_id == rig.quarantine.store.ledger_id
    assert (binding.quarantine_sequence, binding.quarantine_head_sha256) == (0, None)
    assert binding.transaction_id == rig.transaction.transaction_id
    assert binding.plan_id == rig.transaction.content.plan_id
    assert binding.trust_root_sha256 == rig.root.sha256


def test_a_logged_quarantine_record_still_governs_the_send(rig: Rig) -> None:
    guarded(rig)
    environment, github = environment_of(rig)

    outcome = execute(rig.request(), environment)

    assert outcome.status == "denied"
    assert reasons_of(outcome, "ar5_quarantine_anchor") == ("quarantine_not_the_anchored_head",)
    assert reasons_of(outcome, SOURCE) == ("quarantine_not_the_bound_source",)
    assert remote_unchanged(rig, github)


def test_the_inclusion_proof_is_the_root_over_every_record_in_order(rig: Rig) -> None:
    guarded(rig)
    assert rig.source_log is not None and rig.quarantine is not None
    selected = require_selected(rig.source_log)
    from lovspor.forarbeider import publication_ledger  # noqa: PLC0415
    from lovspor.forarbeider.publication_ledger import BudgetLedger  # noqa: PLC0415

    store = rig.quarantine.store
    records = publication_ledger.entries(BudgetLedger(store.root, store.ledger_id))
    entries = source_entries(rig.inputs.settings.repository, store.ledger_id, records)

    assert len(entries) == selected.checkpoint.sequence == 2
    assert root_over(selected.log_id, entries) == selected.checkpoint.root_sha256
    assert root_over(selected.log_id, entries[::-1]) != selected.checkpoint.root_sha256
    assert root_over(selected.log_id, entries[:1]) == selected.history[1].root_sha256


# --- substitution: another chain, another store, another log ----------------------------------


def test_q2_under_another_ledger_id_never_sends(rig: Rig) -> None:
    """AR7b-3: the selected bootstrap names Q1's ledger; Q2's id is refused before any root."""
    guarded(rig)
    denied(rig, "quarantine_ledger_not_the_bootstraps", quarantine=foreign_of(rig))


def test_a_caller_switched_witness_fork_never_sends(rig: Rig) -> None:
    """A copy of the witness store and chain from before X, with the publication's own ids."""
    assert rig.quarantine is not None
    fork = rig.tmp / "fork"
    shutil.copytree(rig.tmp / "witness", fork / "witness")
    shutil.copytree(rig.quarantine.store.root, fork / "quarantine")
    guarded(rig)
    switched = OfflineAnchorWitness(fork / "witness", KeySigner(WITNESS, rig.witness_key))
    chain = QuarantineStore(fork / "quarantine", rig.quarantine.store.ledger_id)

    denied(
        rig,
        "quarantine_source_behind_log",
        anchoring=rig.anchoring(witness=switched),
        quarantine=WitnessedSource(chain, (policy_bytes(),)),
    )


def test_a_witness_and_chain_rolled_back_together_never_send(rig: Rig) -> None:
    kept = rig.tmp / "kept"
    assert rig.quarantine is not None
    chain = rig.quarantine.store.root
    shutil.copytree(rig.tmp / "witness", kept / "witness")
    shutil.copytree(chain, kept / "quarantine")
    guarded(rig)
    for live, copy in ((rig.tmp / "witness", kept / "witness"), (chain, kept / "quarantine")):
        shutil.rmtree(live)
        shutil.copytree(copy, live)

    outcome = denied(rig, "quarantine_source_behind_log")

    assert reasons_of(outcome, "ar5_quarantine_anchor") == ()


def test_another_owner_approved_log_never_sends(rig: Rig) -> None:
    other = another_log(rig, "other")

    denied(rig, "log_selection_log_not_selected", source_log=other)


def test_no_source_log_never_sends(rig: Rig) -> None:
    denied(rig, "source_log_missing", source_log=None)


def test_a_build_without_the_mapping_never_sends(rig: Rig) -> None:
    engine_selects(rig.tmp / "unmapped-engine", rig.root)

    denied(rig, "log_selection_log_unregistered")


def test_a_caller_created_trust_root_never_sends(rig: Rig) -> None:
    """The same keys under a root the engine did not pin: the log is judged under it."""
    assert rig.source_log is not None
    other = _root(rig.tmp / "caller-root", rig.owner, rig.bot, rig.witness_key, (rig.stranger,))
    log = rig.source_log.log._replace(root=other)

    denied(
        rig,
        "log_selection_trust_root_not_engine_pinned",
        source_log=rig.source_log._replace(log=log),
    )


def test_a_source_log_on_another_root_than_the_requests_never_sends(rig: Rig) -> None:
    """The engine pins the log's root; the request runs under another one."""
    other = _root(rig.tmp / "request-root", rig.owner, rig.bot, rig.witness_key, (rig.stranger,))
    assert rig.source_log is not None
    engine_selects(
        rig.tmp / "other-root-engine",
        other,
        (rig.inputs.settings.repository, SOURCE_PURPOSE, log_id_of(_bootstrap(rig.source_log))),
    )
    log = rig.source_log.log._replace(root=other)

    denied(rig, "source_trust_root_not_the_requests", source_log=rig.source_log._replace(log=log))


def test_a_log_selected_for_another_purpose_never_sends(rig: Rig) -> None:
    other = another_log(rig, "elsewhere")
    repository = rig.inputs.settings.repository
    engine_selects(
        rig.tmp / "purpose-engine",
        rig.root,
        (repository, "quarantine_succession", log_id_of(_bootstrap(other))),
    )

    denied(rig, "log_selection_log_unregistered", source_log=other)


def test_a_record_not_logged_yet_never_sends(rig: Rig) -> None:
    blocked(rig, log=False)

    denied(rig, "quarantine_source_unlogged")


def test_a_stale_source_checkpoint_never_sends(rig: Rig) -> None:
    """The source log's witness store rolled back: the authority's pin is ahead of it."""
    assert rig.source_log is not None
    kept = rig.tmp / "source-store-kept"
    shutil.copytree(rig.source_log.store.location, kept)
    guarded(rig)
    shutil.rmtree(rig.source_log.store.location)
    shutil.copytree(kept, rig.source_log.store.location)

    denied(rig, "log_selection_log_not_current")


def test_a_log_ahead_of_the_chain_never_sends(rig: Rig) -> None:
    junk(rig)

    denied(rig, "quarantine_source_behind_log")


# --- after authorization: the final check binds again ------------------------------------------


def test_a_checkpoint_advanced_after_authorization_refuses_the_send(rig: Rig) -> None:
    environment, github = environment_of(rig)
    evidence = authorized(rig, environment)
    junk(rig)

    error = refused(lambda: publish_authorized(evidence, rig.request(), environment))

    assert error.detail == "authorization_stale:quarantine_source:quarantine_source_behind_log"
    assert remote_unchanged(rig, github)


def test_a_source_switched_after_authorization_refuses_the_send(rig: Rig) -> None:
    environment, github = environment_of(rig)
    evidence = authorized(rig, environment)
    other = another_log(rig, "switched")

    error = refused(
        lambda: publish_authorized(evidence, rig.request(source_log=other), environment)
    )

    assert error.detail == "authorization_stale:quarantine_source:log_selection_log_not_selected"
    assert remote_unchanged(rig, github)


def test_evidence_without_a_sealed_binding_is_never_spent(rig: Rig) -> None:
    environment, github = environment_of(rig)
    evidence = authorized(rig, environment)
    stripped = evidence.model_copy(update={"quarantine_source": None})

    assert evidence.quarantine_source is not None
    error = refused(lambda: publish_authorized(stripped, rig.request(), environment))
    assert error.detail in {
        "authorization_not_authentic",
        "authorization_stale:quarantine_source:no_binding_sealed",
    }
    assert remote_unchanged(rig, github)


def test_the_final_check_binds_again_just_before_the_send(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The log moves after ``prepared_to_send`` is recorded: nothing is sent."""
    real = publication_execute._prepared

    def racing(*args: Any) -> None:
        real(*args)
        junk(rig)

    monkeypatch.setattr(publication_execute, "_prepared", racing)
    environment, github = environment_of(rig)

    error = refused(lambda: execute(rig.request(), environment))

    assert error.detail == "authorization_stale:quarantine_source:quarantine_source_behind_log"
    assert remote_unchanged(rig, github)


def test_no_source_record_is_logged_while_a_send_holds_the_chain(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = publication_execute._send
    seen: list[str] = []

    def racing(*args: Any) -> Any:
        seen.append(str(refused(rig.log_source)))
        return real(*args)

    monkeypatch.setattr(publication_execute, "_send", racing)
    environment, _ = environment_of(rig)

    assert execute(rig.request(), environment).status == "published"
    assert len(seen) == 1 and "corpus_locked" in seen[0], seen


def test_evidence_of_another_transaction_is_never_spent(tmp_path: Path) -> None:
    first = make_rig(tmp_path / "first", "A")
    environment, github = environment_of(first)
    evidence = authorized(first, environment)
    second = make_rig(tmp_path / "second", "A", share=first)

    error = refused(lambda: publish_authorized(evidence, second.request(), environment))

    assert error.detail == "authorization_not_this_attempt"
    assert remote_unchanged(first, github)


def test_production_has_no_source_check() -> None:
    from lovspor.forarbeider.publication_execution_models import (  # noqa: PLC0415
        WAIVABLE_IN_SIMULATION,
    )

    assert SOURCE not in WAIVABLE_IN_SIMULATION


def test_production_never_sends_and_names_the_missing_source_check(rig: Rig) -> None:
    outcome = execute(rig.request(), Production())

    assert outcome.status == "denied"
    assert reasons_of(outcome, SOURCE) == ("quarantine_source_production_ar7_pending",)


# --- the writer: crash, retry, rotation ----------------------------------------------------------


def test_a_crash_between_store_and_pin_is_completed_by_the_next_writer(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocked(rig, log=False)
    real = git_checkpoint.advance

    def crash(*args: Any, **kwargs: Any) -> Any:
        raise OSError("crash before the pin moved")

    monkeypatch.setattr(git_checkpoint, "advance", crash)
    with pytest.raises(OSError):
        rig.log_source()
    monkeypatch.setattr(git_checkpoint, "advance", real)
    assert rig.source_log is not None
    assert witness_checkpoint.current(rig.source_log).status == "pending_advance"
    denied(rig, "log_selection_log_not_current")

    assert rig.log_source().status == "logged"
    assert rig.log_source().status == "already_logged"
    assert require_selected(rig.source_log).checkpoint.sequence == 2


def test_the_writer_never_logs_onto_a_log_that_is_not_the_chains(rig: Rig) -> None:
    junk(rig)
    blocked(rig, log=False)

    error = refused(rig.log_source)

    assert error.detail == "quarantine_source:source_log_not_the_chains"


def test_the_writer_never_logs_into_an_unselected_log(rig: Rig) -> None:
    other = another_log(rig, "unselected")

    error = refused(lambda: rig.log_source(witnessing=other))

    assert error.detail == "quarantine_source:log_selection_log_not_selected"


def test_rotation_selects_the_new_log_and_never_falls_back(rig: Rig) -> None:
    environment, _ = environment_of(rig)
    assert execute(rig.request(), environment).status == "published"
    recovered = recover(rig.request(), environment)
    assert recovered.source_authority == "verified"
    old = rig.source_log
    assert old is not None
    new = another_log(rig, "rotated")
    repository = rig.inputs.settings.repository
    engine_selects(
        rig.tmp / "rotated-engine",
        rig.root,
        (repository, SOURCE_PURPOSE, log_id_of(_bootstrap(new))),
    )

    assert refused(rig.log_source).detail == "quarantine_source:log_selection_log_not_selected"
    assert rig.log_source(witnessing=new).status == "logged"
    later = recover(rig.request(source_log=new), environment)
    assert (later.source_authority, later.source_reasons) == (
        "unknown",
        ("source_log_not_selected_now",),
    )
    assert later.receipt is not None and later.receipt.published


# --- recovery ------------------------------------------------------------------------------------


def _published(chosen: Rig) -> Any:
    environment, _ = environment_of(chosen)
    outcome = execute(chosen.request(), environment)
    assert outcome.status == "published"
    return outcome, environment


def test_recovery_verifies_the_published_source_against_the_selected_log(rig: Rig) -> None:
    outcome, environment = _published(rig)
    guarded(rig)

    recovered = recover(rig.request(), environment)

    assert recovered.receipt is not None and recovered.receipt.published
    assert recovered.source_authority == "verified"
    assert (
        sealed_binding(rig.workspace, outcome.evidence_sha256) == outcome.evidence.quarantine_source
    )


def test_recovery_without_the_sealed_evidence_is_unknown_and_stays_published(rig: Rig) -> None:
    outcome, environment = _published(rig)
    (rig.workspace / EVIDENCE_FOLDER / f"{outcome.evidence_sha256}.json").unlink()

    recovered = recover(rig.request(), environment)

    assert recovered.receipt is not None and recovered.receipt.published
    assert (recovered.source_authority, recovered.source_reasons) == (
        "unknown",
        ("source_binding_unavailable",),
    )


def test_recovery_never_takes_an_edited_evidence_file_on_its_word(rig: Rig) -> None:
    outcome, environment = _published(rig)
    path = rig.workspace / EVIDENCE_FOLDER / f"{outcome.evidence_sha256}.json"
    path.chmod(0o600)
    path.write_bytes(
        path.read_bytes().replace(b'"checkpoint_sequence": 1', b'"checkpoint_sequence": 1 ')
    )

    recovered = recover(rig.request(), environment)

    assert recovered.source_authority == "unknown"
    assert recovered.receipt is not None and recovered.receipt.published


def test_recovery_without_a_source_log_is_unknown(rig: Rig) -> None:
    _, environment = _published(rig)

    recovered = recover(rig.request(source_log=None), environment)

    assert (recovered.source_authority, recovered.source_reasons) == (
        "unknown",
        ("source_log_missing",),
    )
    assert recovered.receipt is not None and recovered.receipt.published


def test_recovery_of_a_rewritten_authority_is_conflicting_and_sets_the_latch(rig: Rig) -> None:
    """The authority's administrator rewrote the log: same log id, another history."""
    from lovspor.forarbeider import publication_attempts  # noqa: PLC0415
    from tests.unit.forarbeider_checkpoint_support import make_authority  # noqa: PLC0415

    _, environment = _published(rig)
    assert rig.source_log is not None
    approved = _bootstrap(rig.source_log)
    bare = Path(approved.authority.remote)
    shutil.rmtree(bare)
    make_authority(bare)
    store = rig.tmp / "rewritten-store"
    store.mkdir(mode=0o700)
    rewritten = rig.source_log._replace(store=CheckpointStore(store))
    signer = KeySigner(WITNESS, rig.witness_key)
    assert witness_checkpoint.bootstrap(rewritten, signer).status == "bootstrapped"
    witness_checkpoint.advance(rewritten, signer, "d" * 64)

    recovered = recover(rig.request(source_log=rewritten), environment)

    assert (recovered.source_authority, recovered.source_reasons) == (
        "conflicting",
        ("source_checkpoint_not_in_history",),
    )
    assert recovered.receipt is not None and recovered.receipt.published
    assert publication_attempts.latched(rig.workspace)


def test_a_binding_beyond_the_pin_or_naming_another_head_is_conflicting(rig: Rig) -> None:
    outcome, _ = _published(rig)
    binding: PublicationSourceBinding = outcome.evidence.quarantine_source
    beyond = binding.model_copy(update={"checkpoint_sequence": 5, "quarantine_sequence": 4})
    other_head = binding.model_copy(
        update={"quarantine_sequence": 1, "quarantine_head_sha256": "a" * 64}
    )

    assert source_authority(rig.source_log, binding) == ("verified", ())
    assert source_authority(rig.source_log, beyond) == (
        "conflicting",
        ("source_checkpoint_beyond_the_pin",),
    )
    assert source_authority(rig.source_log, other_head)[0] == "conflicting"


# --- entries -------------------------------------------------------------------------------------


def test_only_the_opening_entry_names_no_record() -> None:
    with pytest.raises(ValueError, match="opening"):
        SourceEntry(repository="o/r", quarantine_ledger_id="q", index=1, record_sha256=None)
    with pytest.raises(ValueError, match="opening"):
        SourceEntry(repository="o/r", quarantine_ledger_id="q", index=0, record_sha256="a" * 64)


def test_an_entry_binds_the_repository_the_ledger_and_the_position() -> None:
    base = {"repository": "o/r", "quarantine_ledger_id": "q", "index": 1, "record_sha256": "a" * 64}
    digests = {
        entry_sha256(SourceEntry(**(base | change)))
        for change in (
            {},
            {"repository": "o/s"},
            {"quarantine_ledger_id": "p"},
            {"index": 2},
            {"record_sha256": "b" * 64},
        )
    }
    assert len(digests) == 5


def test_bind_source_names_the_check_time_free_binding(rig: Rig) -> None:
    """Binding twice, at two times, gives the identical record: it binds state, not time."""
    assert rig.quarantine is not None
    claim = SourceClaim(
        rig.inputs.settings.repository,
        rig.root.sha256,
        (rig.inputs.quarantine.quarantine_sha256,),
    )
    held = (rig.quarantine, authority_of(rig))

    assert bind_source(rig.source_log, held, claim, NOW) == bind_source(
        rig.source_log, held, claim, NOW
    )


# --- after the sabotage run: each case one guard alone refuses -----------------------------------


def test_a_substitute_with_as_many_records_never_sends(rig: Rig) -> None:
    """A fork under Q1's own ledger id holds one other record: only the root tells it from Q1.

    The witness store and the chain are copied before X; the fork appends
    another finding and is anchored on the copied witness, so AR5 verifies it
    and its ledger id is the one the owner approved.
    """
    assert rig.quarantine is not None
    fork = rig.tmp / "same-id-fork"
    shutil.copytree(rig.tmp / "witness", fork / "witness")
    shutil.copytree(rig.quarantine.store.root, fork / "quarantine")
    guarded(rig)
    switched = OfflineAnchorWitness(fork / "witness", KeySigner(WITNESS, rig.witness_key))
    substitute = WitnessedSource(
        QuarantineStore(fork / "quarantine", rig.quarantine.store.ledger_id), (policy_bytes(),)
    )
    finding = batch_finding(rig).model_copy(update={"code": "parse_failed"})
    wanted = SuccessionRequest(
        repository=rig.inputs.settings.repository,
        expected_predecessor_sha256=document_sha256(EMPTY_LEDGER),
        successor=merge(EMPTY_LEDGER, [finding], NOW),
        exceptions=ExceptionMaterial(),
        policy=None,
        at=NOW,
    )
    on_fork = AnchorAuthority(switched, rig.root, NOW)
    assert append_successor(substitute.store, wanted, on_fork).status == "appended"

    denied(
        rig,
        "quarantine_source_not_the_logs",
        anchoring=rig.anchoring(witness=switched),
        quarantine=substitute,
    )


def test_a_log_the_registry_selects_for_another_purpose_never_sends(rig: Rig) -> None:
    other = another_log(rig, "succession", purpose="quarantine_succession")
    engine_selects(
        rig.tmp / "succession-engine",
        rig.root,
        (rig.inputs.settings.repository, "quarantine_succession", log_id_of(_bootstrap(other))),
    )

    denied(rig, "source_log_purpose_not_quarantine", source_log=other)


def test_a_log_the_registry_selects_for_another_repository_never_sends(rig: Rig) -> None:
    elsewhere = "bartoszkobylinski/another-repository"
    other = another_log(rig, "elsewhere-repo", repository=elsewhere)
    engine_selects(
        rig.tmp / "elsewhere-engine",
        rig.root,
        (elsewhere, SOURCE_PURPOSE, log_id_of(_bootstrap(other))),
    )

    denied(rig, "source_log_not_the_repositorys", source_log=other)


def test_a_record_appended_while_binding_is_refused(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A writer appends and logs between the AR5 read and the record read: never bound."""
    real = publication_source.witnessed_quarantine

    def racing(*args: Any) -> Any:
        found = real(*args)
        blocked(rig)
        return found

    monkeypatch.setattr(publication_source, "witnessed_quarantine", racing)
    claim = SourceClaim(
        rig.inputs.settings.repository,
        rig.root.sha256,
        (rig.inputs.quarantine.quarantine_sha256,),
    )

    error = refused(
        lambda: bind_source(rig.source_log, (rig.quarantine, authority_of(rig)), claim, NOW)
    )

    assert error.detail == "quarantine_source:quarantine_source_moved"


def test_a_registry_changed_after_authorization_refuses_the_send(rig: Rig) -> None:
    """Same log, same checkpoint, same chain; another reviewed registry: the binding changed."""
    environment, github = environment_of(rig)
    evidence = authorized(rig, environment)
    assert rig.source_log is not None
    engine_selects(
        rig.tmp / "grown-engine",
        rig.root,
        (rig.inputs.settings.repository, SOURCE_PURPOSE, log_id_of(_bootstrap(rig.source_log))),
        ("bartoszkobylinski/another-repository", SOURCE_PURPOSE, "f" * 64),
    )

    error = refused(lambda: publish_authorized(evidence, rig.request(), environment))

    assert error.detail == "authorization_stale:quarantine_source:binding_changed"
    assert remote_unchanged(rig, github)


def test_a_stale_source_refuses_before_prepared_to_send_is_recorded(rig: Rig) -> None:
    environment, _ = environment_of(rig)
    evidence = authorized(rig, environment)
    junk(rig)

    refused(lambda: publish_authorized(evidence, rig.request(), environment))

    states = [
        r.state for r in publication_attempts.records(rig.workspace, rig.transaction.transaction_id)
    ]
    assert "prepared_to_send" not in states


def test_recovery_reads_the_evidence_of_the_published_attempt_only(rig: Rig) -> None:
    """A denied attempt first, then the publication: recovery still verifies the published one."""
    environment, _ = environment_of(rig)
    assert execute(rig.request(source_log=None), environment).status == "denied"
    assert execute(rig.request(), environment).status == "published"

    recovered = recover(rig.request(), environment)

    assert recovered.source_authority == "verified"
