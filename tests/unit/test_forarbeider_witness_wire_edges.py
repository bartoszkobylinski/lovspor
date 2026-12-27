"""Framing and malformed replies at the witness transport boundary."""

import socket
import threading

import pytest

from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.witness_wire import RemoteChannel, WitnessReply
from lovspor.witness_socket import MAX_FRAME, WitnessSocketError, receive_frame, send_frame
from tests.unit.forarbeider_pinned_witness_support import genesis_anchor


@pytest.mark.parametrize("payload", [b"", b"x" * MAX_FRAME])
def test_frame_accepts_empty_and_maximum_payloads(payload: bytes) -> None:
    sender, receiver = socket.socketpair()
    with sender, receiver:
        # Send in a thread so the maximum frame does not depend on socket buffer size.
        thread = threading.Thread(target=send_frame, args=(sender, payload))
        thread.start()
        assert receive_frame(receiver) == payload
        thread.join(timeout=10)
        assert not thread.is_alive()


@pytest.mark.parametrize("frame", [b"\x00\x00", b"\x00\x00\x00\x03ab"])
def test_incomplete_frame_is_refused(frame: bytes) -> None:
    sender, receiver = socket.socketpair()
    with sender, receiver:
        sender.sendall(frame)
        sender.shutdown(socket.SHUT_WR)
        with pytest.raises(WitnessSocketError, match="closed inside a frame"):
            receive_frame(receiver)


@pytest.mark.parametrize("reply", [b"not json", canonical_text(WitnessReply()).encode()])
def test_invalid_or_empty_reply_fails_closed(reply: bytes) -> None:
    channel = RemoteChannel(lambda _payload: reply)

    with pytest.raises(ForarbeiderRefusedError, match="anchor_store_unavailable"):
        channel.submit(genesis_anchor("stop_latch", "d" * 64))
