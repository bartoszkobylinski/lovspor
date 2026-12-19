"""ADR-0020 7c: one new provision with an unknown commencement blocks itself, not the act.

An insertion whose day is unresolved creates nothing, so the state does not hold the section it
names, and the replay files it against the act (#1243). That stays so unless every one of these
holds; then the section stands in the state, unresolved, without text and with the problem:

- the operation is attributed and inserts one provision whose own label is the address;
- it was read whole: no refusal, and no structure sentence (``Nytt kapittel …``) placed it;
- no other operation that may be in effect at D reaches that label (targets, moves, renumbers
  or inserts it), and none that may be in effect at D has a target the engine cannot name,
  since such an operation may reach it too.

Whatever else the act owes stays the act's, so the act is proven only when nothing else blocks.
"""

from datetime import date

from lovspor.legaltime.commencement import Event
from lovspor.legaltime.replay import ProvisionState, ReplayState, _insert_position
from lovspor.legaltime.term_places import _locations


def _reached(event: Event) -> set[str]:
    op = event.operation
    named = {op.address.section, op.destination, op.new_provision and op.new_provision.key}
    return {key for key in named if key} | {key for key, _ in _locations(op.locations)}


def _may_act(event: Event, at: date) -> bool:
    """Not proven out of effect at D: dated on or before it, or of an unresolved day."""
    timing = event.timing
    if timing.status == "dated":
        return timing.effective is not None and timing.effective <= at
    return timing.status == "unresolved"


def _alone(event: Event, events: list[Event], at: date) -> str | None:
    """The section a lone insertion names, when nothing else may reach it at D; else None."""
    op, new = event.operation, event.operation.new_provision
    if op.kind != "insert_section" or new is None or new.key != op.address.section:
        return None
    if op.act is None or op.refusal is not None or op.stated is not None:
        return None
    others = [e for e in events if e.operation.id != op.id and _may_act(e, at)]
    if any(new.key in (reach := _reached(e)) or not reach for e in others):
        return None
    return new.key


def _moved(problem: str, events: list[Event], at: date) -> tuple[str, str] | None:
    """(key, label) when ``problem`` is a lone insertion's missing target; else None."""
    for event in events:
        if not problem.startswith(f"{event.operation.id}: target "):
            continue
        key = _alone(event, events, at)
        new = event.operation.new_provision
        if key and new and problem.startswith(f"{event.operation.id}: target {key} not in"):
            return key, new.label
    return None


def localize(state: ReplayState, events: list[Event]) -> ReplayState:
    """``state`` with each lone insertion's act-level problem moved onto its own section."""
    if state.status != "replayed":
        return state
    order = [p.key for p in state.provisions]
    found = {p.key: p for p in state.provisions}
    kept: list[str] = []
    for problem in state.act_level_problems:
        moved = _moved(problem, events, state.at)
        if moved is None or moved[0] in found:
            kept.append(problem)
            continue
        key, label = moved
        found[key] = ProvisionState(
            key=key, label=label, heading="", ledd=(), status="unresolved", problems=(problem,)
        )
        order.insert(_insert_position(order, key), key)
    return state.model_copy(
        update={"provisions": tuple(found[k] for k in order), "act_level_problems": tuple(kept)}
    )
