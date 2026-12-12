"""M9-2 test support: witness logs pinned on the stub GitHub pin repository (#738).

Real keys made here with ``ssh-keygen`` (owner, witness, observer), a trust
root the tests pin as the engine's, the ``github-protection`` log with its
owner-signed declaration (bootstrap v3), a second log on the same repository
(``anchors``), the witness's checkpoint store and the observer's evidence by
digest. Nothing a verifier judges is mocked; GitHub is the stub of
:mod:`tests.unit.forarbeider_github_pin_stub`.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import policy_trust, witness_checkpoint
from lovspor.forarbeider.github_observation import SignedEvidence, evidence_sha256
from lovspor.forarbeider.github_observation_models import OBSERVER_SCOPE, ProtectionEvidence
from lovspor.forarbeider.github_observer import sign
from lovspor.forarbeider.github_pin_authority import PinAccess, authorities
from lovspor.forarbeider.github_pin_observer import PinObservationTarget, announce_pin, capture_pin
from lovspor.forarbeider.policy_trust import (
    ANCHOR_NAMESPACE,
    CHECKPOINT_NAMESPACE,
    LOG_NAMESPACE,
    OBSERVATION_NAMESPACE,
    POLICY_NAMESPACE,
    TrustRoot,
)
from lovspor.forarbeider.publication_execution_models import AppIdentity
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.witness_checkpoint import (
    AdvanceOutcome,
    CheckpointStore,
    CheckpointVerdict,
    TrustedLog,
    Witnessing,
)
from lovspor.forarbeider.witness_checkpoint_models import (
    PROTECTION_PURPOSE,
    GitHubRefLocator,
    LogBootstrapV3,
    PinProtectionDeclaration,
)
from tests.unit.forarbeider_authorization_support import Key, new_key, signer_line, trust_root
from tests.unit.forarbeider_authorization_support import sign as ssh_sign
from tests.unit.forarbeider_checkpoint_support import entry, key_fingerprint
from tests.unit.forarbeider_execution_support import KeySigner
from tests.unit.forarbeider_github_pin_stub import (
    PIN_REPO,
    PIN_REPO_ID,
    WITNESS_APP_ID,
    PinGitHub,
)

DECLARED_AT = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
PROTECTION_REF = "refs/heads/witness/github-protection"
ANCHORS_REF = "refs/heads/witness/anchors"
OBSERVER = AppIdentity(app_id=1_300_202, slug="lovspor-pin-observer", installation_id=88_000_202)
GRANT = {
    "permissions": OBSERVER_SCOPE,
    "repository_selection": "selected",
    "repositories": [{"id": PIN_REPO_ID, "full_name": PIN_REPO}],
}


def declaration(**changes: Any) -> PinProtectionDeclaration:
    fields: dict[str, Any] = {
        "repository": PIN_REPO,
        "repository_id": PIN_REPO_ID,
        "integrity_ruleset": "witness-integrity",
        "writer_ruleset": "witness-writer",
        "witness_app_id": WITNESS_APP_ID,
        "signed_at": DECLARED_AT,
        "bootstrap_valid_until": DECLARED_AT + timedelta(days=3),
    }
    return PinProtectionDeclaration(**(fields | changes))


class Clock:
    """The engine's clock: it stands still until a test moves it."""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@dataclass
