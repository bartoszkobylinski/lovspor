"""AR7c-4B: the suspension probe never suspends an installation it has not proven disposable.

Offline: a fake GitHub records every call, and nothing is sent anywhere.
These tests prove the probe's safety contract, not GitHub's behaviour. The
RED they close, at 99061439: the old guard read only the first page of
``GET /installation/repositories``, so it reached ``PUT .../suspended`` on
each of these:
- an empty list;
- a partial page;
- a ``total_count`` above the listed count;
- an unread ``Link: rel="next"``;
- a non-disposable repository hidden on page 2.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from scripts.probes import ar7c4b_github_probe as probe
from scripts.probes import ar7c4b_installation as installs
from scripts.probes.ar7c4b_github_probe import Capture, Refused
from scripts.probes.ar7c4b_suspension import (
    MAX_PAGES,
    ApprovedInstallation,
    load_approval,
    run_suspension,
)

A = "bartoszkobylinski/lovspor-ar7c4b-probe-20261130"
B = A + "-b"
SLUG = "lovspor-ar7c4b-probe-app"
APP_ID, INSTALLATION = 4242, 777
SUSPEND = ("PUT", f"/app/installations/{INSTALLATION}/suspended")
SECRET = "_".join(("ghs", "x" * 36))  # synthetic, built at run time
NEXT = '<https://api.github.com/installation/repositories?per_page=100&page={n}>; rel="next"'


def approval(**changes: Any) -> ApprovedInstallation:
    fields: dict[str, Any] = {
        "app_id": APP_ID,
        "app_slug": SLUG,
        "installation_id": INSTALLATION,
        "account": "bartoszkobylinski",
        "repositories": (A, B),
        "reviewed_at": "2026-11-30T18:00:00Z",
    }
    return ApprovedInstallation(**(fields | changes))


@dataclass
class FakeGitHub:
    """GitHub as the test App sees it; each field can be bent to misbehave."""

    pages: list[list[str]] = field(default_factory=lambda: [[A, B]])
    totals: list[int] | None = None
    app_permissions: dict[str, str] = field(default_factory=lambda: {"metadata": "read"})
    installation: dict[str, Any] = field(
        default_factory=lambda: {
            "id": INSTALLATION,
            "app_id": APP_ID,
            "app_slug": SLUG,
            "account": {"login": "bartoszkobylinski"},
            "repository_selection": "selected",
            "permissions": {"metadata": "read"},
            "suspended_at": None,
        }
    )
    covered_by: dict[str, int] = field(default_factory=dict)
    statuses: dict[tuple[str, str], int] = field(default_factory=dict)
    raise_on: tuple[str, str] | None = None
    suspended: bool = False
    calls: list[tuple[str, str]] = field(default_factory=list)

    def __call__(self, method: str, path: str, auth: str, payload: Any) -> tuple[Capture, Any]:
        self.calls.append((method, path))
        if self.raise_on == (method, path.split("?", maxsplit=1)[0]):
            raise ConnectionError("network dropped")
        status, body, headers = self.answer(method, path)
        status = self.statuses.get((method, path.split("?", maxsplit=1)[0]), status)
        return Capture(method, path, payload, status, headers, probe.sanitized(body)), body

    def answer(self, method: str, path: str) -> tuple[int, Any, dict[str, str]]:
        base = path.split("?", maxsplit=1)[0]
        if base == "/app":
            return 200, {"id": APP_ID, "slug": SLUG, "permissions": self.app_permissions}, {}
        if base.endswith("/suspended"):
            self.suspended = method == "PUT"
            return 204, None, {}
        if base.endswith("/access_tokens"):
            return (
                (403, {"message": "suspended"}, {})
                if self.suspended
                else (201, {"token": SECRET}, {})
            )
        if base.startswith("/app/installations/"):
            shown = self.installation | {
                "suspended_at": "2026-11-30T18:01:00Z"
                if self.suspended
                else self.installation["suspended_at"]
            }
            return 200, shown, {}
        if base.startswith("/repos/"):
            name = base.removeprefix("/repos/").removesuffix("/installation")
            return 200, {"id": self.covered_by.get(name, INSTALLATION)}, {}
        return self.listing(path)

    def listing(self, path: str) -> tuple[int, Any, dict[str, str]]:
        number = int(path.rsplit("page=", 1)[1]) if "&page=" in path else 1
        if self.suspended:
            return 403, {"message": "suspended"}, {}
        listed = self.pages[number - 1] if number <= len(self.pages) else []
        total = (self.totals or [sum(len(p) for p in self.pages)] * len(self.pages))[
            min(number, len(self.pages)) - 1
        ]
        link = {"link": NEXT.format(n=number + 1)} if number < len(self.pages) else {}
        return 200, {"total_count": total, "repositories": [{"full_name": n} for n in listed]}, link


def refused(
    github: FakeGitHub, record: ApprovedInstallation | None = None, match: str | None = None
) -> None:
    with pytest.raises(Refused, match=match):
        run_suspension(github, record or approval())
    assert SUSPEND not in github.calls


# --- the RED of 99061439, now refused before any suspension -------------------------------------


def test_an_empty_repository_list_is_refused() -> None:
    refused(FakeGitHub(pages=[[]]), match="lists no repository")


def test_a_partial_listing_is_refused() -> None:
    refused(FakeGitHub(pages=[[A]], totals=[2]), match="inconsistent with total_count")


def test_a_total_count_above_the_listed_count_is_refused() -> None:
    refused(FakeGitHub(pages=[[A, B]], totals=[5]), match="inconsistent with total_count")


def test_every_page_behind_link_next_is_read() -> None:
    github = FakeGitHub(pages=[[A], [B]])

    report = run_suspension(github, approval())

    assert ("GET", "/installation/repositories?per_page=100&page=2") in github.calls
    assert SUSPEND in github.calls
    assert report.restored is True and report.incident is None


def test_a_non_disposable_repository_hidden_on_page_two_is_refused() -> None:
    github = FakeGitHub(pages=[[A, B], ["bartoszkobylinski/lovspor"]])

    refused(github, match="not the approved")
    assert ("GET", "/installation/repositories?per_page=100&page=2") in github.calls


# --- the approved record, and exact agreement with it --------------------------------------------


def test_an_unexpected_repository_or_a_missing_one_is_refused() -> None:
    refused(FakeGitHub(pages=[[A, B, B + "-c"]]), match="not the approved")
    refused(FakeGitHub(pages=[[A]]), match="not the approved")


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("id", INSTALLATION + 1),
        ("app_id", APP_ID + 1),
        ("app_slug", "lovspor-ar7c4b-probe-other"),
        ("account", {"login": "someone-else"}),
        ("repository_selection", "all"),
        ("permissions", {"metadata": "read", "contents": "write"}),
        ("suspended_at", "2026-11-30T17:00:00Z"),
    ],
)
def test_an_installation_other_than_the_approved_one_is_refused(key: str, value: Any) -> None:
    github = FakeGitHub()
    github.installation[key] = value

    refused(github, match="not the approved")


def test_an_app_registered_with_more_than_metadata_read_is_refused() -> None:
    refused(
        FakeGitHub(app_permissions={"metadata": "read", "administration": "write"}),
        match="metadata-only",
    )


def test_an_approved_repository_the_installation_does_not_cover_is_refused() -> None:
    refused(FakeGitHub(covered_by={B: INSTALLATION + 1}), match="not covered")


@pytest.mark.parametrize(
    "bend",
    [
        {"totals": [2, 3]},
        {"pages": [[A, A]]},
        {"statuses": {("GET", "/installation/repositories"): 403}},
    ],
)
def test_inconsistent_or_unreadable_scope_evidence_is_refused(bend: dict[str, Any]) -> None:
    github = FakeGitHub(
        pages=bend.get("pages", [[A], [B]]),
        totals=bend.get("totals"),
        statuses=bend.get("statuses", {}),
    )

    refused(github)


def test_an_entry_without_a_full_name_is_refused() -> None:
    github = FakeGitHub()
    original = github.answer

    def answer(method: str, path: str) -> tuple[int, Any, dict[str, str]]:
        status, body, headers = original(method, path)
        if path.startswith("/installation/repositories"):
            body = {"total_count": 2, "repositories": [{"full_name": A}, {"id": 9}]}
        return status, body, headers

    github.answer = answer  # type: ignore[method-assign]
    refused(github, match="without a full_name")


def test_endless_pages_are_refused() -> None:
    refused(FakeGitHub(pages=[[A]] * (MAX_PAGES + 1)), match=f"more than {MAX_PAGES}")


def test_the_probe_suspends_only_the_approved_installation_id() -> None:
    github = FakeGitHub()

    run_suspension(github, approval())

    assert [c for c in github.calls if c[0] in {"PUT", "DELETE"}] == [
        SUSPEND,
        ("DELETE", SUSPEND[1]),
    ]


# --- the record itself -------------------------------------------------------------------------


def write(tmp_path: Path, **changes: Any) -> Path:
    data = {
        "app_id": APP_ID,
        "app_slug": SLUG,
        "installation_id": INSTALLATION,
        "account": "bartoszkobylinski",
        "repositories": [A, B],
        "reviewed_at": "2026-11-30T18:00:00Z",
    } | changes
    path = tmp_path / "approval.json"
    path.write_text(json.dumps(data))
    return path


def test_a_well_formed_record_loads() -> None:
    assert approval().repositories == (A, B)


@pytest.mark.parametrize(
    "changes",
    [
        {"repositories": []},
        {"repositories": [A, A]},
        {"repositories": ["bartoszkobylinski/lovspor"]},
        {"account": "someone-else"},
        {"app_slug": "lovspor-forarbeider-publisher"},
        {"installation_id": True},
        {"app_id": 0},
        {"extra": 1},
    ],
)
def test_a_malformed_or_unsafe_record_is_refused(tmp_path: Path, changes: dict[str, Any]) -> None:
    with pytest.raises(Refused):
        load_approval(write(tmp_path, **changes))


def test_a_record_without_every_field_is_refused(tmp_path: Path) -> None:
    path = write(tmp_path)
    data = json.loads(path.read_text())
    del data["reviewed_at"]
    path.write_text(json.dumps(data))

    with pytest.raises(Refused, match="exactly"):
        load_approval(path)


def test_the_command_requires_the_record_and_matching_ids(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOVSPOR_LIVE_GITHUB_PROBE", probe.OPT_IN)
    key = tmp_path / "key.pem"
    key.write_bytes(b"-----BEGIN PRIVATE KEY-----\n")
    key.chmod(0o600)
    base = ["suspension", "--key-file", str(key), "--out", str(tmp_path / "o.json")]

    with pytest.raises(SystemExit):
        probe.main([*base, "--app-id", str(APP_ID), "--installation-id", str(INSTALLATION)])
    mismatch = ["--app-id", str(APP_ID), "--installation-id", str(INSTALLATION + 1)]
    assert probe.main([*base, *mismatch, "--approval", str(write(tmp_path))]) == 2


# --- suspension and restoration ----------------------------------------------------------------


def test_a_refused_suspension_is_not_treated_as_one_and_is_still_undone() -> None:
    github = FakeGitHub(statuses={SUSPEND: 403})

    report = run_suspension(github, approval())

    assert ("POST", f"/app/installations/{INSTALLATION}/access_tokens") in github.calls
    assert ("DELETE", SUSPEND[1]) in github.calls
    assert "suspended: mint" not in [s.name for s in report.steps]
    assert (
        report.verdicts["a_suspended_installation_cannot_mint_a_token"]["verdict"] == "INCONCLUSIVE"
    )


def test_a_successful_round_trip_is_recorded_and_checked() -> None:
    report = run_suspension(FakeGitHub(), approval())

    assert report.restored is True and report.incident is None
    assert (
        report.verdicts["a_suspended_installation_cannot_mint_a_token"]["verdict"]
        == "LIVE VERIFIED"
    )
    assert report.verdicts["the_installation_was_restored"]["verdict"] == "LIVE VERIFIED"
    assert SECRET not in json.dumps([s.capture.body for s in report.steps if s.capture])


@pytest.mark.parametrize(
    "bend",
    [
        {"statuses": {("DELETE", SUSPEND[1]): 500}},
        {"raise_on": ("DELETE", SUSPEND[1])},
    ],
)
def test_a_failed_restoration_is_an_incident_never_a_success(bend: dict[str, Any]) -> None:
    github = FakeGitHub(**bend)

    report = run_suspension(github, approval())

    assert report.restored is False
    assert report.incident is not None
    assert any("DELETE" in step for step in report.incident["recover"])
    assert report.verdicts["the_installation_was_restored"]["verdict"] == "LIVE CONTRADICTED"


# --- failures during the probe never hide the restoration outcome ------------------------------


def failing_while_suspended(github: FakeGitHub, path_prefix: str) -> FakeGitHub:
    """``github``, whose reads under ``path_prefix`` drop while the installation is suspended."""
    real = github.answer

    def answer(method: str, path: str) -> tuple[int, Any, dict[str, str]]:
        if github.suspended and method == "GET" and path.startswith(path_prefix):
            raise ConnectionError("read dropped while suspended")
        return real(method, path)

    github.answer = answer  # type: ignore[method-assign]
    return github


def run_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, github: FakeGitHub
) -> tuple[int, dict[str, Any]]:
    monkeypatch.setenv("LOVSPOR_LIVE_GITHUB_PROBE", probe.OPT_IN)
    monkeypatch.setattr(installs, "http_call", lambda app_id, key: github)
    monkeypatch.setattr(installs, "read_key", lambda path: b"k")
    out = tmp_path / "report.json"
    argv = ["suspension", "--app-id", str(APP_ID), "--installation-id", str(INSTALLATION)]
    argv += ["--key-file", "k", "--approval", str(write(tmp_path)), "--out", str(out)]
    code = probe.main(argv)
    return code, json.loads(out.read_text())


SUSPENDED_VERDICTS = (
    "a_suspended_installation_cannot_mint_a_token",
    "a_token_minted_before_suspension_stops_working",
    "the_app_jwt_still_reads_a_suspended_installation_and_sees_suspended_at",
)


def test_a_failure_after_suspension_is_recorded_and_the_restoration_still_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    github = failing_while_suspended(FakeGitHub(), "/installation/repositories")

    code, report = run_cli(tmp_path, monkeypatch, github)

    assert code == 4
    assert report["failure"]["stage"] == "suspended: earlier token read"
    assert "ConnectionError" in report["failure"]["error"]
    assert report["failure"]["suspension_state"] == "confirmed"
    assert report["restored"] is True and report["incident"] is None
    assert {report["verdicts"][n]["verdict"] for n in SUSPENDED_VERDICTS} == {"INCONCLUSIVE"}
    assert report["verdicts"]["the_installation_was_restored"]["verdict"] == "LIVE VERIFIED"


def test_a_failure_after_suspension_with_a_failed_restoration_exits_3_with_both(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    github = FakeGitHub(statuses={("DELETE", SUSPEND[1]): 500})
    failing_while_suspended(github, "/installation/repositories")

    code, report = run_cli(tmp_path, monkeypatch, github)

    assert code == 3
    assert "ConnectionError" in report["failure"]["error"]
    assert report["restored"] is False
    assert "DELETE /app/installations/777/suspended answered 500" in report["incident"]["problems"]
    assert any("DELETE" in step for step in report["incident"]["recover"])
    assert report["cleanup"] == report["incident"]["recover"]
    assert report["verdicts"]["the_installation_was_restored"]["verdict"] == "LIVE CONTRADICTED"


def test_a_put_that_raised_may_have_suspended_and_is_restored_and_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    github = FakeGitHub()
    real = github.answer

    def answer(method: str, path: str) -> tuple[int, Any, dict[str, str]]:
        if (method, path) == SUSPEND:
            github.suspended = True  # GitHub acted on the request...
            raise ConnectionError("response lost")  # ...and the answer never arrived
        return real(method, path)

    github.answer = answer  # type: ignore[method-assign]

    code, report = run_cli(tmp_path, monkeypatch, github)

    assert ("DELETE", SUSPEND[1]) in github.calls
    assert github.suspended is False
    assert report["failure"]["stage"] == "suspend"
    assert report["failure"]["suspension_state"] == "unknown"
    assert report["restored"] is True and code == 4
    assert {report["verdicts"][n]["verdict"] for n in SUSPENDED_VERDICTS} == {"INCONCLUSIVE"}


def test_an_ambiguous_put_whose_restoration_cannot_be_confirmed_is_an_incident(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    github = FakeGitHub(raise_on=SUSPEND, statuses={("DELETE", SUSPEND[1]): 404})

    code, report = run_cli(tmp_path, monkeypatch, github)

    assert code == 3
    assert report["incident"]["suspension_state"] == "unknown"
    assert report["failure"]["suspension_state"] == "unknown"


def test_a_204_unsuspend_that_leaves_the_installation_suspended_is_an_incident(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    github = FakeGitHub()
    real = github.answer

    def answer(method: str, path: str) -> tuple[int, Any, dict[str, str]]:
        if (method, path) == ("DELETE", SUSPEND[1]):
            return 204, None, {}  # says done, changes nothing
        return real(method, path)

    github.answer = answer  # type: ignore[method-assign]

    code, report = run_cli(tmp_path, monkeypatch, github)

    assert code == 3
    assert any("suspended_at" in problem for problem in report["incident"]["problems"])
    assert report["restored"] is False


def test_a_cleared_suspension_that_still_cannot_mint_is_an_incident(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    github = FakeGitHub()
    real = github.answer
    mints: list[int] = []

    def answer(method: str, path: str) -> tuple[int, Any, dict[str, str]]:
        if path.endswith("/access_tokens"):
            mints.append(1)
            if len(mints) >= 3:  # baseline, suspended, then the restored mint fails
                return 500, {"message": "boom"}, {}
        return real(method, path)

    github.answer = answer  # type: ignore[method-assign]

    code, report = run_cli(tmp_path, monkeypatch, github)

    assert code == 3
    assert "the installation cannot mint after unsuspending" in report["incident"]["problems"]


def test_a_clean_round_trip_exits_0_and_writes_the_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    code, report = run_cli(tmp_path, monkeypatch, FakeGitHub())

    assert code == 0
    assert report["failure"] is None and report["incident"] is None and report["restored"] is True
    assert SECRET not in json.dumps(report)
