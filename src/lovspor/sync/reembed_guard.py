"""ADR-0006 §7 mass-re-embed guard: refuse a large paid workload before the first call.

The backfill migration and the change path (#790) both measure their whole
workload, documents and tokens, before any provider call, and hand it here.
A tripped guard raises :class:`MassReembedError`, so no sidecar is written and
nothing is spent. The token count is the production tokenizer's count of the
inputs to be sent: an estimate of the request, not a bill.
"""

import math
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from lovspor.errors import MassReembedError, ParseError, RenderError
from lovspor.settings import Settings
from lovspor.storage.manifest import Manifest, ManifestRecord
from lovspor.temporal_attestation import AttestationError

if TYPE_CHECKING:
    from lovspor.sync.delta_embed import PriorVectors

REEMBED_GUARD_MIN_DOCS = 100
"""Corpora below this size skip the guard's FRACTION dimension only.

A tiny corpus backfilling 100% of itself is the ordinary keyless-then-
keyed bootstrap, not transformation drift; the token-workload dimension
still applies at every size, so real spend is never waved through.
"""

FLAG_HINT = (
    "it is an owner decision: the scheduled workflow never overrides this guard, and "
    "the only override is a local 'lovspor sync --allow-mass-reembed', which runs outside "
    "sync.yml's audit and attestation steps."
)
"""For a stop that no size can open."""

OWNER_APPROVES = (
    'the owner approves its size (docs/operations.md, "Approving a purchase"): \'lovspor ops '
    "embedding-estimate' gives the price and the number. The schedule never approves one."
)
"""For a purchase the guard refused (#923)."""

MOST_APPROVED_TOKENS = 25_000_000
"""The most one approval may hold: $3.25 at the price of December 2026. The whole corpus is
37.9 million tokens, so a digit too many does not open that. It does not fit into one run
either (docs/operations.md), and needs a decision of its own."""


def number_to_approve(tokens: int) -> int:
    """``tokens`` and 5 %, for sections that are carried from the older sidecar.

    When a new section is louder than the stored scale they are paid again (#936), and that
    is known only after the purchase has begun. At least 1: many documents can wait without
    a section to pay for, and the guard refuses their share all the same.
    """
    return max(1, tokens + math.ceil(tokens / 20))


@dataclass(frozen=True)
class ReembedScope:
    """What a guarded run would embed, and how its refusal reads."""

    documents: int
    tokens: int
    noun: str
    title: str
    remedy: str
    tonight: bool = False
    """The documents that changed tonight, which an ordinary run buys without being asked."""


@dataclass(frozen=True)
class BackfillItem:
    """One document the input-identity/staleness selection chose for repair.

    ``input_tokens`` is what its vectors cost: every input, or those whose words
    its older sidecar (``older_rows``) does not hold.
    """

    doc_id: str
    record: ManifestRecord
    rendered: str
    input_tokens: int
    older_rows: "PriorVectors | None" = None


def guard_mass_reembed(
    selection: list[BackfillItem],
    prior: Manifest,
    settings: Settings,
    allow: bool,
) -> None:
    """ADR-0006 §7: fail closed on an unexpectedly large repair scope."""
    scope = ReembedScope(
        documents=len(selection),
        tokens=sum(item.input_tokens for item in selection),
        noun="document(s) selected for re-embedding",
        title="embedding-input repair scope",
        remedy="If this repair is intended (annotation-less corpus, deliberate "
        f"pipeline change), {OWNER_APPROVES}",
    )
    enforce_reembed_guard(scope, prior, settings, allow)


