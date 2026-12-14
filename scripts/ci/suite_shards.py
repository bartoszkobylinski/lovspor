#!/usr/bin/env python3
"""Split the test suite across CI jobs by file, and prove the jobs ran all of it.

One hosted runner has four cores. The full suite under coverage took ~60 min
on one of them and ~20 min under xdist on all four, so the merge gate splits it
across several runners (docs/ci-performance.md). A split is only a speed-up if
nothing falls between the shards, so this program does two things:

``plan``     reads ``pytest --collect-only -q`` output for the whole suite,
             weighs each test file by its seconds in an earlier junit report
             (a file with no recorded time weighs the median), and assigns
             files to shards heaviest-first onto the lightest shard. Whole
             files, so a module fixture is built once per shard, not once per
             test. A stale weight only unbalances the shards; it never drops a
             test.
``verify``   reads the same collection and every shard's junit report and fails
             unless each collected test ran exactly once and nothing else ran.
             This is the fail-closed half: a file left out of every shard, a
             shard that collected less than it was given, or a file run twice
             is a red check, not a quietly smaller suite.
``weights``  turns junit reports into the per-file seconds ``plan`` reads.
``gate``     is ``test (3.x)``: given the directory of every shard's evidence, it
             fails unless there are exactly the planned number of shards, each
             passed and tested this commit (``sha.txt``), all collected the same
             suite, coverage data is present where it is measured, and ``verify``
             holds. Missing, extra, stale or unreadable evidence is a failure.

Usage::

    pytest --collect-only -q > collected.txt
    suite_shards.py plan --collected collected.txt --weights w.json --shards 4 --out plan/
    pytest $(cat plan/shard-1.txt) --junitxml=junit-1.xml        # one per shard
    suite_shards.py verify --collected collected.txt junit-*.xml
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

_SUMMARY = re.compile(r"\b(\d+) tests? collected\b")


class ShardError(Exception):
    """The suite cannot be split or checked without risking a silent gap."""


def collected_ids(output: str) -> list[str]:
    """The node ids in ``pytest --collect-only -q`` output; refuses an errored or empty one."""
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    if lines and re.search(r"\berrors?\b", lines[-1]):
        raise ShardError(f"the collection reported an error: {lines[-1]}")
    ids = list(_leading_block(output))
    if not ids:
        raise ShardError("no test was collected")
    summary = _SUMMARY.search(lines[-1])
    if summary is None or int(summary.group(1)) != len(ids):
        raise ShardError(f"{len(ids)} node ids against the summary {lines[-1]!r}")
    return ids


def _leading_block(output: str) -> Iterable[str]:
    """The node-id lines: everything before the first blank line or ``====`` header, after
    which pytest prints warnings summaries that can repeat ids or mention "::"."""
    for raw in output.splitlines():
        line = raw.strip()
        if not line or line.startswith("="):
            return
        if "::" in line:
            yield line


def files_of(ids: Iterable[str]) -> list[str]:
    """The test files of ``ids``, each once, in first-seen order."""
    return list(dict.fromkeys(nodeid.split("::", 1)[0] for nodeid in ids))


def junit_address(nodeid: str) -> tuple[str, str]:
    """(classname, name) as pytest's junitxml writes them (``mangle_test_address``)."""
    path, bracket, params = nodeid.partition("[")
    names = path.split("::")
    names[0] = re.sub(r"\.py$", "", names[0].replace("/", "."))
    names[-1] += bracket + params
    return ".".join(names[:-1]), names[-1]


def weigh(files: Iterable[str], known: dict[str, float]) -> dict[str, float]:
    """Each file's recorded seconds, or the median of the recorded ones when it has none."""
    fallback = statistics.median(known.values()) if known else 1.0
    return {name: known.get(name, fallback) for name in files}


