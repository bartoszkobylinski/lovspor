"""AR7c-8 test support: one engine build for an execution rig and the AR7 world (#1071).

``execute`` needs both at once:

- the execution rig (``forarbeider_execution_support``): owner, bot and
  witness keys, its sealed plan and quarantine, and its AR7b-2 source log;
- AR7c-3/4A/5's world (``test_forarbeider_github_trusted_recheck.World``):
  the observer, its witness log, the reader configuration, the runner
  approval and the runner-identity keys.

Each makes its own engine build: a trust root and a witness-log registry,
pinned. A real engine has one. :func:`make_stage` therefore builds **one**:

- the trust root is the union of both signer lists (and both revocation
  lists), in the engine trust directory the reader configuration and the
  runner approval live in. The rig is built on it, so everything it seals
  names that root;
- the registry selects both logs: the rig's source log and the observer's
  log. The observer's log is re-read on the joined root; its owner's
  signature over its bootstrap is unchanged.

Keys are throwaway and the pins are set by ``monkeypatch``: nothing here is
production trust. Revoked or extra keys must be named when the stage is made,
because each log remembers the root it was read on.
"""

import dataclasses
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider import (
    github_runner_report,
    policy_trust,
    publication_path_b,
    witness_log_registry,
)
from lovspor.forarbeider.github_runner_report import load_runner_credentials
from lovspor.forarbeider.policy_trust import REVOKED_FILE, SIGNERS_FILE, load_trust_root
from lovspor.forarbeider.publication_execute import ExecutionOutcome, Simulation, execute
from lovspor.forarbeider.publication_repository_settings import ProtectionOffer
from lovspor.forarbeider.publication_sandbox import SimulatedGitHub
from lovspor.forarbeider.witness_log_registry import REGISTRY_FILE
from tests.unit import forarbeider_execution_support
from tests.unit.forarbeider_authorization_support import Key
from tests.unit.forarbeider_execution_support import (
    BOT,
    NOW,
    KeySigner,
    Rig,
    make_rig,
    settings_for,
)
from tests.unit.forarbeider_github_api_fixture import Pki
from tests.unit.forarbeider_github_observation_support import make_observer, publish_once
from tests.unit.forarbeider_github_runner_support import RUNNER
from tests.unit.forarbeider_log_selection_support import write_build
from tests.unit.forarbeider_runner_report_support import AppKey, RunnerSide
from tests.unit.test_forarbeider_github_trusted_recheck import World


@dataclasses.dataclass
class Stage:
    """The rig, the AR7 world on the same engine build, and the runner App on the fixture."""

    world: World
    rig: Rig
    key: AppKey
    path: str
    side: RunnerSide
    github: SimulatedGitHub
    patch: pytest.MonkeyPatch
    pushes: list[Any] = dataclasses.field(default_factory=list)

    def request(self, offered: Any = None) -> Any:
        """The rig's request for the engine-pinned runner, with the observer's offer."""
        _, evidence = publish_once(self.world.rig)
        offer = ProtectionOffer(evidence, self.world.rig.at(self.world.clock.now), offered)
        app = RUNNER if self.path == "A" else None
        settings = settings_for(self.path, app=app)
        inputs = self.rig.inputs._replace(settings=settings, protection=offer)
        return self.rig.request(inputs=inputs)

    def credentials(self, signing: str = "runner", key: AppKey | None = None) -> Any:
        """The runner's credentials, loaded from its key file as the runner would."""
        signer = KeySigner("runner", self.world.rig.runner_keys[signing])
        return load_runner_credentials(str((key or self.key).file), signer)

    def environment(self, **changes: Any) -> Simulation:
        fields: dict[str, Any] = {"clock": lambda: NOW, "runner": self.credentials()}
        if self.path == "A":
            fields["transport"] = self.github
        else:
            fields |= {"remote": self.rig.remote, "signer": KeySigner(BOT, self.rig.bot)}
        return Simulation(**(fields | changes))

    def execute(self, **changes: Any) -> ExecutionOutcome:
        return execute(self.request(), self.environment(**changes))

    def close(self) -> None:
        for server in self.world.servers:
            server.close()


def _joined_root(
    engine: Path, extra: list[str], revoked: tuple[Key, ...]
) -> Callable[..., policy_trust.TrustRoot]:
    """``_root`` for ``make_rig``: the rig's lines added to the engine's trust directory."""
    real = forarbeider_execution_support._root
    # Both worlds name their owner ``test-owner``; one root lists a principal once.
    listed = (engine / SIGNERS_FILE).read_text().splitlines(keepends=True)
    observer_signers = "".join(
        "test-observer-owner " + line.removeprefix("test-owner ")
        if line.startswith("test-owner ")
        else line
        for line in listed
    )
    observer_revoked = (engine / REVOKED_FILE).read_text()

    def joined(directory: Path, *keys: Any, **kwargs: Any) -> policy_trust.TrustRoot:
        real(directory, *keys, **kwargs)
        lines = (directory / SIGNERS_FILE).read_text() + "".join(f"{x}\n" for x in extra)
        (engine / SIGNERS_FILE).write_text(observer_signers + lines, "ascii")
        dropped = "".join(f"{k.public}\n" for k in revoked)
        rig_revoked = (directory / REVOKED_FILE).read_text()
        (engine / REVOKED_FILE).write_text(observer_revoked + rig_revoked + dropped, "ascii")
        return load_trust_root(engine)

    return joined


def make_stage(
    tmp: Path,
    pki: Pki,
    key: AppKey,
    patch: pytest.MonkeyPatch,
    path: str = "A",
    extra: Callable[[Any], list[str]] | None = None,
    revoke: tuple[str, ...] = (),
) -> Stage:
    """One engine build for both; ``extra`` adds signer lines, ``revoke`` revokes runner keys."""
    world = World(make_observer(tmp / "observer"), pki, patch)
    engine = world.rig.tmp / "root"
    lines = extra(world.rig) if extra is not None else []
    revoked = tuple(world.rig.runner_keys[name] for name in revoke)
    patch.setattr(forarbeider_execution_support, "_root", _joined_root(engine, lines, revoked))
    rig = make_rig(tmp / "rig", path)
    root = rig.root
    observer = world.rig.anchor
    world.rig = dataclasses.replace(
        world.rig, root=root, anchor=observer._replace(log=observer.log._replace(root=root))
    )
    rig_registry = (Path(witness_log_registry._DIRECTORY) / REGISTRY_FILE).read_bytes()
    observer_registry = (world.rig.build.directory / REGISTRY_FILE).read_bytes()
    build = write_build(tmp / "engine", observer_registry + rig_registry, root.sha256)
    patch.setattr(witness_log_registry, "_DIRECTORY", build.directory)
    patch.setattr(witness_log_registry, "ENGINE_LOG_REGISTRY_SHA256", build.registry_sha256)
    patch.setattr(policy_trust, "ENGINE_TRUST_ROOT_SHA256", root.sha256)
    side = RunnerSide(key, world.clock)
    world.api.other = side
    patch.setattr(github_runner_report, "_CLOCK", world.clock)
    stage = Stage(
        world, rig, key, path, side, SimulatedGitHub(head_oid=rig.base, identity=RUNNER), patch
    )
    real = publication_path_b.push

    def push(*args: Any) -> Any:
        stage.pushes.append(args)
        return real(*args)

    patch.setattr(publication_path_b, "push", push)
    return stage
