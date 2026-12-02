"""AR7b-3: which quarantine ledger a selected source log speaks for is the owner's choice (#1056).

On the AR7b-2 build the ledger a source log speaks for is fixed by its opening
entry, ``SourceEntry(repository, quarantine_ledger_id, index=0)``, and that
entry is signed by the witness key alone. The holder of that key can open the
selected log for any chain it likes, and the gate then binds publications to
that chain.

Two real AR5d-4 chains live under one repository and the purpose
``publication_quarantine``: Q1, the publication's own (``synthetic-quarantine``),
and Q2 (``synthetic-quarantine-foreign``), anchored on the same witness under
the same root. Both are genuine. Every log is a real AR7a log: the owner signs
its bootstrap and the witness its checkpoints with real ``ssh-keygen`` keys,
and its authority is a real bare Git repository. Every send is a real simulated
send (path A) or a real push to a disposable bare remote (path B).
"""

import json
import multiprocessing
import threading
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from lovspor import git_checkpoint
from lovspor.forarbeider import publication_ledger, witness_checkpoint, witness_log_registry
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.models import JSON_LAYOUT
from lovspor.forarbeider.policy_trust import LOG_NAMESPACE
from lovspor.forarbeider.publication_execute import execute
from lovspor.forarbeider.publication_ledger import BudgetLedger
from lovspor.forarbeider.publication_remote_recovery import recover
from lovspor.forarbeider.publication_source import owner_ledger, source_authority
from lovspor.forarbeider.publication_source_models import (
    SOURCE_PURPOSE,
    SourceEntry,
    entry_sha256,
    root_over,
    source_entries,
)
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.witness_checkpoint import CheckpointStore, TrustedLog, Witnessing
from lovspor.forarbeider.witness_checkpoint_models import (
    AuthorityLocator,
    LogBootstrap,
    LogBootstrapV2,
    bootstrap_bytes,
    log_id_of,
    parse_bootstrap,
)
from lovspor.forarbeider.witness_log_registry import require_selected
from tests.unit.forarbeider_authorization_support import Key, sign
from tests.unit.forarbeider_execution_support import NOW, WITNESS, KeySigner, Rig, make_rig
from tests.unit.forarbeider_log_selection_support import (
    Build,
    install,
    registry_bytes,
    write_build,
)
from tests.unit.forarbeider_source_support import (
    engine_selects,
    source_bootstrap,
    v1_source_bootstrap,
)
from tests.unit.test_forarbeider_publication_source import (
    _bootstrap,
    another_log,
    denied,
    refused,
)
from tests.unit.test_forarbeider_quarantine_integration import environment_of
from tests.unit.test_forarbeider_quarantine_source import FOREIGN_ID, foreign_of

#: AR7c-6: these tests need a send; the pre-mutation recheck is the gate file's subject.
pytestmark = pytest.mark.usefixtures("pre_mutation_recheck_passes")

#: How AR7b-3 refuses a chain under a ledger id the selected bootstrap does not name.
NOT_THE_BOOTSTRAPS = "quarantine_ledger_not_the_bootstraps"


@pytest.fixture(params=["A", "B"])
def rig(request: pytest.FixtureRequest, tmp_path: Path) -> Rig:
    return make_rig(tmp_path / request.param.lower(), request.param)


def fresh_selected(chosen: Rig, name: str = "fresh") -> Witnessing:
    """A new log the owner approved for the rig's repository and purpose; the engine selects it.

    Only its genesis is pinned: no entry, so no chain is named by any opening yet.
    """
    fresh = another_log(chosen, name)
    repository = chosen.inputs.settings.repository
    engine_selects(
        chosen.tmp / f"{name}-engine",
        chosen.root,
        (repository, SOURCE_PURPOSE, log_id_of(_bootstrap(fresh))),
    )
    return fresh