def plan(weights: dict[str, float], shards: int) -> list[list[str]]:
    """Files heaviest-first onto the lightest shard; ties break on name and shard index."""
    if shards < 1:
        raise ShardError(f"cannot split into {shards} shards")
    loads = [0.0] * shards
    out: list[list[str]] = [[] for _ in range(shards)]
    for name in sorted(weights, key=lambda key: (-weights[key], key)):
        lightest = min(range(shards), key=lambda index: (loads[index], index))
        out[lightest].append(name)
        loads[lightest] += weights[name]
    return out


def _cases(report: Path) -> list[tuple[str, str, float]]:
    try:
        root = ET.parse(report).getroot()  # noqa: S314 - pytest-written file on the runner
    except (ET.ParseError, OSError) as exc:
        raise ShardError(f"cannot read junit report {report}: {exc}") from exc
    return [
        (case.get("classname", ""), case.get("name", ""), float(case.get("time") or 0))
        for case in root.iter("testcase")
    ]


def junit_weights(reports: Iterable[Path], files: list[str]) -> dict[str, float]:
    """Seconds per test file, summed over every case the reports hold."""
    module_of = {junit_address(f"{name}::x")[0]: name for name in files}
    totals: dict[str, float] = {}
    for report in reports:
        for classname, _, seconds in _cases(report):
            parts = classname.split(".")
            prefixes = (".".join(parts[:cut]) for cut in range(len(parts), 0, -1))
            owner = next((module_of[p] for p in prefixes if p in module_of), None)
            if owner is not None:
                totals[owner] = round(totals.get(owner, 0.0) + seconds, 6)
    return totals


def verify(ids: list[str], reports: Iterable[Path]) -> list[str]:
    """Every collected test ran exactly once and nothing else ran; else what did not."""
    expected = [junit_address(nodeid) for nodeid in ids]
    ran = Counter((cls, name) for report in reports for cls, name, _ in _cases(report))
    problems = []
    for address in expected:
        count = ran.pop(address, 0)
        if count != 1:
            label = f"{address[0]}::{address[1]}"
            problems.append(f"not run: {label}" if count == 0 else f"ran {count} times: {label}")
    problems += [f"not collected: {cls}::{name}" for cls, name in sorted(ran)]
    return problems


REPORTS = ("junit.xml", "collected.txt", "sha.txt")


def _shard_problems(shard: Path, sha: str, require: tuple[str, ...]) -> list[str]:
    """What is wrong with one shard's evidence directory, if anything."""
    problems = [] if (shard / "passed").is_file() else [f"{shard.name}: did not pass"]
    problems += [f"{shard.name}: no {name}" for name in REPORTS if not (shard / name).is_file()]
    if (shard / "sha.txt").is_file():
        tested = (shard / "sha.txt").read_text(encoding="utf-8").strip()
        if tested != sha:
            problems.append(f"{shard.name}: tested {tested[:8]}, not {sha[:8]}")
    data = [path for path in shard.glob(".coverage.shard-*") if path.stat().st_size > 0]
    if "coverage" in require and not data:
        problems.append(f"{shard.name}: no coverage data")
    if "status" in require and _verdict(shard) is None:
        problems.append(f"{shard.name}: no test verdict in status.txt")
    return problems


def _verdict(shard: Path) -> str | None:
    """The shard's pytest status when it is a test verdict (0 or 1), else None.

    codex-tests reads its combined status from these files, so a shard without
    one would read as green; that shard is no evidence at all.
    """
    path = shard / "status.txt"
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    return text if text in ("0\n", "1\n") else None


def _suite_problems(shards: list[Path]) -> list[str]:
    """One collection for every shard, and each of its tests run exactly once."""
    try:
        collections = [_read_ids(shard / "collected.txt") for shard in shards]
        if any(ids != collections[0] for ids in collections):
            return ["the shards did not collect the same suite"]
        return verify(collections[0], [shard / "junit.xml" for shard in shards])
    except ShardError as exc:
        return [str(exc)]


