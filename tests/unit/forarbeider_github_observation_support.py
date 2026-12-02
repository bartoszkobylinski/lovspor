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
from lovspor.forarbeider.github_observation import (
    Judging,
    SendRead,
    SignedEvidence,
    _judge,
)
from lovspor.forarbeider.github_observation_models import (
    ANCHOR_PURPOSE,
    ObservationExpectation,
    ProtectionEvidence,
    SignedProtectionVerdict,
)
from lovspor.forarbeider.github_observer import announce, capture, next_sequence, sign
from lovspor.forarbeider.github_protection_models import Observation
from lovspor.forarbeider.github_runner_identity import RunnerRead
from lovspor.forarbeider.policy_trust import (
    ANCHOR_NAMESPACE,
    CHECKPOINT_NAMESPACE,
    LOG_NAMESPACE,
    OBSERVATION_NAMESPACE,
    POLICY_NAMESPACE,
    RUNNER_IDENTITY_NAMESPACE,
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
    APP_ID,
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
from tests.unit.forarbeider_github_runner_support import report_of, runner_read
from tests.unit.forarbeider_log_selection_support import Build, registry_bytes, write_build

OBSERVER = AppIdentity(
    app_id=READER_APP_ID, slug="lovspor-protection-observer", installation_id=77_000_101
)
OBSERVER_REF = "refs/heads/witness/github-protection"
GRANT_SCOPE = {"administration": "write", "metadata": "read"}


def observer_config(app: AppIdentity = OBSERVER) -> dict[str, Any]:
    """AR7c-1's §9.7 configuration, read by the observer's write-scoped token."""
    config = safe_config()
    config["grant"]["permissions"] = dict(GRANT_SCOPE)
    config["reader_app"] = {
        "id": app.app_id,
        "slug": app.slug,
        "name": "lovspor protection observer",
    }
    return config


def observation_expectation(app: AppIdentity = OBSERVER) -> ObservationExpectation:
    return ObservationExpectation(protection=expectation(reader_app_id=app.app_id), observer=app)


#: A second observer App the owner also approved, with its own key (observer A).
OTHER_OBSERVER = AppIdentity(
    app_id=READER_APP_ID + 50, slug="lovspor-protection-observer-2", installation_id=77_000_202
)


def principal_of(app: AppIdentity) -> str:
    """The trust-root principal that binds an observer key to one observer App."""
    return f"observer-app-{app.app_id}"


@dataclass
class ObserverRig:
    """The observer's keys, its selected log, and the engine build that selects it.

    Keys, all genuine and all in one trust root:

    - ``observer``: observer B's key, principal ``observer-app-<B>``;
    - ``rotated``: B's next key, principal ``observer-app-<B>.rotated``;
    - ``other``: observer A's key, principal ``observer-app-<A>``;
    - ``unbound``: an observation key whose principal names no App;
    - ``lookalike``: principal ``observer-app-<B>x``, which names no App either.

    Runner-identity keys (AR7c-4A), in ``runner_keys``:

    - ``runner``: principal ``runner-app-<runner>``, the pinned runner's key;
    - ``rotated``: principal ``runner-app-<runner>.rotated``, its rotated key;
    - ``foreign``: principal ``runner-app-<another App>``;
    - ``unbound``: a runner-identity key whose principal names no App.
    """

    tmp: Path
    owner: Key
    observer: Key
    witness: Key
    rotated: Key
    other: Key
    unbound: Key
    lookalike: Key
    root: TrustRoot
    anchor: Witnessing
    build: Build
    revoked: tuple[Key, ...] = field(default_factory=tuple)
    runner_keys: dict[str, Key] = field(default_factory=dict)

    @property
    def signer(self) -> KeySigner:
        return KeySigner(principal_of(OBSERVER), self.observer)

    @property
    def witness_signer(self) -> KeySigner:
        return KeySigner("test-observer-witness", self.witness)

    def at(self, moment: datetime) -> Witnessing:
        """The anchor as a fresh process reads it at ``moment``: new store object, same disk."""
        return self.anchor._replace(store=CheckpointStore(self.anchor.store.location), at=moment)


def _lines(keys: dict[str, Key], windows: dict[str, tuple[str, str]]) -> list[str]:
    def line(principal: str, name: str, namespaces: str) -> str:
        return signer_line(principal, keys[name], namespaces, windows.get(name))

    return [
        line("test-owner", "owner", f"{POLICY_NAMESPACE},{LOG_NAMESPACE}"),
        line(principal_of(OBSERVER), "observer", OBSERVATION_NAMESPACE),
        line("test-observer-witness", "witness", f"{ANCHOR_NAMESPACE},{CHECKPOINT_NAMESPACE}"),
        line(f"{principal_of(OBSERVER)}.rotated", "observer2", OBSERVATION_NAMESPACE),
        line(principal_of(OTHER_OBSERVER), "other", OBSERVATION_NAMESPACE),
        line("test-observer-unbound", "unbound", OBSERVATION_NAMESPACE),
        line(f"{principal_of(OBSERVER)}x", "lookalike", OBSERVATION_NAMESPACE),
        line(f"runner-app-{APP_ID}", "runner", RUNNER_IDENTITY_NAMESPACE),
        line(f"runner-app-{APP_ID}.rotated", "runner2", RUNNER_IDENTITY_NAMESPACE),
        line(f"runner-app-{APP_ID + 1}", "runner_foreign", RUNNER_IDENTITY_NAMESPACE),
        line("test-runner-unbound", "runner_unbound", RUNNER_IDENTITY_NAMESPACE),
    ]


def make_observer(
    tmp: Path,
    revoked: tuple[str, ...] = (),
    repository: str = REPO,
    windows: dict[str, tuple[str, str]] | None = None,
) -> ObserverRig:
    names = (
        "owner",
        "observer",
        "witness",
        "observer2",
        "other",
        "unbound",
        "lookalike",
        "runner",
        "runner2",
        "runner_foreign",
        "runner_unbound",
    )
    keys = {name: new_key(tmp / "keys", name) for name in names}
    lines = _lines(keys, windows or {})
    root = trust_root(tmp / "root", lines, tuple(keys[name] for name in revoked))
    bare = make_authority(tmp / "authority" / "observer.git")
    approved = LogBootstrap(
        repository=repository,
        purpose=ANCHOR_PURPOSE,
        nonce=sha256(f"observer:{tmp}".encode()).hexdigest(),
        witness_keys=(key_fingerprint(keys["witness"]),),
        authority=AuthorityLocator(remote=str(bare), ref=OBSERVER_REF),
    )
    raw = canonical_text(approved).encode()
    log = TrustedLog(raw, ssh_sign(keys["owner"], raw, LOG_NAMESPACE), root)
    (tmp / "store").mkdir(mode=0o700)
    anchor = Witnessing(log, CheckpointStore(tmp / "store"), OBSERVED)
    line = (repository, ANCHOR_PURPOSE, log_id_of(approved))
    build = write_build(tmp / "engine", registry_bytes(line), root.sha256)
    rig = ObserverRig(
        tmp,
        keys["owner"],
        keys["observer"],
        keys["witness"],
        keys["observer2"],
        keys["other"],
        keys["unbound"],
        keys["lookalike"],
        root,
        anchor,
        build,
        runner_keys={
            "runner": keys["runner"],
            "rotated": keys["runner2"],
            "foreign": keys["runner_foreign"],
            "unbound": keys["runner_unbound"],
        },
    )
    assert witness_checkpoint.bootstrap(anchor, rig.witness_signer).status == "bootstrapped"
    return rig


def observe_once(
    rig: ObserverRig,
    config: dict[str, Any] | None = None,
    end: datetime = OBSERVED,
    signer: KeySigner | None = None,
    sequence: int | None = None,
    app: AppIdentity = OBSERVER,
) -> tuple[ProtectionEvidence, SignedEvidence]:
    """One observer pass up to signing, as observer ``app``; not yet announced."""
    config = config or observer_config(app)
    table = responses(config)

    def get(path: str) -> tuple[int, Any]:
        return table.get(path, (404, {"message": "Not Found"}))

    numbering = (
        sequence or next_sequence(rig.at(end)),
        sha256(f"{end}:{sequence}".encode()).hexdigest(),
    )
    evidence = capture(observation_expectation(app), (get, config["grant"]), Clock(end), numbering)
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
        "now": now,
    }
    return Judging(**(fields | changes))


def judged(
    rig: ObserverRig,
    signed: SignedEvidence,
    evidence: ProtectionEvidence,
    send: Observation | None | str = "default",
    runner: RunnerRead | None | str = "default",
    **changes: Any,
) -> SignedProtectionVerdict:
    """AR7c-2's requirements with a send read made here, as the engine's recheck would pass it.

    Rule-level tests only. The read is a fixture observation handed straight
    to the private judge; only ``github_recheck`` supplies one in the engine,
    and ``test_forarbeider_github_trusted_recheck`` tests that path.
    """
    if send == "default":
        send = send_read(end=evidence.ended_at + timedelta(seconds=20))
    read = None if send is None else SendRead(send, expectation(), "")  # type: ignore[arg-type]
    if runner == "default":
        report = report_of(end=evidence.ended_at + timedelta(seconds=10))
        runner = runner_read(rig.runner_keys["runner"], report)
    return _judge(judging(rig, signed, evidence, **changes), read, runner)  # type: ignore[arg-type]