def opening_of(chosen: Rig, ledger_id: str) -> str:
    """The entry that opens a source log for ``ledger_id``, as the witness would sign it."""
    entry = SourceEntry(
        repository=chosen.inputs.settings.repository,
        quarantine_ledger_id=ledger_id,
        index=0,
        record_sha256=None,
    )
    return entry_sha256(entry)


# --- the #1056 gap -------------------------------------------------------------------------------


def test_the_writer_never_opens_the_selected_log_for_another_ledger(rig: Rig) -> None:
    """The witness key holder runs the engine's own writer with Q2, first."""
    fresh = fresh_selected(rig)
    q2 = foreign_of(rig)

    error = refused(lambda: rig.log_source(witnessing=fresh, source=q2))

    assert error.detail == f"quarantine_source:{NOT_THE_BOOTSTRAPS}"
    assert witness_checkpoint.current(fresh).pinned is not None
    assert witness_checkpoint.current(fresh).pinned.sequence == 0  # type: ignore[union-attr]
    denied(rig, NOT_THE_BOOTSTRAPS, source_log=fresh, quarantine=q2)


def test_a_log_the_witness_key_opened_for_another_ledger_never_sends(rig: Rig) -> None:
    """No engine writer at all: the key holder signs Q2's opening and pins it itself."""
    fresh = fresh_selected(rig)
    signer = KeySigner(WITNESS, rig.witness_key)
    assert witness_checkpoint.advance(fresh, signer, opening_of(rig, FOREIGN_ID)).status in (
        "advanced",
        "completed",
    )
    assert witness_checkpoint.current(fresh).status == "verified"

    denied(rig, NOT_THE_BOOTSTRAPS, source_log=fresh, quarantine=foreign_of(rig))


def test_the_owner_approved_ledger_publishes_from_a_fresh_selected_log(rig: Rig) -> None:
    fresh = fresh_selected(rig)
    assert rig.log_source(witnessing=fresh).status == "logged"
    environment, _ = environment_of(rig)

    outcome = execute(rig.request(source_log=fresh), environment)

    assert outcome.status == "published"
    assert outcome.evidence is not None and outcome.evidence.quarantine_source is not None
    binding = outcome.evidence.quarantine_source
    assert binding.log_id == log_id_of(_bootstrap(fresh))
    assert rig.quarantine is not None
    assert binding.quarantine_ledger_id == rig.quarantine.store.ledger_id


# --- AR7b-3: helpers for the owner-approved ledger -----------------------------------------------


def owner_signed(chosen: Rig, raw: bytes, name: str, key: Key | None = None) -> Witnessing:
    """``raw`` as a log's bootstrap, signed in the log namespace (by the owner by default)."""
    store = chosen.tmp / f"{name}-store"
    store.mkdir(mode=0o700)
    signature = sign(chosen.owner if key is None else key, raw, LOG_NAMESPACE)
    return Witnessing(TrustedLog(raw, signature, chosen.root), CheckpointStore(store), NOW)


def v1_log(chosen: Rig, name: str = "historical") -> Witnessing:
    """A genuinely owner-approved v1 source log, pinned at genesis: it names no ledger."""
    repository = chosen.inputs.settings.repository
    approved = v1_source_bootstrap(chosen.tmp, repository, chosen.witness_key, name)
    found = owner_signed(chosen, canonical_text(approved).encode(), name)
    signer = KeySigner(WITNESS, chosen.witness_key)
    assert witness_checkpoint.bootstrap(found, signer).status == "bootstrapped"
    return found


def select_only(chosen: Rig, log: Witnessing, name: str) -> Build:
    """A reviewed engine build whose registry maps the rig's repository to ``log`` alone."""
    repository = chosen.inputs.settings.repository
    line = (repository, SOURCE_PURPOSE, log_id_of(_bootstrap(log)))
    build = write_build(chosen.tmp / f"{name}-engine", registry_bytes(line), chosen.root.sha256)
    install(build)
    return build


