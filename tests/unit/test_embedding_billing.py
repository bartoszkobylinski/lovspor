"""What an approved purchase may cost at most (#923).

A request that gets no answer is sent again, and the service may bill both attempts. The number
the owner approved is held against every attempt, before it is sent. The transport is faked at
the wire; the adapter, its retries and the counting are the ones production runs.
"""

import httpx
import pytest
from pytest_httpx import HTTPXMock

import lovspor.embeddings.model as model_module
from lovspor.embeddings.billing import in_dollars
from lovspor.embeddings.meter import BUDGET_VARIABLE, with_meter
from lovspor.embeddings.model import EmbeddingModel, OpenAIEmbedder
from lovspor.errors import EmbeddingBudgetError
from tests.unit.test_embeddings_model import _embedding_response

_TEXTS = ["ord ord ord"]
_TOKENS = 3


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(BUDGET_VARIABLE, raising=False)
    monkeypatch.setattr(model_module, "_sleep", lambda _seconds: None)


def _approved(tokens: int | None) -> tuple[EmbeddingModel, OpenAIEmbedder]:
    """The sync's metered adapter with an approval of ``tokens``, and the one it wraps."""
    inner = OpenAIEmbedder(api_key="sk-test", dim=3)
    metered = with_meter(inner, tokens)
    assert metered is not None
    return metered, inner


def _fail_once(httpx_mock: HTTPXMock, failure: Exception | int) -> None:
    if isinstance(failure, int):
        httpx_mock.add_response(status_code=failure)
    else:
        httpx_mock.add_exception(failure)


_MAY_BE_BILLED = [httpx.ReadTimeout("slow"), httpx.ReadError("cut off"), 500, 503]
_NEVER_BILLED = [httpx.ConnectError("no route"), httpx.ConnectTimeout("slow"), 429]


@pytest.mark.parametrize("failure", _MAY_BE_BILLED, ids=repr)
def test_an_attempt_without_an_answer_uses_the_approval(
    httpx_mock: HTTPXMock, failure: Exception | int
) -> None:
    _fail_once(httpx_mock, failure)
    embedder, inner = _approved(2 * _TOKENS - 1)

    with pytest.raises(EmbeddingBudgetError, match="approved purchase of 5 input tokens"):
        embedder.encode(_TEXTS)

    assert len(httpx_mock.get_requests()) == 1
    assert inner.billable.sent == _TOKENS


@pytest.mark.parametrize("failure", _MAY_BE_BILLED, ids=repr)
def test_the_repeat_is_sent_while_the_approval_lasts(
    httpx_mock: HTTPXMock, failure: Exception | int
) -> None:
    _fail_once(httpx_mock, failure)
    httpx_mock.add_response(json=_embedding_response([[1.0, 0.0, 0.0]]))
    embedder, inner = _approved(2 * _TOKENS)

    assert embedder.encode(_TEXTS).shape == (1, 3)

    assert inner.billable.sent == 2 * _TOKENS


@pytest.mark.parametrize("failure", _NEVER_BILLED, ids=repr)
def test_an_attempt_the_service_never_had_or_turned_down_costs_nothing(
    httpx_mock: HTTPXMock, failure: Exception | int
) -> None:
    _fail_once(httpx_mock, failure)
    httpx_mock.add_response(json=_embedding_response([[1.0, 0.0, 0.0]]))
    embedder, inner = _approved(_TOKENS)

    assert embedder.encode(_TEXTS).shape == (1, 3)

    assert inner.billable.sent == _TOKENS


def test_a_request_the_service_cannot_read_leaves_the_approval_to_the_others(
    httpx_mock: HTTPXMock,
) -> None:
    httpx_mock.add_response(status_code=400)
    embedder, inner = _approved(_TOKENS)

    with pytest.raises(httpx.HTTPStatusError):
        embedder.encode(_TEXTS)

    assert inner.billable.sent == 0


def test_an_ordinary_night_has_no_such_limit(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_exception(httpx.ReadTimeout("slow"))
    httpx_mock.add_response(json=_embedding_response([[1.0, 0.0, 0.0]]))
    embedder, inner = _approved(None)

    assert embedder.encode(_TEXTS).shape == (1, 3)

    assert (inner.billable.limit, inner.billable.sent) == (None, 2 * _TOKENS)


@pytest.mark.parametrize(
    ("tokens", "price"),
    [
        (0, "$0.00"),
        (1, "$0.01"),
        (1_000_000, "$0.13"),
        (1_000_001, "$0.14"),
        (4_150_746, "$0.54"),
        (25_000_000, "$3.25"),
    ],
)
def test_the_price_is_rounded_up_to_a_cent(tokens: int, price: str) -> None:
    assert in_dollars(tokens) == price


def test_the_price_of_another_model_is_not_guessed() -> None:
    assert in_dollars(5, "some-model") == "at a price not known for some-model"
