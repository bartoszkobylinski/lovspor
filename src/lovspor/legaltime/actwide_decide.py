"""Decide a term substitution across listed acts for one act at one date (#1196 Stage B).

ADR-0020 Addendum 1 (accepted 2026-12-10) is applied as written. The operation O is applied to
act A at D only on proof: its own timing dated and ≤ D; the state before it, S⁻(A, O), fully
proven; every occurrence located and the raw XML of every member that made S⁻ reconciled with
the model; every located unit in force. Anything else is a refusal, atomic for the act. It is
reported on the provisions concerned only when the reconciliation is complete, else at act level
under the D7 blanket. ``withheld`` and ``unresolved`` commencement come only after every
refusal ground (rule 5, Precedence).

S⁻(A, O) is replayed at D from the events strictly before O in replay order, without O and
anything ordered with O (rule 3a), so an earlier operation withheld only because its unit
commences later counts as part of the enacted text (ADR-0024 R1) and the same occurrences are
found that the replay at D will meet.
"""

import re
from datetime import date

from lovspor.legaltime import actwide
from lovspor.legaltime.actwide_decision import ActwideDecision, Outcome, Replacement
from lovspor.legaltime.actwide_raw import reconcile_act, reconcile_member
from lovspor.legaltime.actwide_scan import Pairs, closed_scan, pairs, replace, scan
from lovspor.legaltime.archive import Evidence
from lovspor.legaltime.baseline import Commencement
from lovspor.legaltime.commencement import Event
from lovspor.legaltime.document import Frozen
from lovspor.legaltime.lapsed import lapse
from lovspor.legaltime.replay import ProvisionState, ReplayState, _classify, _order_key, replay
from lovspor.legaltime.silence import Silence, blanket

_TEMPORARY_TITLE = re.compile(r"^Midlertidig\s+lov\b", re.I)
_ENDS = re.compile(
    r"^(?:Loven|Lova)\s+(?:oppheves|opphevast|blir\s+oppheva|vert\s+oppheva|gjelder\s+til"
    r"|gjeld\s+til)\b",
    re.I,
)


class Context(Frozen):
    """Everything one decision reads: the evidence, the act's commencement, its events, D7 owed."""

    evidence: Evidence
    commencement: Commencement
    every: tuple[Event, ...]
    owed: tuple[Silence, ...]


class _Grounds:
    """Refusal grounds found so far, by level; ``withheld``/``unresolved`` units apart."""

    def __init__(self) -> None:
        self.act: list[str] = []
        self.provision: dict[str, list[str]] = {}
        self.units: dict[str, str] = {}  # provision → withheld | unresolved

    def on(self, key: str | None, ground: str, state: ReplayState) -> None:
        """A ground on a provision the state holds; on the act when it names none it holds."""
        if key and any(p.key == key for p in state.provisions):
            self.provision.setdefault(key, []).append(ground)
        else:
            self.act.append(ground if key is None else f"{ground} ({key} not in the state)")


def _texts(provision: ProvisionState) -> list[tuple[str, str]]:
    ledd = [(f"ledd {k}", ledd.text) for k, ledd in enumerate(provision.ledd, 1)]
    return [("heading", provision.heading), *ledd]


def _has_form(texts: list[str], listed: Pairs, stems: tuple[str, ...]) -> bool:
    for text in texts:
        hits = scan(text, listed, stems)
        if sum(hits.listed) or hits.unlisted:
            return True
    return False


def _after(event: Event) -> list[str]:
    """The text an operation brings: its new provision, ledd, title or term."""
    op = event.operation
    new = op.new_provision
    texts = [new.heading, *(ledd.text for ledd in new.ledd)] if new is not None else []
    return [*texts, *(ledd.text for ledd in op.ledd), op.title or "", op.term_new or ""]


def _target(event: Event) -> str | None:
    return event.operation.address.section or event.operation.destination


def _before_text(state: ReplayState, key: str | None) -> list[str]:
    found = [p for p in state.provisions if p.key == key]
    return [text for _, text in _texts(found[0])] if found else []


def _with(event: Event, o: Event) -> bool:
    """Ordered with O: same effective date, and no proven order between them (rule 3a)."""
    if event is o or event.timing.status != "dated" or o.timing.status != "dated":
        return False
    if event.timing.effective != o.timing.effective or event.member == o.member:
        return False
    stamps = (event.published_at, o.published_at)
    return None in stamps or stamps[0] == stamps[1]


def _replayed(context: Context, events: list[Event], at: date) -> ReplayState:
    evidence = context.evidence
    state = replay(evidence.baseline, context.commencement, events, at)
    return blanket(lapse(state, events), list(context.owed))


