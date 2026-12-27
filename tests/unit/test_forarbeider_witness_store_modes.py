"""M9-3: the production witness's store permissions and the runner's read-only view (§3, §10).

The production witness creates its directories ``0750`` and its records
``0640`` with the configured group, keeps its locks ``0600``, and refuses to
start on a store others can write or a key others can read. The runner reads
without any lock and without write access. The real account split (the runner
cannot create, write, rename or delete; cannot list the key directory) is the
owner's check on the Mac mini (runbook R8), not this test's.
"""

import fcntl
import os
import shutil
import stat
import threading
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path

import pytest

from lovspor.forarbeider.anchor_witness_service import AnchorWitnessService, ServiceConfig
from lovspor.forarbeider.control_plane_witness import (
    OfflineAnchorWitness,
    WitnessRefusedError,
    key_of,
)
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_trust import (
    ANCHOR_NAMESPACE,
    CHECKPOINT_NAMESPACE,
    LOG_NAMESPACE,
    TrustRoot,
)
from lovspor.forarbeider.store_modes import StoreModes, production
from tests.unit.forarbeider_authorization_support import new_key, signer_line, trust_root
from tests.unit.forarbeider_execution_support import WITNESS, KeySigner
from tests.unit.forarbeider_pinned_witness_support import (
    Keys,
    Pinned,
    Setup,
    genesis_anchor,
    memory_anchors_log,
    pinned_witness,
)
from tests.unit.test_forarbeider_control_plane_anchor import REPOSITORY

SCOPE = "c" * 64
GROUP = os.getgid()


@pytest.fixture(scope="module")
def trusted_keys(tmp_path_factory: pytest.TempPathFactory) -> tuple[Keys, TrustRoot]:
    tmp = tmp_path_factory.mktemp("keys")
    owner, witness = new_key(tmp, "owner"), new_key(tmp, "witness")
    lines = [
        signer_line(WITNESS, witness, f"{ANCHOR_NAMESPACE},{CHECKPOINT_NAMESPACE}"),
        signer_line("test-owner", owner, LOG_NAMESPACE),
    ]
    return Keys(owner, witness), trust_root(tmp / "root", lines)


@contextmanager
def _umask(mask: int) -> Iterator[None]:
    previous = os.umask(mask)
    try:
        yield
    finally:
        os.umask(previous)


def _make(tmp: Path, keys: tuple[Keys, TrustRoot], modes: StoreModes) -> Pinned:
    owned, root = keys
    log = memory_anchors_log(owned, root, REPOSITORY)
    return pinned_witness(tmp / "store", log, owned.witness, Setup(modes=modes))


@pytest.fixture
def pinned(tmp_path: Path, trusted_keys: tuple[Keys, TrustRoot]) -> Pinned:
    with _umask(0o077):
        made = _make(tmp_path, trusted_keys, production(GROUP))
        made.service.submit(genesis_anchor("stop_latch", SCOPE))
    return made


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.lstat().st_mode)


def _service_key(tmp: Path, keys: tuple[Keys, TrustRoot]) -> Path:
    folder = tmp / "witness-key"
    folder.mkdir(mode=0o700)
    key = folder / "witness"
    shutil.copyfile(keys[0].witness.path, key)
    key.chmod(0o600)
    return key


def _config(pinned: Pinned, key: Path) -> ServiceConfig:
    return pinned.service._config._replace(key=key)


# --- production modes ---------------------------------------------------------------------------


def test_the_production_witness_writes_0750_directories_and_0640_records(pinned: Pinned) -> None:
    anchors, checkpoints = pinned.witness.location, pinned.witnessing.store.location
    folders = [p for p in (*anchors.rglob("*"), *checkpoints.rglob("*")) if p.is_dir()]
    records = [*anchors.rglob("*.json"), *checkpoints.rglob("*.json")]

    assert folders and len(records) >= 3
    assert {_mode(folder) for folder in folders} == {0o750}
    assert {_mode(record) for record in records} == {0o640}
    assert {p.lstat().st_gid for p in (*folders, *records)} == {GROUP}


def test_the_production_witness_keeps_its_locks_0600(pinned: Pinned) -> None:
    anchors, checkpoints = pinned.witness.location, pinned.witnessing.store.location
    locks = [anchors / ".service.lock", anchors / ".witness.lock", checkpoints / ".store.lock"]

    assert {_mode(lock) for lock in locks} == {0o600}


def test_the_offline_witness_stays_private(
    tmp_path: Path, trusted_keys: tuple[Keys, TrustRoot]
) -> None:
    store = tmp_path / "offline"
    store.mkdir(mode=0o700)
    with _umask(0o022):
        OfflineAnchorWitness(store, KeySigner(WITNESS, trusted_keys[0].witness)).submit(
            genesis_anchor("budget_ledger", SCOPE)
        )

    assert {_mode(p) for p in store.rglob("*") if p.is_dir()} == {0o700}
    assert {_mode(p) for p in store.rglob("*.json")} == {0o600}


