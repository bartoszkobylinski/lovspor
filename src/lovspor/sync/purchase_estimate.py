"""What it would cost to make up the vectors a published corpus waits for (#923).

The owner approves a purchase by its size, so the size is measured by the code that buys: the
documents the repair of the next sync would select, and the tokens of the sections that their
older sidecars do not hold. Nothing is sent, nothing is written, and no key is needed.
"""

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from lovspor.embeddings.billing import in_dollars
from lovspor.errors import CorpusStateError, MassReembedError
from lovspor.identity.corpus_git import is_shallow
from lovspor.settings import Settings
from lovspor.storage.manifest import Manifest, read_manifest
from lovspor.sync.delta_embed import EmbeddingTarget, carrying_older_rows
from lovspor.sync.git_commit import head_commit
from lovspor.sync.orchestrator import _select_embedding_backfill
from lovspor.sync.reembed_guard import (
    MOST_APPROVED_TOKENS,
    BackfillItem,
    guard_mass_reembed,
    number_to_approve,
    ordinary_limits,
)

_DISPATCH = (
    "gh workflow run sync.yml --repo bartoszkobylinski/lovspor --ref main "
    "-f approve_reembed_tokens={number}"
)


class PurchaseEstimate(BaseModel):
    """The purchase that would leave no current document of the corpus waiting."""

    model_config = ConfigDict(frozen=True)

    measured_on: str
    """The corpus and the space of the vectors: an old clone or a local setting shows here."""
    documents: int
    tokens: int
    tokens_in_full: int
    """The same documents with nothing carried from their older sidecars: the most it can be."""
    model_name: str
    above: str | None
    """The guard's limits, when the purchase is above them; ``None`` when it would pass."""

    @property
    def number(self) -> int:
        """What to approve."""
        return number_to_approve(self.tokens)


def estimate_purchase(settings: Settings) -> PurchaseEstimate:
    """Measure the corpus at ``settings.lovverk_repo_path`` as it is published.

    Raises:
        CorpusStateError: the folder is no clone of the corpus, or one without its history.
    """
    repo, config = settings.lovverk_repo_path, settings.embedding
    published = _published(repo)
    target = EmbeddingTarget(space_id=config.space_id, dim=config.dimension)
    whole = _select_embedding_backfill(published, repo, target.space_id)
    waiting = [carrying_older_rows(repo, item, target) for item in whole]
    commit, day = head_commit(repo)[:8], published.generated_at.date()
    return PurchaseEstimate(
        measured_on=f"lovverk {commit} of {day}, {config.model_name}, {config.dimension} numbers",
        documents=len(waiting),
        tokens=sum(item.input_tokens for item in waiting),
        tokens_in_full=sum(item.input_tokens for item in whole),
        model_name=config.model_name,
        above=ordinary_limits(settings) if _refused(waiting, published, settings) else None,
    )


def _published(repo: Path) -> Manifest:
    path = repo / "manifest.json"
    if not path.exists():
        raise CorpusStateError(f"{repo} holds no manifest.json, so it is no clone of lovverk")
    if is_shallow(repo):
        raise CorpusStateError(
            f"{repo} is a clone without its history. What the older vectors were made from "
            "cannot be read there, and every section would be counted as new. Run "
            "'git fetch --unshallow' in it, or 'lovspor fetch-corpus --full-history'."
        )
    return read_manifest(path)


def _refused(waiting: list[BackfillItem], published: Manifest, settings: Settings) -> bool:
    try:
        guard_mass_reembed(waiting, published, settings, allow=False)
    except MassReembedError:
        return True
    return False


def describe(estimate: PurchaseEstimate) -> list[str]:
    """The estimate for a person who decides about it."""
    measured = f"Measured on {estimate.measured_on}."
    if not estimate.documents:
        return ["No current document waits for vectors.", measured]
    price, most = _price(estimate, estimate.tokens), _price(estimate, estimate.tokens_in_full)
    size = [
        f"{estimate.documents:,} current document(s) wait for vectors of their current text: "
        f"{estimate.tokens:,} input tokens, {price}.",
        f"With nothing carried from their older vectors: {estimate.tokens_in_full:,}, {most}.",
        measured,
    ]
    if estimate.above is None:
        return [*size, "The guard lets that pass: the next sync the service answers makes them up."]
    return [*size, *_how_to_approve(estimate, estimate.above)]


def _how_to_approve(estimate: PurchaseEstimate, limits: str) -> list[str]:
    number = estimate.number
    if number > MOST_APPROVED_TOKENS:
        return [f"That is more than one approval may hold ({MOST_APPROVED_TOKENS:,} tokens)."]
    return [
        f"Without an approval the guard lets pass {limits}. {number:,} tokens cover the "
        "purchase with 5 % for sections that have to be paid again. The run sends no more "
        f"than that, {_price(estimate, number)}:",
        _DISPATCH.format(number=number),
    ]


def _price(estimate: PurchaseEstimate, tokens: int) -> str:
    return in_dollars(tokens, estimate.model_name)