class _Decision:
    """One decision: O on the context's act at ``at``."""

    def __init__(self, context: Context, o: Event, at: date, listed: Pairs) -> None:
        self.context, self.o, self.at, self.listed = context, o, at, listed
        self.stems = closed_scan(listed) or ()
        key = _order_key(o)
        others = [e for e in context.every if e is not o]
        self.together = [e for e in others if _with(e, o)]
        self.before = [e for e in others if _order_key(e) < key and e not in self.together]
        self.after = [e for e in others if _order_key(e) > key and e not in self.together]
        self.state = _replayed(context, self.before, at)
        self.grounds = _Grounds()

    def _form(self, texts: list[str]) -> bool:
        return _has_form(texts, self.listed, self.stems)

    def preceding(self) -> None:
        """Rule 3.2: S⁻ fully proven, and nothing of unproven date may precede O."""
        state, t = self.state, self.o.timing.effective or self.at
        if state.status != "replayed":
            self.grounds.act.append(f"the act is not replayed at {self.at} ({state.status})")
        self.grounds.act.extend(
            f"act-level problem before it: {p}" for p in state.act_level_problems
        )
        self.grounds.act.extend(
            f"earlier operation not applied: {i}: {r}" for i, r in state.unresolved
        )
        for event in self.before + self.after:
            if _classify(event, t) in ("unresolved", "pending"):
                why = event.timing.reason or event.timing.status
                self.grounds.act.append(f"{event.operation.id} may precede it: commencement {why}")
        for provision in state.provisions:
            if provision.problems:
                self.grounds.on(provision.key, "its text before the operation is not proven", state)
        for event in self.before:  # ADR-0024 R1: enacted text, not yet in force at D (rule 3.5)
            if event.operation.id in state.withheld and self._form(_after(event)):
                self.grounds.units[_target(event) or ""] = "withheld"

    def ordered(self) -> None:
        """Rule 3a: simultaneous, retroactive and later operations known in advance."""
        for event in self.together:
            if event.operation.act is None:
                self.grounds.act.append(f"{event.operation.id}: ordered with it, act unknown")
            elif self._form(_after(event) + _before_text(self.state, _target(event))):
                self.grounds.on(
                    _target(event), f"{event.operation.id}: ordered with it", self.state
                )
        known = self.o.timing.known_from
        for event in self.before:
            late = known is not None and (event.timing.known_from or date.max) > known
            if late and event.operation.id in self.state.applied and self._retro(event):
                self.grounds.on(_target(event), f"{event.operation.id}: retroactive", self.state)
        for event in self.after:
            ahead = (
                event.timing.known_from is None or known is None or event.timing.known_from <= known
            )
            if ahead and _classify(event, self.at) == "apply" and self._form(_after(event)):
                self.grounds.on(
                    _target(event), f"{event.operation.id}: known in advance", self.state
                )

    def _retro(self, event: Event) -> bool:
        earlier = [e for e in self.before if _order_key(e) < _order_key(event)]
        before = _replayed(self.context, earlier, self.at)
        return self._form(_after(event) + _before_text(before, _target(event)))

    def act(self) -> None:
        """Rules 6 and 7, and rule 3.4 for every member that made S⁻."""
        evidence = self.context.evidence
        baseline = evidence.baseline
        if _TEMPORARY_TITLE.match(baseline.header.title) or any(
            _ENDS.match(ledd.text) for p in baseline.provisions for ledd in p.ledd
        ):
            self.grounds.act.append("a temporary or self-repealing act (rule 7)")
        made = {e.member for e in self.before if e.operation.id in self.state.applied}
        for member in (d for d in evidence.amenders if d.member in made):
            reason = reconcile_member(member, self.listed, self.stems)
            if reason:
                self.grounds.act.append(f"reconciliation not complete: {reason}")
        reconciled = reconcile_act(baseline, self.listed, self.stems)
        if not reconciled.complete:
            self.grounds.act.append("reconciliation not complete: an occurrence has no place")
        self.grounds.act.extend(reconciled.act_grounds)
        for key, ground in reconciled.provision_grounds.items():
            self.grounds.on(key, ground, self.state)

    def located(self) -> list[Replacement]:
        """Rules 2, 3.3 and 3.5: every occurrence in S⁻, its form and its unit."""
        found: list[Replacement] = []
        for provision in self.state.provisions:
            found.extend(self._in(provision))
        return found

    def _in(self, provision: ProvisionState) -> list[Replacement]:
        found: list[Replacement] = []
        sources = dict(_texts(provision))
        xml = {f"ledd {k}": ledd.xml for k, ledd in enumerate(provision.ledd, 1)}
        for where, text in sources.items():
            hits = scan(text, self.listed, self.stems)
            self._ground_hits(provision, hits.unlisted, hits.quoted)
            counts = replace(text, self.listed)[1]
            if where in xml and replace(xml[where], self.listed, markup=True)[1] != counts:
                self.grounds.on(provision.key, "an occurrence split by markup", self.state)
            found.extend(_replacements(provision.key, where, counts, self.listed))
        if found:
            self._unit(provision, found)
        return found

    def _ground_hits(
        self, provision: ProvisionState, unlisted: tuple[str, ...], quoted: int
    ) -> None:
        if unlisted:
            self.grounds.on(
                provision.key, f"unlisted form {', '.join(unlisted)} (rule 2)", self.state
            )
        if quoted:
            self.grounds.on(provision.key, "an occurrence inside a quotation", self.state)

    def _unit(self, provision: ProvisionState, found: list[Replacement]) -> None:
        ledd = {int(r.where.split()[1]) for r in found if r.where.startswith("ledd")}
        if provision.in_force == "unresolved":
            self.grounds.units[provision.key] = "unresolved"
        elif provision.in_force != "in_force" or ledd & set(provision.ledd_not_in_force):
            self.grounds.units[provision.key] = "withheld"


