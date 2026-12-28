"""What it would cost to make up the vectors a published corpus waits for (#923).

The owner approves a purchase by its size, so the size is measured by the code that buys: the
documents the repair of the next sync would select, and the tokens of the sections that their
older sidecars do not hold. Nothing is sent, nothing is written, and no key is needed.
"""

from pydantic import BaseModel, ConfigDict

from lovspor.embeddings.billing import in_dollars
from lovspor.errors import MassReembedError
from lovspor.settings import Settings
from lovspor.storage.manifest import read_manifest
from lovspor.sync.delta_embed import EmbeddingTarget, carrying_older_rows
from lovspor.sync.orchestrator import _select_embedding_backfill
from lovspor.sync.reembed_guard import (
    MOST_APPROVED_TOKENS,
    guard_mass_reembed,
    number_to_approve,
)

_DISPATCH = (
    "gh workflow run sync.yml --repo bartoszkobylinski/lovspor --ref main "
    "-f approve_reembed_tokens={number}"
)


class PurchaseEstimate(BaseModel):
    """The purchase that would leave no current document of the corpus waiting."""

    model_config = ConfigDict(frozen=True)

    documents: int
    tokens: int
    model_name: str
    refused: str | None
    """Why the guard would not let it pass without an approval; ``None`` when it would."""

    @property
    def number(self) -> int:
        """What to approve."""
        return number_to_approve(self.tokens)


def estimate_purchase(settings: Settings) -> PurchaseEstimate:
    """Measure the corpus at ``settings.lovverk_repo_path`` as it is published."""
    repo, config = settings.lovverk_repo_path, settings.embedding
    published = read_manifest(repo / "manifest.json")
    target = EmbeddingTarget(space_id=config.space_id, dim=config.dimension)
    waiting = [
        carrying_older_rows(repo, item, target)
        for item in _select_embedding_backfill(published, repo, target.space_id)
    ]
    refused = None
    try:
        guard_mass_reembed(waiting, published, settings, allow=False)
    except MassReembedError as refusal:
        refused = str(refusal)
    return PurchaseEstimate(
        documents=len(waiting),
        tokens=sum(item.input_tokens for item in waiting),
        model_name=config.model_name,
        refused=refused,
    )


def describe(estimate: PurchaseEstimate) -> list[str]:
    """The estimate for a person who decides about it."""
    if not estimate.documents:
        return ["No current document waits for vectors."]
    size = (
        f"{estimate.documents:,} current document(s) wait for vectors of their current text: "
        f"{estimate.tokens:,} input tokens, {in_dollars(estimate.tokens, estimate.model_name)}."
    )
    if estimate.refused is None:
        return [size, "The next sync makes them up without an approval."]
    return [size, *_how_to_approve(estimate)]


def _how_to_approve(estimate: PurchaseEstimate) -> list[str]:
    number = estimate.number
    if number > MOST_APPROVED_TOKENS:
        return [f"That is more than one approval may hold ({MOST_APPROVED_TOKENS:,} tokens)."]
    most = in_dollars(number, estimate.model_name)
    return [
        f"The guard refuses that without an approval. {number:,} tokens cover it with 5 % for "
        f"sections that have to be paid again. The run sends no more than that, {most}:",
        _DISPATCH.format(number=number),
    ]