class PinWorld:
    """The pin repository, its two logs, the witness store, the keys and the evidence."""

    tmp: Path
    github: PinGitHub
    keys: dict[str, Key]
    root: TrustRoot
    store: CheckpointStore
    protection: TrustedLog
    anchors: TrustedLog
    clock: Clock
    evidence: dict[str, SignedEvidence] = field(default_factory=dict)
    writes: bool = True
    #: The reader's GET and the witness's POST; the stub's own by default (HTTPS tests swap them).
    transport: tuple[Any, Any] | None = None

    @property
    def witness(self) -> KeySigner:
        return KeySigner(f"witness-app-{WITNESS_APP_ID}", self.keys["witness"])

    @property
    def access(self) -> PinAccess:
        return PinAccess(
            repository=PIN_REPO,
            repository_id=PIN_REPO_ID,
            reads=self.transport[0] if self.transport else self.github.get,
            writes=(self.transport[1] if self.transport else self.github.post)
            if self.writes
            else None,
            protection=self.protection,
            evidence=self.evidence.get,
            observer=OBSERVER,
            clock=self.clock,
        )

    def witnessing(self, log: TrustedLog, **changes: Any) -> Witnessing:
        fields: dict[str, Any] = {
            "log": log,
            "store": CheckpointStore(self.store.location),
            "at": self.clock.now,
            "github": authorities(self.access),
        }
        return Witnessing(**(fields | changes))

    def current(self, log: TrustedLog, **changes: Any) -> CheckpointVerdict:
        return witness_checkpoint.current(self.witnessing(log, **changes))

    def bootstrap(self, log: TrustedLog) -> AdvanceOutcome:
        return witness_checkpoint.bootstrap(self.witnessing(log), self.witness)

    def advance(self, log: TrustedLog, n: int) -> AdvanceOutcome:
        return witness_checkpoint.advance(self.witnessing(log), self.witness, entry(n))

    def capture(self, sequence: int, get: Any = None) -> ProtectionEvidence:
        target = PinObservationTarget(PIN_REPO, PIN_REPO_ID, OBSERVER)
        nonce = sha256(f"nonce {sequence} {self.clock.now}".encode()).hexdigest()
        reading = (get or self.github.observer, GRANT)
        return capture_pin(target, reading, self.clock, (sequence, nonce))

    def signed(self, evidence: ProtectionEvidence, key: str = "observer") -> SignedEvidence:
        found = sign(evidence, KeySigner(f"observer-app-{OBSERVER.app_id}", self.keys[key]))
        self.evidence[evidence_sha256(found.data)] = found
        return found

    def observe(self, sequence: int) -> int:
        """Capture, sign and announce one observation through the observer's own checks."""
        signed = self.signed(self.capture(sequence))
        return announce_pin(self.witnessing(self.protection), self.witness, signed, self.access)

    def pin_unchecked(self, signed: SignedEvidence) -> AdvanceOutcome:
        """Pin evidence in the protection log without the observer's admission: a rogue writer."""
        digest = evidence_sha256(signed.data)
        return witness_checkpoint.advance(self.witnessing(self.protection), self.witness, digest)

    def ready(self) -> None:
        """Protection bootstrapped and first observed; the anchors log bootstrapped."""
        assert self.bootstrap(self.protection).status == "bootstrapped"
        assert self.observe(1) == 1
        assert self.bootstrap(self.anchors).status == "bootstrapped"


def _log(keys: dict[str, Key], root: TrustRoot, purpose: str, ref: str) -> TrustedLog:
    approved = LogBootstrapV3(
        repository=PIN_REPO,
        purpose=purpose,
        quarantine_ledger_id=None,
        expected_protection=declaration() if purpose == PROTECTION_PURPOSE else None,
        nonce=sha256(f"{purpose} {ref}".encode()).hexdigest(),
        witness_keys=(key_fingerprint(keys["witness"]),),
        authority=GitHubRefLocator(repository=PIN_REPO, ref=ref),
    )
    raw = canonical_text(approved).encode()
    return TrustedLog(raw, ssh_sign(keys["owner"], raw, LOG_NAMESPACE), root)


def make_pin_world(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> PinWorld:
    names = ("owner", "witness", "observer", "stranger")
    keys = {name: new_key(tmp / "keys", name) for name in names}
    lines = [
        signer_line("test-owner", keys["owner"], f"{POLICY_NAMESPACE},{LOG_NAMESPACE}"),
        signer_line(
            f"witness-app-{WITNESS_APP_ID}",
            keys["witness"],
            f"{ANCHOR_NAMESPACE},{CHECKPOINT_NAMESPACE}",
        ),
        signer_line(f"observer-app-{OBSERVER.app_id}", keys["observer"], OBSERVATION_NAMESPACE),
        signer_line("test-observer-unbound", keys["stranger"], OBSERVATION_NAMESPACE),
    ]
    root = trust_root(tmp / "root", lines)
    monkeypatch.setattr(policy_trust, "ENGINE_TRUST_ROOT_SHA256", root.sha256)
    (tmp / "store").mkdir(mode=0o700)
    return PinWorld(
        tmp,
        PinGitHub(),
        keys,
        root,
        CheckpointStore(tmp / "store"),
        _log(keys, root, PROTECTION_PURPOSE, PROTECTION_REF),
        _log(keys, root, "control_plane_anchors", ANCHORS_REF),
        Clock(DECLARED_AT + timedelta(hours=1)),
    )
