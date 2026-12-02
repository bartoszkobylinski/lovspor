"""AR7c-4B ruleset probe: what a tag and a branch ruleset actually refuse (#1046).

Run through ``ar7c4b_github_probe.py rulesets``, never directly. The probe
works as the repository's owner (an admin), whom no ruleset exempts unless
it lists the owner as a bypass actor. Its rulesets list none.
"""

import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts.probes.ar7c4b_github_probe import (
    MARKER,
    TAG_PREFIX,
    Api,
    Capture,
    Refused,
    Report,
    named_target,
    now,
    proven_disposable,
    record,
    rule_violation,
)

TAG_RULESET = {
    "name": "ar7c4b-probe-attestation-tags",
    "target": "tag",
    "enforcement": "active",
    "bypass_actors": [],
    "conditions": {"ref_name": {"include": [f"refs/tags/{TAG_PREFIX}*"], "exclude": []}},
    "rules": [{"type": "update"}, {"type": "deletion"}],
}
BRANCH_RULESET = {
    "name": "ar7c4b-probe-integrity",
    "target": "branch",
    "enforcement": "active",
    "bypass_actors": [],
    "conditions": {
        "ref_name": {"include": ["~DEFAULT_BRANCH", "refs/heads/probe-protected-*"], "exclude": []}
    },
    "rules": [{"type": "non_fast_forward"}, {"type": "deletion"}],
}
#: One probe run's suffix, so that every run makes refs and files of its own.
RUN = datetime.now(UTC).strftime("%Y%m%d%H%M%S")
REJECT = "rejected by a repository rule"
ALLOW = "allowed"


def _repository(full_name: str, api: Api, report: Report) -> dict[str, Any]:
    found = api("GET", f"repos/{full_name}", None)
    if found.status == 404:  # noqa: PLR2004
        _, name = named_target(full_name)
        made = api(
            "POST",
            "user/repos",
            {"name": name, "private": True, "description": MARKER, "auto_init": True},
        )
        record(report, "create the disposable repository", ALLOW, made)
        found = api("GET", f"repos/{full_name}", None)
    if not isinstance(found.body, dict):
        raise Refused(f"repository not readable ({found.status})")
    proven_disposable(found.body)
    return found.body


def _commits(base: str, api: Api, report: Report) -> tuple[str, str]:
    """Two commits on main, c1 then c2, so a ref can move backwards."""
    first = api("GET", f"{base}/git/ref/heads/main", None)
    c1 = first.body["object"]["sha"]
    made = api(
        "PUT",
        f"{base}/contents/probe-{RUN}.txt",
        {"message": "probe: second commit", "content": "cHJvYmUK", "branch": "main"},
    )
    record(report, "add a second commit to main", ALLOW, made)
    return c1, made.body["commit"]["sha"]


def _ref(api: Api, base: str, ref: str, sha: str) -> Capture:
    return api("POST", f"{base}/git/refs", {"ref": ref, "sha": sha})


def _move(api: Api, base: str, ref: str, sha: str) -> Capture:
    return api("PATCH", f"{base}/git/refs/{ref.removeprefix('refs/')}", {"sha": sha, "force": True})


def _delete(api: Api, base: str, ref: str) -> Capture:
    return api("DELETE", f"{base}/git/refs/{ref.removeprefix('refs/')}", None)


def _clone(full_name: str, workdir: Path) -> Path:
    clone = workdir / "clone"
    url = f"https://github.com/{full_name}.git"
    helper = ["-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential"]
    argv = ["git", *helper, "clone", "-q", url, str(clone)]
    subprocess.run(argv, check=True, capture_output=True)  # noqa: S603 - fixed argv
    return clone


