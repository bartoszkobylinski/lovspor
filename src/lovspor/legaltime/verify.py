"""Compare a replayed state with the consolidated text Lovdata publishes.

The consolidated member is an oracle for the *current* text only. Agreement
there says the replay reached the same end state; it does not certify any
intermediate state, which only the dated evidence trail can speak for. Every
section lands in exactly one class; no law text leaves this module, only
section keys, classes and counts.
"""

import re
from collections import Counter
from typing import Literal

from pydantic import Field

from lovspor.legaltime.document import Document, Frozen, Provision
from lovspor.legaltime.replay import ProvisionState, ReplayState

_OMISSION = "\u2013 \u2013 \u2013"  # three en dashes: Lovdata's omitted-text marker
_AMENDMENT_LIST_HEADING = re.compile(r"endring\w*\s+i\s+andre\s+lover", re.I)

Verdict = Literal[
    "exact_raw",
    "exact_normalized",
    "text_differs",
    "unresolved",
    "not_in_force",
    "only_in_oracle",
    "only_in_replay",
    "oracle_annex",
]
PROVEN = frozenset({"exact_raw", "exact_normalized"})


class SectionVerdict(Frozen):
    key: str
    verdict: Verdict
    detail: str = ""
    applied: tuple[str, ...] = ()
    pending: tuple[str, ...] = ()
    problems: tuple[str, ...] = ()
    oracle_notes: int = 0


class Verification(Frozen):
    act: str
    at: str
    oracle_member: str
    oracle_sha256: str
    counts: dict[str, int]
    sections: tuple[SectionVerdict, ...]
    notes_without_replay_event: tuple[str, ...]
    replay_events_without_note: tuple[str, ...]
    act_level_problems: tuple[str, ...] = ()
    ledd_counts: dict[str, int] = Field(default_factory=dict)  # subunits (ledd) by class
    counts_before_blanket: dict[str, int] = Field(default_factory=dict)  # what the blanket hides


def _texts(provision: Provision | ProvisionState) -> tuple[str, tuple[str, ...]]:
    return provision.heading, tuple(ledd.text for ledd in provision.ledd)


def _raw(provision: Provision | ProvisionState) -> tuple[str, tuple[str, ...]]:
    return provision.heading, tuple(ledd.xml for ledd in provision.ledd)


def _difference(replayed: ProvisionState, oracle: Provision) -> str:
    if replayed.heading != oracle.heading:
        return "heading differs"
    if len(replayed.ledd) != len(oracle.ledd):
        return f"ledd count {len(replayed.ledd)} vs {len(oracle.ledd)}"
    differing = [
        str(i + 1) for i in range(len(oracle.ledd)) if replayed.ledd[i].text != oracle.ledd[i].text
    ]
    return f"ledd {', '.join(differing)} differ" if differing else "text identical"


def _elides(oracle: Provision) -> bool:
    """Lovdata leaves announced text out of this section, so the oracle cannot show all of it.

    It prints three en dashes where it leaves text out, and omits a closing "Endringer i
    andre lover" list without any marker. The elided text is compared by nobody: the replay
    either holds it unread or, where the reader keeps no ledd for it, lacks it too (#1200).
    """
    heading, ledd = _texts(oracle)
    return any(_OMISSION in text for text in ledd) or bool(_AMENDMENT_LIST_HEADING.search(heading))


def _shown_agrees(replayed: ProvisionState, oracle: Provision) -> bool:
    """The oracle's shown ledd, the marker removed, are the replay's first ledd."""
    heading, ledd = _texts(oracle)
    stripped = tuple(" ".join(text.replace(_OMISSION, "").split()) for text in ledd)
    mine = tuple(ledd.text for ledd in replayed.ledd)
    return heading == replayed.heading and stripped == mine[: len(stripped)]


def _unread(replayed: ProvisionState, oracle: Provision) -> bool:
    """Either side holds text no ledd took, so agreement on the ledd covers part of it (#1207)."""
    return bool(oracle.unread or replayed.unread)


def _never_proven(replayed: ProvisionState, oracle: Provision) -> Verdict | None:
    """Text nobody compares: an elided oracle, or text outside the ledd on either side.

    Agreement on what was compared is `unresolved`; a shown disagreement is still a real
    difference. None when the whole text is compared.
    """
    if _elides(oracle):
        return "unresolved" if _shown_agrees(replayed, oracle) else "text_differs"
    if _unread(replayed, oracle):
        return "unresolved" if _texts(replayed) == _texts(oracle) else "text_differs"
    return None