def gate(root: Path, count: int, sha: str, *, require: tuple[str, ...] = ()) -> list[str]:
    """Every problem with the shards' evidence for ``sha``; empty when the whole suite ran.

    ``require`` names extra evidence every shard must carry: ``coverage`` data,
    or a ``status`` that is a test verdict.
    """
    shards = sorted(path for path in root.iterdir() if path.is_dir()) if root.is_dir() else []
    problems = [] if len(shards) == count else [f"{len(shards)} shard report(s) for {count} shards"]
    for shard in shards:
        problems += _shard_problems(shard, sha, require)
    return problems or _suite_problems(shards)


def merge(reports: Iterable[Path], out: Path) -> None:
    """Every ``testsuite`` of every report under one ``testsuites`` root, in order."""
    root = ET.Element("testsuites")
    for report in reports:
        try:
            tree = ET.parse(report).getroot()  # noqa: S314 - pytest-written file on the runner
        except (ET.ParseError, OSError) as exc:
            raise ShardError(f"cannot read junit report {report}: {exc}") from exc
        suites = [tree] if tree.tag == "testsuite" else list(tree.iter("testsuite"))
        root.extend(suites)
    ET.ElementTree(root).write(out, encoding="utf-8", xml_declaration=True)


def _read_ids(path: Path) -> list[str]:
    return collected_ids(path.read_text(encoding="utf-8"))


def _cmd_plan(args: argparse.Namespace) -> int:
    ids = _read_ids(args.collected)
    known = json.loads(args.weights.read_text(encoding="utf-8")) if args.weights.is_file() else {}
    shards = plan(weigh(files_of(ids), known), args.shards)
    args.out.mkdir(parents=True, exist_ok=True)
    for index, names in enumerate(shards, start=1):
        text = "".join(f"{name}\n" for name in names)
        (args.out / f"shard-{index}.txt").write_text(text, encoding="utf-8")
    print(f"{len(ids)} tests in {len(files_of(ids))} files over {args.shards} shards")
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    ids = _read_ids(args.collected)
    problems = verify(ids, args.reports)
    for problem in problems:
        print(problem)
    if problems:
        print(f"FAIL: {len(problems)} problem(s) between the collection and the shards")
        return 1
    print(f"{len(ids)} collected tests ran exactly once across {len(args.reports)} report(s)")
    return 0


def _cmd_weights(args: argparse.Namespace) -> int:
    files = files_of(_read_ids(args.collected))
    weights = dict(sorted(junit_weights(args.reports, files).items()))
    args.out.write_text(json.dumps(weights, indent=1) + "\n", encoding="utf-8")
    return 0


def _cmd_gate(args: argparse.Namespace) -> int:
    require = tuple(name for name in ("coverage", "status") if getattr(args, f"require_{name}"))
    problems = gate(args.dir, args.count, args.sha, require=require)
    for problem in problems:
        print(problem)
    if problems:
        print(f"FAIL: {len(problems)} problem(s) with the shards' evidence")
        return 1
    print(f"{args.count} shards on {args.sha[:12]}: every collected test ran exactly once")
    return 0


def _cmd_merge(args: argparse.Namespace) -> int:
    merge(args.reports, args.out)
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "verify", "weights"):
        command = sub.add_parser(name)
        command.add_argument("--collected", type=Path, required=True)
        if name == "plan":
            command.add_argument("--weights", type=Path, required=True)
            command.add_argument("--shards", type=int, required=True)
        if name in ("plan", "weights"):
            command.add_argument("--out", type=Path, required=True)
        if name in ("verify", "weights"):
            command.add_argument("reports", type=Path, nargs="+")
    command = sub.add_parser("merge")
    command.add_argument("--out", type=Path, required=True)
    command.add_argument("reports", type=Path, nargs="+")
    command = sub.add_parser("gate")
    command.add_argument("--dir", type=Path, required=True)
    command.add_argument("--count", type=int, required=True)
    command.add_argument("--sha", required=True)
    command.add_argument("--require-coverage", action="store_true")
    command.add_argument("--require-status", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    commands = {
        "plan": _cmd_plan,
        "verify": _cmd_verify,
        "weights": _cmd_weights,
        "gate": _cmd_gate,
        "merge": _cmd_merge,
    }
    try:
        return commands[args.command](args)
    except ShardError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
