#!/usr/bin/env python3
"""Parse `scripts/mutmut-pr.sh` output into the mutation-result.json contract.

This is the ONLY place that knows the mutation tool's output format AND the gate
policy. `mutation_gate.py` just reads the result. Policy mirrors the existing
lovspor practice (no numeric threshold was ever set, decisions.md §9c):

- "mutation not applicable" (release/packaging/docs PRs) is a valid PASS outcome;
- surviving, timed-out, suspicious, and uncovered mutants each fail the gate,
  as do mutants the run never gave a verdict (signal-killed, issue #283);
- the wrapper preserves the pipeline's 2/4/8 compatibility bitfield for aggregate
  survived / timeout / suspicious state; survivors route the PR to Codex remediation and,
  after two cycles, to a human — the automated form of "investigate survived
  mutants in critical paths" from AGENTS.md. Suspicious mutants are never
  folded into the killed count (CLAUDE.md testing strategy).

The one exception is the register of provably-equivalent mutants (issue #122):
a survivor whose mutation is recorded in `mutation-equivalents/` (one TOML file
per entry, issue #516), with a written justification, stops failing the gate. It
does NOT stop being reported. Counts, score and the survivor list are untouched —
the raw signal is the point (decisions.md §9c: "equivalent survivors are
registered, not chased") — only the pass/fail verdict moves, and each excused
survivor carries the justification that excused it.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from pathlib import Path
from typing import NamedTuple

SCHEMA_VERSION = 1
FULL_SHA_RE = re.compile(r"[0-9a-f]{40}")
TOOL = "mutmut 3.10.0 (function-scoped via scripts/mutmut-pr.sh)"
# Every survivor carries the same keys whether or not the detail step recovered
# anything, so a consumer never has to distinguish "absent" from "unknown".
# `detail_source` says which of the two a null means (issue #119).
SURVIVOR_KEYS = ("id", "file", "line", "symbol", "operator", "diff", "detail_source")

# The wrapper's compatibility bitfield (0 clean; 2 survived / 4 timeout /
# 8 suspicious, OR-combined) — exactly the codes mutmut-pr.sh treats as legal
# verdicts. Anything else (1 fatal, 3 "no score — do not report one") means
# the tool itself failed and NO score exists — but a progress line from an
# EARLIER file may still sit completed in the raw log, so without this check
# a fatal run could read as PASS off stale output (issue #72; found again
# independently by a Codex CI test on the milamber port's first flight).
# Bit 16 is mutmut-pr.sh's own (issue #102): its one wall-clock budget
# cut the run short. Still a legal verdict — the script harvested what was
# measured — but the gate must read it as "surface not fully measured".
_WRAPPER_VERDICTS = frozenset({0, 2, 4, 6, 8, 10, 12, 14})
ALLOWED_TOOL_EXIT_CODES = _WRAPPER_VERDICTS | frozenset(code | 16 for code in _WRAPPER_VERDICTS)


# One TOML file per entry (issue #516): every PR appended to the end of a single
# file, so any two PRs registering equivalents conflicted on each other's merge.
EQUIVALENTS_DIR = Path("mutation-equivalents")
EQUIVALENT_FIELDS = ("file", "symbol", "mutation", "justification")


class RunHealth(NamedTuple):
    """Everything the gate needs to know beyond the mutant counts."""

    not_applicable: bool
    completed: bool
    baseline_ok: bool
    tool_exit_code: int
    budget_exceeded: bool
    # None means "there is no survivor detail to check against the register",
    # which the gate must read as unexplained: a waiver it cannot verify is
    # not a waiver. 0 means every survivor is registered as equivalent.
    unexplained_survivors: int | None = None
    registered_equivalents: int = 0


# Mutmut 3 progress line. Its denominator is the package-wide population;
# the numerator is the number measured by this function-scoped run.
MUTMUT_LINE = re.compile(
    r"(?P<done>\d+)/(?P<all_mutants>\d+)\s+🎉\s*(?P<killed>\d+)\s+🫥\s*(?P<no_tests>\d+)"
    r"\s+⏰\s*(?P<timeout>\d+)\s+🤔\s*(?P<suspicious>\d+)\s+🙁\s*(?P<survived>\d+)"
    r"\s+🔇\s*(?P<skipped>\d+)\s+🧙\s*(?P<type_checked>\d+)"
)
NOT_APPLICABLE = "mutation not applicable:"
BASELINE_FAILURES = ("failed when run without mutation", "failed to run clean test")
BUDGET_EXCEEDED = "mutation budget exceeded:"
# The decisive raw-log line for a failing run: pytest's FAILED/ERROR or
# mutmut-pr.sh's own `error:`. Three blocked runs in a row required digging
# the job logs for exactly this line — the artifact already contains it.
FAILURE_LINE = re.compile(r"^(?:FAILED |ERROR |error: ).*", re.MULTILINE)
# `mutation_scope.py --explain` names each changed region no mutant can reach:
# module-level and class-body statements, decorated functions (every typer
# command), a decorated class's declaration, and a decorated class nested in
# another class (#289, #292, #419). `mutation_legacy.py select` uses the same
# notice for a legacy function's unrun remainder (#228). Anchored at line start
# so a notice quoted inside a test failure is not read as one.
UNMEASURED_LINE = re.compile(r"^unmeasured changed lines: (.+)$", re.MULTILINE)


COUNT_KEYS = ("total", "killed", "survived", "timeout", "invalid", "skipped", "no_tests")
# Every bucket the progress line prints. Its `done` also counts the ones it
# does not: mutmut files a signal-killed child (-9 after its own CPU limit,
# -11) as "segfault" and never prints that bucket (issue #283).
PRINTED_BUCKETS = ("killed", "no_tests", "timeout", "suspicious", "survived", "skipped")


def parse_counts(raw: str) -> tuple[dict[str, int], bool]:
    """Return (mutant counts, run_finished) from the last mutmut progress line."""
    last: dict[str, int] | None = None
    for m in MUTMUT_LINE.finditer(raw):
        last = {k: int(v) for k, v in m.groupdict().items()}
    if last is None:
        return dict.fromkeys((*COUNT_KEYS, "unmeasured"), 0), False
    counts = {
        "total": last["done"],
        "killed": last["killed"],
        "survived": last["survived"],
        "timeout": last["timeout"],
        "invalid": last["suspicious"],
        "skipped": last["skipped"],
        "no_tests": last["no_tests"],
    }
    printed = sum(last[bucket] for bucket in PRINTED_BUCKETS) + last["type_checked"]
    counts["unmeasured"] = max(last["done"] - printed, 0)
    return counts, last["done"] > 0


def parse_failure_hint(raw: str) -> str | None:
    """First FAILED/ERROR/error: line of the raw log, single line, capped."""
    m = FAILURE_LINE.search(raw)
    return m.group(0)[:300].rstrip() if m else None


def parse_unmeasured_lines(raw: str) -> list[str]:
    """`<path>:<ranges> (<region>)` per scope notice, first occurrence order.

    Reported, never scored: the gate verdict does not read this. Failing on it
    would block every PR that touches a typer command, since mutmut 3.8.0
    cannot mutate one — the notice exists so a green score stops implying it
    measured them.
    """
    return list(dict.fromkeys(m.strip() for m in UNMEASURED_LINE.findall(raw)))


def _id_only(mutant_id: str, detail_source: str) -> dict[str, object]:
    entry: dict[str, object] = dict.fromkeys(SURVIVOR_KEYS, None)
    entry["id"] = mutant_id
    entry["detail_source"] = detail_source
    return entry


def _parse_detail(line: str) -> dict[str, object]:
    # A malformed line must not lose the survivor it stands for: the survivor
    # list is the gate's evidence, and silently dropping one understates a red
    # run as a smaller problem than it is.
    try:
        entry = json.loads(line)
    except json.JSONDecodeError:
        entry = None
    if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
        return _id_only(line.strip()[:200], "id_only: malformed detail line")
    return entry


def parse_survivors(survivors_file: Path | None) -> list[dict[str, object]]:
    """Survivors from `mutation_survivors.py` detail, or from a bare id list.

    Both are legal input: the detail file is what makes a red gate triageable
    (issue #119), and a plain list of ids is what `mutmut results` gives on its
    own when the detail step could not run.
    """
    if survivors_file is None or not survivors_file.exists():
        return []
    text = survivors_file.read_text()
    if not text.lstrip().startswith("{"):
        return [_id_only(mid, "id_only: no detail collected") for mid in text.split()]
    return [_parse_detail(line) for line in text.splitlines() if line.strip()]


# After a run over named mutants, mutmut prints one `<emoji> <id>` line per mutant
# under "Mutant results". An id always carries the marker, so the progress line's
# `⏰ 3` counts never read as a mutant (#776).
_RAW_EMOJI = {"timed_out": "⏰", "suspicious": "🤔"}


def _raw_named(raw: str, emoji: str) -> list[str]:
    line = re.compile(rf"^[ \t]*{emoji}[ \t]+(\S+__mutmut_\d+)[ \t\r]*$", re.MULTILINE)
    return line.findall(raw)


def _unique(entries: list[dict[str, object]]) -> list[dict[str, object]]:
    return list({str(entry["id"]): entry for entry in entries}.values())


def parse_unverdicted(
    raw: str, timeouts_file: Path | None, suspicious_file: Path | None
) -> dict[str, list[dict[str, object]]]:
    """Timed-out and suspicious mutants, named like survivors (#776).

    The detail files say what each mutant changed; without them the raw log
    still names each one, and the entry says it holds the id only. These lists
    explain the verdict and never move it: counts, score and gate come from the
    progress line and the exit bits alone.
    """
    named: dict[str, list[dict[str, object]]] = {}
    for key, path in (("timed_out", timeouts_file), ("suspicious", suspicious_file)):
        entries = parse_survivors(path) or [
            _id_only(mutant_id, "id_only: named in the raw log")
            for mutant_id in _raw_named(raw, _RAW_EMOJI[key])
        ]
        named[key] = _unique(entries)
    return named


class Equivalent(NamedTuple):
    """One registered equivalent mutant: what it changes, and why that is safe."""

    file: str
    symbol: str
    justification: str
    registered: str
    change: tuple[str, ...]


def normalise_mutation(diff: str) -> tuple[str, ...]:
    """The mutation itself: the -/+ lines, without file headers or context.

    Matching on this rather than on the mutant id is deliberate. Ids renumber
    whenever the file changes upstream of the mutant, so an id-keyed register
    would drift onto a different mutation without anyone touching it — the
    failure mode that makes a suppression list dangerous.
    """
    return tuple(
        line[0] + line[1:].strip()
        for line in diff.splitlines()
        if line.startswith(("-", "+")) and not line.startswith(("---", "+++"))
    )


def _equivalent(raw: object) -> Equivalent | str:
    """Parse one register entry, or say why it is refused."""
    if not isinstance(raw, dict):
        return f"not a table: {type(raw).__name__}"
    missing = [f for f in EQUIVALENT_FIELDS if not str(raw.get(f, "")).strip()]
    if missing:
        return f"{raw.get('file', '<no file>')}: missing {', '.join(missing)}"
    change = normalise_mutation(str(raw["mutation"]))
    if not change:
        return f"{raw['file']}: the mutation block has no -/+ lines"
    stray = _non_diff_lines(str(raw["mutation"]))
    if stray:
        # A TOML basic string turns `\n` into a newline, so a diff line quoting
        # "\n" breaks in two and the entry can never match its survivor
        # (issue #366). Refused, not silently narrowed.
        return (
            f"{raw['file']}: a mutation line is not part of a diff — {stray[0]!r}; "
            "in a TOML basic string write \\\\n, or use a literal '''…''' string"
        )
    return Equivalent(
        file=str(raw["file"]),
        symbol=str(raw["symbol"]),
        justification=str(raw["justification"]).strip(),
        registered=str(raw.get("registered", "")).strip(),
        change=change,
    )


def _non_diff_lines(mutation: str) -> list[str]:
    """Non-blank lines of a mutation block that are neither `-` nor `+` lines."""
    return [
        line for line in mutation.splitlines() if line.strip() and not line.startswith(("-", "+"))
    ]


def stale_entries(equivalents: list[Equivalent], root: Path) -> list[str]:
    """Entries whose removed line no longer exists verbatim in the named file.

    A waiver nobody can review against code is not a waiver; the file moved on
    and left the entry matching nothing (issue #366). Reported by
    `--check-equivalents` against the working tree, never applied by the gate,
    which reads the register alone.
    """
    reports: list[str] = []
    for entry in equivalents:
        source = root / entry.file
        if not source.is_file():
            reports.append(f"{entry.file} {entry.symbol}: file not found")
            continue
        lines = {line.strip() for line in source.read_text(encoding="utf-8").splitlines()}
        for removed in (c[1:] for c in entry.change if c.startswith("-")):
            if removed not in lines:
                reports.append(
                    f"{entry.file} {entry.symbol}: removed line not in file — {removed!r}"
                )
    return reports


def load_equivalents(register: Path) -> tuple[list[Equivalent], list[str]]:
    """(registered equivalents, refused entries with the reason).

    A refused entry is never applied: silencing a survivor is a decision, and
    an undocumented one does not count as having been made. Refusals are
    reported rather than raised — a broken register must not cost the run its
    verdict, it must cost the entry its effect.
    """
    legacy = register.with_suffix(".toml")
    refused = [_legacy_refusal(legacy)] if legacy.is_file() else []
    if not register.is_dir():
        return [], refused
    parsed = [_entry_file(path) for path in sorted(register.rglob("*.toml"))]
    return (
        [e for e in parsed if isinstance(e, Equivalent)],
        refused + [r for r in parsed if isinstance(r, str)],
    )


def _legacy_refusal(legacy: Path) -> str:
    # A branch cut before #516 that re-adds the single file would otherwise
    # lose its waivers without a word.
    return (
        f"{legacy}: the single-file register is no longer read — move each entry "
        "into its own file under mutation-equivalents/ (issue #516)"
    )


def _entry_file(path: Path) -> Equivalent | str:
    """Parse one register file, which holds exactly one entry, or say why it is refused."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        return f"unreadable register entry {path}: {e}"
    entries = data.get("equivalent", [])
    if not isinstance(entries, list) or len(entries) != 1:
        count = len(entries) if isinstance(entries, list) else 0
        return f"{path}: holds {count} entries, one file per entry (issue #516)"
    parsed = _equivalent(entries[0])
    return parsed if isinstance(parsed, Equivalent) else f"{path}: {parsed}"


def _match(survivor: dict[str, object], equivalents: list[Equivalent]) -> Equivalent | None:
    # The file is part of the key: two functions in different modules can carry
    # byte-identical mutations, and a waiver written for one is not evidence
    # about the other. A survivor with no recovered diff (issue #119) never
    # matches, which is the fail-closed direction.
    diff, file = survivor.get("diff"), survivor.get("file")
    if not isinstance(diff, str) or not isinstance(file, str):
        return None
    change = normalise_mutation(diff)
    return next((e for e in equivalents if e.file == file and e.change == change), None)


def annotate_equivalents(
    survivors: list[dict[str, object]], equivalents: list[Equivalent]
) -> tuple[int, int]:
    """Mark each survivor in place; return (registered, unexplained)."""
    registered = 0
    for survivor in survivors:
        match = _match(survivor, equivalents)
        survivor["equivalent"] = (
            None
            if match is None
            else {
                "symbol": match.symbol,
                "justification": match.justification,
                "registered": match.registered,
            }
        )
        registered += match is not None
    return registered, len(survivors) - registered


def compute_gate(counts: dict[str, int], health: RunHealth) -> dict[str, object]:
    # Tool health outranks EVERYTHING, including not_applicable: the marker
    # line is data read out of the raw log, and a run that died after
    # printing it still produced no trustworthy verdict.
    if health.tool_exit_code not in ALLOWED_TOOL_EXIT_CODES:
        return {"passed": False, "reason": "tool_failed"}
    if health.not_applicable:
        return {"passed": True, "reason": "not_applicable"}
    # Budget outranks the per-bucket reasons AND run_incomplete: the cut is
    # the CAUSE, the incomplete progress line only its symptom — and the
    # remediation workflow must see a reason it knows not to hand to Codex
    # (tests cannot kill a mutant that was never measured).
    if health.budget_exceeded:
        return {"passed": False, "reason": "budget_exceeded"}
    # The counts come from the LAST mutmut progress line, which on a
    # multi-file run describes only the last file — an earlier file's
    # survivors are invisible there. mutmut-pr.sh recomputes its exit code
    # from the ACROSS-FILES totals, so the exit bits (2 survived / 4 timeout
    # / 8 suspicious) are the authoritative aggregate and must fail the gate
    # even when the parsed counts look clean.
    bits = health.tool_exit_code
    # A survivor signal is excused only when EVERY survivor on record is a
    # registered equivalent (issue #122). `unexplained_survivors is None` means
    # the survivors could not be read at all, so there is nothing to excuse
    # them with and the signal stands.
    survivors_stand = (counts["survived"] > 0 or bool(bits & 2)) and (
        health.unexplained_survivors != 0
    )
    failures = (
        (not health.baseline_ok, "baseline_tests_failed"),
        (not health.completed, "run_incomplete"),
        # Ahead of the per-bucket reasons for the budget's reason: a mutant
        # with no verdict is beyond any test, so the PR must reach a human.
        (counts.get("unmeasured", 0) > 0, "unmeasured_mutants"),
        (survivors_stand, "surviving_mutants"),
        (counts["timeout"] > 0 or bool(bits & 4), "timeout_mutants"),
        (counts["invalid"] > 0 or bool(bits & 8), "suspicious_mutants"),
        (counts.get("no_tests", 0) > 0, "uncovered_mutants"),
    )
    for failed, reason in failures:
        if failed:
            return {"passed": False, "reason": reason}
    if health.registered_equivalents:
        return {"passed": True, "reason": "equivalent_mutants_only"}
    return {"passed": True, "reason": "ok"}


def _health(raw: str, tool_exit_code: int, counts_done: bool) -> RunHealth:
    not_applicable = NOT_APPLICABLE in raw
    return RunHealth(
        not_applicable=not_applicable,
        completed=not_applicable or counts_done,
        baseline_ok=not any(marker in raw.lower() for marker in BASELINE_FAILURES),
        tool_exit_code=tool_exit_code,
        budget_exceeded=BUDGET_EXCEEDED in raw or bool(tool_exit_code & 16),
    )


def _score(counts: dict[str, int], completed: bool) -> float | None:
    if counts["total"]:
        return round(100.0 * counts["killed"] / counts["total"], 2)
    # Zero mutants on a finished run (not applicable) is a clean 100; zero on a
    # run that died before measuring any is no score at all — mutmut-pr.sh
    # prints "do not report one", and the artifact must not report one (#311).
    return 100.0 if completed else None


def build_result(
    commit: str, raw: str, tool_exit_code: int, survivors_file: Path | None = None
) -> dict[str, object]:
    counts, run_finished = parse_counts(raw)
    health = _health(raw, tool_exit_code, run_finished)
    survivors = parse_survivors(survivors_file)
    equivalents, refused = load_equivalents(EQUIVALENTS_DIR)
    registered, unexplained = annotate_equivalents(survivors, equivalents)
    # Pessimistic score: only 🎉 counts as killed. Timeout and suspicious fail
    # the gate anyway (mutmut exit bits 4 and 8), so they never inflate the score.
    # Registered equivalents do not adjust it either: the register moves the
    # verdict, never the measurement (decisions.md §9c).
    score = _score(counts, health.completed)
    checked = health._replace(
        unexplained_survivors=unexplained if survivors else None,
        registered_equivalents=registered,
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "commit": commit,
        "completed": health.completed,
        "baseline_tests_passed": health.baseline_ok,
        "tool": TOOL,
        "tool_exit_code": tool_exit_code,
        "mutants": counts,
        "score": score,
        "gate": compute_gate(counts, checked),
        "equivalents": {"registered": registered, "refused": refused},
        "failure_hint": parse_failure_hint(raw),
        "unmeasured_changed_lines": parse_unmeasured_lines(raw),
        "survivors": survivors,
    }


def _report_register() -> int:
    """`--check-equivalents`: does the register parse, and what does it excuse?"""
    equivalents, refused = load_equivalents(EQUIVALENTS_DIR)
    for entry in equivalents:
        print(f"registered: {entry.file} {entry.symbol} — {' '.join(entry.change)}")
    for reason in refused:
        print(f"REFUSED: {reason}", file=sys.stderr)
    stale = stale_entries(equivalents, EQUIVALENTS_DIR.parent)
    for reason in stale:
        print(f"STALE: {reason}", file=sys.stderr)
    print(
        f"{len(equivalents)} registered, {len(refused)} refused, {len(stale)} stale "
        f"({EQUIVALENTS_DIR}/)"
    )
    return 1 if refused or stale else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--commit")
    ap.add_argument("--raw", type=Path)
    for detail in ("--survivors-file", "--timeouts-file", "--suspicious-file"):
        ap.add_argument(detail, type=Path, default=None)
    ap.add_argument("--tool-exit-code", type=int)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--check-equivalents", action="store_true")
    args = ap.parse_args()

    if args.check_equivalents:
        return _report_register()
    if args.commit is None or args.raw is None or args.tool_exit_code is None or args.out is None:
        ap.error("--commit, --raw, --tool-exit-code and --out are required")
    if not FULL_SHA_RE.fullmatch(args.commit):
        print(f"refusing to write result for non-full SHA: {args.commit!r}", file=sys.stderr)
        return 2

    raw = args.raw.read_text(errors="replace") if args.raw.exists() else ""
    result = build_result(args.commit, raw, args.tool_exit_code, args.survivors_file)
    result.update(parse_unverdicted(raw, args.timeouts_file, args.suspicious_file))
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    gate = result["gate"]
    print(f"wrote {args.out} (gate.passed={gate['passed']}, reason={gate['reason']})")  # type: ignore[index]
    for reason in result["equivalents"]["refused"]:  # type: ignore[index]
        print(f"REFUSED register entry: {reason}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
