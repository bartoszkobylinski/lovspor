#!/usr/bin/env python3
"""What the independent author's round left for codex-tests to verify (#1189).

codex-tests runs the whole unit suite after the author round, to verify the
tests the agent wrote. When the round wrote nothing, that run re-tests the PR
head itself, which the required ``test (3.x)`` matrix tests on the same commit.
The owner allowed skipping it only when "nothing changed" is proven, never
assumed. This script names the round's state; codex-tests skips its suite only
on ``NO_CHANGE``:

``NO_CHANGE``
    The author job succeeded, was not stopped by the anti-loop check, executed
    commands, and handed over an explicitly empty patch (``patch=false``). It
    reviewed exactly this head: the SHA it recorded is the event's head and the
    verifier's checkout. The checkout is clean and its tree is that head's. The
    PR is not a draft, so the required matrix tests this very commit.
``CHANGED``
    The author handed over a patch, or the verifier's tree is not the head's.
``ANTILOOP``
    The head is the agent's own commit; there was no round.
``FAILURE``
    The author job failed or was cancelled, or ran no command (#489).
``UNKNOWN``
    Anything not proven: a missing or malformed output, another head, a draft.

Every state but ``NO_CHANGE`` keeps today's behaviour, the whole suite. No
historical verdict is read or reused.

Inputs come from the environment (see :data:`FIELDS`); the output is
``state=…`` and ``reason=…`` lines for ``$GITHUB_OUTPUT``.
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass

FIELDS = (
    "AUTHOR_RESULT",
    "SKIP",
    "PATCH",
    "AUTHOR",
    "NOT_RUN",
    "BEFORE_SHA",
    "HEAD_SHA",
    "CHECKOUT_SHA",
    "DRAFT",
    "CLEAN",
)
AUTHORS = frozenset({"codex", "claude"})
_SHA = re.compile(r"^[0-9a-f]{40}$")


@dataclass(frozen=True)
class State:
    name: str
    reason: str


def _job(env: Mapping[str, str]) -> State | None:
    """The author job's own result, when it already settles the state."""
    result = env.get("AUTHOR_RESULT", "")
    if result in ("failure", "cancelled"):
        return State("FAILURE", f"the author job ended {result}")
    if result != "success":
        return State("UNKNOWN", f"the author job result is {result or 'missing'}")
    return None


def _lane(env: Mapping[str, str]) -> State | None:
    """Whether a successful author job was a real round by a known author."""
    skip = env.get("SKIP", "")
    if skip == "true":
        return State("ANTILOOP", "the head is the agent's own commit")
    if skip != "false":
        return State("UNKNOWN", f"the anti-loop output is {skip or 'missing'}")
    if env.get("NOT_RUN", ""):
        return State("FAILURE", f"the author executed no command: {env['NOT_RUN']}")
    if env.get("AUTHOR", "") not in AUTHORS:
        return State("UNKNOWN", f"the author output is {env.get('AUTHOR') or 'missing'}")
    return None


def _handover(env: Mapping[str, str]) -> State | None:
    """What the round handed over, and whether it reviewed this head."""
    patch = env.get("PATCH", "")
    if patch == "true":
        return State("CHANGED", "the author handed over a patch")
    if patch != "false":
        return State("UNKNOWN", f"the patch output is {patch or 'missing'}")
    before, head, checkout = (env.get(k, "") for k in ("BEFORE_SHA", "HEAD_SHA", "CHECKOUT_SHA"))
    if not _SHA.match(before) or not before == head == checkout:
        return State("UNKNOWN", f"the round reviewed {before[:12] or 'nothing'}, not {head[:12]}")
    if env.get("DRAFT", "") != "false":
        return State("UNKNOWN", "a draft gets no required test matrix")
    if env.get("CLEAN", "") != "true":
        return State("CHANGED", "the verifier's tree is not the reviewed head's")
    return None


def classify(env: Mapping[str, str]) -> State:
    """The round's state; ``NO_CHANGE`` only when every condition is proven."""
    settled = _job(env) or _lane(env) or _handover(env)
    if settled is not None:
        return settled
    return State("NO_CHANGE", "an empty patch from a completed round on this head")


def main() -> int:
    state = classify(os.environ)
    print(f"state={state.name}")
    print("reason=" + " ".join(state.reason.split()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