def _classify(replayed: ProvisionState, oracle: Provision) -> Verdict:
    if replayed.status == "unresolved":
        return "unresolved"
    if replayed.in_force != "in_force":
        return "not_in_force"  # text exists at D, the unit does not yet have legal effect
    if (withheld := _never_proven(replayed, oracle)) is not None:
        return withheld
    if _raw(replayed) == _raw(oracle):
        return "exact_raw"
    if _texts(replayed) == _texts(oracle):
        return "exact_normalized"
    return "text_differs"


def _detail(verdict: Verdict, replayed: ProvisionState, oracle: Provision) -> str:
    if verdict == "not_in_force":
        return f"{replayed.in_force}; commencement {replayed.effective or 'undated'}"
    if verdict == "unresolved" and replayed.status != "unresolved":  # elided or not fully read
        return _withheld(replayed, oracle)
    return _difference(replayed, oracle) if verdict in {"text_differs", "unresolved"} else ""


def _withheld(replayed: ProvisionState, oracle: Provision) -> str:
    if _elides(oracle):
        shown = f"{len(oracle.ledd)} shown of {len(replayed.ledd)} replayed ledd"
        return f"oracle elides text: {shown} agree, the rest unread"
    amounts = f"{oracle.unread} oracle and {replayed.unread} replay characters"
    return f"read incomplete: {amounts} outside the ledd"


def _verdict(replayed: ProvisionState, oracle: Provision) -> SectionVerdict:
    verdict = _classify(replayed, oracle)
    return SectionVerdict(
        key=replayed.key, verdict=verdict, detail=_detail(verdict, replayed, oracle),
        applied=replayed.applied,
        pending=replayed.pending, problems=replayed.problems, oracle_notes=len(oracle.notes),
    )  # fmt: skip


def _note_checks(
    replayed: dict[str, ProvisionState], oracle: dict[str, Provision]
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Each oracle note should meet a replay event on that section, and vice versa."""
    noted = {key for key, provision in oracle.items() if provision.notes}
    touched = {k for k, s in replayed.items() if s.applied or s.problems or s.pending}
    return tuple(sorted(noted - touched)), tuple(sorted(touched - noted))


def _ledd_counts(
    sections: list[SectionVerdict],
    replayed: dict[str, ProvisionState],
    oracle: dict[str, Provision],
) -> dict[str, int]:
    """Ledd of every section both sides hold, each in one class; the oracle's ledd are the total."""
    counts: Counter[str] = Counter()
    for section in sections:
        mine, theirs = replayed.get(section.key), oracle.get(section.key)
        if mine is None or theirs is None:
            continue
        counts["oracle_ledd"] += len(theirs.ledd)
        if section.verdict not in PROVEN:
            counts[f"ledd_{section.verdict}"] += len(theirs.ledd)
            continue
        flagged = set(mine.ledd_not_in_force)
        proven = sum(1 for i in range(len(theirs.ledd)) if i + 1 not in flagged)
        counts["ledd_proven"] += proven
        counts["ledd_not_in_force"] += len(theirs.ledd) - proven
    return dict(sorted(counts.items()))


def verify(state: ReplayState, oracle_document: Document) -> Verification:
    """One verdict per section of the replayed state and of the oracle."""
    replayed = {p.key: p for p in state.provisions}
    oracle = {p.key: p for p in oracle_document.provisions}
    sections = [
        _section_verdict(key, replayed, oracle)
        for key in list(replayed) + [k for k in oracle if k not in replayed]
    ]
    missing_events, missing_notes = _note_checks(replayed, oracle)
    before: dict[str, int] = {}
    if state.act_level_problems:  # an operation with no known target may have touched any section
        before = dict(sorted(Counter(s.verdict for s in sections).items()))
        sections = [_blanket(section, state.act_level_problems) for section in sections]
    return Verification(
        act=state.act, at=state.at.isoformat(), oracle_member=oracle_document.member,
        oracle_sha256=oracle_document.sha256,
        counts=dict(sorted(Counter(s.verdict for s in sections).items())),
        sections=tuple(sections), notes_without_replay_event=missing_events,
        replay_events_without_note=missing_notes, act_level_problems=state.act_level_problems,
        ledd_counts=_ledd_counts(sections, replayed, oracle), counts_before_blanket=before,
    )  # fmt: skip


def _section_verdict(
    key: str, replayed: dict[str, ProvisionState], oracle: dict[str, Provision]
) -> SectionVerdict:
    if key in replayed and key in oracle:
        return _verdict(replayed[key], oracle[key])
    if key in replayed:
        return SectionVerdict(key=key, verdict="only_in_replay")
    if not key.startswith("§"):
        return SectionVerdict(key=key, verdict="oracle_annex")
    return SectionVerdict(key=key, verdict="only_in_oracle")


def _blanket(section: SectionVerdict, problems: tuple[str, ...]) -> SectionVerdict:
    detail = "act-level problem, target unknown: " + "; ".join(problems)
    return section.model_copy(update={"verdict": "unresolved", "detail": detail})
