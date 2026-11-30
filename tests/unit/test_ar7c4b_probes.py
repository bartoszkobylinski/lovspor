"""AR7c-4B: the live probes' guards, sanitizer, classification and cleanup, offline (#1077, #1046).

These tests never reach GitHub and prove nothing about it. They prove:

- a probe refuses anything but an allowlisted disposable target before
  mutating;
- a probe never writes a credential;
- a probe classifies a refusal as a rule violation only when GitHub says so;
- a probe restores a suspended installation even when a step fails.

The live evidence is ``docs/evidence/ar7c4b/rulesets-live.json``. Its tests
here check only that the record is well-formed and free of secrets.
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest
from scripts.probes import ar7c4b_github_probe as probe
from scripts.probes import ar7c4b_installation as installs
from scripts.probes.ar7c4b_github_probe import Capture, Refused
from scripts.probes.ar7c4b_rulesets import run_rulesets

DISPOSABLE = "bartoszkobylinski/lovspor-ar7c4b-probe-20261130"
EVIDENCE = Path(__file__).parents[2] / "docs/evidence/ar7c4b/rulesets-live.json"
SECRET = "_".join(("ghs", "x" * 36))  # synthetic, built at run time


@pytest.mark.parametrize(
    "name",
    [
        "bartoszkobylinski/lovspor",
        "bartoszkobylinski/lovverk-forarbeider",
        "bartoszkobylinski/lovverk",
        "someone/lovspor-ar7c4b-probe-x",
        "bartoszkobylinski/lovspor-ar7c4b-probe-UPPER",
        "bartoszkobylinski/other",
    ],
)
def test_only_an_allowlisted_disposable_repository_is_a_target(name: str) -> None:
    with pytest.raises(Refused):
        probe.named_target(name)


def test_github_must_show_the_repository_disposable() -> None:
    good = {"full_name": DISPOSABLE, "private": True, "fork": False, "description": probe.MARKER}
    probe.proven_disposable(good)
    for change in ({"private": False}, {"fork": True}, {"description": "mine"}):
        with pytest.raises(Refused):
            probe.proven_disposable(good | change)


def test_a_probe_needs_the_exact_opt_in() -> None:
    with pytest.raises(Refused):
        probe.opted_in({"LOVSPOR_LIVE_GITHUB_PROBE": "1"})
    probe.opted_in({"LOVSPOR_LIVE_GITHUB_PROBE": probe.OPT_IN})


def test_main_refuses_without_opt_in(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("LOVSPOR_LIVE_GITHUB_PROBE", raising=False)

    code = probe.main(["rulesets", "--repo", DISPOSABLE, "--out", str(tmp_path / "r.json")])

    assert code == 2
    assert not (tmp_path / "r.json").exists()


def test_credentials_never_survive_a_capture() -> None:
    body = {
        "token": SECRET,
        "nested": [{"access_token": "x"}, f"Bearer {SECRET}"],
        "key": "-----BEGIN RSA PRIVATE KEY-----",
        "download_url": "https://raw.githubusercontent.com/o/r/main/f.txt?token=ABCDEF0123456789&x=1",
        "fine": "ok",
    }

    cleaned = json.dumps(probe.sanitized(body))

    assert SECRET not in cleaned
    assert "PRIVATE KEY" not in cleaned
    assert "ABCDEF0123456789" not in cleaned
    assert "f.txt?token=<redacted>&x=1" in cleaned
    assert '"fine": "ok"' in cleaned


def test_gh_include_output_is_parsed_and_headers_are_kept_narrowly() -> None:
    text = (
        "HTTP/2.0 422 Unprocessable Entity\r\nDate: Mon, 30 Nov 2026 15:46:47 GMT\r\n"
        "X-Github-Request-Id: C4FF:1\r\nSet-Cookie: secret\r\n\r\n"
        '{"message": "Repository rule violations found"}'
    )

    status, headers, body = probe.parse_included(text)

    assert status == 422
    assert headers == {"date": "Mon, 30 Nov 2026 15:46:47 GMT", "x-github-request-id": "C4FF:1"}
    assert body == {"message": "Repository rule violations found"}


@pytest.mark.parametrize(
    ("capture", "by_rule"),
    [
        (Capture("PATCH", "p", {}, 422, {}, {"message": "Repository rule violations found"}), True),
        (Capture("PATCH", "p", {}, 403, {}, {"message": "Resource not accessible"}), False),
        (Capture("PATCH", "p", {}, 422, {}, {"message": "Reference does not exist"}), False),
        (Capture("GIT PUSH", "r", {}, 1, {}, ["remote: error: GH013: Repository rule"]), True),
        (Capture("GIT PUSH", "r", {}, 128, {}, ["fatal: Authentication failed"]), False),
    ],
)
def test_only_a_rule_violation_counts_as_ruleset_enforcement(
    capture: Capture, by_rule: bool
) -> None:
    assert probe.rule_violation(capture) is by_rule


def test_a_repository_github_does_not_show_disposable_is_never_mutated(tmp_path: Path) -> None:
    calls: list[tuple[str, str]] = []

    def api(method: str, path: str, payload: Any) -> Capture:
        calls.append((method, path))
        body = {
            "full_name": DISPOSABLE,
            "private": False,
            "fork": False,
            "description": probe.MARKER,
        }
        return Capture(method, path, payload, 200, {}, body)

    with pytest.raises(Refused, match="not disposable"):
        run_rulesets(DISPOSABLE, api, None, tmp_path)

    assert calls == [("GET", f"repos/{DISPOSABLE}")]


# --- the App probes -----------------------------------------------------------------------------


class FakeGitHub:
    """An offline stand-in for the test App's view of GitHub; it records every call."""

    def __init__(
        self, slug: str = "lovspor-ar7c4b-probe-app", owner: str = "bartoszkobylinski"
    ) -> None:
        self.slug, self.owner, self.suspended = slug, owner, False
        self.calls: list[tuple[str, str]] = []
        self.fail_on: str | None = None

    def __call__(self, method: str, path: str, auth: str, payload: Any) -> tuple[Capture, Any]:
        self.calls.append((method, path))
        if self.fail_on and self.fail_on in path and self.suspended:
            raise RuntimeError("network dropped mid-probe")
        status, body = self.answer(method, path)
        return Capture(method, path, payload, status, {}, probe.sanitized(body)), body

    def answer(self, method: str, path: str) -> tuple[int, Any]:
        if path == "/app":
            return 200, {"id": 1, "slug": self.slug}
        if path.endswith("/suspended"):
            self.suspended = method == "PUT"
            return 204, None
        if path.endswith("/access_tokens"):
            return (403, {"message": "suspended"}) if self.suspended else (201, {"token": SECRET})
        if path.startswith("/app/installations/"):
            return 200, {"account": {"login": self.owner}, "repository_selection": "selected"}
        repos = [{"id": 1, "full_name": DISPOSABLE}, {"id": 2, "full_name": DISPOSABLE + "-b"}]
        return 200, {"total_count": 2, "repositories": repos}