def log_entries_directly(chosen: Rig, log: Witnessing, ledger_id: str) -> None:
    """The key holder logs the rig's chain under ``ledger_id`` with no engine writer."""
    assert chosen.quarantine is not None
    store = chosen.quarantine.store
    records = publication_ledger.entries(BudgetLedger(store.root, store.ledger_id))
    signer = KeySigner(WITNESS, chosen.witness_key)
    for entry in source_entries(chosen.inputs.settings.repository, ledger_id, records):
        witness_checkpoint.advance(log, signer, entry)


def canonical(fields: dict[str, Any]) -> bytes:
    return (json.dumps(fields, **JSON_LAYOUT) + "\n").encode()


# --- the bootstrap ------------------------------------------------------------------------------


def test_a_v2_quarantine_bootstrap_names_its_ledger_and_no_other_purpose_does() -> None:
    fields: dict[str, Any] = {
        "repository": "o/r",
        "nonce": "a" * 64,
        "witness_keys": ("SHA256:" + "A" * 43,),
        "authority": AuthorityLocator(remote="/x", ref="refs/heads/witness/q"),
    }
    approved = LogBootstrapV2(purpose=SOURCE_PURPOSE, quarantine_ledger_id="q1", **fields)
    assert approved.bootstrap_version == "witness-log-bootstrap/2"
    assert approved.schema_version == 2
    with pytest.raises(ValidationError):
        LogBootstrapV2(purpose=SOURCE_PURPOSE, quarantine_ledger_id=None, **fields)
    with pytest.raises(ValidationError):
        LogBootstrapV2(purpose="quarantine_succession", quarantine_ledger_id="q1", **fields)
    LogBootstrapV2(purpose="quarantine_succession", quarantine_ledger_id=None, **fields)


def test_v1_and_v2_are_never_one_record() -> None:
    """The same repository, purpose, nonce, keys and authority: two logs, two ids."""
    fields: dict[str, Any] = {
        "repository": "o/r",
        "purpose": SOURCE_PURPOSE,
        "nonce": "a" * 64,
        "witness_keys": ("SHA256:" + "A" * 43,),
        "authority": AuthorityLocator(remote="/x", ref="refs/heads/witness/q"),
    }
    v1 = LogBootstrap(**fields)
    v2 = LogBootstrapV2(quarantine_ledger_id="q1", **fields)
    assert log_id_of(v1) != log_id_of(v2)
    assert parse_bootstrap(bootstrap_bytes(v1)) == v1
    assert parse_bootstrap(bootstrap_bytes(v2)) == v2
    as_v1 = v2.model_dump(mode="json") | {"bootstrap_version": "witness-log-bootstrap/1"}
    with pytest.raises(ValidationError):  # v2 content under the v1 label
        parse_bootstrap(canonical(as_v1 | {"schema_version": 1}))
    with pytest.raises(ValidationError):  # a v1 record with a ledger added
        parse_bootstrap(canonical(v1.model_dump(mode="json") | {"quarantine_ledger_id": "q1"}))
    with pytest.raises(ValidationError):  # an unknown version
        parse_bootstrap(canonical(v2.model_dump(mode="json") | {"bootstrap_version": "x/3"}))


def test_the_gate_never_falls_back_to_the_offered_ledger() -> None:
    """Defence in depth behind the model: an identity naming no ledger refuses every chain."""
    with pytest.raises(ForarbeiderRefusedError) as raised:
        owner_ledger(("witness-log-bootstrap/2", None), "synthetic-quarantine")
    assert raised.value.detail == f"quarantine_source:{NOT_THE_BOOTSTRAPS}"
    with pytest.raises(ForarbeiderRefusedError) as raised:
        owner_ledger(("witness-log-bootstrap/1", "q1"), "q1")
    assert raised.value.detail == "quarantine_source:source_log_bootstrap_not_v2"
    assert owner_ledger(("witness-log-bootstrap/2", "q1"), "q1") == "q1"


# --- the owner-approved ledger, end to end, paths A and B ----------------------------------------


