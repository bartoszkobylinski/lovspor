"""AR7c-2 test support: a real observer, real signatures, a real anchor (#1046).

:func:`make_observer` builds what production would have, in miniature:

- a trust root with the owner (policy and log namespaces), the observer's
  signing key (``protection_observer``), a witness key for the observer's log,
  and a second observer key for rotation;
- the observer's witness log: an owner-signed bootstrap for the publication
  repository and purpose ``github_protection``, a store, and a bare Git
  authority that refuses non-fast-forward updates and deletions;
- an engine build whose registry selects that log.

Every signature is a real ``ssh-keygen`` signature, and every response a
GitHub-shaped body from ``forarbeider_github_protection_support``.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

from lovspor.forarbeider import witness_checkpoint
from lovspor.forarbeider.github_observation import Judging, SignedEvidence
from lovspor.forarbeider.github_observation_models import (
    ANCHOR_PURPOSE,
    ObservationExpectation,
    ProtectionEvidence,
)
from lovspor.forarbeider.github_observer import announce, capture, next_sequence, sign
from lovspor.forarbeider.github_protection_models import Observation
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
from lovspor.forarbeider.witness_checkpoint import CheckpointStore, TrustedLog, Witnessing
from lovspor.forarbeider.witness_checkpoint_models import AuthorityLocator, LogBootstrap, log_id_of
from tests.unit.forarbeider_authorization_support import (
    Key,
    new_key,
    signer_line,
    trust_root,
)
from tests.unit.forarbeider_authorization_support import (
    sign as ssh_sign,
)
from tests.unit.forarbeider_checkpoint_support import key_fingerprint, make_authority
from tests.unit.forarbeider_execution_support import KeySigner
from tests.unit.forarbeider_github_protection_support import (
    OBSERVED,
    READER_APP_ID,
    REPO,
    Clock,
    expectation,
    observation_of,
    read_only,
    responses,
    safe_config,
)
from tests.unit.forarbeider_log_selection_support import Build, registry_bytes, write_build

OBSERVER = AppIdentity(
    app_id=READER_APP_ID, slug="lovspor-protection-observer", installation_id=77_000_101
)
OBSERVER_REF = "refs/heads/witness/github-protection"
GRANT_SCOPE = {"administration": "write", "metadata": "read"}


def observer_config() -> dict[str, Any]:
    """AR7c-1's §9.7 configuration, read by the observer's write-scoped token."""
    config = safe_config()
    config["grant"]["permissions"] = dict(GRANT_SCOPE)
    config["reader_app"] = {
        "id": OBSERVER.app_id,
        "slug": OBSERVER.slug,
        "name": "lovspor protection observer",
    }
    return config


def observation_expectation() -> ObservationExpectation:
    return ObservationExpectation(protection=expectation(), observer=OBSERVER)


@dataclass
class ObserverRig:
    """The observer's keys, its selected log, and the engine build that selects it."""

    tmp: Path
    owner: Key
    observer: Key
    witness: Key
    rotated: Key
    root: TrustRoot
    anchor: Witnessing
    build: Build
    revoked: tuple[Key, ...] = field(default_factory=tuple)

    @property
    def signer(self) -> KeySigner:
        return KeySigner("test-observer", self.observer)

    @property
    def witness_signer(self) -> KeySigner:
        return KeySigner("test-observer-witness", self.witness)

    def at(self, moment: datetime) -> Witnessing:
        """The anchor as a fresh process reads it at ``moment``: new store object, same disk."""
        return self.anchor._replace(store=CheckpointStore(self.anchor.store.location), at=moment)


def _lines(owner: Key, observer: Key, witness: Key, rotated: Key) -> list[str]:
    return [
        signer_line("test-owner", owner, f"{POLICY_NAMESPACE},{LOG_NAMESPACE}"),
        signer_line("test-observer", observer, OBSERVATION_NAMESPACE),
        signer_line("test-observer-witness", witness, f"{ANCHOR_NAMESPACE},{CHECKPOINT_NAMESPACE}"),
        signer_line("test-observer-2", rotated, OBSERVATION_NAMESPACE),
    ]


def make_observer(tmp: Path, revoked: tuple[Key, ...] = (), repository: str = REPO) -> ObserverRig:
    keys = tmp / "keys"
    owner, observer, witness, rotated = (
        new_key(keys, n) for n in ("owner", "observer", "witness", "observer2")
    )
    root = trust_root(tmp / "root", _lines(owner, observer, witness, rotated), revoked)
    bare = make_authority(tmp / "authority" / "observer.git")
    approved = LogBootstrap(
        repository=repository,
        purpose=ANCHOR_PURPOSE,
        nonce=sha256(f"observer:{tmp}".encode()).hexdigest(),
        witness_keys=(key_fingerprint(witness),),
        authority=AuthorityLocator(remote=str(bare), ref=OBSERVER_REF),
    )
    raw = canonical_text(approved).encode()
    log = TrustedLog(raw, ssh_sign(owner, raw, LOG_NAMESPACE), root)
    (tmp / "store").mkdir(mode=0o700)
    anchor = Witnessing(log, CheckpointStore(tmp / "store"), OBSERVED)
    line = (repository, ANCHOR_PURPOSE, log_id_of(approved))
    build = write_build(tmp / "engine", registry_bytes(line), root.sha256)
    rig = ObserverRig(tmp, owner, observer, witness, rotated, root, anchor, build, revoked)
    assert witness_checkpoint.bootstrap(anchor, rig.witness_signer).status == "bootstrapped"
    return rig


def observe_once(
    rig: ObserverRig,
    config: dict[str, Any] | None = None,
    end: datetime = OBSERVED,
    signer: KeySigner | None = None,
    sequence: int | None = None,
) -> tuple[ProtectionEvidence, SignedEvidence]:
    """One observer pass up to signing; not yet announced."""
    config = config or observer_config()
    table = responses(config)

    def get(path: str) -> tuple[int, Any]:
        return table.get(path, (404, {"message": "Not Found"}))

    numbering = (
        sequence or next_sequence(rig.at(end)),
        sha256(f"{end}:{sequence}".encode()).hexdigest(),
    )
    evidence = capture(observation_expectation(), (get, config["grant"]), Clock(end), numbering)
    return evidence, sign(evidence, signer or rig.signer)


def publish_once(
    rig: ObserverRig, end: datetime = OBSERVED, **changes: Any
) -> tuple[ProtectionEvidence, SignedEvidence]:
    """One full observer pass: read, sign and announce."""
    evidence, signed = observe_once(rig, end=end, **changes)
    assert announce(rig.at(end), rig.witness_signer, signed) == evidence.sequence
    return evidence, signed


def send_read(
    config: dict[str, Any] | None = None, end: datetime = OBSERVED + timedelta(seconds=20)
) -> Observation:
    """The runner's read-only observation just before the send: no bypass lists."""
    return observation_of(read_only(config or safe_config()), end=end)


def judging(
    rig: ObserverRig,
    signed: SignedEvidence,
    evidence: ProtectionEvidence,
    **changes: Any,
) -> Judging:
    now = evidence.ended_at + timedelta(seconds=30)
    fields: dict[str, Any] = {
        "signed": signed,
        "root": rig.root,
        "expectation": observation_expectation(),
        "anchor": rig.at(now),
        "send": send_read(end=evidence.ended_at + timedelta(seconds=20)),
        "now": now,
    }
    return Judging(**(fields | changes))
