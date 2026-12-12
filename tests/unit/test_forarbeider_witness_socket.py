"""M9-3: the runner reaches the witness service over a real Unix socket (design §3, §6).

The service runs in a thread behind :func:`lovspor.witness_socket.serve`; the
runner's :class:`PinnedAnchorWitness` submits through :class:`RemoteChannel`.
Replies are the stored bytes, refusals keep their AR5 status, and a socket
that cannot be reached refuses with nothing written and no fallback.
"""

import ast
import os
import shutil
import socket
import stat
import tempfile
import threading
from collections.abc import Iterator
from functools import partial
from pathlib import Path
from typing import NamedTuple

import pytest

from lovspor import witness_socket
from lovspor.forarbeider.control_plane_anchor_models import anchor_digest
from lovspor.forarbeider.control_plane_witness import WitnessRefusedError, key_of
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.pinned_anchor_witness import PinnedAnchorWitness
from lovspor.forarbeider.policy_trust import (
    ANCHOR_NAMESPACE,
    CHECKPOINT_NAMESPACE,
    LOG_NAMESPACE,
    TrustRoot,
)
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.witness_checkpoint import current
from lovspor.forarbeider.witness_wire import UNREADABLE, RemoteChannel, answer
from lovspor.witness_socket import MAX_FRAME, SocketModes, WitnessSocketError, request, serve
from tests.unit.forarbeider_authorization_support import new_key, signer_line, trust_root
from tests.unit.forarbeider_execution_support import WITNESS
from tests.unit.forarbeider_pinned_witness_support import (
    Keys,
    Pinned,
    genesis_anchor,
    memory_anchors_log,
    pinned_witness,
)
from tests.unit.test_forarbeider_control_plane_anchor import REPOSITORY

pytestmark = pytest.mark.usefixtures("pre_mutation_recheck_passes")

SCOPE = "d" * 64
REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def trusted_keys(tmp_path_factory: pytest.TempPathFactory) -> tuple[Keys, TrustRoot]:
    tmp = tmp_path_factory.mktemp("keys")
    owner, witness = new_key(tmp, "owner"), new_key(tmp, "witness")
    lines = [
        signer_line(WITNESS, witness, f"{ANCHOR_NAMESPACE},{CHECKPOINT_NAMESPACE}"),
        signer_line("test-owner", owner, LOG_NAMESPACE),
    ]
    return Keys(owner, witness), trust_root(tmp / "root", lines)


class Served(NamedTuple):
    pinned: Pinned
    socket: Path
    runner: PinnedAnchorWitness


@pytest.fixture
def short_dir() -> Iterator[Path]:
    """A directory with a short path: a Unix socket's path is limited to about 100 bytes."""
    folder = Path(tempfile.mkdtemp(prefix="lw-"))
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture
def served(
    tmp_path: Path, short_dir: Path, trusted_keys: tuple[Keys, TrustRoot]
) -> Iterator[Served]:
    keys, root = trusted_keys
    pinned = pinned_witness(
        tmp_path / "store", memory_anchors_log(keys, root, REPOSITORY), keys.witness
    )
    path = short_dir / "witness.sock"
    stop = threading.Event()
    modes = SocketModes(0o660, os.getgid())
    server = threading.Thread(
        target=serve, args=(path, partial(answer, pinned.service), stop, modes)
    )
    server.start()
    while not path.exists():
        stop.wait(0.01)
    channel = RemoteChannel(partial(request, path))
    runner = PinnedAnchorWitness(pinned.witness.location, pinned.witnessing, channel)
    try:
        yield Served(pinned, path, runner)
    finally:
        stop.set()
        server.join(timeout=10)


def test_the_runner_submits_over_the_socket_and_reads_the_stored_bytes(served: Served) -> None:
    anchor = genesis_anchor("stop_latch", SCOPE)

    witnessed = served.runner.submit(anchor)
    again = served.runner.submit(anchor)

    stored = served.runner.history(key_of(anchor))
    assert stored == (canonical_text(witnessed).encode(),)
    assert canonical_text(again) == canonical_text(witnessed)


def test_a_service_refusal_crosses_the_socket_unchanged(served: Served) -> None:
    first = genesis_anchor("budget_ledger", SCOPE)
    served.runner.submit(first)
    stale = genesis_anchor("budget_ledger", SCOPE, genesis_anchor("budget_ledger", "e" * 64))

    with pytest.raises(ForarbeiderRefusedError) as caught:
        served.runner.submit(stale)

    assert caught.value.detail == "anchor_head_moved"


