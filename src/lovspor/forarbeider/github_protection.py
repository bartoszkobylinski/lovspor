"""AR7c-1: the independent, fail-closed GitHub protection verifier (#1046, #738).

The verifier judges one :class:`~lovspor.forarbeider.github_protection_models.Observation`
against the reviewed
:class:`~lovspor.forarbeider.github_protection_models.ProtectionExpectation`.
It returns a :class:`~lovspor.forarbeider.github_protection_models.ProtectionVerdict`
with one result per requirement, the rulesets considered, what was missing,
what contradicted, and the verdict:

- ``verified``: every requirement passed;
- ``unsafe``: a requirement failed;
- ``incomplete``: anything else.

It mutates nothing and holds no credential.

**What is protected.** These refs and operations:

- ``refs/heads/main``: no force-push, no deletion, linear history, signed
  commits, updates by the reviewed writers only;
- every ``refs/tags/forarbeider-attestation-<commit>``: no update (move or
  replace) and no deletion, while the publisher can still create one.

``releases/<digest>.sig`` lives in ``main``'s tree, so ``main``'s history
rules protect it. The witness authority refs of AR7a stay local, and nothing
here replaces them.

**Why the verdict is ``incomplete`` today.** GitHub returns a ruleset's
``bypass_actors`` only to a caller with *write* access to that ruleset (REST,
"Get a repository ruleset"). Changing rulesets needs Administration: write.
The verifier requires a reader that cannot change configuration
(``reader_read_only``). Such a reader sees no bypass list, so it cannot prove
that nobody bypasses R-integrity or the tag rules.

``independent_bypass_evidence`` is therefore ``unknown`` for every observation.
A bypass list that appears in a read-only reader's observation contradicts
GitHub's documented behaviour and is not trusted either. Turning this into a
pass needs an architectural decision (proposal §9.9, AR7c-1 status). No flag
here can lift it.

**Freshness and recheck.** A verdict holds for the observation it judged:

- ``valid_until`` is at most :data:`OBSERVATION_FRESH_SECONDS` after the
  observation;
- ``configuration_sha256`` names the configuration that was judged.

:func:`recheck` judges a new observation and refuses ``verified`` when its
configuration differs from an earlier verdict's. A check made before a
ruleset changed therefore never authorizes a publication after the change.
GitHub enforces its rules at push time. What stays open is the window
between the last recheck and the push, and any GitHub administrator, who can
change rules or bypass lists at any time.
"""

from datetime import datetime, timedelta
from typing import Final

from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.github_protection_facts import (
    Facts,
    bypass_of,
    configuration_sha256,
    facts_of,
    instant,
    summary,
)
from lovspor.forarbeider.github_protection_models import (
    OBSERVATION_FRESH_SECONDS,
    Observation,
    ProtectionExpectation,
    ProtectionVerdict,
    Requirement,
    RequirementName,
    verdict_status,
)
from lovspor.forarbeider.github_protection_rules import (
    RUNNER_PERMISSIONS,
    Judge,
    effective_rules_agree,
    forbidden,
    main_ref,
    tag_creation,
    tags,
    writers_restricted,
)
from lovspor.forarbeider.publication_execution_models import AppIdentity

BYPASS_DOCS: Final = "docs.github.com/en/rest/repos/rules#get-a-repository-ruleset"


def _pass(name: RequirementName) -> Requirement:
    return Requirement(name=name, status="pass")


def _not(name: RequirementName, status: str, *reasons: str) -> Requirement:
    return Requirement(name=name, status=status, reasons=reasons)  # type: ignore[arg-type]


def complete(facts: Facts) -> Requirement:
    if facts.missing:
        return _not("observation_complete", "unknown", *(f"missing {m}" for m in facts.missing))
    return _pass("observation_complete")


def fresh(facts: Facts, now: datetime) -> Requirement:
    observed = facts.observation.observed_at
    window = timedelta(seconds=OBSERVATION_FRESH_SECONDS)
    reasons = []
    if not observed <= now <= observed + window:
        reasons.append(f"observed {observed.isoformat()}, judged {now.isoformat()}")
    for response in facts.observation.responses:
        if not observed - window <= response.fetched_at <= observed:
            reasons.append(f"{response.path} read outside the observation")
    for ruleset in facts.rulesets:
        updated = instant(ruleset.get("updated_at"))
        if updated is None or updated > observed:
            reasons.append(f"ruleset {ruleset['id']} updated_at not before the observation")
    return _not("observation_fresh", "unknown", *reasons) if reasons else _pass("observation_fresh")


