"""OpenAI Embeddings client with token-aware truncation and resilient batching.

Replaces the earlier sentence-transformers-based ``JinaModel`` after
the Sprint 9 PR-A → PR-B benchmark showed ``text-embedding-3-large``
beating ``nb-sbert-v2-large`` by **+24% Recall@5** on the lovverk
corpus over 47 realistic queries
(``benchmarks/embedding_comparison/results-2026-04-30.md``).

The trade-off (paid API, network dependency) was accepted because:

- $5-15/year ongoing cost is trivial for a solo project
- Norwegian law text is publicly available, so privacy is not a concern
- OpenAI API has been more stable than the supply-chain risk of
  ``trust_remote_code=True`` model loading

Why tiktoken-aware truncation: ``text-embedding-3`` has a hard 8191
token input limit. Char-based heuristics (the path used by the
benchmark) hit the limit on enumerative sections — EU regulation
lists, chemical substance tables — where Norwegian compound words
pack ~1.5 chars/token instead of the average ~3.6. ``tiktoken``
truncates by exact token count, eliminating the recursive
split-on-failure path entirely.

Why sync httpx instead of openai-python: keeps the dependency tree
small (the engine and MCP server only need httpx, which is already a
core dep for the Lovdata client). The ``openai`` package pulls in
its own dependency cluster we don't otherwise use.
"""

from collections.abc import Iterator
from functools import lru_cache
from typing import Any, Protocol, runtime_checkable

import httpx
import numpy as np
import tiktoken

from lovspor.embeddings.billing import BillableTokens
from lovspor.embeddings.provider import (
    DEFAULT_DIMENSION,
    DEFAULT_MODEL_NAME,
    EmbeddingConfig,
)
from lovspor.embeddings.provider import (
    OPENAI_ENDPOINT as _ENDPOINT,
)
from lovspor.errors import EmbeddingResponseError, EmbeddingUnavailableError

__all__ = [
    "DEFAULT_DIMENSION",
    "DEFAULT_MODEL_NAME",
    "EmbeddingModel",
    "OpenAIEmbedder",
    "count_input_tokens",
    "request_bounds",
    "split_to_token_chunks",
]

_FALLBACK_ENCODING = "cl100k_base"
"""Tokenizer for a model name tiktoken has never heard of.

Reachable only once the model name is configurable: ``encoding_for_model``
raises ``KeyError`` for anything outside its registry, which would turn a
custom-model config into a crash at construction. The count is then
approximate, which costs a little truncation accuracy — strictly better than
refusing to start."""
_MAX_INPUT_TOKENS = 8000
"""text-embedding-3 hard limit is 8191; leave a 191-token margin
to absorb tokenizer drift between client-side tiktoken and
server-side encoding (they should agree exactly, but defense in
depth is cheap)."""

_DEFAULT_BATCH_SIZE = 128
"""Smaller batch keeps response payload manageable for 3072-dim
output. The benchmark proved 256 was too aggressive for 3-large
on slow OpenAI nodes (60 s timeouts). 128 trades batch count for
per-request reliability."""

_RETRIABLE_STATUS = frozenset({429, 500, 502, 503, 504})

_API_MESSAGE_SAMPLE = 500
"""How much of an error response body to carry into the exception.

``raise_for_status`` reports the status line and nothing else, so the
2026-07-27 sync failure surfaced as a bare "400 Bad Request" and the
cause had to be reconstructed from the corpus. The body says which limit
was hit, in one sentence. Truncated because an API can answer with an
HTML page, and no secret travels in a response body — the key is only
ever sent in a request header."""

_MAX_REQUEST_TOKENS = 250_000
"""Token budget for ONE request, summed across its inputs.

The endpoint rejects a request whose inputs total more than 300,000
tokens with a 400 — separately from, and regardless of, the 8,191
per-input limit. Batching by item count alone cannot honour that:
128 inputs of 8,000 tokens is 1,024,000, and two of the corpus's
annexes (kosmetikkforskriften, tilsetningsstofforskriften) really do
reach 206 and 141 chunks, so the first request carried 583,824
tokens and the whole sync died on it (2026-07-27).

The 50,000-token margin under the documented cap absorbs the known
disagreement between client-side tiktoken counts and the server's
own accounting; the price of being wrong is a hard failure mid-sync,
so the margin is deliberately generous."""

_DEFAULT_TIMEOUT_SECONDS = 180.0
_DEFAULT_MAX_RETRIES = 3