def test_the_selected_bootstrap_names_the_publications_own_ledger(rig: Rig) -> None:
    assert rig.source_log is not None and rig.quarantine is not None
    approved = _bootstrap(rig.source_log)
    assert isinstance(approved, LogBootstrapV2)
    assert approved.quarantine_ledger_id == rig.quarantine.store.ledger_id
    selected = require_selected(rig.source_log)
    assert selected.bootstrap_version == "witness-log-bootstrap/2"
    assert selected.quarantine_ledger_id == rig.quarantine.store.ledger_id


def test_a_valid_chain_under_another_ledger_is_refused_however_consistent(rig: Rig) -> None:
    """Q2 logged in the selected log by the key holder: every signature, root and pin holds."""
    fresh = fresh_selected(rig)
    q2 = foreign_of(rig)
    store = q2.store
    records = publication_ledger.entries(BudgetLedger(store.root, store.ledger_id))
    signer = KeySigner(WITNESS, rig.witness_key)
    repository = rig.inputs.settings.repository
    entries = source_entries(repository, FOREIGN_ID, records)
    for entry in entries:
        witness_checkpoint.advance(fresh, signer, entry)
    pinned = require_selected(fresh).checkpoint
    assert pinned.root_sha256 == root_over(log_id_of(_bootstrap(fresh)), entries)

    denied(rig, NOT_THE_BOOTSTRAPS, source_log=fresh, quarantine=q2)
    denied(rig, "quarantine_source_not_the_logs", source_log=fresh)  # Q1: not what it logs


def test_a_swapped_opening_entry_never_lets_the_owners_ledger_through(rig: Rig) -> None:
    """Q2's opening, then Q1's records: neither chain is the log's, and the writer stops."""
    fresh = fresh_selected(rig)
    signer = KeySigner(WITNESS, rig.witness_key)
    witness_checkpoint.advance(fresh, signer, opening_of(rig, FOREIGN_ID))

    error = refused(lambda: rig.log_source(witnessing=fresh))

    assert error.detail == "quarantine_source:source_log_not_the_chains"
    denied(rig, "quarantine_source_not_the_logs", source_log=fresh)
    denied(rig, NOT_THE_BOOTSTRAPS, source_log=fresh, quarantine=foreign_of(rig))


def test_a_bootstrap_with_its_ledger_altered_is_not_the_owners(rig: Rig) -> None:
    assert rig.source_log is not None
    raw = rig.source_log.log.bootstrap
    altered = raw.replace(b'"synthetic-quarantine"', f'"{FOREIGN_ID}"'.encode())
    assert altered != raw
    forged = rig.source_log._replace(log=rig.source_log.log._replace(bootstrap=altered))

    denied(rig, "log_selection_bootstrap_invalid", source_log=forged, quarantine=foreign_of(rig))


def test_a_bootstrap_the_witness_signs_is_not_the_owners(rig: Rig) -> None:
    """The witness key signs a v2 bootstrap naming Q2 in the log namespace itself."""
    approved = source_bootstrap(
        rig.tmp, rig.inputs.settings.repository, rig.witness_key, "witnessed", ledger_id=FOREIGN_ID
    )
    forged = owner_signed(rig, canonical_text(approved).encode(), "witnessed", rig.witness_key)
    select_only(rig, forged, "witnessed")

    denied(rig, "log_selection_bootstrap_invalid", source_log=forged, quarantine=foreign_of(rig))
    assert witness_log_registry.select(forged).status == "bootstrap_invalid"


def test_an_owner_signed_quarantine_bootstrap_without_a_ledger_is_malformed(rig: Rig) -> None:
    approved = source_bootstrap(rig.tmp, rig.inputs.settings.repository, rig.witness_key, "bare")
    fields = approved.model_dump(mode="json") | {"quarantine_ledger_id": None}
    unnamed = owner_signed(rig, canonical(fields), "bare")

    assert witness_checkpoint.approved_bootstrap(unnamed.log, NOW) == "bootstrap_malformed"
    denied(rig, "log_selection_bootstrap_invalid", source_log=unnamed)