def test_a_correspondence_refusal_keeps_its_ar5_status(served: Served) -> None:
    anchor = genesis_anchor("control_history", SCOPE)
    served.runner.submit(anchor)
    for record in served.pinned.witness.location.rglob("000001.json"):
        record.unlink()

    with pytest.raises(WitnessRefusedError) as caught:
        served.runner.submit(genesis_anchor("control_history", "f" * 64))

    assert (caught.value.status, caught.value.why) == (
        "anchor_rolled_back",
        "pinned_anchor_missing",
    )


def test_an_unreachable_socket_refuses_without_fallback(served: Served) -> None:
    channel = RemoteChannel(partial(request, served.socket.with_name("absent.sock")))
    runner = PinnedAnchorWitness(served.pinned.witness.location, served.pinned.witnessing, channel)

    with pytest.raises(ForarbeiderRefusedError, match="anchor_store_unavailable"):
        runner.submit(genesis_anchor("recovery_receipts", SCOPE))

    assert not list(served.pinned.witness.location.rglob("*.json"))


def test_a_request_that_is_not_a_canonical_anchor_is_refused(served: Served) -> None:
    anchor = genesis_anchor("stop_latch", SCOPE)
    pretty = canonical_text(anchor).encode().replace(b",", b", ")

    reply = request(served.socket, pretty)

    assert UNREADABLE.encode() in reply
    assert not list(served.pinned.witness.location.rglob("*.json"))


def test_a_reply_that_is_not_canonical_refuses(served: Served) -> None:
    channel = RemoteChannel(lambda payload: request(served.socket, payload) + b" ")

    with pytest.raises(ForarbeiderRefusedError, match="anchor_store_unavailable"):
        channel.submit(genesis_anchor("workspace_writer", SCOPE))


def test_an_oversized_frame_is_closed_unanswered(served: Served) -> None:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(10)
        connection.connect(str(served.socket))
        connection.sendall((MAX_FRAME + 1).to_bytes(4, "big"))
        assert connection.recv(4) == b""

    assert served.runner.submit(genesis_anchor("stop_latch", SCOPE)) is not None


def test_the_socket_is_group_read_write_only(served: Served) -> None:
    status = served.socket.lstat()

    assert stat.S_ISSOCK(status.st_mode)
    assert stat.S_IMODE(status.st_mode) == 0o660
    assert status.st_gid == os.getgid()


def test_serve_refuses_a_path_that_is_not_a_socket(short_dir: Path) -> None:
    path = short_dir / "plain"
    path.write_text("not a socket")

    with pytest.raises(WitnessSocketError, match="not a socket"):
        serve(path, lambda payload: payload, threading.Event())

    assert path.read_text() == "not a socket"


def test_a_digest_pinned_through_the_socket_is_in_the_log_once(served: Served) -> None:
    anchor = genesis_anchor("quarantine_ledger", SCOPE)
    for _ in range(3):
        served.runner.submit(anchor)

    entries = [c.entry_sha256 for c in current(served.pinned.witnessing).chain[1:]]
    assert entries == [anchor_digest(anchor)]


def test_the_socket_module_stays_outside_the_trust_package() -> None:
    source = (REPO_ROOT / "src/lovspor/witness_socket.py").read_text(encoding="utf-8")
    imported = {
        alias.name if isinstance(node, ast.Import) else node.module or ""
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
    }

    assert not [name for name in imported if name.startswith("lovspor.forarbeider")]
    assert witness_socket.__name__ == "lovspor.witness_socket"


def test_the_socket_path_appears_only_once_the_server_listens(short_dir: Path) -> None:
    """A client that connects the moment the path exists is answered (regression: the path
    used to appear at ``bind``, before ``listen``, and such a client was refused)."""
    for round_ in range(30):
        path = short_dir / f"s{round_}.sock"
        stop = threading.Event()
        server = threading.Thread(target=serve, args=(path, lambda payload: payload, stop))
        server.start()
        try:
            while not path.exists():
                pass
            assert request(path, b"ping") == b"ping"
        finally:
            stop.set()
            server.join(timeout=10)
