"""What a purchase of vectors costs, and the most that one run may be billed for (#923).

The owner approves a purchase as a number of input tokens. The meter counts the calls that
came back (#790); a request that gets no answer is sent again, and the service may bill both.
So the approved number is held here against every attempt, before it is sent. Tokens are
counted with the model's own tokenizer, on this side; the service's count is not asked.
"""

import sys

import httpx

from lovspor.embeddings.provider import DEFAULT_MODEL_NAME
from lovspor.errors import EmbeddingBudgetError

_CENTS_PER_MILLION_TOKENS = {DEFAULT_MODEL_NAME: 13}
"""The provider's list price, read on 2026-12-28. It says what a number of tokens comes to and
limits nothing: a price can change, an approved number cannot."""

_NEVER_REACHED_THE_SERVICE = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


def in_dollars(tokens: int, model_name: str = DEFAULT_MODEL_NAME) -> str:
    """What ``tokens`` input tokens cost, rounded up to a cent."""
    price = _CENTS_PER_MILLION_TOKENS.get(model_name)
    if price is None:
        return f"at a price not known for {model_name}"
    cents = -(-tokens * price // 1_000_000)
    return f"${cents // 100}.{cents % 100:02}"


class BillableTokens:
    """The input tokens a run has sent, and the most it may send."""

    def __init__(self) -> None:
        self.limit: int | None = None
        self.sent = 0

    def take(self, tokens: int) -> None:
        """Count one attempt before it is sent, or refuse it."""
        if self.limit is not None and self.sent + tokens > self.limit:
            raise EmbeddingBudgetError(
                f"the approved purchase of {self.limit:,} input tokens is used up: {self.sent:,} "
                f"were sent, requests without an answer included, and the next one has "
                f"{tokens:,}. It was not sent. What is paid for keeps its vectors; the text of "
                "the rest is published without them, and a later run makes them up.",
            )
        self.sent += tokens
        if self.limit is not None:
            # Before the request, so that a run that is killed has said the most it may cost.
            line = f"embedding-purchase: {self.sent:,} of {self.limit:,} approved tokens sent"
            print(line, file=sys.stderr, flush=True)

    def give_back(self, tokens: int, failure: httpx.HTTPError) -> None:
        """Take back an attempt the service never had, or turned down unread."""
        if isinstance(failure, httpx.HTTPStatusError):
            unpaid = failure.response.is_client_error
        else:
            unpaid = isinstance(failure, _NEVER_REACHED_THE_SERVICE)
        if unpaid:
            self.sent -= tokens