def _resolve_encoding(model_name: str) -> tiktoken.Encoding:
    """Tokenizer for ``model_name``, falling back for an unknown model.

    ``encoding_for_model`` raises ``KeyError`` outside its registry, which
    would turn a configured non-OpenAI model name into a crash at
    construction. Approximate token counts beat refusing to start.

    Uncached on purpose: the per-embedder call happens once, and a cache here
    would make the resolution unobservable to anything that swaps the
    tokenizer out from under it.

    Raises:
        EmbeddingUnavailableError: the vocabulary, fetched on first use, did not
            arrive (``OSError``) or is not the published one (``ValueError``).
    """
    try:
        return _published_encoding(model_name)
    except (OSError, ValueError) as exc:
        raise EmbeddingUnavailableError(
            f"the tokenizer vocabulary for {model_name} could not be loaded ({type(exc).__name__})."
        ) from exc


def _published_encoding(model_name: str) -> tiktoken.Encoding:
    try:
        return tiktoken.encoding_for_model(model_name)
    except KeyError:
        return tiktoken.get_encoding(_FALLBACK_ENCODING)


@lru_cache(maxsize=4)
def _encoding_for(model_name: str) -> tiktoken.Encoding:
    """Cached tiktoken encoding lookup — ``encoding_for_model`` walks a
    registry on every call, and the chunker calls it per section."""
    return _resolve_encoding(model_name)


def truncate_to_tokens(
    text: str,
    max_tokens: int,
    model_name: str = DEFAULT_MODEL_NAME,
) -> tuple[str, bool]:
    """Cut ``text`` to ``max_tokens`` -> ``(text, was_truncated)``.

    The public counterpart to ``OpenAIEmbedder._truncate_to_tokens``, which cuts
    at the model's own 8191-token ceiling. Callers that pay per token need a
    *lower* bound than the model's, and need to know whether it bit: a search
    query silently shortened is a different question from the one the user
    asked, and the answer has to say so.

    A BPE token is a byte sequence, not a character, so a cut can land inside a
    multi-byte character: truncating "🇳🇴 norsk" to one token leaves half a
    codepoint. ``Encoding.decode`` renders that half as U+FFFD, which would put a
    replacement character into the text that gets embedded and billed. Decoding
    the bytes with ``errors="ignore"`` drops the incomplete tail instead — losing
    a character the caller cannot see anyway is strictly better than inventing
    one they never wrote. On a cut that lands cleanly this is a no-op.
    """
    encoding = _encoding_for(model_name)
    tokens = encoding.encode(text)
    if len(tokens) <= max_tokens:
        return text, False
    return encoding.decode_bytes(tokens[:max_tokens]).decode("utf-8", errors="ignore"), True


def count_input_tokens(
    text: str,
    model_name: str = DEFAULT_MODEL_NAME,
) -> int:
    """Deterministic token count of one embedding input, capped at the
    per-input limit the client enforces before sending.

    The ADR-0006 mass-re-embed guard sizes its workload dimension with this —
    the same cached tiktoken encoding the payload path uses, so the cost proxy
    can never disagree with what would actually be sent. No network.
    """
    return min(len(_encoding_for(model_name).encode(text)), _MAX_INPUT_TOKENS)


def split_to_token_chunks(
    text: str,
    max_tokens: int = _MAX_INPUT_TOKENS,
    model_name: str = DEFAULT_MODEL_NAME,
) -> list[str]:
    """Split ``text`` into consecutive chunks of at most ``max_tokens``.

    The anti-truncation companion to ``OpenAIEmbedder``'s input
    limit: a section longer than the model's window used to be
    silently cut at ``_MAX_INPUT_TOKENS``, making its tail invisible
    to semantic search. Callers embed every chunk under the same
    section_id instead, so the whole section stays searchable.

    Chunks are split at token boundaries, but a boundary that lands
    inside a multi-token character (an emoji, for example) backs up
    to the nearest character edge — naive per-token slicing decoded
    such boundaries to U+FFFD replacement characters and corrupted
    the text (Codex PR #66 round 1). Chunks therefore always decode
    cleanly and concatenate back to the original. The single
    degenerate exception: a character whose own token count exceeds
    ``max_tokens`` becomes one chunk wider than the cap (only
    reachable with absurdly small ``max_tokens``; the production cap
    is 8000). No overlap between chunks: boundary-straddling phrases
    may embed weaker, accepted as the simple-first trade-off
    (documented in docs/embeddings.md).

    Text at or under the limit (including empty text) returns a
    single chunk, preserving the one-vector-per-section common case.
    """
    encoding = _encoding_for(model_name)
    tokens = encoding.encode(text)
    if len(tokens) <= max_tokens:
        return [text]
    chunks: list[str] = []
    start = 0
    while start < len(tokens):
        end = _character_safe_cut(encoding, tokens, start, min(start + max_tokens, len(tokens)))
        chunks.append(encoding.decode_bytes(tokens[start:end]).decode("utf-8"))
        start = end
    return chunks


