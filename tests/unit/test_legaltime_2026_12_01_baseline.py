"""Check the committed replay baseline against its documented reconciliation."""

import hashlib
import json
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "docs/research/data"


def test_baseline_evidence_matches_documented_digests():
    for name, digest in {
        "legal-time-coverage-2026-12-01-baseline.json": (
            "b4d42f9ff8db6bd20c358eaea29db8fb73e9787139882aa7614835dad84b7e1d"
        ),
        "legal-time-coverage-2026-12-01-baseline-pilots.json": (
            "231c2e7cee3957c065230c94a009327f1091cf4f32e76bdfa9213da44409274f"
        ),
    }.items():
        assert hashlib.sha256((DATA / name).read_bytes()).hexdigest() == digest


def test_coverage_reconciliation_accounts_for_every_changed_field():
    old = json.loads((DATA / "legal-time-coverage-2026-11-14-918.json").read_text())
    new = json.loads((DATA / "legal-time-coverage-2026-12-01-baseline.json").read_text())
    assert old.keys() == new.keys()
    decision_acts = {
        "utlendingsloven",
        "straffeloven",
        "arbeidsmiljoloven",
        "friskolelova",
        "tvisteloven",
        "merverdiavgiftsloven",
    }
    dated_moves = {"utlendingsloven": 1, "straffeloven": 2, "arbeidsmiljoloven": 2}
    for name, previous in old.items():
        current = new[name]
        previous["archives"] = current["archives"]
        if name in decision_acts:
            previous["members"]["decision"] += 1
        if name in dated_moves:
            count = dated_moves[name]
            previous["timing"]["dated"] += count
            previous["timing"]["pending"] -= count
            if previous["timing"]["pending"] == 0:
                del previous["timing"]["pending"]
            for state in [previous["end_state"]["buckets"], *previous["ladder"]]:
                state["pending"] -= count
                state["future"] += count
        assert previous == current, name