def test_a_v1_log_never_satisfies_the_v2_gate(rig: Rig) -> None:
    """Owner-approved, engine-selected and pinned, and still no publication authority."""
    historical = v1_log(rig)
    select_only(rig, historical, "historical")
    assert witness_log_registry.select(historical).status == "selected"  # AR7b-1 is generic

    error = refused(lambda: rig.log_source(witnessing=historical))
    assert error.detail == "quarantine_source:source_log_bootstrap_not_v2"
    assert witness_checkpoint.current(historical).pinned.sequence == 0  # type: ignore[union-attr]

    log_entries_directly(rig, historical, "synthetic-quarantine")  # the key holder logs it
    assert witness_checkpoint.current(historical).status == "verified"  # AR7a still verifies
    denied(rig, "source_log_bootstrap_not_v2", source_log=historical)


# --- migration: rotation is the owner's and the engine's, in order -------------------------------


def test_a_v2_log_the_registry_does_not_name_never_publishes(rig: Rig) -> None:
    """The owner signs v2 and the witness pins its genesis; no engine change selects it."""
    selected_before = require_selected(rig.source_log).log_id  # type: ignore[arg-type]
    rotated = another_log(rig, "unreviewed")

    error = refused(lambda: rig.log_source(witnessing=rotated))

    assert error.detail == "quarantine_source:log_selection_log_not_selected"
    denied(rig, "log_selection_log_not_selected", source_log=rotated)
    assert require_selected(rig.source_log).log_id == selected_before  # type: ignore[arg-type]


def test_v1_to_v2_rotation_publishes_only_after_the_registry_names_v2(rig: Rig) -> None:
    historical = v1_log(rig)
    select_only(rig, historical, "v1-build")
    upgraded = another_log(rig, "upgraded")  # 1. owner signs v2; 2. genesis pinned
    denied(rig, "source_log_bootstrap_not_v2", source_log=historical)
    denied(rig, "log_selection_log_not_selected", source_log=upgraded)
    assert log_id_of(_bootstrap(upgraded)) != log_id_of(_bootstrap(historical))

    select_only(rig, upgraded, "v2-build")  # 3. one reviewed engine change
    assert rig.log_source(witnessing=upgraded).status == "logged"
    environment, _ = environment_of(rig)
    outcome = execute(rig.request(source_log=upgraded), environment)

    assert outcome.status == "published"
    assert refused(lambda: rig.log_source(witnessing=historical)).detail == (
        "quarantine_source:log_selection_log_not_selected"
    )
    assert witness_checkpoint.current(historical).status == "verified"  # history still readable


def _selected_in_child(build: Build, log: Witnessing) -> tuple[str, str, str | None]:
    install(build)
    found = require_selected(log)
    return found.log_id, found.bootstrap_version, found.quarantine_ledger_id


def test_the_selected_v2_log_survives_a_restart(rig: Rig) -> None:
    """A fresh interpreter, the build and the bytes on disk only: the same log and ledger."""
    assert rig.source_log is not None and rig.quarantine is not None
    build = select_only(rig, rig.source_log, "restart")
    reread = Witnessing(
        TrustedLog(rig.source_log.log.bootstrap, rig.source_log.log.signature, rig.root),
        CheckpointStore(rig.source_log.store.location),
        NOW,
    )
    with multiprocessing.get_context("spawn").Pool(1) as pool:
        found = pool.apply(_selected_in_child, (build, reread))

    assert found == (
        log_id_of(_bootstrap(rig.source_log)),
        "witness-log-bootstrap/2",
        rig.quarantine.store.ledger_id,
    )
    environment, _ = environment_of(rig)
    assert execute(rig.request(source_log=reread), environment).status == "published"


# --- recovery ------------------------------------------------------------------------------------