def _character_safe_cut(
    encoding: tiktoken.Encoding,
    tokens: list[int],
    start: int,
    end: int,
) -> int:
    """Largest cut in ``(start, end]`` where ``tokens[start:cut]``
    decodes to complete UTF-8.

    ``start`` is always a character edge (guaranteed inductively: the
    previous cut was). When even ``start + 1`` is mid-character, the
    cut extends FORWARD past ``end`` until the character completes —
    the degenerate single-wide-character case documented on
    ``split_to_token_chunks``. Terminates because the full token
    sequence decodes to the original valid string.
    """
    cut = end
    while cut > start + 1 and not _is_complete_utf8(encoding.decode_bytes(tokens[start:cut])):
        cut -= 1
    while not _is_complete_utf8(encoding.decode_bytes(tokens[start:cut])):
        cut += 1
    return cut


def _is_complete_utf8(data: bytes) -> bool:
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def request_bounds(
    costs: list[int], batch_size: int = _DEFAULT_BATCH_SIZE
) -> list[tuple[int, int]]:
    """Group consecutive inputs into requests bounded by BOTH limits.

    Item count alone is not enough: the endpoint also caps the tokens summed
    over a request's inputs, and rejects the excess with a 400 that no retry
    can fix. Each input is already truncated to ``_MAX_INPUT_TOKENS``, far
    below the budget, so a single input is never unsendable and every request
    holds at least one input.
    """
    bounds: list[tuple[int, int]] = []
    start = tokens = 0
    for index, cost in enumerate(costs):
        if index > start and (index - start == batch_size or tokens + cost > _MAX_REQUEST_TOKENS):
            bounds.append((start, index))
            start, tokens = index, 0
        tokens += cost
    if start < len(costs):
        bounds.append((start, len(costs)))
    return bounds


@runtime_checkable
class EmbeddingModel(Protocol):
    """Minimal text-to-vector contract used by the engine and MCP server."""

    def encode(self, texts: list[str]) -> np.ndarray:
        """Return one row per input text. Output rows are L2-normalized."""

    def get_dimension(self) -> int:
        """Output dimensionality (3072 for text-embedding-3-large)."""

    @property
    def space_id(self) -> str:
        """Identity of the vector space this adapter produces.

        Dimensionality cannot serve as this identity: two unrelated models
        routinely agree on it, and comparing their vectors returns confident
        nonsense rather than an error. Consumers compare this string before
        letting a query meet corpus vectors. Format is opaque — only equality
        is meaningful. See ``provider.space_id_of`` for reading it defensively
        from an adapter that predates this member.
        """