def run_rulesets(full_name: str, api: Api, push: Any, workdir: Path) -> Report:
    named_target(full_name)
    report = Report("rulesets", full_name, now())
    base = f"repos/{full_name}"
    _repository(full_name, api, report)
    c1, c2 = _commits(base, api, report)
    baseline = f"refs/tags/{TAG_PREFIX}baseline-{RUN}"
    record(
        report,
        "create a protected-pattern tag before any ruleset",
        ALLOW,
        _ref(api, base, baseline, c1),
    )
    for branch in (f"probe-protected-{RUN}", f"probe-control-{RUN}"):
        record(
            report,
            f"create branch {branch.rsplit('-', 1)[0]} at c2",
            ALLOW,
            _ref(api, base, f"refs/heads/{branch}", c2),
        )
    made = [api("POST", f"{base}/rulesets", body) for body in (TAG_RULESET, BRANCH_RULESET)]
    for capture, label in zip(made, ("tag", "branch"), strict=True):
        record(report, f"create the {label} ruleset", ALLOW, capture)
    ids = [c.body.get("id") for c in made if isinstance(c.body, dict) and c.status == 201]  # noqa: PLR2004
    report.cleanup = [f"gh api -X DELETE {base}/rulesets/{i}" for i in ids]
    report.cleanup.append(f"gh repo delete {full_name} --yes  # owner; needs delete_repo")
    try:
        if len(ids) == len(made):
            _enforcement(report, api, (base, full_name, workdir), (c1, c2), push)
    finally:
        for ruleset_id in ids:
            record(
                report,
                f"cleanup: delete ruleset {ruleset_id}",
                ALLOW,
                api("DELETE", f"{base}/rulesets/{ruleset_id}", None),
            )
    _judge(report, len(ids) == len(made))
    return report


def _enforcement(
    report: Report, api: Api, target: tuple[str, str, Path], commits: tuple[str, str], push: Any
) -> None:
    base, full_name, workdir = target
    c1, c2 = commits
    tag = f"refs/tags/{TAG_PREFIX}{c2}"
    control = f"refs/tags/control-probe-{RUN}"
    for ruleset in api("GET", f"{base}/rulesets", None).body or []:
        record(
            report,
            f"read ruleset {ruleset.get('id')} as its admin",
            ALLOW,
            api("GET", f"{base}/rulesets/{ruleset.get('id')}", None),
        )
    record(
        report,
        "read effective rules on main",
        ALLOW,
        api("GET", f"{base}/rules/branches/main", None),
    )
    record(report, "tag: create a new protected tag", ALLOW, _ref(api, base, tag, c2))
    record(report, "tag: move the protected tag (API)", REJECT, _move(api, base, tag, c1))
    record(
        report,
        "tag: move the pre-ruleset protected tag (API)",
        REJECT,
        _move(api, base, f"refs/tags/{TAG_PREFIX}baseline-{RUN}", c2),
    )
    record(report, "control tag: create", ALLOW, _ref(api, base, control, c1))
    record(report, "control tag: move (API)", ALLOW, _move(api, base, control, c2))
    clone = _clone(full_name, workdir)
    record(
        report,
        "tag: move the protected tag (git push --force)",
        REJECT,
        push(clone, f"{c1}:{tag}", True),
    )
    record(
        report, "tag: delete the protected tag (git push)", REJECT, push(clone, f":{tag}", False)
    )
    record(
        report, "control tag: move (git push --force)", ALLOW, push(clone, f"{c1}:{control}", True)
    )
    record(report, "tag: delete the protected tag (API)", REJECT, _delete(api, base, tag))
    record(report, "control tag: delete (API)", ALLOW, _delete(api, base, control))
    record(
        report,
        "branch: force probe-protected back to c1 (API)",
        REJECT,
        _move(api, base, f"refs/heads/probe-protected-{RUN}", c1),
    )
    record(
        report,
        "branch: force main back to c1 (git push --force)",
        REJECT,
        push(clone, f"{c1}:refs/heads/main", True),
    )
    record(
        report,
        "branch: force main back to c1 (API)",
        REJECT,
        _move(api, base, "refs/heads/main", c1),
    )
    record(
        report,
        "branch: delete probe-protected (API)",
        REJECT,
        _delete(api, base, f"refs/heads/probe-protected-{RUN}"),
    )
    record(
        report,
        "control branch: force back to c1 (API)",
        ALLOW,
        _move(api, base, f"refs/heads/probe-control-{RUN}", c1),
    )
    record(
        report,
        "control branch: delete (API)",
        ALLOW,
        _delete(api, base, f"refs/heads/probe-control-{RUN}"),
    )


