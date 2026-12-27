"""Check the committed live captures support their documented conclusions."""

import json
from pathlib import Path

EVIDENCE = Path(__file__).parents[2] / "docs/evidence/ar7c4b"
REPOS = {
    "bartoszkobylinski/lovspor-ar7c4b-probe-20261130",
    "bartoszkobylinski/lovspor-ar7c4b-probe-20261130-b",
}


def _load(name):
    return json.loads((EVIDENCE / f"{name}-live.json").read_text(encoding="utf-8"))


def _capture(evidence, name):
    return next(step["capture"] for step in evidence["steps"] if step["name"] == name)


def test_installation_scope_capture_supports_documented_results():
    evidence = _load("installation-scope")
    full = _capture(evidence, "GET /installation/repositories, per_page=100")
    page = _capture(evidence, "GET /installation/repositories, per_page=1")
    mint = _capture(evidence, "mint restricted to one repository_id")
    restricted = _capture(evidence, "GET /installation/repositories, restricted token")

    assert evidence["failure"] is None and evidence["incident"] is None
    assert full["status"] == page["status"] == restricted["status"] == 200
    assert full["body"]["total_count"] == page["body"]["total_count"] == 2
    assert {repo["full_name"] for repo in full["body"]["repositories"]} == REPOS
    assert len(page["body"]["repositories"]) == 1
    assert 'rel="next"' in page["headers"]["link"]
    assert mint["status"] == 201
    assert len(mint["request"]["repository_ids"]) == 1
    assert restricted["body"]["total_count"] == 1
    assert [r["id"] for r in restricted["body"]["repositories"]] == mint["request"][
        "repository_ids"
    ]
    assert [r["id"] for r in mint["body"]["repositories"]] == mint["request"]["repository_ids"]


def test_suspension_capture_supports_refusal_and_restoration():
    evidence = _load("suspension")
    steps = {step["name"]: step["capture"] for step in evidence["steps"]}
    assert evidence["failure"] is None and evidence["incident"] is None
    assert evidence["restored"] is True
    assert steps["baseline: mint"]["status"] == 201
    assert steps["suspend the installation (JWT)"]["status"] == 204
    assert steps["suspended: mint"]["status"] == 403
    assert "suspended" in steps["suspended: mint"]["body"]["message"].lower()
    assert steps["suspended: read with the token minted before"]["status"] == 403
    assert (
        "suspended"
        in steps["suspended: read with the token minted before"]["body"]["message"].lower()
    )
    suspended = steps["suspended: GET /app/installations/{id} (JWT)"]
    assert suspended["status"] == 200 and suspended["body"]["suspended_at"]
    assert steps["restore: unsuspend the installation (JWT)"]["status"] == 204
    restored = steps["restore: GET /app/installations/{id} (JWT)"]
    assert restored["status"] == 200 and restored["body"]["suspended_at"] is None
    assert steps["restored: mint"]["status"] == 201
    names = list(steps)
    assert names.index("baseline: mint") < names.index("suspend the installation (JWT)")
    assert names.index("suspend the installation (JWT)") < names.index("suspended: mint")
    assert (
        names.index("suspended: read with the token minted before")
        < names.index("restore: unsuspend the installation (JWT)")
        < names.index("restored: mint")
    )


def test_live_capture_minted_tokens_are_redacted():
    for name in ("installation-scope", "suspension"):
        evidence = _load(name)
        tokens = [
            step["capture"]["body"]["token"]
            for step in evidence["steps"]
            if isinstance(step["capture"]["body"], dict) and "token" in step["capture"]["body"]
        ]
        assert tokens == ["<redacted>", "<redacted>"]