def _replacements(
    key: str, where: str, counts: tuple[int, ...], listed: Pairs
) -> list[Replacement]:
    return [
        Replacement(provision=key, where=where, pair=k + 1, form=listed[k][0], count=n)
        for k, n in enumerate(counts)
        if n
    ]


def _unit_outcome(decision: _Decision, keys: tuple[str, ...]) -> ActwideDecision:
    """Rule 3.5, once no refusal ground exists: withheld, or unresolved commencement."""
    units = decision.grounds.units
    outcome: Outcome = "unresolved" if "unresolved" in units.values() else "withheld"
    reason = f"{outcome}: a located unit is not in force at D ({', '.join(sorted(units))})"
    in_force = {p.key for p in decision.state.provisions if p.in_force == "in_force"}
    carried = tuple(k for k in keys if k in in_force) if outcome == "withheld" else keys
    return ActwideDecision(outcome=outcome, level="provision", reason=reason, provisions=carried)


def _outcome(decision: _Decision, found: list[Replacement]) -> ActwideDecision:
    grounds = decision.grounds
    listed = tuple((k, g) for k, gs in sorted(grounds.provision.items()) for g in gs)
    if grounds.act:
        return ActwideDecision(
            outcome="refused", level="act", reason="; ".join(dict.fromkeys(grounds.act)),
            grounds=tuple(("", g) for g in dict.fromkeys(grounds.act)) + listed,
        )  # fmt: skip
    named = {r.provision for r in found} | set(grounds.provision) | set(grounds.units)
    keys = tuple(sorted(named - {""}))
    if grounds.provision:
        reason = "; ".join(f"{k}: {g}" for k, g in listed)
        return ActwideDecision(
            outcome="refused", level="provision", reason=reason, provisions=keys, grounds=listed
        )
    if grounds.units:
        return _unit_outcome(decision, keys)
    return ActwideDecision(outcome="apply", level="provision", replacements=tuple(found))


def decide(context: Context, o: Event, at: date) -> ActwideDecision:
    """O's decision for the context's act at ``at``; O is dated, effective ≤ ``at``."""
    listed = pairs(o.operation.instruction)
    if closed_scan(listed) is None:
        reason = f"{actwide.REFUSAL}: no closed scan accepted for these terms (Addendum 1, rule 2)"
        return ActwideDecision(
            outcome="refused", level="act", reason=reason, grounds=(("", reason),)
        )
    decision = _Decision(context, o, at, listed)
    decision.preceding()
    decision.ordered()
    decision.act()
    return _outcome(decision, decision.located())


def _due(event: Event, act: str, at: date) -> bool:
    op = event.operation
    return op.kind == actwide.KIND and op.act == act and _classify(event, at) == "apply"


def decided(context: Context, at: date) -> list[Event]:
    """Every event at ``at``, each due substitution of the act carrying its decision."""
    act = context.evidence.act
    return [
        e.model_copy(
            update={"operation": e.operation.model_copy(update={"actwide": decide(context, e, at)})}
        )
        if _due(e, act, at)
        else e
        for e in context.every
    ]


def records(context: Context, events: list[Event]) -> list[dict[str, object]]:
    """The report's provenance: each decision with its member, its timing proofs and its outcome."""
    shas = {d.member: d.sha256 for d in context.evidence.amenders}
    return [
        {
            "operation": e.operation.id,
            "member": e.member,
            "member_sha256": shas.get(e.member, ""),
            "decisions": [[p.member, p.sha256] for p in e.timing.proofs if p.member != e.member],
            **e.operation.actwide.model_dump(
                mode="json", include={"outcome", "level", "reason", "provisions"}
            ),
            "grounds": [list(g) for g in e.operation.actwide.grounds],
            "replacements": [r.model_dump(mode="json") for r in e.operation.actwide.replacements],
        }
        for e in events
        if e.operation.actwide is not None
    ]