def _judge(report: Report, rules_created: bool) -> None:
    steps = {s.name: s for s in report.steps}
    if not rules_created:
        for name in ASSUMPTIONS:
            report.judge(
                name, "INCONCLUSIVE", "the rulesets could not be created; see their capture"
            )
        return
    for name, (protected, controls) in ASSUMPTIONS.items():
        refused = [steps[p] for p in protected]
        allowed = [steps[c] for c in controls]
        by_rule = all(s.capture is not None and rule_violation(s.capture) for s in refused)
        controls_ok = all(s.outcome == "allowed" for s in allowed)
        if any(s.outcome == "allowed" for s in refused):
            report.judge(name, "LIVE CONTRADICTED", "a protected change was allowed")
        elif by_rule and controls_ok:
            report.judge(
                name, "LIVE VERIFIED", "refused by a rule; the unprotected control was allowed"
            )
        else:
            report.judge(
                name, "INCONCLUSIVE", "refused, but not shown to be by a rule, or a control failed"
            )
    _judge_admin(report)
    created = steps["tag: create a new protected tag"].outcome == "allowed"
    report.judge(
        "tag_creation_allowed_under_update_and_deletion_rules",
        "LIVE VERIFIED" if created else "LIVE CONTRADICTED",
        "creating a new protected-pattern tag was "
        + steps["tag: create a new protected tag"].outcome,
    )


def _judge_admin(report: Report) -> None:
    """What the owner, an admin, is shown of a ruleset that lists no bypass actor."""
    details = [
        s.capture.body
        for s in report.steps
        if s.name.startswith("read ruleset") and s.capture and isinstance(s.capture.body, dict)
    ]
    shown = [d.get("bypass_actors") == [] for d in details]
    never = [d.get("current_user_can_bypass") == "never" for d in details]
    report.judge(
        "bypass_actors_are_shown_to_an_admin_reader",
        "LIVE VERIFIED" if details and all(shown) else "INCONCLUSIVE",
        f"bypass_actors present in {sum(shown)} of {len(details)} ruleset details",
    )
    bound = (
        all(never)
        and report.verdicts.get("tag_update_rule_blocks_moving_a_tag_api", {}).get("verdict")
        == "LIVE VERIFIED"
    )
    report.judge(
        "an_admin_not_listed_as_bypass_actor_is_bound_by_the_ruleset",
        "LIVE VERIFIED" if details and bound else "INCONCLUSIVE",
        "current_user_can_bypass is 'never' for the owner; the owner's changes were refused",
    )


ASSUMPTIONS = {
    "tag_update_rule_blocks_moving_a_tag_api": (
        ["tag: move the protected tag (API)", "tag: move the pre-ruleset protected tag (API)"],
        ["control tag: move (API)"],
    ),
    "tag_update_rule_blocks_moving_a_tag_git_push": (
        ["tag: move the protected tag (git push --force)"],
        ["control tag: move (git push --force)"],
    ),
    "tag_deletion_rule_blocks_deleting_a_tag": (
        ["tag: delete the protected tag (API)", "tag: delete the protected tag (git push)"],
        ["control tag: delete (API)"],
    ),
    "non_fast_forward_rule_blocks_force_push": (
        [
            "branch: force probe-protected back to c1 (API)",
            "branch: force main back to c1 (API)",
            "branch: force main back to c1 (git push --force)",
        ],
        ["control branch: force back to c1 (API)"],
    ),
    "deletion_rule_blocks_deleting_a_branch": (
        ["branch: delete probe-protected (API)"],
        ["control branch: delete (API)"],
    ),
}
