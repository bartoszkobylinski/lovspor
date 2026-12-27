"""The law does not wait for its vectors (ADR-0004, ADR-0006 §5).

Embeddings are bought from a paid service, and a run may be unable to buy them:
the service is down, or the cost guard finds the purchase too large. Only the
purchase is then refused. The text is written, committed and pushed as on a run
without a key, and each document whose vectors were not made says so in its
manifest record (``embedding_hash`` empty). A later run that may pay makes them
up through the ordinary repair.

What costs nothing is not refused: when a started adapter may buy nothing more, a
document whose every section keeps its words still carries the vectors it has.
"""

import logging
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from math import inf
from pathlib import Path
from time import monotonic

import httpx
import numpy as np
from pydantic import BaseModel, ConfigDict

from lovspor.embeddings.model import EmbeddingModel
from lovspor.embeddings.provider import UNKNOWN_SPACE_ID, space_id_of
from lovspor.errors import (
    EmbeddingBudgetError,
    EmbeddingResponseError,
    EmbeddingUnavailableError,
    LovsporError,
    MassReembedError,
)
from lovspor.storage.manifest import ManifestRecord
from lovspor.sync.delta_embed import EmbeddingTarget, embedding_target
from lovspor.sync.document_io import embeddings_path

logger = logging.getLogger(__name__)

REFUSALS = (
    httpx.HTTPError,
    EmbeddingBudgetError,
    EmbeddingResponseError,
    EmbeddingUnavailableError,
    MassReembedError,
)
"""What keeps a run from buying vectors. A refused cache entry (#802) is not
here: it says that stored data is wrong, and stops the run as before."""

_ABOUT_THE_REQUEST = frozenset({400, 413, 422})
"""Answers that turn down what was sent, not the caller: another document may pass."""

_REFUSED_DOCUMENTS_LIMIT = 10
"""Documents refused one by one before the service itself is taken to refuse."""

_FAILED_REQUESTS_LIMIT = 3
"""Documents whose request fails before the service is taken to be down. It is not one
only: a request that times out every night would hide every waiting document behind it."""

_BUYING_MINUTES = 45
"""How long a run buys. The workflow ends the sync after 105 minutes, and a sync that is
ended publishes nothing: a service that answers slowly must not take the law with it."""

_SIDECAR_STAMPS = (
    "embedding_space",
    "embedding_space_id",
    "embedding_input_hash",
    "embedding_sidecar_sha256",
)


class WaitingVectors(BaseModel):
    """Current documents published without vectors of their current text, and why."""

    model_config = ConfigDict(frozen=True)

    documents: int = 0
    reason: str | None = None


class _NothingForSaleError(LovsporError):
    """The run stopped buying earlier; why is already noted."""


class _ClosedEmbedder:
    """The run's adapter after a refusal: it names its space and sells nothing."""

    def __init__(self, inner: EmbeddingModel) -> None:
        self._inner = inner

    def encode(self, texts: list[str]) -> np.ndarray:
        raise _NothingForSaleError

    def get_dimension(self) -> int:
        return self._inner.get_dimension()

    @property
    def space_id(self) -> str:
        return space_id_of(self._inner) or UNKNOWN_SPACE_ID

    @property
    def descriptor(self) -> str | None:
        descriptor = getattr(self._inner, "descriptor", None)
        return descriptor if isinstance(descriptor, str) else None


