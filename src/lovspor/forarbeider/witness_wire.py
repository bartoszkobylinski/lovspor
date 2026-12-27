"""M9-3: what crosses the runner-to-witness channel, and how each end reads it (§6).

The request is the anchor's canonical bytes; the reply is a canonical
:class:`WitnessReply`, holding either the witnessed anchor exactly as stored
or the service's refusal with its AR5 status. The transport (a Unix socket,
:mod:`lovspor.witness_socket`) stays outside this package: :class:`RemoteChannel`
takes any ``send`` that delivers bytes and raises ``ConnectionError`` when it
cannot, and :func:`answer` is the service's side of one exchange.

Nothing here falls back: a channel that cannot be reached, or a reply that is
not exactly a canonical reply, refuses as an unavailable store.
"""

from collections.abc import Callable
from typing import Literal

from pydantic import ValidationError

from lovspor.forarbeider.anchor_witness_service import AnchorWitnessService
from lovspor.forarbeider.control_plane_anchor_models import (
    ControlPlaneAnchor,
    Status,
    WitnessedAnchor,
)
from lovspor.forarbeider.control_plane_witness import WitnessRefusedError, unavailable
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.version_models import Frozen, canonical_text

UNREADABLE = "witness_request_unreadable"


class WitnessReply(Frozen):
    """The service's answer: the witnessed anchor, or its refusal."""

    schema_version: Literal[1] = 1
    record_type: Literal["forarbeider_witness_reply"] = "forarbeider_witness_reply"
    witnessed: WitnessedAnchor | None = None
    refusal: RefusalReason | None = None
    detail: str | None = None
    status: Status | None = None


def _encoded(reply: WitnessReply) -> bytes:
    return canonical_text(reply).encode()


def _refusal(error: ForarbeiderRefusedError) -> WitnessReply:
    if isinstance(error, WitnessRefusedError):
        return WitnessReply(refusal=error.reason, detail=error.why, status=error.status)
    return WitnessReply(refusal=error.reason, detail=error.detail)


def answer(service: AnchorWitnessService, request: bytes) -> bytes:
    """The service's reply to one request: only a canonical anchor is submitted."""
    try:
        anchor = ControlPlaneAnchor.model_validate_json(request)
    except ValidationError:
        anchor = None
    if anchor is None or canonical_text(anchor).encode() != request:
        return _encoded(WitnessReply(refusal=RefusalReason.RELEASE_NOT_ELIGIBLE, detail=UNREADABLE))
    try:
        return _encoded(WitnessReply(witnessed=service.submit(anchor)))
    except ForarbeiderRefusedError as error:
        return _encoded(_refusal(error))


def _reply(raw: bytes) -> WitnessReply | None:
    try:
        reply = WitnessReply.model_validate_json(raw)
    except ValidationError:
        return None
    return reply if _encoded(reply) == raw else None


class RemoteChannel:
    """The runner's end: one anchor out, the stored witnessed anchor or the refusal back."""

    __slots__ = ("_send",)

    def __init__(self, send: Callable[[bytes], bytes]) -> None:
        self._send = send

    def submit(self, anchor: ControlPlaneAnchor) -> WitnessedAnchor:
        """Raises the service's refusal as it was given, or ``anchor_store_unavailable``."""
        try:
            reply = _reply(self._send(canonical_text(anchor).encode()))
        except ConnectionError as error:
            raise unavailable() from error
        if reply is None or (reply.witnessed is None) == (reply.refusal is None):
            raise unavailable()
        if reply.witnessed is not None:
            return reply.witnessed
        if reply.status is not None:
            raise WitnessRefusedError(reply.status, reply.detail or "")
        reason = reply.refusal or RefusalReason.RELEASE_NOT_ELIGIBLE
        raise ForarbeiderRefusedError(reason, reply.detail or "")
