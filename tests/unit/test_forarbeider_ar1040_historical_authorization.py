"""#1040: cryptographic integrity of a past publication versus its authorization.

A revocation in the trust root carries no time, so it cannot say whether a key
was revoked before or after a commit. Historical verification therefore keeps
the two questions apart:

- **integrity**: is the signature mathematically the listed key's, for the
  namespace, within the key's validity window, at the publication's time? A key
  revoked *since* does not make a valid signature invalid;
- **authorization**: an untimed revocation of any key leaves it
  ``authorization_unknown`` (``untimed_key_revocation``): never ``authorized``,
  so nothing is attested and the latch is set, fail-closed.

Live execution is unchanged: a revoked key is refused before anything is sent.
Everything is disposable: throwaway keys, a simulated GitHub, a bare remote.
"""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import publication_attempts
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_trust import (
    PUBLICATION_NAMESPACE,
    RELEASE_NAMESPACE,
    SignedBytes,
    TrustRoot,
    check_historical_signature,
    check_signature,
)
from lovspor.forarbeider.publication_execute import Simulation, execute
from lovspor.forarbeider.publication_path_a import body, headline
from lovspor.forarbeider.publication_remote_recovery import recover
from lovspor.forarbeider.publication_sandbox import SimulatedGitHub
from lovspor.forarbeider.publication_stage import read_file
from tests.unit.forarbeider_authorization_support import (
    CHECKED_AT,
    Key,
    new_key,
    sign,
    signer_line,
    trust_root,
)
from tests.unit.forarbeider_execution_support import (
    APP,
    NOW,
    OWNER_KEYS,
    KeySigner,
    Rig,
    make_rig,
)
from tests.unit.forarbeider_release_control_support import BOT, OWNER

pytestmark = pytest.mark.usefixtures("pre_mutation_recheck_passes")

BOT_NAMESPACES = "lovspor-forarbeider-release,lovspor-forarbeider-publication"


@pytest.fixture
def rig_a(tmp_path: Path) -> Rig:
    return make_rig(tmp_path / "a", "A")


@pytest.fixture(params=["A", "B"])
def rig(request: pytest.FixtureRequest, tmp_path: Path) -> Rig:
    """One rig per path; never both in one test (they would share one sandbox)."""
    return make_rig(tmp_path / request.param.lower(), request.param)


def github(rig: Rig, **changes: Any) -> SimulatedGitHub:
    fields: dict[str, Any] = {"head_oid": rig.base, "identity": APP, "now": NOW}
    return SimulatedGitHub(**(fields | changes))


def simulation(rig: Rig, endpoint: SimulatedGitHub | None) -> Simulation:
    if endpoint is not None:
        return Simulation(clock=lambda: NOW, transport=endpoint)
    return Simulation(clock=lambda: NOW, remote=rig.remote, signer=KeySigner(BOT, rig.bot))


def bot_revoked(rig: Rig) -> TrustRoot:
    """The rig's trust root with the bot's key revoked: the revocation names no time."""
    lines = [signer_line(OWNER, rig.owner, OWNER_KEYS), signer_line(BOT, rig.bot, BOT_NAMESPACES)]
    return trust_root(rig.tmp / "bot-revoked", lines, (rig.bot,))


def published(rig: Rig) -> SimulatedGitHub | None:
    """One publication on the rig's path, sent with the unrevoked root."""
    endpoint = github(rig) if rig.path == "A" else None
    assert execute(rig.request(), simulation(rig, endpoint)).status == "published"
    return endpoint


def test_a_bot_key_revoked_since_keeps_integrity_and_leaves_authorization_unknown(
    rig: Rig,
) -> None:
    endpoint = published(rig)

    outcome = recover(rig.request(root=bot_revoked(rig)), simulation(rig, endpoint))

    receipt = outcome.receipt
    assert receipt is not None
    failed = [c.name for c in receipt.integrity_checks if c.status != "passed"]
    assert (receipt.integrity, failed) == ("integrity_verified", [])
    assert receipt.authorization == "authorization_unknown"
    assert "untimed_key_revocation" in receipt.authorization_reasons
    assert outcome.classification == "published_authorization_unknown"
    assert publication_attempts.latched(rig.workspace)
    assert outcome.attestation == "not_attestable"
    assert outcome.settlement is None or outcome.settlement.status != "settled"


def test_the_same_publication_unrevoked_is_authorized(rig: Rig) -> None:
    endpoint = published(rig)

    outcome = recover(rig.request(), simulation(rig, endpoint))

    assert outcome.classification == "published_authorized"
    assert not publication_attempts.latched(rig.workspace)


def test_a_revoked_key_never_masks_an_invalid_signature(rig_a: Rig) -> None:
    """An unverified commit with the bot revoked is an integrity failure, not unknown."""
    endpoint = github(rig_a)
    files = {
        item.path: read_file(rig_a.clone, item.path) for item in rig_a.transaction.content.files
    }
    message = (headline(rig_a.transaction), body(rig_a.transaction))
    endpoint.advance(files, message, (APP, False))

    outcome = recover(rig_a.request(root=bot_revoked(rig_a)), simulation(rig_a, endpoint))

    assert outcome.classification == "halted_integrity_failed"
    assert publication_attempts.latched(rig_a.workspace)