def test_an_app_that_is_not_the_test_app_is_refused_after_one_read() -> None:
    github = FakeGitHub(slug="lovspor-forarbeider-publisher")

    with pytest.raises(Refused, match="not an allowlisted test App"):
        installs.run_suspension(github, 7)

    assert github.calls == [("GET", "/app")]


def test_another_accounts_installation_is_never_suspended() -> None:
    github = FakeGitHub(owner="someone-else")

    with pytest.raises(Refused):
        installs.run_suspension(github, 7)

    assert not any(path.endswith("/suspended") for _, path in github.calls)


def test_a_suspension_probe_restores_the_installation_even_when_a_step_fails() -> None:
    github = FakeGitHub()
    github.fail_on = "/installation/repositories"

    with pytest.raises(RuntimeError):
        installs.run_suspension(github, 7)

    assert ("DELETE", "/app/installations/7/suspended") in github.calls
    assert github.suspended is False


def test_a_suspension_probe_records_what_github_allowed() -> None:
    report = installs.run_suspension(FakeGitHub(), 7)

    assert (
        report.verdicts["a_suspended_installation_cannot_mint_a_token"]["verdict"]
        == "LIVE VERIFIED"
    )
    assert report.verdicts["the_installation_was_restored"]["verdict"] == "LIVE VERIFIED"
    assert SECRET not in json.dumps([s.capture.body for s in report.steps if s.capture])


def test_the_scope_probe_compares_the_listing_with_the_installed_repositories() -> None:
    report = installs.run_installation_scope(FakeGitHub(), 7, [DISPOSABLE, DISPOSABLE + "-b"])
    missing = installs.run_installation_scope(
        FakeGitHub(), 7, [DISPOSABLE, DISPOSABLE + "-b", DISPOSABLE + "-c"]
    )

    assert (
        report.verdicts["installation_repositories_lists_every_repository"]["verdict"]
        == "LIVE VERIFIED"
    )
    assert (
        missing.verdicts["installation_repositories_lists_every_repository"]["verdict"]
        == "LIVE CONTRADICTED"
    )


# --- the committed live evidence ----------------------------------------------------------------


def test_the_live_ruleset_evidence_is_complete_and_holds_no_secret() -> None:
    text = EVIDENCE.read_text()
    report = json.loads(text)

    assert report["target"] == DISPOSABLE
    assert report["probe"] == "rulesets"
    assert all(
        step["capture"]["headers"].get("x-github-request-id")
        or step["capture"]["method"] == "GIT PUSH"
        for step in report["steps"]
    )
    assert not [
        s["name"]
        for s in report["steps"]
        if (s["outcome"] == "allowed") != (s["expected"] == "allowed")
    ]
    assert {v["verdict"] for v in report["verdicts"].values()} == {"LIVE VERIFIED"}
    for marker in ("ghs_", "ghp_", "gho_", "ghu_", "github_pat_", "PRIVATE KEY"):
        assert marker not in text
    assert re.findall(r"[?&]token=([^&\s\"]+)", text) in ([], ["<redacted>"] * text.count("token="))
