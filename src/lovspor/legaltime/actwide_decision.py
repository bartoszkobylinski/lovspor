"""What a term substitution across listed acts does to one act at one date (#1196 Stage B).

``actwide_decide`` reaches the decision on ADR-0020 Addendum 1's rules before the replay
runs. The replay only carries it out: it applies the recorded replacements, or it files the
recorded refusal at the level the decision names. Nothing in the replay decides it again.
"""

from typing import Literal

from lovspor.legaltime.document import Frozen

Outcome = Literal["apply", "refused", "withheld", "unresolved"]
Level = Literal["act", "provision"]


class Replacement(Frozen):
    """One replaced form in one ledd or heading: the provenance of an applied operation."""

    provision: str
    where: str  # ``heading`` or ``ledd <n>``
    pair: int  # 1-based, in the statute's order (P1 … P5)
    form: str
    count: int


class ActwideDecision(Frozen):
    """The outcome for the act at D, its level, why, and every replacement it makes."""

    outcome: Outcome
    level: Level
    reason: str = ""
    provisions: tuple[str, ...] = ()  # the provisions that carry the operation when not applied
    grounds: tuple[tuple[str, str], ...] = ()  # (provision, or "" for the act; the ground)
    replacements: tuple[Replacement, ...] = ()