def test_live_execution_still_refuses_a_revoked_bot_key(rig: Rig) -> None:
    endpoint = github(rig) if rig.path == "A" else None

    outcome = execute(rig.request(root=bot_revoked(rig)), simulation(rig, endpoint))

    records = publication_attempts.records(rig.workspace, rig.transaction.transaction_id)
    assert outcome.status == "denied"
    assert [record.state for record in records] == ["denied"]
    assert "ar6_release_manifest_signature" in records[0].reasons
    if endpoint is not None:
        assert endpoint.calls == []


# --- the primitive: integrity of a past signature versus the live check ---


def _keys(tmp_path: Path) -> tuple[Key, Key, Key]:
    keys = tmp_path / "keys"
    return new_key(keys, "bot"), new_key(keys, "other"), new_key(keys, "stranger")


def _root(tmp_path: Path, bot: Key, other: Key, revoked: tuple[Key, ...]) -> TrustRoot:
    lines = [signer_line(BOT, bot, BOT_NAMESPACES), signer_line(OWNER, other, OWNER_KEYS)]
    return trust_root(tmp_path / "root", lines, revoked)


def test_a_revoked_key_fails_the_live_check_and_passes_historical_integrity(
    tmp_path: Path,
) -> None:
    bot, other, _ = _keys(tmp_path)
    root = _root(tmp_path, bot, other, (bot,))
    signed = SignedBytes(b"commit", sign(bot, b"commit", RELEASE_NAMESPACE))

    live = check_signature(root, signed, RELEASE_NAMESPACE, CHECKED_AT)
    past = check_historical_signature(root, signed, RELEASE_NAMESPACE, CHECKED_AT)

    assert (live.verified, live.reason) == (False, "signer_key_revoked")
    assert (past.verified, past.reason) == (True, "signature_verified")
    assert past.entry is not None and past.entry.principal == BOT
    assert root.revoked_blobs == frozenset({past.entry.key_blob})


def test_historical_integrity_still_refuses_everything_but_a_valid_signature(
    tmp_path: Path,
) -> None:
    bot, other, stranger = _keys(tmp_path)
    root = _root(tmp_path, bot, other, (bot,))
    message = b"commit"
    signature = sign(bot, message, RELEASE_NAMESPACE)
    cases = {
        "signature_invalid": (SignedBytes(b"altered", signature), RELEASE_NAMESPACE, CHECKED_AT),
        "signature_malformed": (SignedBytes(message, b"junk"), RELEASE_NAMESPACE, CHECKED_AT),
        "signature_namespace_mismatch": (
            SignedBytes(message, signature),
            PUBLICATION_NAMESPACE,
            CHECKED_AT,
        ),
        "signer_not_in_trust_root": (
            SignedBytes(message, sign(stranger, message, RELEASE_NAMESPACE)),
            RELEASE_NAMESPACE,
            CHECKED_AT,
        ),
        "signer_role_not_permitted": (
            SignedBytes(message, sign(other, message, RELEASE_NAMESPACE)),
            RELEASE_NAMESPACE,
            CHECKED_AT,
        ),
        "signer_key_outside_validity": (
            SignedBytes(message, signature),
            RELEASE_NAMESPACE,
            datetime(2000, 1, 1, tzinfo=UTC),
        ),
    }
    for reason, (signed, namespace, at) in cases.items():
        found = check_historical_signature(root, signed, namespace, at)
        assert (found.verified, found.reason) == (False, reason), reason


def test_only_recovery_integrity_uses_the_historical_check() -> None:
    """The live gates can never reach it: two importers, one recovery caller."""
    source = Path(__file__).resolve().parents[2] / "src" / "lovspor"
    texts = {
        path.relative_to(source).as_posix(): path.read_text(encoding="utf-8")
        for path in source.rglob("*.py")
    }
    importers = {
        name
        for name, text in texts.items()
        if "check_historical_signature" in text and name != "forarbeider/policy_trust.py"
    }
    assert importers == {
        "forarbeider/publication_remote.py",
        "forarbeider/publication_manifest_signature.py",
        # FC9 slice 2 (owner decision 2026-12-09): recovery's integrity of a published
        # withdrawal, the bot's manifest signature and the owner's instruction signature.
        "forarbeider/withdrawal_manifest_signature.py",
        "forarbeider/withdrawal_integrity.py",
    }
    recovery = {
        name
        for name, text in texts.items()
        if "verify_published_manifest_signature(" in text
        and name != "forarbeider/publication_manifest_signature.py"
    }
    assert recovery == {"forarbeider/publication_integrity.py"}
    withdrawal = {
        name
        for name, text in texts.items()
        if "verify_published_withdrawal_manifest_signature(" in text
        and name != "forarbeider/withdrawal_manifest_signature.py"
    }
    assert withdrawal == {"forarbeider/withdrawal_integrity.py"}


def test_a_revocation_after_an_authorized_receipt_never_rewrites_it(rig_a: Rig) -> None:
    """The receipt stays immutable: re-deriving it under the revocation is a conflict."""
    endpoint = published(rig_a)
    first = recover(rig_a.request(), simulation(rig_a, endpoint))
    assert first.classification == "published_authorized"
    receipt = first.receipt

    with pytest.raises(ForarbeiderRefusedError, match="receipt_conflict"):
        recover(rig_a.request(root=bot_revoked(rig_a)), simulation(rig_a, endpoint))

    assert publication_attempts.latched(rig_a.workspace)
    assert recover(rig_a.request(), simulation(rig_a, endpoint)).receipt == receipt