def _mismatches(observed: dict[str, object], wanted: dict[str, object]) -> list[str]:
    return [f"{k} is {observed[k]!r}, not {v!r}" for k, v in wanted.items() if observed[k] != v]


def identity(facts: Facts) -> Requirement:
    name: RequirementName = "repository_identity"
    repo, expected = facts.repo, facts.expectation
    if repo is None:
        return _not(name, "unknown", "repository not read")
    raw_owner = repo.get("owner")
    owner = raw_owner if isinstance(raw_owner, dict) else {}
    observed = {
        "id": repo.get("id"),
        "full_name": repo.get("full_name"),
        "owner.type": owner.get("type"),
        "default_branch": repo.get("default_branch"),
        "archived": repo.get("archived"),
    }
    wanted = (expected.repository_id, expected.repository, expected.owner_type, expected.branch)
    reasons = _mismatches(observed, dict(zip(observed, (*wanted, False), strict=True)))
    return _not(name, "fail", *reasons) if reasons else _pass(name)


def reader(facts: Facts) -> Requirement:
    """The observation was made by the reviewed reader App, whose token writes nothing."""
    name: RequirementName = "reader_read_only"
    app, grant = facts.reader_app, facts.reader_grant
    if app is None or grant is None or not isinstance(grant.get("permissions"), dict):
        return _not(name, "unknown", "reader identity or token permissions not read")
    reasons = []
    if app.get("id") != facts.expectation.reader_app_id:
        reasons.append(f"reader App {app.get('id')!r} is not the reviewed one")
    writable = sorted(k for k, v in grant["permissions"].items() if v != "read")
    reasons += [f"reader token can {grant['permissions'][k]} {k}" for k in writable]
    return _not(name, "fail", *reasons) if reasons else _pass(name)


def independent_bypass(facts: Facts) -> Requirement:
    """Never ``pass`` today: GitHub shows bypass lists only to callers who can write rulesets."""
    name: RequirementName = "independent_bypass_evidence"
    shown = [r["id"] for r in facts.rulesets if bypass_of(r) is not None]
    if shown:
        return _not(
            name,
            "unknown",
            f"bypass actors shown for rulesets {shown}: GitHub returns them only to a caller "
            f"with write access ({BYPASS_DOCS}), so this observation was not made read-only",
        )
    return _not(
        name,
        "unknown",
        f"a read-only reader is not shown bypass_actors ({BYPASS_DOCS}); "
        "who may bypass cannot be proven without a credential that can change rulesets",
    )


def runner(facts: Facts) -> Requirement:
    name: RequirementName = "runner_identity"
    pinned = facts.expectation.runner
    if pinned is None:
        return _not(name, "unknown", "path B machine identity is not verified by AR7c-1")
    found, repos = facts.installation, facts.installation_repos
    if found is None or repos is None:
        return _not(name, "unknown", "runner installation or its repositories not read")
    listed = [r.get("id") for r in repos.get("repositories") or [] if isinstance(r, dict)]
    observed = {
        "id": found.get("id"),
        "app_id": found.get("app_id"),
        "app_slug": found.get("app_slug"),
        "permissions": found.get("permissions"),
        "repository_selection": found.get("repository_selection"),
        "suspended_at": found.get("suspended_at"),
        "repositories": (repos.get("total_count"), listed),
    }
    reasons = _mismatches(observed, _pinned_installation(facts, pinned))
    return _not(name, "fail", *reasons) if reasons else _pass(name)


def _pinned_installation(facts: Facts, pinned: AppIdentity) -> dict[str, object]:
    return {
        "id": pinned.installation_id,
        "app_id": pinned.app_id,
        "app_slug": pinned.slug,
        "permissions": RUNNER_PERMISSIONS,
        "repository_selection": "selected",
        "suspended_at": None,
        "repositories": (1, [facts.expectation.repository_id]),
    }


