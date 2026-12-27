"""What a lapsed temporary amendment owes the state (#1116, ADR-0020 D7).

From the day its part lapses, an operation's wording is no longer the act's. The engine does not
put the earlier wording back, nor read a later law that moved the day, so every provision the
operation is aimed at is unresolved from the day first stated. One the state does not hold is the
act's problem, as it is for an unresolved operation (#1230).
"""

from lovspor.legaltime.commencement import Event
from lovspor.legaltime.instructions import Operation
from lovspor.legaltime.replay import ProvisionState, ReplayState
from lovspor.legaltime.term_places import _locations


def _aimed_at(op: Operation) -> set[str]:
    if op.kind == "substitute_term":
        return {key for key, _ in _locations(op.locations)}
    return {key for key in (op.address.section, op.destination) if key}


def _owed(provision: ProvisionState, problems: list[str]) -> ProvisionState:
    if not problems:
        return provision
    return provision.model_copy(
        update={"status": "unresolved", "problems": (*provision.problems, *problems)}
    )


def lapse(state: ReplayState, events: list[Event]) -> ReplayState:
    """``state`` with every provision a lapsed operation is aimed at unresolved."""
    if state.status != "replayed":
        return state
    held = {p.key for p in state.provisions}
    owed: dict[str, list[str]] = {}
    act_level: list[str] = []
    for event in events:
        if event.lapses is None or event.lapses > state.at or event.operation.act is None:
            continue  # an operation of unknown act is already the act's problem (#859)
        problem = f"{event.operation.id}: lapsed on {event.lapses}, the text after it is not read"
        keys = _aimed_at(event.operation)
        for key in keys & held:
            owed.setdefault(key, []).append(problem)
        if not keys or keys - held:
            act_level.append(problem)
    return state.model_copy(
        update={
            "provisions": tuple(_owed(p, owed.get(p.key, [])) for p in state.provisions),
            "act_level_problems": (*state.act_level_problems, *act_level),
        }
    )
