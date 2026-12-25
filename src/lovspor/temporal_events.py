"""Serving composition for the ``get_temporal_events`` tool (ADR-0012).

Two pure steps, split so the first is cacheable per corpus state (M1:
parse cost is first touch per document per state):

* :func:`derive_served_layer` — strict
  :func:`~lovspor.temporal.derive_temporal_layer` (an unrecognised marker
  is a typed derivation failure, never a partial layer) composed with
  :func:`~lovspor.temporal.extract_never_in_force`, from the **raw corpus
  Markdown of the selected state** (ADR-0012 point 1) — so every
  ``source_line`` is a line of the committed file; each result is then
  labelled with the nearest heading above it (:mod:`lovspor.note_scope`);
* :func:`compose_temporal_events` — per-request mechanical ``section_id``
  narrowing and optional ``valid_at`` evaluation bounded by the serving
  state's knowledge horizon, applied to a derived layer.

The module is pure: no clock, no git, no corpus access. The caller
resolves the state, supplies its raw body and horizon, and owns the
state-level response fields (identifiers, evidence, ``reconciliation``).

Narrowing is mechanical (ADR-0012 point 7): an event is kept when the
heading it is filed under has the requested id in ``list_sections``, a
``§`` id or the ``#…`` id of a content block. Which heading that is, is
the rule of :mod:`lovspor.note_scope` and no longer the parser's label.
Events at enclosing scopes (chapters, parts, headings) never expand into
descendant provisions; a narrowed answer says how many of the act's
events and markers stand under no ``§``. Problems are never narrowed: the
seven non-fatal kinds are part of every successful response (ADR-0012
point 3).
"""

from collections.abc import Callable
from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict

from lovspor.headings import is_block_id
from lovspor.note_scope import PROVISION_RULE, headings_by_line, relabelled
from lovspor.temporal import (
    TEMPORAL_PARSER_VERSION,
    AmendmentEvent,
    Evaluation,
    NeverInForceMarker,
    TemporalProblem,
    TemporalProblemKind,
    derive_temporal_layer,
    duplicate_problems,
    evaluate_event,
    evaluate_never_in_force,
    extract_never_in_force,
)

__all__ = [
    "ServedTemporalLayer",
    "TemporalEventsRequest",
    "compose_temporal_events",
    "derive_served_layer",
]


class ServedTemporalLayer(BaseModel):
    """The evaluation-independent canonical composition for one state body.

    Everything here is ``f(corpus_state)``: derived events, never-in-force
    markers and the non-fatal problem residue, before any per-request
    narrowing or evaluation — the unit the M1 per-state cache holds.
    ``section_ids`` gives, for the ``source_line`` of every event and
    marker, the id of the heading it stands under, or ``None``.
    """

    model_config = ConfigDict(frozen=True)

    events: list[AmendmentEvent]
    never_in_force: list[NeverInForceMarker]
    problems: list[TemporalProblem]
    section_ids: dict[int, str | None]


class TemporalEventsRequest(BaseModel):
    """One composition request against one resolved corpus state.

    ``section_id`` is the canonical lookup form (``"8-7a"``, or the
    ``#…`` id of a content block), already validated by the caller to
    exist in the document. ``horizon`` is the knowledge horizon of the
    serving state — the author date of its resolved commit (ADR-0012
    point 5); it is consulted only when ``valid_at`` is present.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    horizon: date
    section_id: str | None = None
    valid_at: date | None = None


def derive_served_layer(body: str, document_ref: str | None = None) -> ServedTemporalLayer:
    """Strictly derive the full served layer from one raw state body.

    ``body`` must be the raw corpus Markdown of the selected state —
    frontmatter and heading included, exactly the committed bytes — so the
    derived ``source_line`` provenance points at the corpus file and the
    input matches the build-time reconciliation gate's basis (ADR-0012
    points 1 and 3). Raises
    :class:`~lovspor.errors.TemporalDerivationError` when strict
    derivation fails — no partial layer is ever served.
    """
    layer = derive_temporal_layer(body, document_ref=document_ref, strict=True)
    headings = headings_by_line(body)
    events = relabelled(layer.events, headings)
    markers = relabelled(extract_never_in_force(body), headings)
    in_notes = [p for p in layer.problems if p.kind is not TemporalProblemKind.DUPLICATE_EVENT]
    lines = [event.source_line for event in events] + [marker.source_line for marker in markers]
    return ServedTemporalLayer(
        events=events,
        never_in_force=markers,
        problems=[*relabelled(in_notes, headings), *duplicate_problems(events)],
        section_ids={line: headings[line - 1].section_id for line in lines},
    )


def compose_temporal_events(
    layer: ServedTemporalLayer,
    request: TemporalEventsRequest,
) -> dict[str, Any]:
    """The served temporal answer for one derived layer and one request."""
    events = _narrowed(layer.events, layer.section_ids, request.section_id)
    markers = _narrowed(layer.never_in_force, layer.section_ids, request.section_id)
    result: dict[str, Any] = {
        "temporal_parser_version": TEMPORAL_PARSER_VERSION,
        "provision_rule": PROVISION_RULE,
        "events": [_payload(event, evaluate_event, request) for event in events],
        "never_in_force": [_payload(m, evaluate_never_in_force, request) for m in markers],
        "problems": [problem.model_dump(mode="json") for problem in layer.problems],
    }
    if request.section_id is not None:
        result["under_no_section"] = _under_no_section(layer)
    if request.valid_at is not None:
        result["valid_at"] = request.valid_at.isoformat()
        result["knowledge_horizon"] = request.horizon.isoformat()
    return result


def _narrowed[T: (AmendmentEvent, NeverInForceMarker)](
    items: list[T],
    section_ids: dict[int, str | None],
    section_id: str | None,
) -> list[T]:
    if section_id is None:
        return items
    return [item for item in items if section_ids[item.source_line] == section_id]


def _under_no_section(layer: ServedTemporalLayer) -> dict[str, int]:
    """How many events and markers of the act no ``§`` number finds.

    They stand under a chapter, a part, an annex, a treaty article or the
    title. Without the count an answer for one ``§`` would look like all
    there is to know about its chapter.
    """
    ids = layer.section_ids.items()
    outside = {line for line, found in ids if found is None or is_block_id(found)}
    return {
        "events": sum(event.source_line in outside for event in layer.events),
        "never_in_force": sum(marker.source_line in outside for marker in layer.never_in_force),
    }


def _payload[T: (AmendmentEvent, NeverInForceMarker)](
    model: T,
    evaluator: Callable[[T, date, date], Evaluation],
    request: TemporalEventsRequest,
) -> dict[str, Any]:
    """One served object; the verdict pair rides along iff evaluating.

    An evaluated response carries the pair on EVERY served object — there
    is no unevaluated raw marker in an evaluated response (ADR-0012
    point 5); an unevaluated response carries no verdict fields at all.
    """
    payload = model.model_dump(mode="json")
    if request.valid_at is None:
        return payload
    evaluation = evaluator(model, request.valid_at, request.horizon)
    payload["commencement_status"] = evaluation.status.value
    payload["status_reason"] = None if evaluation.reason is None else evaluation.reason.value
    return payload