def enforce_reembed_guard(
    scope: ReembedScope,
    prior: Manifest,
    settings: Settings,
    allow: bool,
) -> None:
    """Refuse ``scope`` when it is larger than the guard allows.

    Both dimensions are computed deterministically from the scope alone —
    no provider is consulted. ``allow`` is the explicit operator override
    (``lovspor sync --allow-mass-reembed``); it never comes from the
    environment and the scheduled workflow never passes it, so a tripped
    guard refuses the purchase before a cent of spend. An empty scope has
    nothing to authorize or refuse, and says nothing.
    """
    if not scope.documents:
        return
    current_total = sum(1 for r in prior.documents.values() if r.status == "current")
    fraction = scope.documents / max(current_total, 1)
    summary = (
        f"{scope.documents} {scope.noun} "
        f"({fraction:.1%} of {current_total} current documents), "
        f"~{scope.tokens:,} input tokens"
    )
    if allow:
        print(f"mass-reembed override active: {summary}", file=sys.stderr, flush=True)
        return
    # The fraction dimension only means "blast radius" on a corpus big enough
    # for a fraction to be meaningful — on a bootstrap or test corpus of a
    # handful of documents, 100% selection is the NORMAL keyless->keyed
    # lifecycle, not drift. Same floor pattern as the mass-removal guard.
    # The token dimension applies unconditionally: spend is spend.
    fired = _thresholds_exceeded(scope, fraction, current_total >= REEMBED_GUARD_MIN_DOCS, settings)
    if fired:
        raise MassReembedError(
            f"{scope.title} exceeds the mass-re-embed guard: {summary}. "
            f"Threshold exceeded: {fired}. No provider call was made and no sidecar was "
            f"written. {scope.remedy}",
        )


def approve_tokens(settings: Settings, tokens: int | None) -> Settings:
    """``settings`` with the owner's approval of ``tokens`` input tokens for one run (#923).

    An approval names a size, never "anything". It is the budget of the run, and the limit
    for the documents that wait, so that a purchase which has grown past it is refused like
    the first. What share of the corpus they are no longer counts.
    """
    if tokens is None:
        return settings
    approval = {"reembed_guard_max_fraction": 1.0, "embedding_token_budget": tokens}
    return settings.model_copy(update=approval)


def ordinary_limits(settings: Settings) -> str:
    """What the guard lets pass without an approval, in words."""
    tokens, share = settings.reembed_guard_max_tokens, settings.reembed_guard_max_fraction
    return f"{tokens:,} tokens or {share:.1%} of the documents"


def _thresholds_exceeded(
    scope: ReembedScope, fraction: float, fraction_applies: bool, settings: Settings
) -> str:
    """The thresholds ``scope`` exceeds, joined for the refusal; empty when none."""
    hits = []
    if fraction_applies and fraction > settings.reembed_guard_max_fraction:
        hits.append(f"document fraction {fraction:.1%} > {settings.reembed_guard_max_fraction:.1%}")
    limit = settings.purchase_limit
    if scope.tonight:
        # An approval smaller than the ordinary limit must not refuse what any night buys:
        # the refusal would also keep back the documents the owner approved.
        limit = max(limit, settings.reembed_guard_max_tokens)
    if scope.tokens > limit:
        hits.append(f"token workload {scope.tokens:,} > {limit:,}")
    return " and ".join(hits)


def change_scope(documents: int, tokens: int) -> ReembedScope:
    """The change path's workload (#790), with the refusal naming its likely cause."""
    return ReembedScope(
        documents=documents,
        tokens=tokens,
        noun="changed document(s) to re-embed",
        title="the change-driven re-embed",
        tonight=True,
        remedy="Much law can change at once, as on 1 January and 1 July; otherwise the "
        "upstream format or the renderer changed (#679: an ELI row in every header). Check "
        f"which before paying; if the re-embed is intended, {OWNER_APPROVES}",
    )


def rendered_or_refused(
    render: Callable[[], str], doc_id: str, xml_hash: str, prior: ManifestRecord | None
) -> str | None:
    """``render()``, or None when it cannot render and the write loop would skip it.

    A document that changed upstream (its ``prior`` has another ``xml_hash``)
    and cannot render keeps that prior record, which the ADR-0012 attestation
    refuses after the commit and before the push, so every embedding of that
    run is paid for and lost. Refusing here, before the first provider call,
    costs nothing (#804).

    Raises:
        AttestationError: a changed document cannot render.
    """
    try:
        return render()
    except (RenderError, ParseError) as exc:
        if prior is not None and prior.xml_hash != xml_hash:
            raise AttestationError(
                f"{doc_id} changed upstream but cannot render ({exc}); its old rendering "
                "would be carried forward, which the counted-conformance attestation "
                "refuses, so the sync stops before any embedding is paid for"
            ) from exc
        return None