class VectorSupply:
    """The run's embedding adapter, and what became of the documents it was asked for."""

    def __init__(self, embedder: EmbeddingModel | None = None, *, hurry: bool = True) -> None:
        self._adapter = embedder
        self._buys_until = monotonic() + (_BUYING_MINUTES * 60 if hurry else inf)
        self.closed = False
        """The run buys nothing more."""
        self._refused: Counter[int] = Counter()
        self.target: EmbeddingTarget | None = embedding_target(embedder)
        self.refusals: list[str] = []
        self.tonight: frozenset[str] = frozenset()
        """Documents the write loops embed or remove: the repair leaves them alone."""
        self.left: set[str] = set()
        """Documents this run was refused vectors for."""

    @classmethod
    def opened(cls, load: Callable[[], EmbeddingModel | None], *, hurry: bool) -> "VectorSupply":
        """The supply of the adapter ``load`` gives, closed when that cannot start.

        ``hurry`` ends the buying in time for the workflow to publish the text.
        """
        try:
            return cls(load(), hurry=hurry)
        except REFUSALS as refusal:
            supply = cls()
            supply.refuse(refusal)
            return supply

    @property
    def embedder(self) -> EmbeddingModel | None:
        """What writes the next document; once closed, only rows that cost nothing."""
        if self._adapter is None or not self.closed:
            return self._adapter
        return _ClosedEmbedder(self._adapter)

    def note(self, refusal: Exception, doc_id: str | None = None) -> None:
        """Remember why vectors are missing; the rest of the run may still buy."""
        if (reason := _public_reason(refusal, doc_id)) not in self.refusals:
            self.refusals.append(reason)
        logger.warning("text is published without these vectors: %r", refusal)

    def refuse(self, refusal: Exception) -> None:
        """Buy nothing more in this run: a failing service is not asked again per document."""
        self.note(refusal)
        self.closed = True

    def reopen(self) -> None:
        """Start tonight's documents afresh: what ended the repair may concern only that.

        It meets the same waiting documents every night, and a request that times out
        says little about the next.
        """
        self._refused.clear()
        self.closed = False

    def attempt[T](self, doc_id: str, buy: Callable[[EmbeddingModel], T]) -> T | None:
        """``buy`` with the run's adapter; ``None`` when the vectors are refused."""
        self._stop_buying_in_time()
        embedder = self.embedder
        if embedder is None:
            return None
        try:
            return buy(embedder)
        except _NothingForSaleError:
            pass
        except REFUSALS as refusal:
            self._refuse_one(doc_id, refusal)
        self.left.add(doc_id)
        return None

    def or_text_only[T](self, doc_id: str, write: Callable[[EmbeddingModel | None], T]) -> T:
        """``write`` with vectors, or once more without them when they are refused."""
        written = self.attempt(doc_id, write)
        return write(None) if written is None else written

    def waiting(self, documents: Mapping[str, ManifestRecord]) -> WaitingVectors:
        """What the run leaves without vectors.

        A corpus built without a provider and without any vector is that way on
        purpose and waits for nothing; one that carries vectors lost its key (#344).
        """
        current = {i: record for i, record in documents.items() if record.status == "current"}
        behind = sum(r.embedding_hash != r.xml_hash or i in self.left for i, r in current.items())
        if behind and self.refusals:
            return WaitingVectors(documents=behind, reason=" ".join(self.refusals))
        if behind and self.embedder is None and _carries_vectors(current.values()):
            return WaitingVectors(documents=behind, reason="no embedding provider is configured")
        return WaitingVectors()

    def _stop_buying_in_time(self) -> None:
        if self._adapter is not None and not self.closed and monotonic() > self._buys_until:
            spent = f"the run has bought vectors for {_BUYING_MINUTES} minutes"
            self.refuse(EmbeddingUnavailableError(f"{spent}; the rest waits for a later run."))

    def _refuse_one(self, doc_id: str, refusal: Exception) -> None:
        """Go on to the next document as long as the refusal may concern only this one."""
        limit = _refusals_allowed(refusal)
        self.note(refusal, doc_id if limit > 1 else None)
        self._refused[limit] += 1
        self.closed = self.closed or self._refused[limit] >= limit


def keep_older_sidecar(
    repo: Path, record: ManifestRecord, prior: ManifestRecord | None
) -> ManifestRecord:
    """``record``, naming the sidecar that a text-only write leaves at its address.

    The file still holds what it held: vectors of the document's earlier text.
    It keeps the identity it was written with, so search can go on using it;
    ``embedding_hash`` stays empty, so nothing claims it was built from the
    current text. At a new address there is no such file.
    """
    if record.embedding_hash is not None or prior is None:
        return record
    sidecar = embeddings_path(repo, record.source_dataset, str(record.slug))
    if prior.markdown_path != record.markdown_path or not sidecar.exists():
        return record
    return record.model_copy(update={name: getattr(prior, name) for name in _SIDECAR_STAMPS})


def _refusals_allowed(refusal: Exception) -> int:
    """How many documents may be refused like this before the run buys nothing more.

    The next document may pass where the service cannot read a request, answers with
    something else than vectors, or where one re-pay is above what the guard left. A
    wrong key, an empty account or a used-up budget is the same for all of them.
    """
    if isinstance(refusal, EmbeddingResponseError | MassReembedError):
        return _REFUSED_DOCUMENTS_LIMIT
    if isinstance(refusal, httpx.HTTPStatusError):
        if refusal.response.status_code in _ABOUT_THE_REQUEST:
            return _REFUSED_DOCUMENTS_LIMIT
        return _FAILED_REQUESTS_LIMIT if refusal.response.is_server_error else 1
    return _FAILED_REQUESTS_LIMIT if isinstance(refusal, httpx.TransportError) else 1


def _public_reason(refusal: Exception, doc_id: str | None = None) -> str:
    """The refusal in words fit for a public issue: a provider's own text may quote the key."""
    name, of = type(refusal).__name__, f" for {doc_id}" if doc_id else ""
    if isinstance(refusal, httpx.HTTPStatusError):
        return f"{name}: the embedding service answered {refusal.response.status_code}{of}."
    if isinstance(refusal, httpx.HTTPError):
        return f"{name}: the embedding service could not be reached{of}."
    return f"{name}{of}: {refusal}"


def _carries_vectors(records: Iterable[ManifestRecord]) -> bool:
    return any(r.embedding_hash or r.embedding_space_id for r in records)
