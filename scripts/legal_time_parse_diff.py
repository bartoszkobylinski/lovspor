"""Every operation whose parsed reading differs between two engine versions, on one archive.

Two steps, so the two versions never share a process:

    # at each version, against the same pinned archive (the older one from its own checkout,
    # or from an extracted tree: PYTHONPATH=<tree>/src uv run python ...)
    uv run python scripts/legal_time_parse_diff.py dump ARCHIVE CACHE_DIR OUT.json
    # then, once
    uv run python scripts/legal_time_parse_diff.py diff BEFORE.json AFTER.json

``dump`` reads every law member whose header lists one of the eight coverage acts or the
four pilot acts (as ``archive.collect`` selects amenders) and records, per operation id,
its kind, act, address, instruction, payload ledd texts, new provision key and title.
``diff`` prints one JSON document: every operation id whose record changed, appeared or
disappeared, with the member, its sha256, the acts it amends, and both records. It decides
nothing; every change it lists is explained by hand.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from lovspor.legaltime.archive import ArchiveIndex, index_archive, read_members
from lovspor.legaltime.instructions import Operation, interpret

ACTS = (
    "lov/2005-06-17-62", "lov/2021-06-18-97", "lov/2003-07-04-84", "lov/2009-06-19-58",
    "lov/2009-06-19-100", "lov/2005-05-20-28", "lov/2005-06-17-90", "lov/2008-05-15-35",
    "lov/2019-06-14-21", "lov/2018-06-15-38", "lov/2021-06-18-121", "lov/2021-05-21-42",
)  # fmt: skip


def _amended(index: ArchiveIndex) -> dict[str, list[str]]:
    """Member name -> the audited acts its header says it amends."""
    acts: dict[str, list[str]] = {}
    for member in index.members:
        if not member.refid.startswith("lov/"):
            continue
        for act in ACTS:
            if act != member.refid and act in member.changes_to_documents:
                acts.setdefault(member.name, []).append(act)
    return acts


def _record(op: Operation) -> dict[str, Any]:
    return {
        "kind": op.kind, "act": op.act, "instruction": op.instruction,
        "address": op.address.model_dump(exclude_defaults=True),
        "ledd": [ledd.text for ledd in op.ledd], "title": op.title,
        "new_provision": op.new_provision.key if op.new_provision else None,
    }  # fmt: skip


def dump(archive: Path, cache_dir: Path, out: Path) -> None:
    index = index_archive(archive, cache_dir)
    acts = _amended(index)
    documents = read_members(archive, acts)
    digests = {m.name: m.sha256 for m in index.members if m.name in acts}
    members = {
        name: {
            "sha256": digests[name],
            "acts": acts[name],
            "operations": {op.id: _record(op) for op in interpret(documents[name]).operations},
        }
        for name in sorted(documents)
    }
    report = {"archive": archive.name, "archive_sha256": index.sha256, "members": members}
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True), "utf-8")


def _changes(name: str, old: dict[str, Any], new: dict[str, Any]) -> list[dict[str, Any]]:
    before, after = old["operations"], new.get("operations", {})
    return [
        {
            "member": name,
            "sha256": old["sha256"],
            "acts": old["acts"],
            "op": op_id,
            "before": before.get(op_id),
            "after": after.get(op_id),
        }
        for op_id in sorted(set(before) | set(after))
        if before.get(op_id) != after.get(op_id)
    ]


def diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    if before["archive_sha256"] != after["archive_sha256"]:
        raise SystemExit("the two dumps read different archives")
    old, new = before["members"], after["members"]
    if set(old) != set(new):
        raise SystemExit("the two dumps read different members")
    changes = [c for name in sorted(old) for c in _changes(name, old[name], new[name])]
    operations = sum(len(m["operations"]) for m in old.values())
    return {
        "archive_sha256": before["archive_sha256"], "members": len(old),
        "operations_before": operations, "changed": len(changes), "changes": changes,
    }  # fmt: skip


_DUMP_ARGS, _DIFF_ARGS = 4, 3


def main(argv: list[str]) -> int:
    if len(argv) == _DUMP_ARGS and argv[0] == "dump":
        dump(Path(argv[1]), Path(argv[2]), Path(argv[3]))
        return 0
    if len(argv) == _DIFF_ARGS and argv[0] == "diff":
        load = [json.loads(Path(p).read_text("utf-8")) for p in argv[1:]]
        print(json.dumps(diff(*load), ensure_ascii=False, indent=1, sort_keys=True))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