def _published_binding(chosen: Rig) -> Any:
    environment, _ = environment_of(chosen)
    outcome = execute(chosen.request(), environment)
    assert outcome.status == "published" and outcome.evidence is not None
    assert outcome.evidence.quarantine_source is not None
    return outcome.evidence.quarantine_source, environment


def test_recovery_verifies_the_owner_approved_ledger(rig: Rig) -> None:
    binding, environment = _published_binding(rig)

    recovered = recover(rig.request(), environment)

    assert recovered.receipt is not None and recovered.receipt.published
    assert recovered.source_authority == "verified"
    assert binding.quarantine_ledger_id == "synthetic-quarantine"


def test_recovery_of_a_binding_naming_another_ledger_is_conflicting(rig: Rig) -> None:
    binding, _ = _published_binding(rig)
    other = binding.model_copy(update={"quarantine_ledger_id": FOREIGN_ID})

    assert source_authority(rig.source_log, other) == (
        "conflicting",
        ("source_ledger_not_the_bootstraps",),
    )


def test_recovery_under_a_v1_selection_is_unknown_and_stays_published(rig: Rig) -> None:
    binding, environment = _published_binding(rig)
    historical = v1_log(rig)
    select_only(rig, historical, "back-to-v1")
    claimed = binding.model_copy(update={"log_id": log_id_of(_bootstrap(historical))})

    assert source_authority(historical, claimed) == ("unknown", ("source_log_bootstrap_not_v2",))
    recovered = recover(rig.request(source_log=historical), environment)
    assert recovered.receipt is not None and recovered.receipt.published
    assert recovered.source_authority == "unknown"


# --- concurrency and crash -----------------------------------------------------------------------


def results_split(results: list[str]) -> tuple[list[str], list[str]]:
    refused_q2 = [r for r in results if r.endswith(NOT_THE_BOOTSTRAPS)]
    return [r for r in results if r not in refused_q2], refused_q2


def test_concurrent_writers_log_only_the_owners_ledger(rig: Rig) -> None:
    fresh = fresh_selected(rig)
    q2 = foreign_of(rig)
    start = threading.Barrier(6)
    results: list[str] = []

    def write(source: Any) -> None:
        start.wait()
        try:
            results.append(rig.log_source(witnessing=fresh, source=source).status)
        except ForarbeiderRefusedError as error:
            results.append(error.detail)

    threads = [
        threading.Thread(target=write, args=(rig.quarantine if n % 2 else q2,)) for n in range(6)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)

    owners, others = results_split(results)
    assert others == [f"quarantine_source:{NOT_THE_BOOTSTRAPS}"] * 3
    assert owners.count("logged") == 1  # the others found it logged, or the chain held
    assert set(owners) <= {"logged", "already_logged", "ledger"}
    assert rig.log_source(witnessing=fresh).status == "already_logged"
    assert require_selected(fresh).checkpoint.sequence == 1
    environment, _ = environment_of(rig)
    assert execute(rig.request(source_log=fresh), environment).status == "published"


def test_a_crashed_opening_is_completed_for_the_owners_ledger_only(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    fresh = fresh_selected(rig)
    real = git_checkpoint.advance

    def crash(*args: Any, **kwargs: Any) -> Any:
        raise OSError("crash before the pin moved")

    monkeypatch.setattr(git_checkpoint, "advance", crash)
    with pytest.raises(OSError):
        rig.log_source(witnessing=fresh)
    monkeypatch.setattr(git_checkpoint, "advance", real)
    assert witness_checkpoint.current(fresh).status == "pending_advance"

    error = refused(lambda: rig.log_source(witnessing=fresh, source=foreign_of(rig)))
    assert error.detail == f"quarantine_source:{NOT_THE_BOOTSTRAPS}"
    assert witness_checkpoint.current(fresh).status == "pending_advance"

    assert rig.log_source(witnessing=fresh).status == "logged"
    environment, _ = environment_of(rig)
    assert execute(rig.request(source_log=fresh), environment).status == "published"