def deploy_keys(facts: Facts) -> Requirement:
    """No write deploy key on path A, and no ``DeployKey`` bypass actor (it means every key)."""
    name: RequirementName = "deploy_keys"
    if facts.keys is None:
        return _not(name, "unknown", "deploy keys not read")
    writable = [
        k.get("id") for k in facts.keys if not isinstance(k, dict) or k.get("read_only") is not True
    ]
    deploy_bypass = [
        r["id"]
        for r in facts.rulesets
        if any(actor.actor_type == "DeployKey" for actor, _ in bypass_of(r) or ())
    ]
    allowed = 1 if any(w.actor_type == "DeployKey" for w in facts.expectation.writers) else 0
    reasons = [f"{len(writable)} write deploy keys {writable!r}"] if len(writable) > allowed else []
    if allowed == 0:
        reasons += [f"ruleset {i} lets every deploy key bypass" for i in deploy_bypass]
    return _not(name, "fail", *reasons) if reasons else _pass(name)


def _judges(now: datetime) -> tuple[Judge, ...]:
    return (
        complete,
        lambda f: fresh(f, now),
        identity,
        reader,
        independent_bypass,
        runner,
        lambda f: forbidden(f, "main_no_force_push", "non_fast_forward", main_ref(f)),
        lambda f: forbidden(f, "main_no_deletion", "deletion", main_ref(f)),
        lambda f: forbidden(f, "main_linear_history", "required_linear_history", main_ref(f)),
        lambda f: forbidden(f, "main_signed_commits", "required_signatures", main_ref(f)),
        writers_restricted,
        effective_rules_agree,
        lambda f: forbidden(f, "tag_no_update", "update", tags(f)),
        lambda f: forbidden(f, "tag_no_deletion", "deletion", tags(f)),
        tag_creation,
        deploy_keys,
    )


#: The requirements only a read-only reader's own observation is judged by.
READER_ONLY: Final = frozenset({"reader_read_only", "independent_bypass_evidence"})


def rule_requirements(facts: Facts, now: datetime) -> tuple[Requirement, ...]:
    """Every AR7c-1 requirement but the reader's own two, for evidence another party read."""
    judged = (judge(facts) for judge in _judges(now))
    return tuple(requirement for requirement in judged if requirement.name not in READER_ONLY)


def verify(
    observation: Observation, expectation: ProtectionExpectation, now: datetime
) -> ProtectionVerdict:
    """The verdict on ``observation``, judged at ``now``; reads and changes nothing else."""
    facts = facts_of(observation, expectation)
    return _verdict(facts, tuple(judge(facts) for judge in _judges(now)), now, ())


def _verdict(
    facts: Facts, requirements: tuple[Requirement, ...], now: datetime, extra: tuple[str, ...]
) -> ProtectionVerdict:
    observed = facts.observation.observed_at
    contradictions = (*facts.contradictions, *extra)
    return ProtectionVerdict(
        repository=facts.expectation.repository,
        repository_id=facts.expectation.repository_id,
        observed_at=observed,
        checked_at=now,
        valid_until=observed + timedelta(seconds=OBSERVATION_FRESH_SECONDS),
        configuration_sha256=configuration_sha256(facts),
        checked_refs=(main_ref(facts).prefix, f"{tags(facts).prefix}<commit>"),
        rulesets=tuple(summary(r) for r in sorted(facts.rulesets, key=lambda r: r["id"])),
        requirements=requirements,
        missing=tuple(facts.missing),
        contradictions=contradictions,
        status=verdict_status(requirements, tuple(facts.missing), contradictions),
    )


def recheck(
    earlier: ProtectionVerdict,
    observation: Observation,
    expectation: ProtectionExpectation,
    now: datetime,
) -> ProtectionVerdict:
    """A new verdict that is never ``verified`` when the configuration changed since ``earlier``."""
    facts = facts_of(observation, expectation)
    requirements = tuple(judge(facts) for judge in _judges(now))
    changed = configuration_sha256(facts) != earlier.configuration_sha256
    if changed or observation.observed_at <= earlier.observed_at:
        reason = "configuration changed since" if changed else "not a newer observation than"
        return _verdict(facts, requirements, now, (f"{reason} {earlier.observed_at.isoformat()}",))
    return _verdict(facts, requirements, now, ())


def require_verified(
    observation: Observation, expectation: ProtectionExpectation, now: datetime
) -> ProtectionVerdict:
    """The publication-facing gate: it judges the observation itself, never a supplied verdict.

    Raises:
        ForarbeiderRefusedError: ``release_not_eligible: github_protection_<status>``.
    """
    verdict = verify(observation, expectation, now)
    if verdict.status != "verified":
        raise ForarbeiderRefusedError(
            RefusalReason.RELEASE_NOT_ELIGIBLE, f"github_protection_{verdict.status}"
        )
    return verdict