# --- startup checks -----------------------------------------------------------------------------


def test_a_safe_store_and_key_start_the_service(
    pinned: Pinned, tmp_path: Path, trusted_keys: tuple[Keys, TrustRoot]
) -> None:
    key = _service_key(tmp_path, trusted_keys)

    service = AnchorWitnessService.start(_config(pinned, key), pinned.service._signer)

    assert isinstance(service, AnchorWitnessService)


@pytest.mark.parametrize("where", ["anchors", "anchors-family", "checkpoints"])
def test_a_store_others_can_write_refuses_to_start(
    pinned: Pinned, tmp_path: Path, trusted_keys: tuple[Keys, TrustRoot], where: str
) -> None:
    key = _service_key(tmp_path, trusted_keys)
    target = {
        "anchors": pinned.witness.location,
        "anchors-family": pinned.witness.location / "stop_latch",
        "checkpoints": pinned.witnessing.store.location,
    }[where]
    target.chmod(0o770)

    with pytest.raises(ForarbeiderRefusedError, match="witness_store_unsafe"):
        AnchorWitnessService.start(_config(pinned, key), pinned.service._signer)


@pytest.mark.parametrize("damage", ["key-0644", "key-0400", "folder-0755", "symlink", "missing"])
def test_a_key_others_can_reach_refuses_to_start(
    pinned: Pinned, tmp_path: Path, trusted_keys: tuple[Keys, TrustRoot], damage: str
) -> None:
    key = _service_key(tmp_path, trusted_keys)
    if damage == "key-0644":
        key.chmod(0o644)
    elif damage == "key-0400":
        key.chmod(0o400)
    elif damage == "folder-0755":
        key.parent.chmod(0o755)
    elif damage == "symlink":
        moved = key.with_name("real")
        key.rename(moved)
        key.symlink_to(moved)
    else:
        key.unlink()

    with pytest.raises(ForarbeiderRefusedError, match="witness_key_unsafe"):
        AnchorWitnessService.start(_config(pinned, key), pinned.service._signer)


def test_a_missing_store_refuses_to_start(
    pinned: Pinned, tmp_path: Path, trusted_keys: tuple[Keys, TrustRoot]
) -> None:
    key = _service_key(tmp_path, trusted_keys)
    config = _config(pinned, key)._replace(anchors=tmp_path / "absent")

    with pytest.raises(ForarbeiderRefusedError, match="witness_store_unavailable"):
        AnchorWitnessService.start(config, pinned.service._signer)


# --- the runner's view --------------------------------------------------------------------------


def _locks(pinned: Pinned) -> list[Path]:
    anchors, checkpoints = pinned.witness.location, pinned.witnessing.store.location
    return [anchors / ".service.lock", anchors / ".witness.lock", checkpoints / ".store.lock"]


def test_the_runner_reads_while_the_witness_holds_every_lock(pinned: Pinned) -> None:
    anchor = genesis_anchor("stop_latch", SCOPE)
    found: list[tuple[bytes, ...]] = []
    with ExitStack() as held:
        for lock in _locks(pinned):
            descriptor = os.open(lock, os.O_RDWR)
            held.callback(os.close, descriptor)
            fcntl.flock(descriptor, fcntl.LOCK_EX)
        reader = threading.Thread(
            target=lambda: found.append(pinned.witness.history(key_of(anchor)))
        )
        reader.start()
        reader.join(timeout=30)

        assert not reader.is_alive()
    assert len(found[0]) == 1


def test_the_runner_reads_a_store_it_cannot_write(pinned: Pinned) -> None:
    trees = (pinned.witness.location, pinned.witnessing.store.location)
    paths = [p for tree in trees for p in (tree, *tree.rglob("*"))]
    try:
        for path in sorted(paths, key=lambda p: len(p.parts), reverse=True):
            path.chmod(0o550 if path.is_dir() else 0o440)

        history = pinned.witness.history(key_of(genesis_anchor("stop_latch", SCOPE)))
    finally:
        for path in paths:
            path.chmod(0o750 if path.is_dir() else 0o640)

    assert len(history) == 1


def test_the_runner_refuses_a_store_others_can_write(pinned: Pinned) -> None:
    (pinned.witness.location / "stop_latch").chmod(0o770)

    with pytest.raises(WitnessRefusedError) as caught:
        pinned.witness.history(key_of(genesis_anchor("stop_latch", SCOPE)))

    assert (caught.value.status, caught.value.why) == ("store_unavailable", "anchor_store_unsafe")