class OpenAIEmbedder:
    """text-embedding-3-large client. Pre-truncates input by tokens.

    Each call to ``encode`` opens a single short-lived ``httpx.Client``
    so we don't hold sockets open between syncs. For the MCP server
    which calls ``encode`` repeatedly, the per-call overhead is
    ~1 ms — well below the OpenAI round-trip latency that dominates.
    """

    def __init__(
        self,
        api_key: str,
        model_name: str = DEFAULT_MODEL_NAME,
        dim: int = DEFAULT_DIMENSION,
        batch_size: int = _DEFAULT_BATCH_SIZE,
        timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS,
        max_retries: int = _DEFAULT_MAX_RETRIES,
        base_url: str | None = None,
    ) -> None:
        if not api_key:
            raise ValueError(
                "OpenAI API key is required. Set OPENAI_API_KEY in the "
                "environment or pass api_key explicitly.",
            )
        self._api_key = api_key
        self._model_name = model_name
        self._dim = dim
        self._batch_size = batch_size
        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries
        self._endpoint = base_url or _ENDPOINT
        # Derived from the same rules the config uses, so an adapter built
        # directly (tests, evals) reports the same space as one built through
        # the factory with equivalent arguments.
        self._config = EmbeddingConfig(
            model_name=model_name,
            dimension=dim,
            base_url=base_url,
        )
        self._encoding = _resolve_encoding(model_name)
        self.billable = BillableTokens()

    def encode(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self._dim), dtype=np.float32)
        truncated = [self._truncate_to_tokens(t) for t in texts]
        out: list[list[float]] = []
        with httpx.Client(timeout=self._timeout_seconds) as client:
            for batch in self._batches(truncated):
                out.extend(self._encode_batch(client, batch))
        arr = np.asarray(out, dtype=np.float32)
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return np.asarray(arr / norms, dtype=np.float32)

    def get_dimension(self) -> int:
        return self._dim

    @property
    def space_id(self) -> str:
        return self._config.space_id

    @property
    def descriptor(self) -> str:
        """Canonical descriptor recorded alongside the ESI in the manifest."""
        return self._config.descriptor

    @property
    def model_name(self) -> str:
        return self._model_name

    def _batches(self, texts: list[str]) -> Iterator[list[str]]:
        """Split already-truncated ``texts`` into requests (see :func:`request_bounds`)."""
        costs = [len(self._encoding.encode(text)) for text in texts]
        for start, end in request_bounds(costs, self._batch_size):
            yield texts[start:end]

    def plan_requests(self, texts: list[str]) -> list[tuple[int, int]]:
        """``(start, end)`` of each request ``encode`` would send for ``texts``.

        Public so the durable embedding cache (#802) checkpoints exactly one
        provider request per unit: batch composition moves the vectors
        (ADR-0005 Amendment 1), so a unit must be a request the uncached path
        also sends. ``texts`` are as given to ``encode``; they are truncated
        first, exactly as ``encode`` does before batching.
        """
        costs = [len(self._encoding.encode(self._truncate_to_tokens(t))) for t in texts]
        return request_bounds(costs, self._batch_size)

    def _truncate_to_tokens(self, text: str) -> str:
        """Encode, truncate to ``_MAX_INPUT_TOKENS``, decode back.

        A BPE token is a byte sequence, not a character, so the cut can land
        inside a multi-byte one. ``decode`` would render the fragment as U+FFFD
        and embed a replacement character that is not in the source; decoding the
        bytes with ``errors="ignore"`` drops the incomplete tail instead. Same
        correction as :func:`truncate_to_tokens`, which is where the defect was
        found (Codex-authored test, PR #252).
        """
        tokens = self._encoding.encode(text)
        if len(tokens) <= _MAX_INPUT_TOKENS:
            return text
        return self._encoding.decode_bytes(tokens[:_MAX_INPUT_TOKENS]).decode(
            "utf-8", errors="ignore"
        )

    def _encode_batch(self, client: httpx.Client, batch: list[str]) -> list[list[float]]:
        """Send a batch with retry on transient errors. Token truncation
        upstream means we should not see 400s from the input limit."""
        payload: dict[str, Any] = {
            "model": self._model_name,
            "input": batch,
            # Always send dimensions so the API result matches what
            # get_dimension() promises. Without this, OpenAI returns
            # the model's native dimensionality regardless of self._dim,
            # silently misaligning with downstream storage.
            "dimensions": self._dim,
        }
        for attempt in range(1, self._max_retries + 1):
            try:
                resp = self._post(client, payload)
            except httpx.TransportError as exc:
                # Covers both TimeoutException and NetworkError
                # (ConnectError, ReadError, WriteError, etc.). All
                # transport-level errors deserve the same retry
                # treatment; the previous code only caught timeouts
                # and let DNS / connection refused / broken-pipe
                # bubble up immediately.
                if attempt == self._max_retries:
                    raise
                wait = 2**attempt
                _log_retry(
                    f"{type(exc).__name__} "
                    f"(attempt {attempt}/{self._max_retries}); backoff {wait}s",
                    exc,
                )
                _sleep(wait)
                continue
            except httpx.HTTPStatusError as exc:
                # Rate limits + server errors are retriable; 4xx other
                # than 429 are not (likely a config or contract bug
                # the operator should see immediately) and are re-raised
                # carrying the API's own explanation.
                if exc.response.status_code not in _RETRIABLE_STATUS:
                    raise _with_api_message(exc) from exc
                if attempt == self._max_retries:
                    raise _with_api_message(exc) from exc
                wait = 2**attempt
                _log_retry(
                    f"status {exc.response.status_code} "
                    f"(attempt {attempt}/{self._max_retries}); backoff {wait}s",
                    exc,
                )
                _sleep(wait)
                continue
            else:
                return self._read_answer(resp, len(batch))
        # Unreachable: every loop iteration either returns, raises,
        # or continues; the final iteration raises on attempt == max.
        raise RuntimeError("retry loop exited without returning")  # pragma: no cover

    def _post(self, client: httpx.Client, payload: dict[str, Any]) -> httpx.Response:
        """One attempt, counted before it is sent (:class:`BillableTokens`)."""
        tokens = sum(len(self._encoding.encode(text)) for text in payload["input"])
        self.billable.take(tokens)
        try:
            resp = client.post(
                self._endpoint,
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            resp.raise_for_status()
        except httpx.HTTPError as failure:
            self.billable.give_back(tokens, failure)
            raise
        return resp

    def _read_answer(self, resp: httpx.Response, expected_count: int) -> list[list[float]]:
        """The vectors of a 2xx answer, or one typed refusal when it is not the API's contract.

        The refusal names the kind of defect only: the sync repeats it in a public
        issue, and the answer itself is the provider's text.
        """
        try:
            entries = self._extract_aligned_embeddings(resp.json(), expected_count)
            return [_checked_vector(entry, self._dim) for entry in entries]
        except (KeyError, TypeError, ValueError) as exc:
            raise EmbeddingResponseError(
                f"OpenAI answered with a body that holds no embeddings ({type(exc).__name__})"
            ) from exc

    def _extract_aligned_embeddings(
        self,
        body: dict[str, Any],
        expected_count: int,
    ) -> list[list[float]]:
        """Return embeddings indexed by the API's ``index`` field, not by
        list position. Validates that every input got exactly one
        response — silently dropping or duplicating an embedding would
        misalign sections to vectors at storage time, which is hard to
        detect later."""
        entries = body["data"]
        if len(entries) != expected_count:
            raise EmbeddingResponseError(
                f"OpenAI returned {len(entries)} embeddings for {expected_count} "
                f"inputs; input/output count mismatch indicates an API contract "
                f"violation",
            )
        result: list[list[float] | None] = [None] * expected_count
        for entry in entries:
            idx = entry["index"]
            if not 0 <= idx < expected_count:
                raise EmbeddingResponseError(
                    f"OpenAI returned out-of-range index {idx} for batch of {expected_count}",
                )
            if result[idx] is not None:
                raise EmbeddingResponseError(f"OpenAI returned duplicate embedding for index {idx}")
            result[idx] = entry["embedding"]
        if any(v is None for v in result):
            missing = [i for i, v in enumerate(result) if v is None]
            raise EmbeddingResponseError(f"OpenAI did not return embeddings for indices {missing}")
        # mypy can't infer 'no None' from the runtime check above; cast.
        return [v for v in result if v is not None]


def _checked_vector(entry: list[float], dim: int) -> list[float]:
    """``entry`` when it is ``dim`` finite numbers.

    A ``null`` among them becomes NaN, and a sidecar row quantized from NaN is
    zeros: a vector that looks valid and matches nothing.
    """
    vector = np.asarray(entry, dtype=np.float32)
    if vector.shape != (dim,):
        raise EmbeddingResponseError(
            f"OpenAI returned a vector of shape {vector.shape}, not ({dim},)"
        )
    if not np.isfinite(vector).all():
        raise EmbeddingResponseError("OpenAI returned a vector with non-finite values")
    return entry


def _with_api_message(exc: httpx.HTTPStatusError) -> httpx.HTTPStatusError:
    """Return the same error with the API's explanation appended.

    ``raise_for_status`` builds its message from the status line alone, so
    an operator reading the traceback learns that the call failed and
    nothing about why. The body carries the reason — which limit, which
    field — and without it a failure costs a corpus-wide investigation to
    reconstruct.
    """
    try:
        body = exc.response.text
    except (UnicodeDecodeError, httpx.ResponseNotRead):
        return exc
    if not body.strip():
        return exc
    detail = body.strip()[:_API_MESSAGE_SAMPLE]
    return httpx.HTTPStatusError(
        f"{exc}\nAPI said: {detail}",
        request=exc.request,
        response=exc.response,
    )


def _log_retry(message: str, exc: Exception) -> None:
    """Single-line retry log so operators see backoff progress without
    drowning in noise. Goes to stderr via print() — keeps lovspor's
    dependency on a logging framework optional."""
    import sys  # noqa: PLC0415 — keep stdlib import local to the helper

    print(f"openai-embed: {message} ({type(exc).__name__})", file=sys.stderr, flush=True)


def _sleep(seconds: float) -> None:
    """Indirection so tests can monkey-patch sleep without hitting
    the real ``time.sleep`` and stalling the test suite."""
    import time  # noqa: PLC0415

    time.sleep(seconds)
